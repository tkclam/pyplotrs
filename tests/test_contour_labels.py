"""Levels written into contour lines, and frames for what an inset magnifies."""

import itertools
import math

import pytest

import pyplotrs as pp

from .drawn import RED, data, frame, shapes
from .lettering import collisions, written

np = pytest.importorskip("numpy")
X = np.linspace(-3, 3, 80)
GX, GY = np.meshgrid(X, X)
FIELDS = {
    "rings": GX**2 + GY**2,
    "plane": GX + GY / 3,
    "hills": (1 - GX / 2 + GX**5 + GY**3) * np.exp(-(GX**2) - GY**2),
    "saddle": GX * GY,
}


def labeled(name, **options):
    fig, ax = pp.subplots(figsize=(300, 280))
    lines = ax.contour(X, X, FIELDS[name], color="r", labels=True, formatter="L{x:g}", **options)
    return fig, ax, lines


def words(fig):
    return [w for w in written(fig) if w.text.startswith("L")]


@pytest.mark.parametrize("name", FIELDS)
def test_each_label_stands_on_the_line_of_its_level(name):
    fig, ax, _ = labeled(name)
    at = {"rings": lambda x, y: x * x + y * y, "plane": lambda x, y: x + y / 3}
    f = at.get(name)
    found = words(fig)
    assert len(found) >= 4
    left, top, right, bottom = frame(ax)
    for w in found:
        level = float(w.text[1:].replace("\N{MINUS SIGN}", "-"))
        x, y = data(ax, w.middle)
        value = f(x, y) if f else FIELDS[name][np.abs(X - y).argmin(), np.abs(X - x).argmin()]
        assert value == pytest.approx(level, abs=0.25), (w.text, x, y)
        assert all(left <= x <= right and top <= y <= bottom for x, y in w.corners)
    assert not collisions(fig)


@pytest.mark.parametrize("name", FIELDS)
def test_lines_leave_a_gap_for_their_label(name):
    fig, _, _ = labeled(name)
    ink = [
        ((x0 + x1) / 2, (y0 + y1) / 2)
        for s in shapes(fig)
        if s.stroke == RED
        for run in s.runs
        for (x0, y0), (x1, y1) in itertools.pairwise(run)
    ]
    for w in words(fig):
        assert min(math.dist(w.middle, p) for p in ink) > 2.5, w.text


def test_labels_are_not_upside_down():
    fig, _, _ = labeled("rings")
    for w in words(fig):
        (x0, y0), (x1, y1) = w.corners[0], w.corners[1]
        assert x1 - x0 > -0.01 and (x1 - x0 > 0.01 or y1 < y0)


def test_lines_without_labels_are_whole():
    def ink(**options):
        fig, ax = pp.subplots()
        ax.contour(X, X, FIELDS["rings"], color="r", **options)
        return [s.runs for s in shapes(fig) if s.stroke == RED], written(fig)

    plain, texts = ink()
    cut, more = ink(labels=True)
    assert len(more) > len(texts)
    assert sum(map(len, cut)) > sum(map(len, plain))
    tiny, same = ink(labels=True, fontsize=300)  # no line is long enough
    assert tiny == plain and len(same) == len(texts)


def test_the_text_of_labels():
    fig, ax = pp.subplots()
    ax.contour(X, X, FIELDS["plane"], levels=[-1, 0, 0.5], labels=True, color="r")
    assert {"\N{MINUS SIGN}1", "0.5"} <= {w.text for w in written(fig)}
    lines = ax.contour(X, X, FIELDS["plane"], levels=[1], labels=True, formatter=lambda v: "one")
    assert "one" in {w.text for w in written(fig)}
    lines.remove()
    assert "one" not in {w.text for w in written(fig)}


# -- insets ----------------------------------------------------------------------------------------


def zoomed(xlim=(2, 4), ylim=(1, 3), bounds=(0.6, 0.6, 0.35, 0.35), **settings):
    fig, ax = pp.subplots(figsize=(300, 300))
    ax.line([1, 10], [1, 10])
    ax.set(xlim=(1, 10), ylim=(1, 10), **settings)
    inset = ax.inset_axes(bounds, zoom=True)
    inset.line([1, 10], [1, 10])
    inset.set(xlim=xlim, ylim=ylim)
    fig.to_bytes("svg")
    gray = [
        s
        for s in shapes(fig)
        if s.stroke == (128, 128, 128, 255) or s.stroke == (127,) * 3 + (255,)
    ]
    boxes = [s for s in gray if len(s.points) >= 4]
    return fig, ax, inset, boxes, [s for s in gray if len(s.points) == 2]


@pytest.mark.parametrize("scale", ["linear", "log"])
def test_the_frame_is_where_the_inset_looks(scale):
    _, ax, inset, (box,), lines = zoomed(xscale=scale, yscale=scale)
    x0, y1, x1, y0 = box.bounds
    assert [*data(ax, (x0, y0)), *data(ax, (x1, y1))] == pytest.approx([2, 1, 4, 3], abs=0.03)
    left, top, right, bottom = frame(inset)
    corners = [(left, top), (right, top), (left, bottom), (right, bottom)]
    ours = [(x0, y1), (x1, y1), (x0, y0), (x1, y0)]
    assert len(lines) == 2
    for line in lines:
        ends = [
            min(range(4), key=lambda i, p=p, c=c: math.dist(c[i], p))
            for p, c in zip(line.points, (ours, corners), strict=True)
        ]
        assert ends[0] == ends[1]
        assert math.dist(line.points[0], ours[ends[0]]) < 0.05
        assert math.dist(line.points[1], corners[ends[0]]) < 0.05


def test_the_frame_stays_in_the_plot():
    _, ax, _, (box,), _ = zoomed(xlim=(-5, 4), ylim=(5, 50), bounds=(0.6, 0.05, 0.3, 0.3))
    left, top, right, bottom = frame(ax)
    x0, y0, x1, y1 = box.bounds
    assert (x0, y0) == pytest.approx((left, top), abs=0.05) and x1 < right and y1 < bottom
    *_, boxes, lines = zoomed(xlim=(20, 30))
    assert not boxes and not lines


def test_insets_have_no_frame_unless_asked():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1])
    before = len(shapes(fig))
    ax.inset_axes((0.5, 0.1, 0.4, 0.4), zoom=False).line([0, 1], [0, 1])
    plain = len(shapes(fig)) - before
    ax.inset_axes((0.5, 0.1, 0.4, 0.4), zoom=True).line([0, 1], [0, 1])
    assert len(shapes(fig)) - before - plain > plain
    with pytest.raises(TypeError, match="zoom"):
        ax.inset_axes((0, 0, 1, 1), zoom="yes")
