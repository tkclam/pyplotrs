"""3D axes: marks projected to 2D by an orthographic camera.

    fig, ax = pp.subplots(projection="3d")
    ax.surface(X, Y, Z, cmap="viridis")
    ax.set(xlabel="x", ylabel="y", zlabel="z", elev=25, azim=-50)
    fig.save("surface.html")   # interactive: drag to rotate

Everything is depth-sorted and drawn as ordinary 2D vector shapes, so PDF and
SVG output stays editable.
"""

from __future__ import annotations

import math
from array import array
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise
from typing import Any, Literal, NamedTuple

from . import _check, _core, _hints, _legend
from . import _data as data
from . import norms as _norms
from ._axis import Axis
from ._canvas import NO_LINE, Canvas, dash
from ._frame import (
    ANY,
    ColorbarSpec,
    Layout,
    Place,
    Rooms,
    draw_colorbar,
    draw_legend,
    draw_title,
    measure_colorbars,
    measure_legend,
    measure_title,
    thinned,
    touch,
    within,
)
from ._legend import Rect
from .artists import (
    BLACK,
    NONE,
    Artist,
    CmapAttr,
    ColorAttr,
    Key,
    Mappable,
    NormAttr,
    OptionalColorAttr,
    View,
)
from .axes import AxesBase, Cmap, Color, Colors, NormLike, Sizes
from .colors import RGBA, with_alpha
from .scales import nice_ticks
from .text import Label, as_label
from .theme import Theme

__all__ = ["Axes3D"]

Vec2 = tuple[float, float]
Vec3 = tuple[float, float, float]
Ticks3D = list[tuple[float, str]]  # position in the box, label
# How much of the text color the panes, their edges and grid lines take.
PANE_FILL, PANE_EDGE, GRID = 0.05, 1 / 3, 0.16
CUBE_FILL = 0.86  # fraction of the plot area the projected cube fills
CUBE_MIN = 0.4  # how much of that it keeps when its labels need the room
HEAD = 5.0  # the length of an arrow's head
LABEL_GAP = 3.5  # between an edge of the cube, its tick labels and its label


class _Lettering(NamedTuple):
    text: Label
    size: float
    weight: str
    box: Rect


def _boxed(at: Vec2, n: Vec2, half: Vec2, boxes: list[Rect]) -> Rect:
    """A box with sides ``2 * half``, moved from ``at`` along ``n`` until it is
    past the edge there and clear of ``boxes``."""
    out = LABEL_GAP + abs(n[0]) * half[0] + abs(n[1]) * half[1]
    spans = []  # the distances at which it would touch each of the boxes
    for b in boxes:
        lo, hi = 0.0, math.inf
        for i in (0, 1):
            middle, reach = b[i] + b[i + 2] / 2 - at[i], b[i + 2] / 2 + half[i] + LABEL_GAP
            if abs(n[i]) > 1e-9:
                a, z = sorted(((middle - reach) / n[i], (middle + reach) / n[i]))
                lo, hi = max(lo, a), min(hi, z)
            elif abs(middle) >= reach:
                hi = lo
        spans.append((lo, hi))
    for lo, hi in sorted(spans):
        if lo < out < hi:
            out = hi
    return at[0] + n[0] * out - half[0], at[1] + n[1] * out - half[1], 2 * half[0], 2 * half[1]


class Camera:
    """Orthographic camera looking at the origin from ``(elev, azim)`` degrees
    (matplotlib's convention). ``view`` gives screen x, y and depth (larger is
    nearer)."""

    def __init__(self, elev: float, azim: float) -> None:
        e, a = (math.radians(_check.finite(k, v)) for k, v in (("elev", elev), ("azim", azim)))
        d = (math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e))
        right = (-math.sin(a), math.cos(a), 0.0)
        up = (
            d[1] * right[2] - d[2] * right[1],
            d[2] * right[0] - d[0] * right[2],
            d[0] * right[1] - d[1] * right[0],
        )
        self.dir, self.right, self.up = d, right, up

    def back(self, half: Vec3) -> Vec3:
        """Where along x, y and z the far faces are of a box with half these sides."""
        x, y, z = (-h if d > 0 else h for d, h in zip(self.dir, half, strict=True))
        return x, y, z

    def view(self, p: Vec3) -> Vec3:
        x, y, z = p
        (rx, ry, rz), (ux, uy, uz), (dx, dy, dz) = self.right, self.up, self.dir
        return x * rx + y * ry + z * rz, x * ux + y * uy + z * uz, x * dx + y * dy + z * dz


@dataclass(eq=False)
class Mark3D(Artist, Mappable):
    """A 3D mark: points in data space and how to draw them."""

    kind: str = "scatter"
    xs: Any = field(default=None, repr=False)
    ys: Any = field(default=None, repr=False)
    zs: Any = field(default=None, repr=False)
    color: ColorAttr = BLACK
    size: float = 5.0
    #: The size of each marker, instead of `size` (optional).
    sizes: data.Array | None = field(default=None, repr=False)
    marker: str = "o"
    edgecolor: OptionalColorAttr = NONE
    linewidth: float = 1.2
    linestyle: str = "solid"
    shape: tuple[int, int] = (0, 0)  # grid rows, cols for surfaces/wireframes
    cmap: CmapAttr = NONE
    norm: NormAttr = NONE
    #: What ``cmap`` colors: a value for each point. A surface without any is
    #: colored by its heights.
    values: data.Array | None = field(default=None, repr=False)
    #: The RGBA bytes of each marker, instead of `color` (optional).
    fills: bytes | None = field(default=None, repr=False)
    #: Bar sizes or arrow vectors.
    extra: Any = field(default=None, repr=False)

    _FIXED = frozenset({"extra", "sizes", "fills"})

    @property
    def _mapped(self) -> data.Array:
        return self.zs if self.values is None else self.values

    def legend_key(self) -> Key:
        if self.kind == "scatter":
            return Key(
                "marker",
                self.color,
                marker=self.marker,
                markersize=self.size,
                edgecolor=self.edgecolor,
            )
        if self.kind in ("surface", "bar"):
            return Key("patch", self.color)
        return Key("line", self.color, self.linewidth, self.linestyle)

    def _unmap(self) -> None:
        super()._unmap()
        vars(self).update(cmap=None, norm=None, values=None, fills=None)

    def _colors(self, values: Any) -> list[RGBA] | None:
        """The colors of these values, or of the markers if each has its own."""
        rgba = self.fills if self.cmap is None else self.norm.colors(values, self.cmap, self.alpha)
        return None if rgba is None else list(zip(*[iter(rgba)] * 4, strict=True))

    def draw(self, canvas: Canvas, view: View) -> None:  # drawn by Axes3D
        pass


def _grid3(X: Any, Y: Any, Z: Any) -> tuple[Any, Any, Any, int, int]:
    """Surface inputs as flat row-major x, y, z and the grid shape. ``X``/``Y``
    may be 2D grids or 1D coordinates (``len(X) == cols``, ``len(Y) == rows``)."""
    zs, nc, nr = data.grid(Z)
    if data.is_2d(X):
        xs, *_ = data.grid(X, "X")
    else:
        col = data.column(X, "X")
        xs = array("d", list(col) * nr)
    if data.is_2d(Y):
        ys, *_ = data.grid(Y, "Y")
    else:
        row = data.column(Y, "Y")
        ys = array("d", [row[r] for r in range(nr) for _ in range(nc)])
    if not (len(xs) == len(ys) == len(zs) == nr * nc):
        raise ValueError("X, Y and Z must describe the same grid")
    return xs, ys, zs, nr, nc


Box = tuple[tuple[float, float], tuple[float, float], tuple[float, float]]


@dataclass
class _Pieces:
    """Part of a mark, cut to the axes box: points, segments, arrows or faces, each a
    tuple of indices into the columns ``xs, ys, zs`` (data coordinates)."""

    kind: Literal["pt", "seg", "arrow", "poly"]
    cols: tuple[Any, Any, Any]
    items: list[tuple[int, ...]]
    color: RGBA
    #: One color per item, instead of ``color``.
    colors: list[RGBA] | None = None
    edge: RGBA | None = None
    width: float = 0.0
    linestyle: str = "solid"
    marker: str | None = None
    size: float = 0.0
    #: One size per item, instead of ``size``.
    sizes: list[float] | None = None

    @property
    def dash(self) -> list[float] | None:
        return dash(self.linestyle, self.width) if self.kind == "seg" else None


def _cut_polygon(pts: list[Vec3], box: Box) -> list[Vec3]:
    """A planar polygon cut to the box, one side at a time."""
    for axis, (lo, hi) in enumerate(box):
        for bound, sign in ((lo, 1.0), (hi, -1.0)):
            out: list[Vec3] = []
            for i, q in enumerate(pts):
                p = pts[i - 1]
                dp, dq = sign * (p[axis] - bound), sign * (q[axis] - bound)
                if (dp >= 0) != (dq >= 0):
                    out.append(_between(p, q, dp / (dp - dq)))
                if dq >= 0:
                    out.append(q)
            pts = out
    return pts


def _cut_segment(pts: list[Vec3], box: Box) -> list[Vec3]:
    p, q = pts
    t0, t1 = 0.0, 1.0
    for axis, (lo, hi) in enumerate(box):
        d = q[axis] - p[axis]
        if d == 0.0:
            if not lo <= p[axis] <= hi:
                return []
            continue
        a, b = sorted(((lo - p[axis]) / d, (hi - p[axis]) / d))
        t0, t1 = max(t0, a), min(t1, b)
    return [_between(p, q, t0), _between(p, q, t1)] if t0 < t1 else []


def _between(p: Vec3, q: Vec3, t: float) -> Vec3:
    return (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t, p[2] + (q[2] - p[2]) * t)


def _cut(pieces: _Pieces, box: Box) -> _Pieces:
    """``pieces`` without items that are missing a coordinate, and without
    whatever lies outside the box."""
    ranges = [_core.finite_range(c) for c in pieces.cols]
    if all(math.isfinite(sum(c)) for c in pieces.cols) and all(
        r is None or (lo <= r[0] and r[1] <= hi) for r, (lo, hi) in zip(ranges, box, strict=True)
    ):
        return pieces
    cols = tuple(list(c) for c in pieces.cols)
    items: list[tuple[int, ...]] = []
    kept: list[int] = []
    for k, item in enumerate(pieces.items):
        pts: list[Vec3] = [(cols[0][i], cols[1][i], cols[2][i]) for i in item]
        if not all(math.isfinite(v) for p in pts for v in p):
            continue
        if not all(lo <= v <= hi for p in pts for v, (lo, hi) in zip(p, box, strict=True)):
            if pieces.kind == "pt":
                continue
            pts = (_cut_polygon if pieces.kind == "poly" else _cut_segment)(pts, box)
            if not pts:
                continue
            item = tuple(range(len(cols[0]), len(cols[0]) + len(pts)))
            for c, values in zip(cols, zip(*pts, strict=True), strict=True):
                c.extend(values)
        items.append(item)
        kept.append(k)
    colors, sizes = pieces.colors, pieces.sizes
    return replace(
        pieces,
        cols=cols,
        items=items,
        colors=colors and [colors[k] for k in kept],
        sizes=sizes and [sizes[k] for k in kept],
    )


# The corners of a box, as steps along x, y and z, and the corners of its faces.
_BOX = ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1))
_FACES = ((0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (2, 3, 7, 6), (1, 2, 6, 5), (0, 3, 7, 4))


def _pieces(m: Mark3D, box: Box) -> list[_Pieces]:
    """What a mark draws, for the static renderer and the browser viewer alike."""
    cols, n = (m.xs, m.ys, m.zs), len(m.xs)
    line = {"color": m.color, "width": m.linewidth, "linestyle": m.linestyle}
    if m.kind == "scatter":
        look = {"edge": m.edgecolor, "marker": m.marker, "size": m.size}
        sizes = None if m.sizes is None else list(m.sizes)
        points, colors = [(i,) for i in range(n)], m._colors(m.values)
        out = [_Pieces("pt", cols, points, colors=colors, sizes=sizes, color=m.color, **look)]
    elif m.kind == "line":
        colors = None
        if m.cmap is not None and m.norm.discrete:  # each half has the color of its end
            cols = tuple(_halved(c) for c in cols)
            colors = m._colors(m.values)
            colors = [c for c in colors or () for _ in (0, 1)][1:-1]
        elif m.cmap is not None:
            colors = m._colors(data.f64([(a + b) / 2 for a, b in pairwise(m._mapped)]))
        steps = [(i, i + 1) for i in range(len(cols[0]) - 1)]
        out = [_Pieces("seg", cols, steps, colors=colors, **line)]
        if m.linestyle in NO_LINE:
            out = []
    elif m.kind == "wireframe":
        nr, nc = m.shape
        along = [(r * nc + c, r * nc + c + 1) for r in range(nr) for c in range(nc - 1)]
        across = [(r * nc + c, (r + 1) * nc + c) for c in range(nc) for r in range(nr - 1)]
        out = [_Pieces("seg", cols, along + across, **line)]
    elif m.kind == "surface":
        nr, nc = m.shape
        faces = [
            (i, i + 1, i + nc + 1, i + nc)
            for r in range(nr - 1)
            for i in range(r * nc, r * nc + nc - 1)
        ]
        colors = None
        if m.cmap is not None:
            v = m._mapped
            colors = m._colors(data.f64([(v[a] + v[b] + v[c] + v[d]) / 4 for a, b, c, d in faces]))
        out = [_Pieces("poly", cols, faces, m.color, colors)]
    elif m.kind == "bar":
        corners: tuple[list[float], ...] = ([], [], [])
        faces = []
        for i in range(n):
            ends = [(c[i], c[i] + d[i]) for c, d in zip(cols, m.extra, strict=True)]
            if not all(math.isfinite(v) for e in ends for v in e) or any(
                max(e) < lo or min(e) > hi for e, (lo, hi) in zip(ends, box, strict=True)
            ):
                continue
            start = len(corners[0])
            faces += [tuple(start + k for k in f) for f in _FACES]
            for step in _BOX:
                for c, e, k, (lo, hi) in zip(corners, ends, step, box, strict=True):
                    c.append(min(max(e[k], lo), hi))  # cut by the limits, a box stays a box
        out = [_Pieces("poly", corners, faces, m.color, edge=_darker(m.color), width=0.6)]
    else:  # quiver
        x, y, z = (array("d", [*c, *data.plus(c, d)]) for c, d in zip(cols, m.extra, strict=True))
        both = (x, y, z)
        whole: list[tuple[int, ...]] = []
        cut: list[tuple[int, ...]] = []  # those whose head is out of sight
        for i in range(n):
            tip = [c[n + i] for c in both]
            inside = all(lo <= v <= hi for v, (lo, hi) in zip(tip, box, strict=True))
            (whole if inside else cut).append((i, n + i))
        out = [
            _Pieces("arrow", both, whole, m.color, width=m.linewidth, size=HEAD),
            _Pieces("seg", both, cut, **line),
        ]
        out = [p for p in out if p.items]
    return [_cut(p, box) for p in out]


def _halved(values: data.Array) -> data.Array:
    """``values`` with the middle of each two neighbors between them."""
    out = array("d", bytes(8 * max(0, 2 * len(values) - 1)))
    out[::2] = array("d", values)
    out[1::2] = array("d", [(a + b) / 2 for a, b in pairwise(values)])
    return out


def _half(sides: Vec3) -> Vec3:
    x, y, z = sides
    return x / 2, y / 2, z / 2


def _box_aspect(value: Any) -> Vec3 | Literal["equal"]:
    if isinstance(value, str):
        return (
            (1.0, 1.0, 1.0)
            if _check.choice("aspect", value, ("auto", "equal")) == "auto"
            else "equal"
        )
    sides = _check.many("aspect", value)
    if len(sides) != 3:
        raise ValueError(f"aspect must be 'auto', 'equal' or three lengths, got {value!r}")
    x, y, z = (_check.positive("aspect", v) for v in sides)
    return x, y, z


def _pane_colors(th: Theme) -> tuple[RGBA, RGBA, RGBA]:
    """The fill, edges and grid lines of the panes, for a light or dark page."""

    def tint(k: float) -> RGBA:
        r, g, b = (
            round(a + (t - a) * k)
            for a, t in zip(th.background[:3], th.text_color[:3], strict=True)
        )
        return r, g, b, 255

    return tint(PANE_FILL), tint(PANE_EDGE), tint(GRID)


def _darker(c: RGBA, k: float = 0.65) -> RGBA:
    return (round(c[0] * k), round(c[1] * k), round(c[2] * k), c[3])


@_hints.explained
class Axes3D(AxesBase):
    """A 3D axes."""

    is_3d = True
    _ATTRIBUTES = AxesBase._ATTRIBUTES | {"xlabel", "ylabel", "zlabel", "elev", "azim"}
    _HINTS = _hints.AXES3D

    def __init__(self, theme: Any, figure: Any = None) -> None:
        super().__init__(theme, figure)
        self.xlabel: Label | None = None
        self.ylabel: Label | None = None
        self.zlabel: Label | None = None
        self._axes = (Axis(), Axis(), Axis())
        self.elev, self.azim = 30.0, -60.0
        #: The sides of the box relative to each other, or "equal" for one scale.
        self._aspect: Vec3 | Literal["equal"] = (1.0, 1.0, 1.0)

    def _mark(self, label: Any, zorder: float, alpha: float, **kw: Any) -> Mark3D:
        for k in ("xs", "ys", "zs"):
            kw[k] = data.column(kw[k], f"{kw['kind']}: {k[0]}")
        data.same_length(kw["kind"], x=kw["xs"], y=kw["ys"], z=kw["zs"])
        return self._add(Mark3D(**kw), label, zorder, alpha)

    def scatter(
        self,
        x: Any,
        y: Any,
        z: Any,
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
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Mark3D:
        """Markers at 3D points.

        ``size`` is a diameter in points, or a list with one for each marker, and so
        may ``color`` be. ``c`` gives each point a value colored through ``cmap`` and
        ``norm``; the result can then be passed to ``Figure.colorbar``.

        For ``marker``, ``vmin``, ``vmax``, ``edgecolor``, ``alpha``, ``label`` and
        ``zorder``, see `Axes`.
        """
        xs = data.column(x, "scatter: x")
        n = len(xs)
        diameter, sizes = data.sizes(self.theme.marker_size if size is None else size, n)
        return self._mark(
            label,
            zorder,
            alpha,
            kind="scatter",
            xs=xs,
            ys=y,
            zs=z,
            **self._shades("scatter", n, c, color, (cmap, norm, vmin, vmax), alpha),
            size=diameter,
            sizes=sizes,
            marker=marker,
            edgecolor=None if edgecolor is None else self.theme.color(edgecolor),
        )

    def line(
        self,
        x: Any,
        y: Any,
        z: Any,
        *,
        c: Any = None,
        color: Color = None,
        linewidth: float | None = None,
        linestyle: str = "solid",
        cmap: Cmap | None = None,
        norm: NormLike = None,
        vmin: float | None = None,
        vmax: float | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Mark3D:
        """A line through 3D points. Each segment is depth-sorted, so the line
        can pass behind other marks and itself.

        ``c`` gives each point a value, and the line is colored along its length
        through ``cmap`` and ``norm`` (a trajectory colored by time, say); the
        result can then be passed to ``Figure.colorbar``.

        For ``color``, ``linewidth``, ``linestyle``, ``vmin``, ``vmax``, ``alpha``,
        ``label`` and ``zorder``, see `Axes`.
        """
        xs = data.column(x, "line: x")
        look = self._shades("line", len(xs), c, color, (cmap, norm, vmin, vmax), alpha, "line")
        return self._mark(
            label,
            zorder,
            alpha,
            kind="line",
            xs=xs,
            ys=y,
            zs=z,
            **look,
            linewidth=self.theme.line_width if linewidth is None else linewidth,
            linestyle=linestyle,
        )

    def surface(
        self,
        x: Any,
        y: Any,
        z: Any,
        *,
        cmap: Cmap | None = None,
        norm: NormLike = None,
        vmin: float | None = None,
        vmax: float | None = None,
        color: Color = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Mark3D:
        """A surface over a grid, colored by height through ``cmap`` (or one ``color``).
        Pass the result to ``Figure.colorbar`` to show the scale.

        For ``norm``, ``vmin``, ``vmax``, ``alpha``, ``label`` and ``zorder``, see
        `Axes`.
        """
        xs, ys, zs, nr, nc = _grid3(x, y, z)
        cm = None if color is not None else self._cmap(cmap)
        col = self.theme.color(color) if color is not None else cm(0.5)  # type: ignore[misc]
        return self._add(
            Mark3D(
                kind="surface",
                xs=xs,
                ys=ys,
                zs=zs,
                color=with_alpha(col, alpha),
                shape=(nr, nc),
                cmap=cm,
                norm=None if cm is None else _norms.get(norm, vmin, vmax).autoscale(zs),
            ),
            label,
            zorder,
            alpha,
        )

    def wireframe(
        self,
        x: Any,
        y: Any,
        z: Any,
        *,
        color: Color = None,
        linewidth: float | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Mark3D:
        """A grid drawn as lines along its rows and columns.

        For ``color``, ``linewidth``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        xs, ys, zs, nr, nc = _grid3(x, y, z)
        return self._add(
            Mark3D(
                kind="wireframe",
                xs=xs,
                ys=ys,
                zs=zs,
                color=self._color(color, alpha),
                linewidth=self._width(linewidth, 0.8),
                shape=(nr, nc),
            ),
            label,
            zorder,
            alpha,
        )

    def bar3d(
        self,
        x: Any,
        y: Any,
        z: Any,
        dx: Any,
        dy: Any,
        dz: Any,
        *,
        color: Color = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Mark3D:
        """Boxes with a corner at ``(x, y, z)`` and size ``(dx, dy, dz)``.

        For ``color``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        xs = data.column(x, "bar3d(): x")
        n = len(xs)
        sizes = tuple(
            data.full(v, n, f"bar3d(): {k}") for k, v in (("dx", dx), ("dy", dy), ("dz", dz))
        )
        return self._mark(
            label,
            zorder,
            alpha,
            kind="bar",
            xs=xs,
            ys=y,
            zs=z,
            color=self._color(color, alpha, "area"),
            extra=sizes,
        )

    def quiver(
        self,
        x: Any,
        y: Any,
        z: Any,
        u: Any,
        v: Any,
        w: Any,
        *,
        scale: float = 1.0,
        color: Color = None,
        linewidth: float | None = None,
        alpha: float = 1.0,
        label: Label | None = None,
        zorder: float = 0.0,
    ) -> Mark3D:
        """Arrows from each point along ``(u, v, w) * scale``.

        For ``color``, ``linewidth``, ``alpha``, ``label`` and ``zorder``, see `Axes`.
        """
        xs = data.column(x, "quiver(): x")
        n = len(xs)
        scale = _check.number("scale", scale)
        vec = tuple(
            data.times(data.full(c, n, f"quiver(): {k}"), scale)
            for k, c in (("u", u), ("v", v), ("w", w))
        )
        return self._mark(
            label,
            zorder,
            alpha,
            kind="quiver",
            xs=xs,
            ys=y,
            zs=z,
            color=self._color(color, alpha),
            linewidth=self._width(linewidth, 1.2),
            extra=vec,
        )

    def set(
        self,
        *,
        title: Label | None = None,
        title_loc: Literal["left", "center", "right"] | None = None,
        letter: Label | None = None,
        xlabel: Label | None = None,
        ylabel: Label | None = None,
        zlabel: Label | None = None,
        xlim: tuple[float | None, float | None] | None = None,
        ylim: tuple[float | None, float | None] | None = None,
        zlim: tuple[float | None, float | None] | None = None,
        elev: float | None = None,
        azim: float | None = None,
        aspect: Literal["auto", "equal"] | tuple[float, float, float] | None = None,
    ) -> Axes3D:
        """Labels, limits and the camera angle (``elev``/``azim`` in degrees).
        ``title_loc`` aligns the title and ``letter`` is a panel letter, as in
        `Axes.set`.

        ``aspect="equal"`` draws one unit equally long along x, y and z, as positions
        in space need. ``"auto"`` makes the box a cube whatever the limits, and
        ``(2, 1, 1)`` one that is twice as long along x.

        ``title``, ``xlabel``, ``ylabel`` and ``zlabel`` are text; ``xlim``, ``ylim`` and
        ``zlim`` are ``(lo, hi)`` pairs, where ``None`` leaves an end automatic.
        """
        self._set_title(title, title_loc, letter)
        for attr, value in (("xlabel", xlabel), ("ylabel", ylabel), ("zlabel", zlabel)):
            if value is not None:
                setattr(self, attr, as_label(value))
        for name, axis, lim in zip("xyz", self._axes, (xlim, ylim, zlim), strict=True):
            if lim is not None:
                if isinstance(lim, str) or not hasattr(lim, "__len__") or len(lim) != 2:
                    raise TypeError(f"{name}lim must be a pair (lo, hi), got {lim!r}")
                ends = [None if v is None else _check.number(f"{name}lim", v) for v in lim]
                axis.set_view(name, ends)
        if elev is not None:
            self.elev = _check.finite("elev", elev)
        if azim is not None:
            self.azim = _check.finite("azim", azim)
        if aspect is not None:
            self._aspect = _box_aspect(aspect)
        return self

    def _sides(self) -> Vec3:
        """The sides of the box that is drawn; the longest is 1."""
        sides = self._aspect
        if sides == "equal":
            sides = tuple(abs(hi - lo) for lo, hi in self._limits())  # type: ignore[assignment]
        x, y, z = (float(s) / (max(sides) or 1.0) for s in sides)  # type: ignore[arg-type]
        return x, y, z

    def _around(self) -> tuple[float, float, float, float, float, float]:
        """The start and span of the cube around the box, along x, y and z. The
        engine and the browser viewer place the data in it."""
        out: list[float] = []
        for (lo, hi), side in zip(self._limits(), self._sides(), strict=True):
            span = ((hi - lo) or 1.0) / side
            out += [(lo + hi) / 2 - span / 2, span]
        return tuple(out)  # type: ignore[return-value]

    def _limits(self) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
        """The ``(x, y, z)`` ranges shown."""
        spans: list[tuple[float, float] | None] = [None, None, None]
        for m in self._artists:
            assert isinstance(m, Mark3D)
            cols = [m.xs, m.ys, m.zs]
            if m.extra is not None:
                cols = [data.plus(c, e) for c, e in zip(cols, m.extra, strict=True)] + cols
            for i in range(3):
                for c in cols[i::3]:
                    spans[i] = data.union(spans[i], _core.finite_range(c))
        x, y, z = (axis.view(span) for axis, span in zip(self._axes, spans, strict=True))
        return x, y, z

    def get_xlim(self) -> tuple[float, float]:
        """The x range that will be shown."""
        return self._limits()[0]

    def get_ylim(self) -> tuple[float, float]:
        """The y range that will be shown."""
        return self._limits()[1]

    def get_zlim(self) -> tuple[float, float]:
        """The z range that will be shown."""
        return self._limits()[2]

    def _box(self) -> Box:
        x, y, z = (tuple(sorted(r)) for r in self._limits())
        return x, y, z  # type: ignore[return-value]

    # -- rendering --------------------------------------------------------------

    def _measure(self, canvas: Canvas, size: tuple[float, float], room: Rooms = ANY) -> Layout:
        plan = Layout()
        plan.margins.top += measure_colorbars(canvas, self._colorbars, plan, size, room)
        measure_legend(canvas, self._legend, self._artists, plan, size)
        measure_title(canvas, self, plan, room[0])
        return plan

    def _ticks(self) -> tuple[Ticks3D, Ticks3D, Ticks3D]:
        out = []
        for (lo, hi), side in zip(self._limits(), self._sides(), strict=True):
            span = (hi - lo) or 1.0
            ticks: Ticks3D = []
            # A short side has fewer, but two if it can: one alone gives no scale.
            for most in range(max(2, round(5 * side**0.5)), 7):
                ticks = [
                    (((v - lo) / span - 0.5) * side, s)
                    for v, s in nice_ticks(lo, hi, most, self.theme.unicode_minus)
                    if -1e-9 <= (v - lo) / span <= 1 + 1e-9
                ]
                if len(ticks) > 1:
                    break
            out.append(ticks)
        return out[0], out[1], out[2]

    def _fit(
        self,
        canvas: Canvas,
        cam: Camera,
        rect: Rect,
        half: Vec3,
        ticks: tuple[Ticks3D, Ticks3D, Ticks3D],
    ) -> tuple[float, Vec2, list[_Lettering]]:
        """The scale and middle of the box at which it and its labels fit in
        ``rect``, and those labels, placed relative to that middle."""
        x, y, w, h = rect
        hx, hy, hz = half
        reach = _core.box_reach(self.elev, self.azim, (2 * hx, 2 * hy, 2 * hz))
        bw, bh = (2 * r or 1.0 for r in reach)
        full = scale = min(w / bw, h / bh) * CUBE_FILL
        while True:
            letters = self._letters(canvas, cam, half, scale, w / 2, ticks)
            boxes = [t.box for t in letters]
            left = min([-bw / 2 * scale, *(b[0] for b in boxes)])
            top = min([-bh / 2 * scale, *(b[1] for b in boxes)])
            right = max([bw / 2 * scale, *(b[0] + b[2] for b in boxes)])
            bottom = max([bh / 2 * scale, *(b[1] + b[3] for b in boxes)])
            # Labels keep their size, so the box gives way by what is missing.
            over = max((right - left - w) / bw, (bottom - top - h) / bh)
            if over <= 1e-6 or scale <= CUBE_MIN * full:
                break
            scale = max(scale - over - 1e-6, CUBE_MIN * full)
        if over > 1e-6:
            data.warn(
                f"the labels of a 3D plot do not fit in {w:.0f} x {h:.0f} pt, so some stick out; "
                "shorten them or make the figure larger"
            )
        cx = within(x + w / 2 + (left + right) / 2, right - left, (x, x + w)) - (left + right) / 2
        cy = within(y + h / 2 + (top + bottom) / 2, bottom - top, (y, y + h)) - (top + bottom) / 2
        return scale, (cx, cy), letters

    def _letters(
        self,
        canvas: Canvas,
        cam: Camera,
        half: Vec3,
        scale: float,
        wrap: float,
        ticks: tuple[Ticks3D, Ticks3D, Ticks3D],
    ) -> list[_Lettering]:
        """The labels around a box of this scale, relative to its middle: each
        pushed out from its edge by its own size, and none over another."""
        th, (hx, hy, hz) = canvas.theme, half

        def at(p: Vec3) -> Vec2:
            sx, sy, _ = cam.view(p)
            return sx * scale, -sy * scale

        zb = cam.back(half)[2]
        # The lower edges for x and y, and the leftmost one for z.
        x_edge = max((-hy, hy), key=lambda v: at((0.0, v, zb))[1])
        y_edge = max((-hx, hx), key=lambda v: at((v, 0.0, zb))[1])
        z_edge = min(((-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)), key=lambda c: at((*c, 0.0)))
        edges: list[tuple[Callable[[float], Vec3], float, Ticks3D, Label | None]] = [
            (lambda t: (t, x_edge, zb), hx, ticks[0], self.xlabel),
            (lambda t: (y_edge, t, zb), hy, ticks[1], self.ylabel),
            (lambda t: (*z_edge, t), hz, ticks[2], self.zlabel),
        ]
        out: list[_Lettering] = []
        names: list[tuple[Vec2, Vec2, Label]] = []
        size = th.tick_label_size
        for point, end, edge_ticks, name in edges:
            (ax, ay), (bx, by), middle = at(point(-end)), at(point(end)), at(point(0.0))
            nx, ny = ay - by, bx - ax
            length = math.hypot(nx, ny)
            if length < size:  # seen end on, so there is nothing to read off it
                continue
            if nx * middle[0] + ny * middle[1] < 0:  # must point away from the cube
                nx, ny = -nx, -ny
            normal = nx / length, ny / length
            row = []
            for t, text in edge_ticks:
                e = canvas.measure(text, size)
                row.append(_boxed(at(point(t)), normal, (e.width / 2, e.height / 2), []))
            taken = [t.box for t in out]
            for i in thinned(row, 2.0):
                # Two edges meet at a corner, where one label must do.
                if not any(touch(row[i], b, 2.5) for b in taken):
                    out.append(_Lettering(edge_ticks[i][1], size, "normal", row[i]))
            if name:
                names.append((middle, normal, name))
        size, weight = th.axis_label_size, th.axis_label_weight
        for middle, normal, name in names:
            name = canvas.wrap(name, wrap, size, weight)
            e = canvas.measure(name, size, weight)
            box = _boxed(middle, normal, (e.width / 2, e.height / 2), [t.box for t in out])
            out.append(_Lettering(name, size, weight, box))
        return out

    def _draw(self, canvas: Canvas, plan: Layout, place: Place) -> None:
        rect, cam = place.plot, Camera(self.elev, self.azim)
        hx, hy, hz = half = _half(self._sides())
        xt, yt, zt = self._ticks()
        scale, (ccx, ccy), letters = self._fit(canvas, cam, rect, half, (xt, yt, zt))
        frame = (*self._around(), ccx, ccy, scale)

        def unit(p: Vec3) -> tuple[float, float, float]:
            sx, sy, d = cam.view(p)
            return ccx + sx * scale, ccy - sy * scale, d

        xb, yb, zb = cam.back(half)

        pane_fill, pane_edge, grid = _pane_colors(canvas.theme)

        def pane(corners: list[Vec3], lines: list[tuple[Vec3, Vec3]]) -> None:
            pts = [unit(p) for p in corners]
            canvas.path(
                [p[0] for p in pts],
                [p[1] for p in pts],
                fill=pane_fill,
                close=True,
                stroke=pane_edge,
                width=0.8,
            )
            if lines:
                ends = [(unit(a), unit(b)) for a, b in lines]
                canvas.segments(
                    [a[0] for a, _ in ends],
                    [a[1] for a, _ in ends],
                    [b[0] for _, b in ends],
                    [b[1] for _, b in ends],
                    color=grid,
                    width=0.6,
                )

        pane(
            [(-hx, -hy, zb), (hx, -hy, zb), (hx, hy, zb), (-hx, hy, zb)],
            [((t, -hy, zb), (t, hy, zb)) for t, _ in xt]
            + [((-hx, t, zb), (hx, t, zb)) for t, _ in yt],
        )
        pane(
            [(xb, -hy, -hz), (xb, hy, -hz), (xb, hy, hz), (xb, -hy, hz)],
            [((xb, t, -hz), (xb, t, hz)) for t, _ in yt]
            + [((xb, -hy, t), (xb, hy, t)) for t, _ in zt],
        )
        pane(
            [(-hx, yb, -hz), (hx, yb, -hz), (hx, yb, hz), (-hx, yb, hz)],
            [((t, yb, -hz), (t, yb, hz)) for t, _ in xt]
            + [((-hx, yb, t), (hx, yb, t)) for t, _ in zt],
        )

        since = canvas.scene.count()  # what the legend must keep clear of
        marks = sorted(self._artists, key=lambda a: a.zorder)
        parts = [part for m in marks for part in _pieces(m, self._box())]  # type: ignore[arg-type]
        # The marks hide parts of each other, so one alone cannot be pixels.
        with canvas.group(raster=any(m.rasterized for m in marks)):
            canvas.scene.solids(parts, self.elev, self.azim, frame)

        for t in letters:
            left, top, wide, high = t.box
            at = ccx + left + wide / 2, ccy + top + high / 2
            canvas.text(*at, t.text, t.size, weight=t.weight, ha="center", va="center")
        for cb, band, outset in plan.colorbars:
            draw_colorbar(canvas, cb, band, rect, outset, place)
        draw_title(canvas, self, plan, place, rect)
        draw_legend(canvas, self._legend, self._artists, plan, rect, since)

    # -- interactive export -------------------------------------------------------

    def _colorbar_images(
        self, width: float, height: float, more: list[ColorbarSpec]
    ) -> list[tuple[str, tuple[float, float], bytes]]:
        """The colorbars beside and below a plot in a cell of this size, and ``more``,
        as SVG files and their size: the viewer turns the plot, not these."""
        out = []
        for vertical in (True, False):
            bars = [cb for cb in self._colorbars if not cb.beside] + more
            bars = [cb for cb in bars if (cb.orientation == "vertical") == vertical]
            if not bars:
                continue
            line = self.theme.tick_label_size * 1.5
            size = (width - 2 * line, height - 2 * line)
            plan = Layout()
            above = measure_colorbars(Canvas(1, 1, self.theme, set()), bars, plan, size, ANY)
            if vertical:
                width = plan.margins.right + 1
                page, plot = (width, height), (0.0, line + above, 0.0, size[1] - above)
            else:
                page, plot = (width, plan.margins.bottom + 1), (line, 0.0, size[0], 0.0)
            canvas = Canvas(*page, self.theme, set())
            for cb, band, outset in plan.colorbars:
                draw_colorbar(canvas, cb, band, plot, outset, Place(plot, (0.0, 0.0, *page)))
            svg = canvas.scene.to_svg(dpi=300).encode()
            out.append(("beside" if vertical else "below", page, svg))
        return out

    def _payload(self) -> dict[str, Any]:
        """This axes as JSON for the browser viewer, in coordinates in which the box
        is centered and its longest side is 1."""
        x0, sx, y0, sy, z0, sz = self._around()
        xt, yt, zt = self._ticks()

        def place(v: float, lo: float, span: float) -> float:
            # Entries of skipped points may be missing; JSON has no NaN.
            return round((v - lo) / span - 0.5, 5) if math.isfinite(v) else 0.0

        def unit(
            xs: Sequence[float], ys: Sequence[float], zs: Sequence[float]
        ) -> list[list[float]]:
            return [
                [place(a, x0, sx), place(b, y0, sy), place(c, z0, sz)]
                for a, b, c in zip(xs, ys, zs, strict=True)
            ]

        marks = [
            {
                "kind": part.kind,
                "verts": unit(*part.cols),
                "items": part.items,
                "color": part.color,
                "colors": part.colors,
                "edge": part.edge,
                "width": part.width,
                "dash": part.dash,
                "marker": part.marker,
                "size": part.size,
                "sizes": part.sizes,
            }
            for m in sorted(self._artists, key=lambda a: a.zorder)
            for part in _pieces(m, self._box())  # type: ignore[arg-type]
        ]
        th = self.theme
        legend = None
        if self._legend is not None:
            items = _legend.entries(self._artists)
            inside = {
                "best": "upper right",
                "outside right": "upper right",
                "outside bottom": "lower center",
            }
            legend = {
                "loc": inside.get(self._legend.loc, self._legend.loc),
                "entries": [
                    {
                        "kind": k.kind,
                        "label": str(lbl),
                        "color": list(k.color),
                        "marker": k.marker,
                        "dash": dash(k.linestyle, k.linewidth)
                        if k.linestyle not in ("none",)
                        else None,
                    }
                    for lbl, k in items
                ],
            }
        return {
            "title": str(self.title) if self.title else None,
            "title_loc": self._title_loc,
            "letter": str(self._letter) if self._letter else None,
            "xlabel": str(self.xlabel) if self.xlabel else None,
            "ylabel": str(self.ylabel) if self.ylabel else None,
            "zlabel": str(self.zlabel) if self.zlabel else None,
            "elev": self.elev,
            "azim": self.azim,
            "half": _half(self._sides()),
            "xticks": xt,
            "yticks": yt,
            "zticks": zt,
            "marks": marks,
            "legend": legend,
            "theme": {
                **dict(zip(("pane_fill", "pane_edge", "grid"), _pane_colors(th), strict=True)),
                "text": list(th.text_color),
                "legend_fill": list(with_alpha(th.legend_facecolor, 0.85)),
                "legend_edge": list(th.legend_edgecolor),
                "tick_size": th.tick_label_size,
                "axis_size": th.axis_label_size,
                "title_size": th.title_size,
                "cube_fill": CUBE_FILL,
                "bg": list(th.figure_facecolor or (255, 255, 255, 255)),
            },
        }
