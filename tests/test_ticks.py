"""Ticks: where they go, and that every label says exactly where that is."""

from __future__ import annotations

import math
import random
import re
from decimal import Decimal, localcontext
from itertools import pairwise

import pytest

import pyplotrs as pp
from pyplotrs import ticker
from pyplotrs._axis import Axis, Ticks
from pyplotrs.scales import Linear, Log, Logit, Scale, Symlog, nice_ticks
from tests.drawn import frame, marks, page, texts

_POWER = re.compile(r"\$(-?)(?:([\d.]+)\\times)?10\^\{(-?\d+)\}\$")


def number(label: str) -> Decimal:
    """What a reader makes of a label."""
    s = label.replace("−", "-").replace("+", "")
    if s.startswith("$1-"):
        return 1 - number("$" + s[3:])
    if s.startswith("-$"):
        return -number(s[1:])
    if m := _POWER.fullmatch(s):
        return Decimal(f"{m[1]}{m[2] or 1}E{m[3]}")
    return Decimal(s)


def read(ticks: Ticks) -> list[Decimal]:
    """Each label times the multiplier, plus the offset."""
    multiplier, offset = Decimal(1), Decimal(0)
    for part in ticks.offset.split():
        if part.startswith("$\\times"):
            multiplier = number(part.replace("\\times", "", 1))
        else:
            offset = number(part)
    return [number(str(s)) * multiplier + offset for s in ticks.labels]


def ranges(seed: int, n: int) -> list[tuple[float, float]]:
    """Views of every size, near and far from zero, some of them reversed."""
    r = random.Random(seed)
    out = []
    for i in range(n):
        if i % 4 == 0:
            lo = r.uniform(-1, 1) * 10 ** r.uniform(-12, 12)
            hi = lo + 10 ** r.uniform(-3, 12)
        elif i % 4 == 1:  # a tiny span far from zero, like a timestamp
            lo = r.choice((1, -1)) * 10 ** r.uniform(0, 18)
            hi = lo + abs(lo) * 10 ** -r.uniform(3, 14)
        elif i % 4 == 2:
            lo, hi = (r.uniform(-1, 1) * 10 ** r.uniform(-300, 300) for _ in range(2))
        else:
            lo, hi = 0.0, 10 ** r.uniform(-300, 300)
        out.append((lo, hi) if r.random() < 0.7 else (hi, lo))
    return out


# -- linear ticks ---------------------------------------------------------------


def test_linear_labels_are_exactly_their_ticks():
    with localcontext(prec=60):
        for i, (lo, hi) in enumerate(ranges(1, 6000)):
            axis = Axis(max_ticks=4 + i % 6)
            ticks = axis.locate(lo, hi)
            exact = read(ticks)
            assert [float(v) for v in exact] == ticks.values, (lo, hi, ticks)
            assert 1 <= len(exact) <= axis.max_ticks
            assert len(set(ticks.labels)) == len(set(ticks.values)) == len(exact)
            if len(exact) > 1:
                assert len({len(str(s).partition(".")[2]) for s in ticks.labels}) == 1
                assert len({b - a for a, b in pairwise(exact)}) == 1
            room = 1e-8 * abs(hi - lo) + math.ulp(max(abs(lo), abs(hi)))
            assert min(lo, hi) - room <= min(ticks.values)
            assert max(ticks.values) <= max(lo, hi) + room


def test_quarter_steps_keep_their_digits():
    _, ax = pp.subplots()
    ax.line([0, 1], [0, 1e9])
    assert ax.get_yticklabels() == ["0.00", "0.25", "0.50", "0.75", "1.00"]
    assert Axis(max_ticks=6).locate(1e6, 1e6 + 0.1).offset == "+1000000"


@pytest.mark.parametrize(
    ("lo", "hi", "offset"),
    [
        (1700000121.5, 1700000132.5, "+1700000100"),
        (101325.0206, 101325.0294, "+101325.02"),
        (-1000.0005, -999.9995, "−1000"),
        (1.7e12, 1.7e12 + 10, r"+$1.7\times10^{12}$"),
        (-3e-9, 3e-9, r"$\times10^{-9}$"),
        (0, 500, ""),
    ],
)
def test_offset_is_written_in_full(lo: float, hi: float, offset: str):
    assert Axis().locate(lo, hi).offset == offset


def test_full_labels_use_one_notation():
    assert [s for _, s in nice_ticks(0, 1e-9, 5)] == [
        "0",
        r"$2.5\times10^{-10}$",
        r"$5\times10^{-10}$",
        r"$7.5\times10^{-10}$",
        r"$10^{-9}$",
    ]
    assert [s for _, s in nice_ticks(-1, 1, 5)] == ["−1.0", "−0.5", "0.0", "0.5", "1.0"]


def test_hand_placed_ticks_are_labeled_to_the_digit():
    axis = Axis()

    def labels(*values: float) -> list[object]:
        axis.ticks = list(values)
        return axis.locate(min(values), max(values)).labels

    assert labels(1.25e-9, 1.32e-9) == [r"$1.25\times10^{-9}$", r"$1.32\times10^{-9}$"]
    assert labels(0, 1234567.891) == ["0", "1234567.891"]
    # Rounding noise is not worth a digit, and a third is not worth sixteen.
    assert labels(*(-1 + 0.1 * i for i in (0, 7, 10, 13))) == ["−1", "−0.3", "0", "0.3"]
    assert labels(-0.1, 0.1 * 3 - 0.3, 0.1 + 0.2) == ["−0.1", "0", "0.3"]
    assert labels(0, 1 / 3, 1) == ["0", "0.3333", "1"]
    axis.scale = Log()
    assert labels(1.0000000000000002e-06, 1, 1000) == ["0.000001", "1", "1000"]


def test_nearly_equal_data_are_one_value():
    _, ax = pp.subplots()
    ax.line([0, 1], [0.3, 0.1 + 0.2])
    lo, hi = ax.get_ylim()
    assert hi - lo > 0.01
    _, ax = pp.subplots()
    ax.line([1700000000123456, 1700000000133456], [0, 1])  # 10 ms in microseconds
    lo, hi = ax.get_xlim()
    assert hi - lo == pytest.approx(11000)
    assert len(set(ax.get_xticks())) >= 3
    assert all(lo <= v <= hi for v in ax.get_xticks())


def test_data_too_far_apart_are_an_error():
    _, ax = pp.subplots()
    ax.line([0, 1], [-1.7e308, 1.7e308])
    with pytest.raises(ValueError, match="too far apart"):
        ax.get_ylim()


def test_minor_ticks_divide_every_interval():
    axis = Axis(ticks=[0, 1, 3], minor=2)
    assert axis.locate(-0.6, 4.2).minor == [-0.5, 0.5, 2.0, 4.0]


# -- formatters -----------------------------------------------------------------


def test_formatters_tell_neighbors_apart():
    values = [1234560.0, 1234562.0, 1234564.0]
    assert ticker.Scientific().labels(values)[1] == r"$1.234562\times10^{6}$"
    assert ticker.Eng("Hz").labels([v * 1000 for v in values])[1] == "1.234562 GHz"
    assert ticker.Percent().labels([0.99999, 0.999992, 1]) == ["99.999%", "99.9992%", "100%"]


def test_formatters_on_one_value():
    assert ticker.Eng("s")(2e-5) == "20 µs"
    assert ticker.Eng("s")(0) == "0 s"
    assert ticker.Eng()(-1500) == "−1.5 k"
    assert ticker.Eng("Hz", places=1)(999.96) == "1000.0 Hz"
    assert ticker.Percent()(0.07) == "7%"
    assert ticker.Scientific()(0) == "0"
    assert ticker.Scientific()(1000) == "1000"
    assert ticker.Scientific()(-1e-4) == "$-10^{-4}$"


def test_format_strings_write_a_true_minus():
    template = ticker.get("{x:.1f}-fold")
    assert template is not None
    assert template(-1.25) == "−1.2-fold"
    assert template(-1.25, False) == "-1.2-fold"


def test_a_formatter_may_label_one_value_at_a_time():
    class Hours(ticker.Formatter):
        def __call__(self, value: float, minus: bool = True) -> str:
            return f"{value:g} h"

    _, ax = pp.subplots()
    ax.line([0, 2], [0, 1])
    ax.set(xticks=[0, 1, 2], xformatter=Hours())
    assert ax.get_xticklabels() == ["0 h", "1 h", "2 h"]


# -- logarithmic axes --------------------------------------------------------------


def views(scale: Scale, seed: int, n: int) -> list[tuple[float, float]]:
    """Random views in the units ``scale`` is even in."""
    r = random.Random(seed)
    unit = scale.linthresh if isinstance(scale, Symlog) else 1.0
    reach = 12 if isinstance(scale, Logit) else 30
    out = []
    while len(out) < n:
        a = r.uniform(-reach, reach)
        b = a + r.choice((1, -1)) * 10 ** r.uniform(-1, 1.5)
        if abs(b) < reach:
            out.append((scale.inverse(a * unit), scale.inverse(b * unit)))
    return out


@pytest.mark.parametrize("scale", [Log(), Symlog(), Symlog(1500), Symlog(5e-4), Logit()], ids=repr)
def test_log_like_scales_label_every_view(scale: Scale):
    with localcontext(prec=60):
        for lo, hi in views(scale, 2, 1500):
            ticks = Axis(scale=scale).locate(lo, hi, length=200)
            assert [float(v) for v in read(ticks)] == ticks.values, (lo, hi, ticks)
            assert 2 <= len(ticks.values) == len(set(ticks.labels)) <= 7, (lo, hi, ticks)
            # Minor ticks never fuse with each other or with a major one.
            at = sorted(map(scale.transform, [*ticks.values, *ticks.minor]))
            if ticks.minor:
                length = 200 / abs(scale.transform(hi) - scale.transform(lo))
                assert min(b - a for a, b in pairwise(at)) * length > 1.4


def labels_of(scale: Scale, lo: float, hi: float) -> list[object]:
    return Axis(scale=scale).locate(lo, hi).labels


def test_symlog_labels_use_one_notation():
    assert labels_of(Symlog(1000), 0, 9000) == ["0", "1000", "2000", "5000"]
    assert labels_of(Symlog(1), -100, 100) == ["−100", "−10", "−1", "0", "1", "10", "100"]
    assert labels_of(Symlog(1500), 0, 2e6) == ["0", "$10^{4}$", "$10^{5}$", "$10^{6}$"]


def test_wide_scales_skip_decades_and_mark_the_skipped_ones():
    ticks = Axis(scale=Log()).locate(1, 1e10)
    assert ticks.values == [1, 1e2, 1e4, 1e6, 1e8, 1e10]
    assert ticks.minor == [1e1, 1e3, 1e5, 1e7, 1e9]
    ticks = Axis(scale=Symlog(1e-5)).locate(-1e10, 1e10)
    assert ticks.values == [-1e10, -1e5, -1, 0, 1, 1e5, 1e10]


def test_logit_labels_near_the_ends():
    assert labels_of(Logit(), 1e-9, 1 - 1e-9) == [
        "$10^{-9}$",
        "$10^{-6}$",
        "$10^{-3}$",
        "0.5",
        "$1-10^{-3}$",
        "$1-10^{-6}$",
        "$1-10^{-9}$",
    ]
    assert labels_of(Logit(), 0.001, 0.999)[::3] == ["0.001", "0.5", "0.999"]


def test_minor_ticks_thin_out_with_the_length_of_the_axis():
    axis = Axis(scale=Log())
    counts = [len(axis.locate(1, 1e4, length=n).minor) for n in (200, 60, 10)]
    assert counts == [32, 8, 0]


@pytest.mark.parametrize("y", [[0, 0, 0], [5.0], [0.02, 0.02]])
def test_a_single_value_on_a_symlog_axis(y: list[float]):
    fig, ax = pp.subplots()
    ax.scatter(range(len(y)), y)
    ax.set(yscale=Symlog(1e-3))
    fig.to_bytes("svg")
    lo, hi = ax.get_ylim()
    assert lo < y[0] < hi < 20
    assert len(ax.get_yticks()) >= 2


def test_log_axes_reach_the_largest_floats():
    fig, ax = pp.subplots()
    ax.line([1e-320, 1e308], [1, 2])
    ax.set(xscale="log")
    lo, hi = ax.get_xlim()
    assert 0 < lo <= 1e-320 < 1e308 <= hi < math.inf
    assert b"NaN" not in fig.to_bytes("svg")


# -- limits ----------------------------------------------------------------------


def test_one_pinned_end_does_not_turn_the_axis_around():
    _, ax = pp.subplots()
    ax.line([0, 5], [-5, -2])
    for limits in ((0, None), (3, None), (None, -7)):
        ax.set(ylim=limits)
        lo, hi = ax.get_ylim()
        assert lo < hi and (lo, hi)[limits[0] is None] == limits[limits[0] is None]


def test_inverted_applies_to_pinned_limits():
    _, ax = pp.subplots()
    ax.set(ylim=(0, 10), yinverted=True)
    assert ax.get_ylim() == (10, 0)
    ax.set(ylim=(10, 0))
    assert ax.get_ylim() == (10, 0)
    ax.set(ylim=(0, 10), yinverted=False)
    assert ax.get_ylim() == (0, 10)


def test_equal_limits_show_a_view_around_them():
    _, ax = pp.subplots()
    ax.set(xlim=(5, 5))
    assert ax.get_xlim() == (4.75, 5.25)


def test_a_scale_with_its_own_transform_is_refused():
    class Sqrt(Scale):
        def transform(self, v: float) -> float:
            return math.sqrt(v)

    class Rounded(Linear):  # other ticks are fine
        def ticks(self, lo, hi, max_ticks=7, minus=True):
            return [(1.0, "one")]

    _, ax = pp.subplots()
    with pytest.raises(TypeError, match=r"Sqrt has its own transform\(\)"):
        ax.set(xscale=Sqrt())
    ax.set(xscale=Rounded(), xlim=(0, 2))
    assert ax.get_xticklabels() == ["one"]


# -- ticks and labels given by hand ---------------------------------------------------


def test_ticks_outside_a_log_axis_are_left_out():
    fig, ax = pp.subplots()
    ax.line([1e-12, 1], [0, 1])
    ax.set(xscale="log", xticks=[-1, 0, 1e-6, 1])
    assert ax.get_xticks() == [1e-6, 1]
    assert b"NaN" not in fig.to_bytes("svg")


# -- on the page -------------------------------------------------------------------


def shown(fig: pp.Figure, ax: pp.Axes) -> list[tuple[str, float]]:
    """The texts under the plot and where they start, left to right."""
    everything = texts(fig)
    bottom = frame(ax)[3]
    return sorted(((s, x) for s, (x, y) in everything if y > bottom), key=lambda t: t[1])


def test_getters_report_what_is_drawn():
    fig, ax = pp.subplots(figsize=(140, 110))
    ax.line([0, 100], [0, 1])
    inset = ax.inset_axes((0.5, 0.5, 0.3, 0.3))
    inset.line([0, 1000], [0, 1])
    labels = [s for s, _ in shown(fig, ax)]
    assert ax.get_xticklabels() == labels == ["0", "25", "50", "75", "100"]
    drawn = [s for s, _ in texts(fig)]
    assert len(inset.get_xticks()) < 5
    assert all(s in drawn for s in inset.get_xticklabels())


def test_labels_do_not_overlap_and_are_never_down_to_one():
    for width in range(90, 300, 15):
        fig, ax = pp.subplots(figsize=(width, 120))
        ax.line([0, 1000], [0, 1])
        ax.set(yticks=[])
        at = [x for _, x in shown(fig, ax)]
        assert len(at) >= 2
        assert min(b - a for a, b in pairwise(at)) > 8


def test_multiplier_of_every_axis_is_on_the_page():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1])
    ax.twinx().line([0, 1], [0, 1e7])
    ax.twinx().line([0, 1], [1e9, 1e9 + 5])
    fig.to_bytes("svg")
    x0, top, x1, _ = frame(ax)
    crosses = [p for s, p in texts(fig) if s == "×"]
    offsets = [p for s, p in texts(fig) if s == "+1000000000"]
    assert len(crosses) == len(offsets) == 1
    assert all(6 < y < top and x >= x1 for x, y in crosses + offsets)
    assert offsets[0][0] - crosses[0][0] > 20  # side by side

    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1])
    ax.twiny().line([0, 1e7], [0, 1])
    crosses = [p for s, p in texts(fig) if s == "×"]
    assert len(crosses) == 1 and 6 < crosses[0][1] < frame(ax)[1] and crosses[0][0] > x0


def test_broken_axis_pieces_with_different_offsets_are_labeled_in_full():
    _, ax = pp.subplots()
    ax.line([0, 1, 2], [0, 40, 1.2e7])
    ax.set(ybreak=(50, 1e7), margin=0)
    got = dict(zip(ax.get_yticks(), ax.get_yticklabels(), strict=True))
    assert len(got) >= 4 and got[0.0] == "0"
    assert all(float(number(str(s))) == v for v, s in got.items())


def test_a_short_piece_of_a_broken_axis_keeps_one_label():
    _, ax = pp.subplots()
    ax.line([0, 1, 2], [0, 40, 1.2e7])
    ax.set(ybreak=(50, 9e6))
    assert [v for v in ax.get_yticks() if v < 50] == [0]


# -- colorbars ---------------------------------------------------------------------


def colorbar(values: list[float], **kwargs) -> tuple[pp.Figure, Ticks]:
    fig, ax = pp.subplots()
    fig.colorbar(ax.imshow([values], **kwargs))
    fig.to_bytes("svg")
    (spec,) = ax._colorbars
    assert spec is not None and spec.band is not None
    return fig, spec.band.ticks


def test_colorbar_shares_the_axis_ticks():
    fig, ticks = colorbar([1e-9, 3e-9])
    assert ticks.labels[0] == "1.0" and ticks.offset == r"$\times10^{-9}$"
    assert next(y for s, (_, y) in texts(fig) if s == "×") > 6
    _, ticks = colorbar([1.7e9, 1.7e9 + 1])
    assert ticks.offset == "+1700000000"
    _, ticks = colorbar([2.0, 4.0], norm="log")
    assert len(ticks.values) >= 3
    _, ticks = colorbar([1.0, 1e4], norm="log")
    assert ticks.labels[0] == "$10^{0}$" and ticks.minor


@pytest.mark.parametrize("orientation", ["vertical", "horizontal"])
def test_two_slope_colorbar_has_ticks_on_both_sides(orientation):
    fig, ax = pp.subplots()
    im = ax.imshow([[-1.0, 100.0]], norm=pp.norms.TwoSlopeNorm(0))
    fig.colorbar(im, orientation=orientation)
    fig.to_bytes("svg")
    (spec,) = ax._colorbars
    assert spec is not None and spec.band is not None
    values = spec.band.ticks.values
    assert sum(v < 0 for v in values) >= 2 and sum(v > 0 for v in values) >= 2
    assert values.count(0.0) == 1
    assert [float(v) for v in read(spec.band.ticks)] == values


def test_boundary_and_custom_norms_keep_their_ticks():
    norm = pp.norms.BoundaryNorm([0, 0.1 + 0.2, 5, 100])
    _, ticks = colorbar([1, 50], norm=norm)
    assert ticks.labels == ["0", "0.3", "5", "100"]
    _, ticks = colorbar([1, 50], norm=pp.norms.BoundaryNorm(list(range(21))))
    assert ticks.values == [0, 3, 6, 9, 12, 15, 18]

    class Named(pp.norms.Norm):
        def ticks(self, max_ticks=6, minus=True):
            return [(self.limits[0], "low"), (self.limits[1], "high")]

    _, ticks = colorbar([1, 50], norm=Named())
    assert ticks.labels == ["low", "high"]


def test_ticks_sit_at_their_values():
    fig, ax = pp.subplots()
    ax.scatter([1, 1e4], [1, 1e4])
    ax.set(xscale="log", xlim=(1e5, 0.5))  # reversed
    points = [s.points[0] for s in marks(fig) if s.kind == "marker"]
    at = dict(zip(ax.get_xticks(), [page(ax, v, 1)[0] for v in ax.get_xticks()], strict=True))
    assert at[1] == pytest.approx(points[0][0], abs=0.01)
    assert at[1e4] == pytest.approx(points[1][0], abs=0.01)
    assert at[1] > at[1e4]
