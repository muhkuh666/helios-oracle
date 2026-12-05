"""Render the learned sky map (direct sunlight) of a plane as SVG.

Pure Python (no Home Assistant imports). View from above: zenith in the
centre, horizon on the outer ring, north up, east right.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, tzinfo
from html import escape
from math import cos, radians, sin

AZ_STEP = 10.0
EL_STEP = 5.0

SIZE = 600
CX = CY = 300
R = 240
HEIGHT = 764

NAVY = "#0E1A2B"
GRID = "#2E405C"
TEXT = "#F4EBD9"
MUTED = "#A9B4C4"
GOLD = "#F5A524"
ORANGE = "#FF7A1A"
NEUTRAL = (232, 226, 208)
LOSS = (229, 72, 77)  # shading / less than forecast
GAIN = (62, 142, 222)  # more than forecast

TEXTS = {
    "de": {
        "dirs": ["N", "NO", "O", "SO", "S", "SW", "W", "NW"],
        "samples": "Stichproben",
        "updated": "Stand",
        "empty": "Noch keine Lerndaten – die Karte füllt sich, sobald die Sonne scheint.",
        "today": "Sonnenbahn heute",
        "solstice": "Sommer / Winter",
        "now": "Sonne jetzt",
        "plane": "Ausrichtung",
        "less": "weniger",
        "more": "mehr als Prognose",
        "diffuse": "Diffuslicht",
    },
    "en": {
        "dirs": ["N", "NE", "E", "SE", "S", "SW", "W", "NW"],
        "samples": "samples",
        "updated": "as of",
        "empty": "No learning data yet – the map fills up once the sun is out.",
        "today": "Sun path today",
        "solstice": "Summer / winter",
        "now": "Sun now",
        "plane": "Orientation",
        "less": "less",
        "more": "more than forecast",
        "diffuse": "diffuse light",
    },
}

SunFn = Callable[[datetime], tuple[float, float]]


def _xy(azimuth: float, elevation: float) -> tuple[float, float]:
    r = R * (90.0 - max(min(elevation, 90.0), 0.0)) / 90.0
    a = radians(azimuth)
    return CX + r * sin(a), CY - r * cos(a)


def _sector(az0: float, el0: float) -> str:
    az1, el1 = az0 + AZ_STEP, min(el0 + EL_STEP, 90.0)
    r_out = R * (90.0 - el0) / 90.0
    r_in = R * (90.0 - el1) / 90.0
    o0, o1 = _xy(az0, el0), _xy(az1, el0)
    i1, i0 = _xy(az1, el1), _xy(az0, el1)
    return (
        f"M{o0[0]:.1f} {o0[1]:.1f} A{r_out:.1f} {r_out:.1f} 0 0 1 {o1[0]:.1f} {o1[1]:.1f} "
        f"L{i1[0]:.1f} {i1[1]:.1f} A{r_in:.1f} {r_in:.1f} 0 0 0 {i0[0]:.1f} {i0[1]:.1f} Z"
    )


def factor_color(factor: float) -> str:
    """Neutral at 1.0, red towards 0.4 (shading), blue towards 1.4 (more than forecast)."""
    if factor < 1.0:
        t, target = min((1.0 - factor) / 0.6, 1.0), LOSS
    else:
        t, target = min((factor - 1.0) / 0.4, 1.0), GAIN
    r, g, b = (round(n + (m - n) * t) for n, m in zip(NEUTRAL, target, strict=True))
    return f"#{r:02X}{g:02X}{b:02X}"


def _sun_path(sun: SunFn, day_start: datetime, tz: tzinfo, labels: bool) -> tuple[str, str]:
    points, marks = [], []
    for minutes in range(0, 24 * 60 + 1, 10):
        when = day_start + timedelta(minutes=minutes)
        az, el = sun(when)
        if el <= 0:
            if len(points) > 1:
                break
            points = []
            continue
        x, y = _xy(az, el)
        points.append(f"{x:.1f},{y:.1f}")
        local = when.astimezone(tz)
        if labels and local.minute == 0 and local.hour % 2 == 0:
            marks.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{GOLD}"/>'
                f'<text x="{x:.1f}" y="{y - 8:.1f}" fill="{GOLD}" font-size="12" text-anchor="middle">{local.hour}</text>'
            )
    return " ".join(points), "".join(marks)


def render_sky_map(
    *,
    name: str,
    cells: Sequence[tuple[float, float, float, float]],
    samples: int,
    plane_azimuth: float,
    plane_tilt: float,
    sun: SunFn,
    now: datetime,
    tz: tzinfo,
    lang: str = "de",
    diffuse_factor: float | None = None,
) -> str:
    """SVG of the learned correction factors for one plane."""
    t = TEXTS.get(lang[:2], TEXTS["en"])
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SIZE} {HEIGHT}" width="{SIZE}" height="{HEIGHT}" '
        f'font-family="Inter, Segoe UI, Roboto, sans-serif">',
        f'<rect width="{SIZE}" height="{HEIGHT}" rx="28" fill="{NAVY}"/>',
        f'<circle cx="{CX}" cy="{CY}" r="{R}" fill="#13243B"/>',
    ]

    # learned cells
    for az0, el0, factor, confidence in sorted(cells, key=lambda c: c[3]):
        parts.append(
            f'<path d="{_sector(az0, el0)}" fill="{factor_color(factor)}" '
            f'fill-opacity="{0.25 + 0.75 * confidence:.2f}" stroke="{NAVY}" stroke-width="0.6"/>'
        )

    # grid: elevation rings and azimuth spokes
    for el in (15, 30, 45, 60, 75):
        r = R * (90 - el) / 90
        parts.append(f'<circle cx="{CX}" cy="{CY}" r="{r:.1f}" fill="none" stroke="{GRID}" stroke-dasharray="3 5"/>')
        parts.append(f'<text x="{CX + 4}" y="{CY - r + 13:.1f}" fill="{MUTED}" font-size="11">{el}°</text>')
    parts.append(f'<circle cx="{CX}" cy="{CY}" r="{R}" fill="none" stroke="{GRID}" stroke-width="2"/>')
    for i, label in enumerate(t["dirs"]):
        az = i * 45
        x0, y0 = _xy(az, 90)
        x1, y1 = _xy(az, 0)
        parts.append(f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" stroke="{GRID}" stroke-width="1"/>')
        lx, ly = CX + (R + 24) * sin(radians(az)), CY - (R + 24) * cos(radians(az))
        weight = "700" if i % 2 == 0 else "400"
        parts.append(
            f'<text x="{lx:.1f}" y="{ly + 5:.1f}" fill="{TEXT}" font-size="15" font-weight="{weight}" text-anchor="middle">{label}</text>'
        )

    # plane orientation marker
    a = radians(plane_azimuth)
    tip = (CX + (R + 4) * sin(a), CY - (R + 4) * cos(a))
    left = (CX + (R + 16) * sin(a - 0.05), CY - (R + 16) * cos(a - 0.05))
    right = (CX + (R + 16) * sin(a + 0.05), CY - (R + 16) * cos(a + 0.05))
    parts.append(
        f'<polygon points="{tip[0]:.1f},{tip[1]:.1f} {left[0]:.1f},{left[1]:.1f} {right[0]:.1f},{right[1]:.1f}" fill="{GOLD}"/>'
    )

    # sun paths: solstices (faint) and today (with hours)
    year = now.astimezone(tz).year
    for month in (6, 12):
        start = datetime(year, month, 21, tzinfo=tz)
        line, _ = _sun_path(sun, start, tz, labels=False)
        if line:
            parts.append(f'<polyline points="{line}" fill="none" stroke="{NAVY}" stroke-opacity="0.55" stroke-width="4"/>')
            parts.append(
                f'<polyline points="{line}" fill="none" stroke="{TEXT}" stroke-opacity="0.8" stroke-width="1.5" stroke-dasharray="6 6"/>'
            )
    local_now = now.astimezone(tz)
    today = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    line, marks = _sun_path(sun, today, tz, labels=True)
    if line:
        parts.append(f'<polyline points="{line}" fill="none" stroke="{GOLD}" stroke-width="2.5"/>')
        parts.append(marks)
    az_now, el_now = sun(now)
    if el_now > 0:
        x, y = _xy(az_now, el_now)
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="9" fill="{ORANGE}" stroke="{NAVY}" stroke-width="2"/>')

    if not cells:
        parts.append(
            f'<text x="{CX}" y="{CY + 4}" fill="{MUTED}" font-size="14" text-anchor="middle">{escape(t["empty"])}</text>'
        )

    # footer: title, stats, legend
    y0 = 2 * CY + 28
    parts.append(f'<text x="32" y="{y0}" fill="{TEXT}" font-size="22" font-weight="700">{escape(name)}</text>')
    parts.append(
        f'<text x="32" y="{y0 + 24}" fill="{MUTED}" font-size="12">'
        f'{t["plane"]} {plane_azimuth:g}° / {plane_tilt:g}° · {samples} {t["samples"]} · '
        f'{t["updated"]} {local_now:%d.%m. %H:%M}'
        + (f' · {t["diffuse"]} {diffuse_factor * 100:.0f} %' if diffuse_factor is not None else "")
        + "</text>"
    )
    lx, ly, lw = 32, y0 + 48, 260
    parts.append('<defs><linearGradient id="lg" x1="0" x2="1">')
    for stop, f in ((0, 0.4), (0.6, 1.0), (1, 1.4)):
        parts.append(f'<stop offset="{stop}" stop-color="{factor_color(f)}"/>')
    parts.append("</linearGradient></defs>")
    parts.append(f'<rect x="{lx}" y="{ly}" width="{lw}" height="12" rx="6" fill="url(#lg)"/>')
    for pos, label in ((0, "40 %"), (0.6, "100 %"), (1, "140 %")):
        parts.append(
            f'<text x="{lx + lw * pos:.0f}" y="{ly + 28}" fill="{MUTED}" font-size="11" text-anchor="middle">{label}</text>'
        )
    parts.append(f'<text x="{lx}" y="{ly - 6}" fill="{MUTED}" font-size="11">{t["less"]}</text>')
    parts.append(f'<text x="{lx + lw}" y="{ly - 6}" fill="{MUTED}" font-size="11" text-anchor="end">{t["more"]}</text>')
    # path legend
    kx = 340
    parts.append(f'<line x1="{kx}" y1="{ly}" x2="{kx + 26}" y2="{ly}" stroke="{GOLD}" stroke-width="2.5"/>')
    parts.append(f'<text x="{kx + 34}" y="{ly + 4}" fill="{MUTED}" font-size="12">{t["today"]}</text>')
    parts.append(
        f'<line x1="{kx}" y1="{ly + 20}" x2="{kx + 26}" y2="{ly + 20}" stroke="{TEXT}" stroke-opacity="0.35" stroke-width="1.5" stroke-dasharray="6 6"/>'
    )
    parts.append(f'<text x="{kx + 34}" y="{ly + 24}" fill="{MUTED}" font-size="12">{t["solstice"]}</text>')
    parts.append(f'<circle cx="{kx + 13}" cy="{ly + 40}" r="6" fill="{ORANGE}"/>')
    parts.append(f'<text x="{kx + 34}" y="{ly + 44}" fill="{MUTED}" font-size="12">{t["now"]}</text>')
    parts.append("</svg>")
    return "".join(parts)
