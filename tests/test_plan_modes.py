"""Tests for the 48 h operating plan (energy clock)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys
import unittest

_BASE = Path(__file__).parents[1] / "custom_components" / "helios_oracle"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"helios_pm_{name}", _BASE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[f"helios_pm_{name}"] = module
    spec.loader.exec_module(module)
    return module


forecast = _load("forecast")
planner = _load("planner")

T0 = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)
H = timedelta(hours=1)


def hourly(watts):
    return forecast.ForecastResult([forecast.Interval(T0 + H * i, T0 + H * (i + 1), w) for i, w in enumerate(watts)])


class PlanModesTest(unittest.TestCase):
    def test_battery_day(self) -> None:
        # night 400 W load, 3 h of 2.4 kW PV, evening again
        pv = hourly([0, 0, 2400, 2400, 2400, 2400, 0, 0])
        plan = planner.plan_modes(pv, lambda i: 400, T0, T0 + 8 * H, T0, soc_percent=30, capacity_wh=5000,
                                  max_power_w=0, full_percent=100, min_percent=10)
        self.assertEqual([s.mode for s in plan], ["discharge", "discharge", "charge", "charge", "charge", "export", "discharge", "discharge"])
        self.assertAlmostEqual(plan[1].soc, 30 - 2 * 400 / 0.95 / 5000 * 100, places=3)
        self.assertEqual(plan[4].soc, 100.0)

    def test_empty_battery_imports(self) -> None:
        plan = planner.plan_modes(hourly([0, 0, 0]), lambda i: 1000, T0, T0 + 3 * H, T0, soc_percent=12,
                                  capacity_wh=5000, min_percent=10)
        self.assertEqual([s.mode for s in plan], ["discharge", "import", "import"])
        self.assertAlmostEqual(plan[-1].soc, 10.0)

    def test_without_battery_and_past(self) -> None:
        pv = hourly([0, 1000, 420])
        plan = planner.plan_modes(pv, lambda i: 400, T0, T0 + 3 * H, T0 + 2 * H)
        self.assertEqual([s.mode for s in plan], ["import", "export", "idle"])
        self.assertTrue(all(s.soc is None for s in plan))
        past = planner.plan_modes(pv, lambda i: 400, T0, T0 + 3 * H, T0 + 2 * H, soc_percent=50, capacity_wh=5000)
        self.assertEqual([s.soc for s in past][:2], [None, None])
        self.assertIsNotNone(past[2].soc)

    def test_power_limit_and_window(self) -> None:
        pv = hourly([5000])
        plan = planner.plan_modes(pv, lambda i: 0, T0, T0 + H, T0, soc_percent=0, capacity_wh=10000, max_power_w=2000, min_percent=0)
        self.assertAlmostEqual(plan[0].soc, 2000 * 0.95 / 10000 * 100)
        self.assertEqual(planner.plan_modes(pv, lambda i: 0, T0 + H, T0 + 2 * H, T0), [])


if __name__ == "__main__":
    unittest.main()
