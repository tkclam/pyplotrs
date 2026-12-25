"""Where a figure writes its text, for tests of the layout.

`written(fig)` gives every line of text with the corners of its box on the
page, rotation included; `off_page` and `collisions` look for trouble in it.
"""

from __future__ import annotations

import math
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import combinations
from typing import Any

import pytest

import pyplotrs as pp
from pyplotrs._canvas import IDENTITY, Canvas

Point = tuple[float, float]


@dataclass
class Written:
    text: str
    #: The corners in order around the box, from the capitals to the baseline.
    corners: list[Point]

    @property
    def box(self) -> tuple[float, float, float, float]:
        """``(left, top, right, bottom)``."""
        xs, ys = zip(*self.corners, strict=True)
        return min(xs), min(ys), max(xs), max(ys)

    @property
    def middle(self) -> Point:
        x0, y0, x1, y1 = self.box
        return (x0 + x1) / 2, (y0 + y1) / 2


def _then(m: Any, n: Any) -> Any:
    (a, b, c, d, e, f), (p, q, r, s, t, u) = m, n
    return (
        a * p + c * q,
        b * p + d * q,
        a * r + c * s,
        b * r + d * s,
        a * t + c * u + e,
        b * t + d * u + f,
    )


def written(fig: pp.Figure) -> list[Written]:
    """Renders ``fig`` and lists its text in drawing order."""
    out: list[Written] = []
    at = [IDENTITY]
    line, group = Canvas._draw_line, Canvas.group

    def draw_line(self: Canvas, x: float, y: float, what: Any, color: Any) -> None:
        a, b, c, d, e, f = at[-1]
        top = y - 0.72 * max((r.size for r in what.runs), default=0.0)
        right = x + what.extent.width
        corners = [
            (a * px + c * py + e, b * px + d * py + f)
            for px, py in ((x, top), (right, top), (right, y), (x, y))
        ]
        out.append(Written("".join(r.text for r in what.runs), corners))
        line(self, x, y, what, color)

    @contextmanager
    def spy_group(self: Canvas, transform: Any = IDENTITY, **kwargs: Any) -> Any:
        at.append(_then(at[-1], transform))
        with group(self, transform, **kwargs):
            yield
        at.pop()

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(Canvas, "_draw_line", draw_line)
        mp.setattr(Canvas, "group", spy_group)
        fig._render()
    return [w for w in out if w.text.strip()]


def find(fig: pp.Figure, text: str) -> Written:
    (w,) = (w for w in written(fig) if w.text == text)
    return w


def off_page(fig: pp.Figure) -> list[str]:
    """The texts that are not wholly on the page."""
    w, h = fig.size
    return [
        t.text for t in written(fig) if not all(0 <= x <= w and 0 <= y <= h for x, y in t.corners)
    ]


def _apart(p: list[Point], q: list[Point]) -> bool:
    """Whether a side of the box ``p`` separates it from ``q``."""
    for (x0, y0), (x1, y1) in zip(p, p[1:] + p[:1], strict=True):
        nx, ny, n = y1 - y0, x0 - x1, math.hypot(x1 - x0, y1 - y0) or 1.0
        a, b = ([(x * nx + y * ny) / n for x, y in c] for c in (p, q))
        if min(max(a), max(b)) - max(min(a), min(b)) <= 0.1:
            return True
    return False


def collisions(fig: pp.Figure) -> list[tuple[str, str]]:
    """The pairs of texts that are printed over each other."""
    return [
        (a.text, b.text)
        for a, b in combinations(written(fig), 2)
        if not _apart(a.corners, b.corners) and not _apart(b.corners, a.corners)
    ]
