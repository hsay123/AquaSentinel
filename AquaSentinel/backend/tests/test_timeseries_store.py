"""Tests for the Parquet stores and the zone-reducer property helper.

Both classes here guard bugs that failed *silently* -- the symptom was missing
data rather than an exception, so nothing caught them:

* `BaselineStore.get_baseline` re-parsed the whole baselines Parquet on every
  call, and `routers/alerts.py` calls it once per observation per index.
* `_value()` looked only for `<band>_mean` / `<band>_count`, but Earth Engine
  drops the band prefix when `reduceRegions` is given a single-band image, so
  the texture backfill wrote nothing and reported no failures at all.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from backend.pipeline.timeseries_store import BaselineStore, Observation, TimeseriesStore
from backend.scripts.precompute import MIN_PIXELS, _value


def _obs(zone_id: str, d: date, **kw) -> Observation:
    base = dict(
        waterbody_id="wb", zone_id=zone_id, date=d, scene_id="s1",
        ndti=0.1, ndci=-0.2, fai=0.05, texture_score=0.01, cloud_pct=5.0,
    )
    base.update(kw)
    return Observation(**base)


class TestBaselineStoreCaching:
    """The baselines file is parsed once per (mtime, size), not once per call."""

    def test_load_is_memoised_across_calls(self, tmp_path, monkeypatch):
        store = BaselineStore(tmp_path)
        store.compute_and_save("wb", pd.DataFrame([
            {"waterbody_id": "wb", "zone_id": "zone_0", "date": d,
             "ndti": 0.1, "ndci": -0.2, "fai": 0.05, "texture_score": 0.01}
            for d in [date(2023, 3, 1), date(2023, 3, 6), date(2023, 3, 11)]
        ]))

        calls = 0
        # Capture the *pyarrow* function itself; patching pd.read_parquet would
        # recurse, because pandas delegates to pq.read_table internally.
        import backend.pipeline.timeseries_store as tsm
        real = tsm.pq.read_table

        def counting_read(*a, **k):
            nonlocal calls
            calls += 1
            return real(*a, **k)

        monkeypatch.setattr(tsm.pq, "read_table", counting_read)

        first = store.load("wb")
        second = store.load("wb")
        assert calls == 1, "second load() re-parsed the file"
        # And the cached frame is the same object, so downstream .empty checks
        # do not silently diverge from what was cached.
        assert first is second
        assert not first.empty

    def test_reload_after_file_changes(self, tmp_path, monkeypatch):
        """A recompute must not be masked by a stale cache."""
        store = BaselineStore(tmp_path)
        obs = pd.DataFrame([
            {"waterbody_id": "wb", "zone_id": "zone_0", "date": d,
             "ndti": 0.1, "ndci": -0.2, "fai": 0.05, "texture_score": 0.01}
            for d in [date(2023, 3, 1), date(2023, 3, 6), date(2023, 3, 11)]
        ])
        store.compute_and_save("wb", obs)
        assert store.get_baseline("wb", "zone_0", "ndti", 3) is not None
        assert store.get_baseline("wb", "zone_0", "ndti", 7) is None

        # Recompute from data that only populates July.
        obs2 = obs.copy()
        obs2["date"] = [date(2023, 7, 1), date(2023, 7, 6), date(2023, 7, 11)]
        store.compute_and_save("wb", obs2)

        # No stale March baseline, and July is visible without invalidate().
        assert store.get_baseline("wb", "zone_0", "ndti", 3) is None
        july = store.get_baseline("wb", "zone_0", "ndti", 7)
        assert july is not None
        assert july[2] == 3

    def test_invalidate_forces_reparse(self, tmp_path):
        store = BaselineStore(tmp_path)
        path = store._baseline_path("wb")
        store.compute_and_save("wb", pd.DataFrame([
            {"waterbody_id": "wb", "zone_id": "zone_0", "date": d,
             "ndti": 0.1, "ndci": -0.2, "fai": 0.05, "texture_score": 0.01}
            for d in [date(2023, 3, 1), date(2023, 3, 6), date(2023, 3, 11)]
        ]))
        before = store.load("wb")
        store.invalidate("wb")
        after = store.load("wb")
        assert after is not before
        assert len(after) == len(before)

    def test_query_normalises_the_date_column(self, tmp_path):
        """`pq.read_table(...).to_pandas()` returns a pa.date32() column as
        *object* dtype holding datetime.date, not datetime64. Comparing that
        against a pd.Timestamp raises on pandas 3.x:

            TypeError: Cannot compare Timestamp with datetime.date

        This is what broke all four `test_integration.py` cases. `query` must
        hand back a real datetime64 column.
        """
        store = TimeseriesStore(tmp_path)
        store.append([
            _obs("zone_0", date(2022, 10, 1)),
            _obs("zone_0", date(2023, 3, 1)),
            _obs("zone_0", date(2023, 10, 1)),
        ])

        full = store.query("wb", "zone_0")
        assert pd.api.types.is_datetime64_any_dtype(full["date"]), (
            f"expected datetime64, got {full['date'].dtype}"
        )

        # And the range filter that previously raised must now work.
        window = store.query("wb", "zone_0", date(2023, 1, 1), date(2023, 4, 1))
        assert len(window) == 1
        assert window["date"].iloc[0].date() == date(2023, 3, 1)

    def test_query_date_filter_boundaries_are_inclusive(self, tmp_path):
        store = TimeseriesStore(tmp_path)
        store.append([
            _obs("zone_0", date(2022, 10, 1)),
            _obs("zone_0", date(2023, 3, 1)),
            _obs("zone_0", date(2023, 10, 1)),
        ])
        both = store.query("wb", "zone_0", date(2022, 10, 1), date(2023, 10, 1))
        assert len(both) == 3

    def test_missing_file_caches_empty_without_error(self, tmp_path):
        store = BaselineStore(tmp_path)
        assert store.load("never-written").empty
        assert store.load("never-written").empty
        assert store.get_baseline("never-written", "zone_0", "ndti", 3) is None


class TestValueLookup:
    """`_value` must handle both Earth Engine band-naming conventions."""

    def test_prefixed_multiband_form(self):
        """4-band reduceRegions -> ndti_mean / ndti_count."""
        props = {
            "ndti_mean": 0.42, "ndti_stdDev": 0.01, "ndti_count": 100,
            "ndci_mean": -0.3, "ndci_stdDev": 0.02, "ndci_count": 100,
        }
        assert _value(props, "ndti") == 0.42

    def test_unprefixed_singleband_form(self):
        """1-band reduceRegions -> bare mean / count. Regression guard: this was
        the shape the texture backfill actually received, and the old strict
        lookup returned None for every zone with no error raised."""
        props = {"mean": 0.0048, "stdDev": 0.0063, "count": 1055, "zone_id": "zone_0"}
        assert _value(props, "texture_score") == 0.0048

    def test_unprefixed_but_too_few_pixels_is_a_gap(self):
        props = {"mean": 0.0048, "count": MIN_PIXELS - 1}
        assert _value(props, "texture_score") is None

    def test_zero_count_is_a_gap_not_zero(self):
        props = {"mean": None, "count": 0}
        assert _value(props, "texture_score") is None

    def test_never_invents_a_value_for_an_absent_band(self):
        """A band not in the image must stay missing rather than picking up
        another band's unprefixed mean."""
        props = {"ndti_mean": 0.42, "ndti_count": 100}
        assert _value(props, "texture_score") is None


class TestObservationRoundTrip:
    def test_append_is_idempotent_on_the_full_key(self, tmp_path):
        """Re-running a backfill must update rows, never duplicate them."""
        store = TimeseriesStore(tmp_path)
        store.append([_obs("zone_0", date(2023, 3, 1), texture_score=None)])
        store.append([_obs("zone_0", date(2023, 3, 1), texture_score=0.02)])

        df = store.query("wb", "zone_0")
        assert len(df) == 1, "backfill duplicated the row instead of updating it"
        assert float(df["texture_score"].iloc[0]) == pytest.approx(0.02)

    def test_same_zone_and_date_from_two_tiles_are_distinct(self, tmp_path):
        """hussain-sagar straddles tiles T43QHV and T44QKE, so
        (zone_id, date) is NOT unique -- scene_id has to be part of the key."""
        store = TimeseriesStore(tmp_path)
        d = date(2023, 1, 3)
        store.append([
            _obs("zone_0", d, scene_id="20230103T051221_20230103T052338_T43QHV"),
            _obs("zone_0", d, scene_id="20230103T051221_20230103T052338_T44QKE"),
        ])
        assert len(store.query("wb", "zone_0")) == 2
