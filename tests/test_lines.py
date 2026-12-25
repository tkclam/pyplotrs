"""How lines are drawn: simplification, dashes, colored and translucent lines."""

from __future__ import annotations

import math
from itertools import pairwise

import numpy as np
import pytest

import pyplotrs as pp

from .drawn import data, marks, page, shapes

RED = (255, 0, 0, 255)


def _line(fig):
    (line,) = [s for s in marks(fig) if s.stroke == RED]
    return line


def _distance(points: np.ndarray, run: np.ndarray) -> np.ndarray:
    """How far each point is from a polyline, each taken against every segment."""
    a, d = run[:-1], np.diff(run, axis=0)
    best = np.full(len(points), np.inf)
    for p0, v in zip(a, d, strict=True):
        w = points - p0
        t = np.clip(w @ v / max(v @ v, 1e-300), 0, 1)
        best = np.minimum(best, np.hypot(*(w - t[:, None] * v).T))
    return best


def _cases():
    rng = np.random.default_rng(1)
    n = 3000
    t = np.linspace(0, 1, n)
    spikes = np.zeros(n)
    spikes[::150] = 1
    return {
        "noise": (t, rng.normal(size=n)),
        "spikes": (t, spikes),
        "reversed": (t[::-1], rng.normal(size=n)),
        "walk": (rng.normal(size=n).cumsum(), rng.normal(size=n).cumsum()),
        "retraced": (np.tile([0.0, 1.0, 0.5], n // 3), np.tile([0.0, 0.0, 1.0], n // 3)),
        "closed": (np.cos(t * 40), np.sin(t * 40)),
    }


@pytest.mark.parametrize("name", list(_cases()))
def test_every_point_lies_on_the_drawn_line(name):
    x, y = _cases()[name]
    fig, ax = pp.subplots()
    ax.line(x, y, color="#ff0000")
    (run,) = _line(fig).runs
    want = np.array([page(ax, a, b) for a, b in zip(x, y, strict=True)])
    # The tolerance is 0.1 pt; SVG coordinates are rounded to 0.001 pt.
    assert _distance(want, np.array(run)).max() < 0.102


def test_a_path_that_doubles_back_keeps_its_peak():
    fig, ax = pp.subplots()
    ax.line([0, 0, 0, 1], [0, 1, 0, 0], color="#ff0000")
    assert max(data(ax, p)[1] for p in _line(fig).points) == pytest.approx(1, abs=1e-3)


@pytest.mark.parametrize("style", ["dashed", "dotted", "dashdot"])
def test_dashes_keep_their_gaps_at_any_width(style):
    share = {}
    for width in (0.8, 1.2, 2.0, 3.0, 8.0):
        fig, ax = pp.subplots()
        ax.line([0, 1], [0, 1], color="#ff0000", linestyle=style, linewidth=width)
        dash = _line(fig).dash
        gaps = [gap - width for gap in dash[1::2]]  # round caps reach into them
        assert min(gaps) > 0
        share[width] = sum(gaps) / sum(dash)
    assert share[3.0] == pytest.approx(share[1.2], abs=1e-3)
    assert share[8.0] == pytest.approx(share[1.2], abs=1e-3)


def test_legend_keys_and_lines_have_the_same_dashes():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1], color="#ff0000", linestyle="dashed", linewidth=3, label="a")
    ax.legend()
    drawn = [s.dash for s in shapes(fig) if s.stroke == RED]
    assert len(drawn) == 2 and drawn[0] == drawn[1]


def _length(shape) -> float:
    return sum(math.dist(a, b) for r in shape.runs for a, b in pairwise(r))


def test_a_colored_line_is_dashed_and_evenly_translucent():
    x = np.linspace(0, 1, 500)
    fig, ax = pp.subplots()
    ax.line(x, x, c=x, linestyle="dashed", alpha=0.4)
    drawn = marks(fig)
    assert len(drawn) > 50
    whole = math.dist(page(ax, 0, 0), page(ax, 1, 1))
    assert sum(map(_length, drawn)) == pytest.approx(whole * 4 / 7, rel=0.02)
    # The group is translucent as a whole, not each piece: they overlap.
    assert {s.stroke[3] for s in drawn} == {102}
    assert b'stroke-opacity="0.4' not in fig.to_bytes("svg")


def test_a_dashed_3d_line_has_gaps():
    ink = {}
    for style in ("solid", "dashed"):
        fig, ax = pp.subplots(projection="3d")
        t = np.linspace(0, 12, 300)
        ax.line(np.cos(t), np.sin(t), t, color="#ff0000", linestyle=style)
        ink[style] = sum(_length(s) for s in shapes(fig) if s.stroke == RED)
    assert ink["dashed"] == pytest.approx(ink["solid"] * 4 / 7, rel=0.02)


def test_bars_with_a_color_each_are_as_wide_as_with_one():
    widths = []
    for color in ("#ff0000", ["#ff0000", "#ff0000"]):
        fig, ax = pp.subplots()
        ax.bar([1, 2], [1, 2], color=color)
        s = next(s for s in marks(fig) if s.fill == RED)
        widths.append(s.bounds[2] - s.bounds[0] + s.width)
    assert widths[0] == widths[1]


def test_linestyle_none_draws_no_line():
    fig, ax = pp.subplots()
    ax.axhline(1, linestyle="none")
    ax.axline((0, 0), (1, 1), linestyle="none")
    ax.hlines([1], [0], [1], linestyle="none")
    ax.polygon([(0, 0), (1, 0), (1, 1)], edgecolor="#ff0000", linestyle="none")
    (only,) = marks(fig)
    assert only.fill and not only.stroke


def test_width_zero_draws_no_line():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1], linewidth=0)
    ax.line([0, 1], [0, 1], c=[0, 1], linewidth=0)
    ax.hlines([0.5], [0], [1], linewidth=0)
    assert not marks(fig)


@pytest.mark.parametrize("bad", [-1, float("nan"), float("inf")])
def test_unusable_widths_are_errors(bad):
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1], linewidth=bad)
    with pytest.raises(ValueError, match="line width"):
        fig.to_bytes("svg")
