"""Layout and drawing of a 2D axes' frame: ticks, spines, labels, title,
colorbar, twin axes and the legend.

Rendering happens in two passes. `measure` works out how much room the frame
needs around the plot area (the figure uses this to place every axes), and
`draw` paints the axes into the rectangle it was given.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from itertools import pairwise
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

from . import _core, _legend
from . import scales as _scales
from . import ticker as _ticker
from ._axis import Axis, Range, Side, Ticks
from ._canvas import Canvas, Extent, HAlign, dash, part
from ._data import union, warn
from ._legend import Rect
from .artists import Artist, ContourSet, FilledContours, Line, Mappable, View, WedgeLabel
from .colors import over, with_alpha
from .norms import BoundaryNorm, LogNorm, Norm, TwoSlopeNorm
from .text import Label, plain

if TYPE_CHECKING:
    from .axes import Axes, AxesBase
    from .secondary import SecondaryAxis

Edge = Literal["left", "right", "top", "bottom"]

TICK_LABEL_GAP = 2.5
AXIS_LABEL_GAP = 3.0
TWIN_GAP = 6.0  # between a twin axis' label and the spine of the next
TITLE_GAP = 4.0
LETTER_GAP = 6.0  # between a panel letter and a title next to it
OFFSET_GAP = 3.0
CBAR_GAP = 8.0
CBAR_WIDTH = 11.0
SEAM = 0.5
PIE_WRAP = 0.8  # the names of wedges wrap before the pie gets smaller than this
PIE_MIN = 0.5  # and warn before it gets smaller than this
INSET_PAD = 2.0  # kept free around an inset and its labels
MINOR_TICK = 0.6  # minor tick length relative to major
BREAK_GAP = 5.0  # between the pieces of a broken axis
BREAK_MARK = 3.0  # half-length of a break mark across its spine
REACH = 4.0  # how far a title or axis label may stick out of its cell


@dataclass
class Margins:
    top: float = 0.0
    right: float = 0.0
    bottom: float = 0.0
    left: float = 0.0


NOTHING = Extent(0.0, 0.0, 0.0)


@dataclass
class AxisBand:
    """Ticks and a label along one side of a rectangle, already measured."""

    side: Edge
    ticks: Ticks
    label: Label | None
    rotation: float = 0.0
    thickness: float = 0.0
    tick_thickness: float = 0.0  # tick marks + tick labels, without the axis label
    outset: float = 0.0  # how far outside the plot it starts


@dataclass(kw_only=True)
class Layout:
    """What every kind of axes measures before it is drawn."""

    margins: Margins = field(default_factory=Margins)
    title: Label | None = None  # wrapped to fit
    letter: Extent = NOTHING  # of the panel letter
    title_h: float = 0.0  # its height and the gap below it
    above: float = 0.0  # what sits between the plot and the title
    #: The labels that run along the plot, with their length and whether
    #: they run along y, to tell whether they fit.
    labels: list[tuple[Label, float, bool]] = field(default_factory=list)
    #: The tick labels below the plot: where each one is (0..1 along the plot)
    #: and how far it reaches to the left and right of there.
    hanging: list[tuple[float, float, float]] = field(default_factory=list)
    #: Each colorbar, its ticks and label, and how far from the plot it starts.
    colorbars: list[tuple[ColorbarSpec, AxisBand, float]] = field(default_factory=list)
    #: A legend outside the plot, and how far from the plot it starts.
    legend: tuple[_legend.Box, float] | None = None

    def add_label(self, canvas: Canvas, band: AxisBand, taken: float = 0.0) -> None:
        """Note the label of ``band``, which has ``taken`` points less room."""
        if band.label:
            th = canvas.theme
            e = canvas.measure(band.label, th.axis_label_size, th.axis_label_weight)
            self.labels.append((band.label, e.width + taken, band.side in ("left", "right")))

    def overhang(self, width: float) -> tuple[float, float]:
        """How far tick labels stick out of a plot ``width`` points wide."""
        return (
            max([0.0, *(left - f * width for f, left, _ in self.hanging)]),
            max([0.0, *(right - (1.0 - f) * width for f, _, right in self.hanging)]),
        )


class Room(NamedTuple):
    """How long a label along the plot may be, and the length to wrap it to if
    it is longer: one that keeps it centered on the plot."""

    limit: float = math.inf
    wrap: float = math.inf

    def less(self, taken: float) -> Room:
        """The room left where ``taken`` points of it are in use."""
        limit = self.limit - taken
        return Room(limit, min(self.wrap, limit - REACH)) if taken else self


@dataclass
class Place:
    """Where an axes goes on the page."""

    plot: Rect
    #: The part of the page the axes has to itself: the plot and its margins.
    cell: Rect
    #: The lower edge of the title, if higher than right above the plot.
    title_bottom: float | None = None

    def room(self, along_y: bool = False) -> Room:
        """The room for a label along the plot."""
        start, size = self.plot[along_y], self.plot[2 + along_y]
        before = start - self.cell[along_y]
        after = self.cell[2 + along_y] - size - before
        return Room(self.cell[2 + along_y] + 2 * REACH, size + 2 * min(before, after))

    def reach(self, along_y: bool = False) -> tuple[float, float]:
        """The span a label along the plot must stay in."""
        start, size = self.cell[along_y], self.cell[2 + along_y]
        return start - REACH, start + size + REACH


Rooms = tuple[Room, Room]  # along x, along y
ANY = (Room(), Room())


def _wrapped(
    canvas: Canvas, label: Label, room: Room, size: float, weight: str
) -> tuple[Label, Extent]:
    e = canvas.measure(label, size, weight)
    if e.width <= room.limit:
        return label, e
    label = canvas.wrap(label, room.wrap, size, weight)
    return label, canvas.measure(label, size, weight)


def within(middle: float, length: float, span: tuple[float, float]) -> float:
    """The center for something ``length`` long: ``middle``, or as near to it
    as keeps the ends in ``span``."""
    lo, hi = span[0] + length / 2, span[1] - length / 2
    return min(max(middle, lo), hi) if lo <= hi else (lo + hi) / 2


def touch(a: Rect, b: Rect, gap: float) -> bool:
    """Whether two boxes are less than ``gap`` apart."""
    return (
        a[0] < b[0] + b[2] + gap
        and b[0] < a[0] + a[2] + gap
        and a[1] < b[1] + b[3] + gap
        and b[1] < a[1] + a[3] + gap
    )


def thinned(boxes: list[Rect], gap: float, first: bool = True) -> range:
    """Which of ``boxes``, a row of labels, to show so that they keep ``gap``
    from each other: every n-th, starting with the ``first`` or the n-th."""
    for n in range(1, len(boxes)):
        shown = range(0 if first else n - 1, len(boxes), n)
        if not any(touch(boxes[i], boxes[j], gap) for i, j in pairwise(shown)):
            return shown
    return range(min(len(boxes), 1))


def measure_title(canvas: Canvas, ax: AxesBase, plan: Layout, room: Room) -> None:
    """Fit the title to ``room`` and add it and the panel letter, which share a
    line, to the top margin."""
    th, m = canvas.theme, plan.margins
    plan.above = m.top
    taken = 0.0
    if ax._letter:
        plan.letter = canvas.measure(ax._letter, th.title_size, "bold")
        taken = REACH + plan.letter.width + LETTER_GAP
        m.top = max(m.top, plan.letter.height + TITLE_GAP)
    if ax.title:
        plan.title, e = _wrapped(canvas, ax.title, room.less(taken), th.title_size, th.title_weight)
        plan.labels.append((plan.title, e.width + taken, False))
        plan.title_h = e.height + TITLE_GAP
        m.top = max(m.top, plan.above + plan.title_h)


def title_bottom(ax: Any, plan: Layout, plot: Rect) -> float:
    """The lower edge of a title right above the plot."""
    y = plot_rect(ax, plan.xr, plan.yr, plot)[1] if isinstance(plan, Plan) else plot[1]
    return y - plan.above - TITLE_GAP


@part("title")
def draw_title(canvas: Canvas, ax: AxesBase, plan: Layout, place: Place, plot: Rect) -> None:
    """Draw the title above ``plot``, and the panel letter in the corner of
    the cell."""
    th = canvas.theme
    lo, hi = place.reach()
    if ax._letter:
        left, top, _, _ = place.cell
        canvas.text(left, top, ax._letter, th.title_size, weight="bold", va="top")
        lo = left + plan.letter.width + LETTER_GAP
    if plan.title is None:
        return
    x, _, w, _ = plot
    e = canvas.measure(plan.title, th.title_size, th.title_weight)
    loc = ax._title_loc
    middle = {
        "left": x + e.width / 2,
        "center": x + w / 2,
        "right": x + w - e.width / 2,
    }[loc]
    middle = within(middle, e.width, (lo, hi))
    bottom = title_bottom(ax, plan, place.plot)
    if place.title_bottom is not None:
        bottom = min(bottom, place.title_bottom)
    canvas.text(
        middle + {"left": -0.5, "center": 0.0, "right": 0.5}[loc] * e.width,
        bottom - e.depth,
        plan.title,
        th.title_size,
        weight=th.title_weight,
        ha=loc,
    )


class Hang(NamedTuple):
    """How a tick label hangs from its tick at an angle."""

    ha: HAlign
    baseline: float  # of the first line below the anchor, before turning
    left: float  # how far the label reaches from the anchor on the page
    right: float
    below: float


def hang(width: float, height: float, ascent: float, deg: float) -> Hang:
    """Hang a label below its tick at ``deg`` degrees, by its end if it reads
    upwards and by its start if it reads downwards."""
    if deg == 0:
        return Hang("center", ascent, width / 2, width / 2, height)
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    ha: HAlign = "right" if s > 0 else "left"
    # Slanted labels hang by a corner. The closer to upright they are, the
    # more they are centered on the tick instead.
    upright = max(0.0, (abs(s) - math.sqrt(0.5)) / (1.0 - math.sqrt(0.5)))
    center = ascent - height / 2
    baseline = ascent + (center - ascent) * upright
    xs = (-width, 0.0) if s > 0 else (0.0, width)
    ys = (baseline - ascent, baseline - ascent + height)
    px = [c * x + s * y for x in xs for y in ys]
    return Hang(ha, baseline, -min(px), max(px), max(c * y - s * x for x in xs for y in ys))


def _label_box(canvas: Canvas, label: Label, size: float) -> tuple[float, float]:
    """``(width, height)`` a tick label takes. Every line is as tall as the
    font, so the labels of an axis share a baseline whatever they say."""
    a, d = canvas.line_height(size)
    e = canvas.measure(label, size)
    return e.width, a + max(e.depth, d)


def _offset_height(canvas: Canvas, band: AxisBand) -> float:
    if not band.ticks.offset:
        return 0.0
    return OFFSET_GAP + canvas.measure(band.ticks.offset, canvas.theme.tick_label_size).height


def measure_band(
    canvas: Canvas, band: AxisBand, show_ticks: bool = True, room: Room = ANY[0]
) -> AxisBand:
    """Work out the size of ``band``, fitting its label to ``room``."""
    th = canvas.theme
    size = th.tick_label_size
    tick_out = th.tick_length if th.tick_direction == "out" else 0.0
    thick = 0.0
    if show_ticks and not any(band.ticks.labels):  # the marks alone
        thick = tick_out if band.ticks.values or band.ticks.minor else 0.0
    elif show_ticks:
        sizes = [_label_box(canvas, s, size) for s in band.ticks.labels]
        if band.side in ("top", "bottom"):
            a, _ = canvas.line_height(size)
            hangs = [hang(*wh, a, band.rotation) for wh in sizes]
            thick = tick_out + TICK_LABEL_GAP + max((g.below for g in hangs), default=0.0)
            thick += _offset_height(canvas, band)
        else:
            thick = tick_out + TICK_LABEL_GAP + max((w for w, _ in sizes), default=0.0)
            if band.side == "right":  # its offset text starts at the axis
                thick = max(thick, canvas.measure(band.ticks.offset, size).width + OFFSET_GAP)
    band.tick_thickness = thick
    if band.label:
        ls, lw = th.axis_label_size, th.axis_label_weight
        band.label, e = _wrapped(canvas, band.label, room, ls, lw)
        thick += AXIS_LABEL_GAP + e.height
    band.thickness = thick
    return band


@part(lambda canvas, band, *_, **__: f"{'x' if band.side in ('top', 'bottom') else 'y'} axis")
def draw_band(
    canvas: Canvas,
    band: AxisBand,
    rect: tuple[float, float, float, float],
    majors: list[float],
    minors: list[float],
    show_ticks: bool = True,
    reach: tuple[float, float] = (-math.inf, math.inf),
    rise: float = 0.0,
) -> None:
    """Draw ``band`` along ``rect`` (x, y, w, h). ``majors``/``minors`` are
    device positions along the side. The label is centered on the side, but
    kept inside the span ``reach``. ``rise`` lifts the offset text of a vertical
    band above the axes on top."""
    th = canvas.theme
    x, y, w, h = rect
    size = th.tick_label_size
    a, d = canvas.line_height(size)
    out = 1.0 if th.tick_direction == "out" else -1.0
    tl = th.tick_length
    side = band.side
    sign = {"left": -1.0, "top": -1.0, "right": 1.0, "bottom": 1.0}[side]
    edge = {"left": x, "right": x + w, "top": y, "bottom": y + h}[side] + sign * band.outset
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
            if not label:
                continue
            width, height = _label_box(canvas, label, size)
            below = height - a  # from the first baseline down
            if side == "bottom":
                g = hang(width, height, a, band.rotation)
                if band.rotation:
                    with canvas.group(_rotation(band.rotation, pos, start)):
                        canvas.text(0.0, g.baseline, label, size, ha=g.ha)
                else:
                    canvas.text(pos, start + a, label, size, ha="center")
            elif side == "top":
                canvas.text(pos, start - below, label, size, ha="center")
            else:
                ha = "left" if side == "right" else "right"
                canvas.text(start, pos + (a - below) / 2, label, size, ha=ha)
        if band.ticks.offset:
            e = canvas.measure(band.ticks.offset, size)
            if horizontal:  # beyond the tick labels
                at = edge + sign * band.tick_thickness + (-e.depth if sign > 0 else e.ascent)
                canvas.text(x + w, at, band.ticks.offset, size, ha="right")
            else:
                at = x if side == "left" else edge
                canvas.text(at, y - rise - OFFSET_GAP - d, band.ticks.offset, size)
    if band.label:
        ls, lw = th.axis_label_size, th.axis_label_weight
        e = canvas.measure(band.label, ls, lw)
        at = edge + sign * (band.tick_thickness + AXIS_LABEL_GAP)
        at += e.ascent if side in ("bottom", "right") else -e.depth
        if horizontal:
            middle = within(x + w / 2, e.width, reach)
            canvas.text(middle, at, band.label, ls, weight=lw, ha="center")
        else:
            middle = within(y + h / 2, e.width, reach)
            canvas.text(at, middle, band.label, ls, weight=lw, ha="center", rotation=90)


def _rotation(deg: float, x: float, y: float) -> tuple[float, float, float, float, float, float]:
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return (c, -s, s, c, x, y)


# -- colorbars ---------------------------------------------------------------------


class _LogLevels(_scales.Log):
    """The levels of contours are placed by hand or not, but are never long numbers."""

    def labels(self, values: Sequence[float], minus: bool = True) -> tuple[list[str], str]:
        return _ticker.write(_ticker.exact(values, linear=False), minus, longest=5), ""


@dataclass
class ColorbarSpec:
    mappable: Mappable
    label: Label | None = None
    orientation: Literal["vertical", "horizontal"] = "vertical"
    shrink: float = 1.0
    ticks: list[float] | None = None
    formatter: Any = None
    extend: Literal["auto", "neither", "both", "min", "max"] = "auto"
    #: The axes it stands beside, if not just the one with the mark.
    beside: list[Any] | None = None
    #: The axes whose marks it is for.
    axes: list[Any] = field(default_factory=list)

    def norm(self) -> Norm:
        return self.mappable.norm

    def alike(self, *, limits: bool = True) -> list[Mappable]:
        """The marks on its axes with this colormap, and with these limits if ``limits``,
        else with others."""
        ours, out = self.mappable, [self.mappable] if limits else []
        for m in (m for ax in self.axes for m in ax._drawn()):
            norm = getattr(m, "norm", None)
            if m is not ours and norm is not None and getattr(m, "cmap", None) == ours.cmap:
                same = type(norm) is type(ours.norm) and norm.limits == ours.norm.limits
                if same == limits:
                    out.append(m)
        return out

    def tips(self, length: float) -> tuple[float, float]:
        """How long the pointed ends at the lowest and at the highest value are, on a
        strip of this ``length`` in all. Each says that there are values beyond."""
        if self.extend != "auto":
            ends = self.extend in ("both", "min"), self.extend in ("both", "max")
        elif isinstance(self.mappable, (ContourSet, FilledContours)):
            ends = False, False  # nothing is drawn beyond the levels
        else:
            n = self.norm()
            lo, hi = n.limits
            near = 1e-9 * (hi - lo)  # within what rounding does
            spans = [_core.finite_range(m._mapped, n._domain) for m in self.alike()]
            ends = (
                any(s[0] < lo - near for s in spans if s),
                any(s[1] > hi + near for s in spans if s),
            )
        tip = min(CBAR_WIDTH, length / 4)
        return tip * ends[0], tip * ends[1]

    def positions(self, values: Sequence[float]) -> list[float]:
        """Positions in 0..1 along the strip."""
        n, edges = self.norm(), self.edges()
        if edges:
            return [_piecewise(edges, v) for v in values]
        return [min(1.0, max(0.0, n(v))) for v in values]

    def located(self, minus: bool, canvas: Canvas | None = None, length: float = 120.0) -> Ticks:
        """Ticks along a strip ``length`` points long, fitted to it if a
        ``canvas`` is given to measure labels with."""
        n = self.norm()
        lo, hi = n.limits
        axis = Axis(max_ticks=6, ticks=self.ticks, formatter=_ticker.get(self.formatter))
        horizontal = self.orientation == "horizontal"
        edges, m = self.edges(), self.mappable
        if edges:
            lo, hi = edges[0], edges[-1]
        cuts: list[Cut] = [((lo, hi), 0.0, length)]
        if isinstance(n, LogNorm):
            axis.scale = _scales.Log()
        if self.ticks is None and (at := edges or (isinstance(m, ContourSet) and m.levels)):
            if isinstance(n, LogNorm):
                axis.scale = _LogLevels()
            axis.ticks = self._some(canvas, at, axis, (lo, hi), length)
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

    def _some(
        self, canvas: Canvas | None, values: Sequence[float], axis: Axis, view: Range, length: float
    ) -> list[float]:
        """As many of ``values`` as can be labeled along the strip: every n-th, or
        where they are unevenly spaced all that keep clear of the one before."""
        places = {v: p * length for v, p in zip(values, self.positions(values), strict=True)}
        gaps = [q - p for p, q in pairwise(places.values())]
        some = list(values[:: -(-len(values) // 7)])
        if canvas is None:
            return some
        axis.ticks = list(values)
        shown = axis.locate(*view, minus=canvas.theme.unicode_minus)
        named = dict(zip(shown.values, shown.labels, strict=True))
        horizontal = self.orientation == "horizontal"
        room = _room(canvas, horizontal)

        def clear(some: Sequence[float]) -> bool:
            some = [v for v in some if v in named]
            at, labels = [places[v] for v in some], [named[v] for v in some]
            return _spacing(canvas, at, labels, horizontal)[0] >= room

        if gaps and max(gaps) > 1.01 * min(gaps):
            some = []
            for v in values:
                if clear([*some[-1:], v]):
                    some.append(v)
            return some
        for step in range(-(-len(values) // 7), len(values)):  # there can be many levels
            if clear(some := list(values[::step])):
                break
        return some

    def edges(self) -> Sequence[float] | None:
        """The values between the separate blocks of color the strip shows, if it does."""
        if isinstance(self.mappable, FilledContours):
            return self.mappable.levels
        n = self.norm()
        return n.boundaries if isinstance(n, BoundaryNorm) else None

    def strip(self) -> tuple[list[float], bool]:
        """The colormap positions shown along the strip, and whether they are
        separate classes."""
        if isinstance(self.mappable, FilledContours):
            return self.mappable.positions(), True
        n = self.norm()
        if isinstance(n, BoundaryNorm):
            return [n((a + b) / 2) for a, b in pairwise(n.boundaries)], True
        return [i / 255 for i in range(256)], False


def _piecewise(bounds: Sequence[float], v: float) -> float:
    n = len(bounds) - 1
    for i in range(n):
        if v <= bounds[i + 1] or i == n - 1:
            return (i + (v - bounds[i]) / ((bounds[i + 1] - bounds[i]) or 1.0)) / n
    return 1.0


def measure_colorbars(
    canvas: Canvas,
    colorbars: list[ColorbarSpec],
    plan: Layout,
    size: tuple[float, float],
    room: Rooms,
) -> float:
    """Measure the colorbars of a plot of about ``size`` and widen its margins
    for them, side by side. Returns the height of the offsets above them."""
    above, m = 0.0, plan.margins
    for cb in colorbars:
        if cb.beside:
            continue  # the figure places it
        vertical = cb.orientation == "vertical"
        length = size[vertical] * min(1.0, cb.shrink)
        tips = cb.tips(length)
        strip = length - sum(tips)
        ticks = cb.located(canvas.theme.unicode_minus, canvas, strip)
        band = AxisBand("right" if vertical else "bottom", ticks, cb.label)
        measure_band(canvas, band, room=room[vertical])
        plan.add_label(canvas, band)
        plan.colorbars.append((cb, band, m.right if vertical else m.bottom))
        thick = CBAR_GAP + CBAR_WIDTH + band.thickness
        if vertical:
            above = max(above, _offset_height(canvas, band))
            m.right += thick
        else:
            m.bottom += thick
            for p, text in zip(cb.positions(ticks.values), ticks.labels, strict=True):
                half = _label_box(canvas, text, canvas.theme.tick_label_size)[0] / 2
                at = (tips[0] + p * strip) / length
                plan.hanging.append((0.5 + (at - 0.5) * min(1.0, cb.shrink), half, half))
    over = plan.overhang(size[0])
    m.left, m.right = max(m.left, over[0]), max(m.right, over[1])
    return above


@part("colorbar")
def measure_legend(
    canvas: Canvas,
    spec: _legend.LegendSpec | None,
    marks: list[Artist],
    plan: Layout,
    size: tuple[float, float],
) -> None:
    """Widen the margins of a plot of about ``size`` for its legend if that goes
    outside, beyond all else."""
    if spec is None or not spec.loc.startswith("outside"):
        return
    items, m = _legend.entries(marks), plan.margins
    if not items:
        return
    box = _legend.measure(canvas, items, spec)
    if spec.loc == "outside right":
        plan.legend = box, m.right
        m.right += CBAR_GAP + box.width
        m.bottom = max(m.bottom, box.height - size[1])
    else:
        plan.legend = box, m.bottom
        m.bottom += CBAR_GAP + box.height
        plan.hanging.append((0.5, box.width / 2, box.width / 2))
        over = plan.overhang(size[0])
        m.left, m.right = max(m.left, over[0]), max(m.right, over[1])


def draw_legend(
    canvas: Canvas,
    spec: _legend.LegendSpec | None,
    marks: list[Artist],
    plan: Layout,
    rect: Rect,
    since: int,
) -> None:
    """The legend of ``marks``: in its own room, or in the plot, clear of what was
    drawn after the first ``since`` nodes of the scene."""
    x, y, w, h = rect
    if plan.legend is not None:
        box, outset = plan.legend
        if box.spec.loc == "outside right":
            at = x + w + outset + CBAR_GAP, y
        else:
            at = x + (w - box.width) / 2, y + h + outset + CBAR_GAP
        _legend.draw(canvas, box, *at)
    elif spec is not None and (items := _legend.entries(marks)):
        box = _legend.measure(canvas, items, spec)
        _legend.draw(canvas, box, *_legend.place(canvas, box, spec.loc, rect, since))


def draw_colorbar(
    canvas: Canvas, cb: ColorbarSpec, band: AxisBand, plot: Rect, outset: float, place: Place
) -> None:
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
    low, high = cb.tips(rect[2 + vertical])
    # The outline, with a corner more where an end is pointed.
    if vertical:
        ry, rh = ry + high, rh - low - high
        rect = (rx, ry, rw, rh)
        middle = rx + rw / 2
        below = [(rx + rw, ry + rh), *([(middle, ry + rh + low)] if low else []), (rx, ry + rh)]
        above = [(rx, ry), *([(middle, ry - high)] if high else []), (rx + rw, ry)]
    else:
        rx, rw = rx + low, rw - low - high
        rect = (rx, ry, rw, rh)
        middle = ry + rh / 2
        below = [(rx, ry), *([(rx - low, middle)] if low else []), (rx, ry + rh)]
        above = [(rx + rw, ry + rh), *([(rx + rw + high, middle)] if high else []), (rx + rw, ry)]

    def along(positions: list[float]) -> list[float]:
        return [ry + rh * (1 - p) if vertical else rx + rw * p for p in positions]

    contours = cb.mappable if isinstance(cb.mappable, ContourSet) else None
    if contours is None:
        t, classes = cb.strip()
        n = len(t)
        edges, ends = along([i / n for i in range(n + 1)]), [rx, rx + rw]
        size = (1, n, ends, edges) if vertical else (n, 1, edges, [ry, ry + rh])
        lut = cb.mappable.cmap.lut(cb.mappable.alpha)
        for end, corners in ((t[0], below), (t[-1], above)):
            if len(corners) == 3:
                color = cb.mappable.cmap(end)
                # A little into the strip, so that nothing shows between them.
                over = [
                    (x, y + math.copysign(SEAM, ry + rh / 2 - y))
                    if vertical
                    else (x + math.copysign(SEAM, rx + rw / 2 - x), y)
                    for x, y in (corners[0], corners[2])
                ]
                corners = [over[0], *corners, over[1]] if cb.mappable.alpha >= 1 else corners
                fill = with_alpha(color, cb.mappable.alpha)
                canvas.path(*_columns(corners), fill=fill, close=True)
        canvas.colormapped_image(t, *size, lut, 0.0, 1.0, view=rect, nearest=classes)
    ink = canvas.theme.spine_color
    canvas.path(*_columns(below + above), stroke=ink, width=0.8, close=True)
    if contours:  # shown as the lines they are
        for line, p in zip(contours.children, along(cb.positions(contours.levels)), strict=True):
            assert isinstance(line, Line)
            ends = ([rx], [p], [rx + rw], [p]) if vertical else ([p], [ry], [p], [ry + rh])
            stroke = dash(line.linestyle, line.linewidth)
            canvas.segments(*ends, color=line.color, width=line.linewidth, dash=stroke)
    majors, minors = (along(cb.positions(v)) for v in (band.ticks.values, band.ticks.minor))
    draw_band(canvas, band, rect, majors, minors, reach=place.reach(vertical))


def _columns(points: list[tuple[float, float]]) -> tuple[list[float], list[float]]:
    return [x for x, _ in points], [y for _, y in points]


# -- the axes frame --------------------------------------------------------------


@dataclass(kw_only=True)
class Plan(Layout):
    """A 2D axes measured for layout."""

    xr: Range
    yr: Range
    bottom: AxisBand
    left: AxisBand
    twins: list[tuple[Axes, AxisBand, Range]] = field(default_factory=list)
    #: Secondary axes, each with the view it converts and the axis that shows.
    secondary: list[tuple[SecondaryAxis, Range, Axis, AxisBand]] = field(default_factory=list)
    inner: frozenset[str] = frozenset()


def _clearance(
    canvas: Canvas, axis: Axis, cuts: list[Cut], ticks: Ticks, horizontal: bool
) -> tuple[float, float]:
    """`_spacing` of ``ticks`` on ``axis``."""
    at = [_place(axis, cuts, v, horizontal) for v in ticks.values]
    return _spacing(canvas, at, ticks.labels, horizontal)


def _room(canvas: Canvas, horizontal: bool) -> float:
    """The space there should be between two tick labels."""
    size = canvas.theme.tick_label_size
    return 0.75 * size if horizontal else 0.6 * canvas.measure("0", size).height


def _spacing(
    canvas: Canvas, at: list[float], labels: list[Label], horizontal: bool
) -> tuple[float, float]:
    """The smallest space between two neighboring tick labels, and the smallest
    distance between their ticks, which are ``at`` these places, in points."""
    size = canvas.theme.tick_label_size
    if horizontal:
        half = [canvas.measure(s, size).width / 2 for s in labels]
    else:
        line = canvas.measure("0", size).height
        half = [line * max(len(plain(s).splitlines()), 1) / 2 for s in labels]
    ends = sorted(zip(at, half, strict=True))
    clear = min((q - n - p - m for (p, m), (q, n) in pairwise(ends)), default=math.inf)
    return clear, min((q - p for p, q in pairwise(sorted(at))), default=math.inf)


def _fit(canvas: Canvas, axis: Axis, cut: Cut, horizontal: bool) -> Ticks:
    """Ticks for one piece of an axis, using fewer ticks when the labels would
    crowd each other, but not fewer than two if there can be two."""
    r, _, length = cut
    minus, room = canvas.theme.unicode_minus, _room(canvas, horizontal)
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


def _converted(sec: SecondaryAxis, view: Range, axis: Axis, rect: Rect) -> list[Cut]:
    """The pieces of a secondary ``axis`` along ``rect``, where the one it converts
    shows ``view``."""
    x, y, w, h = rect
    flat = sec._which == "x"
    cuts = _cuts(sec._base, view, x if flat else y, w if flat else h, flat)
    return axis.scale.cuts(sec._base, cuts, flat)  # type: ignore[attr-defined]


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


def _nearest(axis: Axis, cuts: list[Cut], v: float, horizontal: bool) -> float:
    """Like `_place`, but for a value out of sight that of the nearest one in sight."""
    ends = [min(max(v, min(view)), max(view)) for view, _, _ in cuts]
    return _place(axis, cuts, min(ends, key=lambda e: abs(e - v)), horizontal)


def _fit_pieces(canvas: Canvas, axis: Axis, cuts: list[Cut], horizontal: bool) -> Ticks:
    """Ticks fitted to each piece of a broken axis. A piece too short for two
    labels keeps the one closest to zero, and where the labels on either side of
    a gap would collide, the one after the gap is dropped."""
    parts = [_fit(canvas, axis, cut, horizontal) for cut in cuts]
    if len(parts) == 1:
        return parts[0]
    for cut, own in zip(cuts, parts, strict=True):
        if _clearance(canvas, axis, [cut], own, horizontal)[0] < 0.0:
            i = min(range(len(own.values)), key=lambda i: abs(own.values[i]))
            own.values, own.labels = [own.values[i]], [own.labels[i]]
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


Views = dict[Axis, Range]


def views_of(axes: Iterable[Axes]) -> Views:
    """The view of every axis of ``axes`` and their twins, from the marks of all
    that hold it."""
    spans: dict[Axis, Range | None] = {}
    sticky: dict[Axis, list[float]] = {}
    for host in axes:
        for ax in (host, *(twin for twin, _ in host._twins)):
            both = (ax.xaxis, ax.yaxis)
            scales = (ax.xaxis.scale, ax.yaxis.scale)
            for axis in both:
                spans.setdefault(axis, None)
                sticky.setdefault(axis, [])
            for a in ax._artists:
                limits, rests = a.limits(*scales), a.sticky(*scales)
                for axis, span, rest in zip(both, limits, rests, strict=True):
                    spans[axis] = union(spans[axis], span)
                    sticky[axis] += rest
    return {axis: axis.view(span, sticky[axis]) for axis, span in spans.items()}


def measure(
    ax: Axes,
    canvas: Canvas,
    views: Views,
    width_hint: float = 200.0,
    height_hint: float = 160.0,
    room: Rooms = ANY,
    inner: frozenset[str] = frozenset(),
) -> Plan:
    """Work out the space the frame needs. The hints are the size the plot is
    expected to have; labels are fitted to ``room``. ``inner`` names what a
    neighbor that shares the axis already shows: any of "x ticks", "x label",
    "y ticks" and "y label"."""
    th = canvas.theme
    size = th.tick_label_size
    frame = ax._frame_on
    taken = 0.0
    if ax._letter:  # it is right above the label of the y axis
        taken = REACH + canvas.measure(ax._letter, th.title_size, "bold").height

    def fitted(axis: Axis, own: Side, horizontal: bool) -> tuple[list[Cut], Ticks]:
        length = width_hint if horizontal else height_hint
        cuts = _cuts(axis, views[axis], 0.0, length, horizontal)
        ticks = _fit_pieces(canvas, axis, cuts, horizontal)
        return cuts, ticks.bare() if own.bare else ticks

    def hangs(axis: Axis, cuts: list[Cut], ticks: Ticks, rot: float = 0.0) -> None:
        """Tick labels near the ends of the axis hang past the plot."""
        ascent, _ = canvas.line_height(size)
        for v, label in zip(ticks.values, ticks.labels, strict=True):
            f = _place(axis, cuts, v, True) / width_hint
            if math.isfinite(f):
                g = hang(*_label_box(canvas, label, size), ascent, rot)
                plan.hanging.append((f, g.left, g.right))

    xcuts, xticks = fitted(ax.xaxis, ax._xside, True)
    _, yticks = fitted(ax.yaxis, ax._yside, False)
    if "x ticks" in inner:
        xticks = xticks.bare()
    if "y ticks" in inner:
        yticks = yticks.bare()
    xlabel = None if "x label" in inner else ax._xside.label
    ylabel = None if "y label" in inner else ax._yside.label
    rot = _x_rotation(canvas, ax, xcuts, xticks) if frame else 0.0
    bottom = measure_band(canvas, AxisBand("bottom", xticks, xlabel, rot), frame, room[0])
    left = measure_band(canvas, AxisBand("left", yticks, ylabel), frame, room[1].less(taken))
    m = Margins(left=left.thickness, bottom=bottom.thickness)
    plan = Plan(
        xr=views[ax.xaxis], yr=views[ax.yaxis], bottom=bottom, left=left, margins=m, inner=inner
    )
    plan.add_label(canvas, bottom)
    plan.add_label(canvas, left, taken)
    above = 0.0  # room for the offset text of the y axes
    if frame:
        hangs(ax.xaxis, xcuts, xticks, rot)
        above = _offset_height(canvas, left)
    used = {"right": 0.0, "top": 0.0}

    def beside(axis: Axis, own: Side, cuts: list[Cut], ticks: Ticks, across: bool) -> AxisBand:
        """One more axis on the right or on top, outside those that are there."""
        nonlocal above
        band = AxisBand("right" if across else "top", ticks, own.label)
        measure_band(canvas, band, room=room[across])
        plan.add_label(canvas, band)
        if across:
            above = max(above, _offset_height(canvas, band))
        else:
            hangs(axis, cuts, ticks)
        band.outset = used[band.side] + (TWIN_GAP if used[band.side] else 0.0)
        used[band.side] = band.outset + band.thickness
        return band

    for twin, which in ax._twins:
        across = which == "x"  # twinx: shares x, own y axis on the right
        axis, own = (twin.yaxis, twin._yside) if across else (twin.xaxis, twin._xside)
        band = beside(axis, own, *fitted(axis, own, not across), across)
        plan.twins.append((twin, band, views[axis]))
    for sec in ax._secondary:
        across, seen = sec._which == "y", views[sec._base]
        axis = sec._shown(seen)
        cuts = _converted(sec, seen, axis, (0.0, 0.0, width_hint, height_hint))
        ticks = _fit_pieces(canvas, axis, cuts, not across)
        ticks = ticks.bare() if sec._side.bare else ticks
        band = beside(axis, sec._side, cuts, ticks, across)
        plan.secondary.append((sec, seen, axis, band))
    over = plan.overhang(width_hint)
    m.left, m.right, m.top = max(m.left, over[0]), max(used["right"], over[1]), used["top"]
    hint = (width_hint, height_hint)
    m.top += max(above, measure_colorbars(canvas, ax._colorbars, plan, hint, room))
    measure_legend(canvas, ax._legend, ax._drawn(), plan, hint)
    measure_title(canvas, ax, plan, room[0])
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


def plot_rect(ax: Axes, xr: Range, yr: Range, rect: Rect) -> Rect:
    """The part of ``rect`` the plot takes: all of it, or with an equal aspect
    the largest centered part with the right proportions."""
    x, y, w, h = rect
    if ax._aspect != "equal":
        return rect
    sx = abs(ax.xaxis.scale.transform(xr[1]) - ax.xaxis.scale.transform(xr[0])) or 1.0
    sy = abs(ax.yaxis.scale.transform(yr[1]) - ax.yaxis.scale.transform(yr[0])) or 1.0
    u = min(w / sx, h / sy)
    nw, nh = u * sx, u * sy
    return x + (w - nw) / 2, y + (h - nh) / 2, nw, nh


def _fit_pie(canvas: Canvas, ax: Axes, view: Range, plot: Rect) -> tuple[Range, list[Artist]]:
    """Widen the limits a pie chose until the names of its wedges, whose size
    is in points, fit in the plot. Returns the limits and the marks to draw."""
    _, _, w, h = plot
    full = min(w, h) / (view[1] - view[0])  # points per data unit, names aside
    names = [a for a in ax._artists if isinstance(a, WedgeLabel)]

    def fit(wrap_at: float | None = None) -> tuple[float, dict[int, Label]]:
        unit, wrapped = full, {}
        for a in names:
            size = a.fontsize or canvas.theme.axis_label_size
            sides = 2 if a.ha == "center" else 1
            text = a.text
            if wrap_at is not None:
                text = canvas.wrap(text, sides * (w / 2 - abs(a.x) * wrap_at), size)
            wrapped[id(a)] = text
            e = canvas.measure(text, size)
            for at, room in ((a.x, w / 2 - e.width / sides), (a.y, h / 2 - e.height / 2)):
                if at:
                    unit = min(unit, room / abs(at))
        return unit, wrapped

    unit, wrapped = fit()
    if unit < PIE_WRAP * full:
        unit, wrapped = max((unit, wrapped), fit(PIE_WRAP * full), key=lambda f: f[0])
    if unit < PIE_MIN * full:
        unit = PIE_MIN * full
        warn(
            f"the pie labels do not fit in a {w:.0f} x {h:.0f} pt plot, so some stick out; "
            "shorten them, use a legend instead or make the figure larger"
        )
    shown = [replace(a, text=wrapped[id(a)]) if id(a) in wrapped else a for a in ax._artists]  # type: ignore[call-arg]
    return (view[0] * full / unit, view[1] * full / unit), shown


def draw(ax: Axes, canvas: Canvas, plan: Plan, place: Place) -> View:
    th = canvas.theme
    artists = ax._artists
    if ax._pie_view is not None and ax._pie_view == plan.xr == plan.yr:
        limits, artists = _fit_pie(canvas, ax, plan.xr, place.plot)
        plan = replace(plan, xr=limits, yr=limits)
    x, y, w, h = rect = plot_rect(ax, plan.xr, plan.yr, place.plot)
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
            style: dict[str, Any] = {"color": th.grid_color, "width": th.grid_width}
            gx = [p for p in xs if cx - 0.01 <= p <= cx + cw + 0.01]
            gy = [p for p in ys if cy - 0.01 <= p <= cy + ch + 0.01]
            with canvas.group(name="grid"):
                if gx:
                    n = len(gx)
                    canvas.segments(gx, [cy] * n, gx, [cy + ch] * n, **style)
                if gy:
                    n = len(gy)
                    canvas.segments([cx] * n, gy, [cx + cw] * n, gy, **style)

    since = canvas.scene.count()  # what the legend must keep clear of
    for _, cell_view, region in cells:
        draw_artists(canvas, artists, cell_view, region)
    twin_views: list[View] = []
    for twin, band, r in plan.twins:
        if band.side == "right":
            twin_tf = transform(ax.xaxis.scale, twin.yaxis.scale, plan.xr, r, rect)
            twin_view = View(twin_tf, x, y, w, h, plan.xr, r)
        else:
            twin_tf = transform(twin.xaxis.scale, ax.yaxis.scale, r, plan.yr, rect)
            twin_view = View(twin_tf, x, y, w, h, r, plan.yr)
        draw_artists(canvas, twin._artists, twin_view)
        twin._last_view, twin._last_ticks = (
            twin_view,
            (xt, band.ticks) if band.side == "right" else (band.ticks, yt),
        )
        twin_views.append(twin_view)

    extra = [b for _, b, _ in plan.twins] + [b for *_, b in plan.secondary]
    if ax._frame_on:
        spines: set[str] = {*th.spines, *(b.side for b in extra if not b.outset)}
        if broken:
            _draw_broken_spines(canvas, spines, xcuts, ycuts)
        else:
            _draw_spines(canvas, spines, rect)
    along_x, along_y = place.reach(), place.reach(along_y=True)
    below_letter = (along_y[0] + REACH + plan.letter.height, along_y[1]) if ax._letter else along_y
    shown = ax._frame_on
    rise = max((b.outset + b.thickness for b in extra if b.side == "top"), default=0.0)
    draw_band(canvas, plan.bottom, rect, xs, xm, show_ticks=shown, reach=along_x)
    draw_band(canvas, plan.left, rect, ys, ym, show_ticks=shown, reach=below_letter, rise=rise)
    placed: list[Callable[[float], float]] = [
        tv.tf.y if b.side == "right" else tv.tf.x for tv, b in zip(twin_views, extra, strict=False)
    ]
    for sec, seen, axis, _ in plan.secondary:
        cuts = _converted(sec, seen, axis, rect)
        placed.append(partial(_place, axis, cuts, horizontal=sec._which == "x"))
    for band, place_at in zip(extra, placed, strict=True):
        across = band.side == "right"
        majors, minors = ([place_at(v) for v in t] for t in (band.ticks.values, band.ticks.minor))
        reach = along_y if across else along_x
        draw_band(canvas, band, rect, majors, minors, reach=reach, rise=rise)
        if band.outset:  # beyond another twin, so it needs a spine of its own
            out = band.outset
            grown = (x, y, w + out, h) if across else (x, y - out, w, h + out)
            _draw_spines(canvas, {band.side}, grown)
    for cb, band, outset in plan.colorbars:
        draw_colorbar(canvas, cb, band, rect, outset, place)
    draw_title(canvas, ax, plan, place, rect)
    for inset, bounds in ax._insets:
        bx, by, bw, bh = bounds
        inset_rect = (x + bx * w, y + (1 - by - bh) * h, bw * w, bh * h)
        views = views_of([inset])
        ix, iy, iw, ih = inset_rect
        actual = plot_rect(inset, views[inset.xaxis], views[inset.yaxis], inset_rect)
        iplan = measure(inset, canvas, views, *actual[2:])
        im = iplan.margins
        cw, ch = iw + im.left + im.right, ih + im.top + im.bottom
        cx, cy = ix - im.left, iy - im.top
        # The labels of an inset belong in this plot too, so an inset near an
        # edge moves in to keep them there, unless it was meant to stick out.
        if min(bx, by) >= 0 and max(bx + bw, by + bh) <= 1:
            edge = 2 * INSET_PAD
            cx = within(cx + cw / 2, cw, (x + edge, x + w - edge)) - cw / 2
            cy = within(cy + ch / 2, ch, (y + edge, y + h - edge)) - ch / 2
        cell = (cx, cy, cw, ch)
        shown = (cx + im.left, cy + im.top, iw, ih)
        with canvas.group(name="inset"):
            canvas.rects(
                [cx - INSET_PAD],
                [cy - INSET_PAD],
                [cx + cw + INSET_PAD],
                [cy + ch + INSET_PAD],
                fill=th.background,
            )
            if inset._zoom:  # behind the inset and its labels
                _draw_zoom(
                    canvas,
                    [_nearest(ax.xaxis, xcuts, v, True) for v in views[inset.xaxis]],
                    [_nearest(ax.yaxis, ycuts, v, False) for v in views[inset.yaxis]],
                    plot_rect(inset, views[inset.xaxis], views[inset.yaxis], shown),
                )
            draw(inset, canvas, iplan, Place(shown, cell))
    draw_legend(canvas, ax._legend, ax._drawn(), plan, rect, since)
    ax._last_view, ax._last_ticks = view, (xt, yt)
    return view


@part("zoom")
def _draw_zoom(canvas: Canvas, xs: list[float], ys: list[float], inset: Rect) -> None:
    """Frame the part of the plot from ``xs`` to ``ys`` that an ``inset`` shows, and join
    their corners by the two lines that pass both."""
    (left, right), (top, bottom) = sorted(xs), sorted(ys)
    if not (right > left and bottom > top):
        return  # out of sight, or in a gap of the axis
    th = canvas.theme
    ink = over((*th.text_color[:3], 128), th.background)
    look = {"color": ink, "width": 0.75}
    canvas.rects([left], [top], [right], [bottom], stroke=ink, width=0.75)
    ix, iy, iw, ih = inset
    corners = [((left, right)[i], (top, bottom)[j]) for i in (0, 1) for j in (0, 1)]
    others = [((ix, ix + iw)[i], (iy, iy + ih)[j]) for i in (0, 1) for j in (0, 1)]
    for a, b in zip(corners, others, strict=True):
        if not any(
            _passes(a, b, r) for r in ((left, top, right, bottom), (ix, iy, ix + iw, iy + ih))
        ):
            canvas.segments([a[0]], [a[1]], [b[0]], [b[1]], **look)
    canvas.rects([ix], [iy], [ix + iw], [iy + ih], fill=th.background)


def _passes(
    a: tuple[float, float], b: tuple[float, float], box: tuple[float, float, float, float]
) -> bool:
    """Whether the line from ``a`` to ``b`` goes through the inside of ``box``."""
    lo, hi = 0.0, 1.0
    for k in (0, 1):
        start, step = a[k], b[k] - a[k]
        near, far = box[k] + 0.01, box[k + 2] - 0.01
        if abs(step) < 1e-9:
            if not near < start < far:
                return False
            continue
        s, t = sorted(((near - start) / step, (far - start) / step))
        lo, hi = max(lo, s), min(hi, t)
    return hi > lo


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
                _draw_artist(canvas, a, view)
    free = [a for a in ordered if not a.clip]
    view = replace(view, tf=view.tf.within(0.0, 0.0, canvas.width, canvas.height))
    if free and region is not None:
        with canvas.group(clip=region):
            for a in free:
                _draw_artist(canvas, a, view)
    else:
        for a in free:
            _draw_artist(canvas, a, view)


def part_name(a: Artist) -> str:
    """What the group of a mark is called: its kind and its label."""
    name = type(a).__name__.lower()
    return f"{name} {plain(a.label)}" if a.label else name


def _draw_artist(canvas: Canvas, a: Artist, view: View) -> None:
    # Not `Canvas.group`: there can be thousands of these.
    canvas.scene.begin_group(name=part_name(a), raster=a.rasterized)
    a.draw(canvas, view)
    canvas.scene.end_group()


@part("spines")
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


@part("spines")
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


__all__ = [
    "Axis",
    "ColorbarSpec",
    "Layout",
    "Margins",
    "Place",
    "Plan",
    "draw",
    "measure",
    "views_of",
]
