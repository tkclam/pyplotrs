"""``Axes.set`` for limits, scales and ticks: what does not fit is an error."""

from __future__ import annotations

import datetime as dt
import math
from zoneinfo import ZoneInfo

import pytest

import pyplotrs as pp
from pyplotrs.scales import Date, date2num
from tests.drawn import texts


@pytest.mark.parametrize(
    ("scale", "limits", "needs"),
    [
        ("log", (0, 100), "positive"),
        ("log", (None, -1), "positive"),
        ("logit", (0, 1), "between 0 and 1"),
        ("linear", (0, math.inf), "finite"),
        ("linear", (math.nan, 1), "finite"),
    ],
)
def test_limits_outside_the_scale_are_an_error(scale: str, limits: tuple, needs: str):
    _, ax = pp.subplots()
    ax.line([1, 2, 3], [0.1, 0.5, 0.9])
    with pytest.raises(ValueError, match=f"ylim=.*{scale} axis must be {needs}"):
        ax.set(yscale=scale, ylim=limits)
    assert ax.get_yscale() == "linear"  # nothing has changed
    assert ax.get_ylim() == pytest.approx((0.06, 0.94))


def test_a_scale_that_does_not_fit_earlier_limits_is_an_error():
    _, ax = pp.subplots()
    ax.set(ylim=(0, 10))
    with pytest.raises(ValueError, match="positive"):
        ax.set(yscale="log")
    ax.set(yscale="log", ylim=None)


def test_ticklabels_need_their_ticks():
    _, ax = pp.subplots()
    ax.bar([0, 1, 2], [1, 2, 3])
    with pytest.raises(ValueError, match="xticklabels need xticks"):
        ax.set(xticklabels=["ctrl", "A", "B"])
    with pytest.raises(ValueError, match="got 2 xticklabels for 3 xticks"):
        ax.set(xticks=[0, 1, 2], xticklabels=["ctrl", "A"])
    with pytest.raises(ValueError, match="xticks must be finite"):
        ax.set(xticks=[0, math.nan])
    ax.set(xticks=[0, 1, 2], xticklabels=["ctrl", "A", "B"])
    assert ax.get_xticklabels() == ["ctrl", "A", "B"]
    ax.set(xlim=(0.5, 3))  # labels stay with their ticks
    assert dict(zip(ax.get_xticks(), ax.get_xticklabels(), strict=True)) == {1: "A", 2: "B"}


def test_ticklabels_rename_categories():
    fig, ax = pp.subplots()
    ax.bar(["a", "b"], [1, 2])
    ax.set(xticklabels=["control", "drug"])
    assert ax.get_xticklabels() == ["control", "drug"]
    ax.bar(["c"], [3])
    with pytest.raises(ValueError, match="2 ticklabels for 3"):
        fig.to_bytes("svg")
    ax.set(xticklabels=None, xticks=[0, 2])
    assert ax.get_xticklabels() == ["a", "c"]


def test_none_makes_ticks_automatic_again():
    _, ax = pp.subplots()
    ax.line([0, 1], [0, 1])
    automatic = ax.get_xticks(), ax.get_xticklabels()
    ax.set(xticks=[0, 1], xticklabels=["start", "end"])
    ax.set(xticks=[0, 0.5, 1])  # the labels named the old ticks
    assert ax.get_xticklabels() == ["0", "0.5", "1"]
    ax.set(xformatter="{x:.2f} s")
    ax.set(xticks=None)
    assert ax.get_xticklabels()[-1] == "1.00 s"
    ax.set(xformatter=None)
    assert (ax.get_xticks(), ax.get_xticklabels()) == automatic
    ax.set(xticklabels=[])
    ax.set(xticks=[0, 1])
    assert ax.get_xticklabels() == ["", ""]


def test_aware_times_are_labeled_in_their_own_zone():
    times = [
        dt.datetime(2024, 7, 1, 8, tzinfo=ZoneInfo("Europe/Zurich")) + dt.timedelta(hours=i)
        for i in range(10)
    ]
    scale = Date()
    fig, ax = pp.subplots()
    ax.line(scale.numbers(times), range(10))
    ax.set(xscale=scale)
    assert ax.get_xticklabels()[0] == "08:00"
    assert "Jul 01, 2024 CEST" in [s for s, _ in texts(fig)]
    ax.set(xscale="date")  # the axis has a date scale already
    ax.set(xformatter=pp.ticker.Date("%Hh"))
    assert ax.get_xticklabels()[0] == "08h"
    assert Date(dt.UTC).locate(*(date2num(t) for t in times[::9]))[1] == "Jul 01, 2024 UTC"


def test_datetimes_as_limits_and_ticks():
    fig, ax = pp.subplots()
    ax.line([dt.date(2024, 1, 1), dt.date(2024, 12, 31)], [0, 1])
    ax.set(
        xlim=(dt.date(2024, 3, 1), None),
        xticks=[dt.datetime(2024, 4, 1), dt.datetime(2024, 4, 15, 12)],
    )
    assert ax.get_xlim()[0] == date2num(dt.date(2024, 3, 1))
    assert ax.get_xticklabels() == ["Apr 01", "Apr 15 12:00"]
    assert "2024" in [s for s, _ in texts(fig)]
    ax.set(
        xlim=(dt.date(2020, 1, 1), None),
        xticks=[dt.datetime(2020, 6, 15), dt.datetime(2024, 6, 15)],
    )
    assert ax.get_xticklabels() == ["Jun 15, 2020", "Jun 15, 2024"]
