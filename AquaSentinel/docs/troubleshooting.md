# Troubleshooting

## Backend won't start: `ModuleNotFoundError: No module named 'backend'`

**Cause:** uvicorn started from the wrong directory or venv not active.

**Fix:**
```bash
cd /path/to/AquaSentinel
source venv/bin/activate
uvicorn backend.main:app --reload --port 8000
```

## Frontend shows "Failed to load waterbodies" / API errors

**Cause:** backend is not running or not on port 8000.

**Fix:**
- Confirm backend is up: `curl http://localhost:8000/health`
- Confirm frontend proxy target (`frontend/vite.config.js`) points to the backend origin.
- If backend uses a different port, set `VITE_BACKEND_ORIGIN` accordingly.

## Header does not show `GEE Connected`

**Cause:** missing/invalid GEE config or key.

**Fix:**
- Check `.env` has `GEE_SERVICE_ACCOUNT_EMAIL` and `GEE_SERVICE_ACCOUNT_KEY_PATH`.
- Ensure the JSON key file exists at that path.
- Check `GET /gee/status` for the specific reason.
- For cached demos, the app can still serve cached data; avoid live ingest.

## `python -m backend.scripts.precompute` fails

**Cause:** no valid GEE credentials/network access, or wrong working directory.

**Fix:**
- Run from `AquaSentinel/` root with venv active.
- Verify `GET /gee/status` or run the setup check script.
- Confirm the service account has Earth Engine access.

## No alerts / empty charts

**Cause:** cache not built, wrong waterbody/date range, or data gaps.

**Fix:**
- Build cache: `python -m backend.scripts.precompute`.
- Confirm Parquet files exist under `data/timeseries/` and `data/baselines/`.
- Remember gaps are expected when no clean scene exists; missing data is not interpolated.

## Texture score is null

**Cause:** cache predates texture computation.

**Fix:**
```bash
python -m backend.scripts.backfill_texture
```
This recomputes texture only and merges into the existing cache.

## Prediction endpoint returns model unavailable

**Cause:** model artifact not trained.

**Fix:**
```bash
python -m backend.scripts.train_predictor
```
Then retry `GET /predict/model`.

## Tests fail with missing cache / integration issues

**Cause:** integration tests expect the precomputed cache.

**Fix:**
- Run unit tests only (no cache/GEE): see [testing-guide.md](testing-guide.md).
- For integration tests, ensure `data/timeseries` and `data/baselines` are present.

## Windows command differences

Use the PowerShell equivalents from [SETUP.md](../SETUP.md):
- `venv\Scripts\activate`
- `.\setup.ps1`
