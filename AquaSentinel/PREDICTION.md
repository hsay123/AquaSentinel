# Supervised Anomaly Prediction

`backend/pipeline/prediction.py` adds a **pooled classifier** that scores any
Sentinel-2 observation with a calibrated probability of being anomalous.

```bash
python -m backend.scripts.train_predictor     # ~2 min, no GEE calls
```

Outputs `data/models/anomaly_classifier.joblib` + `..._card.json`.

---

## Answer to "can this model predict?"

**Partly. Read this section before quoting any number.**

The existing model (`anomaly.py`) is a **retrospective rule**, not a predictor.
It z-scores an observation against a per-zone, per-calendar-month baseline and
fires at `|z| > 2`. It cannot forecast anything, and on the shipped cache it
cannot even see everything that already happened.

Three measured facts define what is possible:

| Fact (24,619 real observations, 833 zone-scopes) | Consequence |
|---|---|
| Per-zone history is **median 4 rows** (hussain-sagar) / **21** (yamuna) | Per-zone forecasting (ARIMA/LSTM/Prophet) is **not viable** |
| `texture_score` is **100% null** (0/24,619) | `train_isolation_forest()` requires all 4 features → returns `None` **always**. The IF branch is dead code. |
| **11.4%** of rows (2,795) have no usable baseline | The `\|z\|>2` rule returns `None` and silently drops them |

So the viable prediction target is **not** "what will the index be next month".
It is: **"how anomalous is this observation, scored blind, with a probability"** —
pooled across all zones, needing no per-zone history.

---

## What the model is (and is not)

**Labels are the rule's own output.** The classifier is trained against the
`|z| > 2` rule, so it is **rule distillation + generalization**. It is *not* an
independent discoverer of contamination, and it cannot surface a contaminant the
rule never saw.

Its defensible value is narrow and real:

1. **Coverage** — it scores the 11.4% of rows where the rule abstains.
2. **Calibration** — a probability instead of a boolean, for severity ranking.
3. **Speed** — one batched `predict_proba` instead of per-row Parquet reads.

On any row where the rule *can* compute a z-score, the rule is a perfect
classifier by construction, so **the model can only ever imitate it there**
(measured agreement: 99.2%). Do not present it as more accurate than the rule.

> **Honest limitation:** the coverage claim is thinner than it sounds. Of the
> 2,795 blind-spot observations, the model flags only **4** at `p ≥ 0.5`. Those
> rows skew genuinely low-signal, so `p ≈ 0` is arguably *correct* — the value is
> turning "unknown" into "confidently normal", not finding missed events. The
> API reports `predicted_from_blind_spot` so this stays visible rather than
> implied.

---

## Measured performance

Headline metric is **5-fold GroupKFold over (water body, date)** — every test
scene is an acquisition the model has never seen in any form. That is the
deployment scenario: a new Sentinel-2 pass arrives, every zone is scored blind.

**Current (retrained after the texture backfill, all four indices):**

| Split | Average precision | Precision | Recall | ROC AUC |
|---|---|---|---|---|
| **New acquisition (quote this)** | **0.357** | **0.508** | 0.268 | 0.856 |
| Held-out future dates | 0.273 | 0.397 | 0.273 | 0.760 |
| Cold-start zones | 0.670 | — | — | — |

Test prevalence is **5.58%**, so precision 0.508 is **~9× lift over random**.
Recall 0.268 is modest: the model finds about a quarter of rule positives while
roughly doubling the false-alarm count.

**Do not quote the cold-start number.** Those held-out zones come from the *same
dates* as training, and date identity alone reaches AP 0.356 on this cache — the
split flatters the model. It is reported for interest only.

### Before the texture backfill (3 indices)

Kept for comparison, and because the date-fingerprinting note below quotes
figures from this run.

| Split | Average precision | Precision | Recall | ROC AUC |
|---|---|---|---|---|
| New acquisition | 0.297 | 0.514 | 0.272 | 0.820 |
| Held-out future dates | 0.168 | 0.300 | 0.142 | 0.713 |
| Cold-start zones | 0.684 | — | — | — |

At 3.65% prevalence, precision 0.514 was ~14× lift. So adding `texture_score`
moved headline AP **0.297 → 0.357** and future-date AP **0.168 → 0.273**, while
prevalence rose (the rule flags more now that a fourth index is scored) which is
why the *lift* multiple went down. The absolute discrimination improved; the
ratio to a random baseline did not, because the bar moved with it.

Permutation importance now ranks `texture_score` 5th (+0.286) and
`texture_score_scene_z` 7th (+0.240) — it is a real contributor, not a
tie-breaker. Rule agreement moved from 0.9917 to 0.9904 (563 confirmed / 59
over-called / 54 missed of 617 positives), i.e. essentially unchanged.

---

## Three failure modes this design had to fix

All three were found by measuring, and all are guarded by tests.

**1. Date fingerprinting.** The first version used day-of-year. A classifier
given *nothing but the acquisition date identity* scored **AP 0.356** — higher
than the full spectral model managed on future dates (0.225). With only 110
distinct dates, day-of-year is a date fingerprint, and labels are strongly
scene-clustered: 7 of 106 scenes carry >20% of all positives, and
hussain-sagar 2023-02-07 fires on **35 of 56 zones**.

Fix: calendar features are **month-resolution** (`month_sin`/`month_cos`), and
the headline split groups by scene. See `MONTH_FEATURE_NOTE` in the module.

**2. Circular labels.** Because the label is the rule's output, feeding z-scores
in as features would let the model trivially reconstruct its own label. Baseline
z-scores are used for **labels only**; `*_scene_z` (computed from the same
acquisition) is the legitimate substitute. Guarded by
`test_features_exclude_z_scores_and_baseline_statistics`.

**3. `zone_id` collides across water bodies.** Zone ids are per-water-body
(`zone_0` exists in both AOIs), so any join or z-score computation keyed on
`zone_id` alone silently mixes the two lakes. An early audit of this cache did
exactly that and produced 1000σ+ deviations and a 46% flag rate for
hussain-sagar — both artifacts, not findings. Scored correctly per water body
the largest deviation in the entire cache is **|z| = 3.7**. Always carry
`waterbody_id` through a join, and `scene_id` as well (see the multi-tile note).

---

## The feature that makes cold-start possible

`add_scene_relative_features` computes, for each acquisition, the median and MAD
of every index across all zones, then each zone's deviation from that scene
median:

```
ndti_scene_z = (ndti − median(ndti | same water body, same date)) / (1.4826 × MAD)
```

This answers *"is this zone unusual relative to the rest of the water body on the
same day?"* using only that day's imagery — **no history, no baseline**. MAD is
scaled by 1.4826 so it estimates the same quantity as σ.

Scenes with fewer than 8 zones get their scene z dropped rather than a
meaningless one from a 2-point cross-section.

Feature importance (permutation, on the training slice):

| Feature | Importance |
|---|---|
| `ndti` | +0.671 |
| `algae_dominance` (`fai − ndci`) | +0.556 |
| `cloud_pct` | +0.520 |
| `turbidity_ratio` (`ndti / ndci`) | +0.475 |
| `month_cos` | +0.447 |
| `ndci_scene_z` | +0.289 |

---

## API

| Method | Path | Description |
|---|---|---|
| GET | `/predict/model` | Model card: metrics, importance, honesty constraints. Explains *why* scores are unavailable if untrained. |
| POST | `/predict/score` | Score a batch. Send a whole acquisition to get scene context. |
| POST | `/predict/score/one` | Score a single observation. |
| GET | `/predict/waterbody/{id}` | Score all cached observations; reports `rule_scored` vs `rule_blind` per row. |
| GET | `/predict/zone/{id}/{zone_id}` | Per-date probabilities for charting. |

```bash
curl -s localhost:8000/predict/model | jq '.metrics.headline_metric'
curl -s "localhost:8000/predict/waterbody/yamuna-delhi?threshold=0.3" | jq '.coverage'
```

---

## Data-model gotcha: `(zone_id, date)` is not a key

**hussain-sagar straddles two Sentinel-2 tiles** (`T43QHV` and `T44QKE`), so the
store legitimately holds two observations per `(zone_id, date)` with different
viewing geometry — 7,017 unique pairs become 13,307 rows.

Joining on `(zone_id, date)` alone fans out to 25,887 rows and reports ~2×
coverage. **Always include `scene_id`.** The router uses
`validate="one_to_one"` to make this fail loudly if it regresses.

Related: the module docstring in `timeseries_store.py` used to claim the store
is "keyed by (waterbody_id, zone_id, date) — one row per zone per scene date".
That was wrong for multi-tile AOIs; the docstring is now corrected, but the
per-zone monthly baselines in `BaselineStore` still blend both tiles because the
baseline key has no `scene_id`.

A third, separate collision: **`zone_id` alone is not unique across water
bodies** either. `zone_0` exists in both demo AOIs, so a join or z-score keyed
on `zone_id` alone mixes the Yamuna with Hussain Sagar. Carry `waterbody_id`
through every join.

---

## Known data problems found while building this

Not introduced here; they limit what any model can claim.

### Fixed

1. **`texture_score` was never computed.** `precompute.py` stored
   `texture_score=None` for all 24,619 rows behind a "computed locally in the
   pipeline" comment that referred to nothing. Implemented as
   `indices.texture_anomaly` (server-side Sobel on Rec. 601 luminance) so it
   rides the same `reduceRegions` call as the spectral indices. Verified against
   the numpy implementation on a real Sentinel-2 scene: **ratio 1.0039,
   correlation 0.9940**. The cache has since been backfilled:
   **24,619/24,619 rows populated (100%)**, 0 failures across 168 scenes.

   Two bugs were found while verifying, both of which had produced silently
   wrong numbers rather than errors:

   - `ee.Kernel.fixed(..., normalize=True)` divides by the **sum** of the
     kernel weights, and both Sobel kernels sum to exactly zero. The band came
     out ~0.26× the numpy value. Fix: `normalize=False`.
   - `scipy.ndimage.sobel` is the **raw, unnormalised** 3×3 correlation — it
     does *not* apply the usual 1/8. Assuming it did made the band 8× too small.
     Both facts are pinned by tests in `test_indices.py`.

   *Populate the existing cache with:* `python -m backend.scripts.backfill_texture`
2. **The Isolation Forest never trained.** `train_isolation_forest` hardcoded a
   4-column list and `dropna()`-ed across all of them, so it returned `None` for
   every zone and the "needs review" branch was unreachable. Now fits on
   whichever indices are populated: **0/833 → 322/833 zones**. The model stashes
   its own feature order (`aquasentinel_features_`) and inference refuses to
   score a row missing any of them, rather than imputing and reporting a
   confident number.

   After the texture backfill, 119 of those 322 zones fit on all four indices
   and 203 on three. hussain-sagar is at 100% texture coverage (13,307/13,307),
   and its texture baselines look healthy (1,041 zone/month combos, median
   `n_samples` 10, values that genuinely vary over time). So the 3-feature fits
   are a *history-length* limit, not a partial column: those zones have fewer
   than 20 complete rows, which is the stated floor.
3. **`_value()` missed single-band reduces.** Earth Engine prefixes reducer
   output with the band name only when the image has more than one band. The
   texture backfill reduces a 1-band image, so `props["texture_score_mean"]`
   never existed and every zone came back `None` — reported as
   `filled=0, failures=0`. Now handles both conventions.
4. **`BaselineStore.get_baseline` re-parsed the whole Parquet per call**, and
   `alerts.py` calls it once per observation per index. The per-row path cost
   **128 s** for the yamuna feed, which is why the endpoint was memoised at the
   router level. Now memoised on `(mtime, size)` plus a dict index on
   `(zone_id, index_name, month)`: **128 s → 0.38 s (~335×)**. Freshness is not
   traded away — a recompute changes mtime and invalidates automatically.
5. **`TimeseriesStore.query` broke the date filter on pandas 3.x.** A
   `pa.date32()` column comes back from `to_pandas()` as *object* dtype holding
   `datetime.date`, so `df["date"] >= pd.Timestamp(...)` raised
   `TypeError: Cannot compare Timestamp with datetime.date`. This was the cause
   of all 4 pre-existing `test_integration.py` failures — not a test bug, a real
   store bug on the main read path. `query` now normalises to datetime64, so the
   filter is vectorised instead of element-wise.

### Still open

5. **No documented event is in the cache.** All 4 events in `DEMO_AOIS.md` lack a
   same-day observation, and the gap is now pinned by a test:
   - Yamuna foam (2023-09-10): nearest acquisition **9 days earlier**
     (2023-09-01); the next is 11 days later (2023-09-21).
   - Hussain Sagar bloom (2024-04-22): the AOI's cache **stops 5 days short**,
     at 2024-04-17. There is no imagery of the bloom at all.

   **No alert in this cache is tied to an independently confirmed sampling
   event.** `DEMO_SCRIPT.md` now demos real cached observations and says this
   explicitly under "Do your alerts correspond to real pollution events?".
   The two `test_integration.py` cases that previously asserted an alert on
   those dates were rewritten: they asserted something the cache cannot support
   and could only ever fail. Both now assert what is actually true *and* fail
   loudly if a future re-ingest changes coverage, so the caveat stays honest
   instead of quietly rotting.
6. **Baselines are thin.** Median `n_samples` is 3 for yamuna, so many z-scores
   rest on 3 points. This is the main reason the model learns scene identity
   rather than water chemistry: with 3 samples a baseline is barely a
   distribution, so the thing that separates positives is "which scene is this",
   which is also why the cold-start-zone split (AP 0.670) is inflated relative
   to new-acquisition (AP 0.357).
7. **`BaselineStore` blends both tiles** for multi-tile AOIs, since its key has
   no `scene_id`. The docstring claiming otherwise has been corrected, but the
   underlying blending is unchanged.

### Real alert volumes in the shipped cache

Measured **before** the texture backfill, on the 3 spectral indices only. These
are the numbers quoted in `DEMO_SCRIPT.md` and `README.md`:

| Water body | Flagged | Observations | Rate | Largest \|z\| |
|---|---|---|---|---|
| yamuna-delhi | 74 | 11,312 | 0.65% | 2.70 (NDCI, 2023-10-01, zone_97) |
| hussain-sagar | 723 | 13,307 | 5.43% | 3.73 (FAI, 2023-02-07, zone_90) |

**These are now stale.** With `texture_score` populated the rule scores a fourth
index and flags substantially more:

- live `/alerts` for yamuna: 74 → **142** alerts
- rule-positive training set: 397 → **617**, prevalence 3.24% → **5.58%**

The two demo citations were chosen for being *interpretable* (a clean
single-index excursion, and a negative one) rather than for being the new
maximum, so they still make good demo material — but re-derive them from the
current feed before presenting, and do not quote the 0.65% rate as current.

Pre-backfill, hussain-sagar's flags concentrated in winter (2023-01-28 alone
accounted for 70), which is the seasonal signal a per-month baseline is meant to
capture. No |z| anywhere exceeded 3.73 — these are "unusual for this zone", not
"dramatic", and the UI shows the σ value so a reader can calibrate accordingly.
Recompute the max |z| and the seasonal split now that texture participates.

---

## What would make this genuinely predictive

Honest answer: more data, not a better model.

- **Denser acquisitions.** ~5-15 usable scenes per zone is the minimum for
  per-zone time-series work. Median is 4.
- **Per-tile baselines.** Split `scene_id` by MGRS tile so baselines stop
  blending two viewing geometries.
- **Event-labelled ground truth.** Right now labels are rule-derived. A few dozen
  field-confirmed events would turn this from distillation into a real detector.
- **Independent event dates in the cache**, so the model can be validated against
  something other than the rule that trained it.
- **A real second opinion on labels.** The model currently cannot disagree with
  the rule in any way the data can adjudicate, because the rule *defined* the
  labels. Until there is held-out ground truth, the honest framing of every
  score this system emits is "the rule, generalised" — never "verified".
