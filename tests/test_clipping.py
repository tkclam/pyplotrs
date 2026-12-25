"""Marks that reach far past the plot, or whose data have no place on an axis."""

from __future__ import annotations

import math

import numpy as np
import pytest

import pyplotrs as pp
from pyplotrs import _core

from .drawn import box, data, frame, marks, page, shapes

FAR = [1e7, 1e9, 9.96921e36, 1e300, math.inf, -1e300]
RED = (255, 0, 0, 255)


def _figure(ylim=(0.0, 2.0), **kwargs):
    fig, ax = pp.subplots()
    ax.set(xlim=(0, 3), ylim=ylim, **kwargs)
    return fig, ax


def _reds(fig):
    return [s for s in marks(fig) if RED in (s.fill, s.stroke)]


def _near(ax, shapes, margin=60.0):
    x0, y0, x1, y1 = frame(ax)
    for x, y in (p for s in shapes for p in s.points):
        assert x0 - margin <= x <= x1 + margin and y0 - margin <= y <= y1 + margin


# -- far outside the view ------------------------------------------------------------


@pytest.mark.parametrize("v", FAR)
@pytest.mark.parametrize("fmt", ["png", "pdf", "svg"])
def test_far_values_never_abort(v, fmt):
    fig, ax = _figure()
    x, y = [0, 1, 2], [0.0, 1.0, v]
    ax.line(x, y, linestyle="dashed", marker="s")
    ax.line(x, y, c=[0, 1, 2], linestyle="dotted", alpha=0.5)
    ax.scatter(x, y, edgecolor="k")
    ax.bar(x, y, hatch="/")
    ax.fill_between(x, y)
    ax.errorbar(x, [0, 1, 1], yerr=[1, 1, abs(v)])
    ax.polygon([(0, 0), (1, v), (v, 1)], hatch="x", edgecolor="k", linestyle="dashed")
    ax.stem(x, y)
    ax.hlines([1.0], [0.0], [v])
    ax.axhspan(0.5, v)
    ax.axhline(v)
    ax.quiver([1.0], [1.0], [v], [v])
    ax.text(v, v, "far")
    fig.to_bytes(fmt)


def test_a_fill_value_does_not_hide_the_line():
    y = np.sin(np.arange(200) / 20) + 1
    y[150] = 9.96921e36
    fig, ax = pp.subplots()
    ax.line(y, color="#ff0000", simplify=False)
    ax.set(ylim=(0, 2))
    drawn = _reds(fig)
    _near(ax, drawn)
    seen = np.array([data(ax, p) for s in drawn for p in s.points])
    for i in [*range(150), *range(151, 200)]:
        assert np.abs(seen - (i, y[i])).max(axis=1).min() < 1e-2


def test_a_cut_line_crosses_the_edge_where_it_should():
    fig, ax = _figure()
    ax.line([0, 3], [-1e12, 1e12], color="#ff0000")
    (line,) = _reds(fig)
    _near(ax, [line])
    # Vertical on the page, at x = 1.5.
    assert all(data(ax, p)[0] == pytest.approx(1.5, abs=1e-2) for p in line.points)


def test_a_zoomed_dashed_line_keeps_its_dashes():
    fig, ax = pp.subplots()
    ax.line([0, 1e6], [0, 1e6], color="#ff0000", linestyle="dashed")
    ax.set(xlim=(10, 11), ylim=(10, 11))
    (line,) = _reds(fig)
    assert line.dash
    _near(ax, [line])


def test_far_markers_are_left_out():
    fig, ax = _figure()
    ax.scatter([1, 1e9, 2], [1, 1, 1e9], color="#ff0000")
    (m,) = _reds(fig)
    assert m.points[0] == pytest.approx(page(ax, 1, 1), abs=2e-3)


def test_unclipped_marks_are_drawn_across_the_page():
    fig, ax = _figure()
    ln = ax.line([1, 1], [1, 4], color="#ff0000")
    ln.clip = False
    (line,) = [s for s in shapes(fig) if s.stroke == RED]
    assert min(p[1] for p in line.points) < frame(ax)[1] - 5


def test_each_piece_of_a_broken_axis_draws_its_own_part():
    fig, ax = pp.subplots()
    ax.bar([1], [100], color="#ff0000")
    ax.line([0, 2], [-1e30, 1e30], color="#ff0000")
    ax.set(ybreak=(10, 90))
    for fmt in ("png", "pdf", "svg"):
        fig.to_bytes(fmt)
    assert len(_reds(fig)) == 4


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


# -- outside a scale's domain --------------------------------------------------------


@pytest.mark.parametrize("ylim", [(0.1, 1000), (1000, 0.1)])
def test_bars_stand_on_the_edge_of_a_log_axis(ylim):
    fig, ax = pp.subplots()
    ax.bar([1, 2, 3], [10, 100, 0.0], color="#ff0000")
    ax.set(yscale="log", ylim=ylim)
    bars = _reds(fig)
    assert len(bars) == 2  # the one of height 0 has no extent
    _, y0, _, y1 = frame(ax)
    for bar, x, top in zip(bars, (1, 2), (10, 100), strict=True):
        _, upper, _, lower = bar.bounds
        end, base = (upper, lower) if ylim[0] < ylim[1] else (lower, upper)
        assert end == pytest.approx(page(ax, x, top)[1], abs=2e-3)
        assert base > y1 if ylim[0] < ylim[1] else base < y0


def test_log_axis_draws_histograms_stairs_and_spans():
    values = np.repeat([0.5, 1.5, 2.5], [1, 10, 100])
    fig, ax = pp.subplots()
    ax.hist(values, bins=[0, 1, 2, 3], color="#ff0000")
    ax.axhspan(0, 5, color="#00ff00", alpha=0.5)
    ax.stem([0.5], [20], color="#ff0000")
    ax.set(yscale="log")
    (bars,) = [s for s in _reds(fig) if s.fill and s.kind == "path"]
    tops = [data(ax, min(run, key=lambda p: p[1]))[1] for run in bars.runs]
    assert tops == pytest.approx([1, 10, 100], rel=1e-3)
    (span,) = [s for s in marks(fig) if s.fill and s.fill[1] == 255]
    assert box(ax, span)[3] == pytest.approx(5, rel=1e-3)
    assert span.bounds[3] >= frame(ax)[3]


def test_error_bars_that_reach_zero_run_off_a_log_axis():
    fig, ax = pp.subplots()
    ax.errorbar([1, 2], [10, 10], yerr=[15, 5], color="#ff0000", capsize=3)
    ax.set(yscale="log", ylim=(1, 100))
    bars, caps = (s for s in _reds(fig) if s.kind == "path")
    ends = [sorted(p[1] for p in run) for run in bars.runs]
    assert ends[0][0] == pytest.approx(page(ax, 1, 25)[1], abs=2e-3)
    assert ends[0][1] > frame(ax)[3]
    assert ends[1] == pytest.approx([page(ax, 2, 15)[1], page(ax, 2, 5)[1]], abs=2e-3)
    heights = sorted({round(data(ax, p)[1], 2) for p in caps.points})
    assert heights == [5, 15, 25]  # none at the end that is off the axis


def test_a_missing_error_draws_neither_bar_nor_cap():
    fig, ax = pp.subplots()
    ax.errorbar([1, 2], [1, 1], yerr=([math.nan, 0.5], [0.5, 0.5]), color="#ff0000", capsize=3)
    bars, caps = (s for s in _reds(fig) if s.kind == "path")
    assert len(bars.runs) == 1 and len(caps.runs) == 2


def test_a_band_down_to_zero_fills_to_the_edge_of_a_log_axis():
    fig, ax = pp.subplots()
    ax.fill_between([0, 1, 2], [1000, 10, 1000], color="#ff0000", alpha=1)
    ax.set(yscale="log", ylim=(1, 1e4))
    (band,) = _reds(fig)
    (run,) = band.runs
    top = [data(ax, p)[1] for p in run[:3]] + [data(ax, p)[1] for p in run[3:]]
    assert sorted(top)[-3:] == pytest.approx([10, 1000, 1000], rel=1e-3)
    assert sum(p[1] > frame(ax)[3] for p in run) == 3


def test_a_line_has_gaps_where_a_log_axis_has_no_place():
    fig, ax = pp.subplots()
    ax.line([0, 1, 2, 3, 4], [1, 10, -1, 10, 1], color="#ff0000", marker="o")
    ax.set(yscale="log")
    line, *dots = _reds(fig)
    assert [len(r) for r in line.runs] == [2, 2]
    assert len(dots) == 4


def test_shapes_wholly_off_a_log_axis_draw_nothing():
    fig, ax = pp.subplots()
    ax.line([0, 1], [1, 10])
    ax.bar([0.5], [-3], color="#ff0000", hatch="/", edgecolor="#ff0000")
    ax.axhspan(-2, -1, color="#ff0000")
    ax.axhline(-1, color="#ff0000")
    ax.polygon([(0, -1), (1, -1), (1, -2)], color="#ff0000", alpha=1)
    ax.set(yscale="log")
    for s in _reds(fig):
        assert s.bounds[3] - s.bounds[1] == 0 or s.bounds[1] >= frame(ax)[3]


def test_bands_leave_gaps_at_missing_values():
    nan = math.nan
    fig, ax = pp.subplots()
    top, base = [1, 2, nan, 2, 3, 4], [0, 0, 0, 0, nan, 0]
    ax.fill_between(range(6), top, base, color="#ff0000", alpha=1)
    (band,) = _reds(fig)
    (run,) = band.runs  # points 0 and 1; 3 and 5 have no neighbor to reach to
    xs = sorted(data(ax, p)[0] for p in run)
    assert xs == pytest.approx([0, 0, 1, 1], abs=1e-2)


@pytest.mark.parametrize("fmt", ["png", "pdf", "svg"])
def test_empty_and_single_point_marks_draw(fmt):
    fig, ax = pp.subplots()
    for x, y in (([], []), ([1.0], [1.0]), ([math.nan], [math.nan])):
        ax.line(x, y, marker="o")
        ax.scatter(x, y)
        ax.fill_between(x, y)
        ax.bar(x, y)
        ax.errorbar(x, y, yerr=1)
    fig.to_bytes(fmt)


def test_guides_off_a_log_axis_do_not_change_its_limits():
    limits = []
    for guides in (False, True):
        _, ax = pp.subplots()
        ax.line([1, 2, 3], [1, 10, 100])
        if guides:
            ax.axhspan(0, 5)
            ax.axhline(-1)
        ax.set(yscale="log")
        limits.append(ax.get_ylim())
    assert limits[0] == limits[1]


@pytest.mark.parametrize(
    "clip",
    [
        {"clip": (20.0, 0.0, 0.0, 50.0)},
        {"clip": (0.0, 20.5, 50.0, 0.0)},
        {"clip_circle": (20.0, 20.0, 0.0)},
        {"clip_path": ([], [])},
        {"clip_path": ([1.0, 9.0], [1.0, 9.0])},
    ],
)
def test_a_clip_without_an_area_hides_everything(clip):
    def files(**kw):
        s = _core.Scene(60.0, 50.0)
        if kw:
            s.begin_group(**kw)
            s.rects([0.0], [0.0], [60.0], [50.0], fill=(255, 0, 0, 255))
            s.end_group()
        return s.to_png(), s.to_pdf(), s.to_svg()

    assert files(**clip) == files()
