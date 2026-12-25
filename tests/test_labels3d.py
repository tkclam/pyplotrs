"""The labels around a 3D plot fit on the page and keep clear of each other."""

from __future__ import annotations

import numpy as np
import pytest

import pyplotrs as pp

from .lettering import collisions, find, off_page, written


def cube(size=(300, 240), values=(1, 1, 1), elev=None, azim=None, **settings):
    fig, ax = pp.subplots(projection="3d", figsize=size)
    x = np.linspace(-1, 1, 5)
    ax.scatter(*(x * v for v in values))
    ax.elev = ax.elev if elev is None else elev
    ax.azim = ax.azim if azim is None else azim
    ax.set(**settings)
    return fig, ax


NAMES = {"xlabel": "x position", "ylabel": "y position", "zlabel": "height"}


@pytest.mark.parametrize("size", [(150, 150), (200, 180), (300, 240)])
@pytest.mark.parametrize("values", [(1, 1, 1), (1e4, -1e4, 1e6)])
def test_labels_neither_touch_nor_leave_the_page(size, values):
    fig, _ = cube(size, values, **NAMES)
    assert not off_page(fig) and not collisions(fig)
    assert {"x position", "y position", "height"} <= {w.text for w in written(fig)}


@pytest.mark.parametrize("elev", [-90, -40, 0, 20, 60, 90])
@pytest.mark.parametrize("azim", [0, 45, 100, 200, 315])
def test_labels_fit_from_every_side(elev, azim):
    fig, _ = cube((220, 200), (100, 100, 100), elev, azim, **NAMES)
    assert not off_page(fig) and not collisions(fig)


def test_an_axis_seen_end_on_has_no_labels():
    fig, _ = cube(elev=90, azim=-90, **NAMES)
    texts = [w.text for w in written(fig)]
    assert "x position" in texts and "y position" in texts and "height" not in texts
    assert len(texts) == len(set(texts)) + 3  # x and y share their numbers


def test_long_and_multi_line_labels_fit():
    fig, _ = cube(
        xlabel="distance\n(mm)",
        ylabel="time after the stimulus was switched on and off again",
        zlabel="speed (mm/s)",
    )
    assert not off_page(fig) and not collisions(fig)
    assert find(fig, "(mm)").box[1] > find(fig, "distance").box[1]


def test_the_cube_keeps_its_size_where_the_labels_fit():
    def width(**settings):
        fig, _ = cube((300, 240), **settings)
        zeros = [w.middle[0] for w in written(fig) if w.text == "0"]
        return max(zeros) - min(zeros)

    assert width() == pytest.approx(width(xlabel="x", ylabel="y"), abs=0.01)


def test_labels_that_cannot_fit_warn():
    fig, _ = cube((80, 80), (1e4, -1e4, 1e6), **NAMES)
    with pytest.warns(UserWarning, match="labels of a 3D plot do not fit"):
        fig._render()


def test_the_viewer_draws_the_legend_in_the_colors_of_the_theme():
    fig, ax = pp.subplots(projection="3d", theme="dark")
    ax.line([0, 1], [0, 1], [0, 1], label="line")
    ax.legend()
    theme = ax._payload()["theme"]
    assert max(theme["legend_fill"][:3]) < 40 < 200 < min(theme["text"][:3])
