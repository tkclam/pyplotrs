"""Swarms: every value as a point, none covering another."""

import math
from itertools import combinations, pairwise

import pytest

import pyplotrs as pp
from pyplotrs import _core

from .drawn import RED, data, frame, page, shapes


def centers(fig, color=RED):
    return [p for s in shapes(fig) if s.kind == "marker" and s.fill == color for p in s.points]


def normal(n, seed=1):
    np = pytest.importorskip("numpy")
    return np.random.default_rng(seed).normal(size=n).tolist()


@pytest.mark.parametrize("orientation", ["vertical", "horizontal"])
@pytest.mark.parametrize("values", [normal(60), [1.0] * 9, [1, 2, 2, 2, 3, 3], [5]])
def test_points_stand_at_their_values_and_touch_no_other(values, orientation):
    fig, ax = pp.subplots(figsize=(300, 300))
    ax.swarmplot([values], color="r", size=5, orientation=orientation)
    at = centers(fig)
    along = 1 if orientation == "vertical" else 0
    assert sorted(data(ax, p)[along] for p in at) == pytest.approx(sorted(values), abs=0.02)
    assert min((math.dist(p, q) for p, q in combinations(at, 2)), default=9) > 5 - 0.01
    middle = page(ax, 0, 0)[1 - along]
    assert min(abs(p[1 - along] - middle) for p in at) == pytest.approx(0, abs=0.01)


def test_a_swarm_is_as_narrow_as_it_can_be():
    aside = _core.swarm([0, 10, 20, 20, 20], 4, 100)
    assert aside[:2] == [0, 0]
    assert sorted(aside[2:]) == pytest.approx([-4, 0, 4])
    a, b = _core.swarm([0, 3], 5, 100)
    assert (a, abs(b)) == pytest.approx((0, 4))  # 3, 4, 5


def test_too_many_points_overlap_evenly_in_their_room():
    fig, ax = pp.subplots(figsize=(300, 300))
    ax.swarmplot([normal(4000), [1.0] * 500], color="r", size=5, width=0.6)
    x = [data(ax, p)[0] for p in centers(fig)]
    assert len(x) == 4500
    reach = 2.5 / (page(ax, 1, 0)[0] - page(ax, 0, 0)[0])
    row = sorted(v for v in x if v > 0.5)
    assert (row[0], row[-1]) == pytest.approx((0.7 + reach, 1.3 - reach), abs=0.01)
    steps = [b - a for a, b in pairwise(row)]
    assert max(steps) == pytest.approx(min(steps), abs=1e-4)
    assert max(abs(v) for v in x if v < 0.5) <= 0.3


def test_missing_values_are_left_out():
    assert all(map(math.isnan, _core.swarm([math.nan, math.inf], 5, 9)))
    fig, ax = pp.subplots()
    ax.swarmplot([[1, math.nan, 2], [], [math.nan]], color="r")
    assert len(centers(fig)) == 2
    assert ax.get_xlim()[0] < -0.4 and ax.get_xlim()[1] > 2.4


def test_groups_have_names_and_colors():
    fig, ax = pp.subplots()
    blue = (0, 0, 255, 255)
    swarm = ax.swarmplot({"control": [1, 2], "drug": [3]}, color=["r", "b"])
    assert list(ax.get_xticklabels()) == ["control", "drug"]
    assert (len(centers(fig)), len(centers(fig, blue))) == (2, 1)
    swarm.color = "b"
    assert (len(centers(fig)), len(centers(fig, blue))) == (0, 3)
    with pytest.raises(ValueError, match="got 1 colors for 2 datasets"):
        ax.swarmplot([[1], [2]], color=["r"])


def test_a_swarm_goes_over_a_box_plot():
    fig, ax = pp.subplots()
    ax.swarmplot([[1, 2, 3]], color="r")
    ax.boxplot([[1, 2, 3]], color="k", showfliers=False)
    kinds = [s.fill == RED for s in shapes(fig) if s.clipped and (s.fill or s.stroke)]
    assert kinds.index(True) > max(i for i, red in enumerate(kinds) if not red)


def test_points_follow_a_log_axis():
    fig, ax = pp.subplots()
    ax.swarmplot([[1, 10, 100, 100]], color="r")
    ax.set(yscale="log")
    ys = sorted(p[1] for p in centers(fig))
    top, bottom = frame(ax)[1], frame(ax)[3]
    assert ys[0] == pytest.approx(ys[1]) and ys[2] - ys[1] == pytest.approx(ys[3] - ys[2], abs=0.05)
    assert top < ys[0] and ys[3] < bottom
