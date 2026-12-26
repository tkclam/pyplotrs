"""Figures: a page holding a grid of axes, and how it is saved.

    fig, ax = pp.subplots()
    fig, axs = pp.subplots(2, 3, figsize=(180, 100), units="mm", sharex=True)
    fig, axd = pp.subplot_mosaic("AAB;CDB")

Sizes are in points by default, so a figure can be planned against its type
size; the 250 x 200 pt default is one journal column wide.
"""

# pyright: reportOverlappingOverload=false
# (`subplots` returns one axes, a list or a grid, and an ``int`` may be 1)

from __future__ import annotations

import html
import math
import os
import textwrap
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import IO, TYPE_CHECKING, Any, Literal, TypedDict, Unpack, get_args, overload

from . import _check, _data, _frame, _hints, _legend
from ._canvas import Canvas
from ._frame import ColorbarSpec, Place
from .artists import ContourSet, FilledContours, Mappable
from .axes import Axes, AxesBase
from .colors import to_hex
from .text import Label, as_label, plain
from .theme import Theme, resolve
from .ticker import FormatterLike

if TYPE_CHECKING:
    from .axes3d import Axes3D
    from .polar import PolarAxes

__all__ = ["Figure", "figure", "subplot_mosaic", "subplots"]

OUTER = 6.0  # page margin
WSPACE = 16.0  # between one plot's frame and the next one's
HSPACE = 14.0
TIGHT = 8.0  # the same, where a shared axis has no labels in between
SUPTITLE_GAP = 6.0
LEGEND_GAP = 10.0
Format = Literal["png", "pdf", "svg", "tiff", "html"]
MIN_PLOT = 10.0  # no plot is drawn smaller than this, whatever the page
SMALL_PLOT = 40.0  # the smallest plot worth suggesting
INLINE_DPI = 192.0  # in notebooks: twice the 96 pixels per inch of a web page

Projection = Literal["3d", "polar"] | None
Units = Literal["pt", "in", "cm", "mm"]
Size = tuple[float, float] | list[float]
Share = bool | Literal["all", "row", "col", "none"]
Span = tuple[int, int, int, int]  # row, col, rowspan, colspan


def _axes_class(projection: Projection) -> type:
    if projection is None:
        return Axes
    if projection == "3d":
        from .axes3d import Axes3D

        return Axes3D
    if projection == "polar":
        from .polar import PolarAxes

        return PolarAxes
    raise ValueError(f"unknown projection {projection!r}; expected None, '3d' or 'polar'")


@_hints.explained
class Figure(_hints.Strict):
    """A page holding axes on a grid. Create with `subplots`, `subplot_mosaic`
    or `figure`."""

    _ATTRIBUTES = frozenset(
        {"size", "theme", "nrows", "ncols", "width_ratios", "height_ratios", "sharex", "sharey"}
    )
    _HINTS = _hints.FIGURE

    def __init__(
        self,
        figsize: Size | None = None,
        *,
        units: Units = "pt",
        theme: Theme | str | None = None,
        nrows: int = 1,
        ncols: int = 1,
        width_ratios: _data.Floats | None = None,
        height_ratios: _data.Floats | None = None,
        sharex: Share = False,
        sharey: Share = False,
    ) -> None:
        self.theme = resolve(theme)
        _check.choice("units", units, _data.UNIT_TO_PT)
        self.size = self.theme.figsize if figsize is None else _data.figsize_points(figsize, units)
        self.nrows, self.ncols = _check.count("nrows", nrows), _check.count("ncols", ncols)
        self.width_ratios = _ratios(width_ratios, self.ncols, "width_ratios")
        self.height_ratios = _ratios(height_ratios, self.nrows, "height_ratios")
        self.sharex, self.sharey = _share("sharex", sharex), _share("sharey", sharey)
        self._suptitle: Label | None = None
        self._inner_labels = False
        self._slots: list[tuple[Any, Span]] = []
        self._legend: _legend.LegendSpec | None = None
        self._legend_ncols: int | None = None
        self._warned: set[str] = set()

    # -- building ------------------------------------------------------------------

    @property
    def axes(self) -> tuple[Any, ...]:
        """Every axes in the figure, in the order added."""
        return tuple(ax for ax, _ in self._slots)

    @overload
    def add_axes(
        self,
        row: int = 0,
        col: int = 0,
        rowspan: int = 1,
        colspan: int = 1,
        *,
        projection: None = None,
    ) -> Axes: ...
    @overload
    def add_axes(
        self,
        row: int = 0,
        col: int = 0,
        rowspan: int = 1,
        colspan: int = 1,
        *,
        projection: Literal["3d"],
    ) -> Axes3D: ...
    @overload
    def add_axes(
        self,
        row: int = 0,
        col: int = 0,
        rowspan: int = 1,
        colspan: int = 1,
        *,
        projection: Literal["polar"],
    ) -> PolarAxes: ...

    def add_axes(
        self,
        row: int = 0,
        col: int = 0,
        rowspan: int = 1,
        colspan: int = 1,
        *,
        projection: Projection = None,
    ) -> Any:
        """Add an axes covering grid cells ``row..row+rowspan``, ``col..col+colspan``.

        ``projection`` is ``"polar"`` or ``"3d"``; without it the axes is a plain 2D
        one.
        """
        if not (
            row >= 0
            and col >= 0
            and rowspan >= 1
            and colspan >= 1
            and row + rowspan <= self.nrows
            and col + colspan <= self.ncols
        ):
            raise ValueError(
                f"cells ({row}, {col}) + ({rowspan}, {colspan}) fall outside the "
                f"{self.nrows}x{self.ncols} grid"
            )
        ax = _axes_class(projection)(self.theme, self)
        span = (row, col, rowspan, colspan)
        if isinstance(ax, Axes):
            self._share(ax, span)
        self._slots.append((ax, span))
        return ax

    def set(self, *, suptitle: Label | None = None, inner_labels: bool | None = None) -> Figure:
        """Set the figure title. Axes that share an axis with the one below
        them (or to their left) leave its tick labels and axis label to that
        one; ``inner_labels=True`` shows them on every axes.

        ``suptitle`` stands above all plots, and may hold math or rich text.
        """
        if suptitle is not None:
            self._suptitle = as_label(suptitle)
        if inner_labels is not None:
            self._inner_labels = _check.flag("inner_labels", inner_labels)
        return self

    def suptitle(self, text: Label) -> Figure:
        """A title above all the axes: short for ``set(suptitle=text)``."""
        return self.set(suptitle=text)

    def legend(
        self,
        loc: Literal["right", "bottom"] = "right",
        *,
        ncols: int | None = None,
        title: Label | None = None,
        frameon: bool = False,
        fontsize: float | None = None,
    ) -> None:
        """One legend for the labeled marks of every axes, in its own space
        beside (``"right"``) or below (``"bottom"``) the plots. Without
        ``ncols`` it takes as many columns as it needs to fit the page.

        ``loc`` is one of these two. ``ncols`` is the number of columns, ``title`` a heading, ``fontsize`` in
        points; ``frameon=True`` draws a box.
        """
        _check.choice("loc", loc, ("right", "bottom"))
        if not any(a.label for ax in self.axes for a in ax._drawn(insets=True)):
            _data.warn("legend(): no mark has a label yet; pass label= when plotting")
        ncols = None if ncols is None else _check.count("ncols", ncols)
        self._legend = _legend.LegendSpec("best", ncols or 1, title, frameon, _size(fontsize))
        self._legend_loc = loc
        self._legend_ncols = ncols

    def colorbar(
        self,
        mappable: Mappable,
        *,
        ax: Any = None,
        label: Label | None = None,
        orientation: Literal["vertical", "horizontal"] = "vertical",
        shrink: float = 1.0,
        ticks: _data.Floats | None = None,
        formatter: FormatterLike | None = None,
        extend: Literal["auto", "neither", "both", "min", "max"] = "auto",
    ) -> None:
        """A colorbar for a colormapped mark (from ``imshow``, ``scatter(c=...)``,
        ``contourf``, ...), beside or below the axes holding it. Colorbars of
        several marks on one axes stand side by side.

        ``ax`` lists the axes that it is for, if they are several, such as the ``axs``
        of `subplots`: it then stands beside all of them. Give their marks the same
        limits, for example with ``norm=mappable.norm``.

        ``orientation="horizontal"`` puts it below. ``shrink`` is its length as a
        fraction of the plot's. ``ticks`` places ticks by hand, and ``formatter``
        labels them, like ``yformatter`` in `Axes.set`. ``label`` names the quantity, and
        ``mappable`` is the mark. ``extend`` says which ends are pointed, to show that
        there are values beyond them, by default those where there are some.
        """
        if getattr(mappable, "cmap", None) is None or getattr(mappable, "norm", None) is None:
            raise TypeError(
                "colorbar() needs a colormapped mark, e.g. the result of imshow() or scatter(c=...)"
            )
        _check.choice("orientation", orientation, ("vertical", "horizontal"))
        _check.choice("extend", extend, ("auto", "neither", "both", "min", "max"))
        if isinstance(mappable, (ContourSet, FilledContours)) and extend not in ("auto", "neither"):
            raise ValueError("contours have no colors beyond their levels; add levels instead")
        if isinstance(formatter, str):
            _check.template("formatter", formatter)
        owner = next(filter(None, (ax._holder(mappable) for ax in self.axes)), None)
        if owner is None:
            raise ValueError("colorbar(): that mark is not in this figure")
        beside = None if ax is None else self._members(ax)
        if beside == [owner]:
            beside = None
        spec = ColorbarSpec(
            mappable,
            None if label is None else as_label(label),
            orientation,
            _check.positive("shrink", shrink),
            None if ticks is None else [float(t) for t in ticks],
            formatter,
            extend,
            beside,
            beside or [owner],
        )
        shown = {cb.mappable for ax in self.axes for cb in ax._colorbars}
        if beside and any(m not in shown for m in spec.alike(limits=False)):
            _data.warn(
                "colorbar(): another mark on these axes has the same colormap with other limits, "
                "so the colorbar does not fit it; pass norm=mark.norm to share them"
            )
        owner._colorbars = [cb for cb in owner._colorbars if cb.mappable is not mappable] + [spec]

    def _members(self, axs: Any) -> list[AxesBase]:
        """The axes of this figure that ``axs`` holds, one or nested lists or a dict of
        them, in the order they were added."""

        def flat(axs: Any) -> Iterator[Any]:
            if isinstance(axs, (AxesBase, str)) or not isinstance(axs, Iterable):
                yield axs
            else:
                for ax in axs.values() if isinstance(axs, Mapping) else axs:
                    yield from flat(ax)

        given = list(flat(axs))
        for ax in given:
            if not isinstance(ax, AxesBase):
                raise TypeError(f"colorbar(): ax must be axes or a list of them, got {ax!r}")
            if ax not in self.axes:
                raise ValueError("colorbar(): ax has an axes that is not a panel of this figure")
        if not given:
            raise ValueError("colorbar(): ax is empty")
        return [ax for ax in self.axes if ax in given]

    def _outer_colorbars(self) -> list[ColorbarSpec]:
        """The colorbars that stand beside several axes."""
        return [cb for ax in self.axes for cb in ax._colorbars if cb.beside]

    def _last_of(self, ax: AxesBase) -> list[ColorbarSpec]:
        """The colorbars for several axes that go with ``ax`` where each axes is shown
        by itself, as its own."""
        return [
            replace(cb, beside=None)
            for cb in self._outer_colorbars()
            if cb.beside and cb.beside[-1] is ax
        ]

    # -- layout ----------------------------------------------------------------------

    def _share(self, new: Axes, span: Span) -> None:
        """Give ``new`` the axis of the axes that are to share it."""
        for mode, name in ((self.sharex, "xaxis"), (self.sharey, "yaxis")):
            for ax, (row, col, _, _) in self._slots:
                same = mode is True or (mode == "row" and row == span[0])
                if isinstance(ax, Axes) and (same or (mode == "col" and col == span[1])):
                    setattr(new, name, getattr(ax, name))
                    break

    def _views(self) -> _frame.Views:
        return _frame.views_of(ax for ax in self.axes if isinstance(ax, Axes))

    def _alone(self, ax: Any, size: tuple[float, float]) -> Figure:
        """A figure holding just ``ax`` as it looks in this one."""
        fig = Figure(size, theme=self.theme)
        fig._slots = [(ax, (0, 0, 1, 1))]
        views = self._views()
        fig._views = lambda: views  # type: ignore[method-assign]
        outer = [replace(cb, beside=[ax]) for cb in self._last_of(ax)]
        fig._outer_colorbars = lambda: outer  # type: ignore[method-assign]
        return fig

    def _tracks(
        self,
        start: float,
        total: float,
        n: int,
        ratios: list[float],
        before: list[float],
        after: list[float],
        gaps: list[float],
    ) -> tuple[list[tuple[float, float]], float]:
        """``(offset, size)`` of each plot along one direction, leaving every
        track the margins its axes need; and how much longer the page must be
        for that to work (0 if it does)."""
        gaps = [after[i] + gaps[i] + before[i + 1] for i in range(n - 1)]
        spacing = before[0] + after[-1] + sum(gaps)
        avail = max(total - spacing, MIN_PLOT * n)
        missing = SMALL_PLOT * n - (total - spacing) if total - spacing < MIN_PLOT * n else 0.0
        at, out = start + before[0], []
        for i in range(n):
            size = avail * ratios[i] / sum(ratios)
            out.append((at, size))
            at += size + (gaps[i] if i < n - 1 else 0.0)
        return out, missing

    def _arrange(
        self, canvas: Canvas, area: tuple[float, float, float, float]
    ) -> tuple[list[Any], list[Place], list[_OuterBar], tuple[float, float]]:
        """Measure every axes and place it in ``area`` (left, top, right,
        bottom), and the colorbars that are for several. Also tells how much wider
        and higher the page must be for the plots to fit (0 if they do)."""
        left, top, right, bottom = area
        views = self._views()
        hint = (
            max((right - left) / self.ncols - 50.0, MIN_PLOT),
            max((bottom - top) / self.nrows - 40.0, MIN_PLOT),
        )

        inner: dict[int, frozenset[str]] = {}

        # About how large each plot is, for deciding how many ticks it can have.
        sizes = [(hint[0] * cs, hint[1] * rs) for _, (_, _, rs, cs) in self._slots]

        def measure(ax: Any, size: tuple[float, float], room: _frame.Rooms) -> Any:
            if not isinstance(ax, Axes):
                return ax._measure(canvas, size, room)
            return _frame.measure(ax, canvas, views, *size, room, inner.get(id(ax), frozenset()))

        def tight(plan: Any, place: Place) -> bool:
            """Whether a label is longer than the room it has."""
            return any(n > place.room(along_y).limit + 0.01 for _, n, along_y in plan.labels)

        def actual_rect(ax: Any, place: Place) -> _legend.Rect:
            """Where the plot is, which an equal aspect can make much smaller."""
            if isinstance(ax, Axes):
                return _frame.plot_rect(ax, views[ax.xaxis], views[ax.yaxis], place.plot)
            return place.plot

        def actual(ax: Any, place: Place) -> tuple[float, float]:
            return actual_rect(ax, place)[2:]

        def spills(plan: Any, place: Place) -> bool:
            """Whether a tick label leaves the cell, which happens when the
            plot is much narrower than was expected when measuring."""
            x, _, w, _ = place.plot
            before, after = x - place.cell[0], place.cell[0] + place.cell[2] - x - w
            left, right = plan.overhang(w)
            return left > before + OUTER / 2 or right > after + OUTER / 2

        axes = self.axes
        shared = [
            (cb, [i for i, ax in enumerate(axes) if ax in (cb.beside or ())])
            for cb in self._outer_colorbars()
        ]

        def measure_shared(places: list[Place] | None) -> list[_OuterBar]:
            out = []
            for cb, members in shared:
                bar = _OuterBar(replace(cb, beside=None), members)
                if places is None:
                    _, rows, columns = self._spans(members)
                    size, room = (hint[0] * len(columns), hint[1] * len(rows)), _frame.ANY
                else:
                    place = bar.place(places, [actual_rect(axes[i], places[i]) for i in members])
                    size, room = place.plot[2:], (place.room(), place.room(True))
                bar.above = _frame.measure_colorbars(canvas, [bar.spec], bar.plan, size, room)
                out.append(bar)
            return out

        bars = measure_shared(None)
        plans = [measure(ax, size, _frame.ANY) for ax, size in zip(axes, sizes, strict=True)]
        inner = self._inner(plans)
        plans = [
            measure(ax, size, _frame.ANY) if id(ax) in inner else plan
            for ax, size, plan in zip(axes, sizes, plans, strict=True)
        ]
        places, more = self._place(area, plans, bars)
        if bars:  # whose length is known now
            bars = measure_shared(places)
            places, more = self._place(area, plans, bars)
        # Wrapping a label takes space from the plots, which can make another
        # one too long; this settles at once in practice.
        for _ in range(3):
            found = list(map(actual, axes, places))
            wrong = [
                spills(plan, place) or w < 0.9 * size[0] or h < 0.9 * size[1]
                for plan, place, (w, h), size in zip(plans, places, found, sizes, strict=True)
            ]
            if not any(wrong) and not any(map(tight, plans, places)):
                break
            sizes = [f if bad else s for f, s, bad in zip(found, sizes, wrong, strict=True)]
            plans = [
                measure(ax, size, (place.room(), place.room(True)))
                for ax, size, place in zip(axes, sizes, places, strict=True)
            ]
            bars = measure_shared(places)
            places, more = self._place(area, plans, bars)
        for bar in bars:
            rects = [actual_rect(axes[i], places[i]) for i in bar.members]
            bar.at = bar.place(places, rects)
            bar.outset += bar.clearance(plans, rects)
        cut = [
            plain(label)
            for plan, place in [
                *zip(plans, places, strict=True),
                *((bar.plan, bar.at) for bar in bars),
            ]
            for label, n, along_y in plan.labels
            if n > place.room(along_y).limit + 0.01
        ]
        if cut:
            _data.warn(
                f"the label {cut[0]!r} has a word that is longer than its plot"
                + (f" (and {len(cut) - 1} more labels)" if len(cut) > 1 else "")
                + "; shorten it, make its font smaller or make the figure larger"
            )
        return plans, places, bars, more

    def _spans(self, members: list[int]) -> tuple[tuple[int, int], range, range]:
        """The last row and column that some of the axes cover, and all they do."""
        spans = [self._slots[i][1] for i in members]
        rows = range(min(s[0] for s in spans), max(s[0] + s[2] for s in spans))
        columns = range(min(s[1] for s in spans), max(s[1] + s[3] for s in spans))
        return (rows[-1], columns[-1]), rows, columns

    def _inner(self, plans: list[Any]) -> dict[int, frozenset[str]]:
        """What each axes can leave to the one at the edge of the grid that
        shares its axis: tick labels and an axis label that read the same."""
        out: dict[int, frozenset[str]] = {}
        if self._inner_labels:
            return out
        slots = {id(ax): (span, plan) for (ax, span), plan in zip(self._slots, plans, strict=True)}
        for k, which in enumerate("xy"):
            band = ("bottom", "left")[k]
            groups: dict[Any, list[Axes]] = {}
            for ax in self.axes:
                if isinstance(ax, Axes):
                    groups.setdefault((ax.xaxis, ax.yaxis)[k], []).append(ax)
            for group in groups.values():
                # Axes covering the same columns (for y: rows) form a stack;
                # the bottom one (for y: the leftmost) keeps its labels.
                stacks: dict[tuple[int, int], list[Axes]] = {}
                for ax in group:
                    span, _ = slots[id(ax)]
                    stacks.setdefault((span[1 - k], span[3 - k]), []).append(ax)
                for stack in stacks.values():
                    outer = max(stack, key=lambda ax: slots[id(ax)][0][k] * (1, -1)[k])
                    if not outer._frame_on:
                        continue
                    plan = slots[id(outer)][1]
                    shown = getattr(plan, band)
                    for ax in stack:
                        own = getattr(slots[id(ax)][1], band)
                        if ax is outer or own.ticks not in (shown.ticks, shown.ticks.bare()):
                            continue
                        same = {f"{which} ticks"}
                        if own.label == shown.label:
                            same.add(f"{which} label")
                        out[id(ax)] = out.get(id(ax), frozenset()) | same
        return out

    def _gaps(self, plans: list[Any], axis: int) -> list[float]:
        """The space between neighboring rows (0) or columns (1) of plots,
        less where no axes has tick labels in between."""
        n, wide = ((self.nrows, HSPACE), (self.ncols, WSPACE))[axis]
        bare: dict[int, bool] = {}  # per track: every axes leaves its labels to another
        for (_, span), plan in zip(self._slots, plans, strict=True):
            track = span[0] + span[2] - 1 if axis == 0 else span[1]
            hidden = isinstance(plan, _frame.Plan) and f"{'xy'[axis]} ticks" in plan.inner
            bare[track] = bare.get(track, True) and hidden
        return [TIGHT if bare.get(i + axis) else wide for i in range(n - 1)]

    def _place(
        self, area: tuple[float, float, float, float], plans: list[Any], bars: list[_OuterBar]
    ) -> tuple[list[Place], tuple[float, float]]:
        """Where each axes goes, given the margins it needs, and those of the
        colorbars for several axes."""
        left, top, right, bottom = area

        def edges(side: str, axis: int, at_start: bool) -> list[float]:
            """The largest margin on one side of the axes, for every track."""
            out = [0.0] * (self.nrows, self.ncols)[axis]
            for (_, span), plan in zip(self._slots, plans, strict=True):
                track = span[axis] if at_start else span[axis] + span[2 + axis] - 1
                out[track] = max(out[track], getattr(plan.margins, side))
            return out

        lefts, rights = edges("left", 1, True), edges("right", 1, False)
        tops, bottoms = edges("top", 0, True), edges("bottom", 0, False)
        beside: dict[tuple[int, int], list[Any]] = {}  # titles that share a baseline
        for (_, (r, _, rs, _)), plan in zip(self._slots, plans, strict=True):
            if plan.title is not None:
                beside.setdefault((r, rs), []).append(plan)
        for (r, _), row in beside.items():
            tops[r] = max(tops[r], max(p.above for p in row) + max(p.title_h for p in row))
        own = lefts[:], rights[:], tops[:], bottoms[:]
        for k, bar in enumerate(bars):
            (row, column), rows_, columns = self._spans(bar.members)
            m, axis = bar.plan.margins, int(bar.vertical)
            last, side, along = (
                (column, "right", rows_) if bar.vertical else (row, "bottom", columns)
            )
            # Those that are there already, next to some of the same axes.
            bar.outset = 0.0
            for other in bars[:k]:
                ends, *across = self._spans(other.members)
                same_side = other.vertical == bar.vertical and ends[axis] == last
                if same_side and set(along) & set(across[1 - axis]):
                    bar.outset = max(bar.outset, other.outset + other.thick)
            at_edge = [
                getattr(plans[i].margins, side)
                for i in bar.members
                if sum(self._slots[i][1][axis::2]) - 1 == last
            ]
            tracks = rights if bar.vertical else bottoms
            tracks[last] = max(tracks[last], max(at_edge) + bar.outset + bar.thick)
            tops[rows_[0]] = max(tops[rows_[0]], bar.above)
            if not bar.vertical:
                lefts[columns[0]] = max(lefts[columns[0]], m.left)
                rights[columns[-1]] = max(rights[columns[-1]], m.right)
        cols, more_w = self._tracks(
            left, right - left, self.ncols, self.width_ratios, lefts, rights, self._gaps(plans, 1)
        )
        rows, more_h = self._tracks(
            top, bottom - top, self.nrows, self.height_ratios, tops, bottoms, self._gaps(plans, 0)
        )
        places = []
        for _, (r, c, rs, cs) in self._slots:
            c1, r1 = c + cs - 1, r + rs - 1
            x0, x1 = cols[c][0], sum(cols[c1])
            y0, y1 = rows[r][0], sum(rows[r1])
            cx, cy = x0 - own[0][c], y0 - own[2][r]
            cell = (cx, cy, x1 + own[1][c1] - cx, y1 + own[3][r1] - cy)
            places.append(Place((x0, y0, x1 - x0, y1 - y0), cell))
        # Titles beside each other take the baseline of the highest.
        highest: dict[tuple[int, int], float] = {}
        spans = [(r, rs) for _, (r, _, rs, _) in self._slots]
        for ax, row, plan, place in zip(self.axes, spans, plans, places, strict=True):
            if plan.title is not None:
                y = _frame.title_bottom(ax, plan, place.plot)
                highest[row] = min(y, highest.get(row, y))
        for row, place in zip(spans, places, strict=True):
            place.title_bottom = highest.get(row)
        return places, (more_w, more_h)

    def _fit_legend(
        self, canvas: Canvas, items: list[_legend.Entry], room: tuple[float, float]
    ) -> _legend.Box:
        """Measure the figure legend, choosing how many columns it has unless
        that was given: below the plots the most that fit across the page (up to
        4), beside them the fewest that fit down it."""
        assert self._legend is not None
        beside = self._legend_loc == "right"
        if self._legend_ncols is not None:
            counts = [self._legend_ncols]
        elif beside:
            counts = list(range(1, len(items) + 1))
        else:
            counts = list(range(min(4, len(items)), 0, -1))
        box = None
        for n in counts:
            trial = _legend.measure(canvas, items, replace(self._legend, ncols=n))
            if box is not None and beside and trial.width > room[0]:
                break  # more columns only trade one edge of the page for another
            box = trial
            if box.width <= room[0] and box.height <= room[1]:
                break
        assert box is not None
        if box.width > room[0] or box.height > room[1]:
            _data.warn(
                f"the figure legend ({box.width:.0f} x {box.height:.0f} pt) does not fit on this "
                f"{self.size[0]:.0f} x {self.size[1]:.0f} pt page; shorten its labels, give it a "
                "smaller fontsize= or make the figure larger"
            )
        return box

    def _render(self, transparent: bool = False) -> Canvas:
        w, h = self.size
        th = self.theme
        canvas = Canvas(w, h, th, self._warned)
        if th.figure_facecolor is not None and not transparent:
            canvas.rects([0.0], [0.0], [w], [h], fill=th.figure_facecolor)
        top, bottom, left, right = OUTER, h - OUTER, OUTER, w - OUTER

        suptitle: Label | None = None
        if self._suptitle:
            suptitle = canvas.wrap(
                self._suptitle, w - 2 * OUTER, th.suptitle_size, th.suptitle_weight
            )
            top += canvas.measure(suptitle, th.suptitle_size, th.suptitle_weight).height
            top += SUPTITLE_GAP

        legend_box = None
        if self._legend is not None:
            seen: set[str] = set()
            items = []
            for ax in self.axes:
                for label, key in _legend.entries(ax._drawn(insets=True)):
                    if plain(label) not in seen:
                        seen.add(plain(label))
                        items.append((label, key))
            if items:
                legend_box = self._fit_legend(canvas, items, (right - left, bottom - top))
                if self._legend_loc == "right":
                    right -= legend_box.width + LEGEND_GAP
                else:
                    bottom -= legend_box.height + LEGEND_GAP

        plans, places, bars, more = self._arrange(canvas, (left, top, right, bottom))
        if any(more):
            _data.warn(
                f"the plots do not fit on this {w:.0f} x {h:.0f} pt page, so some run off it; "
                f"with these labels, figsize needs at least "
                f"({math.ceil(w + more[0])}, {math.ceil(h + more[1])}) points"
            )
        for (ax, _), plan, place in zip(self._slots, plans, places, strict=True):
            with canvas.group(name="axes"):
                if isinstance(ax, Axes):
                    _frame.draw(ax, canvas, plan, place)
                else:
                    ax._draw(canvas, plan, place)

        for bar in bars:
            ((cb, band, _),) = bar.plan.colorbars
            _frame.draw_colorbar(canvas, cb, band, bar.at.plot, bar.outset, bar.at)
        if suptitle is not None:
            size, weight = th.suptitle_size, th.suptitle_weight
            with canvas.group(name="suptitle"):
                canvas.text(w / 2, OUTER, suptitle, size, weight=weight, ha="center", va="top")
        if legend_box is not None:
            plots = [place.plot for place in places]
            grid_left, grid_right = min(x for x, *_ in plots), max(x + pw for x, _, pw, _ in plots)
            grid_top, grid_bottom = (
                min(y for _, y, *_ in plots),
                max(y + ph for _, y, _, ph in plots),
            )
            if self._legend_loc == "right":
                lx = w - OUTER - legend_box.width
                ly = (grid_top + grid_bottom - legend_box.height) / 2
            else:
                middle = (grid_left + grid_right) / 2  # of the plots, if there is room
                lx = _frame.within(middle, legend_box.width, (OUTER, w - OUTER))
                lx -= legend_box.width / 2
                ly = h - OUTER - legend_box.height
            _legend.draw(canvas, legend_box, lx, ly)
        return canvas

    # -- output ----------------------------------------------------------------------

    def _description(self) -> tuple[str | None, str | None]:
        """``(title, alt text)`` from the figure's labels, as far as it has any."""
        parts = [plain(self._suptitle)] if self._suptitle else []
        for ax in self.axes:
            if ax.title:
                parts.append(plain(ax.title))
            xl, yl = (ax.get_xlabel(), ax.get_ylabel()) if isinstance(ax, Axes) else (None, None)
            if xl and yl:
                parts.append(f"{plain(yl)} versus {plain(xl)}")
        return parts[0] if parts else None, "; ".join(parts) or None

    def to_bytes(
        self,
        format: Format = "png",
        *,
        dpi: float | None = None,
        transparent: bool = False,
        tagged: bool = False,
        title: str | None = None,
        alt: str | None = None,
    ) -> bytes:
        """The figure as a file's bytes. See `save`.

        ``format`` is ``"png"``, ``"pdf"``, ``"svg"``, ``"tiff"`` or ``"html"``. ``dpi``, ``transparent``,
        ``tagged``, ``title`` and ``alt`` are those of `save`.
        """
        dpi = _check.positive("dpi", self.theme.dpi if dpi is None else dpi)
        _check.choice("format", format, get_args(Format))
        if format == "html":
            return self._html(title, alt, transparent, dpi).encode()
        if any(not isinstance(ax, AxesBase) for ax in self.axes):
            raise TypeError("unexpected axes type")
        scene = self._render(transparent).scene
        if format == "png":
            return scene.to_png(dpi=dpi, transparent=transparent, title=title, alt=alt)
        if format == "tiff":
            return scene.to_tiff(dpi=dpi, transparent=transparent, title=title, alt=alt)
        if format == "pdf":
            auto_title, auto_alt = self._description()
            if tagged or alt:  # accessible files need both
                title, alt = title or auto_title or "Figure", alt or auto_alt or "Figure"
            return scene.to_pdf(dpi=dpi, title=title or auto_title, alt=alt)
        return scene.to_svg(dpi=dpi, title=title, alt=alt).encode()

    def save(
        self,
        path: str | os.PathLike[str] | IO[bytes],
        *,
        format: Format | None = None,
        dpi: float | None = None,
        transparent: bool = False,
        tagged: bool = False,
        title: str | None = None,
        alt: str | None = None,
    ) -> None:
        """Save to ``path``; the extension picks the format, unless ``format`` does, as
        it has to if ``path`` is an open file or a buffer.

        * ``.pdf``: vector, with real (selectable, editable) embedded text.
        * ``.svg``: vector, with real text and embedded fonts.
        * ``.png``: raster at ``dpi``.
        * ``.tif`` or ``.tiff``: the same, compressed without loss, for journals that ask
          for it.
        * ``.html``: a self-contained page; interactive for 3D figures.

        ``dpi`` also sets the resolution of images embedded in vector output.
        ``transparent`` drops the page background.

        ``title`` and ``alt``, a description for readers who cannot see the
        figure, are stored in every format. In a PDF, ``alt`` or ``tagged=True``
        makes the file accessible to screen readers; ``tagged=True`` alone
        describes the figure by its labels.
        """
        stream = None if isinstance(path, (str, os.PathLike)) else path
        if format is None:
            if stream is not None:
                raise ValueError("save() to an open file needs format=, such as format='pdf'")
            ext = os.path.splitext(os.fspath(path))[1].lower().lstrip(".")  # type: ignore[arg-type]
            known: Any = {"htm": "html", "tif": "tiff"}.get(ext, ext)
            if known not in get_args(Format):
                raise ValueError(
                    f"cannot tell the format of {os.fspath(path)!r}; "  # type: ignore[arg-type]
                    "use .pdf, .svg, .png, .tiff or .html"
                )
            format = known
        elif stream is not None and not hasattr(stream, "write"):
            raise TypeError(f"save() takes a path or an open file, got {type(path).__name__}")
        assert format is not None
        data = self.to_bytes(
            format, dpi=dpi, transparent=transparent, tagged=tagged, title=title, alt=alt
        )
        if stream is not None:
            stream.write(data)
            return
        with open(path, "wb") as f:  # type: ignore[arg-type]
            f.write(data)

    def _html(self, title: str | None, alt: str | None, transparent: bool, dpi: float) -> str:
        auto_title, auto_alt = self._description()
        title, alt = title or auto_title or "Figure", alt or auto_alt or "Figure"
        if any(getattr(ax, "is_3d", False) for ax in self.axes):
            from ._html3d import interactive_html

            return interactive_html(self, title, alt)
        svg = self._render(transparent).scene.to_svg(dpi=dpi)
        if svg.startswith("<?xml"):
            svg = svg[svg.index("?>") + 2 :].lstrip()
        svg = svg.replace("<svg ", f'<svg role="img" aria-label="{html.escape(alt)}" ', 1)
        face = self.theme.figure_facecolor
        page, sheet = ("#f5f5f5", "#fff") if face is None else (to_hex(face), to_hex(face))
        shadow = "box-shadow:0 1px 6px rgba(0,0,0,.15);" if face is None else ""
        return (
            textwrap.dedent(f"""\
            <!DOCTYPE html>
            <html lang="en">
            <head>
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <title>{html.escape(title)}</title>
            <style>
            html,body{{margin:0;height:100%}}
            body{{display:flex;align-items:center;justify-content:center;background:{page}}}
            svg{{max-width:100%;height:auto;background:{sheet};{shadow}}}
            </style>
            </head>
            <body>
            """)
            + svg
            + "\n</body>\n</html>\n"
        )

    def _repr_png_(self) -> tuple[bytes, dict[str, int]]:
        """For notebooks: sharp, and shown at the size it has in print."""
        width, height = (round(v * 96 / 72) for v in self.size)
        return self.to_bytes("png", dpi=INLINE_DPI), {"width": width, "height": height}

    def __repr__(self) -> str:
        w, h = self.size
        return f"<Figure {w:g}x{h:g} pt, {len(self._slots)} axes>"


@dataclass
class _OuterBar:
    """A colorbar beside several axes."""

    spec: ColorbarSpec
    #: Which of the figure's axes it is for.
    members: list[int]
    plan: _frame.Layout = field(default_factory=_frame.Layout)
    #: The height of what it has above it.
    above: float = 0.0
    #: How far from the plots it starts.
    outset: float = 0.0
    #: Where the plots are, taken together.
    at: Place = field(default_factory=lambda: Place((0.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0)))

    @property
    def vertical(self) -> bool:
        return self.spec.orientation == "vertical"

    @property
    def thick(self) -> float:
        m = self.plan.margins
        return m.right if self.vertical else m.bottom

    def place(self, places: list[Place], rects: list[_legend.Rect]) -> Place:
        return Place(_around(rects), _around([places[i].cell for i in self.members]))

    def clearance(self, plans: list[Any], rects: list[_legend.Rect]) -> float:
        """How far the axes reach beyond the last plot, with their labels."""
        axis, side = (0, "right") if self.vertical else (1, "bottom")
        x, y, w, h = _around(rects)
        end = (x + w, y + h)[axis]
        reach = [
            r[axis] + r[axis + 2] + getattr(plans[i].margins, side)
            for i, r in zip(self.members, rects, strict=True)
        ]
        return max(0.0, max(reach) - end)


def _around(rects: list[_legend.Rect]) -> _legend.Rect:
    """The smallest rectangle that holds all of ``rects``."""
    x, y = min(r[0] for r in rects), min(r[1] for r in rects)
    return x, y, max(r[0] + r[2] for r in rects) - x, max(r[1] + r[3] for r in rects) - y


def _size(fontsize: float | None) -> float | None:
    return None if fontsize is None else _check.positive("fontsize", fontsize)


def _share(name: str, value: Share) -> bool | Literal["row", "col"]:
    _check.choice(name, value, (True, False, "all", "row", "col", "none"))
    return {"all": True, "none": False}.get(value, value)  # type: ignore[call-overload,return-value]


def _ratios(ratios: _data.Floats | None, n: int, name: str) -> list[float]:
    if ratios is None:
        return [1.0] * n
    out = [float(r) for r in ratios]
    if len(out) != n or not all(r > 0 for r in out):
        raise ValueError(f"{name} needs {n} positive values, got {list(ratios)!r}")
    return out


# -- constructors --------------------------------------------------------------------


@_hints.explain
def figure(
    figsize: Size | None = None,
    *,
    nrows: int = 1,
    ncols: int = 1,
    units: Units = "pt",
    theme: Theme | str | None = None,
    width_ratios: _data.Floats | None = None,
    height_ratios: _data.Floats | None = None,
    sharex: Share = False,
    sharey: Share = False,
) -> Figure:
    """An empty figure with a grid to place axes on with `Figure.add_axes`.

    ``figsize=(width, height)`` is in ``units``: ``"pt"``, ``"in"``, ``"cm"`` or ``"mm"``.
    The grid has ``nrows`` by ``ncols`` cells. ``theme``, ``width_ratios``,
    ``height_ratios``, ``sharex`` and ``sharey`` are those of `subplots`.
    """
    return Figure(
        figsize,
        units=units,
        theme=theme,
        nrows=nrows,
        ncols=ncols,
        width_ratios=width_ratios,
        height_ratios=height_ratios,
        sharex=sharex,
        sharey=sharey,
    )


class _Options(TypedDict, total=False):
    """The options of `subplots` that do not change what it returns."""

    figsize: Size | None
    units: Units
    theme: Theme | str | None
    sharex: Share
    sharey: Share
    width_ratios: _data.Floats | None
    height_ratios: _data.Floats | None


@overload
def subplots(
    nrows: Literal[1] = 1,
    ncols: Literal[1] = 1,
    *,
    projection: None = None,
    **options: Unpack[_Options],
) -> tuple[Figure, Axes]: ...
@overload
def subplots(
    nrows: Literal[1] = 1, ncols: int = 1, *, projection: None = None, **options: Unpack[_Options]
) -> tuple[Figure, list[Axes]]: ...
@overload
def subplots(
    nrows: int = 1, ncols: Literal[1] = 1, *, projection: None = None, **options: Unpack[_Options]
) -> tuple[Figure, list[Axes]]: ...
@overload
def subplots(
    nrows: int = 1, ncols: int = 1, *, projection: None = None, **options: Unpack[_Options]
) -> tuple[Figure, list[list[Axes]]]: ...
@overload
def subplots(
    nrows: Literal[1] = 1,
    ncols: Literal[1] = 1,
    *,
    projection: Literal["3d"],
    **options: Unpack[_Options],
) -> tuple[Figure, Axes3D]: ...
@overload
def subplots(
    nrows: Literal[1] = 1, ncols: int = 1, *, projection: Literal["3d"], **options: Unpack[_Options]
) -> tuple[Figure, list[Axes3D]]: ...
@overload
def subplots(
    nrows: int = 1, ncols: Literal[1] = 1, *, projection: Literal["3d"], **options: Unpack[_Options]
) -> tuple[Figure, list[Axes3D]]: ...
@overload
def subplots(
    nrows: int = 1, ncols: int = 1, *, projection: Literal["3d"], **options: Unpack[_Options]
) -> tuple[Figure, list[list[Axes3D]]]: ...
@overload
def subplots(
    nrows: Literal[1] = 1,
    ncols: Literal[1] = 1,
    *,
    projection: Literal["polar"],
    **options: Unpack[_Options],
) -> tuple[Figure, PolarAxes]: ...
@overload
def subplots(
    nrows: Literal[1] = 1,
    ncols: int = 1,
    *,
    projection: Literal["polar"],
    **options: Unpack[_Options],
) -> tuple[Figure, list[PolarAxes]]: ...
@overload
def subplots(
    nrows: int = 1,
    ncols: Literal[1] = 1,
    *,
    projection: Literal["polar"],
    **options: Unpack[_Options],
) -> tuple[Figure, list[PolarAxes]]: ...
@overload
def subplots(
    nrows: int = 1, ncols: int = 1, *, projection: Literal["polar"], **options: Unpack[_Options]
) -> tuple[Figure, list[list[PolarAxes]]]: ...


@_hints.explain
def subplots(
    nrows: int = 1,
    ncols: int = 1,
    *,
    figsize: Size | None = None,
    units: Units = "pt",
    theme: Theme | str | None = None,
    projection: Projection = None,
    sharex: Share = False,
    sharey: Share = False,
    width_ratios: _data.Floats | None = None,
    height_ratios: _data.Floats | None = None,
) -> tuple[Figure, Any]:
    """A figure with an ``nrows`` x ``ncols`` grid of axes.

    Returns ``(fig, ax)`` for one axes, ``(fig, [ax, ...])`` for a single row
    or column, and ``(fig, [[ax, ...], ...])`` otherwise. ``sharex``/``sharey``
    (``True``, ``"row"`` or ``"col"``) give the axes one x or y axis: its limits,
    scale, direction and ticks can be set on any of them, and it covers the data of
    all. Its labels are then only shown at the edge of the grid (see ``inner_labels``
    in `Figure.set`).
    ``width_ratios``/``height_ratios`` size the plots relative to each other.

    ``figsize=(width, height)`` is in ``units``: ``"pt"``, ``"in"``, ``"cm"`` or ``"mm"``.
    ``theme`` is a `Theme` or the name of one, and ``projection`` ``"polar"`` or
    ``"3d"`` for every axes.
    """
    fig = Figure(
        figsize,
        units=units,
        theme=theme,
        nrows=nrows,
        ncols=ncols,
        width_ratios=width_ratios,
        height_ratios=height_ratios,
        sharex=sharex,
        sharey=sharey,
    )
    grid = [[fig.add_axes(r, c, projection=projection) for c in range(ncols)] for r in range(nrows)]  # type: ignore[call-overload]
    if nrows == 1 and ncols == 1:
        return fig, grid[0][0]
    if nrows == 1 or ncols == 1:
        return fig, [ax for row in grid for ax in row]
    return fig, grid


@overload
def subplot_mosaic(
    layout: str | Sequence[Sequence[str]],
    *,
    figsize: Size | None = ...,
    units: Units = ...,
    theme: Theme | str | None = ...,
    sharex: Share = ...,
    sharey: Share = ...,
    width_ratios: _data.Floats | None = ...,
    height_ratios: _data.Floats | None = ...,
    projection: None = None,
) -> tuple[Figure, dict[str, Axes]]: ...
@overload
def subplot_mosaic(
    layout: str | Sequence[Sequence[str]],
    *,
    figsize: Size | None = ...,
    units: Units = ...,
    theme: Theme | str | None = ...,
    sharex: Share = ...,
    sharey: Share = ...,
    width_ratios: _data.Floats | None = ...,
    height_ratios: _data.Floats | None = ...,
    projection: dict[str, Projection],
) -> tuple[Figure, dict[str, Any]]: ...


@_hints.explain
def subplot_mosaic(
    layout: str | Sequence[Sequence[str]],
    *,
    figsize: Size | None = None,
    units: Units = "pt",
    theme: Theme | str | None = None,
    sharex: Share = False,
    sharey: Share = False,
    width_ratios: _data.Floats | None = None,
    height_ratios: _data.Floats | None = None,
    projection: dict[str, Projection] | None = None,
) -> tuple[Figure, dict[str, Any]]:
    """Axes laid out by name. Each letter names an axes; repeat it to span
    cells, and use ``.`` for an empty cell. Rows are lines or ``;``-separated::

        fig, axd = pp.subplot_mosaic('''
            AAB
            CDB
        ''')
        axd["A"].line(t, v)

    ``layout`` may also be a list of rows of names. ``projection={"A": "polar"}``
    sets it by name. ``figsize``, ``units``, ``theme``, ``sharex``, ``sharey``,
    ``width_ratios`` and ``height_ratios`` are those of `subplots`; a ``"row"`` or
    ``"col"`` is the one an axes starts in.
    """
    if isinstance(layout, str):
        text = textwrap.dedent(layout).strip()
        rows = [
            list(r.strip())
            for r in (text.split(";") if ";" in text else text.splitlines())
            if r.strip()
        ]
    else:
        rows = [list(r) for r in layout]
    if not rows or len({len(r) for r in rows}) != 1:
        raise ValueError("every row of a mosaic must have the same number of cells")
    boxes: dict[str, list[int]] = {}
    for r, row in enumerate(rows):
        for c, name in enumerate(row):
            if name in (".", " "):
                continue
            b = boxes.setdefault(name, [r, c, r, c])
            b[0], b[1], b[2], b[3] = min(b[0], r), min(b[1], c), max(b[2], r), max(b[3], c)
    for name, (r0, c0, r1, c1) in boxes.items():
        if any(rows[r][c] != name for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)):
            raise ValueError(f"mosaic cells for {name!r} must form a rectangle")
    fig = Figure(
        figsize,
        units=units,
        theme=theme,
        nrows=len(rows),
        ncols=len(rows[0]),
        width_ratios=width_ratios,
        height_ratios=height_ratios,
        sharex=sharex,
        sharey=sharey,
    )
    proj = projection or {}
    axd = {
        name: fig.add_axes(r0, c0, r1 - r0 + 1, c1 - c0 + 1, projection=proj.get(name))  # type: ignore[call-overload]
        for name, (r0, c0, r1, c1) in boxes.items()
    }
    return fig, axd
