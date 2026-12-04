"""Tests for the sky map SVG renderer."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys
import unittest
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

_BASE = Path(__file__).parents[1] / "custom_components" / "helios_oracle"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"helios_{name}", _BASE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[f"helios_{name}"] = module
    spec.loader.exec_module(module)
    return module


forecast = _load("forecast")
learning = _load("learning")
skymap = _load("skymap")

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
TZ = ZoneInfo("Europe/Berlin")


def sun(when):
    return forecast.sun_position(when, 52.0, 8.5)


class SkyMapTest(unittest.TestCase):
    def _render(self, cells, name="Dach <Süd> & Ost", lang="de"):
        svg = skymap.render_sky_map(
            name=name, cells=cells, samples=len(cells), plane_azimuth=180, plane_tilt=30,
            sun=sun, now=NOW, tz=TZ, lang=lang,
        )
        ET.fromstring(svg)  # must be well-formed XML
        return svg

    def test_empty_map_is_valid_and_escaped(self) -> None:
        svg = self._render([])
        self.assertIn("Noch keine Lerndaten", svg)
        self.assertIn("Dach &lt;Süd&gt; &amp; Ost", svg)

    def test_cells_are_drawn(self) -> None:
        learner = learning.PlaneLearner(kwp=5)
        for i in range(100):
            learner.add_sample(95, 12, 400, 120, NOW + timedelta(minutes=i))
            learner.add_sample(180, 15, 400, 400, NOW + timedelta(minutes=i))
        cells = learner.cells(NOW)
        self.assertEqual(len(cells), 2)
        shaded = next(c for c in cells if c[0] == 90)
        self.assertLess(shaded[2], 0.5)
        svg = self._render(cells, lang="en")
        self.assertEqual(svg.count("<path"), 2)
        self.assertIn(skymap.factor_color(shaded[2]), svg)
        self.assertIn(">E<", svg)

    def test_colors(self) -> None:
        self.assertEqual(skymap.factor_color(1.0), "#E8E2D0")
        self.assertEqual(skymap.factor_color(0.2), "#E5484D")
        self.assertEqual(skymap.factor_color(2.0), "#3E8EDE")


if __name__ == "__main__":
    unittest.main()
