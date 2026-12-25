"""Panel letters and titles line up, on every kind of axes."""

from __future__ import annotations

import warnings

import numpy as np
import pytest

import pyplotrs as pp

from .drawn import frame
from .lettering import collisions, find, off_page, written


@pytest.fixture(autouse=True)
def quiet():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        yield


def mixed_row():
    """A plain plot, an image, a polar and a 3D axes, and a plot with twins."""
    fig = pp.figure(nrows=1, ncols=5, figsize=(700, 140))
    plain, image = fig.add_axes(0, 0), fig.add_axes(0, 1)
    polar, box = fig.add_axes(0, 2, projection="polar"), fig.add_axes(0, 3, projection="3d")
    busy = fig.add_axes(0, 4)
    plain.line([0, 1], [0, 1])
    image.imshow(np.zeros((4, 20)))
    polar.line([0, 1], [0, 1])
    box.line([0, 1], [0, 1], [0, 1])
    busy.line([0, 1], [0, 3e7])
    busy.twiny().line([0, 5], [0, 3e7])
    return fig, [plain, image, polar, box, busy]


def corner(w) -> tuple[float, float]:
    """The left end of the baseline."""
    return w.corners[3]


def test_letters_share_a_baseline_and_sit_in_the_corner_of_their_cell():
    fig, axs = mixed_row()
    for ax, s in zip(axs, "abcde", strict=True):
        ax.set(letter=s)
    at = [corner(find(fig, s)) for s in "abcde"]
    assert len({round(y, 3) for _, y in at}) == 1
    x0, y0, _, _ = frame(axs[0])
    assert at[0][0] < x0 - 10 and at[0][1] < y0
    assert not off_page(fig)


def test_letters_line_up_down_a_column():
    fig, axs = pp.subplots(2, 1)
    axs[0].line([0, 1], [0, 1])
    axs[1].line([0, 1], [0, 10000])
    axs[0].set(letter="a")
    axs[1].set(letter="b")
    assert corner(find(fig, "a"))[0] == pytest.approx(corner(find(fig, "b"))[0])


def test_titles_of_a_row_share_a_baseline():
    fig, axs = mixed_row()
    for ax, s in zip(axs, "vwxyz", strict=True):
        ax.set(title=s)
    assert len({round(corner(find(fig, s))[1], 3) for s in "vwxyz"}) == 1


def test_aligned_titles_leave_room_for_the_tallest():
    fig, axs = mixed_row()
    axs[0].set(title="two\nlines")
    axs[4].set(title="over a twin axis")
    assert not off_page(fig)
    assert corner(find(fig, "lines"))[1] == pytest.approx(corner(find(fig, "over a twin axis"))[1])


def test_a_title_alone_in_its_row_stays_by_its_plot():
    fig, ax = pp.subplots()
    ax.imshow(np.zeros((4, 20)))
    ax.set(title="image")
    _, baseline = corner(find(fig, "image"))
    assert 0 < frame(ax)[1] - baseline < 10


@pytest.mark.parametrize("projection", [None, "polar", "3d"])
@pytest.mark.parametrize("loc", ["left", "center", "right"])
def test_a_letter_makes_room_for_the_title(projection, loc):
    fig, ax = pp.subplots(projection=projection, figsize=(200, 180))
    ax.set(letter="a", title="Mean walking speed of flies after silencing", title_loc=loc)
    if projection is None:
        ax.set(ylabel="a rather long label for the y axis of this plot (mm)")
    letter = find(fig, "a")
    title = [w for w in written(fig) if "Mean" in w.text or "silencing" in w.text]
    assert corner(title[0])[1] == pytest.approx(corner(letter)[1])
    assert title[0].box[0] > letter.box[2] + 2
    assert not [pair for pair in collisions(fig) if "a" in pair]
    assert not off_page(fig)


def test_title_loc_is_checked_on_every_axes():
    for projection in (None, "polar", "3d"):
        _, ax = pp.subplots(projection=projection)
        with pytest.raises(ValueError, match="title_loc must be"):
            ax.set(title_loc="middle")


def test_letters_take_styled_text():
    fig, ax = pp.subplots()
    ax.set(letter=pp.rich("a", color="C3"))
    assert corner(find(fig, "a"))[0] == 6


def test_a_panel_spanning_rows_keeps_its_title_by_its_plot():
    fig = pp.figure(nrows=2, ncols=2)
    a, b, tall = fig.add_axes(0, 0), fig.add_axes(1, 0), fig.add_axes(0, 1, rowspan=2)
    a.set(title="upper")
    b.set(title="lower")
    tall.imshow(np.zeros((4, 4)))
    tall.set(title="image")
    _, baseline = corner(find(fig, "image"))
    assert 0 < frame(tall)[1] - baseline < 10
