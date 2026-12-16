# Demo Checklist

Use this for a stable, judge-safe demo. Prefer cached data.

## Before the demo

- [ ] Repo is on the intended commit/branch (`git status` clean).
- [ ] `.env` exists (if live GEE status is needed) and key file is present.
- [ ] Cache exists: `data/timeseries/` and `data/baselines/` contain demo AOIs.
- [ ] Backend starts from repo root: `uvicorn backend.main:app --reload --port 8000`.
- [ ] Frontend starts: `cd frontend && npm run dev`.
- [ ] `GET /health` returns ok.
- [ ] `GET /waterbodies` shows expected AOIs.

## During the demo (safe script)

- [ ] Open dashboard and show the two water bodies.
- [ ] Use real cached dates/zones shown by the UI (do not claim unobserved event dates).
- [ ] Open a time-series chart and point out baseline band + flagged point.
- [ ] Open an alert and read the template explanation (indicator, sigma, zone, month).
- [ ] State the boundary: optical anomaly triage, not lab confirmation.

## Talking points (honest)

- [ ] Data is real Sentinel-2-derived cache; scene IDs/dates are visible.
- [ ] Gaps mean no clean/usable scene (not interpolation).
- [ ] Model scores are rule-distilled probabilities, not contaminant proof.

## Avoid

- [ ] Do not run precompute/backfill/training live.
- [ ] Do not claim a documented event is detected unless that exact date/scene is in cache.
- [ ] Do not claim toxicity/chemical composition from optical indices.
