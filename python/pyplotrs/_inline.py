"""Labels written into lines, such as the levels of contours.

Each stands in a gap of its line, along it, where the line is straight and others
are not in the way.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING

from ._canvas import dash
from .text import Label

if TYPE_CHECKING:
    from ._canvas import Canvas
    from .artists import Line, View

Point = tuple[float, float]

PAD = 2.0  # between the label and its line, in points
APART = 220.0  # between two labels of one line
CELL = 3.0  # how finely it is recorded where lines are
CROWDED = 5  # of the 27 places in a label, how many another line may be at
BENT = 0.35  # how far a line may bend away from its label, in heights of the text


def draw(canvas: Canvas, view: View, lines: list[tuple[Line, Label]], size: float) -> None:
    """Draw ``lines``, each with its label written into it wherever that fits."""
    paths = [(k, p) for k, (line, _) in enumerate(lines) for p in _paths(line, view)]
    taken: dict[tuple[int, int], set[int]] = {}
    for i, (_, path) in enumerate(paths):
        for x, y in path.walk(CELL):
            taken.setdefault((int(x // CELL), int(y // CELL)), set()).add(i)
    spots: list[_Spot] = []
    gaps: dict[int, list[tuple[float, float]]] = {}
    # The longest first, as they are the hardest to do without.
    for i in sorted(range(len(paths)), key=lambda i: -paths[i][1].length):
        k, path = paths[i]
        ext = canvas.measure(lines[k][1], size)
        box = ext.width, ext.ascent + ext.depth
        for spot in _choose(path, box, view, taken, i, spots):
            spots.append(spot)
            gaps.setdefault(i, []).append(spot.gap)
            canvas.text(
                *spot.at, lines[k][1], size, lines[k][0].color, ha="center", va="center",
                rotation=spot.angle,
            )  # fmt: skip
    for k, (line, _) in enumerate(lines):
        mine = [i for i, (owner, _) in enumerate(paths) if owner == k]
        if not any(i in gaps for i in mine):
            line.draw(canvas, view)
            continue
        xs: list[float] = []
        ys: list[float] = []
        for i in mine:
            for piece in paths[i][1].without(sorted(gaps.get(i, []))):
                xs += [math.nan, *(x for x, _ in piece)]
                ys += [math.nan, *(y for _, y in piece)]
        canvas.path(
            xs[1:],
            ys[1:],
            stroke=line.color,
            width=line.linewidth,
            dash=dash(line.linestyle, line.linewidth),
            cap="butt",
            join="round",
        )


@dataclass
class _Spot:
    """A place for a label."""

    at: Point
    angle: float  # in degrees, counter-clockwise
    size: tuple[float, float]
    #: The part of the line it takes, as distances along it.
    gap: tuple[float, float]

    def corners(self, pad: float = 0.0) -> list[Point]:
        c, s = math.cos(math.radians(self.angle)), -math.sin(math.radians(self.angle))
        w, h = self.size[0] / 2 + pad, self.size[1] / 2 + pad
        x, y = self.at
        return [
            (x + c * a - s * b, y + s * a + c * b) for a, b in ((-w, -h), (w, -h), (w, h), (-w, h))
        ]

    def hits(self, other: _Spot) -> bool:
        ours, theirs = self.corners(PAD), other.corners(PAD)
        for corners in (ours, theirs):
            for (x0, y0), (x1, y1) in pairwise(corners[:3]):
                a, b = (
                    [(x - x0) * (x1 - x0) + (y - y0) * (y1 - y0) for x, y in box]
                    for box in (ours, theirs)
                )
                if max(a) <= min(b) or max(b) <= min(a):
                    return False
        return True


class _Path:
    """A line on the page, by the distance along it."""

    def __init__(self, points: list[Point]) -> None:
        self.points = points
        self.along = [0.0]
        for a, b in pairwise(points):
            self.along.append(self.along[-1] + math.dist(a, b))
        self.length = self.along[-1]

    def at(self, s: float) -> Point:
        i = min(max(bisect_right(self.along, s) - 1, 0), len(self.points) - 2)
        (x0, y0), (x1, y1) = self.points[i], self.points[i + 1]
        step = self.along[i + 1] - self.along[i]
        f = min(max((s - self.along[i]) / step, 0.0), 1.0) if step else 0.0
        return x0 + f * (x1 - x0), y0 + f * (y1 - y0)

    def apart(self, s: float, t: float) -> float:
        """The distance along the line, the shorter way if it is closed."""
        d = abs(s - t)
        closed = math.dist(self.points[0], self.points[-1]) < 0.01
        return min(d, self.length - d) if closed else d

    def walk(self, step: float) -> list[Point]:
        n = max(1, math.ceil(self.length / step))
        return [self.at(self.length * i / n) for i in range(n + 1)]

    def part(self, a: float, b: float) -> list[Point]:
        i, j = bisect_right(self.along, a), bisect_left(self.along, b)
        return [self.at(a), *self.points[i:j], self.at(b)]

    def without(self, gaps: list[tuple[float, float]]) -> list[list[Point]]:
        ends = [0.0, *(v for gap in gaps for v in gap), self.length]
        return [self.part(a, b) for a, b in zip(ends[::2], ends[1::2], strict=True) if b > a]


def _paths(line: Line, view: View) -> list[_Path]:
    """The separate parts of ``line`` on the page."""
    out: list[list[Point]] = [[]]
    for x, y in zip(line.xs, line.ys, strict=True):
        p = view.tf.x(x), view.tf.y(y)
        if math.isfinite(p[0]) and math.isfinite(p[1]):
            out[-1].append(p)
        elif out[-1]:
            out.append([])
    return [_Path(points) for points in out if len(points) > 1]


def _choose(
    path: _Path,
    size: tuple[float, float],
    view: View,
    taken: dict[tuple[int, int], set[int]],
    own: int,
    spots: list[_Spot],
) -> list[_Spot]:
    """The best places for a label of this size along ``path``."""
    width, height = size[0] + 2 * PAD, size[1]
    if path.length < 2 * width or not height:
        return []
    x0, y0, x1, y1 = view.x + 1, view.y + 1, view.x + view.w - 1, view.y + view.h - 1
    n = min(200, max(1, int((path.length - width) / (width / 6))))
    found: list[tuple[float, _Spot]] = []
    for i in range(n + 1):
        s = (path.length - width) * i / n
        a, b = path.at(s), path.at(s + width)
        chord = math.dist(a, b)
        if chord < 0.9 * width:
            continue
        ux, uy = (b[0] - a[0]) / chord, (b[1] - a[1]) / chord
        inner = path.part(s, s + width)
        off = [(x - a[0]) * -uy + (y - a[1]) * ux for x, y in inner]
        bend = max(off) - min(off)
        if bend > BENT * height:
            continue
        middle = (max(off) + min(off)) / 2
        at = (a[0] + b[0]) / 2 - uy * middle, (a[1] + b[1]) / 2 + ux * middle
        angle = -math.degrees(math.atan2(uy, ux))
        angle -= 180 * math.ceil(angle / 180 - 0.5)  # never upside down
        spot = _Spot(at, angle, (width, height), (s, s + width))
        corners = spot.corners()
        if not all(x0 <= x <= x1 and y0 <= y <= y1 for x, y in corners):
            continue
        others = 0
        for j in range(-1, 2):
            for k in range(9):
                f, g = (k / 8 - 0.5) * width, j * height / 2
                x, y = at[0] + ux * f - uy * g, at[1] + uy * f + ux * g
                others += bool(taken.get((int(x // CELL), int(y // CELL)), set()) - {own})
        if others > CROWDED:
            continue
        center = (
            abs(at[0] - view.x - view.w / 2) / view.w + abs(at[1] - view.y - view.h / 2) / view.h
        )
        cost = 3 * bend / height + others / 4 + abs(angle) / 90 + center
        found.append((cost, spot))
    found.sort(key=lambda f: f[0])
    out: list[_Spot] = []
    for _, spot in found:
        far = all(path.apart(spot.gap[0], o.gap[0]) >= APART for o in out)
        if far and not any(spot.hits(o) for o in [*spots, *out]):
            out.append(spot)
    return out
