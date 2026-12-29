"""Axes that share an axis show its labels once, at the edge of the grid."""

from __future__ import annotations

import pytest

import pyplotrs as pp

from .drawn import frame, texts
from .lettering import collisions, off_page


def grid(rows, cols, **kwargs):
    fig, axs = pp.subplots(rows, cols, figsize=(400, 300), **kwargs)
    flat = [ax for r in axs for ax in (r if isinstance(r, list) else [r])]
    for i, ax in enumerate(flat):
        ax.line([0, 10 + i], [0, 1 + i])
    return fig, flat


def names(fig) -> list[str]:
    return [s for s, _ in texts(fig)]


def test_a_stack_labels_x_at_the_bottom_only():
    fig, axs = grid(3, 1, sharex=True)
    for ax in axs:
        ax.set(xlabel="time (s)", ylabel="v", yticks=[])
    fig._render()
    assert names(fig).count("time (s)") == 1 and names(fig).count("v") == 3
    assert names(fig).count("10.0") == 1
    shared = frame(axs[0])[3] - frame(axs[0])[1]
    fig.set(inner_labels=True)
    assert names(fig).count("time (s)") == 3 and names(fig).count("10.0") == 3
    assert shared > frame(axs[0])[3] - frame(axs[0])[1] + 10


def test_a_grid_labels_its_left_and_bottom_edges():
    fig, axs = grid(3, 4, sharex=True, sharey=True)
    fig._render()
    ticks = names(fig)
    lone, one = grid(3, 4)
    del one
    assert ticks.count("0") == 4 + 3
    assert len(ticks) < len(names(lone)) / 2
    assert not collisions(fig) and not off_page(fig)
    # Neighbors move together where nothing is written between them.
    assert frame(axs[1])[0] - frame(axs[0])[2] < 14
    assert frame(axs[4])[1] - frame(axs[0])[3] < 14


@pytest.mark.parametrize(("share", "count"), [("row", 6), ("col", 3), (False, 6)])
def test_sharing_across_a_row_hides_nothing_below(share, count):
    fig, axs = grid(2, 3, sharex=share)
    for ax in axs:
        ax.set(xlabel="time (s)", yticks=[])
    assert names(fig).count("time (s)") == count


def test_labels_that_differ_are_kept():
    fig, axs = grid(2, 1, sharex=True)
    axs[0].set(xlabel="top only", xticks=[0, 1])
    assert names(fig).count("1") == 1 and "top only" in names(fig)
    axs[1].set(xlabel="bottom")
    assert {"top only", "bottom"} <= set(names(fig))


@pytest.mark.parametrize("first", [0, 1])
def test_ticks_and_their_names_are_shared(first):
    fig, axs = grid(1, 2, sharey=True)
    axs[first].set(yticks=[0, 1], yticklabels=["off", "on"])
    assert names(fig).count("off") == names(fig).count("on") == 1
    for ax in axs:
        assert ax.get_yticks() == [0, 1]
    axs[1 - first].set(yformatter="{x:.2f}", yticklabels=None)
    assert names(fig).count("1.00") == 1


def test_tick_labels_are_hidden_on_one_axes_alone():
    fig, axs = grid(2, 1, sharex=True)
    for ax in axs:
        ax.set(yticks=[])
    axs[0].set(xticklabels=[])  # as in matplotlib code, where it is the inner one
    assert names(fig).count("10.0") == 1
    axs[1].set(xticklabels=[])  # now nothing would show them
    assert "10.0" not in names(fig)
    axs[0].set(xticklabels=None)
    assert names(fig).count("10.0") == 1
    assert axs[1].get_xticklabels() == [""] * len(axs[1].get_xticks())


def test_the_cells_of_a_mosaic_share_axes():
    _, axd = pp.subplot_mosaic("AAB;CDB", sharex="col", sharey=True)
    assert axd["A"].xaxis is axd["C"].xaxis is not axd["D"].xaxis
    assert len({ax.yaxis for ax in axd.values()}) == 1
    _, axd = pp.subplot_mosaic("AB;CD", sharex=True, projection={"A": "polar", "D": "3d"})
    assert axd["B"].xaxis is axd["C"].xaxis


def test_no_break_on_an_axis_shared_with_one_that_has_twins():
    _, axs = grid(1, 2, sharex=True)
    axs[1].twinx()
    with pytest.raises(ValueError, match="twin"):
        axs[0].set(xbreak=(2, 4))
    axs[0].set(ybreak=(0.2, 0.4))


def test_labels_stay_when_nothing_below_shows_them():
    fig, axs = grid(2, 1, sharex=True)
    axs[1].set(frame=False)
    assert "10.0" in names(fig)
    # Of these three only the second stands on one with the same columns.
    fig = pp.figure(nrows=2, ncols=2, sharex=True)
    for ax in (fig.add_axes(0, 0, rowspan=2), fig.add_axes(0, 1), fig.add_axes(1, 1)):
        ax.line([0, 1], [0, 1])
        ax.set(xticks=[0, 1], yticks=[])
    assert names(fig).count("0") == 2


def test_hiding_tick_labels_by_hand_frees_their_space():
    fig, axs = grid(3, 1)
    fig._render()
    before = frame(axs[0])[3] - frame(axs[0])[1]
    for ax in axs:
        ax.set(xticklabels=[])
    fig._render()
    assert frame(axs[0])[3] - frame(axs[0])[1] > before + 8
