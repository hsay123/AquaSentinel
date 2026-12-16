# Testing Guide

## Prerequisites

```bash
cd /path/to/AquaSentinel
source venv/bin/activate
```

## Unit tests (no GEE, no cache required)

```bash
venv/bin/python -m pytest backend/tests/test_indices.py \
  backend/tests/test_timeseries_store.py \
  backend/tests/test_prediction.py -v
```

## Integration tests (require precomputed cache)

These read from `data/timeseries/` and `data/baselines/`.

```bash
venv/bin/python -m pytest backend/tests/test_integration.py -v
```

## Run all tests

```bash
venv/bin/python -m pytest backend/tests/ -q
```

## Notes

- The `integration` marker is registered in `pytest.ini`.
- Integration tests are designed around real cached coverage; if cache coverage changes, update tests/docs intentionally (do not loosen assertions to hide data drift).
- Warnings from scikit-learn during some tests may appear; failures are what matter.
