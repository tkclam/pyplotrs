"""Date axes: round times, labels that say which day it is, time zones and gaps."""

from __future__ import annotations

import datetime as dt
import math
import random
import re
from zoneinfo import ZoneInfo

import numpy as np
import pytest

import pyplotrs as pp
from pyplotrs._axis import Axis, Ticks
from pyplotrs.scales import Date, date2num, num2date

ZURICH = ZoneInfo("Europe/Zurich")


def at(*args: int, **kwargs) -> dt.datetime:
    return dt.datetime(*args, **kwargs)


def locate(lo: dt.datetime, hi: dt.datetime, tz: dt.tzinfo | None = None, n: int = 7) -> Ticks:
    return Axis(scale=Date(tz), max_ticks=n).locate(date2num(lo), date2num(hi))


def read(ticks: Ticks) -> list[dt.datetime]:
    """The tick times a reader gets from the labels, left to right."""
    note = re.fullmatch(r"(?:(\w{3} \d\d), )?(\d+)(?:–(\d+))?(?: .+)?", ticks.offset)
    days: list[dt.datetime | None] = []
    times: list[dt.timedelta] = []
    year = int(note[2]) if note else 0
    for s in map(str, ticks.labels):
        if not note:  # "2024" or "Mar 2024"
            days.append(dt.datetime.strptime(s if " " in s else f"Jan {int(s):04d}", "%b %Y"))
            times.append(dt.timedelta())
            continue
        m = re.fullmatch(r"(\w{3} \d\d)? ?(?:(\d\d):(\d\d)(?::(\d\d(?:\.\d+)?))?)?", s)
        assert m, s
        given = m[1] or (note[1] if not days else None)
        if given:
            day = dt.datetime.strptime(f"{given} {year:04d}", "%b %d %Y")
            known = [d for d in days if d]
            if note[3] and (day < known[-1] if known else days and given == "Jan 01"):
                year = int(note[3])
                day = day.replace(year=year)
            if not known:  # the times before the first date belong to the day before
                days = [day - dt.timedelta(days=1)] * len(days)
        else:
            day = days[-1] if days else None
        days.append(day)
        hours, minutes, seconds = int(m[2] or 0), int(m[3] or 0), float(m[4] or 0)
        times.append(dt.timedelta(hours=hours, minutes=minutes, seconds=seconds))
    assert all(days)
    return [d + t for d, t in zip(days, times, strict=True) if d]


@pytest.mark.parametrize("tz", [None, ZURICH, dt.timezone(dt.timedelta(hours=-3))], ids=str)
def test_labels_say_exactly_when(tz: dt.tzinfo | None):
    r = random.Random(4)
    for i in range(2500):
        lo = r.uniform(-40000, 60000)
        hi = lo + 10 ** r.uniform(-9, 5.2)  # from 0.1 ms to centuries
        axis = Axis(scale=Date(tz), max_ticks=5 + i % 4)
        ticks = axis.locate(lo, hi)
        shown = [num2date(v).replace(tzinfo=dt.UTC).astimezone(tz or dt.UTC) for v in ticks.values]
        assert read(ticks) == [t.replace(tzinfo=None) for t in shown], (lo, hi, ticks)
        assert 2 <= len(shown) <= axis.max_ticks, (lo, hi, ticks)
        assert lo - 1e-6 <= min(ticks.values) and max(ticks.values) <= hi + 1e-6


@pytest.mark.parametrize(
    ("lo", "hi", "labels", "note"),
    [
        (
            at(2024, 3, 1, 12, 0, 0, 200000),
            at(2024, 3, 1, 12, 0, 0, 700000),
            ["12:00:00.2", "12:00:00.3", "12:00:00.4", "12:00:00.5", "12:00:00.6", "12:00:00.7"],
            "Mar 01, 2024",
        ),
        (
            at(2024, 3, 1, 12, 0, 5),
            at(2024, 3, 1, 12, 0, 35),
            ["12:00:05", "12:00:10", "12:00:15", "12:00:20", "12:00:25", "12:00:30", "12:00:35"],
            "Mar 01, 2024",
        ),
        (
            at(2024, 3, 1, 14, 7),
            at(2024, 3, 1, 15, 7),
            ["14:10", "14:20", "14:30", "14:40", "14:50", "15:00"],
            "Mar 01, 2024",
        ),
        (
            at(2023, 12, 31, 20),
            at(2024, 1, 1, 4),
            ["20:00", "22:00", "Jan 01", "02:00", "04:00"],
            "2023–2024",
        ),
        (
            at(2024, 3, 1, 5, 37),
            at(2024, 3, 3, 1),
            ["Mar 01 12:00", "Mar 02", "Mar 02 12:00", "Mar 03"],
            "2024",
        ),
        (
            at(2024, 1, 20),
            at(2024, 3, 10),
            ["Jan 22", "Feb 01", "Feb 08", "Feb 15", "Feb 22", "Mar 01", "Mar 08"],
            "2024",
        ),
        (
            at(2024, 2, 10),
            at(2025, 6, 1),
            ["Apr 2024", "Jul 2024", "Oct 2024", "Jan 2025", "Apr 2025"],
            "",
        ),
        (at(1700, 1, 1), at(2100, 1, 1), ["1700", "1800", "1900", "2000", "2100"], ""),
    ],
)
def test_ticks_fall_on_round_times(lo, hi, labels, note):
    ticks = locate(lo, hi)
    assert (ticks.labels, ticks.offset) == (labels, note)


def test_a_clock_change_keeps_ticks_on_local_time():
    ticks = locate(at(2024, 3, 30, 20, tzinfo=ZURICH), at(2024, 3, 31, 10, tzinfo=ZURICH), ZURICH)
    assert ticks.labels == ["20:00", "22:00", "Mar 31", "04:00", "06:00", "08:00", "10:00"]
    assert ticks.offset == "2024 CET/CEST"  # and 02:00 did not exist
    assert [num2date(v).hour for v in ticks.values] == [19, 21, 23, 2, 4, 6, 8]
    ticks = locate(at(2024, 10, 27, tzinfo=ZURICH), at(2024, 10, 27, 5, tzinfo=ZURICH), ZURICH)
    assert ticks.labels[1:5] == ["01:00", "02:00", "02:00", "03:00"]


def test_zoned_and_naive_times_do_not_mix():
    naive, aware = at(2024, 7, 1), at(2024, 7, 1, tzinfo=ZURICH)
    for first, second in ((naive, aware), (aware, naive)):
        scale = Date()
        scale.numbers([first])
        with pytest.raises(ValueError, match="with and without a time zone"):
            scale.numbers([second])
    with pytest.raises(ValueError, match="with and without a time zone"):
        Date().numbers([naive, aware])


def test_columns_of_dates():
    want = [19783.0, math.nan, 19783.5]
    days = [at(2024, 3, 1), None, at(2024, 3, 1, 12)]
    assert list(Date().numbers(days)) == pytest.approx(want, nan_ok=True)
    column = np.array(["2024-03-01T00", "NaT", "2024-03-01T12"], dtype="datetime64[h]")
    for unit in ("h", "s", "ms", "us", "ns"):
        got = Date().numbers(column.astype(f"datetime64[{unit}]"))
        assert got.dtype == np.float64
        assert list(got) == pytest.approx(want, nan_ok=True)
        assert list(Date().numbers(list(column))) == pytest.approx(want, nan_ok=True)
    assert date2num(np.datetime64("1850-06")) == date2num(dt.date(1850, 6, 1))


def test_not_a_time_is_a_gap():
    t = np.arange("2024-01-01", "2024-01-11", dtype="datetime64[D]")
    t[4] = np.datetime64("NaT")
    fig, ax = pp.subplots()
    ax.line(t, np.arange(10.0))
    assert ax.get_xlim() == pytest.approx((19722.55, 19732.45))
    fig.to_bytes("png")


def test_day_numbers_read_back_exactly():
    r = random.Random(1)
    for _ in range(5000):
        t = at(1800, 1, 1) + dt.timedelta(days=r.uniform(0, 125000))
        assert num2date(date2num(t)) == t
        t = at(1, 1, 1) + dt.timedelta(milliseconds=r.randrange(315 * 10**12))
        assert num2date(date2num(t)) == t


def test_views_beyond_the_calendar():
    axis = Axis(scale=Date())
    assert axis.locate(-5e6, 5e6).labels == ["2000", "4000", "6000", "8000"]
    assert axis.locate(5e6, 6e6).labels == []


def test_broken_date_axis_names_each_day():
    _, ax = pp.subplots(figsize=(500, 200))
    day = dt.timedelta(days=1)
    t0 = at(2024, 3, 1, 8)
    ax.line([t0, t0 + day / 4, t0 + 9 * day, t0 + 9.25 * day], [0, 1, 2, 3])
    ax.set(xbreak=(date2num(t0 + day / 3), date2num(t0 + 8.9 * day)))
    labels = ax.get_xticklabels()
    assert len(set(labels)) == len(labels) >= 4
    assert str(labels[0]).startswith("Mar 01 ") and str(labels[-1]).startswith("Mar 10 ")
