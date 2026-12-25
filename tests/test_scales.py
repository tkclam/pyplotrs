"""Scales, tick positions and tick labels."""

import datetime as dt
import itertools
import math
import re

import pytest

import pyplotrs as pp
from pyplotrs import scales, ticker

from .conftest import known
from .drawn import data, frame, marks, page, texts
from .test_frame import number, tick_marks

SUPERSCRIPT = re.compile(r"^\$(-?)(?:([\d.]+)\\times)?10\^\{(-?\d+)\}\$$")


def value(label):
    """The number a reader takes from a tick label."""
    m = SUPERSCRIPT.match(label)
    return float(f"{m[1]}{m[2] or 1}e{m[3]}") if m else number(label)


# -- transforms ------------------------------------------------------------------------------

SCALES = {
    "linear": (scales.Linear(), [-3.5, 0, 1e9]),
    "log": (scales.Log(), [1e-9, 0.5, 1, 250]),
    "symlog": (scales.Symlog(), [-1e6, -17, -1, -0.3, 0, 0.3, 1, 1e6]),
    "symlog small": (scales.Symlog(1e-6), [-5, -1e-6, 1e-7, 2e-6, 3]),
    "symlog large": (scales.Symlog(25), [-1e3, -25, 3, 26]),
    "logit": (scales.Logit(), [0.001, 0.3, 0.5, 0.999]),
}


@pytest.mark.parametrize("name", SCALES)
def test_transforms_invert_increase_and_match_the_engine(name):
    scale, values = SCALES[name]
    out = [scale.transform(v) for v in values]
    assert [scale.inverse(t) for t in out] == pytest.approx(values, rel=1e-9, abs=1e-15)
    assert all(a < b for a, b in itertools.pairwise(out))
    # The engine has its own copy of each formula; the drawn points must agree.
    fig, ax = pp.subplots()
    ax.scatter(values, values, color="r")
    ax.set(xscale=scale, yscale=scale)
    fig.to_bytes("svg")
    lo, hi = ax.get_xlim()
    left, top, right, bottom = frame(ax)
    for m, t in zip(marks(fig), out, strict=True):
        f = (t - scale.transform(lo)) / (scale.transform(hi) - scale.transform(lo))
        want = (left + f * (right - left), bottom - f * (bottom - top))
        assert m.points[0] == pytest.approx(want, abs=0.02)


def test_values_outside_the_domain_have_no_position():
    for scale, bad in ((scales.Log(), [0, -1]), (scales.Logit(), [0, 1, -2, 3])):
        assert all(math.isnan(scale.transform(v)) for v in bad)
    for thresh in (0, -1, math.nan, math.inf):
        with pytest.raises(ValueError, match="linthresh"):
            scales.Symlog(thresh)


def test_scales_by_name():
    for name in ("linear", "log", "symlog", "logit", "date"):
        assert scales.get(name).name == name
        assert " object at 0x" not in repr(scales.get(name))
    for bad in ("cubic", None, 3):
        with pytest.raises(ValueError, match="unknown scale"):
            scales.get(bad)


@known("QLT-01")
def test_a_custom_scale_places_the_marks():
    class Root(scales.Scale):
        name = "root"

        def transform(self, v):
            return math.sqrt(v)

        def inverse(self, t):
            return t * t

    fig, ax = pp.subplots()
    ax.scatter([0, 25, 100], [0, 0, 0])
    ax.set(xscale=Root(), xlim=(0, 100))
    xs = [m.points[0][0] for m in marks(fig)]
    left, _, right, _ = frame(ax)
    assert [(x - left) / (right - left) for x in xs] == pytest.approx([0, 0.5, 1], abs=0.001)


# -- where ticks go ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("lo", "hi", "want"),
    [
        (0, 1, [0, 0.2, 0.4, 0.6, 0.8, 1]),
        (-3, 7, [-2, 0, 2, 4, 6]),
        (0, 1e6, [0, 2e5, 4e5, 6e5, 8e5, 1e6]),
        (1.7, 1.9, [1.7, 1.75, 1.8, 1.85, 1.9]),
        (7, -3, [-2, 0, 2, 4, 6]),
        (0.1, 0.3, [0.1, 0.15, 0.2, 0.25, 0.3]),
    ],
)
def test_linear_ticks(lo, hi, want):
    ticks = scales.Linear().ticks(lo, hi, 6)
    assert [v for v, _ in ticks] == want  # exact decimals, no 0.30000000000000004
    assert [value(s) for _, s in ticks] == want


@pytest.mark.parametrize("scale", ["linear", "log", "symlog", "logit"])
@pytest.mark.parametrize("most", [3, 5, 8])
def test_ticks_lie_inside_the_view_in_order(scale, most):
    s = scales.get(scale)
    views = {
        "linear": [(-3, 7), (1e-9, 2e-9), (-1e12, 1e12), (0.123, 0.124)],
        "log": [(1, 1e4), (0.03, 0.2), (1e-12, 1e12), (150, 900)],
        "symlog": [(-1e4, 1e4), (-0.5, 0.5), (0, 3e3)],
        "logit": [(0.01, 0.99), (0.0005, 0.6)],
    }[scale]
    for lo, hi in views:
        ticks = [v for v, _ in s.ticks(lo, hi, most)]
        assert ticks == sorted(set(ticks)) and ticks
        assert all(lo * (1 - 1e-9 * (lo > 0)) <= v <= hi * (1 + 1e-9) for v in ticks)
        assert ticks == [v for v, _ in s.ticks(hi, lo, most)]
        minor = s.minor_ticks(lo, hi)
        assert all(lo <= v <= hi for v in minor)
        if scale == "linear":
            assert len(ticks) <= most


@pytest.mark.parametrize(
    ("scale", "lo", "hi", "want"),
    [
        ("log", 1, 1000, {1: "$10^{0}$", 10: "$10^{1}$", 100: "$10^{2}$", 1000: "$10^{3}$"}),
        ("log", 1e-4, 1e-3, {1e-4: "$10^{-4}$", 1e-3: "$10^{-3}$"}),
        ("log", 2, 60, {2: "2", 5: "5", 10: "10", 20: "20", 50: "50"}),
        ("symlog", -10, 10, {-10: "−10", -1: "−1", 0: "0", 1: "1", 10: "10"}),
        ("logit", 0.01, 0.99, {0.01: "0.01", 0.1: "0.1", 0.5: "0.5", 0.9: "0.9", 0.99: "0.99"}),
    ],
)
def test_ticks_on_curved_scales(scale, lo, hi, want):
    ticks = {round(v, 12): s for v, s in scales.get(scale).ticks(lo, hi, 6)}
    assert want.items() <= ticks.items()


def test_minor_ticks_fill_the_decades():
    minor = scales.Log().minor_ticks(1, 100)
    assert minor == pytest.approx([m * d for d in (1, 10) for m in range(2, 10)])
    assert {-20, -2, 2, 20} <= {round(v, 9) for v in scales.Symlog().minor_ticks(-30, 30)}


def test_wide_log_axes_label_whole_decades_evenly():
    ticks = [v for v, _ in scales.Log().ticks(1e-12, 1e12, 7)]
    steps = {round(math.log10(b / a)) for a, b in itertools.pairwise(ticks)}
    assert len(ticks) <= 7 and len(steps) == 1


@known("AXS-19")
@pytest.mark.parametrize("view", [(2.5, 9.5), (15, 45), (0.3, 0.9)])
def test_a_narrow_log_view_has_two_labels(view):
    assert len(scales.Log().ticks(*view)) >= 2


@known("AXS-25")
@pytest.mark.parametrize("view", [(0.6, 0.8), (0.9991, 0.99999), (1e-6, 1e-4)])
def test_every_logit_view_has_ticks(view):
    assert len(scales.Logit().ticks(*view)) >= 2


@known("AXS-25")
def test_symlog_thins_its_decades():
    assert len(scales.Symlog(1e-5).ticks(-1e10, 1e10, 7)) <= 10


@known("AXS-20")
@pytest.mark.parametrize("y", [[0, 0, 0], [5.0], [0.02, 0.02]])
def test_constant_data_on_a_tight_symlog_axis(y):
    fig, ax = pp.subplots()
    ax.line(range(len(y)), y, marker="o")
    ax.set(yscale=scales.Symlog(1e-3))
    fig.to_bytes("svg")
    lo, hi = ax.get_ylim()
    assert lo < y[0] < hi and hi - lo < 100


# -- what ticks say ---------------------------------------------------------------------------------------


def read_axis(lo, hi):
    """``(values at the tick marks, values a reader takes from their labels)``."""
    fig, ax = pp.subplots()
    ax.scatter([0, 0], [lo, hi])
    drawn = texts(fig)
    left, top, _, bottom = frame(ax)
    labels = [(y, s) for s, (x, y) in drawn if x < left and top <= y <= bottom + 4]
    # The shared multiplier and offset stand above the axis: "x10^3 +1.5x10^9".
    corner = [(s, y) for s, (x, y) in drawn if y < top]
    line = max((y for _, y in corner), default=0)
    note = ""
    for s, y in corner:
        raised = y < line - 1
        note += "^" * (raised and not note.endswith("^") and "^" not in note[-3:]) + s
    m = re.fullmatch(
        r"(?:×10\^(?P<scale>[−\d]+))? ?"
        r"(?:(?P<sign>[+−])(?:(?P<m>[\d.]+)×)?(?:10\^(?P<e>[−\d]+)|(?P<plain>[\d.]+)))?",
        note,
    )
    assert m, note
    scale = 10.0 ** number(m["scale"] or "0")
    base = float(m["plain"]) if m["plain"] else float(m["m"] or 1) * 10.0 ** number(m["e"] or "0")
    base = 0.0 if not m["sign"] else -base if m["sign"] == "−" else base
    at = [data(ax, (left, y))[1] for y in tick_marks(ax, fig, "left")]
    return at, [base + scale * number(s) for _, s in sorted(labels)]


@pytest.mark.parametrize(
    "view",
    [
        (0, 5),
        (-0.4, 0.4),
        (0, 5e7),
        (0, 5e-7),
        (-4e8, 4e8),
        (1e6, 1e6 + 0.5),
        (-1000.05, -1000),
        pytest.param((0, 1e7), marks=known("AXS-01", "VIS-01")),
        pytest.param((0, 1e-6), marks=known("AXS-01", "VIS-01")),
        pytest.param((1700000122, 1700000132), marks=known("AXS-01", "AXS-02")),
        pytest.param((1234.5678, 1234.5688), marks=known("AXS-02")),
        pytest.param((101325.021, 101325.029), marks=known("AXS-02")),
    ],
)
def test_labels_and_offset_read_back_to_the_ticks(view):
    ticks, seen = read_axis(*view)
    assert len(ticks) >= 3
    assert seen == pytest.approx(ticks, abs=0.02 * abs(ticks[1] - ticks[0]), rel=0)


@known("AXS-04")
def test_symlog_labels_read_back_to_the_ticks():
    for scale, lo, hi in ((scales.Symlog(), 0, 3000), (scales.Symlog(5e-4), -0.01, 0.01)):
        ticks = scale.ticks(lo, hi)
        assert [value(s) for _, s in ticks] == pytest.approx([v for v, _ in ticks], rel=1e-6)


@known("AXS-05")
@pytest.mark.parametrize(("start", "span"), [(1.7e12, 10), (1.7e15, 10), (1.7e9, 0.005)])
def test_ticks_survive_large_time_stamps(start, span):
    ticks = [v for v, _ in scales.Linear().ticks(start, start + span)]
    assert len(set(ticks)) >= 4 and all(start <= v <= start + span for v in ticks)


# -- dates and categories --------------------------------------------------------------------------------


def test_dates_convert_both_ways():
    when = dt.datetime(2026, 8, 7, 13, 45, 30, 250000)
    assert abs(scales.num2date(scales.date2num(when)) - when) < dt.timedelta(milliseconds=1)
    assert scales.date2num(dt.date(1970, 1, 2)) == 1.0
    aware = when.replace(tzinfo=dt.timezone(dt.timedelta(hours=2)))
    assert scales.date2num(aware) == pytest.approx(scales.date2num(when) - 2 / 24)
    before = dt.datetime(1899, 12, 31, 6)
    assert scales.num2date(scales.date2num(before)) == before


@pytest.mark.parametrize(
    ("start", "end", "first", "count"),
    [
        ((1990, 1, 1), (2030, 1, 1), ("1990", dt.datetime(1990, 1, 1)), 5),
        ((2024, 1, 1), (2024, 12, 31), ("Jan 2024", dt.datetime(2024, 1, 1)), 6),
        ((2023, 8, 1), (2024, 8, 1), ("Aug 2023", dt.datetime(2023, 8, 1)), 7),
        ((2024, 2, 27), (2024, 3, 3), ("Feb 27", dt.datetime(2024, 2, 27)), 6),
        ((2024, 2, 1), (2024, 3, 1), ("Feb 01", dt.datetime(2024, 2, 1)), 6),
        ((2024, 5, 1, 9), (2024, 5, 1, 11), ("09:00", dt.datetime(2024, 5, 1, 9)), 5),
        ((2024, 5, 1, 0), (2024, 5, 1, 12), ("00:00", dt.datetime(2024, 5, 1)), 7),
        ((2024, 5, 1, 9), (2024, 5, 1, 10), ("09:00", dt.datetime(2024, 5, 1, 9)), 7),
    ],
)
def test_dates_tick_on_calendar_boundaries(start, end, first, count):
    lo, hi = (scales.date2num(dt.datetime(*d)) for d in (start, end))
    ticks = scales.Date().ticks(lo, hi)
    assert (ticks[0][1], scales.num2date(ticks[0][0])) == first and len(ticks) == count
    assert all(lo - 1e-9 <= v <= hi + 1e-9 for v, _ in ticks)
    assert len({s for _, s in ticks}) == len(ticks)


@known("AXS-13")
@pytest.mark.parametrize("seconds", [0.5, 30, 100])
def test_short_recordings_have_ticks(seconds):
    lo = scales.date2num(dt.datetime(2024, 5, 1, 14, 7, 3))
    assert len(scales.Date().ticks(lo, lo + seconds / 86400)) >= 2


@known("AXS-13")
def test_an_hour_ticks_on_round_minutes():
    lo = scales.date2num(dt.datetime(2024, 5, 1, 14, 7))
    minutes = [scales.num2date(v + 1e-9).minute for v, _ in scales.Date().ticks(lo, lo + 1 / 24)]
    assert minutes and all(m % 5 == 0 for m in minutes)


def test_categories_keep_the_order_they_came_in():
    fig, ax = pp.subplots()
    ax.scatter(["beta", "alpha", "beta", "gamma"], [1, 2, 3, 4], color="r")
    ax.bar(["delta", "alpha"], [1, 1])
    assert ax.get_xticklabels() == ["beta", "alpha", "gamma", "delta"]
    xs = [m.points[0][0] for m in marks(fig)[:4]]
    assert xs == pytest.approx([page(ax, i, 0)[0] for i in (0, 1, 0, 2)], abs=0.02)
    _, ax = pp.subplots()
    ax.barh(["low", "high"], [1, 2])
    assert ax.get_yticklabels() == ["low", "high"] and ax.get_xscale() == "linear"


# -- formatters ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("formatter", "at"),
    [
        (ticker.Percent(), {0.25: "25%", -0.25: "−25%", 0.1234567: "12.346%"}),
        (ticker.Percent(50, 1, " pct"), {25: "50.0 pct"}),
        (ticker.Eng("Hz"), {0: "0 Hz", 1500: "1.5 kHz", 2e-5: "20 µHz", -0.0012: "−1.2 mHz"}),
        (ticker.Eng(places=1, sep=""), {999: "999.0", 1e6: "1.0M"}),
        (ticker.Scientific(), {0: "0", 250: "250", 25000: r"$2.5\times10^{4}$", 1e-5: "$10^{-5}$"}),
        (ticker.Scientific((0, 1)), {-20: r"$-2\times10^{1}$"}),
        (ticker.Date("%d-%m-%Y"), {0: "01-01-1970", 366: "02-01-1971"}),
        (ticker.get("{x:.2f}-{x:.0f}"), {math.pi: "3.14-3"}),
        (ticker.get(lambda v: f"a-{v:g}"), {7: "a-7"}),
    ],
)
def test_formatters(formatter, at):
    assert {v: formatter(v) for v in at} == at


@pytest.mark.parametrize("scale", ["linear", "symlog"])
def test_negative_labels_use_a_real_minus(scale):
    s = scales.get(scale)
    assert not any("-" in label for _, label in s.ticks(-100, 100))
    assert any("-" in label for _, label in s.ticks(-100, 100, minus=False))


def test_zero_has_no_sign():
    assert "0.0" in [s for _, s in scales.nice_ticks(-0.3, 0.3)]
    assert ticker.relative_labels([-0.1, -0.0, 0.1], 0.0, 0) == ["−0.1", "0.0", "0.1"]


@pytest.mark.parametrize(
    ("formatter", "values"),
    [
        (ticker.Scientific(), [1234560, 1234562, 1234564]),
        (ticker.Eng("Hz"), [1.23457e9 + 100 * i for i in range(3)]),
        (ticker.Percent(), [0.999990, 0.999992, 0.999994]),
    ],
)
@known("AXS-24")
def test_neighboring_ticks_get_different_labels(formatter, values):
    assert len(set(ticker.format_ticks(formatter, values, True))) == len(values)


@known("AXS-06")
def test_labels_need_ticks_of_their_own():
    _, ax = pp.subplots()
    ax.line([0, 1, 2], [0, 1, 2])
    with pytest.raises(ValueError, match="xticks"):
        ax.set(xticklabels=["a", "b", "c"])


@known("EXPERIENCE-V3")
def test_ticks_can_be_made_automatic_again():
    _, ax = pp.subplots()
    ax.line([0, 1], [0, 1])
    before = ax.get_xticks(), ax.get_xticklabels()
    ax.set(xticks=[0, 1], xticklabels=["start", "end"])
    ax.set(xticks=None)
    assert (ax.get_xticks(), ax.get_xticklabels()) == before


def test_categories_outside_the_view_have_no_tick():
    fig, ax = pp.subplots()
    ax.bar(list("abcde"), [1, 2, 3, 4, 5])
    ax.set(xlim=(1, 3))
    names = [s for s, _ in texts(fig) if s in "abcde"]
    assert names == ["b", "c", "d"]


@pytest.mark.parametrize("unicode", [True, False])
@pytest.mark.parametrize(
    ("formatter", "ours"),
    [(None, True), (pp.ticker.Eng("V"), True), ("{x:g}", False), (lambda v: f"{v:g}", False)],
)
def test_the_theme_chooses_the_minus_sign_of_its_own_labels(formatter, ours, unicode):
    fig, ax = pp.subplots(theme=pp.themes.default.replace(unicode_minus=unicode))
    ax.set(xlim=(-3, -1), xticks=[-2], xformatter=formatter, ylim=(0, 1))
    (label,) = [s for s, _ in texts(fig) if "2" in s and "." not in s]
    assert label[0] == ("−" if ours and unicode else "-")
