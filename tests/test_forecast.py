"""Unit tests for the pure-Python PV model (no Home Assistant needed)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys
import unittest

_PATH = Path(__file__).parents[1] / "custom_components" / "helios_oracle" / "forecast.py"
_SPEC = importlib.util.spec_from_file_location("helios_forecast", _PATH)
forecast = importlib.util.module_from_spec(_SPEC)
sys.modules["helios_forecast"] = forecast
_SPEC.loader.exec_module(forecast)

UTC = timezone.utc
T0 = datetime(2026, 6, 21, 0, 0, tzinfo=UTC)


def _payload(values: list[float], step_min: int = 15, block: str = "minutely_15", temp: float = 25.0) -> dict:
    times = [int((T0 + timedelta(minutes=step_min * (i + 1))).timestamp()) for i in range(len(values))]
    return {
        block: {
            "time": times,
            "global_tilted_irradiance": values,
            "temperature_2m": [temp] * len(values),
            "wind_speed_10m": [1.0] * len(values),
        }
    }


class AzimuthTest(unittest.TestCase):
    def test_compass_to_open_meteo(self) -> None:
        cases = {0: 180, 90: -90, 135: -45, 180: 0, 225: 45, 270: 90, 359: 179}
        for compass, expected in cases.items():
            plane = forecast.PlaneConfig("x", 30, compass, 1)
            self.assertAlmostEqual(plane.open_meteo_azimuth, expected, msg=compass)


class PowerModelTest(unittest.TestCase):
    def test_zero_and_none(self) -> None:
        plane = forecast.PlaneConfig("x", 30, 180, 5)
        self.assertEqual(forecast.plane_power(plane, 0, 20, 1), 0)
        self.assertEqual(forecast.plane_power(plane, None, 20, 1), 0)

    def test_stc_like(self) -> None:
        # Cell at exactly 25 °C → only losses apply
        plane = forecast.PlaneConfig("x", 30, 180, 10, losses=10)
        wind = 1.0
        t_air = 25.0 - 1000.0 / (forecast.FAIMAN_U0 + forecast.FAIMAN_U1 * wind)
        self.assertAlmostEqual(forecast.plane_power(plane, 1000, t_air, wind), 9000.0, places=6)

    def test_heat_reduces_power(self) -> None:
        plane = forecast.PlaneConfig("x", 30, 180, 10)
        self.assertGreater(forecast.plane_power(plane, 800, 0, 2), forecast.plane_power(plane, 800, 35, 2))

    def test_inverter_clipping(self) -> None:
        plane = forecast.PlaneConfig("x", 30, 180, 10, inverter_kw=3)
        self.assertEqual(forecast.plane_power(plane, 1000, 10, 1), 3000.0)

    def test_correction(self) -> None:
        a = forecast.PlaneConfig("x", 30, 180, 10)
        b = forecast.PlaneConfig("x", 30, 180, 10, correction=50)
        self.assertAlmostEqual(forecast.plane_power(b, 600, 10, 1), forecast.plane_power(a, 600, 10, 1) / 2)


class SeriesTest(unittest.TestCase):
    def setUp(self) -> None:
        # 1 kWp, no losses, 0 temp coeff → W == GTI
        self.plane = forecast.PlaneConfig("x", 30, 180, 1, losses=0, temp_coeff=0)

    def test_parse_backward_mean(self) -> None:
        rows = forecast.parse_open_meteo(_payload([100, 200]))
        self.assertEqual(rows[0][0], T0)
        self.assertEqual(rows[0][1], T0 + timedelta(minutes=15))

    def test_fallback_to_hourly(self) -> None:
        payload = _payload([400], step_min=60, block="hourly")
        payload["minutely_15"] = {"time": [1], "global_tilted_irradiance": [None]}
        result = forecast.build_series(self.plane, payload)
        self.assertAlmostEqual(result.energy_between(T0, T0 + timedelta(hours=1)), 400)

    def test_no_data_raises(self) -> None:
        with self.assertRaises(ValueError):
            forecast.parse_open_meteo({"hourly": {"time": [1], "global_tilted_irradiance": [None]}})

    def test_energy_and_proration(self) -> None:
        result = forecast.build_series(self.plane, _payload([400, 400, 400, 400]))
        self.assertAlmostEqual(result.energy_between(T0, T0 + timedelta(hours=1)), 400)
        self.assertAlmostEqual(result.energy_between(T0 + timedelta(minutes=7.5), T0 + timedelta(minutes=22.5)), 100)
        self.assertEqual(result.power_at(T0 + timedelta(minutes=20)), 400)
        self.assertEqual(result.power_at(T0 + timedelta(hours=5)), 0)

    def test_peak(self) -> None:
        result = forecast.build_series(self.plane, _payload([100, 700, 300]))
        watts, when = result.peak_between(T0, T0 + timedelta(hours=1))
        self.assertEqual(watts, 700)
        self.assertEqual(when, T0 + timedelta(minutes=22, seconds=30))

    def test_combine_and_ac_limit(self) -> None:
        a = forecast.build_series(self.plane, _payload([500, 500]))
        b = forecast.build_series(self.plane, _payload([300, 800]))
        total = forecast.combine([a, b], ac_limit_kw=1.0)
        self.assertEqual([i.watts for i in total.intervals], [800, 1000])

    def test_hourly_wh(self) -> None:
        result = forecast.build_series(self.plane, _payload([400] * 8))
        hours = result.hourly_wh()
        self.assertEqual(list(hours.values()), [400, 400])
        self.assertEqual(list(hours), [T0, T0 + timedelta(hours=1)])


if __name__ == "__main__":
    unittest.main()
