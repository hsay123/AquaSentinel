"""Backfill `texture_score` into the existing Parquet cache.

    python -m backend.scripts.backfill_texture
    python -m backend.scripts.backfill_texture --waterbody yamuna-delhi
    python -m backend.scripts.backfill_texture --dry-run

WHY THIS EXISTS
---------------
`precompute.py` stored `texture_score=None` for every observation, with a
comment saying the band would be "computed locally in the pipeline". It never
was. Two things were silently broken as a result:

  * `anomaly.train_isolation_forest` requires all four index columns, so it
    returned None for every zone and the multivariate "needs review" branch of
    the alert fusion was unreachable.
  * The README's "4 spectral indices" claim was really three.

`indices.texture_anomaly` now computes the band server-side, so a fresh
`precompute` run populates it. This script exists for the case where you cannot
afford to re-ingest everything: it recomputes ONLY the texture band for scenes
already in the cache and merges it in, leaving ndti/ndci/fai/cloud_pct exactly
as they were.

It reuses `TimeseriesStore.append`, which de-duplicates on
(waterbody_id, zone_id, date, scene_id) keeping the latest row, so re-running is
idempotent.

COST. One `reduceRegions` per scene per water body, plus a scene fetch. That is
~110 calls for the shipped demo AOIs versus the ~330 that a full precompute
would make. Still, it is a real GEE quota spend -- hence --dry-run and
--limit.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections import defaultdict
from typing import Optional

import ee
import pandas as pd

from backend.gee_client import initialize as gee_init
from backend.pipeline.ingestion import fetch_scene_by_id
from backend.pipeline.water_mask import compute_water_mask_for_scene
from backend.pipeline.indices import texture_anomaly
from backend.pipeline.geometry_store import ZoneGeometryStore
from backend.pipeline.timeseries_store import TimeseriesStore, BaselineStore, Observation
from backend.scripts.precompute import (
    DEMO_AOIS,
    batch_reduce_zones,
    recompute_baselines,
    _value,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger("backfill_texture")

DATA_ROOT = os.environ.get("AQUASENTINEL_DATA_ROOT", "./data")


def load_existing() -> pd.DataFrame:
    """Every cached observation, with the date column coerced to datetime."""
    frames = []
    for path in sorted(
        __import__("pathlib").Path(DATA_ROOT, "timeseries").glob("wb=*/zone=*.parquet")
    ):
        import pyarrow.parquet as pq

        frames.append(pq.read_table(path).to_pandas())
    if not frames:
        raise SystemExit(
            f"No observations under {DATA_ROOT}/timeseries. "
            "Run: python -m backend.scripts.precompute"
        )
    df = pd.concat(frames, ignore_index=True)
    df["date"] = pd.to_datetime(df["date"])
    return df


def backfill_waterbody(
    waterbody_id: str,
    existing: pd.DataFrame,
    ts_store: TimeseriesStore,
    geometry_store: ZoneGeometryStore,
    dry_run: bool = False,
    limit: Optional[int] = None,
) -> dict:
    """Recompute and merge texture for one water body."""
    config = DEMO_AOIS.get(waterbody_id)
    if config is None:
        raise SystemExit(f"Unknown demo AOI {waterbody_id!r}; have {sorted(DEMO_AOIS)}")

    aoi_geom = ee.Geometry(config["geometry"])
    # ZoneGeometryStore.load() returns the whole payload dict; the zone list
    # lives under its "zones" key.
    payload = geometry_store.load(waterbody_id)
    zones = (payload or {}).get("zones") or []
    if not zones:
        raise SystemExit(
            f"No saved zone grid for {waterbody_id}. Run precompute first so the "
            "geometry store exists."
        )

    rows = existing[existing["waterbody_id"] == waterbody_id]
    # One entry per acquisition. scene_id is the reliable key; (zone_id, date) is
    # not unique for multi-tile AOIs like hussain-sagar.
    scenes = sorted(rows["scene_id"].dropna().unique())
    if limit:
        scenes = scenes[:limit]

    logger.info(
        "%s: %d observations, %d distinct scenes, %d zones",
        waterbody_id, len(rows), len(scenes), len(zones),
    )

    # Which zones actually have an observation in this scene, so we do not ask
    # GEE to reduce 366 zones when the scene only ever produced 40 rows.
    zones_by_scene = {
        sid: grp["zone_id"].unique().tolist()
        for sid, grp in rows.groupby("scene_id")
    }

    filled = 0
    still_empty = 0
    written: list[Observation] = []
    failures: list[tuple[str, str]] = []

    for i, scene_id in enumerate(scenes, 1):
        zone_ids = zones_by_scene.get(scene_id, [])
        if not zone_ids:
            continue
        wanted = set(zone_ids)
        scene_zones = [z for z in zones if z["id"] in wanted]

        try:
            img = fetch_scene_by_id(scene_id, aoi_geom)
            wm = compute_water_mask_for_scene(img, aoi_geom)
            tex_img = texture_anomaly(img, wm.water_mask)
            props_by_zone = batch_reduce_zones(tex_img, scene_zones)
        except Exception as exc:
            logger.warning("  [%d/%d] %s FAILED: %s", i, len(scenes), scene_id, exc)
            failures.append((scene_id, str(exc)))
            continue

        scene_rows = rows[rows["scene_id"] == scene_id]
        for _, row in scene_rows.iterrows():
            props = props_by_zone.get(row["zone_id"])
            texture = _value(props, "texture_score") if props else None
            if texture is None:
                still_empty += 1
            else:
                filled += 1
            # Carry the existing indices through untouched -- this script only
            # ever adds texture, it must never rewrite a computed value.
            written.append(Observation(
                waterbody_id=waterbody_id,
                zone_id=row["zone_id"],
                date=row["date"].date(),
                scene_id=scene_id,
                ndti=None if pd.isna(row.get("ndti")) else float(row["ndti"]),
                ndci=None if pd.isna(row.get("ndci")) else float(row["ndci"]),
                fai=None if pd.isna(row.get("fai")) else float(row["fai"]),
                texture_score=None if texture is None else float(texture),
                cloud_pct=(
                    None if pd.isna(row.get("cloud_pct")) else float(row["cloud_pct"])
                ),
            ))

        if i % 10 == 0 or i == len(scenes):
            logger.info(
                "  [%d/%d] %s  filled=%d still_empty=%d",
                i, len(scenes), scene_id, filled, still_empty,
            )

    result = {
        "waterbody_id": waterbody_id,
        "scenes": len(scenes),
        "observations": len(written),
        "filled": filled,
        "still_empty": still_empty,
        "failures": failures,
    }

    if dry_run:
        logger.info("[dry-run] would write %d rows for %s", len(written), waterbody_id)
        return result

    if written:
        ts_store.append(written)
        logger.info("Wrote %d rows to the store", len(written))
        # texture_score now has data, so new per-zone/month baselines appear for
        # it. Without this the z-score for texture would never resolve.
        recompute_baselines(waterbody_id, ts_store, BaselineStore(f"{DATA_ROOT}/baselines"))
        logger.info("Recomputed seasonal baselines (now including texture_score)")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--waterbody", help="Limit to one water body id")
    parser.add_argument("--dry-run", action="store_true", help="Report, write nothing")
    parser.add_argument("--limit", type=int, help="Only process the first N scenes")
    args = parser.parse_args(argv)

    gee_init()
    existing = load_existing()
    ts_store = TimeseriesStore(f"{DATA_ROOT}/timeseries")
    geometry_store = ZoneGeometryStore(f"{DATA_ROOT}/geometry")

    targets = [args.waterbody] if args.waterbody else sorted(existing["waterbody_id"].unique())

    results = []
    for wb in targets:
        results.append(
            backfill_waterbody(
                wb, existing, ts_store, geometry_store,
                dry_run=args.dry_run, limit=args.limit,
            )
        )

    print("\n" + "=" * 70)
    print("  texture_score backfill summary")
    print("=" * 70)
    for r in results:
        pct = 100 * r["filled"] / max(1, r["observations"])
        print(
            f"  {r['waterbody_id']:16s} scenes={r['scenes']:4d} rows={r['observations']:6d} "
            f"filled={r['filled']:6d} ({pct:5.1f}%) still_empty={r['still_empty']:5d} "
            f"failures={len(r['failures'])}"
        )
        for scene_id, err in r["failures"][:3]:
            print(f"      ! {scene_id}: {err[:100]}")
    if args.dry_run:
        print("\n  DRY RUN -- nothing was written.")
    else:
        print("\n  Next: python -m backend.scripts.train_predictor")
        print("  texture_score is now populated, so re-run the predictor training")
        print("  if you want the model to use the fourth index.")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
