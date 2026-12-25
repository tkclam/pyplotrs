"""The everyday interface: what calls accept, refuse and suggest."""

import datetime as dt
import inspect

import pytest

import pyplotrs as pp

from .drawn import box, marks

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
    ax.boxplot(SAMPLES[:2], positions=[1, 3], orientation="horizontal")
    ax.boxplot(SAMPLES[2:], positions=[2], orientation="horizontal")
    assert ax.get_yticks() == [1, 2, 3]
    assert ax.get_xticks() != [1, 2, 3]


def test_groups_on_dates_keep_date_ticks():
    _, ax = pp.subplots()
    ax.boxplot(SAMPLES[:2], positions=[dt.date(2026, 1, 1), dt.date(2026, 7, 1)])
    assert len(ax.get_xticks()) > 2
    assert "2026" in "".join(map(str, ax.get_xticklabels()))


def test_violins_lie_down():
    fig, ax = pp.subplots()
    ax.violinplot(SAMPLES[:1], width=0.6, orientation="horizontal")
    assert box(ax, marks(fig)[0]) == pytest.approx((1, -0.3, 3, 0.3), abs=0.02)
    assert ax.get_yticks() == [0]


# -- names ---------------------------------------------------------------------

AXES = {
    "2d": type(pp.subplots()[1]),
    "polar": type(pp.subplots(projection="polar")[1]),
    "3d": type(pp.subplots(projection="3d")[1]),
}
#: Methods that do not add a mark.
OTHER = {"set", "axis", "legend", "twinx", "twiny", "inset_axes"}
#: Marks that are drawn with the axes, like its ticks.
FURNITURE = {"scalebar", "bracket"}
#: Words of matplotlib and of earlier versions for something we name otherwise.
NOT_OUR_WORDS = {
    "colors",
    "facecolor",
    "widths",
    "heights",
    "fontsizes",
    "baseline",
    "vertical",
    "vert",
    "format",
    "fmt",
    "linewidths",
    "linestyles",
    "lineoffsets",
    "linelengths",
    "s",
    "ms",
    "lw",
    "ls",
    "data",
    "data_",
    "X",
    "Y",
    "Z",
    "opacity",
}


def methods():
    for cls in AXES.values():
        for name, f in inspect.getmembers(cls, inspect.isfunction):
            if not name.startswith(("_", "get_")) and name not in OTHER:
                yield f"{cls.__name__}.{name}", inspect.signature(f).parameters


def test_one_word_per_concept():
    defaults = {}
    for name, params in methods():
        assert not NOT_OUR_WORDS & set(params), name
        if name.split(".")[1] not in FURNITURE and "kwargs" not in params:
            assert {"alpha", "zorder"} <= set(params), name
        assert ("edgecolor" in params) >= ("edgewidth" in params), name
        for k in ("color", "linestyle", "marker", "cmap", "norm", "vmin", "vmax", "label"):
            if k in params:
                defaults.setdefault(k, set()).add(params[k].default)
    assert defaults["label"] == defaults["norm"] == defaults["vmin"] == defaults["vmax"] == {None}
    assert defaults["cmap"] <= {"viridis", None}


@pytest.mark.parametrize("name", ["eventplot", "stackplot", "pie", "contour"])
def test_marks_with_parts_take_one_color_or_a_list(name):
    grid = [[0.0, 1.0], [2.0, 3.0]]
    call = {
        "eventplot": lambda ax, c: ax.eventplot([[1, 2], [3]], color=c),
        "stackplot": lambda ax, c: ax.stackplot([0, 1], [1, 2], [1, 1], color=c),
        "pie": lambda ax, c: ax.pie([1, 2], color=c),
        "contour": lambda ax, c: ax.contour(grid, levels=[0.5, 2.5], color=c),
    }[name]

    def drawn(color):
        fig, ax = pp.subplots()
        call(ax, color)
        painted = [s.stroke if name in ("eventplot", "contour") else s.fill for s in marks(fig)]
        return {c[:3] for c in painted if c}

    assert drawn("red") == {(255, 0, 0)}
    assert drawn(["red", "blue"]) == {(255, 0, 0), (0, 0, 255)}
    if name != "contour":
        with pytest.raises(ValueError, match="3 colors for 2"):
            drawn(["red", "blue", "lime"])
