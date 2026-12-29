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
from collections.abc import Sequence, Sized
from dataclasses import dataclass
from itertools import pairwise
from typing import Any, Literal, NamedTuple

from . import _check, _core, _hints, _legend
from . import _data as data
from ._canvas import Canvas, HAlign, Style, VAlign, Weight
from ._frame import (
    ANY,
    Layout,
    Place,
    Rooms,
    draw_artists,
    draw_colorbar,
    draw_legend,
    draw_title,
    measure_colorbars,
    measure_legend,
    measure_title,
    part_name,
    thinned,
    touch,
)
from ._legend import Rect
from .artists import Artist, Band, Line, Rects, Scatter, Text, View
from .axes import AxesBase, Cmap, Color, Colors, NormLike, Sizes
from .scales import nice_ticks
from .text import Label, as_label
from .ticker import plain

__all__ = ["PolarAxes"]

TAU = 2 * math.pi
ARC = math.radians(2)  # between two points along the arc of a bar
_ZERO = {"E": 0.0, "N": math.pi / 2, "W": math.pi, "S": -math.pi / 2}


@dataclass
class _PolarMark:
    """A mark stored in polar coordinates, drawn through a cartesian artist. The
    edges of bars are in the artist itself."""

    artist: Artist
    theta: Any = ()
    r: Any = ()

    def radii(self) -> tuple[Any, ...]:
        """The columns of radii that have to be in view."""
        if isinstance(self.artist, Text):
            return ()
        return (self.artist.y0, self.artist.y1) if isinstance(self.artist, Rects) else (self.r,)


Disc = tuple[float, float, float]  # center and radius


class _AngleLabel(NamedTuple):
    text: Label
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


def _outlines(bars: Rects) -> tuple[Any, Any, list[int]]:
    """The outlines of polar bars, one after the other: the angles and radii of their
    corners and of points along their arcs, and how many each has."""
    theta, r, counts = array("d"), array("d"), []
    for t0, r0, t1, r1 in zip(bars.x0, bars.y0, bars.x1, bars.y1, strict=True):
        if r0 == r1 or not all(map(math.isfinite, (t0, r0, t1, r1))):
            counts.append(0)
            continue
        steps = max(1, math.ceil(abs(t1 - t0) / ARC))
        arc = [t0 + (t1 - t0) * i / steps for i in range(steps + 1)]
        theta.extend(arc + arc[::-1])
        r.extend([r0] * len(arc) + [r1] * len(arc))
        counts.append(2 * len(arc))
    return theta, r, counts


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
        self._thetalabels: list[Label] | None = None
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
        c: Any = None,
        color: Color = None,
        linewidth: float | None = None,
        linestyle: str = "solid",
        marker: str | None = None,
        markersize: float | None = None,
        cmap: Cmap | None = None,
        norm: NormLike = None,
        vmin: float | None = None,
        vmax: float | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Line:
        """A line through ``(theta, r)`` points.

        ``theta`` is in radians. ``c`` gives each point a value, and the line is
        colored along its length through ``cmap`` and ``norm``.

        For ``color``, ``linewidth``, ``linestyle``, ``marker``, ``markersize``,
        ``vmin``, ``vmax``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        theta = data.column(theta, "line(): theta")
        art = Line(
            [],
            [],
            linewidth=self.theme.line_width if linewidth is None else linewidth,
            linestyle=linestyle,
            marker=marker,
            markersize=self.theme.marker_size if markersize is None else markersize,
            **self._shades("line", len(theta), c, color, (cmap, norm, vmin, vmax), alpha, "line"),
        )
        return self._mark(art, theta, r, label, zorder, alpha)

    def scatter(
        self,
        theta: Any,
        r: Any,
        *,
        c: Any = None,
        color: Colors = None,
        size: Sizes = None,
        marker: str = "o",
        cmap: Cmap | None = None,
        norm: NormLike = None,
        vmin: float | None = None,
        vmax: float | None = None,
        edgecolor: Color = None,
        edgewidth: float | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Scatter:
        """Markers at ``(theta, r)`` points.

        ``theta`` is in radians, and ``size`` is a diameter in points, or a list with
        one for each marker, and so may ``color`` be. ``c`` gives each point a value
        colored through ``cmap`` and ``norm``.

        For ``marker``, ``vmin``, ``vmax``, ``edgecolor``, ``edgewidth``, ``alpha``,
        ``label`` and ``zorder``, see `Axes`.
        """
        theta = data.column(theta, "scatter(): theta")
        n = len(theta)
        diameter, sizes = data.sizes(self.theme.marker_size if size is None else size, n)
        art = Scatter(
            [],
            [],
            size=diameter,
            sizes=sizes,
            marker=marker,
            edgecolor=None if edgecolor is None else self.theme.color(edgecolor),
            edgewidth=self._width(edgewidth, 1.0),
            **self._shades("scatter", n, c, color, (cmap, norm, vmin, vmax), alpha),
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

    def bar(
        self,
        theta: Any,
        height: Any,
        *,
        width: float | None = None,
        bottom: Any = 0.0,
        color: Colors = None,
        edgecolor: Color = None,
        edgewidth: float | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Rects:
        """Bars that point away from the center, as sectors of the disc around each
        angle ``theta``. They are ``width`` radians wide, by default as wide as fits
        between two of the angles, and reach ``height`` from ``bottom``.

        ``color`` is one color, or a list with one color per bar. ``edgecolor`` is that
        of the lines between them, by default the background.

        For ``edgewidth``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        middle = data.column(theta, "bar(): theta")
        if width is None:
            around = sorted({v % TAU for v in middle if math.isfinite(v)})
            gaps = [b - a for a, b in pairwise([*around, around[0] + TAU])] if around else []
            width = min([TAU / 8, *(g for g in gaps if g > 1e-9)])
        half = _check.length("width", width) / 2
        edges = [v - half for v in middle], [v + half for v in middle]
        return self._sectors(
            "bar", *edges, height, bottom, color, edgecolor, edgewidth, alpha, label, zorder
        )

    def hist(
        self,
        values: Any,
        bins: int | data.Floats = 24,
        *,
        density: bool = False,
        color: Color = None,
        edgecolor: Color = None,
        edgewidth: float | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Rects:
        """A histogram of angles in radians, as a rose: a bar for each of ``bins`` equal
        parts of the circle, or between the bin edges given. ``values`` that are whole
        turns apart are the same direction.

        ``density`` divides by the number of values and the width of the bins.

        For ``color``, ``alpha``, ``label`` and ``zorder``, see `Axes`, and for
        ``edgecolor`` and ``edgewidth``, `bar`.
        """
        angles = data.column(values, "hist(): values")
        if isinstance(bins, Sized):
            edges = data.f64(sorted(data.column(bins, "bins")))
            first, span = edges[0], None
        else:
            edges, first, span = _check.count("bins", bins), 0.0, (0.0, TAU)
        turned = array("d", [(v - first) % TAU + first for v in angles if math.isfinite(v)])
        at, counts = _core.histogram(turned, edges, span, density)
        return self._sectors(
            "hist", at[:-1], at[1:], counts, 0.0, color, edgecolor, edgewidth, alpha, label, zorder
        )

    def _sectors(
        self,
        name: str,
        start: Any,
        end: Any,
        height: Any,
        bottom: Any,
        color: Any,
        edgecolor: Color,
        edgewidth: float | None,
        alpha: float,
        label: Label | None,
        zorder: float,
    ) -> Rects:
        n = len(start)
        inner = data.full(bottom, n, f"{name}(): bottom")
        outer = data.plus(inner, data.full(height, n, f"{name}(): height"))
        fill, fills = self._fills(name, color, n, alpha)
        edge = self.theme.background if edgecolor is None else self.theme.color(edgecolor)
        art = Rects(data.f64(start), inner, data.f64(end), outer, fill, edge, fills=fills)
        art.edgewidth = self._width(edgewidth, 0.5)
        self._marks.append(_PolarMark(art))
        return self._add(art, label, zorder, alpha)

    def text(
        self,
        theta: float,
        r: float,
        text: Label,
        *,
        fontsize: float | None = None,
        color: Color = None,
        weight: Weight = "normal",
        style: Style = "normal",
        ha: HAlign = "center",
        va: VAlign = "center",
        rotation: float = 0.0,
        halo: Color = None,
        halowidth: float = 1.5,
        alpha: float = 1.0,
        zorder: float = 2.0,
    ) -> Text:
        """``text`` centered on ``(theta, r)``, with ``theta`` in radians.

        For ``fontsize``, ``weight``, ``style``, ``ha``, ``va``, ``rotation``, ``halo``
        and ``halowidth``, see `Axes.text`, and for ``color``, ``alpha`` and ``zorder``, `Axes`.
        """
        ink = self._ink(color, alpha)
        art = Text(0.0, 0.0, as_label(text), fontsize, ink, weight, style, ha, va, rotation)
        art.halo = None if halo is None else self.theme.color(halo)
        art.halowidth = halowidth
        at = [_check.finite("theta", theta)], [_check.finite("r", r)]
        self._marks.append(_PolarMark(art, *map(data.f64, at)))
        return self._add(art, None, zorder, alpha)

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
        thetalabels: Sequence[Label] | None = None,
        theta_zero: str | float | None = None,
        theta_direction: int | None = None,
        rlabel_angle: float | None = None,
    ) -> PolarAxes:
        """``title_loc`` aligns the title and ``letter`` is a panel letter, as in
        `Axes.set`. ``rmin``/``rmax`` are the radii at the center and the rim (by default
        0, or the lowest value if some are negative, and the highest value).
        Points below ``rmin`` are not drawn, and fills stop at the center.
        ``rticks`` and ``thetagrids`` (degrees) place grid lines, and ``thetalabels``
        names the latter, one text for each; ``theta_zero``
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
            self._thetalabels = None
        if thetalabels is not None:
            names = [as_label(v) for v in _check.many("thetalabels", thetalabels)]
            if len(names) != len(self._thetagrids):
                raise ValueError(
                    f"got {len(names)} thetalabels for {len(self._thetagrids)} thetagrids"
                )
            self._thetalabels = names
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
        spans = [span for m in self._marks for r in m.radii() if (span := _core.finite_range(r))]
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
        plan.margins.top += measure_colorbars(canvas, self._colorbars, plan, size, room)
        measure_legend(canvas, self._legend, self._artists, plan, size)
        measure_title(canvas, self, plan, room[0])
        return plan

    def _angle(self, theta: float) -> float:
        return self._zero + self._direction * theta

    def _unit(self, theta: Any, r: Any, rmin: float, inside: float) -> tuple[Any, Any]:
        """Points in the unit frame. Those within the center must not end up on the
        opposite side, but at the radius ``inside``."""
        turn = (self._zero, float(self._direction))
        x, y = _core.polar(theta, r, turn, rmin, inside)
        return array("d", x), array("d", y)

    def _draw_mark(self, canvas: Canvas, m: _PolarMark, view: View, rmin: float) -> None:
        art: Any = m.artist
        if isinstance(art, Rects):
            theta, r, counts = _outlines(art)
            xs, ys = self._unit(theta, r, rmin, 0.0)
            look = {"fill": art.color, "fills": art.fills, "stroke": art.edgecolor}
            with canvas.group(name=part_name(art), raster=art.rasterized):
                canvas.polygons(xs, ys, counts, view.tf, width=art.edgewidth, **look)
            return
        area = isinstance(art, Band)
        xs, ys = self._unit(m.theta, m.r, rmin, 0.0 if area else math.nan)
        if area:  # filled as a closed polygon
            with canvas.group(name=part_name(art), raster=art.rasterized):
                canvas.path(xs, ys, view.tf, fill=art.color, close=True)
            return
        art = copy.copy(art)  # the mark itself stays as it is
        vars(art).update(
            {"x": xs[0], "y": ys[0]} if isinstance(art, Text) else {"xs": xs, "ys": ys}
        )
        draw_artists(canvas, [art], view)

    def _draw(self, canvas: Canvas, plan: _Plan, place: Place) -> None:
        th = canvas.theme
        rect, size = place.plot, th.tick_label_size
        labels = []
        names = self._thetalabels or [f"{d:g}°" for d in self._thetagrids]
        for d, name in zip(self._thetagrids, names, strict=True):
            e = canvas.measure(name, size)
            a = self._angle(math.radians(d))
            labels.append(_AngleLabel(name, math.cos(a), math.sin(a), e.width, e.height))
        items = _legend.entries(self._artists) if self._legend and not plan.legend else []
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

        since = canvas.scene.count()  # what the legend must keep clear of
        marks = sorted(self._marks, key=lambda m: m.artist.zorder)
        with canvas.group(clip_circle=(cx, cy, radius + th.spine_width)):
            for m in marks:
                if m.artist.clip:
                    self._draw_mark(canvas, m, view, rmin)
        canvas.path(
            [cx + radius * math.cos(t) for t in circle],
            [cy - radius * math.sin(t) for t in circle],
            stroke=th.spine_color,
            width=th.spine_width,
        )
        for m in marks:
            if not m.artist.clip:
                self._draw_mark(canvas, m, view, rmin)

        rings = [((v - rmin) * k, s) for v, s in rgrid]
        self._draw_radii(canvas, rings, (cx, cy, radius), since)
        for lab in labels:
            x, y, w, h = lab.box((cx, cy, radius), size / 2)
            canvas.text(x + w / 2, y + h / 2, lab.text, size, ha="center", va="center")
        for cb, band, outset in plan.colorbars:
            draw_colorbar(canvas, cb, band, rect, outset, place)
        draw_title(canvas, self, plan, place, rect)
        if corner and box:
            _legend.draw(canvas, box, *corner)
        else:
            draw_legend(canvas, self._legend, self._artists, plan, rect, since)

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
