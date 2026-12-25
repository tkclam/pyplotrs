"""Insets and stacked twin axes keep their labels clear of everything else."""

from __future__ import annotations

import pytest

import pyplotrs as pp

from .conftest import decode_png, pixel
from .drawn import frame, shapes
from .lettering import collisions, written


def test_nothing_of_the_parent_shows_behind_the_labels_of_an_inset():
    fig, ax = pp.subplots()
    ax.axhspan(-100, 100, color="C1")  # fills the plot
    ax.set(ylim=(0, 1), xlim=(0, 1))
    inset = ax.inset_axes((0.3, 0.3, 0.4, 0.4))
    inset.line([0, 1], [0, 1])
    everything = written(fig)
    _, _, rows = decode_png(fig.to_bytes("png", dpi=72))
    x0, y0, x1, y1 = frame(ax)
    labels = [w.box for w in everything if x0 < w.middle[0] < x1 and y0 < w.middle[1] < y1]
    assert len(labels) >= 6
    for left, top, right, bottom in labels:
        for x, y in ((left - 1, top - 1), (right + 1, bottom + 1)):
            r, _, b, _ = pixel(rows, round(x), round(y))
            assert r - b < 60, "the span shows through"


@pytest.mark.parametrize("bounds", [(0, 0, 0.4, 0.4), (0.6, 0.6, 0.4, 0.4), (0.02, 0.6, 0.4, 0.4)])
def test_an_inset_near_an_edge_keeps_its_labels_in_the_plot(bounds):
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1])
    inset = ax.inset_axes(bounds)
    inset.set(xlabel="x", ylabel="y")
    assert not collisions(fig)
    x0, y0, x1, y1 = frame(ax)
    names = [w for w in written(fig) if w.text in "xy"]
    assert len(names) == 2
    assert all(x0 < w.middle[0] < x1 and y0 < w.middle[1] < y1 for w in names)
    # Its size is what was asked for.
    a, b, c, d = frame(inset)
    assert (c - a, d - b) == pytest.approx((0.4 * (x1 - x0), 0.4 * (y1 - y0)))


def test_an_inset_meant_to_stick_out_stays_where_it_is():
    fig, ax = pp.subplots()
    inset = ax.inset_axes((-0.1, 0.5, 0.4, 0.4))
    fig._render()
    x0, _, x1, _ = frame(ax)
    assert frame(inset)[0] == pytest.approx(x0 - 0.1 * (x1 - x0))


@pytest.mark.parametrize("side", ["right", "top"])
def test_each_stacked_twin_has_a_spine_of_its_own(side):
    fig, ax = pp.subplots(figsize=(300, 260))
    ax.line([0, 1], [0, 1])
    twins = [ax.twinx() if side == "right" else ax.twiny() for _ in range(3)]
    for i, twin in enumerate(twins):
        twin.line([0, 1], [0, 10**i]) if side == "right" else twin.line([0, 10**i], [0, 1])
        twin.set(**{"ylabel" if side == "right" else "xlabel": f"axis {i}"})
    fig._render()
    x0, y0, x1, y1 = frame(ax)
    spines = set()
    for s in shapes(fig):
        if s.clipped or s.fill:
            continue
        for run in s.runs:
            (ax0, ay0), (ax1, ay1) = run[0], run[-1]
            if side == "right" and ax0 == ax1 >= x1 - 0.1 and abs(ay1 - ay0) > (y1 - y0) - 1:
                spines.add(round(ax0, 1))
            if side == "top" and ay0 == ay1 <= y0 + 0.1 and abs(ax1 - ax0) > (x1 - x0) - 1:
                spines.add(round(ay0, 1))
    assert len(spines) == 3
    assert not collisions(fig)
    # The next spine stands clear of the label before it.
    names = [next(w for w in written(fig) if w.text == f"axis {i}").box for i in range(3)]
    if side == "right":
        for box, spine in zip(names, sorted(spines)[1:], strict=False):
            assert spine - box[2] > 5
