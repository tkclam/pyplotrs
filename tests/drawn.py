"""Reads a rendered figure back, so tests can compare what was drawn with the data.

The SVG backend writes every mark as shapes in page points, y down, and all
backends draw the same scene, so checking the SVG checks the placement of all::

    fig, ax = pp.subplots()
    ax.bar([1, 2], [3, 4], color="r")
    bars = [s for s in shapes(fig) if s.fill == (255, 0, 0, 255)]
    assert box(ax, bars[0]) == pytest.approx((0.7, 0.0, 1.3, 3.0), abs=0.01)
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

import pyplotrs as pp

Point = tuple[float, float]
RGBA = tuple[int, int, int, int]

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:e-?\d+)?")
_COMMAND = re.compile(r"([MLCQZ])([^MLCQZ]*)")
_XLINK = "{http://www.w3.org/1999/xlink}href"


@dataclass
class Shape:
    """One ``<path>``, marker or ``<image>``, in page points."""

    kind: str
    #: The vertices of each subpath (curves contribute their end points).
    runs: list[list[Point]] = field(default_factory=list)
    fill: RGBA | None = None
    stroke: RGBA | None = None
    width: float = 0.0
    dash: list[float] | None = None
    #: Drawn inside a clip region, as marks are (spines and ticks are not).
    clipped: bool = False
    #: ``<image>`` only: the PNG as embedded.
    png: bytes = b""

    @property
    def points(self) -> list[Point]:
        return [p for run in self.runs for p in run]

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        """``(left, top, right, bottom)`` on the page."""
        xs, ys = zip(*self.points, strict=True)
        return min(xs), min(ys), max(xs), max(ys)


def _rgba(node: dict[str, str], name: str) -> RGBA | None:
    c = node.get(name, "none")
    if c == "none":
        return None
    a = float(node.get(f"{name}-opacity", 1.0)) * float(node.get("opacity", 1.0))
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16), round(a * 255)


def _runs(d: str) -> list[list[Point]]:
    runs: list[list[Point]] = []
    for cmd, args in _COMMAND.findall(d):
        v = [float(n) for n in _NUMBER.findall(args)]
        if cmd == "M":
            runs.append([])
        if v:
            runs[-1].append((v[-2], v[-1]))
    return runs


def _apply(m: tuple[float, ...], p: Point) -> Point:
    return m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5]


def _compose(m: tuple[float, ...], n: tuple[float, ...]) -> tuple[float, ...]:
    a, b = _apply((*m[:4], 0.0, 0.0), (n[0], n[1])), _apply((*m[:4], 0.0, 0.0), (n[2], n[3]))
    return (*a, *b, *_apply(m, (n[4], n[5])))


def shapes(fig: pp.Figure) -> list[Shape]:
    """Every shape the figure draws, in drawing order. Text is left out; see
    `texts`."""
    import base64

    root = ET.fromstring(fig.to_bytes("svg"))
    out: list[Shape] = []

    def walk(node: ET.Element, m: tuple[float, ...], paint: dict[str, str], clipped: bool) -> None:
        for child in node:
            tag = child.tag.rpartition("}")[2]
            at = {**paint, **child.attrib}
            # Groups are translucent as a whole, so opacities multiply.
            at["opacity"] = str(float(paint.get("opacity", 1)) * float(child.get("opacity", 1)))
            if tag == "g":
                t = child.get("transform")
                inner = _compose(m, tuple(map(float, _NUMBER.findall(t)))) if t else m
                walk(child, inner, at, clipped or "clip-path" in child.attrib)
                continue
            if tag == "path":
                runs = [[_apply(m, p) for p in run] for run in _runs(child.get("d", ""))]
                s = Shape("path", runs)
            elif tag == "use":
                s = Shape("marker", [[_apply(m, (float(at["x"]), float(at["y"])))]])
            elif tag == "image":
                x, y, w, h = (float(at[k]) for k in ("x", "y", "width", "height"))
                corners = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
                s = Shape("image", [[_apply(m, p) for p in corners]])
                s.png = base64.b64decode(at[_XLINK].partition(",")[2])
            else:
                continue
            s.fill, s.stroke = _rgba(at, "fill"), _rgba(at, "stroke")
            s.width = float(at.get("stroke-width", 1.0)) if s.stroke else 0.0
            if "stroke-dasharray" in at:
                s.dash = [float(v) for v in _NUMBER.findall(at["stroke-dasharray"])]
            s.clipped = clipped
            out.append(s)

    walk(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), {}, False)
    return out


def marks(fig: pp.Figure) -> list[Shape]:
    """The shapes drawn inside the plot area: marks, not ticks and spines."""
    return [s for s in shapes(fig) if s.clipped]


def texts(fig: pp.Figure) -> list[tuple[str, Point]]:
    """Every piece of text with the page position it starts at. Rotated text
    is reported in its own rotated frame."""
    root = ET.fromstring(fig.to_bytes("svg"))
    return [
        ("".join(t.itertext()), (float(t.attrib["x"].split()[0]), float(t.attrib["y"].split()[0])))
        for t in root.iter("{http://www.w3.org/2000/svg}text")
    ]


def frame(ax: pp.Axes) -> tuple[float, float, float, float]:
    """``(left, top, right, bottom)`` of the plot area. Render first."""
    v = ax._last_view
    return v.x, v.y, v.x + v.w, v.y + v.h


def page(ax: pp.Axes, x: float, y: float) -> Point:
    """Where the data point ``(x, y)`` belongs on the page, worked out from the
    limits and the plot area, not from the transform being tested. Render first."""
    x0, y0, x1, y1 = frame(ax)
    fx, fy = (
        (axis.scale.transform(v) - a) / (axis.scale.transform(lim[1]) - a)
        for axis, lim, v in ((ax.xaxis, ax._last_view.xlim, x), (ax.yaxis, ax._last_view.ylim, y))
        for a in (axis.scale.transform(lim[0]),)
    )
    return x0 + fx * (x1 - x0), y1 - fy * (y1 - y0)


def data(ax: pp.Axes, p: Point) -> Point:
    """The data coordinates of the page point ``p``, on any scale. Render first."""
    x0, y0, x1, y1 = frame(ax)
    out = []
    for axis, lim, f in (
        (ax.xaxis, ax._last_view.xlim, (p[0] - x0) / (x1 - x0)),
        (ax.yaxis, ax._last_view.ylim, (y1 - p[1]) / (y1 - y0)),
    ):
        a, b = axis.scale.transform(lim[0]), axis.scale.transform(lim[1])
        out.append(axis.scale.inverse(a + f * (b - a)))
    return out[0], out[1]


def box(ax: pp.Axes, shape: Shape) -> tuple[float, float, float, float]:
    """``(x0, y0, x1, y1)`` of a shape in data coordinates, ``y0`` at its bottom."""
    left, top, right, bottom = shape.bounds
    return (*data(ax, (left, bottom)), *data(ax, (right, top)))


#: No theme draws in this color, so a mark given it can be told from the rest.
RED: RGBA = (255, 0, 0, 255)


def red(fig: pp.Figure) -> list[Shape]:
    """The shapes filled or stroked in `RED`."""
    return [s for s in shapes(fig) if RED in (s.fill, s.stroke)]


def outlines(ax: pp.Axes, fig: pp.Figure) -> list[list[Point]]:
    """The subpaths drawn in `RED`, in data coordinates."""
    return [[data(ax, p) for p in run] for s in red(fig) for run in s.runs]
