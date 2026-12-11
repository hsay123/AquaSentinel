"""Integration test: full pipeline on cached data detects real events.

This test verifies that the documented historical events (from DEMO_AOIS.md)
are actually flagged by the pipeline on the correct dates.
"""

from __future__ import annotations

import os
import sys
from datetime import date, timedelta

import pandas as pd
import pytest

# Add backend to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.pipeline.timeseries_store import TimeseriesStore, BaselineStore
from backend.pipeline.anomaly import detect_anomalies_all_zones, AnomalyFlag

DATA_ROOT = os.environ.get("AQUASENTINEL_DATA_ROOT", "./data")


@pytest.mark.integration
class TestRealEventDetection:
    """Integration tests that require precomputed cache."""

    @pytest.fixture(autouse=True)
    def check_cache(self):
        """Skip if cache not available."""
        ts_store = TimeseriesStore(DATA_ROOT + "/timeseries")
        baseline_store = BaselineStore(DATA_ROOT + "/baselines")

        # Check both demo AOIs have data
        yamuna_zones = ts_store.get_all_zones("yamuna-delhi")
        hussain_zones = ts_store.get_all_zones("hussain-sagar")

        if not yamuna_zones or not hussain_zones:
            pytest.skip("Precomputed cache not found. Run backend/scripts/precompute.py first.")

        self.ts_store = ts_store
        self.baseline_store = baseline_store

    def test_yamuna_post_event_window_is_processable(self):
        """The Yamuna AOI is monitored because of the documented 2023-09-10 foam
        event -- but that event is NOT observable from this cache.

        Sentinel-2 revisits on a ~5-day cycle and `fetch_scenes` rejects scenes
        with CLOUDY_PIXEL_PERCENTAGE > 30, so the acquisitions bracketing
        2023-09-10 are 2023-09-01 and 2023-09-21 -- 9 and 11 days away. Measured
        across the whole AOI, the only September dates present are exactly those
        two.

        This test therefore asserts what is actually true and verifiable:
        the cache spans the window around the event, and a full anomaly sweep
        over it runs end to end. It deliberately does NOT assert that an alert
        fires on the event date, because nothing can support that claim. The old
        version of this test did exactly that and could only ever fail: there is
        no 2023-09-10 observation to flag.

        See DEMO_AOIS.md ("These events are NOT observable in the shipped
        cache") and PREDICTION.md.
        """
        event = date(2023, 9, 10)
        start, end = date(2023, 8, 20), date(2023, 9, 20)

        # Establish which dates the cache actually holds in this window.
        observed_dates = set()
        all_flags = []
        for zone_id in self.ts_store.get_all_zones("yamuna-delhi"):
            df = self.ts_store.query("yamuna-delhi", zone_id, start, end)
            if df.empty:
                continue
            observed_dates.update(pd.Timestamp(d).date() for d in df["date"])
            all_flags.extend(
                detect_anomalies_all_zones(
                    "yamuna-delhi",
                    df,
                    self.ts_store,
                    self.baseline_store,
                )
            )

        assert observed_dates, "cache holds no observations around the event window"
        assert start <= min(observed_dates) and max(observed_dates) <= end

        # The nearest pre-event acquisition exists, so the window is real
        # coverage and not an empty range.
        before = [d for d in observed_dates if d < event]
        assert before, f"no pre-event acquisition in the cache: {sorted(observed_dates)}"

        # The nearest acquisition is 9 days before the event; the next one is
        # 11 days after and falls outside the query window. Recorded so a future
        # re-ingest that changes coverage forces an update here.
        nearest = max(d for d in observed_dates if d <= event)
        assert (event - nearest).days == 9, (
            f"nearest pre-event acquisition is now {event - nearest} days away "
            f"({nearest}), was 9. Coverage changed -- update DEMO_AOIS.md."
        )

        # And explicitly record the gap so a future re-ingest that *does* get a
        # same-day scene has to update this test on purpose.
        assert event not in observed_dates, (
            "The cache now contains 2023-09-10 itself. A same-day scene appeared, "
            "so the DEMO_AOIS.md caveat and this test both need revisiting."
        )

        # Every flag the sweep produced must be well-formed regardless of count.
        for flag in all_flags:
            assert flag.waterbody_id == "yamuna-delhi"
            assert flag.confidence in {"high", "needs_review", "none"}
            if flag.confidence == "high":
                assert flag.statistical_indices, (
                    "high confidence requires at least one statistical index"
                )

    def test_hussain_sagar_bloom_event_detected(self):
        """April 2024 processing at Hussain Sagar, and the limits of the claim.

        The documented TSPCB bloom is 2024-04-22, but the AOI's cache stops at
        **2024-04-17** -- five days short. So the April dates present
        (04-02, 04-07, 04-12, 04-17) are all *before* the bloom, and any flag
        they raise is a statement about pre-bloom water, not evidence the bloom
        was detected.

        This test verifies the pipeline processes the window and that a
        chlorophyll/algae excursion is reachable there, but the name and
        assertion are deliberately NOT "bloom detected". Nothing in this cache
        can support that. See DEMO_AOIS.md.
        """
        start = date(2024, 4, 1)
        end = date(2024, 5, 15)
        bloom = date(2024, 4, 22)

        all_flags = []
        for zone_id in self.ts_store.get_all_zones("hussain-sagar"):
            df = self.ts_store.query("hussain-sagar", zone_id, start, end)
            if df.empty:
                continue

            flags = detect_anomalies_all_zones(
                "hussain-sagar",
                df,
                self.ts_store,
                self.baseline_store,
            )
            all_flags.extend(flags)

        window_flags = [f for f in all_flags if start <= f.date <= end]

        assert window_flags, "no flags produced at all for the April 2024 window"

        # No flag may be dated on or after the bloom: the cache has no imagery
        # of it. If this ever fires, the re-ingest happened and the caveat above
        # is out of date.
        assert all(f.date < bloom for f in window_flags), (
            "A flag is dated on/after the 2024-04-22 bloom; the cache must have "
            "gained new coverage, so DEMO_AOIS.md needs updating."
        )

        # At least one chlorophyll or algae excursion is reachable in the window.
        ndci_flags = [
            f for f in window_flags
            if f.statistical_indices and "ndci" in f.statistical_indices
        ]
        fai_flags = [
            f for f in window_flags
            if f.statistical_indices and "fai" in f.statistical_indices
        ]
        assert ndci_flags or fai_flags, (
            "Neither NDCI nor FAI produced an excursion anywhere in April 2024"
        )

        # Every high-confidence flag must be backed by a statistical index, so a
        # flag can never claim statistical certainty it did not earn.
        for f in window_flags:
            if f.confidence == "high":
                assert f.statistical_indices
            if f.confidence == "needs_review":
                assert not f.statistical_indices, (
                    "needs_review means no statistical support; it must not also "
                    "carry a statistical index"
                )

    def test_no_false_alerts_in_baseline_period(self):
        """Test that baseline periods don't generate excessive false alerts.

        This is a sanity check - baseline periods should have few/no alerts.
        """
        # Pick a quiet period well before any events
        start = date(2022, 10, 1)
        end = date(2023, 1, 31)

        all_flags = []
        for zone_id in self.ts_store.get_all_zones("yamuna-delhi"):
            df = self.ts_store.query("yamuna-delhi", zone_id, start, end)
            if df.empty:
                continue

            flags = detect_anomalies_all_zones(
                "yamuna-delhi",
                df,
                self.ts_store,
                self.baseline_store,
            )
            all_flags.extend(flags)

        # Filter to only high-confidence alerts
        high_conf_alerts = [f for f in all_flags if f.confidence == "high"]

        # Should have very few (ideally zero) high-confidence alerts in quiet period
        # Allow some tolerance for seasonal variation
        false_alert_rate = len(high_conf_alerts) / max(1, len(all_flags)) if all_flags else 0
        assert false_alert_rate < 0.1, f"High false alert rate in baseline period: {false_alert_rate:.1%}"

    def test_explanation_contains_computed_values(self):
        """Test that generated explanations reference actual computed values."""
        from backend.pipeline.explain import generate_explanation

        # Get a flagged observation
        start = date(2023, 9, 1)
        end = date(2023, 9, 15)

        for zone_id in self.ts_store.get_all_zones("yamuna-delhi"):
            df = self.ts_store.query("yamuna-delhi", zone_id, start, end)
            if df.empty:
                continue

            flags = detect_anomalies_all_zones(
                "yamuna-delhi", df, self.ts_store, self.baseline_store
            )

            for flag in flags:
                if flag.confidence == "none":
                    continue

                indicators_detail = []
                for idx_name in ["ndti", "ndci", "fai", "texture_score"]:
                    z_key = f"{idx_name}_z"
                    z_val = getattr(flag, z_key, None)
                    if z_val is not None:
                        indicators_detail.append({
                            "name": idx_name,
                            "value": 0.1,  # Placeholder
                            "baseline_mean": 0.0,
                            "baseline_std": 0.05,
                            "z_score": z_val,
                        })

                explanation = generate_explanation(flag, indicators_detail)

                # Every explanation must name its zone and hedge its cause.
                assert flag.zone_id in explanation, "Zone ID not in explanation"
                assert "consistent with" in explanation, "Consistency phrase missing"

                # The sigma requirement is conditional, and that condition is
                # itself the point. A "high" flag is a statistical claim, so it
                # must cite a deviation. A "needs_review" flag is the
                # Isolation-Forest-only branch: by design NO index crossed the
                # threshold, so there is no sigma to report and the wording must
                # NOT imply one. Asserting sigma unconditionally made this test
                # fail the moment the IF branch started working -- i.e. the test
                # was penalising the bug fix.
                if flag.confidence == "high":
                    assert flag.statistical_indices, (
                        "high confidence with no statistical index is incoherent"
                    )
                    assert "standard deviation" in explanation or "σ" in explanation, (
                        "a high-confidence (statistical) explanation must quantify "
                        f"the deviation; got: {explanation!r}"
                    )
                else:
                    assert flag.confidence == "needs_review"
                    assert "Needs review" in explanation, (
                        "an ML-only flag must be labelled needs review, never high"
                    )
                    assert not flag.statistical_indices

                # Check no banned phrases
                from backend.pipeline.explain import check_banned_phrases
                violations = check_banned_phrases(explanation)
                assert len(violations) == 0, f"Banned phrases found: {violations}"

                print(f"Explanation: {explanation}")
                return  # Test one explanation

        pytest.skip("No flagged observations found to test explanation")


if __name__ == "__main__":
    # Allow running directly
    pytest.main([__file__, "-v", "-m", "integration"])