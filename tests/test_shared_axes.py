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
    for ax in axs:
        ax.set(xlim=(0, 1), xticks=[0, 1], yticks=[])
    axs[0].set(xticklabels=["on", "off"])
    assert {"on", "off", "0", "1"} <= set(names(fig))
    axs[0].set(xticklabels=["0", "1"], xlabel="top only")
    assert names(fig).count("0") == 1 and "top only" in names(fig)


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
