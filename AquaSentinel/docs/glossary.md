# Glossary

- **AOI (Area of Interest):** The geographic polygon monitored for a water body.
- **Sentinel-2 L2A:** ESA optical satellite imagery (surface reflectance) used as the data source.
- **Scene:** A single satellite acquisition over an area at a specific date/time.
- **MNDWI:** Modified Normalized Difference Water Index; used to detect water pixels.
- **Otsu thresholding:** Automatic threshold selection used per scene to separate water/non-water.
- **NDTI:** Normalized Difference Turbidity Index; proxy related to turbidity/suspended sediment.
- **NDCI:** Normalized Difference Chlorophyll Index; proxy related to chlorophyll-a.
- **FAI:** Floating Algae Index; highlights floating algae/scum.
- **Texture score:** Sobel/luminance-based surface texture anomaly metric.
- **Zone:** A grid cell inside a water body; observations are aggregated per zone.
- **Baseline:** Per-zone, per-index, per-calendar-month mean/std from historical observations.
- **Z-score:** Number of standard deviations an observation is from the baseline mean.
- **Anomaly:** Observation that deviates beyond configured thresholds relative to baseline/model.
- **Confidence (high/needs_review):** Internal fusion label; not a measure of real-world toxicity.
- **Rule distillation:** Model trained to imitate an existing rule's labels; not independent ground truth.
- **GEE (Google Earth Engine):** Platform used for satellite data access/processing.
