"""The 2D ``Axes``: a coordinate system holding marks.

Every plotting method returns the artist it adds. Styling of the axes itself
goes through one method, ``set``::

    ax.line(t, v, label="voltage")
    ax.set(xlabel="time (s)", ylabel="V", xlim=(0, 10), yscale="log")
    ax.legend()
"""

from __future__ import annotations

import builtins
import itertools
import math
from array import array
from collections.abc import Callable, Mapping, Sequence, Sized
from dataclasses import dataclass
from itertools import pairwise
from numbers import Integral
from typing import TYPE_CHECKING, Any, Literal, TypedDict, Unpack

from . import _check, _core, _frame, _hints
from . import _data as data
from . import colormaps as _colormaps
from . import norms as _norms
from . import scales as _scales
from . import ticker as _ticker
from ._axis import Axis, Range, Side, Ticks
from ._canvas import HAlign, Style, VAlign, Weight
from ._frame import ColorbarSpec
from ._legend import LegendSpec
from .artists import (
    Annotation,
    Arrows,
    Artist,
    AxLine,
    Band,
    BoxPlot,
    Bracket,
    ContourSet,
    ErrorBars,
    FilledContours,
    Group,
    Hexagons,
    Histogram,
    Image,
    Key,
    Line,
    Mesh,
    Polygons,
    Rects,
    RefLine,
    RGBImage,
    ScaleBar,
    Scatter,
    Segments,
    SpanBand,
    Swarm,
    Text,
    View,
    WedgeLabel,
    stars,
)
from .colors import RGBA, ColorLike, is_one_color, with_alpha
from .secondary import SecondaryAxis
from .text import Label, as_label, plain
from .theme import Theme
from .theme import default as DEFAULT

if TYPE_CHECKING:
    from .figure import Figure

Color = ColorLike | None
#: One color, or a list with one for each bar, row, level, ...
Colors = Color | Sequence[ColorLike] | data.ArrayLike
#: One size, or a list with one for each marker.
Sizes = float | Sequence[float] | data.ArrayLike | None
Cmap = str | _colormaps.Colormap
NormLike = _norms.Norm | str | None

Limits = (
    tuple[data.Coord | None, data.Coord | None] | list[data.Coord | None] | data.ArrayLike | None
)
Breaks = tuple[data.Coord, data.Coord] | Sequence[tuple[data.Coord, data.Coord]] | None
Point = tuple[data.Coord, data.Coord] | list[data.Coord] | data.ArrayLike
ScaleLike = _scales.Scale | Literal["linear", "log", "symlog", "logit", "date"]
LegendLoc = Literal[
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
    "outside right",
    "outside bottom",
]
Corner = Literal["lower right", "lower left", "upper right", "upper left"]

_UNSET: Any = object()
_NO_BROKEN_TWINS = "an axes with a broken axis can't have twin axes"


class LineOptions(TypedDict, total=False):
    """The options `Axes.step` shares with `Axes.line`."""

    c: Any
    color: Color
    linewidth: float | None
    linestyle: str
    marker: str | None
    markersize: float | None
    cmap: Cmap | None
    norm: NormLike
    vmin: float | None
    vmax: float | None
    alpha: float
    simplify: bool
    label: Label | None
    zorder: float


class ShapeOptions(TypedDict, total=False):
    """The options rectangles, ellipses and circles share with `Axes.polygon`."""

    color: Color
    edgecolor: Color
    edgewidth: float | None
    linestyle: str
    hatch: str | None
    alpha: float
    label: Label | None
    zorder: float


@_hints.explained
class AxesBase(_hints.Strict):
    """What every kind of axes shares: a theme, a color cycle and marks."""

    _ATTRIBUTES = frozenset({"theme", "figure", "title"})

    #: Axes that share this one's frame, and axes inside it (see `Axes`).
    _twins: Any = ()
    _insets: Any = ()

    def __init__(self, theme: Theme, figure: Figure | None = None) -> None:
        self.theme = theme
        self.figure = figure
        self.title: Label | None = None
        self._title_loc: Literal["left", "center", "right"] = "center"
        self._letter: Label | None = None
        self._artists: list[Artist] = []
        self._legend: LegendSpec | None = None
        #: The axes this one is a twin of, if any.
        self._host: Any = None
        self._colorbars: list[ColorbarSpec] = []
        #: Whether the axes around this inset shows which part of it this is.
        self._zoom = False
        self._cycle = [0]  # colors used so far; twin axes share the counter
        self._taken: list[int] = []  # those used here
        self._turns = {"line": 0, "marker": 0, "band": 0}

    def _color(self, color: Any, alpha: float = 1.0, kind: str = "line") -> RGBA:
        """``color`` resolved against the theme, or the next palette color for
        this ``kind`` of mark: a line, a marker, a band or an area."""
        if color is None:
            palette = self.theme.palette
            c = palette[self._turn(kind) % len(palette)]
        else:
            c = self.theme.color(color)
        return with_alpha(c, alpha)

    def _turn(self, kind: str) -> int:
        """Lines, markers and bands each go through the palette from its start,
        so that a line and its band match. A solid area (a bar, a box) takes a
        color of its own: anything drawn on it in the same one would vanish."""
        taken, turns = self._taken, self._turns
        i = turns.get(kind, len(taken))
        if i == len(taken):
            taken.append(self._cycle[0])
            self._cycle[0] += 1
        if kind in turns:
            turns[kind] = i + 1
        else:
            self._turns = dict.fromkeys(turns, i + 1)
        return taken[i]

    def _width(self, given: float | None, usual: float) -> float:
        """A line width: as given, or ``usual`` for the default theme, wider
        and narrower with the theme's ``line_width``."""
        return usual * (self.theme.line_width / DEFAULT.line_width) if given is None else given

    def _msize(self, given: float | None, usual: float) -> float:
        """Likewise for the size of a marker."""
        return usual * (self.theme.marker_size / DEFAULT.marker_size) if given is None else given

    def _cmap(self, given: Cmap | None) -> _colormaps.Colormap:
        return _colormaps.get(self.theme.cmap if given is None else given)

    def _ink(self, color: Color, alpha: float) -> RGBA | None:
        """A text color; ``None`` leaves it to the theme."""
        if color is None and alpha >= 1.0:
            return None
        return self._color(self.theme.text_color if color is None else color, alpha)

    def _each(self, name: str, color: Any, n: int, items: str, alpha: float) -> list[RGBA] | None:
        """The colors of ``n`` items if ``color`` is a list with one for each,
        ``None`` if it is one color for all."""
        if color is None or is_one_color(color):
            return None
        colors = list(data.unwrap(color))
        if len(colors) != n:
            raise ValueError(f"{name}() got {len(colors)} colors for {n} {items}")
        return [self._color(c, alpha) for c in colors]

    def _fills(self, name: str, color: Any, n: int, alpha: float) -> tuple[RGBA, bytes | None]:
        """The color of the bars (for the legend, that of the first) and, if
        they differ, the RGBA bytes of each."""
        each = self._each(name, color, n, "bars", alpha)
        if each is None:
            return self._color(color, alpha, "area"), None
        return each[0] if each else (0, 0, 0, 255), b"".join(map(bytes, each))

    def _shades(
        self,
        name: str,
        n: int,
        c: Any,
        color: Any,
        mapping: tuple[Cmap | None, NormLike, float | None, float | None],
        alpha: float,
        kind: str = "marker",
    ) -> dict[str, Any]:
        """How ``n`` points are colored, as attributes of their mark: by their values
        ``c``, or with a ``color``, of which markers may have one each."""
        if c is None:
            each = self._each(name, color, n, "points", alpha) if kind == "marker" else None
            if each:
                return {"color": each[0], "fills": b"".join(map(bytes, each))}
            return {"color": self._color(None if each == [] else color, alpha, kind)}
        values = data.column(c, f"{name}(): c")
        data.same_length(name, x=range(n), c=values)
        cmap, norm, vmin, vmax = mapping
        cm = self._cmap(cmap)
        return {
            "color": with_alpha(cm(0.5), alpha)
            if color is None
            else self._color(color, alpha, kind),
            "values": values,
            "cmap": cm,
            "norm": _norms.get(norm, vmin, vmax).autoscale(values),
        }

    def _add(self, artist: Any, label: Any = None, zorder: float = 0.0, alpha: float = 1.0) -> Any:
        """Put a mark on the axes, after checking its options. ``alpha`` is
        already in its colors."""
        label = None if label is None else as_label(label)
        vars(artist).update(label=label, zorder=zorder, alpha=alpha)
        artist._place(self)
        self._artists.append(artist)
        return artist

    def _drop(self, marks: builtins.set[Artist]) -> None:
        self._artists = [a for a in self._artists if a not in marks]
        self._drop_colorbars(marks)

    def _drop_colorbars(self, marks: builtins.set[Artist]) -> None:
        host = self._host or self
        host._colorbars = [cb for cb in host._colorbars if cb.mappable not in marks]

    @property
    def artists(self) -> tuple[Artist, ...]:
        """The marks in this axes, in the order they were added. To take one
        off, call its ``remove()``."""
        return tuple(self._artists)

    def legend(
        self,
        loc: LegendLoc = "best",
        *,
        ncols: int = 1,
        title: Label | None = None,
        frameon: bool = True,
        fontsize: float | None = None,
    ) -> None:
        """Show a legend for every mark that has a ``label``.

        ``loc`` is ``"best"`` (the corner covering the least data) or a spot
        such as ``"upper left"`` or ``"lower center"``; ``"outside right"`` and
        ``"outside bottom"`` give it room of its own beside or below the plot. The
        legend of an axes with twins lists the marks of all of them.

        ``ncols`` is the number of columns, ``title`` a heading, ``fontsize`` in
        points; ``frameon=False`` drops the box.
        """
        host = self._host or self
        if not any(a.label for a in host._drawn()):
            data.warn("legend(): no mark has a label yet; pass label= when plotting")
        size = None if fontsize is None else _check.positive("fontsize", fontsize)
        host._legend = LegendSpec(loc, _check.count("ncols", ncols), title, frameon, size)

    def _drawn(self, insets: bool = False) -> list[Artist]:
        """The marks here and on twins, and those in insets if asked for."""
        marks = [*self._artists, *(a for twin, _ in self._twins for a in twin._artists)]
        if insets:
            marks += [a for inset, _ in self._insets for a in inset._drawn(True)]
        return marks

    def _holder(self, artist: Any) -> AxesBase | None:
        """The axes whose frame ``artist`` is drawn in: this one or an inset."""
        if artist in self._drawn():
            return self
        return next(filter(None, (inset._holder(artist) for inset, _ in self._insets)), None)

    def _set_title(
        self, title: Label | None, loc: Literal["left", "center", "right"] | None, letter: Any
    ) -> None:
        if title is not None:
            self.title = as_label(title)
        if loc is not None:
            self._title_loc = _check.choice("title_loc", loc, ("left", "center", "right"))
        if letter is not None:
            self._letter = as_label(letter)

    def get_title(self) -> Label | None:
        """The title, or None."""
        return self.title

    def __repr__(self) -> str:
        title = f" {self.title!r}" if self.title else ""
        n = len(self._artists)
        return f"<{type(self).__name__}{title} with {n} mark{'s' * (n != 1)}>"


@_hints.explained
class Axes(AxesBase):
    """A 2D plot: an x axis, a y axis and the marks between them.

    Arguments that mean the same in every plotting method:

    * ``color``, ``edgecolor``: a name, a hex string, a tuple or a palette entry
      such as ``"C1"``. Without ``color``, a mark takes the next palette color.
    * ``alpha``: opacity, from 0 to 1.
    * ``label``: the mark's name in the legend.
    * ``zorder``: marks with a higher value are drawn on top.
    * ``linewidth``, and ``edgewidth`` for outlines, in points; ``linestyle``:
      ``"solid"``, ``"dashed"``, ``"dotted"``, ``"dashdot"`` (or ``-``, ``--``,
      ``:``, ``-.``) or ``"none"``.
    * ``marker``: one of ``o s ^ v D + x | _``; ``markersize``, or ``size`` in
      `scatter`, is its diameter in points.
    * ``hatch``: a pattern of lines, any of ``/ \\ | - + x``.
    * ``cmap``: a colormap or its name. ``vmin`` and ``vmax`` are the values at
      its two ends, by default those of the data, and ``norm`` is how values in
      between are spread: ``"log"`` or one of `pyplotrs.norms`.
    """

    _ATTRIBUTES = AxesBase._ATTRIBUTES | {"xaxis", "yaxis"}
    _HINTS = _hints.AXES

    def __init__(self, theme: Theme, figure: Figure | None = None) -> None:
        super().__init__(theme, figure)
        # The axis objects are shared with twins and with other axes of the
        # figure (sharex, sharey); the sides are shared with twins only.
        self.xaxis = Axis(max_ticks=7)
        self.yaxis = Axis(max_ticks=6)
        self._xside, self._yside = Side(), Side()
        self._twins: list[tuple[Axes, str]] = []
        self._secondary: list[SecondaryAxis] = []
        self._insets: list[tuple[Axes, tuple[float, float, float, float]]] = []
        self._frame_on = True
        self._grid: bool | None = None
        self._aspect: str = "auto"
        self._xtickrotation: float | str = "auto"
        #: The limits a pie chose, which give way to its labels when drawn.
        self._pie_view: Range | None = None
        #: Where the last drawing put things, which is not part of the figure.
        self._last_view: View | None = None
        self._last_ticks: tuple[Ticks, Ticks] | None = None

    def __getstate__(self) -> dict[str, Any]:
        return {**self.__dict__, "_last_view": None, "_last_ticks": None}

    # -- input handling ----------------------------------------------------------

    def _coords(self, values: Any, which: str, what: str = "") -> Any:
        """Coordinates as a private float64 column, switching the axis to a date
        or categorical scale when the data are datetimes or strings. ``what``
        names them in errors."""
        what = what or which
        values = data.unwrap(values)
        if isinstance(values, str) or _scales.is_datetime(values):
            values = [values]
        kind = getattr(getattr(values, "dtype", None), "kind", "O")
        if kind in "biuf" or data.is_number(values):
            return data.column(values, what)
        seq = values if isinstance(values, (list, tuple)) or kind == "M" else list(values)
        axis = self.xaxis if which == "x" else self.yaxis
        first = next((v for v in seq if not data.is_missing(v)), None)
        if kind == "M" or _scales.is_datetime(first):
            if isinstance(axis.scale, _scales.Categorical) and axis.scale.categories:
                raise ValueError(f"{what}: dates can't share the {which} axis with categories")
            if not isinstance(axis.scale, _scales.Date):
                axis.scale = _scales.Date()
            return axis.scale.numbers(values if kind == "M" else seq)
        if any(isinstance(v, str) for v in seq):
            if isinstance(axis.scale, _scales.Date):
                raise ValueError(
                    f"{what}: categories can't share the {which} axis with dates; "
                    f"turn text such as {first!r} into datetimes if it is dates"
                )
            if not isinstance(axis.scale, _scales.Categorical):
                axis.scale = _scales.Categorical()
            cat = axis.scale
            known = {
                v: math.nan if data.is_missing(v) else cat.position(v) for v in dict.fromkeys(seq)
            }
            return array("d", [known[v] for v in seq])
        return data.column(seq, what)

    def _numbers(self, values: Any, which: str, what: str) -> Any:
        """Coordinates that may be dates, but not categories."""
        values = data.unwrap(values)
        kind = getattr(getattr(values, "dtype", None), "kind", "O")
        if kind == "O" and hasattr(values, "__len__") and not isinstance(values, str):
            first = next((v for v in values if not data.is_missing(v)), None)
            kind = "M" if _scales.is_datetime(first) else kind
        return self._coords(values, which, what) if kind == "M" else data.column(values, what)

    def _grid_dates(self, args: tuple[Any, ...]) -> tuple[Any, ...]:
        """The arguments ``(x, y, Z)`` of a grid with dates in ``x`` and ``y`` as numbers."""
        if len(args) != 3:
            return args
        pairs = zip("xy", args[:2], strict=True)
        return *(v if data.is_2d(v) else self._numbers(v, k, k) for k, v in pairs), args[2]

    def _ends(self, value: Any, n: int, which: str, what: str) -> Any:
        """One coordinate for each of ``n`` lines, or one for all of them."""
        if data.is_number(value):
            return data.full(value, n, what)
        ends = self._coords(value, which, what)
        return data.full(ends[0] if len(ends) == 1 else ends, n, what)

    def _at(self, which: str, name: str, value: Any) -> float:
        """One position on an axis: a number, a date, or a category that is there."""
        if data.is_number(value):
            return float(value)
        if isinstance(value, str):
            scale = self.xaxis.scale if which == "x" else self.yaxis.scale
            known = scale.categories if isinstance(scale, _scales.Categorical) else []
            if value not in known:
                there = f"it has {_check.one_of(known)}" if known else "plot the data first"
                raise ValueError(
                    f"{name}: {value!r} is not a category on the {which} axis; {there}"
                )
        elif not _scales.is_datetime(value):
            raise TypeError(f"{name} must be a number, a date or a category, got {value!r}")
        return self._coords([value], which, name)[0]

    def _point(self, mark: str, xy: Any) -> tuple[float, float]:
        if isinstance(xy, str) or not hasattr(xy, "__len__") or len(xy) != 2:
            raise TypeError(f"{mark}() needs points as (x, y), got {xy!r}")
        return self._at("x", f"{mark}(): x", xy[0]), self._at("y", f"{mark}(): y", xy[1])

    def _xy(self, mark: str, x: Any, y: Any) -> tuple[Any, Any]:
        if y is None:
            y, x = x, None
        ys = self._coords(y, "y", f"{mark}(): y")
        xs = array("d", range(len(ys))) if x is None else self._coords(x, "x", f"{mark}(): x")
        data.same_length(mark, x=xs, y=ys)
        return xs, ys

    # -- lines and points ----------------------------------------------------------

    def line(
        self,
        x: Any,
        y: Any = None,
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
        simplify: bool = True,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Line:
        """A line through the points. ``line(y)`` plots against 0, 1, 2, ...

        ``linestyle`` is ``"solid"``, ``"dashed"``, ``"dotted"``, ``"dashdot"``
        (or ``-``, ``--``, ``:``, ``-.``) or ``"none"``. ``marker`` (``o s ^ v
        D + x | _``) adds a marker at each point. NaN values leave gaps.
        ``simplify`` drops vertices that would not change the drawing.

        ``c`` gives each point a value, and the line is colored along its
        length through ``cmap`` and ``norm`` (a trajectory colored by time,
        say). Pass the result to ``Figure.colorbar`` to show the scale.

        For ``color``, ``linewidth``, ``markersize``, ``vmin``, ``vmax``, ``alpha``,
        ``label`` and ``zorder``, see `Axes`.
        """
        xs, ys = self._xy("line", x, y)
        look = self._shades("line", len(xs), c, color, (cmap, norm, vmin, vmax), alpha, "line")
        return self._add(
            Line(
                xs,
                ys,
                linewidth=self.theme.line_width if linewidth is None else linewidth,
                linestyle=linestyle,
                marker=marker,
                markersize=self.theme.marker_size if markersize is None else markersize,
                simplify=simplify,
                **look,
            ),
            label,
            zorder,
            alpha,
        )

    def scatter(
        self,
        x: Any,
        y: Any,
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
        """Markers at the points. ``size`` is the marker diameter in points, or a
        list with one for each marker, and so may ``color`` be. As a size is seen as
        an area, let the diameter follow the square root of a value.

        ``c`` gives each point a value colored through ``cmap`` and ``norm``;
        the result can then be passed to ``Figure.colorbar``.

        ``edgecolor`` outlines the markers, ``edgewidth`` points wide.

        For ``vmin``, ``vmax``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        xs, ys = self._xy("scatter", x, y)
        n = len(xs)
        diameter, sizes = data.sizes(self.theme.marker_size if size is None else size, n)
        return self._add(
            Scatter(
                xs,
                ys,
                size=diameter,
                sizes=sizes,
                marker=marker,
                edgecolor=None if edgecolor is None else self.theme.color(edgecolor),
                edgewidth=self._width(edgewidth, 1.0),
                **self._shades("scatter", n, c, color, (cmap, norm, vmin, vmax), alpha),
            ),
            label,
            zorder,
            alpha,
        )

    def step(
        self,
        x: Any,
        y: Any,
        *,
        where: Literal["pre", "post", "mid"] = "pre",
        **kwargs: Unpack[LineOptions],
    ) -> Line:
        """A staircase line; ``where`` says where the step happens between points.

        ``where`` is ``"pre"`` (before the point), ``"post"`` or ``"mid"``. The other
        arguments are those of `line`.
        """
        xs, ys = self._xy("step", x, y)
        px, py = data.steps(xs, ys, where)
        return self.line(data.f64(px), data.f64(py), **kwargs)

    def stairs(
        self,
        values: Any,
        edges: Any = None,
        *,
        bottom: float | None = 0.0,
        fill: bool = False,
        color: Color = None,
        linewidth: float | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Artist:
        """A step outline over bins: ``values[i]`` spans ``edges[i]..edges[i+1]``.
        With ``fill``, the area down to ``bottom`` is filled.

        For ``color``, ``linewidth``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        vals = data.column(values, "stairs(): values")
        edges = (
            array("d", range(len(vals) + 1))
            if edges is None
            else self._numbers(edges, "x", "stairs(): edges")
        )
        if len(edges) != len(vals) + 1:
            raise ValueError(
                f"stairs() needs len(edges) == len(values) + 1; got {len(edges)} and {len(vals)}"
            )
        px = [edges[0]]
        py = [vals[0] if bottom is None else bottom]
        for i, v in enumerate(vals):
            px += [edges[i], edges[i + 1]]
            py += [v, v]
        if bottom is not None:
            px.append(edges[-1])
            py.append(bottom)
        col = self._color(color, alpha, "area" if fill else "line")
        if fill:
            base = 0.0 if bottom is None else bottom
            art = Histogram(
                edges[:-1],
                array("d", [base]) * len(vals),
                edges[1:],
                vals,
                col,
                sticky_y=[base],
                separate=False,
            )
            art = self._add(art, label, zorder, alpha)
            art._edge_follows = art.edgecolor is not None
            return art
        lw = self.theme.line_width if linewidth is None else linewidth
        return self._add(
            Line(data.f64(px), data.f64(py), col, lw, simplify=False), label, zorder, alpha
        )

    def stem(
        self,
        x: Any,
        y: Any = None,
        *,
        bottom: float = 0.0,
        color: Color = None,
        marker: str | None = "o",
        markersize: float | None = None,
        linewidth: float | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Group:
        """Vertical stems from ``bottom`` to each point, with a marker on top.

        ``x`` and ``y`` hold the points.

        For ``color``, ``markersize``, ``linewidth``, ``alpha``, ``label`` and
        ``zorder``, see `Axes`.
        """
        xs, ys = self._xy("stem", x, y)
        col = self._color(color, alpha)
        n = len(xs)
        linewidth = self._width(linewidth, 1.0)
        stems = Segments(xs, array("d", [bottom]) * n, xs, ys, col, linewidth)
        parts: list[Artist] = [stems]
        if n:
            lo, hi = _core.finite_range(xs) or (0.0, 0.0)
            parts.append(
                Segments(
                    array("d", [lo]),
                    array("d", [bottom]),
                    array("d", [hi]),
                    array("d", [bottom]),
                    col,
                    linewidth,
                )
            )
        ms = self.theme.marker_size if markersize is None else markersize
        if marker:
            parts.append(Line(xs, ys, col, linestyle="none", marker=marker, markersize=ms))
        key = Key("line", col, linewidth, marker=marker, markersize=ms)
        return self._add(Group(parts, key), label, zorder, alpha)

    def errorbar(
        self,
        x: Any,
        y: Any,
        *,
        yerr: Any = None,
        xerr: Any = None,
        color: Color = None,
        marker: str | None = "o",
        markersize: float | None = None,
        linestyle: str = "none",
        linewidth: float | None = None,
        capsize: float = 2.0,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> ErrorBars:
        """Points with error bars. An error is a scalar, one value per point, or
        a ``(lower, upper)`` pair of columns.

        ``yerr`` is vertical and ``xerr`` horizontal. The end caps reach ``capsize``
        points to each side, and ``linestyle`` joins the points ``(x, y)``.

        For ``color``, ``marker``, ``markersize``, ``linewidth``, ``alpha``, ``label``
        and ``zorder``, see `Axes`.
        """
        xs, ys = self._xy("errorbar", x, y)
        n = len(xs)
        kind = "marker" if marker and linestyle == "none" else "line"

        return self._add(
            ErrorBars(
                xs,
                ys,
                _errors(xerr, n, "errorbar(): xerr"),
                _errors(yerr, n, "errorbar(): yerr"),
                self._color(color, alpha, kind),
                self._width(linewidth, 1.0),
                linestyle,
                marker,
                self._msize(markersize, 4.0),
                capsize,
            ),
            label,
            zorder,
            alpha,
        )

    # -- bars and areas ----------------------------------------------------------

    def bar(
        self,
        x: Any,
        height: Any,
        *,
        width: float = 0.6,
        bottom: Any = 0.0,
        yerr: Any = None,
        color: Colors = None,
        edgecolor: Color = None,
        edgewidth: float | None = None,
        hatch: str | None = None,
        errorcolor: Color = None,
        capsize: float = 2.0,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Rects:
        """Vertical bars. ``x`` may be category names. ``width`` is in data units.

        ``color`` is one color, or a list with one color per bar.

        Bars rise by ``height`` from ``bottom``; to stack bars, pass the tops of
        those below as ``bottom``. For bars side by side, see `grouped_bar`.

        ``yerr`` draws an error bar at the end of each bar. It is one length, one per
        bar, or a ``(lower, upper)`` pair, like that of `errorbar`, as is ``capsize``.
        ``errorcolor`` is by default one that shows on the bar and beside it.

        For ``edgecolor``, ``edgewidth``, ``hatch``, ``alpha``, ``label`` and
        ``zorder``, see `Axes`.
        """
        xs = self._coords(x, "x", "bar(): x")
        n = len(xs)
        h = data.full(height, n, "bar(): height")
        b = data.full(bottom, n, "bar(): bottom")
        hw = _check.length("width", width) / 2
        fill, fills = self._fills("bar", color, n, alpha)
        return self._add(
            Rects(
                data.f64([v - hw for v in xs]),
                b,
                data.f64([v + hw for v in xs]),
                data.plus(b, h),
                fill,
                None if edgecolor is None else self.theme.color(edgecolor),
                self._width(edgewidth, 0.75),
                hatch,
                fills,
                err=_errors(yerr, n, "bar(): yerr"),
                errorcolor=None if errorcolor is None else self.theme.color(errorcolor),
                capsize=capsize,
                sticky_y=sorted(set(b)) if data.is_number(bottom) else [],
            ),
            label,
            zorder,
            alpha,
        )

    def barh(
        self,
        y: Any,
        width: Any,
        *,
        height: float = 0.6,
        left: Any = 0.0,
        xerr: Any = None,
        color: Colors = None,
        edgecolor: Color = None,
        edgewidth: float | None = None,
        hatch: str | None = None,
        errorcolor: Color = None,
        capsize: float = 2.0,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Rects:
        """Horizontal bars. ``y`` may be category names. ``color`` is one color,
        or a list with one color per bar.

        Bars run ``width`` data units from ``left``, and are ``height`` thick.
        ``xerr``, ``errorcolor`` and ``capsize`` are for error bars, as in `bar`.

        For ``edgecolor``, ``edgewidth``, ``hatch``, ``alpha``, ``label`` and
        ``zorder``, see `Axes`.
        """
        ys = self._coords(y, "y", "barh(): y")
        n = len(ys)
        w = data.full(width, n, "barh(): width")
        lft = data.full(left, n, "barh(): left")
        hh = _check.length("height", height) / 2
        fill, fills = self._fills("barh", color, n, alpha)
        return self._add(
            Rects(
                lft,
                data.f64([v - hh for v in ys]),
                data.plus(lft, w),
                data.f64([v + hh for v in ys]),
                fill,
                None if edgecolor is None else self.theme.color(edgecolor),
                self._width(edgewidth, 0.75),
                hatch,
                fills,
                err=_errors(xerr, n, "barh(): xerr"),
                errorcolor=None if errorcolor is None else self.theme.color(errorcolor),
                capsize=capsize,
                upright=False,
                sticky_x=sorted(set(lft)) if data.is_number(left) else [],
            ),
            label,
            zorder,
            alpha,
        )

    def grouped_bar(
        self,
        x: Any,
        height: Any,
        *,
        width: float = 0.8,
        yerr: Any = None,
        labels: Sequence[Label] | None = None,
        color: Colors = None,
        edgecolor: Color = None,
        edgewidth: float | None = None,
        errorcolor: Color = None,
        capsize: float = 2.0,
        orientation: Literal["vertical", "horizontal"] = "vertical",
        alpha: float = 1.0,
        zorder: float = 0.0,
    ) -> list[Rects]:
        """Bars of several series side by side, in a group at each ``x`` (which may be
        category names).

        ``height`` is a dict or data frame with a column for each series, whose names
        go in the legend, or a list of columns, named by ``labels``. A group is
        ``width`` data units wide. ``color`` may be a list with one color per series.

        ``yerr`` has error bars for the series in the same form as ``height``, or is
        one number for all; ``errorcolor`` and ``capsize`` are as in `bar`.
        ``orientation="horizontal"`` lays the bars on their side, the first on top.

        For ``edgecolor``, ``edgewidth``, ``alpha`` and ``zorder``, see `Axes`.
        """
        upright = _vertical(orientation)
        keys, columns = data.datasets(height, "grouped_bar(): height")
        n = len(columns)
        names: Sequence[Label | None] = keys or [None] * n
        if labels is not None:
            names = _check.many("grouped_bar(): labels", labels)
        if len(names) != n:
            raise ValueError(f"grouped_bar() got {len(names)} labels for {n} series")
        errors = _errors_of(yerr, keys, n)
        colors = self._each("grouped_bar", color, n, "series", 1.0) or [color] * n
        at = self._coords(x, "x" if upright else "y", "grouped_bar(): x")
        thick = _check.length("width", width) / max(n, 1)
        out = []
        for i, column in enumerate(columns):
            shift = (i - (n - 1) / 2) * thick
            where = data.f64([v + (shift if upright else -shift) for v in at])
            look: dict[str, Any] = {
                "color": colors[i],
                "edgecolor": edgecolor,
                "edgewidth": edgewidth,
                "errorcolor": errorcolor,
                "capsize": capsize,
                "alpha": alpha,
                "label": names[i],
                "zorder": zorder,
            }
            if upright:
                out.append(self.bar(where, column, width=thick, yerr=errors[i], **look))
            else:
                out.append(self.barh(where, column, height=thick, xerr=errors[i], **look))
        return out

    def hist(
        self,
        values: Any,
        bins: int | Literal["auto"] | data.Floats = 10,
        *,
        range: Range | None = None,
        weights: Any = None,
        density: bool = False,
        cumulative: bool = False,
        histtype: Literal["bar", "step"] = "bar",
        color: Color = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Rects | Line:
        """A histogram. ``bins`` is a number of equal bins, which span ``range``
        or else the data, or the bin edges. A value on an edge belongs to the bin
        above it, except on the last one, as in ``numpy.histogram``. ``"auto"`` picks a
        number that suits how many values there are and how far they are spread.

        ``range=(lo, hi)`` limits which ``values`` count, and ``weights`` are how much
        each of them does. ``density`` scales the total
        area to 1, ``cumulative`` adds the bins up, and ``histtype="step"`` draws
        only the outline.

        For ``color``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        _check.choice("histtype", histtype, ("bar", "step"))
        numbers = self._numbers(values, "x", "hist(): values")
        if weights is not None:
            weights = data.column(weights, "hist(): weights")
            data.same_length("hist", values=numbers, weights=weights)
        if range is not None:
            lo, hi = range
            range = self._at("x", "range", lo), self._at("x", "range", hi)
        if isinstance(bins, str):
            _check.choice("bins", bins, ("auto",))
            bins = _core.auto_bins(numbers, range)
        elif isinstance(bins, Sized):
            bins = self._numbers(bins, "x", "bins")
        edges, counts = _core.histogram(numbers, _bins(bins), range, density, weights)
        if cumulative:
            acc = 0.0
            for i, c in enumerate(counts):
                acc += c * ((edges[i + 1] - edges[i]) if density else 1.0)
                counts[i] = acc
        col = self._color(color, kind="line" if histtype == "step" else "area")
        if histtype == "step":
            step = self.stairs(counts, edges, color=col, alpha=alpha, label=label, zorder=zorder)
            assert isinstance(step, Line)
            return step
        n = len(counts)
        return self._add(
            Histogram(
                data.f64(edges[:-1]),
                array("d", [0.0]) * n,
                data.f64(edges[1:]),
                data.f64(counts),
                with_alpha(col, alpha),
                sticky_y=[0.0],
            ),
            label,
            zorder,
            alpha,
        )

    def fill_between(
        self,
        x: Any,
        y1: Any,
        y2: Any = 0.0,
        *,
        where: Any = None,
        color: Color = None,
        alpha: float = 0.3,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Band:
        """Shade the region between two curves (or a curve and a constant).

        ``y1`` and ``y2`` are the two edges at each ``x``. ``where``, true or false for
        each ``x``, picks the points between which to shade; a region ends where the
        curves cross, if they do before the next point.

        For ``color``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        xs = self._coords(x, "x", "fill_between(): x")
        lo, hi = (
            data.full(v, len(xs), f"fill_between(): {k}") for k, v in (("y1", y1), ("y2", y2))
        )
        sticky = [float(v) for v in (y1, y2) if data.is_number(v)]
        shown = _mask(where, len(xs), "fill_between(): where")
        fill = self._color(color, alpha, "band")
        return self._add(Band(xs, lo, hi, fill, False, sticky, shown), label, zorder, alpha)

    def fill_betweenx(
        self,
        y: Any,
        x1: Any,
        x2: Any = 0.0,
        *,
        where: Any = None,
        color: Color = None,
        alpha: float = 0.3,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Band:
        """Shade between two curves that run along y.

        ``x1`` and ``x2`` are the two edges at each ``y``, and ``where`` is as in
        `fill_between`.

        For ``color``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        ys = self._coords(y, "y", "fill_betweenx(): y")
        lo, hi = (
            data.full(v, len(ys), f"fill_betweenx(): {k}") for k, v in (("x1", x1), ("x2", x2))
        )
        sticky = [float(v) for v in (x1, x2) if data.is_number(v)]
        shown = _mask(where, len(ys), "fill_betweenx(): where")
        fill = self._color(color, alpha, "band")
        return self._add(Band(ys, lo, hi, fill, True, sticky, shown), label, zorder, alpha)

    def stackplot(
        self,
        x: Any,
        *ys: Any,
        labels: Sequence[Label] | None = None,
        color: Colors = None,
        alpha: float = 1.0,
        zorder: float = 0.0,
    ) -> list[Band]:
        """Stacked areas, one per series in ``ys``. ``color`` may be a list with one
        color per series.

        ``labels`` and ``color`` have one entry per series; ``x`` is shared.

        For ``alpha`` and ``zorder``, see `Axes`.
        """
        xs = self._coords(x, "x", "stackplot(): x")
        columns = [data.full(v, len(xs), f"stackplot(): series {i}") for i, v in enumerate(ys)]
        labels = None if labels is None else _check.many("stackplot(): labels", labels)
        if labels is not None and len(labels) != len(columns):
            raise ValueError(f"stackplot() got {len(labels)} labels for {len(columns)} series")
        base = array("d", [0.0]) * len(xs)
        out = []
        colors = self._each("stackplot", color, len(columns), "series", alpha)
        for i, values in enumerate(columns):
            top = data.plus(base, values)
            col = colors[i] if colors else self._color(color, alpha, "area")
            out.append(
                self._add(
                    Band(xs, base, top, col, False, [0.0]),
                    labels[i] if labels else None,
                    zorder,
                    alpha,
                )
            )
            base = top
        return out

    def swarmplot(
        self,
        values: Any,
        *,
        positions: data.Coords | None = None,
        size: float | None = None,
        width: float = 0.8,
        color: Colors = None,
        marker: str = "o",
        edgecolor: Color = None,
        edgewidth: float | None = None,
        orientation: Literal["vertical", "horizontal"] = "vertical",
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 1.0,
    ) -> Swarm:
        """Every value of each dataset as a point, with those that would cover each
        other side by side. ``values`` and ``positions`` are as in `boxplot`, whose
        boxes the points can go over.

        The points of a dataset take up to ``width`` data units, and overlap if that is
        too little for them. ``color`` may be a list with one color per dataset.
        ``orientation="horizontal"`` lays the datasets on their side.

        For ``size``, ``marker``, ``edgecolor``, ``edgewidth``, ``alpha``, ``label``
        and ``zorder``, see `Axes`.
        """
        vertical = _vertical(orientation)
        pos, sets = self._groups("swarmplot", values, positions, "x" if vertical else "y")
        each = self._each("swarmplot", color, len(sets), "datasets", alpha)
        one = each[0] if each else self._color(None if each == [] else color, alpha, "marker")
        return self._add(
            Swarm(
                pos,
                sets,
                one,
                self._msize(size, self.theme.marker_size),
                marker,
                None if edgecolor is None else self.theme.color(edgecolor),
                self._width(edgewidth, 1.0),
                _check.length("width", width),
                vertical,
                each,
            ),
            label,
            zorder,
            alpha,
        )

    def _groups(self, name: str, values: Any, positions: Any, axis: str) -> tuple[list, list]:
        """The datasets of a box or violin plot and where they go: at
        ``positions``, else at their names, else at 0, 1, 2, ..."""
        names, sets = data.datasets(values, f"{name}(): values")
        if positions is None:
            positions = names if names is not None else range(len(sets))
        pos = list(self._coords(positions, axis, f"{name}(): positions"))
        if len(pos) != len(sets):
            raise ValueError(f"{name}() got {len(pos)} positions for {len(sets)} datasets")
        ax = self.xaxis if axis == "x" else self.yaxis
        if not isinstance(ax.scale, (_scales.Categorical, _scales.Date)):
            ax.groups = sorted({*ax.groups, *filter(math.isfinite, pos)})
        return pos, sets

    def boxplot(
        self,
        values: Any,
        *,
        positions: data.Coords | None = None,
        width: float = 0.5,
        color: Color = None,
        linewidth: float | None = None,
        markersize: float | None = None,
        whis: float = 1.5,
        showfliers: bool = True,
        orientation: Literal["vertical", "horizontal"] = "vertical",
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> BoxPlot:
        """Box-and-whisker plots, one per dataset. ``values`` is a list of
        samples, a dict or data frame (its keys become categories on the axis),
        a 2-D array (one box per column) or one flat sample. ``markersize`` is
        that of the outliers.

        Unnamed boxes stand at 0, 1, 2, ..., as named ones do, unless
        ``positions`` says otherwise. Each gets a tick, so that
        ``set(xticklabels=[...])`` can name them later.

        ``width`` is in data units. The whiskers reach the furthest point within
        ``whis`` interquartile ranges of the box, and ``showfliers`` draws the
        points beyond. ``orientation="horizontal"`` lays the boxes on their side.

        For ``color``, ``linewidth``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        vertical = _vertical(orientation)
        pos, sets = self._groups("boxplot", values, positions, "x" if vertical else "y")
        stats = [data.boxstats(s, _check.length("whis", whis)) for s in sets]
        return self._add(
            BoxPlot(
                pos,
                stats,
                self._color(color, alpha, "area"),
                width,
                showfliers,
                vertical,
                self._width(linewidth, 1.0),
                self._msize(markersize, 4.0),
            ),
            label,
            zorder,
            alpha,
        )

    def violinplot(
        self,
        values: Any,
        *,
        positions: data.Coords | None = None,
        width: float = 0.7,
        orientation: Literal["vertical", "horizontal"] = "vertical",
        color: Color = None,
        bandwidth: float | None = None,
        points: int = 100,
        alpha: float = 0.5,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Polygons:
        """Kernel density outlines, one per dataset, each as wide as ``width``
        at its peak. ``values`` and ``positions`` work as in `boxplot`.

        ``bandwidth`` is the width of the kernel in data units (Scott's rule if not
        given); ``points`` is how many positions the outline is computed at.
        ``orientation="horizontal"`` lays the violins on their side.

        For ``color``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        vertical = _vertical(orientation)
        width, points = _check.length("width", width), _check.count("points", points, 2)
        if bandwidth is not None:
            bandwidth = _check.positive("bandwidth", bandwidth)
        pos, sets = self._groups("violinplot", values, positions, "x" if vertical else "y")
        col = self._color(color, kind="area")
        xs, ys, counts = array("d"), array("d"), []
        for p, s in zip(pos, sets, strict=True):
            vals = data.f64(s)
            span = _core.finite_range(vals)
            if span is None:
                continue
            lo, hi = span
            if lo == hi:  # no spread: a flat line of the full width
                grid, half = [lo, lo], [width / 2] * 2
            else:
                grid = [lo + (hi - lo) * i / (points - 1) for i in range(points)]
                dens = _core.gaussian_kde(vals, grid, bandwidth or 0.0)
                peak = max(dens) or 1.0
                half = [width / 2 * d / peak for d in dens]
            xs.extend([p - h for h in half] + [p + h for h in reversed(half)])
            ys.extend(grid + grid[::-1])
            counts.append(2 * len(grid))
        if not vertical:
            xs, ys = ys, xs
        violins = Polygons(xs, ys, counts, with_alpha(col, alpha), col, self._width(None, 1.0))
        self._add(violins, label, zorder, alpha)._edge_follows = True
        return violins

    def pie(
        self,
        sizes: data.Floats,
        *,
        labels: Sequence[Label] | None = None,
        color: Colors = None,
        startangle: float = 90.0,
        autopct: str | Callable[[float], str] | None = None,
        radius: float = 1.0,
        counterclock: bool = True,
        alpha: float = 1.0,
        zorder: float = 0.0,
    ) -> Polygons:
        """A pie chart. Turns the frame off and keeps the aspect equal.
        ``labels`` name the wedges (and feed the legend), ``color`` may be a list
        with one color per wedge, and ``autopct`` (such as ``"{:.0f}%"``) writes each wedge's percentage inside it.

        ``sizes`` need not add up to 1. The first wedge starts at ``startangle``
        degrees, where 90 is the top, and the others follow, clockwise with
        ``counterclock=False``. ``color`` has one entry per wedge, and ``radius`` is
        in data units.

        For ``alpha`` and ``zorder``, see `Axes`.
        """
        vals = list(data.column(sizes, "pie(): sizes"))
        for i, v in enumerate(vals):
            if not (math.isfinite(v) and v >= 0):
                raise ValueError(f"pie(): sizes must be finite and not negative; sizes[{i}] is {v}")
        labels = None if labels is None else _check.many("pie(): labels", labels)
        if labels is not None and len(labels) != len(vals):
            raise ValueError(f"pie() got {len(labels)} labels for {len(vals)} sizes")
        for which, scale in (("x", self.xaxis.scale), ("y", self.yaxis.scale)):
            if scale.code != "linear":
                raise ValueError(f"pie() needs a linear {which} axis, not a {scale.name} one")
        colors = self._each("pie", color, len(vals), "sizes", alpha)
        total, first = sum(vals) or 1.0, len(self._artists)
        xs, ys, counts, fills = array("d"), array("d"), [], bytearray()
        angle = math.radians(startangle)
        sign = 1.0 if counterclock else -1.0
        for i, v in enumerate(vals):
            sweep = sign * 2 * math.pi * v / total
            n = max(2, int(abs(sweep) / (math.pi / 90)) + 1)
            xs.append(0.0)
            ys.append(0.0)
            for k in range(n + 1):
                a = angle + sweep * k / n
                xs.append(radius * math.cos(a))
                ys.append(radius * math.sin(a))
            counts.append(n + 2)
            col = colors[i] if colors else self._color(color, alpha, "area")
            fills += bytes(col)
            mid = angle + sweep / 2
            if labels:
                c, s = math.cos(mid), math.sin(mid)
                ha = "left" if c > 0.1 else "right" if c < -0.1 else "center"
                self._add(
                    WedgeLabel(
                        1.1 * radius * c,
                        1.1 * radius * s,
                        as_label(labels[i]),
                        self.theme.tick_label_size,
                        ha=ha,
                        va="center",
                    ),
                    None,
                    zorder,
                )
            if autopct:
                pct = 100 * v / total
                txt = autopct.format(pct) if isinstance(autopct, str) else autopct(pct)
                dark = 0.299 * col[0] + 0.587 * col[1] + 0.114 * col[2] < 128
                self._add(
                    Text(
                        0.6 * radius * math.cos(mid),
                        0.6 * radius * math.sin(mid),
                        txt,
                        self.theme.tick_label_size,
                        (255, 255, 255, 255) if dark else (0, 0, 0, 255),
                        ha="center",
                        va="center",
                    ),
                    None,
                    zorder,
                )
            angle += sweep
        wedges = self._add(
            Polygons(xs, ys, counts, None, self.theme.background, 1.0, fills=bytes(fills)),
            None,
            zorder,
            alpha,
        )
        # One legend entry per wedge.
        for i, lbl in enumerate(labels or []):
            r, g, b, a = fills[4 * i : 4 * i + 4]
            self._add(_LegendOnly(Key("patch", (r, g, b, a))), lbl)
        wedges._others = [m for m in self._artists[first:] if m is not wedges]
        pad = 1.45 if labels else 1.05
        self._frame_on = False
        self._aspect = "equal"
        self.xaxis.limits = self.yaxis.limits = self._pie_view = (-pad * radius, pad * radius)
        return wedges

    # -- fields and images ---------------------------------------------------------

    def imshow(
        self,
        z: Any,
        *,
        cmap: Cmap | None = None,
        norm: NormLike = None,
        vmin: float | None = None,
        vmax: float | None = None,
        extent: tuple[float, float, float, float] | None = None,
        origin: Literal["upper", "lower"] = "upper",
        aspect: Literal["equal", "auto"] = "equal",
        interpolation: Literal["auto", "nearest"] = "auto",
        alpha: float = 1.0,
        zorder: float = 0.0,
    ) -> Image:
        """An image of a 2D array, colormapped; or an RGB(A) image from an
        ``(h, w, 3|4)`` array of 0-255 integers or 0-1 floats.

        By default pixel centers sit on integer coordinates and row 0 is at the top.

        Where several values share a pixel of the output, it shows their mean.
        For a map of classes, whose means are other classes, turn that off with
        ``interpolation="nearest"``; a `BoundaryNorm` does so by itself.
        The mark of an RGB image has no ``values``, ``cmap`` or ``norm``.

        ``extent=(left, right, bottom, top)`` places the edges of ``z`` in data units.
        ``origin="lower"`` puts row 0 at the bottom, and ``aspect="auto"`` fills the
        plot instead of keeping pixels square.

        For ``vmin``, ``vmax``, ``alpha`` and ``zorder``, see `Axes`.
        """
        nearest = _check.choice("interpolation", interpolation, ("auto", "nearest")) == "nearest"
        rgb = _rgb_image(z, alpha)
        if rgb is not None:
            buf, w, h = rgb
            ext = _extent(extent, w, h, origin)
            self._image_axes(ext, aspect)
            return self._add(RGBImage(buf, w, h, ext, origin, nearest), None, zorder, alpha)
        values, w, h = data.grid(z)
        nrm = _norms.get(norm, vmin, vmax).autoscale(values)
        ext = _extent(extent, w, h, origin)
        self._image_axes(ext, aspect)
        return self._add(
            Image(values, w, h, ext, self._cmap(cmap), nrm, origin, nearest), None, zorder, alpha
        )

    def _image_axes(self, extent: tuple[float, float, float, float], aspect: str) -> None:
        """Fit the view to an image: no margins, equal aspect, and axes running
        the way the extent says (row 0 at the top for the default extent)."""
        if _check.choice("aspect", aspect, ("equal", "auto")) == "equal":
            self._aspect = "equal"
        self.xaxis.inverted = extent[1] < extent[0]
        self.yaxis.inverted = extent[3] < extent[2]

    def pcolormesh(
        self,
        *args: Any,
        cmap: Cmap | None = None,
        norm: NormLike = None,
        vmin: float | None = None,
        vmax: float | None = None,
        alpha: float = 1.0,
        edgecolor: Color = None,
        zorder: float = 0.0,
    ) -> Mesh:
        """A colored grid. ``pcolormesh(Z)``, or ``pcolormesh(x, y, Z)`` with
        cell edges (length n+1) or centers (length n). 2D ``x`` and ``y`` give the
        corners or centers of all cells, which may then form a curvilinear mesh.

        ``edgecolor`` outlines the cells.

        For ``cmap``, ``norm``, ``vmin``, ``vmax``, ``alpha`` and ``zorder``, see
        `Axes`.
        """
        args = self._grid_dates(args)
        xs, ys, values, w, h, curvilinear = _grid_args("pcolormesh", args, cells=True)
        mesh = Mesh(
            values,
            w,
            h,
            xs,
            ys,
            self._cmap(cmap),
            _norms.get(norm, vmin, vmax).autoscale(values),
            curvilinear,
            None if edgecolor is None else self.theme.color(edgecolor),
        )
        return self._add(mesh, None, zorder, alpha)

    def contour(
        self,
        *args: Any,
        levels: int | data.Floats | None = None,
        labels: bool = False,
        formatter: _ticker.FormatterLike | None = None,
        fontsize: float | None = None,
        color: Colors = None,
        cmap: Cmap | None = None,
        norm: NormLike = None,
        vmin: float | None = None,
        vmax: float | None = None,
        linewidth: float | None = None,
        linestyle: str = "solid",
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> ContourSet:
        """Contour lines of ``Z`` (``contour(Z)`` or ``contour(x, y, Z)``).
        ``levels`` is a count hint (levels land on round numbers, spread by decades
        with ``norm="log"``) or the values. Lines are colored by level through
        ``cmap``, unless ``color`` gives one color for all or a list to go through
        level by level. 2D ``x`` and ``y`` may describe a curvilinear grid.

        ``labels=True`` writes the levels into the lines, where there is room, in
        ``fontsize`` points. ``formatter`` says how, like ``xformatter`` in `set`.

        For ``norm``, ``vmin``, ``vmax`` (by default the first and last level),
        ``linewidth``, ``linestyle``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        xs, ys, values, w, h, _ = _grid_args("contour", self._grid_dates(args), cells=False)
        nrm, cm = _norms.get(norm, vmin, vmax), self._cmap(cmap)
        lv = data.levels(values, levels, filled=False, log=isinstance(nrm, _norms.LogNorm))
        nrm = nrm.autoscale(data.f64(lv))
        if color is None:
            line_colors = [with_alpha(cm(nrm(v)), alpha) for v in lv]
        else:
            one = is_one_color(color)
            cycle = itertools.cycle([color] if one else data.unwrap(color))
            line_colors = [self._color(next(cycle), alpha) for _ in lv]
        linewidth = self._width(linewidth, 0.8)
        lines = _core.contour_lines(values, w, h, xs, ys, data.f64(lv))
        children: list[Artist] = [
            Line(
                array("d", px),
                array("d", py),
                col,
                linewidth,
                linestyle,
                simplify=False,
            )
            for (px, py), col in zip(lines, line_colors, strict=True)
        ]
        key = Key("line", line_colors[len(lv) // 2] if lv else (0, 0, 0, 255), linewidth)
        texts: list[Label] | None = None
        if labels:
            if isinstance(formatter, str):
                _check.template("formatter", formatter)
            write, minus = _ticker.get(formatter), self.theme.unicode_minus
            texts = [
                _ticker.plain(v, minus) if write is None else _ticker.fix_minus(write(v), minus)
                for v in lv
            ]
        lines_ = ContourSet(children, key, lv, cm, nrm, texts, fontsize)
        return self._add(lines_, label, zorder, alpha)

    def contourf(
        self,
        *args: Any,
        levels: int | data.Floats | None = None,
        cmap: Cmap | None = None,
        norm: NormLike = None,
        vmin: float | None = None,
        vmax: float | None = None,
        alpha: float = 1.0,
        zorder: float = 0.0,
    ) -> FilledContours:
        """Filled contours of ``Z``, one color per band between levels. A value on
        a level belongs to the band above it, except on the last one. Takes the
        same grids and ``levels`` as `contour`.

        The bands go through the colormap in even steps. With ``norm``, ``vmin`` or
        ``vmax`` each takes the color of its values instead, for example to center a
        diverging colormap; limits left out are the first and last level.

        For ``cmap``, ``alpha`` and ``zorder``, see `Axes`.
        """
        xs, ys, values, w, h, _ = _grid_args("contourf", self._grid_dates(args), cells=False)
        nrm, cm = _norms.get(norm, vmin, vmax), self._cmap(cmap)
        edges = data.levels(values, levels, filled=True, log=isinstance(nrm, _norms.LogNorm))
        even = norm is None and vmin is None and vmax is None
        nrm = _norms.BoundaryNorm(edges) if even else nrm.autoscale(data.f64(edges))
        bands = FilledContours(values, w, h, xs, ys, edges, cm, nrm)
        return self._add(bands, None, zorder, alpha)

    def hist2d(
        self,
        x: Any,
        y: Any,
        *,
        bins: int | Sequence[Any] = 20,
        range: tuple[Range, Range] | None = None,
        cmap: Cmap | None = None,
        norm: NormLike = None,
        vmin: float | None = None,
        vmax: float | None = None,
        alpha: float = 1.0,
        zorder: float = 0.0,
    ) -> Mesh:
        """A 2D histogram shown as an image. ``bins`` is a number of bins or the
        bin edges, for both axes or as a pair ``(x, y)``.

        ``bins`` is a count, or one for ``x`` and one for ``y``; ``range=((x0, x1),
        (y0, y1))`` limits which points count.

        For ``cmap``, ``norm``, ``vmin``, ``vmax``, ``alpha`` and ``zorder``, see
        `Axes`.
        """
        xs, ys = self._xy("hist2d", x, y)
        pair = bins if isinstance(bins, Sized) and len(bins) == 2 else (bins, bins)
        nx, ny = (
            _bins(self._numbers(b, k, "bins") if isinstance(b, Sized) else b)
            for k, b in zip("xy", pair, strict=True)
        )
        xr, yr = range or _core.point_ranges(xs, ys) or ((0.0, 1.0), (0.0, 1.0))
        counts = data.f64(_core.hist2d(xs, ys, nx, ny, *xr, *yr))
        xe, ye = data.f64(_core.bin_edges(nx, *xr)), data.f64(_core.bin_edges(ny, *yr))
        self.xaxis.margin = self.yaxis.margin = 0.0
        nrm = _norms.get(norm, vmin, vmax).autoscale(counts)
        mesh = Mesh(counts, len(xe) - 1, len(ye) - 1, xe, ye, self._cmap(cmap), nrm)
        return self._add(mesh, None, zorder, alpha)

    def hexbin(
        self,
        x: Any,
        y: Any,
        *,
        gridsize: int = 30,
        cmap: Cmap | None = None,
        norm: NormLike = None,
        vmin: float | None = None,
        vmax: float | None = None,
        mincount: int = 1,
        alpha: float = 1.0,
        zorder: float = 0.0,
    ) -> Hexagons:
        """Hexagonal binning of points, colored by count.

        ``gridsize`` is how many hexagons span ``x``; ``y`` follows. Those with fewer than
        ``mincount`` points stay empty.

        For ``cmap``, ``norm``, ``vmin``, ``vmax``, ``alpha`` and ``zorder``, see
        `Axes`.
        """
        xs, ys = self._xy("hexbin", x, y)
        cells, sx, sy = _core.hexbin(xs, ys, _check.count("gridsize", gridsize), mincount)
        counts = data.f64([c[2] for c in cells])
        hx, hy = array("d"), array("d")
        for cx, cy, _ in cells:
            hx.extend((cx, cx + sx / 2, cx + sx / 2, cx, cx - sx / 2, cx - sx / 2))
            hy.extend(
                (cy - sy / 3, cy - sy / 6, cy + sy / 6, cy + sy / 3, cy + sy / 6, cy - sy / 6)
            )
        nrm = _norms.get(norm, vmin, vmax).autoscale(counts)
        n = [6] * len(cells)
        tiles = Hexagons(
            hx, hy, n, None, sealed=True, values=counts, cmap=self._cmap(cmap), norm=nrm
        )
        return self._add(tiles, None, zorder, alpha)

    def quiver(
        self,
        x: Any,
        y: Any,
        u: Any,
        v: Any,
        *,
        scale: float = 1.0,
        color: Color = None,
        linewidth: float | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Arrows:
        """Arrows of ``(u, v) * scale`` (data units) starting at each ``(x, y)``.
        2D grids are flattened.

        For ``color``, ``linewidth``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        flat = [_flat(a) for a in (x, y, u, v)]
        xs = self._coords(flat[0], "x", "quiver(): x")
        ys = self._coords(flat[1], "y", "quiver(): y")
        scale = _check.number("scale", scale)
        us = data.times(data.column(flat[2], "quiver(): u"), scale)
        vs = data.times(data.column(flat[3], "quiver(): v"), scale)
        data.same_length("quiver", x=xs, y=ys, u=us, v=vs)
        return self._add(
            Arrows(xs, ys, us, vs, self._color(color, alpha), self._width(linewidth, 1.0)),
            label,
            zorder,
            alpha,
        )

    def streamplot(
        self,
        x: Any,
        y: Any,
        u: Any,
        v: Any,
        *,
        density: float = 1.0,
        color: Color = None,
        linewidth: float | None = None,
        arrows: bool = True,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Group:
        """Streamlines of the vector field ``(u, v)`` on the grid ``x``, ``y``.

        A higher ``density`` draws more lines; ``arrows`` shows their direction.

        For ``color``, ``linewidth``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        xs, ys, uu, w, h, curvilinear = _grid_args("streamplot", (x, y, u), cells=False)
        vv, w2, h2 = data.grid(v, "v")
        if (w, h) != (w2, h2):
            raise ValueError(f"streamplot() needs u and v of one shape; got {h}x{w} and {h2}x{w2}")
        if curvilinear:
            raise ValueError("streamplot() needs a grid of straight rows and columns")
        xc, yc = list(xs), list(ys)
        density = _check.positive("density", density)
        linewidth = self._width(linewidth, 1.0)
        col = self._color(color, alpha)
        parts: list[Artist] = []
        heads = ([], [], [], [])
        for px, py in data.streamlines(xc, yc, data.rows(uu, w, h), data.rows(vv, w, h), density):
            parts.append(Line(data.f64(px), data.f64(py), col, linewidth, simplify=False))
            if arrows and len(px) > 4:
                m = len(px) // 2
                for col_, val in zip(
                    heads,
                    (px[m - 1], py[m - 1], px[m + 1] - px[m - 1], py[m + 1] - py[m - 1]),
                    strict=True,
                ):
                    col_.append(val)
        if heads[0]:
            norm = [math.hypot(a, b) or 1.0 for a, b in zip(heads[2], heads[3], strict=True)]
            tiny = 1e-6 * max(abs(xc[-1] - xc[0]), abs(yc[-1] - yc[0]))
            parts.append(
                Arrows(
                    data.f64(heads[0]),
                    data.f64(heads[1]),
                    data.f64([a / n * tiny for a, n in zip(heads[2], norm, strict=True)]),
                    data.f64([b / n * tiny for b, n in zip(heads[3], norm, strict=True)]),
                    col,
                    0.0,
                    5.0,
                    2.5,
                )
            )
        return self._add(Group(parts, Key("line", col, linewidth)), label, zorder, alpha)

    # -- guides and shapes ------------------------------------------------------

    def hlines(
        self,
        y: Any,
        xmin: Any,
        xmax: Any,
        *,
        color: Color = None,
        linewidth: float | None = None,
        linestyle: str = "solid",
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Segments:
        """Horizontal lines at each ``y`` from ``xmin`` to ``xmax``.

        For ``color``, ``linewidth``, ``linestyle``, ``alpha``, ``label`` and
        ``zorder``, see `Axes`.
        """
        ys = self._coords(y, "y", "hlines(): y")
        n = len(ys)
        return self._add(
            Segments(
                self._ends(xmin, n, "x", "hlines(): xmin"),
                ys,
                self._ends(xmax, n, "x", "hlines(): xmax"),
                ys,
                self._color(color, alpha),
                self._width(linewidth, 1.0),
                linestyle,
            ),
            label,
            zorder,
            alpha,
        )

    def vlines(
        self,
        x: Any,
        ymin: Any,
        ymax: Any,
        *,
        color: Color = None,
        linewidth: float | None = None,
        linestyle: str = "solid",
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Segments:
        """Vertical lines at each ``x`` from ``ymin`` to ``ymax``.

        For ``color``, ``linewidth``, ``linestyle``, ``alpha``, ``label`` and
        ``zorder``, see `Axes`.
        """
        xs = self._coords(x, "x", "vlines(): x")
        n = len(xs)
        return self._add(
            Segments(
                xs,
                self._ends(ymin, n, "y", "vlines(): ymin"),
                xs,
                self._ends(ymax, n, "y", "vlines(): ymax"),
                self._color(color, alpha),
                self._width(linewidth, 1.0),
                linestyle,
            ),
            label,
            zorder,
            alpha,
        )

    def eventplot(
        self,
        positions: Any,
        *,
        orientation: Literal["horizontal", "vertical"] = "horizontal",
        lineoffset: float = 1.0,
        linelength: float = 0.8,
        color: Colors = None,
        linewidth: float | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Segments | Group:
        """A raster of event times: row ``i`` of ``positions`` is drawn as ticks
        at height ``i * lineoffset``. A flat sequence is a single row.
        ``color`` may be a list with one color per row.

        Ticks are ``linelength`` tall, in ``color``. ``orientation="vertical"`` runs
        time up the y axis.

        For ``linewidth``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        vertical = _vertical(orientation)

        def times(row: Any) -> Any:
            return self._numbers(row, "y" if vertical else "x", "eventplot(): positions")

        along, lo, hi = array("d"), array("d"), array("d")
        sizes = []
        for i, r in enumerate(data.rows_of(positions, times)):
            along.extend(r)
            sizes.append(len(r))
            c = i * lineoffset
            lo.extend(array("d", [c - linelength / 2]) * len(r))
            hi.extend(array("d", [c + linelength / 2]) * len(r))
        ends = (along, lo, along, hi) if not vertical else (lo, along, hi, along)
        linewidth = self._width(linewidth, 1.0)
        colors = self._each("eventplot", color, len(sizes), "rows", alpha)
        if not colors:
            one = Segments(*ends, self._color(color if colors is None else None, alpha), linewidth)
            return self._add(one, label, zorder, alpha)
        rows: list[Artist] = []
        i = 0
        for n, c in zip(sizes, colors, strict=True):
            x0, y0, x1, y1 = (e[i : i + n] for e in ends)
            rows.append(Segments(x0, y0, x1, y1, c, linewidth))
            i += n
        return self._add(Group(rows, Key("line", colors[0], linewidth)), label, zorder, alpha)

    def axhline(
        self,
        y: data.Coord = 0.0,
        *,
        xmin: float = 0.0,
        xmax: float = 1.0,
        color: Color = None,
        linewidth: float | None = None,
        linestyle: str = "solid",
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 1.0,
    ) -> RefLine:
        """A horizontal line across the axes at ``y`` (``xmin``/``xmax`` are axes fractions).

        For ``color``, ``linewidth``, ``linestyle``, ``alpha``, ``label`` and
        ``zorder``, see `Axes`.
        """
        col = self._color(self.theme.spine_color if color is None else color, alpha)
        lw = self.theme.spine_width if linewidth is None else linewidth
        return self._add(
            RefLine(self._at("y", "axhline(): y", y), False, xmin, xmax, col, lw, linestyle),
            label,
            zorder,
            alpha,
        )

    def axvline(
        self,
        x: data.Coord = 0.0,
        *,
        ymin: float = 0.0,
        ymax: float = 1.0,
        color: Color = None,
        linewidth: float | None = None,
        linestyle: str = "solid",
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 1.0,
    ) -> RefLine:
        """A vertical line across the axes at ``x`` (``ymin``/``ymax`` are axes fractions).

        For ``color``, ``linewidth``, ``linestyle``, ``alpha``, ``label`` and
        ``zorder``, see `Axes`.
        """
        col = self._color(self.theme.spine_color if color is None else color, alpha)
        lw = self.theme.spine_width if linewidth is None else linewidth
        return self._add(
            RefLine(self._at("x", "axvline(): x", x), True, ymin, ymax, col, lw, linestyle),
            label,
            zorder,
            alpha,
        )

    def axhspan(
        self,
        ymin: data.Coord,
        ymax: data.Coord,
        *,
        color: Color = "gray",
        alpha: float = 0.2,
        label: Label | None = None,
        zorder: float = -1.0,
    ) -> SpanBand:
        """Shade the horizontal band between ``ymin`` and ``ymax``.

        For ``color``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        lo, hi = (self._at("y", "axhspan(): y", y) for y in (ymin, ymax))
        return self._add(
            SpanBand(lo, hi, False, self._color(color, alpha)),
            label,
            zorder,
            alpha,
        )

    def axvspan(
        self,
        xmin: data.Coord,
        xmax: data.Coord,
        *,
        color: Color = "gray",
        alpha: float = 0.2,
        label: Label | None = None,
        zorder: float = -1.0,
    ) -> SpanBand:
        """Shade the vertical band between ``xmin`` and ``xmax``.

        For ``color``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        lo, hi = (self._at("x", "axvspan(): x", x) for x in (xmin, xmax))
        return self._add(
            SpanBand(lo, hi, True, self._color(color, alpha)),
            label,
            zorder,
            alpha,
        )

    def axline(
        self,
        xy1: Point,
        xy2: Point | None = None,
        *,
        slope: float | None = None,
        color: Color = None,
        linewidth: float | None = None,
        linestyle: str = "solid",
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 1.0,
    ) -> AxLine:
        """An infinite line through ``xy1`` and ``xy2``, or through ``xy1`` with ``slope``.

        For ``color``, ``linewidth``, ``linestyle``, ``alpha``, ``label`` and
        ``zorder``, see `Axes`.
        """
        if (xy2 is None) == (slope is None):
            raise ValueError("axline() needs exactly one of xy2 or slope")
        x, y = self._point("axline", xy1)
        x2, y2 = (x + 1.0, y + float(slope or 0.0)) if xy2 is None else self._point("axline", xy2)
        col = self._color(self.theme.spine_color if color is None else color, alpha)
        lw = self.theme.spine_width if linewidth is None else linewidth
        return self._add(
            AxLine(
                (x, y),
                (x2, y2),
                col,
                lw,
                linestyle,
            ),
            label,
            zorder,
            alpha,
        )

    def _shape(
        self,
        xs: Any,
        ys: Any,
        color: Color,
        edgecolor: Color,
        edgewidth: float,
        linestyle: str,
        hatch: str | None,
        alpha: float,
        label: Any,
        zorder: float,
    ) -> Polygons:
        fill = None if color == "none" else self._color(color, alpha, "area")
        edge = None if edgecolor in (None, "none") else self.theme.color(edgecolor)
        return self._add(
            Polygons(
                xs,
                ys,
                [len(xs)],
                fill,
                edge,
                edgewidth,
                linestyle,
                hatch,
            ),
            label,
            zorder,
        )

    def polygon(
        self,
        points: Sequence[Point] | data.ArrayLike,
        *,
        color: Color = None,
        edgecolor: Color = None,
        edgewidth: float | None = None,
        linestyle: str = "solid",
        hatch: str | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Polygons:
        """A filled polygon through ``points``. Use ``color="none"`` for an outline.

        For ``edgecolor``, ``edgewidth``, ``linestyle``, ``hatch``, ``alpha``, ``label``
        and ``zorder``, see `Axes`.
        """
        return self._shape(
            self._coords([x for x, _ in points], "x", "polygon(): x"),
            self._coords([y for _, y in points], "y", "polygon(): y"),
            color,
            edgecolor,
            self._width(edgewidth, 1.0),
            linestyle,
            hatch,
            alpha,
            label,
            zorder,
        )

    def rectangle(
        self,
        xy: Point,
        width: float,
        height: float,
        *,
        angle: float = 0.0,
        **kwargs: Unpack[ShapeOptions],
    ) -> Polygons:
        """A rectangle with corner ``xy``, rotated ``angle`` degrees about it.

        ``width`` and ``height`` are in data units. The other arguments are those of
        `polygon`.
        """
        x, y = self._point("rectangle", xy)
        a = math.radians(angle)
        c, s = math.cos(a), math.sin(a)
        corners = [(0, 0), (width, 0), (width, height), (0, height)]
        return self.polygon(
            [(x + px * c - py * s, y + px * s + py * c) for px, py in corners], **kwargs
        )

    def ellipse(
        self,
        xy: Point,
        width: float,
        height: float,
        *,
        angle: float = 0.0,
        **kwargs: Unpack[ShapeOptions],
    ) -> Polygons:
        """An ellipse centered on ``xy``.

        ``width`` and ``height`` are in data units, and ``angle`` turns it, in degrees.
        The other arguments are those of `polygon`.
        """
        x, y = self._point("ellipse", xy)
        a = math.radians(angle)
        c, s = math.cos(a), math.sin(a)
        pts = []
        for k in range(96):
            t = 2 * math.pi * k / 96
            ex, ey = width / 2 * math.cos(t), height / 2 * math.sin(t)
            pts.append((x + ex * c - ey * s, y + ex * s + ey * c))
        return self.polygon(pts, **kwargs)

    def circle(self, xy: Point, radius: float, **kwargs: Unpack[ShapeOptions]) -> Polygons:
        """A circle in data units (round on screen only with ``aspect="equal"``).

        ``xy`` is the center and ``radius`` is measured along x. The other arguments
        are those of `polygon`.
        """
        return self.ellipse(xy, 2 * radius, 2 * radius, **kwargs)

    def arrow(
        self,
        x: data.Coord,
        y: data.Coord,
        dx: float,
        dy: float,
        *,
        color: Color = None,
        linewidth: float | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Arrows:
        """An arrow from ``(x, y)`` to ``(x + dx, y + dy)``.

        For ``color``, ``linewidth``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        col = self._color(self.theme.text_color if color is None else color, alpha)
        x, y = self._point("arrow", (x, y))
        return self._add(
            Arrows(
                _one(x), _one(y), _one(dx), _one(dy), col, self._width(linewidth, 1.0), 7.0, 3.0
            ),
            label,
            zorder,
            alpha,
        )

    # -- figure furniture ---------------------------------------------------------

    def scalebar(
        self,
        x: float | None = None,
        y: float | None = None,
        *,
        xlabel: Label | None = None,
        ylabel: Label | None = None,
        loc: Corner | tuple[float, float] = "lower right",
        color: Color = None,
        linewidth: float | None = None,
        fontsize: float | None = None,
        pad: float = 4.0,
        zorder: float = 3.0,
    ) -> ScaleBar:
        """Scale bars: a horizontal bar ``x`` data units long and/or a vertical
        bar ``y`` units tall, the usual stand-in for axes on traces and images::

            ax.scalebar(x=0.5, y=20, xlabel="500 ms", ylabel="20 mV")
            ax.set(frame=False)

        Labels default to the length; pass ``""`` for none. ``loc`` is a
        corner of the plot (``"lower right"``, ``"lower left"``, ``"upper
        right"``, ``"upper left"``), with the bars and their labels kept
        ``pad`` points inside it, or a data point ``(x, y)`` where the bars
        start and run right and up.

        ``fontsize`` is the font size in points.

        For ``color``, ``linewidth`` and ``zorder``, see `Axes`.
        """
        if x is None and y is None:
            raise ValueError("scalebar() needs a length for x, y or both")
        minus = self.theme.unicode_minus

        def lab(given: Label | None, length: float | None) -> Label | None:
            if length is None:
                return None
            return as_label(given) if given is not None else _ticker.plain(length, minus)

        return self._add(
            ScaleBar(
                None if x is None else _check.positive("x", x),
                None if y is None else _check.positive("y", y),
                lab(xlabel, x),
                lab(ylabel, y),
                loc if isinstance(loc, str) else (float(loc[0]), float(loc[1])),
                None if color is None else self.theme.color(color),
                self._width(linewidth, 1.5),
                fontsize,
                pad,
            ),
            None,
            zorder,
        )

    def bracket(
        self,
        x0: data.Coord,
        x1: data.Coord,
        text: Label | float = "*",
        *,
        y: float | None = None,
        color: Color = None,
        linewidth: float | None = None,
        fontsize: float | None = None,
        tip: float = 3.0,
        zorder: float = 2.0,
    ) -> Bracket:
        """A bracket from ``x0`` to ``x1`` with ``text`` above it, marking a
        comparison between two groups::

            ax.boxplot({"ctrl": [1, 2, 3], "drug": [3, 4, 5]})
            ax.bracket("ctrl", "drug", 0.003)

        ``text`` may be a p-value, shown as stars: ``*`` below 0.05, ``**``
        below 0.01, ``***`` below 0.001, ``****`` below 0.0001, else ``n.s.``

        Without ``y`` the bracket sits just above the highest mark between
        ``x0`` and ``x1``, including earlier brackets, so brackets added one
        after another stack without overlapping. Add it after the data.
        ``tip`` is the length of the end ticks in points.

        ``fontsize`` is the font size in points.

        For ``color``, ``linewidth`` and ``zorder``, see `Axes`.
        """
        a, b = (self._at("x", "bracket()", v) for v in (x0, x1))
        label = stars(float(text)) if data.is_number(text) else as_label(text)  # type: ignore[arg-type]
        scale = self.yaxis.scale
        yr = None
        for art in self._artists:
            if not isinstance(art, Bracket):
                yr = data.union(yr, art.limits(self.xaxis.scale, scale)[1])
        lo, hi = self.yaxis.view(yr)
        t_lo, t_hi = scale.transform(min(lo, hi)), scale.transform(max(lo, hi))
        span = (t_hi - t_lo) or 1.0
        if y is None:
            top = max(
                (p for art in self._artists if (p := art.peak(min(a, b), max(a, b))) is not None),
                default=None,
            )
            t_top = t_hi if top is None else scale.transform(top)
            y = scale.inverse(t_top + 0.05 * span)
        y = float(y)
        room = 0.02 + 0.07 * max(len(plain(label).splitlines()), 1)
        headroom = scale.inverse(scale.transform(y) + room * span) - y
        return self._add(
            Bracket(
                a,
                b,
                y,
                label,
                headroom,
                None if color is None else self.theme.color(color),
                self.theme.spine_width if linewidth is None else linewidth,
                fontsize,
                tip,
            ),
            None,
            zorder,
        )

    # -- text ---------------------------------------------------------------------

    def text(
        self,
        x: data.Coord,
        y: data.Coord,
        text: Label,
        *,
        fontsize: float | None = None,
        color: Color = None,
        weight: Weight = "normal",
        style: Style = "normal",
        ha: HAlign = "left",
        va: VAlign = "baseline",
        rotation: float = 0.0,
        halo: Color = None,
        halowidth: float = 1.5,
        alpha: float = 1.0,
        coords: Literal["data", "axes"] = "data",
        zorder: float = 2.0,
    ) -> Text:
        """Text at ``(x, y)``: data coordinates, or plot-area fractions with ``coords="axes"``.

        ``s`` may hold ``$...$`` math or be rich text (`pyplotrs.rich`). ``fontsize`` is in
        points, ``weight`` ``"normal"`` or ``"bold"``, and ``style`` ``"normal"`` or
        ``"italic"``. ``ha`` (``"left"``, ``"center"``, ``"right"``) and ``va`` (``"baseline"``,
        ``"bottom"``, ``"center"``, ``"top"``) say which part of the text is at the point.
        ``rotation`` is in degrees, counter-clockwise. ``halo`` is the color of a band
        ``halowidth`` points wide around the letters, which sets them off from an image.

        For ``color``, ``alpha`` and ``zorder``, see `Axes`.
        """
        at = self._point("text", (x, y)) if coords == "data" else (float(x), float(y))  # type: ignore[arg-type]
        return self._add(
            Text(
                *at,
                as_label(text),
                fontsize,
                self._ink(color, alpha),
                weight,
                style,
                ha,
                va,
                rotation,
                coords,
                halo=None if halo is None else self.theme.color(halo),
                halowidth=halowidth,
            ),
            None,
            zorder,
            alpha,
        )

    def annotate(
        self,
        text: Label,
        xy: Point,
        xytext: Point | None = None,
        *,
        arrow: bool = True,
        fontsize: float | None = None,
        color: Color = None,
        ha: HAlign = "center",
        va: VAlign = "center",
        halo: Color = None,
        halowidth: float = 1.5,
        alpha: float = 1.0,
        zorder: float = 2.0,
    ) -> Annotation:
        """Text at ``xytext`` with an arrow pointing at ``xy`` (both data coordinates).

        Without ``xytext`` the text ``s`` sits at ``xy`` itself, and ``arrow=False``
        leaves the arrow out. ``fontsize``, ``ha``, ``va``, ``halo`` and
        ``halowidth`` are those of `text`.

        For ``color``, ``alpha`` and ``zorder``, see `Axes`.
        """
        target = self._point("annotate", xy)
        art = Annotation(
            *(target if xytext is None else self._point("annotate", xytext)),
            as_label(text),
            fontsize,
            self._ink(color, alpha),
            ha=ha,
            va=va,
            target=target,
            arrow=arrow and xytext is not None,
            halo=None if halo is None else self.theme.color(halo),
            halowidth=halowidth,
        )
        return self._add(art, None, zorder, alpha)

    # -- axes settings ---------------------------------------------------------

    def set(
        self,
        *,
        title: Label | None = None,
        title_loc: Literal["left", "center", "right"] | None = None,
        letter: Label | None = None,
        xlabel: Label | None = None,
        ylabel: Label | None = None,
        xlim: Limits = _UNSET,
        ylim: Limits = _UNSET,
        xscale: ScaleLike | None = None,
        yscale: ScaleLike | None = None,
        xticks: data.Coords | None = _UNSET,
        yticks: data.Coords | None = _UNSET,
        xticklabels: Sequence[Label] | data.ArrayLike | None = _UNSET,
        yticklabels: Sequence[Label] | data.ArrayLike | None = _UNSET,
        xformatter: _ticker.FormatterLike | None = _UNSET,
        yformatter: _ticker.FormatterLike | None = _UNSET,
        xtickrotation: float | Literal["auto"] | None = None,
        xminor: int | None = None,
        yminor: int | None = None,
        xmargin: float | None = None,
        ymargin: float | None = None,
        margin: float | None = None,
        xinverted: bool | None = None,
        yinverted: bool | None = None,
        grid: bool | None = None,
        xbreak: Breaks = _UNSET,
        ybreak: Breaks = _UNSET,
        aspect: Literal["auto", "equal"] | None = None,
        frame: bool | None = None,
    ) -> Axes:
        """Configure the axes. Every argument is optional; only the ones given
        change. On a twin axes, settings of the shared axis and of the frame
        (title, grid, aspect, frame) apply to the original axes too.

        * ``xlim=(lo, hi)`` pins the view (either end may be ``None`` to keep it
          automatic); ``xlim=None`` returns it to autoscaling. Limits a scale
          can't show, such as 0 on a log axis, are an error.
        * ``xscale``: ``"linear"``, ``"log"``, ``"symlog"``, ``"logit"`` or a
          `pyplotrs.scales.Scale`.
        * ``xticks`` and ``xticklabels`` place and label ticks by hand, one label per
          tick; without ``xticks``, the labels rename the categories of a categorical
          axis. ``xticklabels=[]`` hides the labels, on these axes alone. ``xformatter``
          labels the ticks instead (a format string like ``"{x:.0%}"``, a callable, or
          a `pyplotrs.ticker` formatter). ``None`` makes any of them automatic again.
        * ``xminor=n`` draws ``n`` minor intervals per major one.
        * ``xinverted=True`` runs the axis leftward (``yinverted``: downward), also
          between given limits.
        * ``margin`` (or ``xmargin``/``ymargin``) is the autoscale padding as a
          fraction of the data span (default 0.05).
        * ``xtickrotation`` is an angle, or ``"auto"`` to rotate only when labels collide.
        * ``letter="a"`` puts a bold panel letter in the upper left corner of the
          axes' part of the figure, where the letters of a row line up.
        * ``title_loc="left"`` aligns the title with the plot's left edge.
        * ``frame=False`` hides spines, ticks and tick labels.
        * ``ybreak=(lo, hi)`` cuts ``lo..hi`` out of the y axis, drawing the
          rest as separate pieces with break marks on the spines (a list of
          pairs makes several cuts; ``None`` removes them). Each piece is sized
          by its data span. ``xbreak`` does the same along x.

        Returns the axes, so calls can be chained.

        ``title``, ``xlabel`` and ``ylabel`` may hold ``$...$`` math or be rich text.
        ``xinverted=True`` reverses the axis. What is said of x above holds for
        ``ylim``, ``yscale``, ``yticks``, ``yticklabels``, ``yformatter``, ``yminor`` and
        ``yinverted`` as well.
        """
        host = self._host or self  # twins share one frame: title, grid, aspect
        host._set_title(title, title_loc, letter)
        for k, axis, own, lab, lim, scale, ticks, labels, fmt, minor, mrg, inv in (
            (
                "x",
                self.xaxis,
                self._xside,
                xlabel,
                xlim,
                xscale,
                xticks,
                xticklabels,
                xformatter,
                xminor,
                xmargin,
                xinverted,
            ),
            (
                "y",
                self.yaxis,
                self._yside,
                ylabel,
                ylim,
                yscale,
                yticks,
                yticklabels,
                yformatter,
                yminor,
                ymargin,
                yinverted,
            ),
        ):
            if lab is not None:
                own.label = as_label(lab)
            if lim is not _UNSET or scale is not None:
                given = axis.limits if lim is _UNSET else self._limits(k, lim)
                axis.set_view(k, given, scale)
            if ticks is not _UNSET or labels is not _UNSET:
                names = None
                if labels is not _UNSET and labels is not None:
                    names = _check.many(f"{k}ticklabels", labels)
                bare = names == []
                if labels is _UNSET or bare:
                    names = axis.ticklabels if ticks is _UNSET else None
                at = axis.ticks if ticks is _UNSET else ticks
                if at is not None:
                    at = _check.many(f"{k}ticks", at)
                axis.set_ticks(
                    k, None if at is None else [self._at(k, f"{k}ticks", v) for v in at], names
                )
                if labels is not _UNSET:
                    own.bare = bare
            if isinstance(fmt, str):
                _check.template(f"{k}formatter", fmt, isinstance(axis.scale, _scales.Date))
            if fmt is not _UNSET:
                axis.formatter = _ticker.get(fmt)
            if minor is not None:
                axis.minor = _check.count(f"{k}minor", minor, 0)
            if mrg is not None or margin is not None:
                value = float(mrg if mrg is not None else margin)  # type: ignore[arg-type]
                if not (-0.5 < value < math.inf):
                    raise ValueError(f"margin must be greater than -0.5, got {value}")
                axis.margin = value
            if inv is not None:
                axis.inverted = _check.flag(f"{k}inverted", inv)
        if xtickrotation is not None:
            auto = xtickrotation == "auto"
            host._xtickrotation = "auto" if auto else _check.finite("xtickrotation", xtickrotation)
        if grid is not None:
            host._grid = _check.flag("grid", grid)
        if aspect is not None:
            host._aspect = _check.choice("aspect", aspect, ("auto", "equal"))
        if frame is not None:
            host._frame_on = _check.flag("frame", frame)
        for k, axis, cut in (("x", self.xaxis, xbreak), ("y", self.yaxis, ybreak)):
            if cut is not _UNSET:
                breaks = self._breaks(k, cut)
                if breaks and any(ax._host or ax._twins for ax in self._sharing(axis)):
                    raise ValueError(_NO_BROKEN_TWINS)
                axis.breaks = breaks
        return self

    def _limits(self, which: str, value: Any) -> tuple[float | None, float | None] | None:
        """``(lo, hi)``, where ``None`` leaves an end automatic, or both."""
        if value is None:
            return None
        name = f"{which}lim"
        if isinstance(value, str) or not hasattr(value, "__len__") or len(value) != 2:
            raise TypeError(f"{name} must be a pair (lo, hi), got {value!r}")
        lo, hi = (None if v is None else self._at(which, name, v) for v in value)
        return lo, hi

    def _breaks(self, which: str, value: Any) -> list[tuple[float, float]]:
        """``(lo, hi)``, a list of them, or ``None``, as sorted ranges."""
        if value is None:
            return []
        many = all(hasattr(v, "__len__") and not isinstance(v, str) for v in value)
        out = []
        for pair in value if many else [value]:
            if len(pair) != 2:
                raise ValueError(f"an axis break is a pair (lo, hi), got {pair!r}")
            lo, hi = sorted(self._at(which, f"{which}break", v) for v in pair)
            if not lo < hi:
                raise ValueError(f"an axis break needs lo < hi, got {pair!r}")
            out.append((lo, hi))
        return sorted(out)

    def axis(self, mode: Literal["on", "off", "equal", "auto"]) -> None:
        """``"off"`` hides the frame, ``"equal"`` makes data units equal on both axes.

        ``mode`` is one of these two.
        """
        _check.choice("mode", mode, ("on", "off", "equal", "auto"))
        if mode in ("on", "off"):
            self.set(frame=mode == "on")
        else:
            self.set(aspect=mode)

    # -- reading back -------------------------------------------------------------

    def _sharing(self, axis: Axis) -> list[Axes]:
        """The axes that hold ``axis``, not counting twins of others."""
        host = self._host or self
        others = host.figure.axes if host.figure else ()
        return [ax for ax in others if isinstance(ax, Axes) and axis in (ax.xaxis, ax.yaxis)] or [
            host
        ]

    def _view(self, axis: Axis) -> Range:
        return _frame.views_of(self._sharing(axis))[axis]

    def get_xlim(self) -> Range:
        """The x range that will be shown (autoscaled unless pinned)."""
        return self._view(self.xaxis)

    def get_ylim(self) -> Range:
        """The y range that will be shown (autoscaled unless pinned)."""
        return self._view(self.yaxis)

    def get_xlabel(self) -> Label | None:
        """The x axis label, or None."""
        return self._xside.label

    def get_ylabel(self) -> Label | None:
        """The y axis label, or None."""
        return self._yside.label

    def get_xscale(self) -> str:
        """The name of the x scale, such as ``"log"``."""
        return self.xaxis.scale.name

    def get_yscale(self) -> str:
        """The name of the y scale, such as ``"log"``."""
        return self.yaxis.scale.name

    def _drawn_ticks(self, which: str) -> Ticks:
        """The ticks of one axis as the figure shows them. How many fit depends
        on the layout, so this lays the figure out."""
        k = "xy".index(which)
        self._last_ticks = None
        if figure := self.figure or (self._host.figure if self._host else None):
            figure._render()
        if self._last_ticks is not None:
            return self._last_ticks[k]
        axis, own = ((self.xaxis, self._xside), (self.yaxis, self._yside))[k]
        ticks = axis.locate_view(self._view(axis), self.theme.unicode_minus)
        return ticks.bare() if own.bare else ticks

    def get_xticks(self) -> list[float]:
        """The major tick positions that will be drawn.

        The x tick positions that will be drawn.
        """
        return self._drawn_ticks("x").values

    def get_yticks(self) -> list[float]:
        """The y tick positions that will be drawn."""
        return self._drawn_ticks("y").values

    def get_xticklabels(self) -> list[Label]:
        """The x tick labels that will be drawn."""
        return self._drawn_ticks("x").labels

    def get_yticklabels(self) -> list[Label]:
        """The y tick labels that will be drawn."""
        return self._drawn_ticks("y").labels

    # -- related axes -------------------------------------------------------------

    def _twin(self, which: str) -> Axes:
        host = self._host or self
        if host.xaxis.breaks or host.yaxis.breaks:
            raise ValueError(_NO_BROKEN_TWINS)
        shared = getattr(host, f"{which}axis")
        if getattr(self, f"{which}axis") is not shared:
            raise ValueError(
                f"twin{which}() would share this twin's own {which} axis, which is not "
                f"supported; call twin{which}() on the original axes"
            )
        twin = Axes(self.theme, None)
        setattr(twin, f"{which}axis", shared)
        setattr(twin, f"_{which}side", getattr(host, f"_{which}side"))
        twin._host = host
        twin._cycle = host._cycle  # so that no two curves get the same color
        host._twins.append((twin, which))
        return twin

    def twinx(self) -> Axes:
        """A second y axis on the right, sharing this axes' x axis: its scale,
        limits and categories are one and the same."""
        return self._twin("x")

    def twiny(self) -> Axes:
        """A second x axis on top, sharing this axes' y axis."""
        return self._twin("y")

    def _secondary_axis(self, which: str, convert: Any, label: Label | None) -> SecondaryAxis:
        out = SecondaryAxis(self, which, convert, label)
        (self._host or self)._secondary.append(out)
        return out

    def secondary_xaxis(
        self, convert: float | Callable[[float], float], *, label: Label | None = None
    ) -> SecondaryAxis:
        """The x axis once more on top, in another unit. ``convert`` is the function
        that turns a value of the x axis into the one to show there, or a factor::

            ax.secondary_xaxis(1 / 30, label="time (s)")  # frames at 30 Hz
            ax.secondary_xaxis(lambda nm: 1239.8 / nm, label="photon energy (eV)")

        It must rise or fall all along the axis; where it does not, or has no value,
        there are no ticks. On a date axis it is given days since 1970. The result has
        a ``set`` method for the ``label`` and the ticks.
        """
        return self._secondary_axis("x", convert, label)

    def secondary_yaxis(
        self, convert: float | Callable[[float], float], *, label: Label | None = None
    ) -> SecondaryAxis:
        """The y axis once more on the right, in another unit; ``convert`` and
        ``label`` are as in `secondary_xaxis`. For data of its own, use `twinx`."""
        return self._secondary_axis("y", convert, label)

    def inset_axes(self, bounds: tuple[float, float, float, float], *, zoom: bool = False) -> Axes:
        """A small axes inside this one; ``bounds`` is ``(x, y, width, height)``
        as fractions of the plot area, from the lower left. ``zoom=True`` frames the
        part of this axes that the inset shows, and joins the two with lines."""
        host = self._host or self
        inset = Axes(self.theme, host.figure)
        inset._zoom = _check.flag("zoom", zoom)
        host._insets.append((inset, tuple(float(b) for b in bounds)))  # type: ignore[arg-type]
        return inset


@dataclass(eq=False)
class _LegendOnly(Artist):
    """An invisible artist that only contributes a legend entry."""

    key: Key

    def draw(self, canvas: Any, view: View) -> None:
        pass

    def legend_key(self) -> Key:
        return self.key


def _one(v: float) -> Any:
    return array("d", [float(v)])


def _errors(err: Any, n: int, what: str) -> tuple[Any, Any] | None:
    """The lengths of ``n`` error bars below and above their points, from one number,
    one per point, or a pair of those."""
    if err is None:
        return None
    err = data.unwrap(err)
    pair = not data.is_number(err) and len(err) == 2 and hasattr(err[0], "__len__")
    lower, upper = (data.full(v, n, what) for v in (err if pair else (err, err)))
    if any((_core.finite_range(side) or (0.0,))[0] < 0 for side in (lower, upper)):
        raise ValueError(f"{what} must not be negative: errors are lengths, not positions")
    return lower, upper


def _mask(where: Any, n: int, what: str) -> bytes | None:
    """A byte for each of ``n`` points, 0 for those where ``where`` is false or missing."""
    if where is None:
        return None
    return bytes(1 if v == v and v != 0 else 0 for v in data.full(where, n, what))


def _errors_of(err: Any, keys: list[str] | None, n: int) -> list[Any]:
    """The errors of each of ``n`` series, which may be named by ``keys``."""
    if err is None or data.is_number(err):
        return [err] * n
    if keys is not None and (isinstance(err, Mapping) or hasattr(err, "columns")):
        found = {str(k): err[k] for k in getattr(err, "columns", err)}
        if unknown := [k for k in found if k not in keys]:
            raise ValueError(f"grouped_bar(): yerr has {unknown[0]!r}, which is not in height")
        return [found.get(k) for k in keys]
    err = data.unwrap(err)
    each = list(err.T if getattr(err, "ndim", 1) == 2 else err)
    if len(each) != n:
        raise ValueError(f"grouped_bar() got yerr for {len(each)} series, not {n}")
    return each


def _vertical(orientation: str) -> bool:
    return _check.choice("orientation", orientation, ("vertical", "horizontal")) == "vertical"


def _extent(given: Any, w: int, h: int, origin: str) -> Any:
    """By default pixel centers are on integers; for ``"upper"`` the y axis runs
    downward."""
    _check.choice("origin", origin, ("upper", "lower"))
    if given is not None:
        return _check.pair("extent", given, 4)
    if origin == "upper":
        return (-0.5, w - 0.5, h - 0.5, -0.5)
    return (-0.5, w - 0.5, -0.5, h - 0.5)


def _flat(a: Any) -> Any:
    if data.is_2d(a):
        values, _, _ = data.grid(a)
        return values
    return a


def _bins(bins: Any) -> Any:
    """A number of bins, or bin edges in order."""
    if isinstance(bins, Sized):
        return data.f64(sorted(data.column(bins, "bins")))
    return _check.count("bins", bins)


def _grid_args(
    mark: str, args: tuple[Any, ...], *, cells: bool
) -> tuple[Any, Any, Any, int, int, bool]:
    """``(Z)`` or ``(x, y, Z)`` as ``(x, y, values, w, h, curvilinear)``.

    Coordinates belong to the values. If those are ``cells``, they may also be
    the edges between them, one more. On a curvilinear grid there is a pair of
    coordinates per value (or corner), row by row; 2D ``x`` and ``y`` that only
    repeat one row and one column are reduced to those.
    """
    if len(args) not in (1, 3):
        raise TypeError(f"{mark}() takes (Z) or (x, y, Z), got {len(args)} arguments")
    values, w, h = data.grid(args[-1])
    if not cells and (w < 2 or h < 2):
        raise ValueError(f"{mark}() needs a grid of at least 2x2 values, got {h}x{w}")
    x, y = args[:-1] or (range(w), range(h))
    if data.is_2d(x) and data.is_2d(y):
        (xs, nx, ny), (ys, nx2, ny2) = data.grid(x, "x"), data.grid(y, "y")
        if (nx, ny) != (nx2, ny2):
            raise ValueError(f"2D x and y need the same shape; got {ny}x{nx} and {ny2}x{nx2}")
        axes = _core.grid_axes(xs, ys, nx)
        if axes is None:
            if (nx, ny) != (w, h) and not (cells and (nx, ny) == (w + 1, h + 1)):
                raise ValueError(f"2D x and y must match the {h}x{w} values; got {ny}x{nx}")
            if cells and min(nx, ny) < 2:
                raise ValueError(f"{mark}() needs the corners of cells in a single row or column")
            return xs, ys, values, w, h, True
        xs, ys = array("d", axes[0]), array("d", axes[1])
    elif data.is_2d(x) or data.is_2d(y):
        raise ValueError(f"{mark}() needs x and y both 1D or both 2D")
    else:
        xs, ys = data.column(x, "x"), data.column(y, "y")
    out = []
    for name, c, n in (("x", xs, w), ("y", ys, h)):
        if len(c) != n and not (cells and len(c) == n + 1):
            edges = f" (or {n + 1} edges)" if cells else ""
            raise ValueError(
                f"{name} must have {n} values{edges} to match the {h}x{w} grid, got {len(c)}"
            )
        steps = [b - a for a, b in pairwise(c)]
        up = not steps or steps[0] > 0
        if not all(0 < (s if up else -s) < math.inf for s in steps) or not all(
            map(math.isfinite, c[:1])
        ):
            raise ValueError(f"{name} must be finite and strictly increasing or decreasing")
        out.append(data.f64([c[0] - 0.5, c[0] + 0.5]) if cells and len(c) == 1 else c)
    return out[0], out[1], values, w, h, False


def _rgb_image(z: Any, alpha: float) -> tuple[bytes, int, int] | None:
    """``(rgba, w, h)`` if ``z`` is an ``(h, w, 3|4)`` image, else None. Pixels
    with a missing channel are transparent."""
    z = data.unwrap(z)
    if getattr(z, "shape", None) is not None:
        if len(z.shape) != 3:
            return None
        import numpy as np

        z = np.ma.asarray(z)
        h, w, c = z.shape
        _check_channels(c)
        whole = z.dtype.kind in "iu"
        if whole and z.count() and (z.min() < 0 or z.max() > 255):
            raise ValueError(_RGB_RANGE)
        px = z.astype(float).filled(math.nan) * (1.0 if whole else 255.0)
        out = np.full((h, w, 4), 255.0)
        out[..., :c] = px.clip(0, 255)
        out[..., 3] *= alpha
        out[np.isnan(out).any(-1)] = 0.0
        return np.rint(out).astype("uint8").tobytes(), w, h
    try:
        first = z[0][0]
    except (TypeError, IndexError):
        return None
    if not hasattr(first, "__len__"):
        return None
    h, w, c = len(z), len(z[0]), len(first)
    _check_channels(c)
    if any(len(row) != w or any(len(px) != c for px in row) for row in z):
        raise ValueError("every row of an RGB image needs as many pixels, of as many channels")
    whole = all(type(v) is not bool and isinstance(v, Integral) for r in z for px in r for v in px)
    if whole and not all(0 <= v <= 255 for r in z for px in r for v in px):
        raise ValueError(_RGB_RANGE)
    k = 1.0 if whole else 255.0
    buf = bytearray()
    for row in z:
        for px in row:
            if any(v != v for v in px):
                buf += bytes(4)
                continue
            level = [min(255.0, max(0.0, v * k)) for v in px] + [255.0] * (4 - c)
            level[3] *= alpha
            buf += bytes(round(v) for v in level)
    return bytes(buf), w, h


_RGB_RANGE = "the integers of an RGB image must be 0 to 255; scale other data to floats from 0 to 1"


def _check_channels(c: int) -> None:
    if c not in (3, 4):
        raise ValueError(f"an RGB image needs 3 or 4 channels, got {c}")
