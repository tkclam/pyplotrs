"""Artists: the marks drawn inside an axes.

Plotting methods such as ``Axes.line`` create these and return them, so a mark
can be adjusted after the fact, with the names and values the method takes::

    ln = ax.line(x, y)
    ln.color = "C3"
    ln.remove()

Each artist reports the data range it covers (for autoscaling), draws itself,
and describes its legend key.
"""

from __future__ import annotations

import functools
import math
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field, fields, replace
from itertools import pairwise
from types import NoneType
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Generic,
    Literal,
    TypeVar,
    get_args,
    get_origin,
    get_type_hints,
)

from . import _check, _core, _hints, _inline
from . import colormaps as _colormaps
from . import norms as _norms
from ._canvas import (
    NO_LINE,
    Canvas,
    HAlign,
    Style,
    VAlign,
    Weight,
    check_linestyle,
    check_marker,
    dash,
)
from ._data import Array, column, f64, minus, plus, union
from ._data import sizes as data_sizes
from .colormaps import Colormap
from .colors import RGBA, ColorLike, with_alpha
from .norms import Norm
from .text import Label, as_label

if TYPE_CHECKING:
    from .scales import Scale

Range = tuple[float, float]

BLACK: Any = (0, 0, 0, 255)
NONE: Any = None  # typed so that attributes keep their own type

if TYPE_CHECKING:
    # Attributes that read as one type and can be set with any spelling of it.
    class ColorAttr:
        def __get__(self, mark: Any, cls: Any = None) -> RGBA: ...
        def __set__(self, mark: Any, value: ColorLike) -> None: ...

    class OptionalColorAttr:
        def __get__(self, mark: Any, cls: Any = None) -> RGBA | None: ...
        def __set__(self, mark: Any, value: ColorLike | None) -> None: ...

    class CmapAttr:
        def __get__(self, mark: Any, cls: Any = None) -> Colormap: ...
        def __set__(self, mark: Any, value: Colormap | str | None) -> None: ...

    class NormAttr:
        def __get__(self, mark: Any, cls: Any = None) -> Norm: ...
        def __set__(self, mark: Any, value: Norm | str | None) -> None: ...
else:
    ColorAttr, OptionalColorAttr, CmapAttr, NormAttr = RGBA, RGBA | None, Colormap, Norm


@dataclass
class View:
    """What an artist needs to draw: the data-to-device transform and the plot
    rectangle (device points, y down)."""

    tf: _core.Transform
    x: float
    y: float
    w: float
    h: float
    xlim: Range
    ylim: Range
    #: Where clipped marks are cut off, if not the plot rectangle (one piece
    #: of a broken axes).
    clip: tuple[float, float, float, float] | None = None

    def fx(self, frac: float) -> float:
        """Device x of an axes fraction (0 = left)."""
        return self.x + frac * self.w

    def fy(self, frac: float) -> float:
        """Device y of an axes fraction (0 = bottom)."""
        return self.y + (1.0 - frac) * self.h


@dataclass
class Key:
    """How a legend entry is drawn."""

    kind: Literal["line", "marker", "patch", "errorbar"]
    color: RGBA
    linewidth: float = 1.2
    linestyle: str = "solid"
    marker: str | None = None
    markersize: float = 5.0
    edgecolor: RGBA | None = None


def _range(values: Array, scale: Scale) -> Range | None:
    return _core.finite_range(values, scale.code) if len(values) else None


def _point_ranges(
    xs: Array, ys: Array, xscale: Scale, yscale: Scale
) -> tuple[Range | None, Range | None]:
    """The ranges of the points that are drawn: those the axes can show."""
    return _core.point_ranges(xs, ys, xscale.code, yscale.code) or (None, None)


def _ranges(scale: Scale, *columns: Array) -> Range | None:
    out = None
    for c in columns:
        out = union(out, _range(c, scale))
    return out


def _sample(n: int, k: int = 300) -> range:
    return range(0, n, max(1, n // k))


Check = Callable[[str, Any], Any]


def _linestyle(name: str, value: Any) -> str:
    if value is None:
        raise ValueError(f"{name} must be a line style, or 'none' for no line, got None")
    return check_linestyle(value)


def _marker(name: str, value: Any) -> str:
    if value in NO_LINE:
        raise ValueError(f"{name} must be a marker, or None for no marker, got {value!r}")
    return check_marker(value) or "o"


#: The check for an attribute with this name, whatever mark has it.
_BY_NAME = {**_check.BY_NAME, "linestyle": _linestyle, "marker": _marker}


def _check_for(name: str, hint: Any) -> Check | type | None:
    """How a field is checked: a function, or `RGBA`, `Colormap` or `Norm`,
    which take more than the value to resolve. ``None`` if it cannot be set."""
    if name in _BY_NAME and hint is not int:
        return _BY_NAME[name]
    for kind in (RGBA, Colormap, Norm):
        if hint == kind:
            return kind
    if hint == Label:
        return lambda name, value: as_label(value)
    if get_origin(hint) is Literal:
        return lambda name, value: _check.choice(name, value, get_args(hint))
    if get_origin(hint) is tuple and set(get_args(hint)) == {float}:
        return lambda name, value: _check.pair(name, value, len(get_args(hint)))
    return {float: _check.number, bool: _check.flag, Any: column_check}.get(hint)


def column_check(name: str, value: Any) -> Array:
    return column(value, name)


@functools.cache
def _attributes(cls: type[Artist]) -> dict[str, tuple[Any, bool]]:
    """The check for each attribute of a mark, and whether it may be ``None``."""
    out, hints = {}, get_type_hints(cls)
    for f in fields(cls):
        name, hint = f.name, hints[f.name]
        if name in cls._FIXED:
            continue
        optional = hint is not Any and NoneType in get_args(hint)
        kinds = [a for a in get_args(hint) if a is not NoneType] if optional else [hint]
        if hint == Label | None:
            kinds = [Label]
        check = _check_for(name, kinds[0])
        if check is not None:
            out[name] = (check, optional)
    return out


@functools.cache
def _options(cls: type[Artist]) -> list[tuple[str, Check, Any]]:
    """The attributes to check when a mark is made, with their defaults, which
    are fine: those that hold an option as it was passed, and not a color or a
    column that is already resolved."""
    return [
        (name, check, None if optional else getattr(cls, name, None))
        for name, (check, optional) in _attributes(cls).items()
        if check not in (RGBA, Colormap, Norm, column_check)
    ]


def _fading(old: float, new: float) -> bytes:
    """The opacity (0-255) that each opacity becomes when `Artist.alpha`, which
    is part of it, goes from ``old`` to ``new``."""
    opaque = with_alpha(BLACK, old)[3]
    own = (255 if a == opaque else min(255, a / old) if old else 255 for a in range(256))
    return bytes(round(a * new) for a in own)


def _faded(color: RGBA, table: bytes) -> RGBA:
    return (color[0], color[1], color[2], table[color[3]])


@dataclass(eq=False)
class Artist:
    """Base class for marks.

    Once a mark is on an axes, its attributes accept what the plotting method
    does (``mark.color = "red"``) and anything else raises.
    """

    label: Label | None = field(default=None, kw_only=True)
    #: Opacity; already part of `color`.
    alpha: float = field(default=1.0, kw_only=True)
    zorder: float = field(default=0.0, kw_only=True)
    #: Clip to the plot area.
    clip: bool = field(default=True, kw_only=True)
    #: Hold it as pixels in PDF and SVG files, which keeps them small if it has very
    #: many points. ``save(dpi=...)`` says how fine. In 3D axes, where marks hide parts
    #: of each other, one such mark makes pixels of all.
    rasterized: bool = field(default=False, kw_only=True)

    #: Attributes that are used up when the mark is made.
    _FIXED: ClassVar[frozenset[str]] = frozenset()
    #: The axes the mark is on. Until it is, attributes are set unchecked.
    _axes = NONE
    #: Whether the edge has the color of the fill, at full strength.
    _edge_follows: ClassVar[bool] = False
    #: Marks that were added along with this one (a pie's labels).
    _others: ClassVar[Sequence[Artist]] = ()

    def _place(self, axes: Any) -> None:
        """Check the options and tie the mark to its axes."""
        own = vars(self)
        for name, check, default in _options(type(self)):
            value = own[name]
            if value is not default:
                own[name] = check(name, value)
        own["_axes"] = axes

    if not TYPE_CHECKING:  # so that a type checker still finds a typo

        def __setattr__(self, name: str, value: Any) -> None:
            if (
                self._axes is not None
                and name[:1] != "_"
                and not isinstance(getattr(type(self), name, None), Shared)  # checked by the parts
            ):
                if name == "size" and "sizes" in vars(self):
                    value, vars(self)["sizes"] = data_sizes(value, len(self.xs))
                value = self._resolve(name, value)
                if name == "alpha":
                    table = _fading(self.alpha, value)
                    object.__setattr__(self, name, value)
                    self._fade(table)
                elif name == "color":
                    self._unmap()
                    if self._edge_follows:
                        object.__setattr__(self, "edgecolor", value)
                    value = None if value is None else with_alpha(value, self.alpha)
            object.__setattr__(self, name, value)

    def _resolve(self, name: str, value: Any) -> Any:
        """``value`` as the attribute ``name`` holds it."""
        kind = type(self).__name__
        known = _attributes(type(self))
        if name not in known:
            if any(name == f.name for f in fields(self)):
                raise AttributeError(
                    f"the {name} of {kind} cannot be changed; remove() it and plot again"
                )
            raise AttributeError(self._unknown(name))
        check, optional = known[name]
        if value is None and optional:
            return None
        if check is RGBA:
            return self._axes.theme.color(value)
        if check in (Colormap, Norm):
            if getattr(self, "cmap", None) is None:
                raise AttributeError(f"this {kind} is not colored by value, so it has no {name}")
            if check is Colormap:
                return _colormaps.get(self._axes.theme.cmap if value is None else value)
            colored: Any = self
            bands = isinstance(colored, FilledContours)
            return _norms.get(value).autoscale(f64(colored.levels) if bands else colored._mapped)
        value = check(name, value)
        if check is column_check and len(value) != len(getattr(self, name)):
            raise ValueError(
                f"{name} must keep its {len(getattr(self, name))} values, got {len(value)}; "
                "to plot more or fewer, remove() the mark and plot again"
            )
        return value

    if not TYPE_CHECKING:

        def __getattr__(self, name: str) -> Any:
            if name[:1] == "_":
                raise AttributeError(f"{type(self).__name__!r} object has no attribute {name!r}")
            raise AttributeError(self._unknown(name))

    def _unknown(self, name: str) -> str:
        """What to say about an attribute that marks of this kind do not have."""
        text = f"{type(self).__name__} has no attribute {name!r}"
        if name in _hints.MARK:
            return f"{text}; {_hints.MARK[name]}"
        names = sorted(n for n in _attributes(type(self)) if n in vars(self))
        verb, _, option = name.partition("_")
        ours = _hints.suggest(option, names) if verb in ("get", "set") and option else None
        if ours:
            return f"{text}; " + (f"assign to {ours}" if verb == "set" else f"it is {ours}")
        meant = _hints.suggest(name, names)
        return f"{text}; did you mean {meant!r}?" if meant else f"{text}; it has {', '.join(names)}"

    def _fade(self, table: bytes) -> None:
        """Change the opacity of the colors, as given by `_fading`."""
        own = vars(self)
        if "color" in own and own["color"] is None and "fills" not in own:
            own["color"] = self._axes.theme.text_color  # what no color means for text
        color = own.get("color")
        if color is not None:
            own["color"] = _faded(color, table)
        for name in ("fills", "rgba"):
            if own.get(name) is not None:
                pixels = bytearray(own[name])
                pixels[3::4] = pixels[3::4].translate(table)
                own[name] = bytes(pixels)

    def _unmap(self) -> None:
        """Forget the colors of single points or bars: one color is wanted."""
        self._axes._drop_colorbars({self})
        vars(self).update({k: None for k in ("fills", "values") if k in vars(self)})

    def remove(self) -> None:
        """Take the mark off its axes, with its legend entry and colorbar."""
        if self._axes is None or self not in self._axes._artists:
            raise ValueError(f"this {type(self).__name__} is not on an axes, or is part of a mark")
        self._axes._drop({self, *self._others})
        self._axes = NONE

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        """The data range covered on each axis (``None`` if it covers none)."""
        return None, None

    def sticky(self, xscale: Scale, yscale: Scale) -> tuple[list[float], list[float]]:
        """Values the mark rests on (a bar's base): autoscale margins stop there."""
        return [], []

    def draw(self, canvas: Canvas, view: View) -> None:
        raise NotImplementedError

    def legend_key(self) -> Key | None:
        return None

    def footprint(self) -> tuple[list[float], list[float]]:
        """A sample of data points this mark covers, for legend placement."""
        return [], []

    def peak(self, lo: float, hi: float) -> float | None:
        """The highest y this mark reaches over x in ``lo..hi`` (``None`` if
        it has nothing there). Brackets use it to sit above the data."""
        xs, ys = self.footprint()
        return _peak(xs, ys, lo, hi)


def _peak(xs: Any, ys: Any, lo: float, hi: float) -> float | None:
    return _core.peak(f64(xs), f64(ys), lo, hi) if len(xs) else None


def _highest(*values: float | None) -> float | None:
    return max((v for v in values if v is not None), default=None)


class Mappable:
    """A mark colored through a colormap; pass it to ``Figure.colorbar``."""

    cmap: CmapAttr
    norm: NormAttr
    alpha: float
    values: Any

    @property
    def _mapped(self) -> Array:
        """The values that ``cmap`` colors."""
        return self.values


# -- lines and points --------------------------------------------------------------


@dataclass(eq=False)
class Line(Artist, Mappable):
    xs: Array = field(repr=False)
    ys: Array = field(repr=False)
    color: ColorAttr = BLACK
    linewidth: float = 1.2
    linestyle: str = "solid"
    marker: str | None = None
    markersize: float = 5.0
    simplify: bool = True
    #: Per-point values colored through `cmap` and `norm` (optional).
    values: Array | None = field(default=None, repr=False)
    cmap: CmapAttr = NONE
    norm: NormAttr = NONE

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        return _point_ranges(self.xs, self.ys, xscale, yscale)

    def draw(self, canvas: Canvas, view: View) -> None:
        if self.values is not None and self.cmap is not None and self.norm is not None:
            self._draw_mapped(canvas, view, self.cmap, self.norm, self.values)
            return
        if self.linestyle not in NO_LINE and len(self.xs) >= 2:
            canvas.path(
                self.xs,
                self.ys,
                view.tf,
                stroke=self.color,
                width=self.linewidth,
                dash=dash(self.linestyle, self.linewidth),
                cap="round",
                join="round",
                simplify=0.1 if self.simplify else None,
            )
        if self.marker:
            canvas.markers(
                self.xs, self.ys, view.tf, marker=self.marker, size=self.markersize, fill=self.color
            )

    def _draw_mapped(
        self, canvas: Canvas, view: View, cmap: Colormap, norm: Norm, values: Array
    ) -> None:
        if self.linestyle not in NO_LINE and len(self.xs) >= 2:
            at, lo, hi, code = norm.encode(values, line=True)
            canvas.colored_line(
                self.xs,
                self.ys,
                at,
                cmap.lut(self.alpha),
                lo,
                hi,
                view.tf,
                norm=code,
                nearest=norm.discrete,
                width=self.linewidth,
                dash=dash(self.linestyle, self.linewidth),
                simplify=0.1 if self.simplify else None,
            )
        if self.marker:
            canvas.markers(
                self.xs,
                self.ys,
                view.tf,
                marker=self.marker,
                size=self.markersize,
                fill=self.color,
                fills=norm.colors(values, cmap, self.alpha),
            )

    def legend_key(self) -> Key:
        return Key("line", self.color, self.linewidth, self.linestyle, self.marker, self.markersize)

    def footprint(self) -> tuple[list[float], list[float]]:
        idx = _sample(len(self.xs))
        return [self.xs[i] for i in idx], [self.ys[i] for i in idx]

    def peak(self, lo: float, hi: float) -> float | None:
        return _peak(self.xs, self.ys, lo, hi)


@dataclass(eq=False)
class Scatter(Artist, Mappable):
    xs: Array = field(repr=False)
    ys: Array = field(repr=False)
    color: ColorAttr = BLACK
    size: float = 5.0
    marker: str = "o"
    edgecolor: OptionalColorAttr = NONE
    edgewidth: float = 1.0
    #: Per-point values colored through `cmap` and `norm` (optional).
    values: Array | None = field(default=None, repr=False)
    cmap: CmapAttr = NONE
    norm: NormAttr = NONE
    #: The size of each marker, instead of `size` (optional).
    sizes: Array | None = field(default=None, repr=False)
    #: The RGBA bytes of each marker, instead of `color` (optional).
    fills: bytes | None = field(default=None, repr=False)

    _FIXED = frozenset({"sizes", "fills"})

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        return _point_ranges(self.xs, self.ys, xscale, yscale)

    def draw(self, canvas: Canvas, view: View) -> None:
        fills = self.fills
        if self.values is not None and self.cmap is not None and self.norm is not None:
            fills = self.norm.colors(self.values, self.cmap, self.alpha)
        canvas.markers(
            self.xs,
            self.ys,
            view.tf,
            marker=self.marker,
            size=self.size if self.sizes is None else self.sizes,
            fill=self.color,
            fills=fills,
            edge=self.edgecolor,
            edge_width=self.edgewidth,
        )

    def legend_key(self) -> Key:
        return Key(
            "marker", self.color, marker=self.marker, markersize=self.size, edgecolor=self.edgecolor
        )

    footprint = Line.footprint  # type: ignore[assignment]
    peak = Line.peak  # type: ignore[assignment]


@dataclass(eq=False)
class Segments(Artist):
    """Independent straight segments (``hlines``, ``vlines``, ``eventplot``)."""

    x0: Array = field(repr=False)
    y0: Array = field(repr=False)
    x1: Array = field(repr=False)
    y1: Array = field(repr=False)
    color: ColorAttr = BLACK
    linewidth: float = 1.0
    linestyle: str = "solid"

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        return _ranges(xscale, self.x0, self.x1), _ranges(yscale, self.y0, self.y1)

    def draw(self, canvas: Canvas, view: View) -> None:
        if self.linestyle in NO_LINE:
            return
        canvas.segments(
            self.x0,
            self.y0,
            self.x1,
            self.y1,
            view.tf,
            color=self.color,
            width=self.linewidth,
            dash=dash(self.linestyle, self.linewidth),
        )

    def legend_key(self) -> Key:
        return Key("line", self.color, self.linewidth, self.linestyle)

    def footprint(self) -> tuple[list[float], list[float]]:
        idx = _sample(len(self.x0))
        xs = [(self.x0[i] + self.x1[i]) / 2 for i in idx]
        return xs, [(self.y0[i] + self.y1[i]) / 2 for i in idx]


# -- areas -------------------------------------------------------------------------


@dataclass(eq=False)
class Rects(Artist):
    """Axis-aligned rectangles from ``(x0, y0)`` to ``(x1, y1)``: bars,
    histogram bins, mesh cells."""

    x0: Array = field(repr=False)
    y0: Array = field(repr=False)
    x1: Array = field(repr=False)
    y1: Array = field(repr=False)
    color: ColorAttr = BLACK
    edgecolor: OptionalColorAttr = NONE
    edgewidth: float = 0.75
    hatch: str | None = None
    #: Per-rectangle RGBA bytes, overriding `color`.
    fills: bytes | None = field(default=None, repr=False)
    #: Close the seams between rectangles that share edges (a mesh).
    sealed: bool = False
    #: The lengths of an error bar below and above the end of each bar.
    err: tuple[Array, Array] | None = field(default=None, repr=False)
    #: Of the error bars; by default one that shows on the bars and beside them.
    errorcolor: OptionalColorAttr = NONE
    errorwidth: float = 1.0
    capsize: float = 2.0
    #: Whether the bars run along y.
    upright: bool = field(default=True, repr=False)
    sticky_x: list[float] = field(default_factory=list, repr=False)
    sticky_y: list[float] = field(default_factory=list, repr=False)

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        ends = self._error_ends() if self.err else ()
        xs, ys = ((), ends) if self.upright else (ends, ())
        return _ranges(xscale, self.x0, self.x1, *xs), _ranges(yscale, self.y0, self.y1, *ys)

    def _error_ends(self) -> tuple[Array, Array]:
        assert self.err
        tips = self.y1 if self.upright else self.x1
        return minus(tips, self.err[0]), plus(tips, self.err[1])

    def _draw_errors(self, canvas: Canvas, view: View) -> None:
        lo, hi = self._error_ends()
        n, upright = len(lo), self.upright
        sides = (self.x0, self.x1) if upright else (self.y0, self.y1)
        at = f64([(a + b) / 2 for a, b in zip(*sides, strict=True)])
        # By its color, the error bars that have it.
        inks: dict[RGBA, list[int]] = {}
        for i in range(n):
            fill = self.color
            if self.fills is not None:
                r, g, b, a = self.fills[4 * i : 4 * i + 4]
                fill = (r, g, b, a)
            ink = self.errorcolor or canvas.theme.ink_across(fill)
            inks.setdefault(ink, []).append(i)
        width = self.errorwidth
        for ink, which in inks.items():
            at_, lo_, hi_ = (
                c if len(which) == n else f64([c[i] for i in which]) for c in (at, lo, hi)
            )
            lines = (at_, lo_, at_, hi_) if upright else (lo_, at_, hi_, at_)
            canvas.segments(*lines, view.tf, color=ink, width=width)
            if self.capsize > 0:
                canvas.caps(
                    *lines, view.tf, half=self.capsize, vertical=upright, color=ink, width=width
                )

    def sticky(self, xscale: Scale, yscale: Scale) -> tuple[list[float], list[float]]:
        return self.sticky_x, self.sticky_y

    def draw(self, canvas: Canvas, view: View) -> None:
        canvas.rects(
            self.x0,
            self.y0,
            self.x1,
            self.y1,
            view.tf,
            fill=self.color,
            fills=self.fills,
            stroke=self.edgecolor,
            width=self.edgewidth,
            sealed=self.sealed,
        )
        if self.hatch:
            ink = self.edgecolor or canvas.theme.text_color
            for i in range(len(self.x0)):
                a = view.tf.corner(self.x0[i], self.y0[i])
                b = view.tf.corner(self.x1[i], self.y1[i])
                if a and b:
                    canvas.hatch(*a, *b, self.hatch, ink, max(self.edgewidth * 0.5, 0.5))
        if self.err:
            self._draw_errors(canvas, view)

    def legend_key(self) -> Key:
        return Key("patch", self.color, edgecolor=self.edgecolor)

    def peak(self, lo: float, hi: float) -> float | None:
        x0, x1, y0, y1 = self.x0, self.x1, self.y0, self.y1
        if self.err and self.upright:
            y1 = f64(
                [max(a, b) if b == b else a for a, b in zip(y1, self._error_ends()[1], strict=True)]
            )
        tops = [
            max(y0[i], y1[i])
            for i in range(len(x0))
            if min(x0[i], x1[i]) <= hi and max(x0[i], x1[i]) >= lo
        ]
        return _highest(*(t for t in tops if math.isfinite(t)))

    def footprint(self) -> tuple[list[float], list[float]]:
        xs, ys = [], []
        for i in _sample(len(self.x0), 100):
            for fx in (0.0, 0.5, 1.0):
                for fy in (0.0, 0.5, 1.0):
                    xs.append(self.x0[i] + (self.x1[i] - self.x0[i]) * fx)
                    ys.append(self.y0[i] + (self.y1[i] - self.y0[i]) * fy)
            for ends in self._error_ends() if self.err else ():
                xs.append((self.x0[i] + self.x1[i]) / 2 if self.upright else ends[i])
                ys.append(ends[i] if self.upright else (self.y0[i] + self.y1[i]) / 2)
        return xs, ys


@dataclass(eq=False)
class Band(Artist):
    """The region between ``lo`` and ``hi`` along ``seq`` (``fill_between``).
    With ``vertical``, ``seq`` runs along y."""

    seq: Array = field(repr=False)
    lo: Array = field(repr=False)
    hi: Array = field(repr=False)
    color: ColorAttr = BLACK
    vertical: bool = False
    sticky_values: list[float] = field(default_factory=list, repr=False)
    #: A byte for each point, 0 where the region is left out.
    shown: bytes | None = field(default=None, repr=False)

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        along = _range(self.seq, yscale if self.vertical else xscale)
        lo, hi = self.lo, self.hi
        if self.shown is not None:
            lo, hi = (
                f64([v if on else math.nan for v, on in zip(side, self.shown, strict=True)])
                for side in (lo, hi)
            )
        across = _ranges(xscale if self.vertical else yscale, lo, hi)
        return (across, along) if self.vertical else (along, across)

    def sticky(self, xscale: Scale, yscale: Scale) -> tuple[list[float], list[float]]:
        return (self.sticky_values, []) if self.vertical else ([], self.sticky_values)

    def draw(self, canvas: Canvas, view: View) -> None:
        look = {"fill": self.color, "swap": self.vertical, "shown": self.shown}
        canvas.band(self.seq, self.lo, self.hi, view.tf, **look)

    def legend_key(self) -> Key:
        return Key("patch", self.color)

    def footprint(self) -> tuple[list[float], list[float]]:
        idx = [i for i in _sample(len(self.seq), 100) if self.shown is None or self.shown[i]]
        s = [self.seq[i] for i in idx] * 3
        v = (
            [self.lo[i] for i in idx]
            + [self.hi[i] for i in idx]
            + [(self.lo[i] + self.hi[i]) / 2 for i in idx]
        )
        return (v, s) if self.vertical else (s, v)


@dataclass(eq=False)
class Polygons(Artist):
    """Closed polygons; polygon ``k`` takes the next ``counts[k]`` vertices."""

    xs: Array = field(repr=False)
    ys: Array = field(repr=False)
    counts: list[int] = field(repr=False)
    color: OptionalColorAttr = BLACK
    edgecolor: OptionalColorAttr = NONE
    edgewidth: float = 1.0
    linestyle: str = "solid"
    hatch: str | None = None
    fills: bytes | None = field(default=None, repr=False)
    #: Close the seams between polygons that share edges.
    sealed: bool = False

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        return _point_ranges(self.xs, self.ys, xscale, yscale)

    def _fills(self) -> bytes | None:
        return self.fills

    def draw(self, canvas: Canvas, view: View) -> None:
        edge = None if self.linestyle in NO_LINE else self.edgecolor
        canvas.polygons(
            self.xs,
            self.ys,
            self.counts,
            view.tf,
            fill=self.color,
            fills=self._fills(),
            stroke=edge,
            width=self.edgewidth,
            dash=dash(self.linestyle, self.edgewidth) if edge else None,
            sealed=self.sealed,
        )
        if self.hatch:
            start = 0
            for n in self.counts:
                xs, ys = self.xs[start : start + n], self.ys[start : start + n]
                start += n
                pts = [p for x, y in zip(xs, ys, strict=True) if (p := view.tf.corner(x, y))]
                if not n or len(pts) < n:  # a missing vertex: no polygon
                    continue
                dx, dy = [p[0] for p in pts], [p[1] for p in pts]
                canvas.hatch(
                    min(dx),
                    min(dy),
                    max(dx),
                    max(dy),
                    self.hatch,
                    self.edgecolor or canvas.theme.text_color,
                    outline=(dx, dy),
                )

    def legend_key(self) -> Key:
        return Key("patch", self.color or (0, 0, 0, 0), edgecolor=self.edgecolor)

    def footprint(self) -> tuple[list[float], list[float]]:
        """Vertices plus points between each vertex and its polygon's center."""
        xs, ys, start = [], [], 0
        step = max(1, len(self.xs) // 300)
        for n in self.counts:
            px, py = self.xs[start : start + n], self.ys[start : start + n]
            start += n
            if not n:
                continue
            cx, cy = sum(px) / n, sum(py) / n
            for i in range(0, n, step):
                for f in (1.0, 0.66, 0.33):
                    xs.append(cx + (px[i] - cx) * f)
                    ys.append(cy + (py[i] - cy) * f)
        return xs, ys


# -- fields ------------------------------------------------------------------------


def _shown(artist: Artist, canvas: Canvas, view: View) -> tuple[float, float, float, float]:
    """The part ``(x, y, w, h)`` of the page where ``artist`` can be seen."""
    if artist.clip:
        return view.clip or (view.x, view.y, view.w, view.h)
    return 0.0, 0.0, canvas.width, canvas.height


@dataclass(eq=False)
class Histogram(Rects):
    """Bars that touch. They are drawn as one shape, so that no seam shows
    between them; ``separate`` sets wide ones apart with a thin line."""

    separate: bool = True

    def draw(self, canvas: Canvas, view: View) -> None:
        if self.edgecolor or self.fills or self.hatch:
            super().draw(canvas, view)
            return
        canvas.bars(
            self.x0,
            self.y0,
            self.x1,
            self.y1,
            view.tf,
            view=_shown(self, canvas, view),
            fill=self.color,
            separator=canvas.theme.background if self.separate else None,
        )


@dataclass(eq=False)
class Hexagons(Polygons, Mappable):
    """Hexagonal bins, colored by the count in ``values``."""

    values: Array | None = field(default=None, repr=False)
    cmap: CmapAttr = NONE
    norm: NormAttr = NONE

    def _fills(self) -> bytes | None:
        if self.values is None:
            return self.fills
        return self.norm.colors(self.values, self.cmap, self.alpha)


def _edges(lo: float, hi: float, n: int) -> Array:
    return f64([lo + (hi - lo) * i / n for i in range(n)] + [hi])


@dataclass(eq=False)
class RGBImage(Artist):
    """An RGBA image (``width * height * 4`` bytes, row 0 first) covering ``extent``
    (``x0, x1, y0, y1``). Row 0 is at ``y1`` when ``origin="upper"``, at ``y0``
    when ``"lower"``."""

    rgba: bytes = field(repr=False)
    width: int = 0
    height: int = 0
    extent: tuple[float, float, float, float] = (0.0, 1.0, 0.0, 1.0)
    origin: Literal["upper", "lower"] = "upper"
    #: Never average neighboring pixels: for maps of classes.
    nearest: bool = False

    def edges(self) -> tuple[Array, Array]:
        """The edges of the columns and rows of pixels."""
        x0, x1, y0, y1 = self.extent
        if self.origin == "upper":
            y0, y1 = y1, y0
        return _edges(x0, x1, self.width), _edges(y0, y1, self.height)

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        xs, ys = self.edges()
        return _range(xs, xscale), _range(ys, yscale)

    def sticky(self, xscale: Scale, yscale: Scale) -> tuple[list[float], list[float]]:
        x0, x1, y0, y1 = self.extent
        return [x0, x1], [y0, y1]

    def draw(self, canvas: Canvas, view: View) -> None:
        canvas.image(
            self.rgba,
            self.width,
            self.height,
            *self.edges(),
            view.tf,
            view=_shown(self, canvas, view),
            nearest=self.nearest,
        )


@dataclass(eq=False)
class Mesh(Artist, Mappable):
    """A grid of values drawn as colored cells. ``xs`` and ``ys`` are the edges
    of its columns and rows, or their centers; if ``curvilinear``, the corners
    or centers of all the cells, row by row."""

    values: Array = field(repr=False)
    width: int
    height: int
    xs: Array = field(repr=False)
    ys: Array = field(repr=False)
    cmap: CmapAttr = NONE
    norm: NormAttr = NONE
    curvilinear: bool = False
    edgecolor: OptionalColorAttr = NONE
    edgewidth: float = 0.5

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        def reach(values: Array, n: int, scale: Scale) -> Range | None:
            if len(values) != (self.width * self.height if self.curvilinear else n):
                return _range(values, scale)
            # Centers: how far their cells reach depends on the scale.
            row = self.width if self.curvilinear else n
            span = _core.cell_span(values, row, scale.code)
            return span and (scale.inverse(span[0]), scale.inverse(span[1]))

        return reach(self.xs, self.width, xscale), reach(self.ys, self.height, yscale)

    def sticky(self, xscale: Scale, yscale: Scale) -> tuple[list[float], list[float]]:
        x, y = self.limits(xscale, yscale)
        return list(x or ()), list(y or ())

    def draw(self, canvas: Canvas, view: View) -> None:
        values, lo, hi, code = self.norm.encode(self.values)
        canvas.colormapped_image(
            values,
            self.width,
            self.height,
            self.xs,
            self.ys,
            self.cmap.lut(self.alpha),
            lo,
            hi,
            view.tf,
            view=_shown(self, canvas, view),
            norm=code,
            nearest=self.norm.discrete,
            edge=self.edgecolor,
            edge_width=self.edgewidth,
        )

    def legend_key(self) -> Key:
        return Key("patch", self.cmap(0.5))


@dataclass(eq=False)
class Image(Artist, Mappable):
    """A grid of values colormapped into an image covering ``extent``, placed
    like an `RGBImage`."""

    values: Array = field(repr=False)
    width: int = 0
    height: int = 0
    extent: tuple[float, float, float, float] = (0.0, 1.0, 0.0, 1.0)
    cmap: CmapAttr = NONE
    norm: NormAttr = NONE
    origin: Literal["upper", "lower"] = "upper"
    #: Never average neighboring pixels: for maps of classes.
    nearest: bool = False

    edges = RGBImage.edges
    limits = RGBImage.limits
    sticky = RGBImage.sticky
    legend_key = Mesh.legend_key

    def draw(self, canvas: Canvas, view: View) -> None:
        values, lo, hi, code = self.norm.encode(self.values)
        canvas.colormapped_image(
            values,
            self.width,
            self.height,
            *self.edges(),
            self.cmap.lut(self.alpha),
            lo,
            hi,
            view.tf,
            view=_shown(self, canvas, view),
            norm=code,
            nearest=self.nearest or self.norm.discrete,
        )


@dataclass(eq=False)
class FilledContours(Artist, Mappable):
    """The bands between neighboring ``levels`` of a grid of values, one color
    each. ``xs`` and ``ys`` hold a coordinate per column and row or, for a
    curvilinear grid, per value."""

    values: Array = field(repr=False)
    width: int
    height: int
    xs: Array = field(repr=False)
    ys: Array = field(repr=False)
    levels: list[float] = field(default_factory=list)
    cmap: CmapAttr = NONE
    norm: NormAttr = NONE

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        return _range(self.xs, xscale), _range(self.ys, yscale)

    def sticky(self, xscale: Scale, yscale: Scale) -> tuple[list[float], list[float]]:
        x, y = self.limits(xscale, yscale)
        return list(x or ()), list(y or ())

    def positions(self) -> list[float]:
        """Where each band is on the colormap: in the middle of its two levels."""
        norm = self.norm

        def middle(a: float, b: float) -> float:
            p = math.nan if norm.discrete else (norm(a) + norm(b)) / 2
            return norm((a + b) / 2) if math.isnan(p) else p

        return [middle(a, b) for a, b in pairwise(self.levels)]

    def draw(self, canvas: Canvas, view: View) -> None:
        # The bands overlap, so they turn translucent together.
        with canvas.group(opacity=self.alpha) if self.alpha < 1 else nullcontext():
            canvas.contour_bands(
                self.values,
                self.width,
                self.height,
                self.xs,
                self.ys,
                f64(self.levels),
                Norm(0, 1).colors(f64(self.positions()), self.cmap),
                view.tf,
                view=_shown(self, canvas, view),
            )

    def legend_key(self) -> Key:
        return Key("patch", with_alpha(self.cmap(0.5), self.alpha))


# -- composite marks -------------------------------------------------------------


G = TypeVar("G")
S = TypeVar("S")


class Shared(Generic[G, S]):
    """An attribute that the parts of a group and its legend key have in common.
    Reads as a ``G``, and takes any ``S``."""

    def __set_name__(self, cls: type, name: str) -> None:
        self.name = name

    def _parts(self, group: Group) -> list[Artist]:
        # A width of 0 marks a part without a stroke, such as an arrow head.
        parts = [c for c in group.children if self.name in _attributes(type(c))]
        return [c for c in parts if self.name != "linewidth" or getattr(c, self.name)]

    def __get__(self, group: Any, cls: Any = None) -> G:
        if group is None:
            return self  # type: ignore[return-value]
        parts = self._parts(group)
        if not parts:
            raise AttributeError(group._unknown(self.name))
        return getattr(parts[0], self.name)

    def __set__(self, group: Any, value: S) -> None:
        parts = self._parts(group)
        if not parts:
            raise AttributeError(group._unknown(self.name))
        for part in parts:
            setattr(part, self.name, value)
        if group.key is not None:
            shared = {self.name: getattr(parts[0], self.name)}
            vars(group)["key"] = replace(group.key, **shared)


@dataclass(eq=False)
class Group(Artist):
    """Several artists acting as one mark (one legend entry)."""

    children: Sequence[Artist] = field(default_factory=list, repr=False)
    key: Key | None = field(default=None, repr=False)

    color = Shared[RGBA, ColorLike]()
    linewidth = Shared[float, float]()
    linestyle = Shared[str, str]()
    marker = Shared[str | None, str | None]()
    markersize = Shared[float, float]()

    def _place(self, axes: Any) -> None:
        super()._place(axes)
        for c in self.children:
            c.alpha = self.alpha
            c._place(axes)

    def _fade(self, table: bytes) -> None:
        for c in self.children:
            c._fade(table)
            vars(c)["alpha"] = self.alpha
        if self.key is not None:
            vars(self)["key"] = replace(self.key, color=_faded(self.key.color, table))

    def __repr__(self) -> str:
        return f"<{type(self).__name__} of {len(self.children)} marks>"

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        xr = yr = None
        for c in self.children:
            cx, cy = c.limits(xscale, yscale)
            xr, yr = union(xr, cx), union(yr, cy)
        return xr, yr

    def sticky(self, xscale: Scale, yscale: Scale) -> tuple[list[float], list[float]]:
        sx: list[float] = []
        sy: list[float] = []
        for c in self.children:
            a, b = c.sticky(xscale, yscale)
            sx += a
            sy += b
        return sx, sy

    def draw(self, canvas: Canvas, view: View) -> None:
        for c in self.children:
            c.draw(canvas, view)

    def legend_key(self) -> Key | None:
        if self.key is not None:
            return self.key
        return self.children[0].legend_key() if self.children else None

    def footprint(self) -> tuple[list[float], list[float]]:
        xs: list[float] = []
        ys: list[float] = []
        for c in self.children:
            a, b = c.footprint()
            xs += a
            ys += b
        return xs, ys

    def peak(self, lo: float, hi: float) -> float | None:
        return _highest(*(c.peak(lo, hi) for c in self.children))


@dataclass(eq=False)
class ContourSet(Group, Mappable):
    """Contour lines, with one child `Line` for each of the ``levels``."""

    levels: list[float] = field(default_factory=list)
    cmap: CmapAttr = NONE
    norm: NormAttr = NONE
    #: What to write into the line of each level.
    texts: list[Label] | None = field(default=None, repr=False)
    fontsize: float | None = None

    _FIXED = frozenset({"cmap", "norm"})  # the levels are colored when they are made

    def draw(self, canvas: Canvas, view: View) -> None:
        if self.texts is None:
            super().draw(canvas, view)
            return
        lines: Any = list(zip(self.children, self.texts, strict=True))
        _inline.draw(canvas, view, lines, self.fontsize or canvas.theme.tick_label_size)

    def __repr__(self) -> str:
        return f"<ContourSet with {len(self.levels)} levels>"


@dataclass(eq=False)
class ErrorBars(Artist):
    """Points with error bars; caps are ``capsize`` points wide."""

    xs: Array = field(repr=False)
    ys: Array = field(repr=False)
    xerr: tuple[Array, Array] | None = field(default=None, repr=False)
    yerr: tuple[Array, Array] | None = field(default=None, repr=False)
    color: ColorAttr = BLACK
    linewidth: float = 1.0
    linestyle: str = "none"
    marker: str | None = "o"
    markersize: float = 4.0
    capsize: float = 2.0

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        def span(vals: Array, err: tuple[Array, Array] | None, scale: Scale) -> Range | None:
            if err is None:
                return _range(vals, scale)
            return _ranges(scale, vals, minus(vals, err[0]), plus(vals, err[1]))

        return span(self.xs, self.xerr, xscale), span(self.ys, self.yerr, yscale)

    def draw(self, canvas: Canvas, view: View) -> None:
        tf = view.tf
        if self.linestyle not in NO_LINE and len(self.xs) >= 2:
            canvas.path(
                self.xs,
                self.ys,
                tf,
                stroke=self.color,
                width=self.linewidth,
                dash=dash(self.linestyle, self.linewidth),
                cap="round",
                join="round",
            )
        for err, vals, vertical in ((self.yerr, self.ys, True), (self.xerr, self.xs, False)):
            if err is None:
                continue
            lo, hi = minus(vals, err[0]), plus(vals, err[1])
            bars = (self.xs, lo, self.xs, hi) if vertical else (lo, self.ys, hi, self.ys)
            canvas.segments(*bars, tf, color=self.color, width=self.linewidth)
            if self.capsize > 0:
                canvas.caps(
                    *bars,
                    tf,
                    half=self.capsize,
                    vertical=vertical,
                    color=self.color,
                    width=self.linewidth,
                )
        if self.marker:
            canvas.markers(
                self.xs, self.ys, tf, marker=self.marker, size=self.markersize, fill=self.color
            )

    def legend_key(self) -> Key:
        return Key(
            "errorbar", self.color, self.linewidth, self.linestyle, self.marker, self.markersize
        )

    footprint = Line.footprint  # type: ignore[assignment]

    def peak(self, lo: float, hi: float) -> float | None:
        if self.yerr is None:
            return _peak(self.xs, self.ys, lo, hi)
        tops = plus(self.ys, self.yerr[1])
        return _highest(_peak(self.xs, tops, lo, hi), _peak(self.xs, self.ys, lo, hi))


@dataclass(eq=False)
class Arrows(Artist):
    """Arrows from ``(x, y)`` to ``(x + u, y + v)`` (``quiver``)."""

    xs: Array = field(repr=False)
    ys: Array = field(repr=False)
    us: Array = field(repr=False)
    vs: Array = field(repr=False)
    color: ColorAttr = BLACK
    linewidth: float = 1.0
    head_length: float = 5.0
    head_width: float = 2.2

    def _ends(self) -> tuple[Array, Array]:
        return plus(self.xs, self.us), plus(self.ys, self.vs)

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        x1, y1 = self._ends()
        return _ranges(xscale, self.xs, x1), _ranges(yscale, self.ys, y1)

    def draw(self, canvas: Canvas, view: View) -> None:
        canvas.arrows(
            self.xs,
            self.ys,
            *self._ends(),
            view.tf,
            color=self.color,
            width=self.linewidth,
            head_length=self.head_length,
            head_width=self.head_width,
        )

    def legend_key(self) -> Key:
        return Key("line", self.color, self.linewidth)

    footprint = Line.footprint  # type: ignore[assignment]


@dataclass(eq=False)
class BoxPlot(Artist):
    """Box-and-whisker summaries at ``positions``."""

    positions: list[float] = field(repr=False)
    stats: list[dict[str, Any]] = field(repr=False)
    color: ColorAttr = BLACK
    width: float = 0.5
    showfliers: bool = True
    vertical: bool = True
    linewidth: float = 1.0
    markersize: float = 4.0

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        # Room for the group, not for the box: its width is not to change the view.
        apart = [b - a for a, b in pairwise(sorted(set(self.positions)))]
        half = max(min(apart, default=1.0), self.width) / 2
        pos = f64([p + s for p in self.positions for s in (-half, half)])
        vals = [st[k] for st in self.stats for k in ("lo", "hi")]
        if self.showfliers:
            vals += [v for st in self.stats for v in st["fliers"]]
        pr, vr = (
            _range(pos, xscale if self.vertical else yscale),
            _range(f64(vals), yscale if self.vertical else xscale),
        )
        return (pr, vr) if self.vertical else (vr, pr)

    def draw(self, canvas: Canvas, view: View) -> None:
        hw, c, lw = self.width / 2, self.color, self.linewidth

        def xy(p: list[float], v: list[float]) -> tuple[Array, Array]:
            return (f64(p), f64(v)) if self.vertical else (f64(v), f64(p))

        pos = self.positions
        q1 = [s["q1"] for s in self.stats]
        q3 = [s["q3"] for s in self.stats]
        x0, y0 = xy([p - hw for p in pos], q1)
        x1, y1 = xy([p + hw for p in pos], q3)
        canvas.rects(x0, y0, x1, y1, view.tf, fill=with_alpha(c, 0.25), stroke=c, width=lw)
        for key, width in (("med", 1.6 * lw),):
            med = [s[key] for s in self.stats]
            a, b = xy([p - hw for p in pos], med)
            e, f = xy([p + hw for p in pos], med)
            canvas.segments(a, b, e, f, view.tf, color=c, width=width)
        for edge, end in (("q1", "lo"), ("q3", "hi")):
            a, b = xy(pos, [s[edge] for s in self.stats])
            e, f = xy(pos, [s[end] for s in self.stats])
            canvas.segments(a, b, e, f, view.tf, color=c, width=lw)
            a, b = xy([p - hw / 2 for p in pos], [s[end] for s in self.stats])
            e, f = xy([p + hw / 2 for p in pos], [s[end] for s in self.stats])
            canvas.segments(a, b, e, f, view.tf, color=c, width=lw)
        if self.showfliers:
            fp = [p for p, s in zip(pos, self.stats, strict=True) for _ in s["fliers"]]
            fv = [v for s in self.stats for v in s["fliers"]]
            if fv:
                a, b = xy(fp, fv)
                size = self.markersize
                canvas.markers(
                    a, b, view.tf, marker="o", size=size, fill=None, edge=c, edge_width=0.8 * lw
                )

    def legend_key(self) -> Key:
        return Key("patch", with_alpha(self.color, 0.25), edgecolor=self.color)

    def peak(self, lo: float, hi: float) -> float | None:
        if not self.vertical:
            return None
        hw = self.width / 2
        tops = [
            max([st["hi"], *st["fliers"]] if self.showfliers else [st["hi"]])
            for p, st in zip(self.positions, self.stats, strict=True)
            if p - hw <= hi and p + hw >= lo
        ]
        return _highest(*tops)


@dataclass(eq=False)
class Swarm(Artist):
    """Every value of some datasets as a point, beside the ones it would cover."""

    positions: list[float] = field(repr=False)
    sets: list[Array] = field(repr=False)
    color: ColorAttr = BLACK
    size: float = 5.0
    marker: str = "o"
    edgecolor: OptionalColorAttr = NONE
    edgewidth: float = 1.0
    width: float = 0.8
    vertical: bool = True
    #: The color of each dataset, overriding `color`.
    colors: list[RGBA] | None = field(default=None, repr=False)

    def _unmap(self) -> None:
        vars(self)["colors"] = None

    def _fade(self, table: bytes) -> None:
        super()._fade(table)
        if self.colors:
            vars(self)["colors"] = [_faded(c, table) for c in self.colors]

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        apart = [b - a for a, b in pairwise(sorted(set(self.positions)))]
        half = max(min(apart, default=1.0), self.width) / 2
        pos = f64([p + s for p in self.positions for s in (-half, half)])
        along, across = (yscale, xscale) if self.vertical else (xscale, yscale)
        spans = _range(pos, across), _ranges(along, *self.sets) if self.sets else None
        return spans if self.vertical else (spans[1], spans[0])

    def draw(self, canvas: Canvas, view: View) -> None:
        tf, edge = view.tf, self.edgewidth if self.edgecolor else 0.0
        across, along = (tf.x, tf.y) if self.vertical else (tf.y, tf.x)
        for i, (p, values) in enumerate(zip(self.positions, self.sets, strict=True)):
            room = abs(across(p + self.width / 2) - across(p - self.width / 2)) / 2
            room -= (self.size + edge) / 2
            at = f64([along(v) for v in values])
            middle = across(p)
            aside = f64([middle + o for o in _core.swarm(at, self.size + edge, max(room, 0.0))])
            canvas.markers(
                *((aside, at) if self.vertical else (at, aside)),
                marker=self.marker,
                size=self.size,
                fill=self.colors[i] if self.colors else self.color,
                edge=self.edgecolor,
                edge_width=self.edgewidth,
            )

    def legend_key(self) -> Key:
        look = {"marker": self.marker, "markersize": self.size, "edgecolor": self.edgecolor}
        return Key("marker", self.color, **look)

    def footprint(self) -> tuple[list[float], list[float]]:
        pos, vals = [], []
        for p, values in zip(self.positions, self.sets, strict=True):
            for i in _sample(len(values), 100):
                pos += [p - self.width / 4, p, p + self.width / 4]
                vals += [values[i]] * 3
        return (pos, vals) if self.vertical else (vals, pos)

    def peak(self, lo: float, hi: float) -> float | None:
        if not self.vertical:
            return None
        half = self.width / 2
        near = [
            v
            for p, v in zip(self.positions, self.sets, strict=True)
            if p - half <= hi and p + half >= lo
        ]
        return _highest(*(r[1] for v in near if (r := _core.finite_range(v))))


# -- guides ------------------------------------------------------------------------


@dataclass(eq=False)
class RefLine(Artist):
    """A horizontal (``axhline``) or vertical (``axvline``) line at a data
    value, spanning axes fractions ``lo..hi``."""

    value: float = 0.0
    vertical: bool = False
    lo: float = 0.0
    hi: float = 1.0
    color: ColorAttr = BLACK
    linewidth: float = 0.8
    linestyle: str = "solid"

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        r = _range(f64([self.value]), xscale if self.vertical else yscale)
        return (r, None) if self.vertical else (None, r)

    def draw(self, canvas: Canvas, view: View) -> None:
        if self.linestyle in NO_LINE:
            return
        if self.vertical:
            x = view.tf.x(self.value)
            pts = ([x], [view.fy(self.lo)], [x], [view.fy(self.hi)])
        else:
            y = view.tf.y(self.value)
            pts = ([view.fx(self.lo)], [y], [view.fx(self.hi)], [y])
        canvas.segments(
            *pts, color=self.color, width=self.linewidth, dash=dash(self.linestyle, self.linewidth)
        )

    def legend_key(self) -> Key:
        return Key("line", self.color, self.linewidth, self.linestyle)


@dataclass(eq=False)
class SpanBand(Artist):
    """A shaded band between two data values (``axhspan``, ``axvspan``)."""

    lo: float = 0.0
    hi: float = 1.0
    vertical: bool = False
    color: ColorAttr = BLACK

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        r = _range(f64([self.lo, self.hi]), xscale if self.vertical else yscale)
        return (r, None) if self.vertical else (None, r)

    def draw(self, canvas: Canvas, view: View) -> None:
        x0, x1 = (self.lo, self.hi) if self.vertical else view.xlim
        y0, y1 = view.ylim if self.vertical else (self.lo, self.hi)
        canvas.rects([x0], [y0], [x1], [y1], view.tf, fill=self.color)

    def legend_key(self) -> Key:
        return Key("patch", self.color)


@dataclass(eq=False)
class AxLine(Artist):
    """An infinite straight line through ``p1`` and ``p2`` (in device space,
    so it stays straight on log axes)."""

    p1: tuple[float, float] = (0.0, 0.0)
    p2: tuple[float, float] = (1.0, 1.0)
    color: ColorAttr = BLACK
    linewidth: float = 0.8
    linestyle: str = "solid"

    def draw(self, canvas: Canvas, view: View) -> None:
        tf, center = view.tf, (view.fx(0.5), view.fy(0.5))
        a, b = ((tf.x(x), tf.y(y)) for x, y in (self.p1, self.p2))
        length = math.dist(a, b)
        if not math.isfinite(length) or length == 0 or self.linestyle in NO_LINE:
            return
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        # Start where the line comes closest to the middle of the plot, however far
        # away the points are, and reach past the page from there.
        x, y = min(a, b, key=lambda p: math.dist(p, center))
        along = (center[0] - x) * ux + (center[1] - y) * uy
        x, y = x + along * ux, y + along * uy
        k = canvas.width + canvas.height
        canvas.segments(
            [x - k * ux],
            [y - k * uy],
            [x + k * ux],
            [y + k * uy],
            color=self.color,
            width=self.linewidth,
            dash=dash(self.linestyle, self.linewidth),
        )

    def legend_key(self) -> Key:
        return Key("line", self.color, self.linewidth, self.linestyle)


@dataclass(eq=False)
class ScaleBar(Artist):
    """Bars showing a length in data units, in place of axes: ``x`` and/or
    ``y`` long. ``loc`` is a corner of the plot (``"lower right"``, ...) or a
    data point ``(x, y)`` where the bars start and extend right and up."""

    x: float | None = None
    y: float | None = None
    xlabel: Label | None = None
    ylabel: Label | None = None
    loc: str | tuple[float, float] = "lower right"
    color: OptionalColorAttr = NONE
    linewidth: float = 1.5
    fontsize: float | None = None
    #: Gap between the bars and the plot edge, in points.
    pad: float = 4.0
    clip: bool = field(default=False, kw_only=True)

    GAP = 2.0  # between a bar and its label

    def draw(self, canvas: Canvas, view: View) -> None:
        tf, (x0, _), (y0, _) = view.tf, view.xlim, view.ylim
        lx = abs(tf.x(x0 + self.x) - tf.x(x0)) if self.x else 0.0
        ly = abs(tf.y(y0 + self.y) - tf.y(y0)) if self.y else 0.0
        if not (math.isfinite(lx) and math.isfinite(ly)) or not (lx or ly):
            return
        size = self.fontsize or canvas.theme.tick_label_size
        color = self.color or canvas.theme.text_color
        ex = canvas.measure(self.xlabel, size) if lx and self.xlabel else None
        ey = canvas.measure(self.ylabel, size) if ly and self.ylabel else None
        gap = self.GAP + self.linewidth / 2

        if isinstance(self.loc, str):
            vert, _, horiz = self.loc.partition(" ")
            upper, right = vert == "upper", horiz == "right"
            if vert not in ("upper", "lower") or horiz not in ("left", "right"):
                raise ValueError(
                    "scalebar loc must be 'lower right', 'lower left', 'upper right', "
                    f"'upper left' or a data point (x, y); got {self.loc!r}"
                )
            label_w = ey.width + gap if ey else 0.0
            label_h = ex.height + gap if ex else 0.0
            cx = view.x + view.w - self.pad - label_w if right else view.x + self.pad + label_w
            cy = view.y + self.pad + label_h if upper else view.y + view.h - self.pad - label_h
        else:
            upper = right = False
            cx, cy = tf.x(self.loc[0]), tf.y(self.loc[1])
            if not (math.isfinite(cx) and math.isfinite(cy)):
                return
        # The bars meet at the corner (cx, cy) and run away from the plot edge.
        hx = cx - lx if right else cx + lx
        vy = cy + ly if upper else cy - ly
        xs = [hx, cx, cx] if lx and ly else ([hx, cx] if lx else [cx, cx])
        ys = [cy, cy, vy] if lx and ly else ([cy, cy] if lx else [cy, vy])
        canvas.path(xs, ys, stroke=color, width=self.linewidth, cap="butt", join="miter")
        if ex is not None and self.xlabel:
            ty = cy - gap - ex.depth if upper else cy + gap + ex.ascent
            canvas.text((cx + hx) / 2, ty, self.xlabel, size, color, ha="center")
        if ey is not None and self.ylabel:
            tx = cx + gap if right else cx - gap
            ha: HAlign = "left" if right else "right"
            canvas.text(tx, (cy + vy) / 2, self.ylabel, size, color, ha=ha, va="center")


def stars(p: float) -> str:
    """The usual significance stars for a p-value: ``*`` below 0.05, ``**``
    below 0.01, ``***`` below 0.001, ``****`` below 0.0001, else ``n.s.``"""
    for cut, mark in ((1e-4, "****"), (1e-3, "***"), (1e-2, "**"), (0.05, "*")):
        if p < cut:
            return mark
    return "n.s."


@dataclass(eq=False)
class Bracket(Artist):
    """A bracket from ``x0`` to ``x1`` at height ``y`` with ``text`` above it,
    marking a comparison between two groups."""

    x0: float = 0.0
    x1: float = 1.0
    y: float = 0.0
    text: Label = "*"
    #: Room reserved above ``y`` for the text, in data units.
    headroom: float = 0.0
    color: OptionalColorAttr = NONE
    linewidth: float = 0.8
    fontsize: float | None = None
    #: Length of the downward ticks at each end, in points.
    tip: float = 3.0
    clip: bool = field(default=False, kw_only=True)

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        return (min(self.x0, self.x1), max(self.x0, self.x1)), (self.y, self.y + self.headroom)

    def peak(self, lo: float, hi: float) -> float | None:
        if min(self.x0, self.x1) <= hi and max(self.x0, self.x1) >= lo:
            return self.y + self.headroom
        return None

    def draw(self, canvas: Canvas, view: View) -> None:
        tf = view.tf
        a, b, y = tf.x(self.x0), tf.x(self.x1), tf.y(self.y)
        if not all(math.isfinite(v) for v in (a, b, y)):
            return
        color = self.color or canvas.theme.text_color
        t = self.tip
        canvas.path(
            [a, a, b, b], [y + t, y, y, y + t], stroke=color, width=self.linewidth, join="miter"
        )
        if self.text:
            size = self.fontsize or canvas.theme.tick_label_size
            gap = 1.5 + self.linewidth / 2
            canvas.text((a + b) / 2, y - gap, self.text, size, color, ha="center", va="bottom")


# -- text ----------------------------------------------------------------------------


@dataclass(eq=False)
class Text(Artist):
    """A label at ``(x, y)``, in data coordinates or, with ``coords="axes"``,
    as fractions of the plot area."""

    x: float = 0.0
    y: float = 0.0
    text: Label = ""
    fontsize: float | None = None
    color: OptionalColorAttr = NONE
    weight: Weight = "normal"
    style: Style = "normal"
    ha: HAlign = "left"
    va: VAlign = "baseline"
    rotation: float = 0.0
    coords: Literal["data", "axes"] = "data"
    clip: bool = field(default=False, kw_only=True)
    #: The color of a band around the letters, and its width in points.
    halo: OptionalColorAttr = field(default=NONE, kw_only=True)
    halowidth: float = field(default=1.5, kw_only=True)

    def anchor(self, view: View) -> tuple[float, float]:
        if self.coords == "axes":
            return view.fx(self.x), view.fy(self.y)
        return view.tf.x(self.x), view.tf.y(self.y)

    def draw(self, canvas: Canvas, view: View) -> None:
        x, y = self.anchor(view)
        if math.isfinite(x) and math.isfinite(y):
            canvas.text(
                x,
                y,
                self.text,
                self.fontsize or canvas.theme.axis_label_size,
                self.color,
                weight=self.weight,
                style=self.style,
                ha=self.ha,
                va=self.va,
                rotation=self.rotation,
                halo=self.halo and (with_alpha(self.halo, self.alpha), self.halowidth),
            )


@dataclass(eq=False)
class WedgeLabel(Text):
    """The name of a pie wedge, just outside its rim. The layout shrinks the
    pie, and wraps the names, until they fit in the plot."""


@dataclass(eq=False)
class Annotation(Text):
    """Text at ``xytext`` with an arrow pointing at ``xy`` (data coordinates)."""

    target: tuple[float, float] = (0.0, 0.0)
    arrow: bool = True
    arrowcolor: OptionalColorAttr = NONE

    def draw(self, canvas: Canvas, view: View) -> None:
        if self.arrow:
            x0, y0 = self.anchor(view)
            x1, y1 = view.tf.x(self.target[0]), view.tf.y(self.target[1])
            ext = canvas.measure(
                self.text, self.fontsize or canvas.theme.axis_label_size, self.weight, self.style
            )
            # Start the arrow at the edge of the text box, not inside it.
            cx = x0 + {"left": ext.width / 2, "center": 0.0, "right": -ext.width / 2}.get(
                self.ha, 0.0
            )
            cy = y0 + {
                "baseline": -(ext.ascent - ext.depth) / 2,
                "top": ext.height / 2,
                "bottom": -ext.height / 2,
                "center": 0.0,
            }.get(self.va, 0.0)
            dx, dy = x1 - cx, y1 - cy
            if all(math.isfinite(v) for v in (cx, cy, x1, y1)) and (dx or dy):
                hw, hh = ext.width / 2 + 2, ext.height / 2 + 2
                t = min(hw / abs(dx) if dx else math.inf, hh / abs(dy) if dy else math.inf)
                if t < 1:
                    color = self.arrowcolor or canvas.theme.spine_color
                    canvas.arrows(
                        [cx + dx * t],
                        [cy + dy * t],
                        [x1],
                        [y1],
                        color=color,
                        width=max(canvas.theme.spine_width, 0.8),
                        head_length=6.0,
                        head_width=2.5,
                    )
        super().draw(canvas, view)

    def limits(self, xscale: Scale, yscale: Scale) -> tuple[Range | None, Range | None]:
        x, y = self.target
        return (x, x), (y, y)
