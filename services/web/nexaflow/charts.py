"""Geometry for the server-rendered SVG charts (no client-side charting library)."""
from __future__ import annotations

from decimal import Decimal


def _nice_max(value: float) -> float:
    if value <= 0:
        return 1.0
    magnitude = 10 ** (len(str(int(value))) - 1)
    for step in (1, 2, 2.5, 5, 10):
        top = step * magnitude
        if top >= value:
            return float(top)
    return float(value)


def bar_chart(series: list[tuple[str, float]], width: int = 640, height: int = 220, pad_left: int = 56,
              pad_bottom: int = 28, pad_top: int = 12) -> dict:
    values = [float(v or 0) for _, v in series]
    top = _nice_max(max(values) if values else 0)
    plot_w = width - pad_left - 12
    plot_h = height - pad_bottom - pad_top
    n = max(len(series), 1)
    slot = plot_w / n
    bar_w = max(slot * 0.62, 4)
    bars = []
    for i, ((label, _), value) in enumerate(zip(series, values)):
        h = 0 if top == 0 else plot_h * value / top
        x = pad_left + i * slot + (slot - bar_w) / 2
        bars.append({"x": round(x, 1), "y": round(pad_top + plot_h - h, 1), "w": round(bar_w, 1), "h": round(h, 1),
                     "label": label, "value": value, "lx": round(x + bar_w / 2, 1)})
    grid = []
    for k in range(5):
        v = top * k / 4
        y = pad_top + plot_h - plot_h * k / 4
        grid.append({"y": round(y, 1), "label": _short(v)})
    return {"width": width, "height": height, "bars": bars, "grid": grid, "x0": pad_left, "x1": width - 12,
            "base": pad_top + plot_h, "label_y": height - 8}


def hbars(series: list[tuple[str, float]]) -> list[dict]:
    values = [float(v or 0) for _, v in series]
    top = max(values) if values and max(values) > 0 else 1
    return [{"label": label, "value": v, "pct": round(100 * v / top, 1)} for (label, _), v in zip(series, values)]


def _short(v: float) -> str:
    v = float(v)
    if v >= 1_000_000:
        return f"{v / 1_000_000:.1f}m"
    if v >= 1000:
        return f"{v / 1000:.0f}k"
    return f"{v:.0f}"


def to_float(v) -> float:
    if isinstance(v, Decimal):
        return float(v)
    return float(v or 0)
