"""Polar axes: marks at ``(theta, r)`` on a circular grid.

    fig, ax = pp.subplots(projection="polar")
    ax.line(theta, r)
    ax.set(theta_zero="N", theta_direction=-1, rmax=2)

Angles are radians, counter-clockwise from east unless set otherwise.
"""

from __future__ import annotations

import builtins
import copy
import math
from array import array
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any, Literal, NamedTuple

from . import _check, _core, _hints, _legend
from . import _data as data
from ._canvas import Canvas
from ._frame import (
    ANY,
    Layout,
    Place,
    Rooms,
    draw_artists,
    draw_title,
    measure_title,
    part_name,
    thinned,
    touch,
)
from ._legend import Rect
from .artists import Artist, Band, Line, Scatter, View
from .axes import AxesBase, Color
from .scales import nice_ticks
from .text import Label
from .ticker import plain

__all__ = ["PolarAxes"]

_ZERO = {"E": 0.0, "N": math.pi / 2, "W": math.pi, "S": -math.pi / 2}


@dataclass
class _PolarMark:
    """A mark stored in polar coordinates, drawn through a cartesian artist."""

    artist: Artist
    theta: Any
    r: Any


Disc = tuple[float, float, float]  # center and radius


class _AngleLabel(NamedTuple):
    text: str
    cos: float
    sin: float
    width: float
    height: float

    def box(self, disc: Disc, gap: float) -> Rect:
        """Where the label stands, ``gap`` outside the disc."""
        cx, cy, radius = disc
        w, h = self.width, self.height
        out = radius + gap + w / 2 * abs(self.cos) + h / 2 * abs(self.sin)
        return cx + out * self.cos - w / 2, cy - out * self.sin - h / 2, w, h


def _reach(box: Rect, x: float, y: float) -> float:
    """The distance from ``(x, y)`` to the farthest corner of ``box``."""
    left, top, w, h = box
    return math.hypot(max(x - left, left + w - x), max(y - top, top + h - y))


def _fit_disc(
    labels: list[_AngleLabel], rect: Rect, gap: float, legend: _legend.Box | None
) -> tuple[Disc, tuple[float, float] | None]:
    """The largest disc that fits in ``rect`` with its angle labels, and where
    the legend goes if it is to stand in a corner. The disc then moves aside,
    and shrinks if it must, to leave that corner free."""
    x, y, w, h = rect
    full = min(w, h) / 2
    for lab in labels:
        c, s = abs(lab.cos), abs(lab.sin)
        off = gap + lab.width / 2 * c + lab.height / 2 * s
        if c > 1e-9:
            full = min(full, (w / 2 - lab.width / 2 - off * c) / c)
        if s > 1e-9:
            full = min(full, (h / 2 - lab.height / 2 - off * s) / s)
    full = max(full, 1.0)
    centered = (x + w / 2, y + h / 2, full)
    if legend is None:
        return centered, None
    corners = ("upper right", "upper left", "lower left", "lower right")
    spots = _legend.spots(legend, rect)
    loc = legend.spec.loc
    best: tuple[float, float, Disc, tuple[float, float]] | None = None
    for name in corners if loc == "best" else {loc}.intersection(corners):
        keep_out = (*spots[name], legend.width, legend.height)
        away = (1 if "left" in name else -1, 1 if "upper" in name else -1)
        for step in range(21):
            radius = full * (1 - 0.02 * step)
            found = _beside(labels, rect, gap, keep_out, away, radius)
            if found:
                shift, disc = found
                if best is None or (radius, -shift) > best[:2]:
                    best = (radius, -shift, disc, spots[name])
                break
    return (best[2], best[3]) if best else (centered, None)


def _beside(
    labels: list[_AngleLabel],
    rect: Rect,
    gap: float,
    keep_out: Rect,
    away: tuple[int, int],
    radius: float,
) -> tuple[float, Disc] | None:
    """A disc of ``radius`` in ``rect`` that is clear of ``keep_out``, as near
    to the middle as possible: how far it moved ``away``, and the disc."""
    x, y, w, h = rect
    boxes = [lab.box((0.0, 0.0, radius), gap) for lab in labels]
    slack = (
        w / 2 - max([radius, *(max(-b[0], b[0] + b[2]) for b in boxes)]),
        h / 2 - max([radius, *(max(-b[1], b[1] + b[3]) for b in boxes)]),
    )
    left, top, kw, kh = keep_out
    for i in range(9):
        t = i / 8
        cx = x + w / 2 + away[0] * t * slack[0]
        cy = y + h / 2 + away[1] * t * slack[1]
        near = math.hypot(max(left - cx, 0, cx - left - kw), max(top - cy, 0, cy - top - kh))
        if near >= radius + gap and not any(
            touch((b[0] + cx, b[1] + cy, b[2], b[3]), keep_out, gap / 2) for b in boxes
        ):
            return t, (cx, cy, radius)
    return None


@dataclass(kw_only=True)
class _Plan(Layout):
    rlim: tuple[float, float]


@_hints.explained
class PolarAxes(AxesBase):
    """Axes in polar coordinates."""

    _HINTS = _hints.POLAR

    def __init__(self, theme: Any, figure: Any = None) -> None:
        super().__init__(theme, figure)
        self._marks: list[_PolarMark] = []
        self._rmin: float | None = None
        self._rmax: float | None = None
        self._rticks: list[float] | None = None
        self._thetagrids = [i * 45.0 for i in range(8)]
        self._zero = 0.0
        self._direction = 1
        self._rlabel: float | None = None  # where the data leave room

    def _mark(
        self, artist: Artist, theta: Any, r: Any, label: Any, zorder: float, alpha: float
    ) -> Any:
        name = "fill" if isinstance(artist, Band) else type(artist).__name__.lower()
        theta, r = data.column(theta, f"{name}(): theta"), data.column(r, f"{name}(): r")
        data.same_length(name, theta=theta, r=r)
        self._marks.append(_PolarMark(artist, theta, r))
        return self._add(artist, label, zorder, alpha)

    def line(
        self,
        theta: Any,
        r: Any,
        *,
        color: Color = None,
        linewidth: float | None = None,
        linestyle: str = "solid",
        marker: str | None = None,
        markersize: float | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Line:
        """A line through ``(theta, r)`` points.

        ``theta`` is in radians.

        For ``color``, ``linewidth``, ``linestyle``, ``marker``, ``markersize``,
        ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        art = Line(
            [],
            [],
            self._color(color, alpha),
            self.theme.line_width if linewidth is None else linewidth,
            linestyle,
            marker,
            self.theme.marker_size if markersize is None else markersize,
        )
        return self._mark(art, theta, r, label, zorder, alpha)

    def scatter(
        self,
        theta: Any,
        r: Any,
        *,
        color: Color = None,
        size: float | None = None,
        marker: str = "o",
        edgecolor: Color = None,
        edgewidth: float | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Scatter:
        """Markers at ``(theta, r)`` points.

        ``theta`` is in radians, and ``size`` is a diameter in points.

        For ``color``, ``marker``, ``edgecolor``, ``edgewidth``, ``alpha``, ``label``
        and ``zorder``, see `Axes`.
        """
        art = Scatter(
            [],
            [],
            self._color(color, alpha, "marker"),
            self.theme.marker_size if size is None else size,
            marker,
            None if edgecolor is None else self.theme.color(edgecolor),
            self._width(edgewidth, 1.0),
        )
        return self._mark(art, theta, r, label, zorder, alpha)

    def fill(
        self,
        theta: Any,
        r: Any,
        *,
        color: Color = None,
        alpha: float = 0.3,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Band:
        """Fill the region enclosed by ``(theta, r)`` (closed back to the start).

        ``theta`` is in radians.

        For ``color``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        art = Band([], [], [], self._color(color, alpha, "band"))
        return self._mark(art, theta, r, label, zorder, alpha)

    def _drop(self, marks: builtins.set[Artist]) -> None:
        super()._drop(marks)
        self._marks = [m for m in self._marks if m.artist not in marks]

    def set(
        self,
        *,
        title: Label | None = None,
        title_loc: Literal["left", "center", "right"] | None = None,
        letter: Label | None = None,
        rmin: float | None = None,
        rmax: float | None = None,
        rticks: Sequence[float] | None = None,
        thetagrids: Sequence[float] | None = None,
        theta_zero: str | float | None = None,
        theta_direction: int | None = None,
        rlabel_angle: float | None = None,
    ) -> PolarAxes:
        """``title_loc`` aligns the title and ``letter`` is a panel letter, as in
        `Axes.set`. ``rmin``/``rmax`` are the radii at the center and the rim (by default
        0, or the lowest value if some are negative, and the highest value).
        Points below ``rmin`` are not drawn, and fills stop at the center.
        ``rticks`` and ``thetagrids`` (degrees) place grid lines; ``theta_zero``
        is ``"E"``, ``"N"``, ``"W"``, ``"S"`` or radians; ``theta_direction`` is
        1 (counter-clockwise) or -1; ``rlabel_angle`` is where radial labels
        sit, in degrees (by default where they cover the least data).

        ``title`` is text, and may hold math.
        """
        self._set_title(title, title_loc, letter)
        if rmin is not None:
            self._rmin = _check.finite("rmin", rmin)
        if rmax is not None:
            self._rmax = _check.finite("rmax", rmax)
        if rticks is not None:
            self._rticks = [_check.finite("rticks", v) for v in _check.many("rticks", rticks)]
        if thetagrids is not None:
            grids = _check.many("thetagrids", thetagrids)
            self._thetagrids = [_check.finite("thetagrids", v) for v in grids]
        if theta_zero is not None:
            if isinstance(theta_zero, str):
                theta_zero = _ZERO[_check.choice("theta_zero", theta_zero.upper(), _ZERO)]
            self._zero = _check.finite("theta_zero", theta_zero)
        if theta_direction is not None:
            if theta_direction not in (1, -1):
                raise ValueError("theta_direction must be 1 or -1")
            self._direction = theta_direction
        if rlabel_angle is not None:
            self._rlabel = _check.finite("rlabel_angle", rlabel_angle)
        return self

    def get_rlim(self) -> tuple[float, float]:
        """The radii at the center and at the rim."""
        spans = [r for m in self._marks if (r := _core.finite_range(m.r))]
        rmin, rmax = self._rmin, self._rmax
        if rmin is None:
            rmin = min([0.0, *(lo for lo, _ in spans)])
            if rmax is not None and rmax <= rmin:
                rmin = rmax - 1.0
        if rmax is None:
            rmax = max((hi for _, hi in spans), default=1.0)
            rmax = rmax if rmax > rmin else rmin + 1.0
        elif rmax <= rmin:
            raise ValueError(f"rmax must be greater than rmin, got rmin={rmin:g} and rmax={rmax:g}")
        return rmin, rmax

    # -- rendering --------------------------------------------------------------

    def _measure(self, canvas: Canvas, size: tuple[float, float], room: Rooms = ANY) -> _Plan:
        plan = _Plan(rlim=self.get_rlim())
        measure_title(canvas, self, plan, room[0])
        return plan

    def _angle(self, theta: float) -> float:
        return self._zero + self._direction * theta

    def _unit(self, m: _PolarMark, rmin: float) -> tuple[Any, Any]:
        """The points of a mark in the unit frame. Those inside the center must
        not end up on the opposite side."""
        inside = 0.0 if isinstance(m.artist, Band) else math.nan
        turn = (self._zero, float(self._direction))
        x, y = _core.polar(m.theta, m.r, turn, rmin, inside)
        return array("d", x), array("d", y)

    def _draw(self, canvas: Canvas, plan: _Plan, place: Place) -> None:
        th = canvas.theme
        rect, size = place.plot, th.tick_label_size
        labels = []
        for d in self._thetagrids:
            e = canvas.measure(f"{d:g}°", size)
            a = self._angle(math.radians(d))
            labels.append(_AngleLabel(f"{d:g}°", math.cos(a), math.sin(a), e.width, e.height))
        items = _legend.entries(self._artists) if self._legend else []
        box = _legend.measure(canvas, items, self._legend) if self._legend and items else None
        (cx, cy, radius), corner = _fit_disc(labels, rect, size / 2, box)
        rmin, rmax = plan.rlim
        k = radius / ((rmax - rmin) or 1.0)
        # Data are drawn in a unit frame: x = (r - rmin) cos(a), y = (r - rmin) sin(a).
        tf = _core.Transform(k, cx, -k, cy)
        view = View(tf, cx - radius, cy - radius, 2 * radius, 2 * radius, (-1, 1), (-1, 1))

        circle = [2 * math.pi * i / 128 for i in range(129)]
        rgrid = (
            [(v, plain(v, th.unicode_minus)) for v in self._rticks]
            if self._rticks is not None
            else nice_ticks(rmin, rmax, 5, th.unicode_minus)
        )
        rgrid = [(v, s) for v, s in rgrid if rmin < v <= rmax + 1e-9]
        for d in self._thetagrids:
            a = self._angle(math.radians(d))
            canvas.segments(
                [cx],
                [cy],
                [cx + radius * math.cos(a)],
                [cy - radius * math.sin(a)],
                color=th.grid_color,
                width=th.grid_width,
            )
        for v, _ in rgrid:
            rr = (v - rmin) * k
            canvas.path(
                [cx + rr * math.cos(t) for t in circle],
                [cy - rr * math.sin(t) for t in circle],
                stroke=th.grid_color,
                width=th.grid_width,
            )
        canvas.path(
            [cx + radius * math.cos(t) for t in circle],
            [cy - radius * math.sin(t) for t in circle],
            stroke=th.spine_color,
            width=th.spine_width,
        )

        since = canvas.scene.count()  # what the legend must keep clear of
        with canvas.group(clip_circle=(cx, cy, radius + th.spine_width)):
            for m in sorted(self._marks, key=lambda m: m.artist.zorder):
                xs, ys = self._unit(m, rmin)
                if isinstance(m.artist, Band):  # filled as a closed polygon
                    with canvas.group(name=part_name(m.artist)):
                        canvas.path(xs, ys, tf, fill=m.artist.color, close=True)
                else:
                    art: Any = copy.copy(m.artist)  # the mark itself stays as it is
                    vars(art).update(xs=xs, ys=ys)
                    draw_artists(canvas, [art], view)

        rings = [((v - rmin) * k, s) for v, s in rgrid]
        self._draw_radii(canvas, rings, (cx, cy, radius), since)
        for lab in labels:
            x, y, w, h = lab.box((cx, cy, radius), size / 2)
            canvas.text(x + w / 2, y + h / 2, lab.text, size, ha="center", va="center")
        draw_title(canvas, self, plan, place, rect)
        if self._legend and box:
            at = corner or _legend.place(canvas, box, self._legend.loc, rect, since)
            _legend.draw(canvas, box, *at)

    def _draw_radii(
        self, canvas: Canvas, rings: list[tuple[float, str]], disc: Disc, since: int
    ) -> None:
        """Label the circles, each just outside its own, along the angle where
        that hides the least of what was drawn after node ``since``."""
        th, (cx, cy, radius) = canvas.theme, disc
        size = th.tick_label_size

        def along(degrees: float) -> list[tuple[str, Rect]]:
            a = self._angle(math.radians(degrees))
            c, s = math.cos(a), math.sin(a)
            out: list[tuple[str, Rect]] = []
            for r, text in rings:
                e = canvas.measure(text, size)
                x = cx + r * c + (2.0 if c > -1e-9 else -2.0 - e.width)
                y = cy - r * s - (e.ascent if s > -1e-9 else 0.0)
                out.append((text, (x, y, e.width, e.ascent)))
            # One that reaches past the rim would run into the angle labels.
            inside = [(t, b) for t, b in out if _reach(b, cx, cy) <= radius] or out[-1:]
            return [inside[i] for i in thinned([b for _, b in inside], 2.0, first=False)]

        if self._rlabel is not None:
            chosen = along(self._rlabel)
        else:
            grid = sorted({d % 360 for d in self._thetagrids}) or [0.0]
            middles = [(a + b) / 2 for a, b in pairwise([*grid, grid[0] + 360])]
            tried = [along(d) for d in middles[:: math.ceil(len(middles) / 8)]]
            boxes = [b for labels in tried for _, b in labels]
            hidden = iter(canvas.scene.hidden(since, boxes))
            cost = [sum(next(hidden) for _ in labels) for labels in tried]
            chosen = tried[cost.index(min(cost))]
        r, g, b, _ = th.background
        for text, (x, y, w, h) in chosen:
            canvas.rects([x - 1], [y - 1], [x + w + 1], [y + h + 1], fill=(r, g, b, 190))
            canvas.text(x, y + h, text, size)
