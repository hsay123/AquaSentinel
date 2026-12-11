"""FastAPI router for supervised anomaly predictions.

Separate from `/alerts` on purpose. `/alerts` answers "what did the |z|>2 rule
flag?", which is a retrospective lookup that can be memoised forever because
its inputs are static files. This router answers "what does the model think
about these observations?", which depends on a trained artefact that a
retrain can replace -- so it is never cached, and it says which model version
answered.

Read the model card (GET /predict/model) before interpreting any score here. The
short version: the labels these predictions are trained against were produced
by the |z|>2 rule, so a score is rule-distilled and generalising, NOT
independent evidence of a contaminant.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, Body, HTTPException, Query
from pydantic import BaseModel, Field

from backend.pipeline.prediction import (
    DEFAULT_PREDICTION_THRESHOLD,
    build_labels,
    load_predictor,
    model_card,
    predict_frame,
    score_observation,
)
from backend.pipeline.timeseries_store import TimeseriesStore
from backend.routers.waterbody import DATA_ROOT, TS_STORE, BASELINE_STORE, WATERBODIES_REGISTRY

logger = logging.getLogger("aquasentinel.predictions")

router = APIRouter(prefix="/predict", tags=["prediction"])

# The trained artefact is small and immutable for the life of the process, so
# it is loaded once and reused. A restart (or an explicit retrain + restart) is
# how a new model version is picked up; re-reading the .joblib per request would
# be pure waste for an artefact that cannot change underneath us.
_PREDICTOR = None
_PREDICTOR_TRIED = False


def get_predictor():
    """Load the trained predictor once, tolerating its absence."""
    global _PREDICTOR, _PREDICTOR_TRIED
    if not _PREDICTOR_TRIED:
        _PREDICTOR = load_predictor()
        _PREDICTOR_TRIED = True
        if _PREDICTOR is None:
            logger.warning(
                "No trained predictor found. Run: python -m backend.scripts.train_predictor"
            )
    return _PREDICTOR


def _require_predictor():
    predictor = get_predictor()
    if predictor is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "No trained anomaly model available. "
                "Run: python -m backend.scripts.train_predictor"
            ),
        )
    return predictor


class ObservationIn(BaseModel):
    """One zone observation to score."""

    waterbody_id: str = Field(..., description="Water body identifier")
    zone_id: str = Field(..., description="Zone identifier within the AOI")
    date: str = Field(..., description="Acquisition date, ISO format")
    ndti: Optional[float] = Field(None, description="Normalised Difference Turbidity Index")
    ndci: Optional[float] = Field(None, description="Normalised Difference Chlorophyll Index")
    fai: Optional[float] = Field(None, description="Floating Algae Index")
    cloud_pct: Optional[float] = Field(None, description="Scene cloud cover percentage")


@router.get("/model")
async def get_model_card() -> dict[str, Any]:
    """The model card: what the model is, how it was validated, what it is not.

    Served even when no model is trained, so the UI can explain *why* scores
    are unavailable instead of showing a bare error.
    """
    predictor = get_predictor()
    if predictor is None:
        return {
            "trained": False,
            "reason": "No trained model found. Run: python -m backend.scripts.train_predictor",
            "disclaimer": (
                "No scores are available. AquaSentinel flags optically observable "
                "satellite anomalies to prioritise sites for ground investigation; "
                "it does not replace laboratory water testing."
            ),
        }
    card = model_card(predictor)
    card["trained"] = True
    card["threshold"] = DEFAULT_PREDICTION_THRESHOLD
    card["disclaimer"] = (
        "Predictions are rule-distilled (trained against |z|>2 labels) and are not "
        "evidence of any specific contaminant, chemical or health risk. "
        "AquaSentinel flags optically observable satellite anomalies to prioritise "
        "sites for ground investigation; it does not replace laboratory water testing."
    )
    return card


@router.post("/score")
async def score_observations(
    observations: list[ObservationIn] = Body(..., min_length=1, max_length=5000),
) -> dict[str, Any]:
    """Score a batch of observations.

    Send a whole acquisition (every zone for one water body and date) to get the
    full benefit: the model compares each zone against the rest of the same
    scene, and that cross-sectional comparison is what lets it score a zone
    that has no baseline and no history. Scoring isolated rows still works, but
    without the scene context it falls back to raw spectral values only and the
    response flags that.
    """
    predictor = _require_predictor()

    df = pd.DataFrame([o.model_dump() for o in observations])
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    if df["date"].isna().any():
        bad = df.loc[df["date"].isna(), "date"].tolist()[:5]
        raise HTTPException(status_code=422, detail=f"Unparseable date(s): {bad}")

    # texture_score is not part of the request schema, but a caller echoing a
    # stored observation row will include it. It is dropped only when the fitted
    # model does not consume it -- a model trained after `backfill_texture` uses
    # it, and dropping it here would silently score those rows without their
    # strongest feature.
    if "texture_score" in df.columns and "texture_score" not in predictor.feature_columns:
        df = df.drop(columns=["texture_score"])

    scored = predict_frame(predictor, df)

    results = []
    for _, row in scored.iterrows():
        results.append({
            "waterbody_id": str(row["waterbody_id"]),
            "zone_id": str(row["zone_id"]),
            "date": pd.Timestamp(row["date"]).date().isoformat(),
            "anomaly_probability": float(row["anomaly_probability"]),
            "predicted_anomaly": bool(row["anomaly_probability"] >= DEFAULT_PREDICTION_THRESHOLD),
            "scene_z": {
                idx: (None if pd.isna(row.get(f"{idx}_scene_z")) else float(row[f"{idx}_scene_z"]))
                for idx in ("ndti", "ndci", "fai")
            },
        })

    return {
        "count": len(results),
        "model_version": predictor.version,
        "threshold": DEFAULT_PREDICTION_THRESHOLD,
        "scenes": int(df.groupby(["waterbody_id", "date"]).ngroups),
        "results": results,
        "disclaimer": (
            "Rule-distilled anomaly probability. Not a contaminant identification "
            "and not a health-risk assessment."
        ),
    }


@router.post("/score/one")
async def score_one(observation: ObservationIn) -> dict[str, Any]:
    """Score a single observation. Convenience wrapper over /predict/score."""
    predictor = _require_predictor()
    payload = observation.model_dump()
    payload["date"] = str(payload["date"])
    return score_observation(predictor, payload)


@router.get("/waterbody/{waterbody_id}")
async def predict_waterbody(
    waterbody_id: str,
    threshold: float = Query(
        DEFAULT_PREDICTION_THRESHOLD, ge=0.0, le=1.0,
        description="Minimum probability to report as a prediction",
    ),
    limit: int = Query(200, ge=1, le=5000, description="Max predictions returned"),
) -> dict[str, Any]:
    """Score every cached observation for a water body, highest probability first.

    This is the endpoint that demonstrates the coverage the |z|>2 rule lacks: it
    also reports `rule_scored` vs `rule_blind` per row, so the caller can see
    which predictions are genuinely new information and which merely restate a
    rule hit.
    """
    predictor = _require_predictor()
    if waterbody_id not in WATERBODIES_REGISTRY:
        raise HTTPException(status_code=404, detail="Water body not found")

    ts = TimeseriesStore(f"{DATA_ROOT}/timeseries")
    obs = ts.query(waterbody_id)
    if obs.empty:
        return {
            "waterbody_id": waterbody_id,
            "model_version": predictor.version,
            "count": 0,
            "predictions": [],
            "coverage": {},
        }

    # Which rows the rule could score, so coverage can be attributed honestly.
    # TimeseriesStore returns `date` as an object column of datetime.date while
    # build_labels coerces to datetime64, and pandas refuses to merge the two.
    #
    # The join key MUST include scene_id. hussain-sagar straddles two Sentinel-2
    # tiles (T43QHV and T44QKE), so it legitimately holds two observations for
    # the same (zone, date) -- one per tile. Joining on (zone_id, date) alone
    # fans 7,017 rows out to 25,887 and reports triple the real coverage.
    baselines = BASELINE_STORE.load(waterbody_id)
    labelled = build_labels(obs, baselines)
    obs["date"] = pd.to_datetime(obs["date"])
    labelled["date"] = pd.to_datetime(labelled["date"])
    obs = obs.merge(
        labelled[["zone_id", "date", "scene_id", "has_baseline", "label", "max_abs_z"]],
        on=["zone_id", "date", "scene_id"],
        how="left",
        validate="one_to_one",
    )

    scored = predict_frame(predictor, obs)
    above = scored[scored["anomaly_probability"] >= threshold].nlargest(
        limit, "anomaly_probability"
    )

    predictions = [
        {
            "zone_id": str(r["zone_id"]),
            "date": pd.Timestamp(r["date"]).date().isoformat(),
            "anomaly_probability": float(r["anomaly_probability"]),
            "rule_scored": bool(r.get("has_baseline")),
            "rule_flagged": (None if pd.isna(r.get("label")) else bool(r["label"])),
            "rule_max_abs_z": (None if pd.isna(r.get("max_abs_z")) else float(r["max_abs_z"])),
        }
        for _, r in above.iterrows()
    ]

    rule_blind = int((~scored["has_baseline"].fillna(False)).sum())
    return {
        "waterbody_id": waterbody_id,
        "model_version": predictor.version,
        "threshold": threshold,
        "count": len(predictions),
        "coverage": {
            "total_observations": int(len(scored)),
            "rule_scored": int(len(scored) - rule_blind),
            "rule_blind": rule_blind,
            "rule_blind_pct": round(100 * rule_blind / max(1, len(scored)), 2),
            "predicted_from_blind_spot": int(
                sum(1 for p in predictions if not p["rule_scored"])
            ),
        },
        "predictions": predictions,
        "disclaimer": (
            "Rule-distilled anomaly probability. Where rule_scored is false the "
            "prediction is new coverage rather than a restatement of a |z|>2 hit. "
            "Neither identifies a contaminant."
        ),
    }


@router.get("/zone/{waterbody_id}/{zone_id}")
async def predict_zone(
    waterbody_id: str,
    zone_id: str,
) -> dict[str, Any]:
    """Per-date probabilities for one zone, for charting next to the indices."""
    predictor = _require_predictor()
    ts = TimeseriesStore(f"{DATA_ROOT}/timeseries")
    obs = ts.query(waterbody_id, zone_id)
    if obs.empty:
        raise HTTPException(
            status_code=404, detail=f"No cached observations for {zone_id} in {waterbody_id}"
        )

    scored = predict_frame(predictor, obs)
    points = [
        {
            "date": pd.Timestamp(r["date"]).date().isoformat(),
            "scene_id": r.get("scene_id"),
            "ndti": _f(r.get("ndti")),
            "ndci": _f(r.get("ndci")),
            "fai": _f(r.get("fai")),
            "anomaly_probability": _f(r["anomaly_probability"]),
            "predicted_anomaly": bool(r["anomaly_probability"] >= DEFAULT_PREDICTION_THRESHOLD),
        }
        for _, r in scored.sort_values("date").iterrows()
    ]
    return {
        "waterbody_id": waterbody_id,
        "zone_id": zone_id,
        "model_version": predictor.version,
        "threshold": DEFAULT_PREDICTION_THRESHOLD,
        "points": points,
    }


def _f(value: Any) -> Optional[float]:
    """JSON-safe float: NaN/None become null rather than invalid JSON."""
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(f) else f
