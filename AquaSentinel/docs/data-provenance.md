# Data Provenance & Limitations

AquaSentinel is designed to make data provenance inspectable. This page states what is real, what is derived, and what must not be claimed.

## What is real

- **Satellite observations** come from Sentinel-2 L2A via Google Earth Engine when ingested.
- **Stored observations** in `data/timeseries/` are cached real scene-derived values (not synthetic).
- **Scene IDs/dates** shown by the API/UI identify the underlying acquisitions.
- **Missing data** (gaps / nulls) is real absence of usable observation (e.g., cloud cover, insufficient water pixels). It is not interpolated.

## What is derived

- **Indices** (NDTI, NDCI, FAI, texture score) are computed from scene bands.
- **Baselines** are computed per zone/index/calendar month from historical observations.
- **Anomalies/alerts** are computed from z-scores and (where available) Isolation Forest.
- **Explanations** are template-grounded text filled from computed values; optional LLM polish must not add facts.
- **Prediction scores** are model outputs trained on the rule's labels (see below).

## Prediction caveat (important)

The supervised predictor is **rule distillation + generalization**, not independent proof of contamination.
- Labels come from the existing `|z| > 2` rule.
- It can score rows the rule cannot score (e.g., missing baseline) and provide probabilities.
- It must **not** be presented as confirming pollution, toxicity, or a specific contaminant.

Read [../PREDICTION.md](../PREDICTION.md) before quoting model metrics.

## Known limitations

- Optical satellite signals cannot measure chemical contaminants directly (no pH/heavy metals/E. coli).
- Cloud cover and revisit cadence create temporal gaps.
- Some zones/scenes have insufficient pixels for an index (null value).
- Event narratives in demo docs may not have same-day acquisitions in cache; only claim dates present in cached data.
- "Live" mode depends on GEE availability/quota/credentials.

## How to speak about results (safe wording)

Use:
- "statistically unusual relative to this zone's seasonal baseline"
- "consistent with elevated chlorophyll/turbidity/surface disturbance (optical signal)"
- "prioritize for ground investigation"

Do not use:
- "toxic", "sewage confirmed", "industrial discharge confirmed", "unsafe to drink" (unless backed by external lab evidence, which this system does not produce)
