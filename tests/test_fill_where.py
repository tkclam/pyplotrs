"""Shading only a part of the region between two curves."""

import itertools
import math

import numpy as np
import pytest

import pyplotrs as pp

from .drawn import data, red

X = [0, 1, 2, 3, 4]


def regions(where, y1, y2=0, *, sideways=False, **settings):
    """The corners in data units of each red region, in order."""
    fig, ax = pp.subplots()
    ax.set(**settings)
    fill = ax.fill_betweenx if sideways else ax.fill_between
    fill(X, y1, y2, where=where, color="r", alpha=1)
    out = []
    for s in red(fig):
        for run in s.runs:
            corners = [data(ax, p) for p in run]
            corners = [(y, x) if sideways else (x, y) for x, y in corners]
            out.append(sorted({(round(x, 2) + 0.0, round(y, 2) + 0.0) for x, y in corners}))
    return sorted(out)


@pytest.mark.parametrize("sideways", [False, True])
def test_regions_end_where_the_curves_cross(sideways):
    y = [1, 1, -1, -3, 1]
    above = regions([v > 0 for v in y], y, sideways=sideways)
    assert above == [
        [(0, 0), (0, 1), (1, 0), (1, 1), (1.5, 0)],
        [(3.75, 0), (4, 0), (4, 1)],
    ]
    below = regions([v < 0 for v in y], y, sideways=sideways)
    assert below == [[(1.5, 0), (2, -1), (2, 0), (3, -3), (3, 0), (3.75, 0)]]


def test_regions_end_at_a_point_if_the_curves_do_not_cross():
    assert regions([0, 1, 1, 0, 0], [1, 2, 3, 4, 5]) == [[(1, 0), (1, 2), (2, 0), (2, 3)]]
    assert regions([0, 0, 1, 0, 0], [1, 2, 3, 4, 5]) == []  # one point has no width
    assert regions([0] * 5, [1, 2, 3, 4, 5]) == []


def test_curves_that_touch_end_there():
    y = [1, 0, -1, 0, 1]
    assert regions([v > 0 for v in y], y) == [[(0, 0), (0, 1), (1, 0)], [(3, 0), (4, 0), (4, 1)]]


def test_a_crossing_on_a_log_axis_is_where_the_drawn_lines_cross():
    ((*_, last),) = regions([1, 1, 0, 0, 0], [100, 100, 0.01, 0.01, 0.01], 1, yscale="log")
    assert last == pytest.approx((1.5, 1), abs=0.02)


def test_missing_values_stay_gaps():
    y = [1, 1, math.nan, 1, 1]
    assert regions([1, 1, 1, 1, 1], y) == regions(None, y)
    assert len(regions([1, 1, 0, 1, 1], y)) == 2
    assert regions([1, 1, math.nan, 0, 0], [1] * 5) == [[(0, 0), (0, 1), (1, 0), (1, 1)]]


def test_only_what_is_shaded_is_in_view():
    _, ax = pp.subplots()
    ax.fill_between(X, [1, 2, 3, 1000, 1000], where=np.array([1, 1, 1, 0, 0], bool))
    assert ax.get_ylim()[1] < 4


def test_where_needs_an_answer_for_each_point():
    _, ax = pp.subplots()
    with pytest.raises(ValueError, match=r"fill_between\(\): where"):
        ax.fill_between(X, X, where=[True, False])


def test_matches_a_fill_of_each_side_apart():
    """Above and below together cover what one fill does."""
    rng = np.random.default_rng(3)
    y = rng.normal(size=5)

    def area(where):
        total = 0.0
        fig, ax = pp.subplots()
        ax.set(ylim=(-4, 4))
        ax.fill_between(X, y, where=where, color="r", alpha=1)
        for run in (r for s in red(fig) for r in s.runs):
            p = [data(ax, q) for q in run]
            total += abs(
                sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1], strict=True))
            )
        return total / 2

    exact = sum(
        (abs(a) + abs(b)) / 2 if a * b >= 0 else (a * a + b * b) / (2 * (abs(a) + abs(b)))
        for a, b in itertools.pairwise(y)
    )
    assert area(y > 0) + area(y < 0) == pytest.approx(exact, rel=0.01)
