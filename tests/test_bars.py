"""Error bars on bars, and bars in groups."""

import pytest

import pyplotrs as pp
from pyplotrs.colors import contrast
from pyplotrs.theme import PRESETS

from .drawn import RED, box, data, shapes

BLUE = (0, 0, 255, 255)


def errors(fig, ax, ink=BLUE):
    """``(x0, y0, x1, y1)`` in data units of each error bar, without its caps."""
    out = []
    for s in shapes(fig):
        if s.stroke == ink:
            for run in s.runs:
                (x0, y0), (x1, y1) = (data(ax, p) for p in run)
                out.append((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
    return out


@pytest.mark.parametrize("upright", [True, False])
@pytest.mark.parametrize(
    ("err", "ends"),
    [
        (0.5, [(2.5, 3.5), (-2.5, -1.5)]),
        ([0.5, 1], [(2.5, 3.5), (-3, -1)]),
        (([0.5, 1], [2, 0]), [(2.5, 5), (-3, -2)]),
    ],
)
def test_error_bars_stand_at_the_ends_of_bars(upright, err, ends):
    fig, ax = pp.subplots()
    look = {"color": "r", "errorcolor": BLUE, "capsize": 0}
    if upright:
        ax.bar([1, 2], [3, -2], yerr=err, **look)
    else:
        ax.barh([1, 2], [3, -2], xerr=err, **look)
    want = [
        (at, lo, at, hi) if upright else (lo, at, hi, at)
        for at, (lo, hi) in zip([1, 2], ends, strict=True)
    ]
    found = sorted(errors(fig, ax), key=lambda b: b[0 if upright else 1])
    assert found == [pytest.approx(w, abs=0.02) for w in want]
    lo, hi = ax.get_ylim() if upright else ax.get_xlim()
    assert lo < min(e[0] for e in ends) and hi > max(e[1] for e in ends)


def test_error_bars_stand_on_stacked_bars_and_follow_them():
    fig, ax = pp.subplots()
    bars = ax.bar([1], [2], bottom=[3], yerr=1, color="r", errorcolor=BLUE, capsize=0)
    assert errors(fig, ax) == [pytest.approx((1, 4, 1, 6), abs=0.02)]
    bars.y1 = [7]
    bars.errorcolor = "lime"
    assert errors(fig, ax, (0, 255, 0, 255)) == [pytest.approx((1, 6, 1, 8), abs=0.02)]


def test_caps_are_measured_in_points():
    fig, ax = pp.subplots()
    ax.bar([1, 2], [2, 3], yerr=1, color="r", errorcolor=BLUE, capsize=5)
    widths = [r[1][0] - r[0][0] for s in shapes(fig) if s.stroke == BLUE for r in s.runs]
    assert sorted(abs(w) for w in widths) == pytest.approx([0, 0, 10, 10, 10, 10], abs=0.02)


@pytest.mark.parametrize("theme", ["default", "dark"])
def test_error_bars_show_on_bars_of_any_color(theme):
    look = PRESETS[theme]
    for fill in ("k", "w", "#808080", "orange", "navy", "yellow"):
        ink = look.ink_across(pp.colors.to_rgba(fill))
        assert contrast(ink, pp.colors.to_rgba(fill)) >= 1.9
        assert contrast(ink, look.background) >= 1.9


@pytest.mark.parametrize(
    ("err", "message"),
    [
        (-1, "bar\\(\\): yerr must not be negative"),
        ([1, 2, 3], "yerr"),
    ],
)
def test_wrong_errors_are_refused(err, message):
    _, ax = pp.subplots()
    with pytest.raises(ValueError, match=message):
        ax.bar([1, 2], [1, 2], yerr=err)


SERIES = {"control": [3, 4], "drug": [1, 5], "both": [2, 6]}


@pytest.mark.parametrize("orientation", ["vertical", "horizontal"])
@pytest.mark.parametrize("form", ["dict", "columns", "array"])
def test_groups_have_a_bar_for_each_series(orientation, form):
    np = pytest.importorskip("numpy")
    height = {
        "dict": SERIES,
        "columns": list(SERIES.values()),
        "array": np.array(list(SERIES.values())).T,
    }[form]
    fig, ax = pp.subplots()
    colors = [RED, BLUE, (0, 255, 0, 255)]
    labels = None if form == "dict" else list(SERIES)
    bars = ax.grouped_bar(
        ["a", "b"], height, width=0.6, color=colors, labels=labels, orientation=orientation
    )
    assert [b.label for b in bars] == list(SERIES)
    for i, (color, values) in enumerate(zip(colors, SERIES.values(), strict=True)):
        found = sorted(box(ax, s) for s in shapes(fig) if s.fill == color and s.clipped)
        for group, value in enumerate(values):
            if orientation == "vertical":
                start = group - 0.3 + 0.2 * i
                want = (start, 0, start + 0.2, value)
            else:
                start = group + 0.3 - 0.2 * (i + 1)
                want = (0, start, value, start + 0.2)
            assert any(b == pytest.approx(want, abs=0.02) for b in found), (want, found)
    names = ax.get_xticklabels() if orientation == "vertical" else ax.get_yticklabels()
    assert list(names) == ["a", "b"]


def test_groups_take_errors_as_they_take_heights():
    def lengths(**options):
        ax = pp.subplots()[1]
        return [b.err and [list(e) for e in b.err] for b in ax.grouped_bar([0, 1], **options)]

    same = [[[0.1, 0.1]] * 2, [[0.1, 0.1]] * 2]
    assert lengths(height=[[1, 2], [3, 4]], yerr=0.1) == same
    assert lengths(height={"a": [1, 2], "b": [3, 4]}, yerr={"b": [1, 2]}) == [None, [[1, 2]] * 2]
    pair = ([1, 1], [2, 2])
    assert lengths(height=[[1, 2], [3, 4]], yerr=[pair, None]) == [[[1, 1], [2, 2]], None]
    np = pytest.importorskip("numpy")
    table = np.array([[1, 2], [3, 4]])  # a row for each group
    assert lengths(height=table, yerr=table) == [[[1, 3]] * 2, [[2, 4]] * 2]


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"labels": ["a"]}, "got 1 labels for 2 series"),
        ({"color": ["r"]}, "got 1 colors for 2 series"),
        ({"yerr": [[1, 1]]}, "got yerr for 1 series, not 2"),
        ({"height": {"a": [1, 2]}, "yerr": {"c": 1}}, "yerr has 'c'"),
    ],
)
def test_groups_say_what_does_not_match(options, message):
    _, ax = pp.subplots()
    with pytest.raises(ValueError, match=message):
        ax.grouped_bar([0, 1], **{"height": [[1, 2], [3, 4]], **options})
