"""Tests for direct/diffuse learning and the energy planner."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys
import unittest

_BASE = Path(__file__).parents[1] / "custom_components" / "helios_oracle"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"helios_{name}", _BASE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[f"helios_{name}"] = module
    spec.loader.exec_module(module)
    return module


forecast = _load("forecast")
learning = _load("learning")
planner = _load("planner")

UTC = timezone.utc
T0 = datetime(2026, 6, 21, 4, 0, tzinfo=UTC)
Q = timedelta(minutes=15)


def series(watts: list[float]) -> forecast.ForecastResult:
    return forecast.ForecastResult(
        [forecast.Interval(T0 + Q * i, T0 + Q * (i + 1), w) for i, w in enumerate(watts)]
    )


class BeamShareTest(unittest.TestCase):
    def test_sun_straight_on_plane(self) -> None:
        plane = forecast.PlaneConfig("x", 30, 180, 5)
        self.assertAlmostEqual(forecast.incidence_cos(plane, 180, 60), 1.0, places=6)
        self.assertAlmostEqual(forecast.beam_share(plane, 1000, 800, 180, 60), 0.8)

    def test_sun_behind_plane_and_overcast(self) -> None:
        plane = forecast.PlaneConfig("x", 60, 180, 5)
        self.assertEqual(forecast.beam_share(plane, 100, 500, 0, 10), 0.0)  # sun in the north
        self.assertEqual(forecast.beam_share(plane, 120, 0, 180, 30), 0.0)  # overcast: no DNI

    def test_build_series_with_dni(self) -> None:
        plane = forecast.PlaneConfig("x", 30, 180, 1, losses=0, temp_coeff=0)
        stamp = int(datetime(2026, 6, 21, 11, 30, tzinfo=UTC).timestamp())
        payload = {"minutely_15": {"time": [stamp], "global_tilted_irradiance": [900],
                                   "direct_normal_irradiance": [700], "temperature_2m": [25], "wind_speed_10m": [1]}}
        result = forecast.build_series(plane, payload, clip=False, sun=lambda w: forecast.sun_position(w, 52, 8.5))
        self.assertTrue(0.6 < result.intervals[0].beam < 0.8)


class DirectDiffuseLearningTest(unittest.TestCase):
    def test_shading_only_hits_direct_light(self) -> None:
        learner = learning.PlaneLearner(kwp=5)
        now = datetime(2026, 6, 21, 6, 0, tzinfo=UTC)
        for i in range(300):  # sunny mornings: 80 % direct light, tree blocks the direct part to 30 %
            pred = 400.0
            actual = pred * 0.2 + pred * 0.8 * 0.3
            learner.add_sample(95, 20, pred, actual, now + timedelta(minutes=i), beam_share=0.8)
        self.assertAlmostEqual(learner.factor(95, 20, now), 0.3, delta=0.05)
        self.assertEqual(learner.diffuse_factor(now), 1.0)
        # an overcast morning at the same spot is barely corrected
        self.assertGreater(learner.multiplier(95, 20, 0.1, now), 0.9)
        self.assertLess(learner.multiplier(95, 20, 0.8, now), 0.5)

    def test_overcast_learns_diffuse_factor(self) -> None:
        learner = learning.PlaneLearner(kwp=5)
        now = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
        for i in range(300):
            learner.add_sample(180, 14, 200, 170, now + timedelta(minutes=i), beam_share=0.05)
        self.assertAlmostEqual(learner.diffuse_factor(now), 0.85, delta=0.03)
        self.assertEqual(learner.bins, {})

    def test_mixed_light_is_skipped(self) -> None:
        learner = learning.PlaneLearner(kwp=5)
        self.assertFalse(learner.add_sample(180, 30, 300, 100, T0, beam_share=0.27))

    def test_old_data_version_restarts_map(self) -> None:
        old = {"samples": 50, "bins": {"9_4": [10, 100, 1.0]}, "daily": {"2026-12-04": [1, 2, 3]}}
        learner = learning.PlaneLearner.from_dict(5, 30, old)
        self.assertEqual(learner.bins, {})
        self.assertEqual(learner.samples, 0)
        self.assertIn("2026-12-04", learner.daily)


class PlannerTest(unittest.TestCase):
    def test_load_profile(self) -> None:
        profile = planner.LoadProfile(half_life_days=1)
        self.assertEqual(profile.value(10, 300), 300)
        profile.add(10, 1000)
        profile.add(10, 0)
        self.assertAlmostEqual(profile.value(10, 300), 500)
        clone = planner.LoadProfile.from_dict(1, profile.to_dict())
        self.assertAlmostEqual(clone.value(10, 0), 500)
        self.assertEqual(clone.learned_slots, 1)

    def test_best_window_prefers_surplus(self) -> None:
        pv = series([0, 1000, 2000, 3000, 3000, 2000, 1000, 0])
        flat = planner.best_window(pv, lambda i: 0, T0, T0 + Q * 8, 0.5)
        self.assertEqual(flat.start, T0 + Q * 3)
        # big consumer during the PV peak → window moves
        busy = planner.best_window(pv, lambda i: 3000 if i.start in (T0 + Q * 3, T0 + Q * 4) else 0, T0, T0 + Q * 8, 0.5)
        self.assertNotIn(busy.start, (T0 + Q * 3, T0 + Q * 4 - Q))
        self.assertIsNone(planner.best_window(series([0, 0, 0]), lambda i: 0, T0, T0 + Q * 3, 0.25))

    def test_surplus(self) -> None:
        pv = series([1000, 1000])
        self.assertAlmostEqual(planner.surplus_between(pv, lambda i: 400, T0, T0 + Q * 2), 300)
        self.assertAlmostEqual(planner.surplus_between(pv, lambda i: 400, T0 + Q, T0 + Q * 2), 150)

    def test_battery_full_time(self) -> None:
        pv = series([2000] * 8)  # 2 h of 2 kW
        plan = planner.simulate_battery(pv, lambda i: 0, T0, 50, 2000, 0, T0 + Q * 8)
        # 1000 Wh missing, 2000 W × 0.95 → 31.6 min
        self.assertAlmostEqual((plan.full_at - T0).total_seconds() / 60, 1000 / 1900 * 60, places=3)

    def test_battery_limits_and_never_full(self) -> None:
        pv = series([2000] * 4)
        plan = planner.simulate_battery(pv, lambda i: 500, T0, 0, 10_000, 1000, T0 + Q * 4)
        self.assertIsNone(plan.full_at)
        self.assertAlmostEqual(plan.soc_curve[-1][1], 1000 * 0.95 / 10_000 * 100)

    def test_battery_already_full(self) -> None:
        plan = planner.simulate_battery(series([0]), lambda i: 0, T0, 99, 5000, 0, T0 + Q, full_percent=98)
        self.assertEqual(plan.full_at, T0)


if __name__ == "__main__":
    unittest.main()
