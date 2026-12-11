# AquaSentinel — 3-Minute Demo Script

## Pre-Demo Checklist

- [ ] Backend running on `http://localhost:8000` (`uvicorn main:app --reload`)
- [ ] Frontend running on `http://localhost:5173` (`npm run dev`)
- [ ] Precompute script has been run (`python -m backend.scripts.precompute`)
- [ ] Both demo water bodies are findable in the map's search box
- [ ] GEE health shows "Connected" (or "Degraded" if using cache only)

---

## Minute 0:00 — Open Dashboard

**Action**: Open `http://localhost:5173` in browser

**Narrate**:
> "This is AquaSentinel — a satellite-based water quality early-warning system. It monitors real water bodies using Sentinel-2 imagery from Google Earth Engine. The dashboard shows our two demo water bodies."

**Point out**:
- Left sidebar: navigation only, with a live alert-count badge, the Sentinel-2
  data card, and the permanent "not a lab replacement" boundary statement
- Center: the map card — real Sentinel-2 true colour with the index heatmap
  overlaid, its colour key docked beneath the map rather than floating over the imagery
- Right: water-body detail card — name, location, status pill, stat rows
- Below: the four indicator cards, the time series, and the before/after pair

---

## Minute 0:30 — Select Yamuna River

**Action**: Type "yamuna" in the map's search box and pick the result

**Narrate**:
> "The Yamuna at Kalindi Kunj has documented toxic foam events — September 2023 and October 2024 were both reported in the press. Foam is a surface phenomenon, so it's exactly the kind of signal this kind of imagery can pick up on. One thing to be straight about up front: Sentinel-2 does not revisit every site on every day, and the cloud filter drops scenes, so our cache holds an acquisition near those dates rather than on them. Everything I show you is a date we actually have pixels for."

**Observe**:
- Map centers on Delhi reach (~5.5 km stretch)
- Blue dashed boundary = latest MNDWI water mask
- Zone grid overlaid (200m cells) colored by latest severity
- Alert feed on right shows recent alerts for this water body

> "74 of 11,312 Yamuna zone-observations — 0.65% — sit outside their baseline band. That low rate is the point: a system that flags half its zones isn't triage, it's noise."

---

## Minute 1:00 — Click Red Zone → Time Series

**Action**: Click the red zone (zone_97) on the map → Time series panel slides in from right

**Narrate**:
> "Each zone shows four small-multiple charts — one per indicator. Different units and scales, so we never overlay them. The shaded green band is the seasonal baseline: mean ± 2σ for that calendar month, from that zone's own history. Red dots = flagged observations outside the band."

**Point out on charts**:
- **NDCI (chlorophyll)**: **HERE** — 2023-10-01 sits +2.7σ above this zone's October baseline
- **NDTI (turbidity)**: quiet at that date
- **FAI (floating algae)**: quiet
- **Texture**: computed from the true-colour composite; now populated across the whole cache

> "The NDCI reading is 2.7 standard deviations above the October baseline for this zone. Notice what I'm *not* saying: I'm not saying there's a toxin, or a contaminant, or that this is unsafe. A 2.7σ chlorophyll excursion means 'look here first.'"

---

## Minute 1:45 — Open Alert Card

**Action**: In the alert feed, find the alert for 2023-10-01 and click "View time series" (or just observe the card)

**Narrate**:
> "Every alert card shows: date, zone, scene ID, which indicators flagged, the generated explanation, and before/after evidence thumbnails."

**Read the explanation aloud** (adjust the numbers to whatever the panel actually shows):
> *"Chlorophyll index (NDCI) is 2.7 standard deviations above the seasonal baseline for October in zone_97, consistent with elevated chlorophyll relative to this zone's own October history. Confidence: High (statistical)."*

**Key points to emphasize**:
- Names the specific indicator (NDCI)
- States the σ deviation (2.7σ) — read it off the panel, don't recite it
- Names the zone (zone_97)
- Says "consistent with" — **never claims "toxic foam" or "pollution"**
- Confidence wording matches fusion logic: statistical = High

---

## Minute 2:15 — Switch to Hussain Sagar

**Action**: Click "Hussain Sagar Lake, Hyderabad" in sidebar

**Narrate**:
> "Hussain Sagar is our denser case — a much larger zone grid, and it straddles two Sentinel-2 tiles, so some dates arrive as two separate acquisitions of the same lake. 723 of 13,307 observations flag, about 5.4%, and they're concentrated in the winter months, which is the seasonal signal you'd hope a per-month baseline is actually capturing."

**Observe**:
- Map centers on the lake (~3 km diameter)
- Much denser zone grid than the Yamuna
- Alert feed shows winter-season alerts

> "Worth flagging honestly: the top deviation here is 3.7σ, which is 'unusual for this zone', not 'dramatic'. We show you the σ value precisely so you can calibrate how much attention a given alert deserves."

---

## Minute 2:45 — Show Largest Deviation & Explanation

**Action**: Click zone_90 → time series panel (largest single deviation in the cache: FAI at −3.7σ on 2023-02-07)

**Point out**:
- **FAI (floating algae)**: **HERE** — −3.7σ on 2023-02-07, a *drop* below baseline
- **NDTI / NDCI**: comparatively quiet at that date

**Read explanation** (adjust numbers to the panel):
> *"Floating Algae Index (FAI) is 3.7 standard deviations below the seasonal baseline for February in zone_90, consistent with a departure from this zone's own February behaviour. Confidence: High (statistical)."*

> "I picked a negative excursion on purpose. A system that only ever finds 'more' will find noise. This one flags departures in both directions, and it tells you which direction."

> "If a judge pushes on the April 2024 bloom that TSPCB sampled: our cache's April 2024 acquisitions for this AOI don't show a corresponding multi-indicator excursion, and I'd say so rather than point at an unrelated date. No flagged observation in this cache is tied to a confirmed sampling event — see the caveat below."

---

## Minute 3:00 — Product Boundary Banner

**Action**: Point to bottom banner

**Narrate**:
> "This banner is persistent and non-dismissable by design. It's not a disclaimer buried in an About page — it's the product boundary. AquaSentinel is a **triage layer**, not a lab replacement. It tells you where to send the boat first."

---

## Talking Points for Judges

### "Do your alerts correspond to real pollution events?"
- **Not verified, and we don't claim they are.** Every alert is a statistically
  unusual observation against that zone's own seasonal history. None of the
  documented events in `DEMO_AOIS.md` has a same-day acquisition in our cache
  (the Yamuna's 2023-09-10 foam event has nearest scenes on 2023-09-01 and
  2023-09-21), and no alert in the cache has been matched to an independently
  confirmed sampling event.
- If a judge asks "so is this foam?" the honest answer is: this is consistent
  with a surface optical change; confirmation requires ground sampling.
- See `PREDICTION.md` for what the model can and cannot support.

### "How do I know this is real data?"
- Every alert card shows the Sentinel-2 scene ID and acquisition date
- Time series charts show actual observation dates with gaps for cloud cover
- Precomputed cache built from real GEE queries (run `precompute.py` to verify)
- No synthetic data anywhere in the pipeline

### "Why per-scene Otsu threshold?"
- Fixed thresholds fail across seasons — turbid monsoon water vs. clear dry season have different MNDWI distributions
- Our code recomputes Otsu per scene (see `water_mask.py`)

### "What if Isolation Forest flags something z-score misses?"
- Fusion logic: statistical flag = **High confidence**; IF-only = **Needs review**
- Explanation generator enforces this wording — never overstates ML-only detections
- Honest caveat: the IF was dead until recently. It required all four index
  columns including `texture_score`, which the ingestion pipeline had never
  actually computed, so it returned no model for every zone and this branch was
  unreachable. Both causes are fixed (`indices.texture_anomaly` +
  `scripts/backfill_texture.py`); it now fits on 322 of 833 zones, limited by
  zones with too little history rather than by a missing feature.

### "Can you detect oil spills / specific chemicals?"
- **No** — we detect *optical anomalies* (texture, spectral shifts)
- Explanations say "consistent with surface sheen" not "oil spill"
- Banned-phrase check in `explain.py` enforces this at code level

### "What's the cache vs. live path?"
- `/ingest/run?live=false` (default) reads precomputed Parquet — instant, demo-safe
- `/ingest/run?live=true` calls GEE directly — shown working once, not the demo path
- Mirrors GeoVisionAI's validated preset pattern

---

## Troubleshooting

| Issue | Fix |
|-------|-----|
| Map doesn't load | Check Leaflet CSS imported in main.jsx |
| Alerts empty | Run `precompute.py` first; check cache in `./data/timeseries/` |
| GEE error | Verify `earthengine authenticate` and project access |
| Time series not loading | Check API proxy in `vite.config.js` points to backend |
| Zone grid missing | Run `precompute.py`; zone polygons persist via `ZoneGeometryStore` |
| Texture panel flat/empty | Cache predates texture support — run `python -m backend.scripts.backfill_texture` |
| σ values look implausibly large | Check `zone_id` isn't being joined across water bodies; `(zone_id, date)` is **not** unique — hussain-sagar spans two tiles. Join on `scene_id`. |