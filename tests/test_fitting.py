"""Titles, labels and legends are fitted to the page, or the user is told."""

from __future__ import annotations

import warnings

import pytest

import pyplotrs as pp

from .drawn import frame
from .lettering import collisions, find, off_page, written

TITLE = "Effect of optogenetic silencing of descending neurons on walking speed"
YLABEL = "normalized fluorescence change relative to baseline (%)"


@pytest.fixture(autouse=True)
def quiet():
    """No warning unless the test expects it."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        yield


def text_of(fig) -> str:
    return " ".join(w.text for w in written(fig))


# -- titles and axis labels ---------------------------------------------------------


def test_long_titles_and_labels_wrap():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1])
    ax.set(title=TITLE, ylabel=YLABEL, xlabel=TITLE)
    assert text_of(fig).count(TITLE) == 2 and YLABEL in text_of(fig)
    assert not off_page(fig) and not collisions(fig)


def test_every_side_wraps():
    fig, ax = pp.subplots(figsize=(400, 200))
    im = ax.scatter([0, 1], [0, 1], c=[0, 1])
    fig.colorbar(im, label=YLABEL)
    ax.twinx().set(ylabel=YLABEL, ylim=(0, 1))
    ax.twiny().set(xlabel=TITLE + " and on flight", xlim=(0, 1))
    assert text_of(fig).count(YLABEL) == 2 and TITLE in text_of(fig)
    assert not off_page(fig) and not collisions(fig)


@pytest.mark.parametrize("projection", [None, "polar", "3d"])
def test_titles_keep_out_of_the_neighboring_panel(projection):
    fig, axs = pp.subplots(1, 3, figsize=(420, 150), projection=projection)
    for ax in axs:
        ax.set(title="Mean walking speed after optogenetic silencing")
    assert not off_page(fig)
    assert not [pair for pair in collisions(fig) if any(" " in s for s in pair)]


def test_a_title_that_fits_is_left_alone():
    fig, ax = pp.subplots()
    ax.set(title="Walking speed", ylabel="speed (mm/s)")
    title = find(fig, "Walking speed")
    x0, _, x1, _ = frame(ax)
    assert title.middle[0] == pytest.approx((x0 + x1) / 2, abs=0.01)


def test_a_title_slightly_wider_than_the_plot_moves_before_it_wraps():
    fig, ax = pp.subplots(figsize=(150, 120))
    title = "Mean walking speed here"
    ax.set(title=title, ylabel="speed")
    w = find(fig, title)
    x0, _, x1, _ = frame(ax)
    assert w.box[2] - w.box[0] > x1 - x0
    assert not off_page(fig)


def test_a_word_that_cannot_fit_warns_once():
    fig, ax = pp.subplots(figsize=(120, 100))
    ax.set(title="Pneumonoultramicroscopicsilicovolcanoconiosis")
    with pytest.warns(UserWarning, match="has a word that is longer than its plot") as caught:
        fig._render()
    assert len(caught) == 1


def test_rich_titles_wrap_in_their_styles():
    fig, ax = pp.subplots()
    ax.set(title=pp.rich("Effect of ", pp.bold("optogenetic silencing", color="C3"), TITLE[31:]))
    assert TITLE in text_of(fig)
    assert not off_page(fig)


# -- figure legends -----------------------------------------------------------------


def many(n, label):
    fig, ax = pp.subplots()
    for i in range(n):
        ax.line([0, 1], [0, i], label=label.format(i))
    return fig


@pytest.mark.parametrize(
    ("loc", "n", "label"),
    [
        ("bottom", 4, "a rather long condition label {}"),
        ("bottom", 6, "condition {}"),
        ("right", 20, "cond {}"),
        ("right", 24, "c {}"),
    ],
)
def test_figure_legends_choose_columns_that_fit(loc, n, label):
    fig = many(n, label)
    fig.legend(loc)
    assert not off_page(fig) and not collisions(fig)
    assert all(label.format(i) in text_of(fig) for i in range(n))


def test_a_short_figure_legend_stays_in_one_row_or_column():
    fig = many(3, "c{}")
    fig.legend("bottom")
    assert len({find(fig, f"c{i}").corners[3][1] for i in range(3)}) == 1
    fig.legend("right")
    assert len({find(fig, f"c{i}").corners[3][0] for i in range(3)}) == 1


def test_a_figure_legend_that_cannot_fit_warns():
    fig = many(4, "an awfully long label that says far too much for the page it is on {}")
    fig.legend("bottom")
    with pytest.warns(UserWarning, match="figure legend .* does not fit"):
        fig._render()
    fig = many(8, "condition {}")
    fig.legend("bottom", ncols=8)  # asked for, so kept
    with pytest.warns(UserWarning, match="figure legend .* does not fit"):
        fig._render()


# -- tick labels --------------------------------------------------------------------

NAMES = ["a rather long first label", "second", "a long label at the end"]


def named_ticks(rotation, **kwargs):
    fig, ax = pp.subplots(**kwargs)
    ax.bar([0, 1, 2], [1, 2, 3])
    ax.set(xticks=[0, 1, 2], xticklabels=NAMES, xtickrotation=rotation)
    return fig, ax


@pytest.mark.parametrize("rotation", ["auto", 0, 30, 45, 60, 90, -30, -45, -90])
@pytest.mark.parametrize("size", [(250, 200), (300, 220)])
def test_tick_labels_stay_on_the_page_and_below_the_plot(rotation, size):
    fig, ax = named_ticks(rotation, figsize=size)
    assert not off_page(fig)
    bottom = frame(ax)[3]
    assert all(w.box[1] > bottom for w in written(fig) if w.text in NAMES)


@pytest.mark.parametrize("rotation", [90, -90])
def test_upright_tick_labels_are_centered_on_their_ticks(rotation):
    fig, ax = named_ticks(rotation)
    for x, name in enumerate(NAMES):
        assert find(fig, name).middle[0] == pytest.approx(ax._last_view.tf.x(x), abs=0.5)


def test_slanted_tick_labels_end_at_their_ticks():
    fig, ax = named_ticks(45)
    for x, name in enumerate(NAMES):
        _, _, right, _ = find(fig, name).box
        assert right == pytest.approx(ax._last_view.tf.x(x) + 5, abs=2)
    fig, ax = named_ticks(-45)
    for x, name in enumerate(NAMES):
        left, _, _, _ = find(fig, name).box
        assert left == pytest.approx(ax._last_view.tf.x(x) - 5, abs=2)
