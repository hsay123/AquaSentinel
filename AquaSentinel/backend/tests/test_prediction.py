"""Tests for the supervised anomaly predictor.

These are deliberately about the *properties the model must not violate*, not
about pinning metric values. Metric assertions rot the moment the cache is
rebuilt, and a test that fails because a number moved is noise. What must hold
regardless of data is: no label leakage into features, no date fingerprinting,
correct abstention semantics, and honest coverage accounting.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.pipeline.prediction import (
    FEATURE_COLUMNS,
    FEATURE_INDICES,
    add_scene_relative_features,
    build_feature_frame,
    build_labels,
    train_predictor,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def synthetic():
    """A small store with a known structure, built to be learnable in principle.

    Two water bodies x 72 dates x 10 zones, a seasonal index level, and a
    handful of deliberately anomalous scenes. Deliberately NOT the shipped
    cache: the point is to test the mechanics, not to re-measure the model.
    """
    rows = []
    rng = np.random.default_rng(0)
    for wb in ("wb-a", "wb-b"):
        for d in range(72):
            date = pd.Timestamp("2022-01-01") + pd.Timedelta(days=5 * d)
            seasonal = 0.3 * np.sin(2 * np.pi * date.month / 12)
            # Two scenes are "event" scenes where the whole AOI shifts.
            is_event = d in (12, 27)
            for z in range(10):
                shift = 0.9 if is_event else 0.0
                rows.append({
                    "waterbody_id": wb,
                    "zone_id": f"zone_{z}",
                    "date": date,
                    "scene_id": f"{date:%Y%m%d}_{wb}",
                    "ndti": seasonal + shift + rng.normal(0, 0.02),
                    "ndci": seasonal * 0.5 + shift + rng.normal(0, 0.02),
                    "fai": shift + rng.normal(0, 0.01),
                    # Null, to model a cache predating texture support. The
                    # synthetic set deliberately does NOT exercise the
                    # populated-texture path; that is covered separately by
                    # test_texture_score_included_once_populated.
                    "texture_score": np.nan,
                    "cloud_pct": 10 + rng.normal(0, 2),
                })
    return pd.DataFrame(rows)


@pytest.fixture
def synthetic_baselines(synthetic):
    """Per-zone/per-month baselines that reproduce the |z|>2 labelling rule."""
    df = synthetic.copy()
    df["month"] = pd.to_datetime(df["date"]).dt.month
    records = []
    for (wb, zone, month), grp in df.groupby(["waterbody_id", "zone_id", "month"]):
        for idx in FEATURE_INDICES:
            v = grp[idx].dropna()
            # n=3 minimum mirrors anomaly.compute_z_scores' own guard.
            records.append({
                "waterbody_id": wb,
                "zone_id": zone,
                "index_name": idx,
                "month": month,
                "mean": float(v.mean()),
                "std": float(v.std(ddof=1)) if len(v) > 1 else 0.0,
                "n_samples": len(v),
            })
    return pd.DataFrame(records)


# ---------------------------------------------------------------------------
# Leakage control
# ---------------------------------------------------------------------------


def test_features_exclude_z_scores_and_baseline_statistics():
    """Feeding z or the baseline mean in would let the model reconstruct its own
    label and every reported score would be meaningless.

    Note `*_scene_z` is deliberately NOT forbidden: it is computed from the same
    acquisition, needs no history, and is the feature family that makes
    cold-start scoring possible. The forbidden thing is the *baseline* z-score
    that anomaly.compute_z_scores produces.
    """
    forbidden_substrings = ("baseline", "max_abs", "label", "has_baseline", "_std", "mean")
    # Exactly the per-index z-score columns produced by anomaly.compute_z_scores.
    baseline_z_columns = {"ndti_z", "ndci_z", "fai_z", "texture_z"}

    for col in FEATURE_COLUMNS:
        assert col not in baseline_z_columns, (
            f"{col} is a baseline z-score and must not be a feature"
        )
        assert not any(f in col.lower() for f in forbidden_substrings), (
            f"{col} looks like a label or baseline statistic and must not be a feature"
        )


def test_scene_z_is_not_a_baseline_z(synthetic):
    """Guard the distinction the previous test encodes: a scene z must change
    when only same-day data changes, which a baseline z (a function of history)
    would not do in the same way."""
    f = add_scene_relative_features(synthetic)
    assert "ndti_scene_z" in f.columns
    # A scene z is centred on its own scene, so its per-scene median is ~0.
    per_scene = f.groupby(["waterbody_id", "date"])["ndti_scene_z"].median()
    assert per_scene.abs().max() < 1e-6


def test_features_are_computable_without_any_baseline(synthetic):
    """The whole point: a zone with no history must still be scorable."""
    features = build_feature_frame(synthetic)
    assert len(features) == len(synthetic)
    assert not features[FEATURE_COLUMNS].isna().all().any(), (
        "every feature column is entirely null -- the model could not run"
    )


def test_texture_score_excluded_when_cache_lacks_it():
    """A stale three-index cache must train on three, not demand a column it
    does not have. `texture_score` is an OPTIONAL column: included only when the
    data actually carries it."""
    import pandas as pd
    from backend.pipeline.prediction import OPTIONAL_FEATURE_COLUMNS, resolve_feature_columns

    stale = pd.DataFrame({
        "ndti": [0.1], "ndci": [-0.2], "fai": [0.05], "cloud_pct": [5.0],
        "ndti_scene_z": [0.0], "ndci_scene_z": [0.0], "fai_scene_z": [0.0],
        "turbidity_ratio": [0.0], "algae_dominance": [0.0],
        "month_sin": [0.0], "month_cos": [1.0],
        "texture_score": [float("nan")],
        "texture_score_scene_z": [float("nan")],
    })
    cols = resolve_feature_columns(stale)
    assert "texture_score" not in cols
    assert "texture_score" not in FEATURE_COLUMNS
    # The three spectral indices are still required, never optional.
    for required in ("ndti", "ndci", "fai"):
        assert required in FEATURE_INDICES
        assert required in cols
    assert all(c in OPTIONAL_FEATURE_COLUMNS for c in ("texture_score",))


def test_texture_score_included_once_populated():
    """After `backfill_texture`, the fourth index must actually be used."""
    import numpy as np
    import pandas as pd
    from backend.pipeline.prediction import resolve_feature_columns

    frame = pd.DataFrame({
        "ndti": [0.1], "ndci": [-0.2], "fai": [0.05], "cloud_pct": [5.0],
        "ndti_scene_z": [0.0], "ndci_scene_z": [0.0], "fai_scene_z": [0.0],
        "turbidity_ratio": [0.0], "algae_dominance": [0.0],
        "month_sin": [0.0], "month_cos": [1.0],
        "texture_score": [0.0048],
        "texture_score_scene_z": [1.2],
    })
    cols = resolve_feature_columns(frame)
    assert "texture_score" in cols
    assert "texture_score_scene_z" in cols
    assert cols[: len(FEATURE_COLUMNS)] == FEATURE_COLUMNS, "order must be stable"


def test_build_feature_frame_emits_texture_scene_z_when_populated():
    """`add_scene_relative_features` iterates FEATURE_INDICES, so a populated
    texture column must produce a matching `*_scene_z` column, not just the raw
    value -- otherwise the optional feature would be half-wired."""
    import pandas as pd
    from backend.pipeline.prediction import add_scene_relative_features

    rows = []
    for d in ("2023-03-01", "2023-03-06"):
        for z in range(10):
            rows.append({
                "waterbody_id": "wb", "zone_id": f"zone_{z}", "date": d,
                "scene_id": d, "ndti": 0.1, "ndci": -0.2, "fai": 0.05,
                "texture_score": 0.004 + 0.0001 * z, "cloud_pct": 5.0,
            })
    out = add_scene_relative_features(pd.DataFrame(rows))
    assert "texture_score_scene_z" in out.columns
    # Zones 0 and 9 are the extremes of a 10-zone cross-section.
    assert out.loc[out["zone_id"] == "zone_9", "texture_score_scene_z"].iloc[0] > 0
    assert out.loc[out["zone_id"] == "zone_0", "texture_score_scene_z"].iloc[0] < 0


# ---------------------------------------------------------------------------
# Scene-relative features
# ---------------------------------------------------------------------------


def test_scene_relative_features_are_history_free(synthetic):
    """Scene z must depend only on the same acquisition. Perturbing one scene
    must not move another scene's values."""
    base = add_scene_relative_features(synthetic)
    perturbed_input = synthetic.copy()
    mask = perturbed_input["date"] == perturbed_input["date"].min()
    perturbed_input.loc[mask, "ndti"] += 5.0
    perturbed = add_scene_relative_features(perturbed_input)

    other = base["date"] != base["date"].min()
    assert np.allclose(
        base.loc[other, "ndti_scene_z"].fillna(-999),
        perturbed.loc[other, "ndti_scene_z"].fillna(-999),
    ), "changing one scene altered another scene's features -- leakage across time"


def test_scene_z_is_zero_at_the_scene_median(synthetic):
    """A zone sitting exactly at its scene's median must score 0, not noise."""
    f = add_scene_relative_features(synthetic)
    scene = f.iloc[0]
    same = f[
        (f["waterbody_id"] == scene["waterbody_id"]) & (f["date"] == scene["date"])
    ]
    # At least one zone is at/below the median, so the minimum scene z is <= 0.
    assert same["ndti_scene_z"].min() <= 1e-9


def test_thin_scenes_drop_their_scene_z(synthetic):
    """A 2-zone cross-section has no stable median/MAD and must not pretend to."""
    thin = synthetic[synthetic["date"] == synthetic["date"].min()].head(3).copy()
    f = add_scene_relative_features(thin)
    assert f["ndti_scene_z"].isna().all()


# ---------------------------------------------------------------------------
# Label semantics
# ---------------------------------------------------------------------------


def test_rows_without_a_baseline_are_unlabelled_not_negative(synthetic, synthetic_baselines):
    """The rule abstains on these. Calling them clean is the exact bias this
    module exists to remove, so the label must be NaN."""
    obs = synthetic.copy()
    # Strip baselines for one zone entirely.
    trimmed = synthetic_baselines[synthetic_baselines["zone_id"] != "zone_0"]
    labelled = build_labels(obs, trimmed)
    blind = labelled[labelled["zone_id"] == "zone_0"]
    assert blind["label"].isna().all()
    assert not blind["has_baseline"].any()


def test_labels_reproduce_the_z_threshold(synthetic, synthetic_baselines):
    labelled = build_labels(synthetic, synthetic_baselines)
    scored = labelled[labelled["label"].notna()]
    assert set(scored["label"].unique()) <= {0.0, 1.0}
    # label == 1 must mean max|z| strictly above the threshold.
    assert (scored.loc[scored["label"] == 1, "max_abs_z"] > 2.0).all()
    assert (scored.loc[scored["label"] == 0, "max_abs_z"] <= 2.0).all()


def test_texture_score_being_null_does_not_prevent_labelling(synthetic, synthetic_baselines):
    """Regression guard for the bug that made the shipped Isolation Forest
    untrainable: an all-null column must not silently drop every row."""
    labelled = build_labels(synthetic, synthetic_baselines)
    assert labelled["label"].notna().sum() > 0


# ---------------------------------------------------------------------------
# End-to-end training
# ---------------------------------------------------------------------------


def test_training_produces_a_usable_model_and_card(synthetic, synthetic_baselines):
    predictor = train_predictor(
        synthetic, synthetic_baselines, temporal_cutoff="2022-09-01"
    )
    assert predictor.model is not None
    assert predictor.feature_columns == FEATURE_COLUMNS
    assert predictor.metrics["selected_model"] in {
        "logistic", "random_forest", "gradient_boosting"
    }
    card_notes = " ".join(predictor.notes).lower()
    # The honesty constraints must travel with the artefact.
    assert "contaminant" in card_notes
    assert "rule" in card_notes


def test_headline_metric_is_new_acquisition(synthetic, synthetic_baselines):
    """A model selected on an optimistic split is the failure mode this whole
    module was revised to avoid, so assert the split is even reported."""
    predictor = train_predictor(
        synthetic, synthetic_baselines, temporal_cutoff="2022-09-01"
    )
    assert "new_acquisition" in predictor.metrics["headline_metric"]
    for res in predictor.metrics["candidates"].values():
        assert "new_acquisition" in res


def test_predict_frame_adds_bounded_probabilities(synthetic, synthetic_baselines):
    from backend.pipeline.prediction import predict_frame

    predictor = train_predictor(
        synthetic, synthetic_baselines, temporal_cutoff="2022-09-01"
    )
    scored = predict_frame(predictor, synthetic)
    p = scored["anomaly_probability"]
    assert len(p) == len(synthetic)
    assert p.between(0.0, 1.0).all()
    assert p.notna().all()


def test_bad_temporal_cutoff_raises_rather_than_training_on_nothing(synthetic, synthetic_baselines):
    with pytest.raises(ValueError, match="does not split"):
        train_predictor(
            synthetic, synthetic_baselines, temporal_cutoff="1990-01-01"
        )
