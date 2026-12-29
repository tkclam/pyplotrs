"""The labels and the legend of polar axes keep clear of the data and each other."""

from __future__ import annotations

import math

import numpy as np
import pytest

import pyplotrs as pp
from pyplotrs import _legend

from .drawn import shapes
from .lettering import collisions, off_page, written

THETA = np.linspace(0, 2 * np.pi, 200)


def petals(size=(300, 240), **settings):
    fig, ax = pp.subplots(projection="polar", figsize=size)
    ax.line(THETA, 1 + np.cos(3 * THETA), label="petal")
    ax.line(THETA, 1 + 0.5 * np.sin(2 * THETA), label="other")
    ax.set(**settings)
    return fig, ax


def disc(fig):
    left, top, right, bottom = max(
        (s.bounds for s in shapes(fig) if len(s.points) > 100 and not s.clipped),
        key=lambda b: b[2] - b[0],
    )
    return (left + right) / 2, (top + bottom) / 2, (right - left) / 2


def radial(fig):
    return [w for w in written(fig) if "." in w.text]


@pytest.fixture
def legend_box(monkeypatch):
    boxes = []

    def draw(canvas, box, x, y, original=_legend.draw):
        boxes.append((x, y, x + box.width, y + box.height))
        original(canvas, box, x, y)

    monkeypatch.setattr(_legend, "draw", draw)
    return lambda fig: (boxes.clear(), fig._render(), boxes[0])[2]


@pytest.mark.parametrize("size", [(300, 240), (200, 200), (420, 220), (200, 300)])
@pytest.mark.parametrize("loc", ["best", "upper left", "lower right"])
def test_a_legend_in_a_corner_covers_neither_the_disc_nor_its_labels(size, loc, legend_box):
    fig, ax = petals(size)
    ax.legend(loc)
    x0, y0, x1, y1 = legend_box(fig)
    cx, cy, radius = disc(fig)
    assert math.hypot(max(x0 - cx, 0, cx - x1), max(y0 - cy, 0, cy - y1)) > radius
    for w in written(fig):
        if "°" in w.text:
            left, top, right, bottom = w.box
            assert left > x1 or right < x0 or top > y1 or bottom < y0, w.text
    assert not off_page(fig) and not collisions(fig)


def test_a_disc_with_room_beside_it_makes_way_without_shrinking():
    fig, ax = petals((420, 220))
    before = disc(fig)
    ax.legend()
    assert disc(fig) == pytest.approx(before)
    fig, ax = petals((300, 240))
    before = disc(fig)
    ax.legend()
    after = disc(fig)
    assert after[2] == pytest.approx(before[2], abs=0.01) and after[0] < before[0]


def test_radial_labels_stand_where_the_data_leave_room():
    fig, _ = petals()
    curves = np.array([p for s in shapes(fig) if s.clipped for p in s.points])
    labels = radial(fig)
    assert [w.text for w in labels] == ["0.5", "1.0", "1.5"]
    for w in labels:
        left, top, right, bottom = w.box
        x, y = curves.T
        assert not np.any((x > left) & (x < right) & (y > top) & (y < bottom)), w.text


def test_the_label_at_the_rim_is_left_out():
    fig, _ = petals()
    cx, cy, radius = disc(fig)
    assert all(math.dist((cx, cy), p) < radius for w in radial(fig) for p in w.corners)


def test_an_angle_that_was_asked_for_is_kept():
    fig, _ = petals(rlabel_angle=0)
    cx, cy, radius = disc(fig)
    assert [w.corners[3] for w in radial(fig)] == [
        pytest.approx((cx + f * radius + 2, cy), abs=0.1) for f in (0.25, 0.5, 0.75)
    ]


@pytest.mark.parametrize("size", [90, 110, 150])
def test_radial_labels_of_small_axes_do_not_touch(size):
    fig, ax = pp.subplots(projection="polar", figsize=(size, size))
    ax.line(THETA, np.ones(200))
    assert not collisions(fig) and radial(fig)
