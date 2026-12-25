"""`legend(loc="best")` keeps clear of everything drawn in the plot."""

from __future__ import annotations

import time

import numpy as np
import pytest

import pyplotrs as pp
from pyplotrs import _legend

from .drawn import texts

#: The part of the unit square each position covers in these plots, roughly.
CORNER = {
    "upper right": (0.9, 0.9),
    "upper left": (0.1, 0.9),
    "lower left": (0.1, 0.1),
    "lower right": (0.9, 0.1),
}


@pytest.fixture
def spot(monkeypatch):
    """Renders a figure and tells where its (last) legend went."""
    drawn = []
    draw = _legend.draw

    def spy(canvas, box, x, y):
        drawn.append((x, y, x + box.width, y + box.height))
        draw(canvas, box, x, y)

    monkeypatch.setattr(_legend, "draw", spy)

    def render(fig):
        drawn.clear()
        fig._render()
        return drawn[-1]

    return render


def unit_axes(**kwargs):
    fig, ax = pp.subplots(**kwargs)
    ax.set(xlim=(0, 1), ylim=(0, 1))
    return fig, ax


def holds(ax, box, x, y) -> bool:
    v = ax._last_view
    return box[0] <= v.fx(x) <= box[2] and box[1] <= v.fy(y) <= box[3]


def test_an_empty_plot_gets_the_upper_right(spot):
    fig, ax = unit_axes()
    ax.line([0, 0.01], [0, 0.01], label="a")
    ax.legend()
    assert holds(ax, spot(fig), *CORNER["upper right"])


def fill_all_but(ax, free):
    """Something in every corner but one, with no vertex near any corner."""
    for name, (x, y) in CORNER.items():
        if name != free:
            yield x, y


@pytest.mark.parametrize("free", CORNER)
@pytest.mark.parametrize("mark", ["line", "text", "box", "bar", "scatter", "twin"])
def test_every_kind_of_mark_is_seen(spot, mark, free):
    fig, ax = unit_axes()
    ax.line([0.5, 0.501], [0.5, 0.5], label="a")
    target = ax.twinx() if mark == "twin" else ax
    if mark == "twin":
        target.set(ylim=(0, 1))
    # The middles of the sides hold something too, so only one corner is free.
    for x, y in [*fill_all_but(ax, free), (0.5, 0.9), (0.5, 0.1), (0.1, 0.5), (0.9, 0.5)]:
        if mark in ("line", "twin"):  # crosses the spot; its ends are far outside the plot
            target.line([x, x], [y - 0.09, y + 0.09])
        elif mark == "text":
            ax.text(x, y, "R = 0.9", ha="center", va="center")
        elif mark == "box":
            ax.boxplot([[y - 0.09, y, y + 0.09]], positions=[x], widths=0.05)
        elif mark == "bar":
            ax.rectangle((x - 0.1, y - 0.1), 0.2, 0.2)
        else:
            ax.scatter([x], [y])
    ax.set(xlim=(0, 1), ylim=(0, 1))
    ax.legend()
    assert holds(ax, spot(fig), *CORNER[free])


def test_a_line_is_seen_between_its_vertices(spot):
    fig, ax = unit_axes()
    ax.line([-9, 9], [0.9, 0.9], label="a")  # no vertex inside the plot
    ax.legend()
    box = spot(fig)
    assert not holds(ax, box, *CORNER["upper right"])


def test_insets_are_kept_free(spot):
    fig, ax = unit_axes()
    ax.line([0, 0.01], [0, 0.01], label="a")
    ax.inset_axes((0.6, 0.6, 0.35, 0.35))
    ax.legend()
    assert not holds(ax, spot(fig), 0.9, 0.9)


def test_the_least_bad_spot_when_none_is_free(spot):
    fig, ax = unit_axes()
    r = np.random.default_rng(0)
    ax.scatter(r.uniform(0, 1, 900), r.uniform(0, 1, 900), label="a")
    ax.rectangle((0.0, 0.0), 1, 0.7)
    ax.rectangle((0.5, 0.7), 0.5, 0.3)
    ax.set(xlim=(0, 1), ylim=(0, 1))
    ax.legend()
    assert holds(ax, spot(fig), *CORNER["upper left"])


def test_a_faint_band_matters_less_than_a_line(spot):
    fig, ax = unit_axes()
    ax.axhspan(0.5, 1, color="C1", alpha=0.1)
    ax.line([0, 1], [0.1, 0.1], label="a", linewidth=1)
    ax.line([0, 1], [0.5, 0.5])
    ax.legend()
    assert holds(ax, spot(fig), *CORNER["upper right"])


@pytest.mark.parametrize("size", [(250, 200), (200, 200), (180, 220)])
def test_polar_legends_keep_off_the_angle_labels(spot, size):
    fig, ax = pp.subplots(projection="polar", figsize=size)
    ax.line(np.linspace(0, 0.4 * np.pi, 50), np.ones(50), label="a label")
    ax.legend()
    x0, y0, x1, y1 = spot(fig)
    under = [s for s, (x, y) in texts(fig) if "°" in s and x0 <= x <= x1 and y0 <= y <= y1]
    assert not under


def test_a_million_points_stay_fast(spot):
    def seconds(legend):
        fig, ax = pp.subplots()
        ax.line(np.arange(1_000_000), np.sin(np.arange(1_000_000)), label="a")
        if legend:
            ax.legend()
        best = float("inf")
        for _ in range(3):
            t = time.perf_counter()
            fig._render()
            best = min(best, time.perf_counter() - t)
        return best

    assert seconds(True) - seconds(False) < 0.25


def test_a_legend_larger_than_its_plot_is_centered_with_a_warning(spot):
    fig, ax = pp.subplots(figsize=(120, 100))
    ax.line([0, 1], [0, 1], label="a rather long label for this plot")
    ax.legend()
    with pytest.warns(UserWarning, match=r"larger than its plot .* use fig\.legend"):
        box = spot(fig)
    v = ax._last_view
    assert (box[0] + box[2]) / 2 == pytest.approx(v.x + v.w / 2)


def test_rounding_does_not_count_as_cover(spot):
    fig, ax = unit_axes()
    r = np.random.default_rng(0)
    for x, y in r.uniform(0.1, 0.5, (500, 2)):
        ax.polygon([(x, y), (x + 0.0371, y + 0.0113), (x + 0.0117, y + 0.0731)])
    ax.line([0, 0.01], [0, 0.01], label="a")
    ax.set(xlim=(0, 1), ylim=(0, 1))
    ax.legend()
    assert holds(ax, spot(fig), *CORNER["upper right"])


def test_a_legend_scales_with_its_font(spot):
    def size(points):
        fig, ax = unit_axes()
        ax.line([0, 0.01], [0, 0.01], label="alpha")
        ax.line([0, 0.01], [0, 0.01], label="beta")
        ax.legend(ncols=2, title="g", fontsize=points)
        x0, y0, x1, y1 = spot(fig)
        return x1 - x0, y1 - y0

    assert size(5) == pytest.approx([n * 5 / 8 for n in size(8)], rel=0.01)


def test_small_type_leaves_the_middle_of_the_plot_free(spot):
    theme = pp.themes.default.replace(
        tick_label_size=5, axis_label_size=6, title_size=7, legend_size=5, line_width=0.75
    )
    fig, axs = pp.subplots(2, 3, figsize=(120, 70), units="mm", theme=theme)
    x = np.linspace(0, 10, 200)
    for ax in axs[0] + axs[1]:
        ax.line(x, np.sin(x), label="alpha")
        ax.line(x, np.cos(x), label="beta")
        ax.set(xlabel="time (s)", ylabel="v (mV)")
        ax.legend()
    x0, y0, x1, y1 = spot(fig)
    v = axs[1][2]._last_view
    assert (x1 - x0) * (y1 - y0) < 0.17 * v.w * v.h
    assert not x0 < v.x + v.w / 2 < x1 or not y0 < v.y + v.h / 2 < y1
