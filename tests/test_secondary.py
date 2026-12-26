"""Secondary axes show the values of an axis in another unit."""

from __future__ import annotations

import datetime as dt
import itertools
import math

import pytest

import pyplotrs as pp
from pyplotrs.secondary import Converted

from .drawn import data, frame, shapes
from .lettering import collisions, off_page, written

INF = math.inf


def number(text: str) -> float:
    return float(text.replace("\N{MINUS SIGN}", "-"))


def labels(fig, ax, side="top"):
    """What the labels on this side say, each with its place along the plot, as a value
    of the axis across from it."""
    lines = written(fig)
    _left, top, right, _ = frame(ax)
    beyond = {"top": lambda x, y: y < top, "right": lambda x, y: x > right}[side]
    return [
        (w.text, data(ax, w.middle)[side == "right"])
        for w in lines
        if beyond(*w.middle) and any(c.isdigit() for c in w.text)
    ]


CONVERSIONS = {
    "factor": (0.5, (0, 90), {}),
    "falling": (lambda c: 100 - 3 * c, (0, 90), {}),
    "offset": (lambda c: c * 9 / 5 + 32, (-40, 45), {}),
    "reciprocal": (lambda nm: 1239.84 / nm, (380, 750), {}),
    "pole": (lambda f: 1 / f, (0, 100), {}),
    "decibel": (lambda v: 20 * math.log10(v), (0, 1), {}),
    "square": (lambda v: v * v, (1, 30), {}),
    "on log": (lambda f: 1 / f, (0.01, 2000), {"xscale": "log", "yscale": "log"}),
    "inverted": (0.5, (0, 90), {"xinverted": True, "yinverted": True}),
    "broken": (0.1, (0, 90), {"xbreak": (20, 70), "ybreak": (20, 70)}),
    "a pinned end": (0.1, (0, 90), {"xlim": (0.1, 0.7), "ylim": (0.1, 0.7)}),
}


@pytest.mark.parametrize("side", ["top", "right"])
@pytest.mark.parametrize("name", CONVERSIONS)
def test_every_tick_stands_at_the_value_it_names(name, side):
    convert, span, settings = CONVERSIONS[name]
    fig, ax = pp.subplots(figsize=(260, 220))
    ax.line(span, span)
    ax.set(**settings)
    add = ax.secondary_xaxis if side == "top" else ax.secondary_yaxis
    second = add(convert, label="other unit")
    if name == "on log":
        second.set(formatter="{x:g}")  # not as powers
    if name == "broken":  # the plot is cut there, so `data` cannot tell
        found = [number(text) for text, _ in labels(fig, ax, side)]
        assert found and all(v <= 2 or v >= 7 for v in found)
        return
    f = convert if callable(convert) else lambda v: v * convert
    found = labels(fig, ax, side)
    assert len(found) >= 3
    lo, hi = ax.get_xlim() if side == "top" else ax.get_ylim()
    for text, at in found:
        # The middle of a label is within half a point of its tick.
        k = ax.xaxis.scale.transform
        near = [ax.xaxis.scale.inverse(k(at) + e * abs(k(hi) - k(lo)) / 200) for e in (-1, 1)]
        ends = sorted(
            f(v) if v > 0 or name in ("factor", "offset", "falling") else -INF for v in near
        )
        assert ends[0] <= number(text) <= ends[1], (text, at)
    assert not collisions(fig) and not off_page(fig)


def test_ticks_and_their_labels_can_be_set():
    fig, ax = pp.subplots()
    ax.line([0, 90], [0, 1])
    top = ax.secondary_xaxis(1 / 30)
    top.set(label="time (s)", ticks=[0, 1, 2.5, 99])
    assert [t for t, _ in labels(fig, ax)] == ["0", "1", "2.5"]  # 99 is out of sight
    top.set(ticks=[1, 2], ticklabels=["t1", "t2"])
    assert [t for t, _ in labels(fig, ax)] == ["t1", "t2"]
    top.set(ticks=None, formatter="{x:.2f} s")
    assert "2.00 s" in [t for t, _ in labels(fig, ax)]
    top.set(ticklabels=[])
    assert not labels(fig, ax)
    assert "time (s)" in [w.text for w in written(fig)]
    top.set(ticks=[1, 2], ticklabels=None, formatter=None, minor=4)
    assert [t for t, _ in labels(fig, ax)] == ["1", "2"]


def test_curved_conversions_have_ticks_all_along_the_axis():
    def gaps(convert, view):
        scale = Converted(pp.scales.Linear(), convert, view)
        lo, hi = sorted((scale._values[0], scale._values[-1]))
        ticks, _ = scale.locate(lo, hi, 7)
        t0, t1 = scale.transform(lo), scale.transform(hi)
        at = [t0, *(scale.transform(v) for v, _ in ticks), t1]
        return [(b - a) / (t1 - t0) for a, b in itertools.pairwise(at)]

    for convert, view in [
        (lambda f: 1 / f, (0.5, 100)),
        (lambda v: 20 * math.log10(v), (0.001, 1)),
        (math.sqrt, (0, 1000)),
        (math.exp, (0, 10)),
    ]:
        between = gaps(convert, view)
        assert max(between) < 0.55, between
        assert min(between[1:-1]) > 0.08, between


def test_a_conversion_is_undone_exactly():
    scale = Converted(pp.scales.Log(), lambda f: 3 / f + 1, (0.2, 5e4))
    for f in (0.2, 1, 7, 333, 5e4):
        t = scale.transform(3 / f + 1)
        assert scale.inverse(t) == pytest.approx(3 / f + 1, rel=1e-9)
        assert -t == pytest.approx(math.log10(f), abs=1e-6)
    assert math.isnan(scale.transform(0.5))


def test_secondary_axes_stack_with_twins():
    fig, ax = pp.subplots(figsize=(360, 240))
    ax.line([0, 1], [0, 1])
    twin = ax.twinx()
    twin.line([0, 1], [5, 3])
    ax.secondary_yaxis(100, label="percent")
    twin.secondary_yaxis(1000, label="milli")
    assert not collisions(fig) and not off_page(fig)
    names = {w.text: w.middle[0] for w in written(fig)}
    assert names["percent"] < names["milli"]
    said = [
        number(w.text) for w in written(fig) if w.middle[0] > names["percent"] and w.text != "milli"
    ]
    assert min(said) == 3000 and max(said) == 5000


def test_dates_are_given_as_days():
    fig, ax = pp.subplots(figsize=(300, 200))
    start = dt.datetime(2026, 3, 1)
    ax.line([start + dt.timedelta(days=d) for d in range(10)], range(10))
    first = pp.scales.date2num(start)
    ax.secondary_xaxis(lambda day: day - first, label="day of the experiment")
    assert ("2", pytest.approx(first + 2, abs=0.1)) in [
        (t, x) for t, x in labels(fig, ax) if t == "2"
    ]


def test_the_title_and_other_panels_make_room():
    fig, axs = pp.subplots(2, 2, figsize=(300, 260))
    for ax in (a for row in axs for a in row):
        ax.line([0, 1], [0, 1])
        ax.set(title="title", xlabel="x")
        ax.secondary_xaxis(10, label="ten times")
    assert not collisions(fig) and not off_page(fig)
    assert len(shapes(fig)) > 8


@pytest.mark.parametrize(
    ("convert", "error", "message"),
    [
        (0, ValueError, "a factor other than 0"),
        ("2", TypeError, "convert must be a number"),
        (math.nan, ValueError, "convert must be finite"),
    ],
)
def test_what_cannot_convert_is_refused(convert, error, message):
    _, ax = pp.subplots()
    with pytest.raises(error, match=message):
        ax.secondary_xaxis(convert)


def test_a_constant_has_no_axis():
    fig, ax = pp.subplots()
    ax.secondary_xaxis(lambda v: 3)
    with pytest.raises(ValueError, match="must rise or fall along the axis, but it gives 3 at"):
        fig.to_bytes("svg")


def test_settings_say_what_to_use():
    _, ax = pp.subplots()
    top = ax.secondary_xaxis(2)
    with pytest.raises(TypeError, match=r"set\(\) has no option 'xlabel'"):
        top.set(xlabel="time")
    with pytest.raises(AttributeError, match=r"use set\(label=\.\.\.\)"):
        top.label = "time"
    with pytest.raises(ValueError, match="got 1 ticklabels for 2 ticks"):
        top.set(ticks=[1, 2], ticklabels=["a"])
