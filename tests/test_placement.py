"""Marks land where the data say."""

import pytest

import pyplotrs as pp

from .drawn import box, data, marks

RED = (255, 0, 0, 255)


def test_line_passes_through_its_points():
    fig, ax = pp.subplots()
    ax.line([0, 1, 2, 5], [3, -1, 4, 2], color=RED)
    (line,) = [s for s in marks(fig) if s.stroke == RED]
    got = [data(ax, p) for p in line.points]
    for p, want in zip(got, [(0, 3), (1, -1), (2, 4), (5, 2)], strict=True):
        assert p == pytest.approx(want, abs=0.01)


def test_markers_sit_on_their_points():
    fig, ax = pp.subplots()
    ax.scatter([1, 10, 1000], [2, 3, 4], color=RED)
    ax.set(xscale="log")
    got = [data(ax, s.points[0]) for s in marks(fig) if s.kind == "marker"]
    for p, want in zip(got, [(1, 2), (10, 3), (1000, 4)], strict=True):
        assert p == pytest.approx(want, rel=1e-3)


def test_bars_span_their_values():
    fig, ax = pp.subplots()
    ax.bar([1, 2], [3, -4], width=0.5, bottom=1, color=RED)
    got = [box(ax, s) for s in marks(fig) if s.fill == RED]
    assert got[0] == pytest.approx((0.75, 1, 1.25, 4), abs=0.01)
    assert got[1] == pytest.approx((1.75, -3, 2.25, 1), abs=0.01)
