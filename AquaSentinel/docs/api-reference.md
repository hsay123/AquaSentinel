# API Reference (Summary)

Base URL (local): `http://localhost:8000`

The backend is FastAPI. Interactive schema is also available at `/docs` (Swagger UI) and `/openapi.json` when the backend is running.

## Core

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Service info and endpoint list |
| GET | `/health` | Basic health check |
| GET | `/gee/status` | GEE configuration/connection status |

## Water bodies

| Method | Path | Purpose |
|---|---|---|
| GET | `/waterbodies` | List monitored water bodies |
| GET | `/waterbodies/{id}` | Water body details + summary stats |
| GET | `/waterbodies/{id}/zones` | Zone grid geometry/metadata |
| GET | `/waterbodies/{id}/timeseries?zone_id=&index=&start=&end=` | Time series for a zone/index |
| GET | `/waterbodies/{id}/stats` | Aggregate stats for a water body |

## Alerts

| Method | Path | Purpose |
|---|---|---|
| GET | `/alerts?waterbody_id=&since=&min_severity=` | Alert feed |
| GET | `/alerts/{id}/evidence` | Evidence metadata/images for an alert |

## Ingest / renders

| Method | Path | Purpose |
|---|---|---|
| POST | `/ingest/run` | Run ingest (demo/cache mode or live mode depending on params/config) |
| GET/POST | `/renders/...` | Render endpoints for derived map imagery (see `/docs`) |

## Prediction

| Method | Path | Purpose |
|---|---|---|
| GET | `/predict/model` | Model card / metadata for the anomaly predictor |
| POST | `/predict/score` | Score observations (send a full acquisition for scene context) |
| GET | `/predict/waterbody/{id}` | Score cached observations for a water body |
| GET | `/predict/zone/{id}/{zone_id}` | Per-date anomaly probabilities for one zone |

## Notes

- Prefer the cached demo path for judging/reproducibility.
- Missing data is expected when cloud cover removes scenes; the API should not invent values.
- For prediction interpretation, read [../PREDICTION.md](../PREDICTION.md) first.
