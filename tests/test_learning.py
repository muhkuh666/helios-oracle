"""Unit tests for sun position, correction and the self-learning model."""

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

UTC = timezone.utc
NOW = datetime(2026, 6, 21, 12, 0, tzinfo=UTC)
LAT, LON = 52.0, 8.5  # Bielefeld


class SunTest(unittest.TestCase):
    def test_summer_noon(self) -> None:
        # Solar noon in Bielefeld ≈ 11:26 UTC; max elevation ≈ 90 − 52 + 23.44
        az, el = forecast.sun_position(datetime(2026, 6, 21, 11, 26, tzinfo=UTC), LAT, LON)
        self.assertAlmostEqual(el, 61.4, delta=0.7)
        self.assertAlmostEqual(az, 180.0, delta=3.0)

    def test_morning_east_evening_west(self) -> None:
        az_m, el_m = forecast.sun_position(datetime(2026, 6, 21, 5, 0, tzinfo=UTC), LAT, LON)
        az_e, el_e = forecast.sun_position(datetime(2026, 6, 21, 18, 0, tzinfo=UTC), LAT, LON)
        self.assertTrue(50 < az_m < 110 and el_m > 0)
        self.assertTrue(250 < az_e < 310 and el_e > 0)

    def test_winter_night(self) -> None:
        _, el = forecast.sun_position(datetime(2026, 12, 21, 23, 0, tzinfo=UTC), LAT, LON)
        self.assertLess(el, -40)


class CorrectionTest(unittest.TestCase):
    def test_factor_then_clip(self) -> None:
        plane = forecast.PlaneConfig("x", 30, 180, 10, inverter_kw=3)
        raw = forecast.ForecastResult([forecast.Interval(NOW, NOW + timedelta(minutes=15), 4000.0)])
        self.assertEqual(forecast.apply_correction(plane, raw).intervals[0].watts, 3000)
        self.assertEqual(forecast.apply_correction(plane, raw, lambda _: 0.5).intervals[0].watts, 2000)


class LearnerTest(unittest.TestCase):
    def test_no_data_is_neutral(self) -> None:
        learner = learning.PlaneLearner(kwp=5)
        self.assertEqual(learner.factor(180, 40, NOW), 1.0)

    def test_learns_shading_only_where_it_happens(self) -> None:
        learner = learning.PlaneLearner(kwp=5)
        for i in range(200):  # morning sun in the east is shaded: only 40 % arrives
            learner.add_sample(95, 22, 500, 200, NOW + timedelta(minutes=i))
        self.assertAlmostEqual(learner.factor(95, 22, NOW), 0.4, delta=0.03)
        self.assertEqual(learner.factor(200, 50, NOW), 1.0)  # midday untouched

    def test_prior_keeps_few_samples_close_to_one(self) -> None:
        learner = learning.PlaneLearner(kwp=5)
        learner.add_sample(180, 40, 300, 150, NOW)
        self.assertGreater(learner.factor(180, 40, NOW), 0.85)

    def test_outlier_cap(self) -> None:
        learner = learning.PlaneLearner(kwp=1)
        for _ in range(500):
            learner.add_sample(180, 40, 100, 10_000, NOW)
        self.assertLessEqual(learner.factor(180, 40, NOW), learning.SAMPLE_RATIO_CAP + 1e-9)

    def test_half_life(self) -> None:
        learner = learning.PlaneLearner(kwp=1, half_life_days=10)
        for _ in range(500):
            learner.add_sample(180, 40, 200, 100, NOW)
        early = learner.factor(180, 40, NOW)
        later = learner.factor(180, 40, NOW + timedelta(days=200))
        self.assertLess(early, 0.6)
        self.assertGreater(later, 0.95)

    def test_night_ignored(self) -> None:
        learner = learning.PlaneLearner(kwp=1)
        self.assertFalse(learner.add_sample(0, -5, 100, 0, NOW))
        self.assertEqual(learner.factor(0, -5, NOW), 1.0)

    def test_persistence_roundtrip(self) -> None:
        learner = learning.PlaneLearner(kwp=5)
        for _ in range(50):
            learner.add_sample(120, 30, 400, 300, NOW)
        learner.add_daily("2026-06-21", 20000, 18000, 17000)
        clone = learning.PlaneLearner.from_dict(5, 30, learner.to_dict())
        self.assertAlmostEqual(clone.factor(120, 30, NOW), learner.factor(120, 30, NOW), places=3)
        self.assertEqual(clone.samples, 50)
        self.assertAlmostEqual(clone.daily_error("2026-06-21"), (18000 - 17000) / 17000 * 100)
        self.assertGreater(clone.daily_error("2026-06-21", raw=True), clone.daily_error("2026-06-21"))

    def test_daily_history_trimmed(self) -> None:
        learner = learning.PlaneLearner(kwp=1)
        for d in range(40):
            learner.add_daily(f"2026-01-{d:02d}", 1, 1, 1)
        self.assertEqual(len(learner.daily), learning.DAILY_HISTORY_DAYS)


class IntegratorTest(unittest.TestCase):
    def test_constant_power_and_slot_split(self) -> None:
        integ = learning.PowerIntegrator()
        t0 = datetime(2026, 6, 21, 10, 0, tzinfo=UTC)
        integ.update(t0, 1000)
        integ.update(t0 + timedelta(minutes=10), 2000)
        integ.advance(t0 + timedelta(minutes=20))
        done = integ.pop_finished()
        self.assertEqual(len(done), 1)
        start, wh, covered = done[0]
        self.assertEqual(start, t0)
        self.assertAlmostEqual(wh, 1000 * 10 / 60 + 2000 * 5 / 60)
        self.assertEqual(covered, 900)
        self.assertAlmostEqual(integ.energy, 2000 * 5 / 60)

    def test_unavailable_reduces_coverage(self) -> None:
        integ = learning.PowerIntegrator()
        t0 = datetime(2026, 6, 21, 10, 0, tzinfo=UTC)
        integ.update(t0, 500)
        integ.update(t0 + timedelta(minutes=5), None)
        integ.advance(t0 + timedelta(minutes=15))
        (_, wh, covered), = integ.pop_finished()
        self.assertEqual(covered, 300)
        self.assertAlmostEqual(wh, 500 * 5 / 60)

    def test_first_partial_slot(self) -> None:
        integ = learning.PowerIntegrator()
        t0 = datetime(2026, 6, 21, 10, 7, tzinfo=UTC)
        integ.update(t0, 100)
        integ.advance(t0 + timedelta(minutes=8))
        (start, _, covered), = integ.pop_finished()
        self.assertEqual(start, datetime(2026, 6, 21, 10, 0, tzinfo=UTC))
        self.assertEqual(covered, 480)


if __name__ == "__main__":
    unittest.main()
