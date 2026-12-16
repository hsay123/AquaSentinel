# Data Model

This is a high-level summary of the data AquaSentinel stores and serves. The implementation lives under `backend/pipeline/` and `backend/routers/`.

## Core entities

### Water body
Represents a monitored AOI (area of interest).
- `id` (string, stable slug, e.g. `yamuna-delhi`)
- `name`
- `aoi_geojson` (polygon)
- metadata used for demo/UI

### Zone
A grid cell within a water body used for aggregation.
- `zone_id` (unique within a water body)
- `waterbody_id`
- geometry/centroid (where available)

**Important:** `zone_id` is not globally unique; joins must include `waterbody_id`.

### Observation (time-series row)
One row per zone per acquisition (scene).

Key fields (see `timeseries_store.py` schema):
- `waterbody_id`
- `zone_id`
- `date`
- `scene_id`
- `ndti`, `ndci`, `fai`, `texture_score` (nullable)
- `cloud_pct`

**Key:** `(waterbody_id, zone_id, date, scene_id)`. `scene_id` matters because a water body can intersect multiple Sentinel-2 tiles on the same date.

### Baseline
Per-zone, per-index, per-calendar-month baseline.
- `waterbody_id`, `zone_id`, `index_name`, `month`
- `mean`, `std`, `n_samples`

Used by z-score anomaly detection. Insufficient history means no baseline (not a fake baseline).

### Alert
Derived from anomaly detection/fusion.
- identity: `id`, `waterbody_id`, `zone_id`, `date`, `scene_id`
- indicators: value, baseline mean/std, z-score
- `severity` (numeric)
- `confidence` (`high` / `needs_review` / none)
- `explanation` (template-grounded text)
- evidence references (before/after/render paths where available)

## Storage layout

- `data/timeseries/` — Parquet observations (partitioned by water body)
- `data/baselines/` — Parquet baselines
- `data/renders/` / `data/composites/` — derived imagery (regenerable)
- `data/models/` — trained prediction artifacts (regenerable)

See [data-provenance.md](data-provenance.md) for what is real vs derived.
