"""How lines are drawn: simplification, dashes, colored and translucent lines."""

from __future__ import annotations

import pytest

import pyplotrs as pp

from .drawn import marks, shapes

RED = (255, 0, 0, 255)


def _line(fig):
    (line,) = [s for s in marks(fig) if s.stroke == RED]
    return line


@pytest.mark.parametrize("style", ["dashed", "dotted", "dashdot"])
def test_dashes_keep_their_gaps_at_any_width(style):
    share = {}
    for width in (0.8, 1.2, 2.0, 3.0, 8.0):
        fig, ax = pp.subplots()
        ax.line([0, 1], [0, 1], color="#ff0000", linestyle=style, linewidth=width)
        dash = _line(fig).dash
        gaps = [gap - width for gap in dash[1::2]]  # round caps reach into them
        assert min(gaps) > 0
        share[width] = sum(gaps) / sum(dash)
    assert share[3.0] == pytest.approx(share[1.2], abs=1e-3)
    assert share[8.0] == pytest.approx(share[1.2], abs=1e-3)


def test_legend_keys_and_lines_have_the_same_dashes():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1], color="#ff0000", linestyle="dashed", linewidth=3, label="a")
    ax.legend()
    drawn = [s.dash for s in shapes(fig) if s.stroke == RED]
    assert len(drawn) == 2 and drawn[0] == drawn[1]
