"""Marks that reach far past the plot, or whose data have no place on an axis."""

from __future__ import annotations

import pytest

import pyplotrs as pp

from .drawn import frame, marks

RED = (255, 0, 0, 255)


def _reds(fig):
    return [s for s in marks(fig) if RED in (s.fill, s.stroke)]


@pytest.mark.parametrize("linestyle", ["solid", "dashed"])
@pytest.mark.parametrize("lim", [(0, 10), (100, 110), (2000, 2010), (1e7, 1e7 + 1)])
def test_axline_is_infinite(lim, linestyle):
    fig, ax = pp.subplots()
    ax.axline((0, 0), slope=1, color="#ff0000", linestyle=linestyle)
    ax.set(xlim=lim, ylim=lim)
    (line,) = _reds(fig)
    x0, y0, x1, y1 = frame(ax)
    assert line.bounds[0] < x0 and line.bounds[2] > x1
    for x, y in line.points:
        # Through both corners of the plot.
        t = (x - x0) / (x1 - x0)
        assert y == pytest.approx(y1 + t * (y0 - y1), abs=0.05)
