"""The everyday interface: what calls accept, refuse and suggest."""

import datetime as dt

import pytest

import pyplotrs as pp

SAMPLES = [[1.0, 2.0, 3.0], [2.0, 3.0, 5.0], [4.0, 5.0, 9.0]]

# -- groups --------------------------------------------------------------------


@pytest.mark.parametrize("name", ["boxplot", "violinplot"])
def test_unnamed_groups_stand_where_categories_do_with_one_tick_each(name):
    _, ax = pp.subplots()
    getattr(ax, name)(SAMPLES)
    assert ax.get_xticks() == [0, 1, 2]
    assert ax.get_xticklabels() == ["0", "1", "2"]
    ax.set(xticklabels=["a", "b", "c"])
    assert ax.get_xticklabels() == ["a", "b", "c"]
    ax.set(xticks=[1], xticklabels=["b"])
    assert (ax.get_xticks(), ax.get_xticklabels()) == ([1], ["b"])


def test_groups_side_by_side_are_all_ticked():
    _, ax = pp.subplots()
    ax.boxplot(SAMPLES[:2], positions=[1, 3], vertical=False)
    ax.boxplot(SAMPLES[2:], positions=[2], vertical=False)
    assert ax.get_yticks() == [1, 2, 3]
    assert ax.get_xticks() != [1, 2, 3]


def test_groups_on_dates_keep_date_ticks():
    _, ax = pp.subplots()
    ax.boxplot(SAMPLES[:2], positions=[dt.date(2026, 1, 1), dt.date(2026, 7, 1)])
    assert len(ax.get_xticks()) > 2
    assert "2026" in "".join(map(str, ax.get_xticklabels()))
