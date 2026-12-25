"""Legends: one key per labeled artist."""

from __future__ import annotations

import math
from dataclasses import dataclass

from ._canvas import NO_LINE, Canvas, dash
from ._data import warn
from .artists import Artist, Key
from .text import Label

LOCATIONS = (
    "best",
    "upper right",
    "upper left",
    "lower left",
    "lower right",
    "upper center",
    "lower center",
    "center left",
    "center right",
    "center",
)

_KEY_W, _KEY_GAP, _COL_GAP, _PAD, _INSET = 22.0, 5.0, 12.0, 6.0, 6.0
_CLEAR = 1.5  # kept free around a legend placed by "best"


@dataclass
class LegendSpec:
    loc: str = "best"
    ncols: int = 1
    title: Label | None = None
    frame: bool = True
    fontsize: float | None = None

    def __post_init__(self) -> None:
        if self.loc not in LOCATIONS:
            raise ValueError(
                f"unknown legend loc {self.loc!r}; expected one of {', '.join(LOCATIONS)}"
            )
        self.ncols = max(1, int(self.ncols))


Entry = tuple[Label, Key]


def entries(artists: list[Artist]) -> list[Entry]:
    out = []
    for a in artists:
        key = a.legend_key() if a.label else None
        if key is not None:
            out.append((a.label, key))
    return out


@dataclass
class Box:
    """A measured legend."""

    entries: list[Entry]
    spec: LegendSpec
    size: float
    #: Heights of the rows, the first being the title's if there is one.
    row_h: list[float]
    gap: float
    col_widths: list[float]
    nrows: int
    width: float
    height: float


def measure(canvas: Canvas, items: list[Entry], spec: LegendSpec) -> Box:
    size = spec.fontsize or canvas.theme.legend_size
    ascent, descent = canvas.line_height(size)
    line = ascent + descent
    ncols = min(spec.ncols, max(len(items), 1))
    nrows = math.ceil(len(items) / ncols)
    cols = [items[c * nrows : (c + 1) * nrows] for c in range(ncols)]
    widths = [
        _KEY_W + _KEY_GAP + max((canvas.measure(lbl, size).width for lbl, _ in col), default=0.0)
        for col in cols
    ]
    gap = line * 0.55
    width = 2 * _PAD + sum(widths) + _COL_GAP * (ncols - 1)
    row_h = [
        max(line, *(canvas.measure(lbl, size).height for lbl, _ in items[r::nrows]))
        for r in range(nrows)
    ]
    if spec.title:
        e = canvas.measure(spec.title, size, "bold")
        row_h.insert(0, max(line, e.height))
        width = max(width, 2 * _PAD + e.width)
    height = 2 * _PAD + sum(row_h) + (len(row_h) - 1) * gap
    return Box(items, spec, size, row_h, gap, widths, nrows, width, height)


def draw_key(canvas: Canvas, key: Key, x0: float, x1: float, cy: float, size: float) -> None:
    cx = (x0 + x1) / 2
    if key.kind == "patch":
        h = size * 0.85
        canvas.rects(
            [x0 + 2],
            [cy - h / 2],
            [x1 - 2],
            [cy + h / 2],
            fill=key.color,
            stroke=key.edgecolor,
            width=0.8,
        )
        return
    if key.kind == "marker":
        canvas.markers(
            [cx],
            [cy],
            marker=key.marker or "o",
            size=key.markersize,
            fill=key.color,
            edge=key.edgecolor,
        )
        return
    if key.linestyle not in NO_LINE:
        canvas.path(
            [x0 + 1, x1 - 1],
            [cy, cy],
            stroke=key.color,
            width=key.linewidth,
            dash=dash(key.linestyle),
            cap="round",
        )
    if key.kind == "errorbar":
        canvas.segments([cx], [cy - 3.5], [cx], [cy + 3.5], color=key.color, width=key.linewidth)
    if key.marker:
        canvas.markers([cx], [cy], marker=key.marker, size=key.markersize, fill=key.color)


def draw(canvas: Canvas, box: Box, x: float, y: float) -> None:
    """Draw ``box`` with its top-left corner at ``(x, y)``."""
    theme = canvas.theme
    if box.spec.frame:
        canvas.rects(
            [x],
            [y],
            [x + box.width],
            [y + box.height],
            fill=theme.legend_facecolor,
            stroke=theme.legend_edgecolor,
            width=0.8,
        )
    top, rows = y + _PAD, box.row_h
    ascent, descent = canvas.line_height(box.size)
    if box.spec.title:
        canvas.text(x + _PAD, top + ascent, box.spec.title, box.size, weight="bold")
        top += rows[0] + box.gap
        rows = rows[1:]
    left = x + _PAD
    for c, col_w in enumerate(box.col_widths):
        row_y = top
        column = box.entries[c * box.nrows : (c + 1) * box.nrows]
        for (label, key), row_h in zip(column, rows, strict=False):
            # The key sits beside the first line of its label.
            mid = row_y + (ascent + descent) / 2
            draw_key(canvas, key, left, left + _KEY_W, mid, box.size)
            canvas.text(left + _KEY_W + _KEY_GAP, row_y + ascent, label, box.size)
            row_y += row_h + box.gap
        left += col_w + _COL_GAP


def place(
    canvas: Canvas, box: Box, loc: str, plot: tuple[float, float, float, float], since: int
) -> tuple[float, float]:
    """The top-left corner for a legend inside ``plot`` (x, y, w, h). "best"
    is where it hides the least of what was drawn after the first ``since``
    nodes of the scene."""
    x, y, w, h = plot
    left, right = x + _INSET, x + w - _INSET - box.width
    top, bottom = y + _INSET, y + h - _INSET - box.height
    hmid, vmid = x + (w - box.width) / 2, y + (h - box.height) / 2
    if right < left:
        left = right = hmid
    if bottom < top:
        top = bottom = vmid
    if box.width > w or box.height > h:
        warn(
            f"this legend ({box.width:.0f} x {box.height:.0f} pt) is larger than its plot "
            f"({w:.0f} x {h:.0f} pt); use fig.legend(), a smaller fontsize= or a larger figure"
        )
    spots = {
        "upper right": (right, top),
        "upper left": (left, top),
        "lower left": (left, bottom),
        "lower right": (right, bottom),
        "upper center": (hmid, top),
        "lower center": (hmid, bottom),
        "center left": (left, vmid),
        "center right": (right, vmid),
        "center": (hmid, vmid),
    }
    if loc != "best":
        return spots[loc]
    grown = [
        (sx - _CLEAR, sy - _CLEAR, box.width + 2 * _CLEAR, box.height + 2 * _CLEAR)
        for sx, sy in spots.values()
    ]
    hidden = canvas.scene.hidden(since, grown)
    # Ties go to the first spot. Where every spot hides something, the ones
    # away from the corners, and most of all the middle, must be clearly better.
    dislike = {"center": 1.5, **dict.fromkeys(list(spots)[4:8], 1.1)}
    cost = {name: c * dislike.get(name, 1.0) for name, c in zip(spots, hidden, strict=True)}
    return spots[min(cost, key=lambda name: cost[name])]
