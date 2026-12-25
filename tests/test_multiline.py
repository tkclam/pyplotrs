"""A line break in a label starts a new line, wherever the label is drawn."""

from __future__ import annotations

import re
from itertools import pairwise

import pytest

import pyplotrs as pp
from pyplotrs._canvas import Canvas

from .drawn import texts


@pytest.fixture
def canvas():
    return Canvas(200, 200, pp.themes.default)


def placed(fig) -> dict[str, tuple[float, float]]:
    return dict(texts(fig))


def test_lines_stack_at_the_line_height(canvas):
    one, two = canvas.measure("Rate", 9), canvas.measure("Rate\n(Hz)", 9)
    a, d = canvas.line_height(9)
    assert two.width == max(one.width, canvas.measure("(Hz)", 9).width)
    assert two.ascent == one.ascent
    assert two.height == pytest.approx(2 * (a + d))
    assert canvas.measure("a\n\nb", 9).height == pytest.approx(3 * (a + d))
    assert canvas.measure("a\r\nb\rc", 9) == canvas.measure("a\nb\nc", 9)
    assert canvas.measure("a\tb", 9) == canvas.measure("a b", 9)


def test_math_lines_do_not_touch(canvas):
    a, d = canvas.line_height(9)
    assert canvas.measure("$x$\n$y$", 9).height >= 2 * (a + d)


@pytest.mark.parametrize("ha", ["left", "center", "right"])
def test_lines_align_with_ha(ha):
    fig, ax = pp.subplots()
    ax.set(xlim=(0, 1), ylim=(0, 1))
    ax.text(0.5, 0.5, "wide line\nend", ha=ha)
    at = placed(fig)
    v = ax._last_view
    c = Canvas(1, 1, fig.theme)
    size = fig.theme.axis_label_size
    for s in ("wide line", "end"):
        shift = {"left": 0.0, "center": 0.5, "right": 1.0}[ha] * c.measure(s, size).width
        assert at[s][0] == pytest.approx(v.fx(0.5) - shift, abs=0.02)
    assert at["end"][1] - at["wide line"][1] == pytest.approx(sum(c.line_height(size)), abs=0.02)


def test_rotated_lines_run_away_from_the_first():
    # An axis label's second line sits nearer the plot than its first.
    fig, ax = pp.subplots()
    ax.set(ylabel="Rate\n(Hz)")
    svg = fig.to_bytes("svg").decode()
    assert "Rate" in svg and "(Hz)" in svg
    at = placed(fig)
    assert at["(Hz)"][1] > at["Rate"][1]


def test_layout_reserves_the_extra_lines():
    def frame(**labels):
        fig, ax = pp.subplots()
        ax.line([0, 1], [0, 1])
        ax.set(**labels)
        fig._render()
        return ax._last_view

    c = Canvas(1, 1, pp.themes.default)
    th = c.theme
    one = frame(title="T", xlabel="x", ylabel="y")
    two = frame(title="T\nU", xlabel="x\nx", ylabel="y\ny")
    line = sum(c.line_height(th.axis_label_size))
    assert two.x - one.x == pytest.approx(line)
    assert two.y - one.y == pytest.approx(sum(c.line_height(th.title_size)))
    assert (one.y + one.h) - (two.y + two.h) == pytest.approx(line)


def test_tick_labels_break_and_share_a_first_baseline():
    fig, ax = pp.subplots()
    ax.set(
        xlim=(0, 1), xticks=[0, 1], xticklabels=["WT\n(n=3)", "KO"], yticks=[0], yticklabels=[""]
    )
    at = placed(fig)
    assert at["WT"][1] == at["KO"][1]
    assert at["(n=3)"][1] > at["WT"][1] + 5
    assert at["(n=3)"][1] < fig.size[1] - 6


def test_legend_rows_make_room():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1], label="control\n(n=12)")
    ax.line([0, 1], [1, 0], label="mutant")
    ax.legend(title="Group\nof mice")
    at = placed(fig)
    order = [at[s][1] for s in ("Group", "of mice", "control", "(n=12)", "mutant")]
    assert order == sorted(order)
    assert min(b - a for a, b in pairwise(order)) > 7


def test_rich_text_keeps_its_styles_across_lines(canvas):
    label = pp.rich("Growth ", pp.bold("+42%\nmore", color="C3"), " now")
    lines = canvas._lines(label, 9, False, False)
    assert [[(r.text, r.bold) for r in line.runs] for line in lines] == [
        [("Growth ", False), ("+42%", True)],
        [("more", True), (" now", False)],
    ]


@pytest.mark.parametrize("projection", ["polar", "3d"])
def test_other_projections_break_lines(projection):
    fig, ax = pp.subplots(projection=projection)
    ax.set(title="first\nsecond")
    at = placed(fig)
    assert at["second"][1] > at["first"][1] + 5


def test_colorbar_and_scalebar_labels_break():
    fig, ax = pp.subplots()
    im = ax.imshow([[1, 2], [3, 4]])
    fig.colorbar(im, label="Signal\n(a.u.)")
    ax.scalebar(x=1, xlabel="1 mm\nlong")
    at = placed(fig)
    assert {"Signal", "(a.u.)", "1 mm", "long"} <= set(at)
    assert at["long"][1] > at["1 mm"][1] + 5


def test_no_label_reaches_the_page_with_a_line_break():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1], label="a\nb")
    ax.set(title="c\nd", xlabel="e\nf")
    ax.legend()
    fig.set(suptitle="g\nh")
    assert not [t for t, _ in texts(fig) if re.search(r"[\r\n]", t)]


def test_suptitle_wraps_rich_text_and_keeps_math_whole(canvas):
    s = canvas.wrap("the quick $a b c$ brown fox\njumps over the lazy dog", 60, 9)
    assert s == "the quick $a b c$\nbrown fox\njumps over the\nlazy dog"
    span = canvas.wrap(pp.rich("the quick ", pp.bold("brown fox"), " jumps"), 60, 9)
    assert span.text == "the quick\nbrown fox\njumps"
