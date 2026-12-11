"""Precompute script: fetch real Sentinel-2 data for demo AOIs and build cached time series.

Run this script ONCE before the demo to populate the Parquet cache.
This mirrors GeoVisionAI's validated preset precomputation pattern.

Usage:
    python -m backend.scripts.precompute

Requires GEE authentication (earthengine authenticate) and quota.
"""

from __future__ import annotations

import os
import sys
from datetime import date, timedelta
from typing import Optional

import ee
import numpy as np
from shapely.geometry import shape

# Add backend to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.gee_client import initialize as gee_init
from backend.pipeline.ingestion import fetch_scenes, NoImageryError
from backend.pipeline.water_mask import (
    compute_water_mask_for_scene,
    create_zone_grid,
)
from backend.pipeline.indices import compute_all_indices, texture_anomaly_numpy
from backend.pipeline.geometry_store import ZoneGeometryStore, water_boundary_area_m2
from backend.pipeline.timeseries_store import TimeseriesStore, BaselineStore, Observation

# Demo AOI configurations matching DEMO_AOIS.md.
#
# `event_date` records the documented event these AOIs were chosen for. It is
# *not* a date you can point an alert at: no event here has a same-day
# acquisition in the cache, because Sentinel-2 revisits every ~5 days and cloud
# filtering removes scenes. The `baseline_end` comments below explain how far
# past each event the window was pushed to get usable imagery at all.
DEMO_AOIS = {
    "yamuna-delhi": {
        "name": "Yamuna River, Delhi (Kalindi Kunj)",
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [77.285, 28.545],
                [77.335, 28.545],
                [77.335, 28.585],
                [77.285, 28.585],
                [77.285, 28.545],
            ]],
        },
        "baseline_start": date(2022, 9, 1),
        # Extends PAST the event on purpose. Sentinel-2 revisits every 5 days, so
        # there is no scene on 2023-09-10 itself, and the nearest revisits
        # (09-06, 09-11) are cloudy at this AOI. The window originally ended on
        # the event date, which meant the cache stopped at 2023-09-01 and the
        # foam event was unobservable -> 0 alerts. Reaching 2023-10-31 pulls in
        # the first genuinely post-event clear scenes (09-21, 10-01, ...).
        "baseline_end": date(2023, 10, 31),
        "event_date": date(2023, 9, 10),
        "tiles": ["T43QPG", "T44QPE"],
    },
    "hussain-sagar": {
        "name": "Hussain Sagar Lake, Hyderabad",
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [78.465, 17.415],
                [78.505, 17.415],
                [78.505, 17.445],
                [78.465, 17.445],
                [78.465, 17.415],
            ]],
        },
        "baseline_start": date(2023, 1, 1),
        "baseline_end": date(2024, 4, 22),  # Up to the April 2024 bloom
        "event_date": date(2024, 4, 22),
        # NOTE: `tiles` was T44PLR, but the AOI as configured actually intersects
        # T43QHV and T44QKE — which is why the store holds 13,307 rows for
        # 7,007 unique (zone_id, date) pairs. Corrected here so the next reader
        # is not misled, but nothing reads this field: `fetch_scenes` filters by
        # geometry and the tiles are discovered, not declared. That is also why
        # (zone_id, date) is not a unique key -- see timeseries_store's docstring.
        "tiles": ["T43QHV", "T44QKE"],
    },
}

DATA_ROOT = os.environ.get("AQUASENTINEL_DATA_ROOT", "./data")

#: Per-zone pixel count below which an index is recorded as missing rather than
#: as a real value. Matches the threshold the original per-zone loop used.
MIN_PIXELS = 10


def _zone_feature_collection(zones: list[dict]) -> ee.FeatureCollection:
    """One EE feature per zone, tagged with its zone id.

    Passing the zones as a FeatureCollection lets Earth Engine do the zone
    reduction server-side in a single request. Doing it per zone costs one
    blocking HTTP round-trip per zone per index, which for the demo AOIs
    (478 zones x 3 indices x 42 scenes) is ~60,000 sequential requests.
    """
    return ee.FeatureCollection([
        ee.Feature(ee.Geometry(zone["polygon"]), {"zone_id": zone["id"]})
        for zone in zones
    ])


def _index_reducer() -> ee.Reducer:
    """mean + stdDev + count for every input band.

    ``sharedInputs=True`` makes each input band flow through the whole reducer
    chain once, producing ``<band>_mean``, ``<band>_stdDev`` and
    ``<band>_count`` for ndti/ndci/fai together.
    """
    return (
        ee.Reducer.mean()
        .combine(ee.Reducer.stdDev(), sharedInputs=True)
        .combine(ee.Reducer.count(), sharedInputs=True)
    )


def batch_reduce_zones(indices_img: ee.Image, zones: list[dict]) -> dict[str, dict]:
    """Reduce all indices over all zones in ONE call.

    Returns a mapping of zone_id -> the reducer's output properties for that
    zone. Zones with no valid pixels are simply absent from the mapping.
    """
    reduced = indices_img.reduceRegions(
        collection=_zone_feature_collection(zones),
        reducer=_index_reducer(),
        scale=10,
        # reduceRegions takes maxPixelsPerRegion (not reduceRegion's maxPixels)
        # and has no bestEffort flag: it is per-region best-effort by design.
        # tileScale shrinks the aggregation tile so 200 m cells don't exceed
        # the default tile memory limit.
        tileScale=4,
        maxPixelsPerRegion=int(1e9),
    )
    features = reduced.getInfo().get("features", [])
    return {
        f["properties"].get("zone_id"): f["properties"]
        for f in features
        if f.get("properties")
    }


def _value(props: dict, band: str) -> Optional[float]:
    """Mean for a band, or None when the zone had too few pixels.

    A zone that is mostly dry land must show as a gap, never as 0.0 -- the UI
    treats missing data as a visible gap by design.

    Earth Engine only prefixes the reducer output with the band name when the
    image has more than one band: reducing the 4-band `compute_all_indices`
    image yields `ndti_mean` / `ndti_count`, but reducing a single-band image
    yields a bare `mean` / `count`. Callers that reduce one band at a time (the
    texture-only backfill) therefore hit the unprefixed form, and a strict
    `f"{band}_mean"` lookup silently returns None for every zone -- which is
    exactly how the backfill first reported `filled=0` with zero failures.

    The unprefixed fallback is only taken when the property set carries no
    prefixed keys at all, so it can never be ambiguous about which band it
    belongs to.
    """
    prefixed_count = f"{band}_count"
    if prefixed_count in props:
        if (props.get(prefixed_count) or 0) < MIN_PIXELS:
            return None
        return props.get(f"{band}_mean")

    has_any_prefix = any(
        k.endswith(("_count", "_mean", "_stdDev")) for k in props
    )
    if not has_any_prefix and "mean" in props:
        if (props.get("count") or 0) < MIN_PIXELS:
            return None
        return props.get("mean")

    return None


def fetch_and_process_aoi(waterbody_id: str, config: dict) -> None:
    """Fetch all scenes for an AOI and build the time series cache."""
    print(f"\n{'='*60}")
    print(f"Processing {config['name']} ({waterbody_id})")
    print(f"{'='*60}")

    aoi_geom = ee.Geometry(config["geometry"])
    baseline_start = config["baseline_start"]
    baseline_end = config["baseline_end"]

    print(f"Fetching scenes from {baseline_start} to {baseline_end}...")

    try:
        scenes = fetch_scenes(aoi_geom, baseline_start, baseline_end, max_cloud_pct=30.0)
    except NoImageryError as e:
        print(f"ERROR: {e}")
        return

    print(f"Found {len(scenes)} scenes")

    # Process first scene to get water mask and create zone grid
    print("Computing water mask for first scene to establish zone grid...")
    first_scene = scenes[0]
    water_result = compute_water_mask_for_scene(first_scene, aoi_geom)
    print(f"  Scene: {water_result.scene_id}, Date: {water_result.scene_date}")
    print(f"  Otsu threshold: {water_result.otsu_threshold:.4f}")
    print(f"  Water fraction: {water_result.water_fraction:.2%}")

    # Create zone grid from the water boundary
    zones = create_zone_grid(water_result.boundary_geojson, cell_size_m=200)
    print(f"  Created {len(zones)} zones (200m cells)")

    if not zones:
        print("ERROR: No zones created - water body too small or not detected")
        return

    # Persist the zone grid + real water-body stats. Without this the polygons
    # are lost and /waterbodies/{id}/zones has nothing to serve.
    geometry_store = ZoneGeometryStore(DATA_ROOT + "/geometry")
    water_area = water_boundary_area_m2(water_result.boundary_geojson)
    geometry_store.save(
        waterbody_id,
        zones,
        reference_scene_id=water_result.scene_id,
        reference_scene_date=water_result.scene_date,
        otsu_threshold=water_result.otsu_threshold,
        water_fraction=water_result.water_fraction,
        water_area_m2=water_area,
    )
    print(f"  Saved zone geometry + water area {water_area/1e6:.3f} km^2 "
          f"to {DATA_ROOT}/geometry/wb={waterbody_id}/zones.geojson")

    # Initialize stores
    ts_store = TimeseriesStore(DATA_ROOT + "/timeseries")
    baseline_store = BaselineStore(DATA_ROOT + "/baselines")

    # Process each scene
    all_observations = []

    for i, scene in enumerate(scenes):
        scene_date = water_result.scene_date if i == 0 else get_scene_date(scene)
        scene_id = water_result.scene_id if i == 0 else get_scene_id(scene)

        print(f"  [{i+1}/{len(scenes)}] {scene_id} ({scene_date})")

        try:
            # Compute water mask for this scene
            wm_result = compute_water_mask_for_scene(scene, aoi_geom)

            # Compute spectral indices. All four (ndti, ndci, fai, texture_score)
            # are computed server-side and ride the same reduceRegions call.
            indices_img = compute_all_indices(scene, wm_result.water_mask)

            # Aggregate all four indices over all zones in a single
            # server-side call, then fan the result out locally.
            zone_props = batch_reduce_zones(indices_img, zones)
            for zone in zones:
                props = zone_props.get(zone["id"])
                if not props:
                    continue

                ndti = _value(props, "ndti")
                ndci = _value(props, "ndci")
                fai = _value(props, "fai")
                texture = _value(props, "texture_score")
                if ndti is None and ndci is None and fai is None:
                    continue

                # One observation per zone per scene, carrying all four
                # indices, rather than one row per index.
                all_observations.append(Observation(
                    waterbody_id=waterbody_id,
                    zone_id=zone["id"],
                    date=scene_date,
                    scene_id=scene_id,
                    ndti=ndti,
                    ndci=ndci,
                    fai=fai,
                    texture_score=texture,
                    cloud_pct=wm_result.water_fraction * 100,  # Approximate
                ))

        except Exception as e:
            print(f"    ERROR processing scene: {e}")
            continue

    # Save all observations
    if all_observations:
        print(f"Saving {len(all_observations)} zone-observations to Parquet...")
        ts_store.append(all_observations)
        print("Computing seasonal baselines...")
        recompute_baselines(waterbody_id, ts_store, baseline_store)

    print(f"Completed {waterbody_id}")


def recompute_baselines(
    waterbody_id: str,
    ts_store: TimeseriesStore,
    baseline_store: BaselineStore,
) -> int:
    """Recompute seasonal baselines for every zone already in the Parquet store.

    Split out of ``fetch_and_process_aoi`` so baselines can be rebuilt from the
    cache without re-fetching scenes from GEE (``--baselines-only``).
    """
    zone_ids = ts_store.get_all_zones(waterbody_id)
    if not zone_ids:
        print(f"  no cached zones for {waterbody_id}, skipping baselines")
        return 0
    for zone_id in zone_ids:
        df = ts_store.query(waterbody_id, zone_id)
        if not df.empty:
            baseline_store.compute_and_save(waterbody_id, df)
    print(f"  baselines computed for {len(zone_ids)} zones")
    return len(zone_ids)


def get_scene_date(img: ee.Image) -> date:
    timestamp = img.get("system:time_start").getInfo()
    return date.fromtimestamp(timestamp / 1000)


def get_scene_id(img: ee.Image) -> str:
    return img.get("system:index").getInfo()


def main(baselines_only: bool = False, force: bool = False):
    print("AquaSentinel Precompute Script")
    print("=" * 60)
    print("This will fetch REAL Sentinel-2 data from GEE for both demo AOIs")
    print("and build the cached Parquet time series store.")
    print()
    print("Requirements:")
    print("  - GEE authenticated (run: earthengine authenticate)")
    print("  - GEE project 'project-326ab593-31e9-43ed-8cd' accessible")
    print("  - Sufficient GEE quota for ~40 scenes x 2 AOIs")
    print()

    ts_store = TimeseriesStore(DATA_ROOT + "/timeseries")
    baseline_store = BaselineStore(DATA_ROOT + "/baselines")

    if baselines_only:
        # Rebuild baselines from the existing cache: no GEE calls, no quota,
        # seconds instead of minutes. Use after changing the baseline math.
        print("Baselines-only mode: recomputing from the existing Parquet cache.")
        print("(no GEE calls, no quota consumed)")
        print()
        for wb_id in DEMO_AOIS:
            print(f"Baselines for {wb_id}...")
            recompute_baselines(wb_id, ts_store, baseline_store)
        print("\n" + "=" * 60)
        print("BASELINES COMPLETE")
        print("=" * 60)
        return

    # Initialize GEE
    try:
        gee_init()
        print("GEE initialized successfully")
    except Exception as e:
        print(f"FAILED to initialize GEE: {e}")
        print("Run 'earthengine authenticate' first.")
        sys.exit(1)
    for wb_id, config in DEMO_AOIS.items():
        cached = ts_store.get_all_zones(wb_id)
        if cached and not force:
            # The store deduplicates on (waterbody_id, zone_id, date, scene_id),
            # so a refetch is idempotent -- but it still costs minutes of GEE
            # quota to recompute an AOI we already hold.
            print(f"Skipping {wb_id}: {len(cached)} zones already cached "
                  f"(use --force to refetch) — refreshing baselines instead")
            recompute_baselines(wb_id, ts_store, baseline_store)
            continue
        fetch_and_process_aoi(wb_id, config)

    print("\n" + "=" * 60)
    print("PRECOMPUTE COMPLETE")
    print("=" * 60)
    print(f"Data saved to: {DATA_ROOT}/timeseries/ and {DATA_ROOT}/baselines/")
    print("You can now run the demo backend with cached data.")


if __name__ == "__main__":
    # --baselines-only rebuilds baselines from the existing Parquet cache
    # without touching GEE. See main().
    main(baselines_only="--baselines-only" in sys.argv,
         force="--force" in sys.argv)