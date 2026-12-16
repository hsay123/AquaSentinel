# Local Development Notes

## Repo layout

- `backend/` — FastAPI app, pipeline, scripts, tests.
- `frontend/` — React + Vite dashboard.
- `data/` — local cache/artifacts (mostly derived/regenerable).
- `docs/` — operational and reference documentation.

## Backend (dev)

Run from `AquaSentinel/` root:

```bash
source venv/bin/activate
uvicorn backend.main:app --reload --port 8000
```

Useful endpoints:
- `http://localhost:8000/health`
- `http://localhost:8000/docs`
- `http://localhost:8000/gee/status`

## Frontend (dev)

```bash
cd frontend
npm run dev
```

Vite proxies `/api/*` to the backend (see `frontend/vite.config.js`).

## Common scripts

```bash
python -m backend.scripts.precompute          # build cache (needs GEE)
python -m backend.scripts.backfill_texture    # fill missing texture_score
python -m backend.scripts.train_predictor     # train local model from cache
```

## Safety

- Do not commit `.env` or GEE keys.
- Prefer cached demo mode for demos.
- Avoid running precompute/backfill/training during a live demo.
