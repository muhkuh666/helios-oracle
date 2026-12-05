"""Tests for the ensemble band and snow handling."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys
import unittest

_BASE = Path(__file__).parents[1] / "custom_components" / "helios_oracle"
spec = importlib.util.spec_from_file_location("helios_forecast_bs", _BASE / "forecast.py")
forecast = importlib.util.module_from_spec(spec)
sys.modules["helios_forecast_bs"] = forecast
spec.loader.exec_module(forecast)

UTC = timezone.utc
H11 = datetime(2026, 12, 5, 11, 0, tzinfo=UTC)


class EnsembleBandTest(unittest.TestCase):
    def _payload(self):
        stamp = int((H11 + timedelta(hours=1)).timestamp())  # value for 11:00–12:00
        members = {"shortwave_radiation": [200]}
        for i, v in enumerate([100, 150, 250, 300, 180, 220, 210, 190, 50, 350], start=1):
            members[f"shortwave_radiation_member{i:02d}"] = [v]
        return {"hourly": {"time": [stamp], **members}}

    def test_ratios(self) -> None:
        ratios = forecast.ensemble_ratios(self._payload())
        lo, hi = ratios[H11]
        self.assertTrue(0.3 < lo < 0.8)
        self.assertTrue(1.2 < hi < 2.0)

    def test_dark_hours_skipped_and_too_few_members(self) -> None:
        self.assertEqual(forecast.ensemble_ratios({"hourly": {"time": [1], "shortwave_radiation": [0], "shortwave_radiation_member01": [0], "shortwave_radiation_member02": [1]}}), {})
        self.assertEqual(forecast.ensemble_ratios({"hourly": {"time": [1], "shortwave_radiation": [300]}}), {})

    def test_apply_band(self) -> None:
        series = forecast.ForecastResult([
            forecast.Interval(H11 + timedelta(minutes=15 * i), H11 + timedelta(minutes=15 * (i + 1)), 1000.0) for i in range(4)
        ])
        low, high = forecast.apply_band(series, {H11: (0.5, 1.5)}, limit_w=1300)
        self.assertEqual([i.watts for i in low.intervals], [500.0] * 4)
        self.assertEqual([i.watts for i in high.intervals], [1300.0] * 4)
        low2, high2 = forecast.apply_band(series, {})
        self.assertEqual(low2.intervals[0].watts, 1000.0)


class SnowTest(unittest.TestCase):
    def _payload(self, depth: float, temp: float):
        end = H11 + timedelta(minutes=15)
        return {
            "minutely_15": {"time": [int(end.timestamp())], "global_tilted_irradiance": [500],
                            "temperature_2m": [temp], "wind_speed_10m": [1], "direct_normal_irradiance": [300]},
            "hourly": {"time": [int((H11 + timedelta(hours=1)).timestamp())], "snow_depth": [depth]},
        }

    def test_snow_lowers_and_flags(self) -> None:
        plane = forecast.PlaneConfig("x", 30, 180, 5)
        clear = forecast.build_series(plane, self._payload(0.0, -2), snow_factor=0.15)
        snowy = forecast.build_series(plane, self._payload(0.05, -2), snow_factor=0.15)
        self.assertFalse(clear.intervals[0].snow)
        self.assertTrue(snowy.intervals[0].snow)
        self.assertAlmostEqual(snowy.intervals[0].watts, clear.intervals[0].watts * 0.15)
        self.assertTrue(snowy.snow_between(H11, H11 + timedelta(hours=1)))

    def test_thaw_keeps_power_but_pauses_learning(self) -> None:
        plane = forecast.PlaneConfig("x", 30, 180, 5)
        thaw = forecast.build_series(plane, self._payload(0.05, 4), snow_factor=0.15)
        clear = forecast.build_series(plane, self._payload(0.0, 4), snow_factor=0.15)
        self.assertTrue(thaw.intervals[0].snow)
        self.assertAlmostEqual(thaw.intervals[0].watts, clear.intervals[0].watts)

    def test_disabled(self) -> None:
        plane = forecast.PlaneConfig("x", 30, 180, 5)
        off = forecast.build_series(plane, self._payload(0.05, -2), snow_factor=None)
        clear = forecast.build_series(plane, self._payload(0.0, -2), snow_factor=None)
        self.assertAlmostEqual(off.intervals[0].watts, clear.intervals[0].watts)


if __name__ == "__main__":
    unittest.main()
