# FAQ

## Is this real satellite data?
Yes, when ingested from GEE it uses Sentinel-2 L2A observations. The demo path serves cached real observations from Parquet files.

## Does an alert mean the water is toxic?
No. Alerts indicate optically observable anomalies relative to baseline. They are triage signals for ground investigation, not lab confirmation.

## Why are there gaps in charts?
Cloud cover, revisit cadence, or insufficient water pixels can leave no usable observation for a date. Gaps are shown as missing data, not interpolated.

## Why is `texture_score` null?
Either the cache predates texture computation (run `python -m backend.scripts.backfill_texture`) or the scene had too few valid water pixels for that zone.

## Can the prediction model detect contamination the rule missed?
Not reliably as "new contamination." It is trained on the rule's labels (rule distillation). Its main value is scoring rows the rule cannot score and providing probabilities.

## Do I need GEE to run the demo?
No, not if the local cache is already present. GEE is needed for live ingest/precompute.

## Where do I start?
See [README.md](../README.md) and [SETUP.md](../SETUP.md).
