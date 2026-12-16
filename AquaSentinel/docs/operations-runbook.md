# Operations Runbook

This runbook covers the normal local/demo operation of AquaSentinel. It is intentionally conservative: it favors reproducible cached-demo behavior over live network dependence.

## Preconditions

- Run commands from the `AquaSentinel/` repository root.
- Python virtual environment is created and dependencies are installed.
- Frontend dependencies are installed (`frontend/node_modules` exists).
- `.env` is configured for the intended mode (cached demo or live GEE).
- The GEE service-account key exists at the path referenced by `GEE_SERVICE_ACCOUNT_KEY_PATH` when live mode is needed.

## Start (cached demo)

Use this for judging/demo reliability.

1. Start backend:
   ```bash
   source venv/bin/activate
   uvicorn backend.main:app --reload --port 8000
   ```
2. Start frontend:
   ```bash
   cd frontend
   npm run dev
   ```
3. Confirm health:
   - Backend: `http://localhost:8000/health` returns `{"status":"ok"}`.
   - Frontend: `http://localhost:5173` loads.
   - UI header shows `GEE Connected` when GEE is configured; cached data can still be viewed without live calls.

## Build/rebuild local cache

Only run when you need fresh cached data and have valid GEE access.

```bash
source venv/bin/activate
python -m backend.scripts.precompute
```

Notes:
- This calls Google Earth Engine and can take several minutes.
- It writes Parquet baselines/timeseries under `data/`.
- Do not run it during a demo unless you are intentionally rebuilding data.

## Backfill texture (cache repair)

If an older cache has `texture_score` missing/null:

```bash
source venv/bin/activate
python -m backend.scripts.backfill_texture
```

## Train prediction model

```bash
source venv/bin/activate
python -m backend.scripts.train_predictor
```

This reads local Parquet cache only (no GEE calls) and writes model artifacts under `data/models/`.

## Health checks

- API root: `GET /` should report `"status": "running"`.
- Health: `GET /health`.
- GEE status: `GET /gee/status` (reports configured/connected reason).
- Water bodies: `GET /waterbodies` should list demo AOIs.

## Safe shutdown

- Stop frontend (`Ctrl+C` in frontend terminal).
- Stop backend (`Ctrl+C` in backend terminal).
- Do not delete `data/` unless you intend to rebuild caches.

## What not to do during a demo

- Do not re-run precompute/backfill/training.
- Do not edit `.env` or replace credentials.
- Do not start uvicorn from `backend/` directory; use repo root.
- Do not claim live GEE results unless the UI/status endpoint confirms connection.
