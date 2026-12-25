"""Layout and drawing of a 2D axes' frame: ticks, spines, labels, title,
colorbar, twin axes and the legend.

Rendering happens in two passes. `measure` works out how much room the frame
needs around the plot area (the figure uses this to place every axes), and
`draw` paints the axes into the rectangle it was given.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from itertools import pairwise
from typing import TYPE_CHECKING, Any, Literal

from . import _core, _legend
from . import scales as _scales
from ._axis import Axis, Range, Ticks
from ._canvas import Canvas, dash
from .artists import ContourSet, Line, Mappable, View
from .norms import BoundaryNorm, LogNorm, Norm, TwoSlopeNorm
from .text import Label
from .ticker import get as get_formatter

if TYPE_CHECKING:
    from .axes import Axes

Side = Literal["left", "right", "top", "bottom"]

TICK_LABEL_GAP = 2.5
AXIS_LABEL_GAP = 3.0
TITLE_GAP = 4.0
OFFSET_GAP = 3.0
CBAR_GAP = 8.0
CBAR_WIDTH = 11.0
MINOR_TICK = 0.6  # minor tick length relative to major
BREAK_GAP = 5.0  # between the pieces of a broken axis
BREAK_MARK = 3.0  # half-length of a break mark across its spine


@dataclass
class Margins:
    top: float = 0.0
    right: float = 0.0
    bottom: float = 0.0
    left: float = 0.0


@dataclass
class AxisBand:
    """Ticks and a label along one side of a rectangle, already measured."""

    side: Side
    ticks: Ticks
    label: Label | None
    rotation: float = 0.0
    thickness: float = 0.0
    tick_thickness: float = 0.0  # tick marks + tick labels, without the axis label


def _rotated(width: float, height: float, deg: float) -> tuple[float, float, float]:
    """``(below, left, right)`` extents of a label hung from its anchor at
    ``deg`` degrees, right end at the anchor."""
    if deg == 0:
        return height, width / 2, width / 2
    t = math.radians(deg)
    c, s = abs(math.cos(t)), abs(math.sin(t))
    return width * s + height * c, width * c + height * s, height * s


def _offset_height(canvas: Canvas, band: AxisBand) -> float:
    if not band.ticks.offset:
        return 0.0
    return OFFSET_GAP + canvas.measure(band.ticks.offset, canvas.theme.tick_label_size).height


def measure_band(canvas: Canvas, band: AxisBand, show_ticks: bool = True) -> AxisBand:
    th = canvas.theme
    size = th.tick_label_size
    a, d = canvas.line_height(size)
    tick_out = th.tick_length if th.tick_direction == "out" else 0.0
    thick = 0.0
    if show_ticks:
        widths = [canvas.measure(s, size).width for s in band.ticks.labels]
        if band.side in ("top", "bottom"):
            below = max((_rotated(w, a + d, band.rotation)[0] for w in widths), default=0.0)
            thick = tick_out + TICK_LABEL_GAP + below + _offset_height(canvas, band)
        else:
            thick = tick_out + TICK_LABEL_GAP + max(widths, default=0.0)
            if band.side == "right":  # its offset text starts at the axis
                thick = max(thick, canvas.measure(band.ticks.offset, size).width + OFFSET_GAP)
    band.tick_thickness = thick
    if band.label:
        thick += (
            AXIS_LABEL_GAP
            + canvas.measure(band.label, th.axis_label_size, th.axis_label_weight).height
        )
    band.thickness = thick
    return band


def draw_band(
    canvas: Canvas,
    band: AxisBand,
    rect: tuple[float, float, float, float],
    majors: list[float],
    minors: list[float],
    outset: float = 0.0,
    show_ticks: bool = True,
    rise: float = 0.0,
) -> None:
    """Draw ``band`` along ``rect`` (x, y, w, h). ``majors``/``minors`` are
    device positions along the side; ``outset`` moves the band outward, and
    ``rise`` lifts the offset text of a vertical one above the axes on top."""
    th = canvas.theme
    x, y, w, h = rect
    size = th.tick_label_size
    a, d = canvas.line_height(size)
    out = 1.0 if th.tick_direction == "out" else -1.0
    tl = th.tick_length
    side = band.side
    sign = {"left": -1.0, "top": -1.0, "right": 1.0, "bottom": 1.0}[side]
    edge = {"left": x, "right": x + w, "top": y, "bottom": y + h}[side] + sign * outset
    horizontal = side in ("top", "bottom")
    if show_ticks:
        for positions, length in ((majors, tl), (minors, tl * MINOR_TICK)):
            if not positions:
                continue
            tip = edge + sign * out * length
            n = len(positions)
            if horizontal:
                canvas.segments(
                    positions,
                    [edge] * n,
                    positions,
                    [tip] * n,
                    color=th.spine_color,
                    width=th.spine_width,
                )
            else:
                canvas.segments(
                    [edge] * n,
                    positions,
                    [tip] * n,
                    positions,
                    color=th.spine_color,
                    width=th.spine_width,
                )
        start = edge + sign * (max(out, 0.0) * tl + TICK_LABEL_GAP)
        for pos, label in zip(majors, band.ticks.labels, strict=False):
            if side == "bottom":
                if band.rotation:
                    with canvas.group(_rotation(band.rotation, pos, start)):
                        canvas.text(0.0, a, label, size, ha="right")
                else:
                    canvas.text(pos, start + a, label, size, ha="center")
            elif side == "top":
                canvas.text(pos, start - d, label, size, ha="center")
            else:
                canvas.text(
                    start, pos + (a - d) / 2, label, size, ha="left" if side == "right" else "right"
                )
        if band.ticks.offset:
            if side == "bottom":
                oy = start + _rotated(0, a + d, band.rotation)[0] + OFFSET_GAP
                canvas.text(x + w, oy + a, band.ticks.offset, size, ha="right")
            elif side == "top":
                canvas.text(
                    x + w, start - a - d - OFFSET_GAP - d, band.ticks.offset, size, ha="right"
                )
            else:
                at = x if side == "left" else edge
                canvas.text(at, y - rise - OFFSET_GAP - d, band.ticks.offset, size)
    if band.label:
        ls, lw = th.axis_label_size, th.axis_label_weight
        e = canvas.measure(band.label, ls, lw)
        at = edge + sign * (band.tick_thickness + AXIS_LABEL_GAP)
        if side == "bottom":
            canvas.text(x + w / 2, at + e.ascent, band.label, ls, weight=lw, ha="center")
        elif side == "top":
            canvas.text(x + w / 2, at - e.depth, band.label, ls, weight=lw, ha="center")
        elif side == "left":
            canvas.text(
                at - e.depth, y + h / 2, band.label, ls, weight=lw, ha="center", rotation=90
            )
        else:
            canvas.text(
                at + e.ascent, y + h / 2, band.label, ls, weight=lw, ha="center", rotation=90
            )


def _rotation(deg: float, x: float, y: float) -> tuple[float, float, float, float, float, float]:
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return (c, -s, s, c, x, y)


# -- colorbars ---------------------------------------------------------------------


@dataclass
class ColorbarSpec:
    mappable: Mappable
    label: Label | None = None
    orientation: Literal["vertical", "horizontal"] = "vertical"
    shrink: float = 1.0
    ticks: list[float] | None = None
    formatter: Any = None
    band: AxisBand | None = None
    outset: float = 0.0  # from the plot to where this one's space begins

    def norm(self) -> Norm:
        return self.mappable.norm

    def positions(self, values: list[float]) -> list[float]:
        """Positions in 0..1 along the strip."""
        n = self.norm()
        if isinstance(n, BoundaryNorm):
            b = n.boundaries
            return [_piecewise(b, v) for v in values]
        return [min(1.0, max(0.0, n(v))) for v in values]

    def located(self, minus: bool, canvas: Canvas | None = None, length: float = 120.0) -> Ticks:
        """Ticks along a strip ``length`` points long, fitted to it if a
        ``canvas`` is given to measure labels with."""
        n = self.norm()
        lo, hi = n.limits
        axis = Axis(max_ticks=6, ticks=self.ticks, formatter=get_formatter(self.formatter))
        horizontal = self.orientation == "horizontal"
        cuts: list[Cut] = [((lo, hi), 0.0, length)]
        if isinstance(n, LogNorm):
            axis.scale = _scales.Log()
        elif isinstance(n, BoundaryNorm):
            step = -(-len(n.boundaries) // 7)  # e.g. many contour levels
            axis.ticks = list(n.boundaries[::step]) if self.ticks is None else self.ticks
        elif isinstance(n, TwoSlopeNorm):  # each side has its own scale
            half = length / 2
            low, high = (0.0, half) if horizontal else (half, 0.0)
            cuts = [((lo, n.vcenter), low, half), ((n.vcenter, hi), high, half)]
        elif type(n) is not Norm and self.ticks is None:  # it may place its own ticks
            pairs = n.ticks(axis.max_ticks, minus)
            axis.ticks = [v for v, _ in pairs]
            if axis.formatter is None:
                axis.ticklabels = [s for _, s in pairs]
        if canvas is not None:
            return _fit_pieces(canvas, axis, cuts, horizontal)
        return axis.join([axis.locate(*r, minus=minus, length=size) for r, _, size in cuts], minus)

    def strip(self) -> tuple[list[float], bool]:
        """The colormap positions shown along the strip, and whether they are
        separate classes."""
        n = self.norm()
        if isinstance(n, BoundaryNorm):
            return [n((a + b) / 2) for a, b in pairwise(n.boundaries)], True
        return [i / 255 for i in range(256)], False


def _piecewise(bounds: tuple[float, ...], v: float) -> float:
    n = len(bounds) - 1
    for i in range(n):
        if v <= bounds[i + 1] or i == n - 1:
            return (i + (v - bounds[i]) / ((bounds[i + 1] - bounds[i]) or 1.0)) / n
    return 1.0


def measure_colorbar(canvas: Canvas, cb: ColorbarSpec, length: float) -> float:
    side: Side = "right" if cb.orientation == "vertical" else "bottom"
    ticks = cb.located(canvas.theme.unicode_minus, canvas, length * min(1.0, cb.shrink))
    cb.band = measure_band(canvas, AxisBand(side, ticks, cb.label))
    return CBAR_GAP + CBAR_WIDTH + cb.band.thickness


def measure_colorbars(
    canvas: Canvas, colorbars: list[ColorbarSpec], m: Margins, width: float, height: float
) -> float:
    """Widen the margins of an axes, about ``width`` by ``height``, for its
    colorbars, side by side. Returns the height of the offsets above them."""
    above = 0.0
    for cb in colorbars:
        vertical = cb.orientation == "vertical"
        thickness = measure_colorbar(canvas, cb, height if vertical else width)
        if vertical:
            assert cb.band is not None
            above = max(above, _offset_height(canvas, cb.band))
            cb.outset = m.right
            m.right += thickness
        else:
            cb.outset = m.bottom
            m.bottom += thickness
    return above


def draw_colorbar(
    canvas: Canvas, cb: ColorbarSpec, plot: tuple[float, float, float, float], outset: float
) -> None:
    assert cb.band is not None
    x, y, w, h = plot
    vertical = cb.orientation == "vertical"
    shrink = min(1.0, max(0.05, cb.shrink))
    if vertical:
        sh = h * shrink
        rect = (x + w + outset + CBAR_GAP, y + (h - sh) / 2, CBAR_WIDTH, sh)
    else:
        sw = w * shrink
        rect = (x + (w - sw) / 2, y + h + outset + CBAR_GAP, sw, CBAR_WIDTH)
    rx, ry, rw, rh = rect

    def along(positions: list[float]) -> list[float]:
        return [ry + rh * (1 - p) if vertical else rx + rw * p for p in positions]

    contours = cb.mappable if isinstance(cb.mappable, ContourSet) else None
    if contours is None:
        t, classes = cb.strip()
        n = len(t)
        edges, ends = along([i / n for i in range(n + 1)]), [rx, rx + rw]
        size = (1, n, ends, edges) if vertical else (n, 1, edges, [ry, ry + rh])
        lut = cb.mappable.cmap.lut(cb.mappable.alpha)
        canvas.colormapped_image(t, *size, lut, 0.0, 1.0, view=rect, nearest=classes)
    canvas.rects([rx], [ry], [rx + rw], [ry + rh], stroke=canvas.theme.spine_color, width=0.8)
    if contours:  # shown as the lines they are
        for line, p in zip(contours.children, along(cb.positions(contours.levels)), strict=True):
            assert isinstance(line, Line)
            ends = ([rx], [p], [rx + rw], [p]) if vertical else ([p], [ry], [p], [ry + rh])
            stroke = dash(line.linestyle, line.linewidth)
            canvas.segments(*ends, color=line.color, width=line.linewidth, dash=stroke)
    ticks = cb.band.ticks
    majors, minors = (along(cb.positions(v)) for v in (ticks.values, ticks.minor))
    draw_band(canvas, cb.band, rect, majors, minors)


# -- the axes frame --------------------------------------------------------------


@dataclass
class Plan:
    """An axes measured for layout."""

    xr: Range
    yr: Range
    bottom: AxisBand
    left: AxisBand
    margins: Margins
    offset_h: float = 0.0  # room above the plot for the offset text of the y axes
    twins: list[tuple[Axes, AxisBand, Range]] = field(default_factory=list)


def _clearance(
    canvas: Canvas, axis: Axis, cuts: list[Cut], ticks: Ticks, horizontal: bool
) -> tuple[float, float]:
    """The smallest space between two neighboring tick labels, and the smallest
    distance between their ticks, in points."""
    size = canvas.theme.tick_label_size
    at = [_place(axis, cuts, v, horizontal) for v in ticks.values]
    if horizontal:
        half = [canvas.measure(s, size).width / 2 for s in ticks.labels]
    else:
        half = [canvas.measure("0", size).height / 2] * len(at)
    ends = sorted(zip(at, half, strict=True))
    clear = min((q - n - p - m for (p, m), (q, n) in pairwise(ends)), default=math.inf)
    return clear, min((q - p for p, q in pairwise(sorted(at))), default=math.inf)


def _fit(canvas: Canvas, axis: Axis, cut: Cut, horizontal: bool) -> Ticks:
    """Ticks for one piece of an axis, using fewer ticks when the labels would
    crowd each other, but not fewer than two if there can be two."""
    r, _, length = cut
    minus, size = canvas.theme.unicode_minus, canvas.theme.tick_label_size
    room = 0.75 * size if horizontal else 0.6 * canvas.measure("0", size).height
    best = axis.locate(*r, minus=minus, length=length)
    if axis.ticks is not None or isinstance(axis.scale, _scales.Categorical):
        return best
    n = axis.max_ticks
    while _clearance(canvas, axis, [cut], best, horizontal)[0] < room:
        n = min(n - 1, len(best.values))
        if n < 2:
            break
        ticks = axis.locate(*r, minus=minus, max_ticks=n, length=length)
        if len(ticks.values) >= 2:
            best = ticks
    return best


# -- broken axes ----------------------------------------------------------------------

#: A piece of an axis: its data range, and where it starts and how long it is
#: on the page (device points).
Cut = tuple[Range, float, float]


def _cuts(axis: Axis, view: Range, start: float, length: float, horizontal: bool) -> list[Cut]:
    """Lay the pieces of ``view`` along ``length`` points, sized by their data
    span and separated by `BREAK_GAP`. The first piece is at the left (x) or
    bottom (y)."""
    pieces = axis.pieces(view)
    if len(pieces) == 1:
        return [(view, start, length)]
    s = axis.scale
    spans = [abs(s.transform(b) - s.transform(a)) for a, b in pieces]
    total = sum(spans) or 1.0
    room = max(length - BREAK_GAP * (len(pieces) - 1), 0.0)
    out: list[Cut] = []
    pos = 0.0
    for piece, span in zip(pieces, spans, strict=True):
        n = room * span / total
        out.append((piece, start + pos if horizontal else start + length - pos - n, n))
        pos += n + BREAK_GAP
    return out


def _place(axis: Axis, cuts: list[Cut], v: float, horizontal: bool) -> float:
    """Device position of the value ``v`` on a (possibly broken) axis."""
    s = axis.scale
    for (a, b), start, n in cuts:
        lo, hi = min(a, b), max(a, b)
        eps = (hi - lo) * 1e-9
        if lo - eps <= v <= hi + eps:
            t0, t1 = s.transform(a), s.transform(b)
            f = (s.transform(v) - t0) / ((t1 - t0) or 1.0)
            return start + f * n if horizontal else start + n - f * n
    return math.nan


def _fit_pieces(canvas: Canvas, axis: Axis, cuts: list[Cut], horizontal: bool) -> Ticks:
    """Ticks fitted to each piece of a broken axis. A piece too short for two
    labels keeps the one closest to zero, and where the labels on either side of
    a gap would collide, the one after the gap is dropped."""
    parts = [_fit(canvas, axis, cut, horizontal) for cut in cuts]
    if len(parts) == 1:
        return parts[0]
    for cut, part in zip(cuts, parts, strict=True):
        if _clearance(canvas, axis, [cut], part, horizontal)[0] < 0.0:
            i = min(range(len(part.values)), key=lambda i: abs(part.values[i]))
            part.values, part.labels = [part.values[i]], [part.labels[i]]
    size = canvas.theme.tick_label_size
    for before, after in pairwise(parts):
        if not (before.values and after.values):
            continue
        a = _place(axis, cuts, before.values[-1], horizontal)
        b = _place(axis, cuts, after.values[0], horizontal)
        if horizontal:
            wa = canvas.measure(before.labels[-1], size).width
            wb = canvas.measure(after.labels[0], size).width
            need = (wa + wb) / 2 + size * 0.6
        else:
            need = canvas.measure("0", size).height * 1.2
        if abs(b - a) < need:
            after.values, after.labels = after.values[1:], after.labels[1:]
    return axis.join(parts, canvas.theme.unicode_minus)


def _regions(cuts: list[Cut]) -> list[Range]:
    """Split the whole line between the pieces, at the middle of each gap, so
    a mark allowed outside the plot is drawn by exactly one piece."""
    far = 1e6
    spans = [(start, start + n) for _, start, n in cuts]
    order = sorted(range(len(spans)), key=lambda k: spans[k][0])
    out: list[Range] = [(-far, far)] * len(spans)
    for rank, k in enumerate(order):
        lo = -far if rank == 0 else (spans[order[rank - 1]][1] + spans[k][0]) / 2
        hi = far if rank == len(order) - 1 else (spans[k][1] + spans[order[rank + 1]][0]) / 2
        out[k] = (lo, hi)
    return out


def _x_rotation(canvas: Canvas, ax: Axes, cuts: list[Cut], ticks: Ticks) -> float:
    rot = ax._xtickrotation
    if rot != "auto":
        return float(rot)
    clear, apart = _clearance(canvas, ax.xaxis, cuts, ticks, True)
    if clear >= 0.4 * canvas.theme.tick_label_size:
        return 0.0
    return 45.0 if apart >= 8.0 else 90.0


def measure(
    ax: Axes,
    canvas: Canvas,
    xr: Range,
    yr: Range,
    width_hint: float = 200.0,
    height_hint: float = 160.0,
) -> Plan:
    th = canvas.theme
    frame = ax._frame_on
    if ax._twins and any(
        a.xaxis.breaks or a.yaxis.breaks for a in (ax, *(twin for twin, _ in ax._twins))
    ):
        raise ValueError("an axes with a broken axis can't have twin axes")

    def fitted(axis: Axis, r: Range, horizontal: bool) -> tuple[list[Cut], Ticks]:
        cuts = _cuts(axis, r, 0.0, width_hint if horizontal else height_hint, horizontal)
        axis.drawn = _fit_pieces(canvas, axis, cuts, horizontal)
        return cuts, axis.drawn

    def overhang(axis: Axis, cuts: list[Cut], ticks: Ticks) -> None:
        """Tick labels centered on the outermost ticks hang past the plot's ends."""
        for i in (0, -1) if ticks.values else ():
            px = _place(axis, cuts, ticks.values[i], True)
            if math.isfinite(px):
                half = canvas.measure(ticks.labels[i], th.tick_label_size).width / 2
                m.left = max(m.left, half - px)
                m.right = max(m.right, half - (width_hint - px))

    xcuts, xticks = fitted(ax.xaxis, xr, True)
    _, yticks = fitted(ax.yaxis, yr, False)
    rot = _x_rotation(canvas, ax, xcuts, xticks) if frame else 0.0
    bottom = measure_band(canvas, AxisBand("bottom", xticks, ax.xaxis.label, rot), frame)
    left = measure_band(canvas, AxisBand("left", yticks, ax.yaxis.label), frame)
    m = Margins(left=left.thickness, bottom=bottom.thickness)
    if frame and rot == 0:
        overhang(ax.xaxis, xcuts, xticks)

    plan = Plan(xr, yr, bottom, left, m)
    if frame:
        plan.offset_h = _offset_height(canvas, left)
    for twin, which in ax._twins:
        txr, tyr = twin._data_view()
        if which == "x":  # twinx: shares x, own y axis on the right
            _, ticks = fitted(twin.yaxis, tyr, False)
            band = measure_band(canvas, AxisBand("right", ticks, twin.yaxis.label))
            m.right += band.thickness
            plan.offset_h = max(plan.offset_h, _offset_height(canvas, band))
            plan.twins.append((twin, band, tyr))
        else:
            cuts, ticks = fitted(twin.xaxis, txr, True)
            band = measure_band(canvas, AxisBand("top", ticks, twin.xaxis.label))
            overhang(twin.xaxis, cuts, ticks)
            m.top += band.thickness
            plan.twins.append((twin, band, txr))
    above = measure_colorbars(canvas, ax._colorbars, m, width_hint, height_hint)
    plan.offset_h = max(plan.offset_h, above)
    m.top += plan.offset_h
    if ax.title:
        m.top += canvas.measure(ax.title, th.title_size, th.title_weight).height + TITLE_GAP
    return plan


def transform(
    scale_x, scale_y, xr: Range, yr: Range, rect: tuple[float, float, float, float]
) -> _core.Transform:
    x, y, w, h = rect
    tx0, tx1 = scale_x.transform(xr[0]), scale_x.transform(xr[1])
    ty0, ty1 = scale_y.transform(yr[0]), scale_y.transform(yr[1])
    ax_ = w / ((tx1 - tx0) or 1.0)
    ay_ = -h / ((ty1 - ty0) or 1.0)
    bx, by = x - tx0 * ax_, y + h - ty0 * ay_
    return _core.Transform(ax_, bx, ay_, by, scale_x.code, scale_y.code, rect)


def _equal_aspect(
    ax: Axes, xr: Range, yr: Range, rect: tuple[float, float, float, float]
) -> tuple[float, float, float, float]:
    x, y, w, h = rect
    sx = abs(ax.xaxis.scale.transform(xr[1]) - ax.xaxis.scale.transform(xr[0])) or 1.0
    sy = abs(ax.yaxis.scale.transform(yr[1]) - ax.yaxis.scale.transform(yr[0])) or 1.0
    u = min(w / sx, h / sy)
    nw, nh = u * sx, u * sy
    return x + (w - nw) / 2, y + (h - nh) / 2, nw, nh


def draw(ax: Axes, canvas: Canvas, plan: Plan, rect: tuple[float, float, float, float]) -> View:
    th = canvas.theme
    if ax._aspect == "equal":
        rect = _equal_aspect(ax, plan.xr, plan.yr, rect)
    x, y, w, h = rect
    tf = transform(ax.xaxis.scale, ax.yaxis.scale, plan.xr, plan.yr, rect)
    view = View(tf, x, y, w, h, plan.xr, plan.yr)
    xcuts = _cuts(ax.xaxis, plan.xr, x, w, True)
    ycuts = _cuts(ax.yaxis, plan.yr, y, h, False)
    broken = len(xcuts) > 1 or len(ycuts) > 1
    xt, yt = plan.bottom.ticks, plan.left.ticks
    if broken:
        xs, xm, ys, ym = (
            [_place(axis, cuts, v, horiz) for v in values]
            for axis, cuts, values, horiz in (
                (ax.xaxis, xcuts, xt.values, True),
                (ax.xaxis, xcuts, xt.minor, True),
                (ax.yaxis, ycuts, yt.values, False),
                (ax.yaxis, ycuts, yt.minor, False),
            )
        )
    else:
        xs, xm = [tf.x(v) for v in xt.values], [tf.x(v) for v in xt.minor]
        ys, ym = [tf.y(v) for v in yt.values], [tf.y(v) for v in yt.minor]

    # One cell per piece of the plot: a single cell unless an axis is broken.
    cells: list[tuple[tuple[float, float, float, float], View, Any]] = []
    if broken:
        for (xp, cx, cw), (xlo, xhi) in zip(xcuts, _regions(xcuts), strict=True):
            for (yp, cy, ch), (ylo, yhi) in zip(ycuts, _regions(ycuts), strict=True):
                cell = (cx, cy, cw, ch)
                ctf = transform(ax.xaxis.scale, ax.yaxis.scale, xp, yp, cell)
                region = (xlo, ylo, xhi - xlo, yhi - ylo)
                cells.append((cell, View(ctf, x, y, w, h, xp, yp, clip=cell), region))
    else:
        cells.append((rect, view, None))

    grid = (th.grid if ax._grid is None else ax._grid) and ax._frame_on
    for (cx, cy, cw, ch), _, _ in cells:
        if th.axes_facecolor is not None:
            canvas.rects([cx], [cy], [cx + cw], [cy + ch], fill=th.axes_facecolor)
        if grid:
            gx = [p for p in xs if cx - 0.01 <= p <= cx + cw + 0.01]
            gy = [p for p in ys if cy - 0.01 <= p <= cy + ch + 0.01]
            if gx:
                n = len(gx)
                canvas.segments(
                    gx, [cy] * n, gx, [cy + ch] * n, color=th.grid_color, width=th.grid_width
                )
            if gy:
                n = len(gy)
                canvas.segments(
                    [cx] * n, gy, [cx + cw] * n, gy, color=th.grid_color, width=th.grid_width
                )

    for _, cell_view, region in cells:
        draw_artists(canvas, ax._artists, cell_view, region)
    for twin, band, r in plan.twins:
        if band.side == "right":
            twin_tf = transform(ax.xaxis.scale, twin.yaxis.scale, plan.xr, r, rect)
            twin_view = View(twin_tf, x, y, w, h, plan.xr, r)
        else:
            twin_tf = transform(twin.xaxis.scale, ax.yaxis.scale, r, plan.yr, rect)
            twin_view = View(twin_tf, x, y, w, h, r, plan.yr)
        draw_artists(canvas, twin._artists, twin_view)
        twin._last_view = twin_view

    rise = sum(band.thickness for _, band, _ in plan.twins if band.side == "top")
    if ax._frame_on:
        spines = set(th.spines) | {band.side for _, band, _ in plan.twins}
        if broken:
            _draw_broken_spines(canvas, spines, xcuts, ycuts)
        else:
            _draw_spines(canvas, spines, rect)
        draw_band(canvas, plan.bottom, rect, xs, xm)
        draw_band(canvas, plan.left, rect, ys, ym, rise=rise)
    else:
        draw_band(canvas, plan.bottom, rect, [], [], show_ticks=False)
        draw_band(canvas, plan.left, rect, [], [], show_ticks=False)
    top_outset = right_outset = 0.0
    for twin, band, _ in plan.twins:
        tv = twin._last_view
        assert tv is not None
        if band.side == "right":
            pos, minor = ([tv.tf.y(v) for v in vs] for vs in (band.ticks.values, band.ticks.minor))
            draw_band(canvas, band, rect, pos, minor, right_outset, rise=rise)
            right_outset += band.thickness
        else:
            pos = [tv.tf.x(v) for v in band.ticks.values]
            draw_band(canvas, band, rect, pos, [tv.tf.x(v) for v in band.ticks.minor], top_outset)
            top_outset += band.thickness
    for cb in ax._colorbars:
        draw_colorbar(canvas, cb, rect, cb.outset)
    if ax.title:
        e = canvas.measure(ax.title, th.title_size, th.title_weight)
        loc = ax._title_loc
        tx = {"left": x, "center": x + w / 2, "right": x + w}[loc]
        canvas.text(
            tx,
            y - top_outset - plan.offset_h - TITLE_GAP - e.depth,
            ax.title,
            th.title_size,
            weight=th.title_weight,
            ha=loc,
        )  # type: ignore[arg-type]
    if ax._legend is not None:
        everything = ax._artists + [a for t, _ in ax._twins for a in t._artists]
        items = _legend.entries(everything)
        if items:
            box = _legend.measure(canvas, items, ax._legend)
            _legend.draw(canvas, box, *_legend.place(box, ax._legend.loc, view, ax._artists))
    for inset, bounds in ax._insets:
        bx, by, bw, bh = bounds
        inset_rect = (x + bx * w, y + (1 - by - bh) * h, bw * w, bh * h)
        ixr, iyr = inset._data_view()
        ix, iy, iw, ih = inset_rect
        canvas.rects([ix], [iy], [ix + iw], [iy + ih], fill=th.background)
        draw(inset, canvas, measure(inset, canvas, ixr, iyr, iw, ih), inset_rect)
    ax._last_view = view
    return view


def draw_artists(
    canvas: Canvas,
    artists: list,
    view: View,
    region: tuple[float, float, float, float] | None = None,
) -> None:
    """Draw ``artists`` in z-order. Clipped ones are clipped to the plot (or
    to ``view.clip``); the rest are clipped only to ``region``, if given."""
    ordered = sorted(artists, key=lambda a: a.zorder)
    clipped = [a for a in ordered if a.clip]
    if clipped:
        with canvas.group(clip=view.clip or (view.x, view.y, view.w, view.h)):
            for a in clipped:
                a.draw(canvas, view)
    free = [a for a in ordered if not a.clip]
    view = replace(view, tf=view.tf.within(0.0, 0.0, canvas.width, canvas.height))
    if free and region is not None:
        with canvas.group(clip=region):
            for a in free:
                a.draw(canvas, view)
    else:
        for a in free:
            a.draw(canvas, view)


def _draw_broken_spines(
    canvas: Canvas, spines: set[str], xcuts: list[Cut], ycuts: list[Cut]
) -> None:
    """Spines around each piece of a broken plot, open towards the gaps, with
    a slanted mark where a spine is cut."""
    th = canvas.theme
    k = BREAK_MARK
    marks: tuple[list[float], ...] = ([], [], [], [])
    nx, ny = len(xcuts), len(ycuts)
    for i, (_, cx, cw) in enumerate(xcuts):
        for j, (_, cy, ch) in enumerate(ycuts):  # j = 0 is the bottom piece
            inner = {
                side
                for side, cut in (
                    ("left", i > 0),
                    ("right", i < nx - 1),
                    ("bottom", j > 0),
                    ("top", j < ny - 1),
                )
                if cut
            }
            here = spines - inner
            _draw_spines(canvas, here, (cx, cy, cw, ch))
            edge = {"left": cx, "right": cx + cw, "top": cy, "bottom": cy + ch}
            for gap in inner:
                for sp in here:
                    if sp in ("left", "right") and gap in ("top", "bottom"):
                        px, py = edge[sp], edge[gap]
                        seg = (px - k, py + k / 2, px + k, py - k / 2)
                    elif sp in ("top", "bottom") and gap in ("left", "right"):
                        px, py = edge[gap], edge[sp]
                        seg = (px - k / 2, py + k, px + k / 2, py - k)
                    else:
                        continue
                    for col, v in zip(marks, seg, strict=True):
                        col.append(v)
    if marks[0]:
        canvas.segments(*marks, color=th.spine_color, width=th.spine_width)


def _draw_spines(canvas: Canvas, spines: set[str], rect: tuple[float, float, float, float]) -> None:
    th = canvas.theme
    x, y, w, h = rect
    half = th.spine_width / 2
    # Run each spine half a stroke past any corner it shares with another, so
    # the corner is closed.
    ext = {s: half if s in spines else 0.0 for s in ("left", "right", "top", "bottom")}
    lines = {
        "left": (x, y - ext["top"], x, y + h + ext["bottom"]),
        "right": (x + w, y - ext["top"], x + w, y + h + ext["bottom"]),
        "top": (x - ext["left"], y, x + w + ext["right"], y),
        "bottom": (x - ext["left"], y + h, x + w + ext["right"], y + h),
    }
    chosen = [lines[s] for s in ("left", "right", "top", "bottom") if s in spines]
    if chosen:
        x0, y0, x1, y1 = (list(c) for c in zip(*chosen, strict=True))
        canvas.segments(
            x0,
            y0,
            x1,
            y1,
            color=th.spine_color,
            width=th.spine_width,
        )


__all__ = ["Axis", "ColorbarSpec", "Margins", "Plan", "draw", "measure"]
