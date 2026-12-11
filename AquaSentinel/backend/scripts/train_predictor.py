"""Train the supervised anomaly classifier on the cached Sentinel-2 store.

    python -m backend.scripts.train_predictor

Prints a model card and writes:
    data/models/anomaly_classifier.joblib
    data/models/anomaly_classifier_card.json

Everything is read from the precomputed Parquet cache -- no GEE calls, no
network. Re-run this after `python -m backend.scripts.precompute` picks up new
acquisitions.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

import pandas as pd
import pyarrow.parquet as pq
from pathlib import Path

from backend.pipeline.prediction import (
    DEFAULT_MODEL_PATH,
    FEATURE_COLUMNS,
    FEATURE_INDICES,
    build_feature_frame,
    build_labels,
    model_card,
    save_predictor,
    train_predictor,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger("train_predictor")

DATA_ROOT = os.environ.get("AQUASENTINEL_DATA_ROOT", "./data")


def load_observations(data_root: str = DATA_ROOT) -> pd.DataFrame:
    """Read every cached observation partition into one frame."""
    ts_root = Path(data_root) / "timeseries"
    if not ts_root.exists():
        raise SystemExit(
            f"No timeseries cache at {ts_root}. Run: python -m backend.scripts.precompute"
        )
    frames = [
        pq.read_table(f).to_pandas()
        for f in sorted(ts_root.glob("wb=*/zone=*.parquet"))
    ]
    if not frames:
        raise SystemExit(f"No zone partitions under {ts_root}.")
    df = pd.concat(frames, ignore_index=True)
    df["date"] = pd.to_datetime(df["date"])
    return df


def load_baselines(data_root: str = DATA_ROOT) -> pd.DataFrame:
    bl_root = Path(data_root) / "baselines"
    frames = [pq.read_table(f).to_pandas() for f in sorted(bl_root.glob("wb=*/baselines.parquet"))]
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cutoff", default="2023-06-30", help="temporal train/test split date")
    parser.add_argument("--out", default=DEFAULT_MODEL_PATH, help="output .joblib path")
    parser.add_argument("--data-root", default=DATA_ROOT)
    parser.add_argument("--holdout-zones", type=float, default=0.15)
    parser.add_argument("--no-calibrate", action="store_true")
    args = parser.parse_args(argv)

    obs = load_observations(args.data_root)
    bl = load_baselines(args.data_root)

    logger.info("Loaded %d observations, %d baseline rows", len(obs), len(bl))
    # zone_id is only unique within a water body (both AOIs number from zone_0),
    # so the zone count has to be taken over the pair.
    zone_scopes = obs.groupby(["waterbody_id", "zone_id"]).ngroups
    logger.info(
        "Observations span %s .. %s across %d zone-scopes in %d water bodies",
        obs["date"].min().date(), obs["date"].max().date(),
        zone_scopes, obs["waterbody_id"].nunique(),
    )

    missing = [c for c in FEATURE_INDICES if obs[c].isna().all()]
    if missing:
        logger.warning("Indices with no data at all, excluded from features: %s", missing)

    labelled = build_labels(obs, bl)
    unlabelled = int(labelled["label"].isna().sum())
    logger.info(
        "Weak labels: %d positive / %d labelled (%.2f%%), %d unlabelled (no baseline, %.1f%%)",
        int(labelled["label"].fillna(0).sum()),
        int(labelled["label"].notna().sum()),
        100 * labelled["label"].mean(),
        unlabelled,
        100 * unlabelled / len(labelled),
    )

    predictor = train_predictor(
        obs, bl,
        temporal_cutoff=args.cutoff,
        test_fraction_of_zones=args.holdout_zones,
        calibrate=not args.no_calibrate,
    )

    path = save_predictor(predictor, args.out)
    card = model_card(predictor)

    print("\n" + "=" * 74)
    print("  AquaSentinel anomaly predictor -- model card")
    print("=" * 74)
    print(f"  selected model     : {card['selected_model']}")
    print(f"  trained at         : {card['trained_at']}")
    print(f"  train rows         : {card['n_train']} ({card['n_positive_train']} positive)")
    print(f"  temporal cutoff    : {card['temporal_cutoff']}")
    sizes = card["metrics"]["split_sizes"]
    print(f"  split sizes        : {sizes}")
    print(f"  train dates        : {card['metrics']['train_date_range']}")
    print(f"  test dates         : {card['metrics']['test_date_range']}")

    print("\n  -- candidate comparison (average precision) --")
    print(f"     {'model':18s} {'NEW ACQ':>8s} {'future':>8s} {'cold-zone':>10s}   <- NEW ACQ drives selection")
    for name, res in sorted(
        card["metrics"]["candidates"].items(), key=lambda kv: kv[1]["selection_score"], reverse=True
    ):
        na = res.get("new_acquisition")
        t = res["temporal"]
        u = res["unseen_zone"]
        nas = f"{na['average_precision']:.3f}" if na else "  n/a"
        us = f"{u['average_precision']:.3f}" if u else "   n/a"
        mark = " <-- selected" if name == card["selected_model"] else ""
        print(
            f"     {name:18s} {nas:>8s} {t['average_precision']:>8.3f} {us:>10s}{mark}"
        )

    sel = card["metrics"]["candidates"][card["selected_model"]]
    headline = sel.get("new_acquisition")
    print(f"\n  -- HEADLINE: brand-new acquisitions ({card['metrics']['split_sizes']['n_folds']}-fold GroupKFold "
          f"over {card['metrics']['split_sizes']['n_scenes']} scenes) --")
    if headline:
        print(f"    average precision : {headline['average_precision']:.4f}")
        print(f"    ROC AUC          : {headline['roc_auc']:.4f}")
        print(f"    precision         : {headline['precision']:.4f}")
        print(f"    recall            : {headline['recall']:.4f}")
        print(f"    F1                : {headline['f1']:.4f}")
        print(f"    test prevalence   : {headline['prevalence']:.4f}  (a random model scores ~this in precision)")
        print(f"    tp/fp/fn          : {headline['tp']}/{headline['fp']}/{headline['fn']}")
    else:
        print("    not computable (too few scenes/positives)")

    best = sel["temporal"]
    print("\n  -- secondary: held-out future dates --")
    print(f"    average precision : {best['average_precision']:.4f}")
    print(f"    ROC AUC          : {best['roc_auc']:.4f}")
    print(f"    precision         : {best['precision']:.4f}")
    print(f"    recall            : {best['recall']:.4f}")
    print(f"    tp/fp/fn          : {best['tp']}/{best['fp']}/{best['fn']}")

    unseen = sel["unseen_zone"]
    if unseen:
        print("\n  -- secondary: cold-start zones (INFLATED, shares dates with training) --")
        print(f"    average precision : {unseen['average_precision']:.4f}   <- do not quote this as generalisation")

    agree = card["metrics"]["rule_agreement"]
    print("\n  -- agreement with the rule that generated the labels --")
    print(f"    accuracy vs rule  : {agree['accuracy_vs_rule']:.4f}")
    print(f"    confirmed/over/missed: {agree['confirmed']}/{agree['over_called']}/{agree['missed']}"
          f"  of {agree['rule_positives']} rule positives")

    print("\n  -- feature importance (permutation, average precision) --")
    for feat, imp in list(card["feature_importance"].items())[:8]:
        bar = "#" * max(0, int(imp * 200))
        print(f"    {feat:16s} {imp:+.4f}  {bar}")

    print("\n  -- honesty constraints carried by this model --")
    for note in card["notes"]:
        print(f"    * {note}")
    print("=" * 74)
    print(f"  saved: {path}")
    print(f"  card : {os.path.splitext(path)[0]}_card.json")
    print("=" * 74 + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
