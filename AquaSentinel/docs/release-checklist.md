# Release / Demo Release Checklist

## Code & tests

- [ ] Working tree clean.
- [ ] `venv/bin/python -m pytest backend/tests/ -q` passes.
- [ ] No unintended data files staged (`git status`).

## Data / model artifacts

- [ ] Demo cache present (`data/timeseries/`, `data/baselines/`) if demo relies on cache.
- [ ] If texture schema/logic changed, backfill or rebuild cache intentionally.
- [ ] If prediction code changed, retrain model and update [../PREDICTION.md](../PREDICTION.md) metrics.
- [ ] Do not commit large derived artifacts unless explicitly required.

## Docs

- [ ] README reflects current commands/endpoints.
- [ ] Setup/troubleshooting matches actual behavior.
- [ ] Demo script references dates/zones that exist in cache.
- [ ] Provenance/caveat language remains honest.

## Security

- [ ] No `.env`, keys, tokens, or credentials in git history/staged files.
- [ ] `.gitignore` still covers secrets and generated data.

## Smoke test

- [ ] Backend starts from repo root.
- [ ] Frontend starts and loads water bodies.
- [ ] `/health` and `/waterbodies` respond.
- [ ] A known zone chart renders with real dates.
