"""The everyday interface: what calls accept, refuse and suggest."""

import datetime as dt
import inspect

import numpy as np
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


# -- wrong values --------------------------------------------------------------

X = [1.0, 2.0, 3.0]
Z = [[1.0, 2.0], [3.0, 4.0]]


def _set(**kwargs):
    return lambda ax: ax.set(**kwargs)


WRONG = {
    "imshow origin": (lambda ax: ax.imshow(Z, origin="bottom"), "'upper' or 'lower', got 'bottom'"),
    "imshow aspect": (lambda ax: ax.imshow(Z, aspect=2), "aspect must be 'equal' or 'auto'"),
    "imshow extent": (lambda ax: ax.imshow(Z, extent=(0, 1)), "extent must be 4 numbers"),
    "text coords": (lambda ax: ax.text(0, 0, "a", coords="figure"), "coords must be 'data' or"),
    "text weight": (lambda ax: ax.text(0, 0, "a", weight="heavy"), "'normal' or 'bold'"),
    "text ha": (lambda ax: ax.text(0, 0, "a", ha="middle"), "'left', 'center' or 'right'"),
    "text fontsize": (lambda ax: ax.text(0, 0, "a", fontsize="big"), "fontsize must be a number"),
    "hist histtype": (lambda ax: ax.hist(X, histtype="stepfilled"), "'bar' or 'step'"),
    "hist bins": (lambda ax: ax.hist(X, bins=0), "bins must be 1 or more"),
    "hist edges": (lambda ax: ax.hist(X, bins=[1]), "at least two edges"),
    "hist2d bins": (lambda ax: ax.hist2d(X, X, bins=(3, 0)), "bins must be 1 or more"),
    "hexbin": (lambda ax: ax.hexbin(X, X, gridsize=0), "gridsize must be 1 or more"),
    "line alpha": (lambda ax: ax.line(X, alpha=50), "alpha runs from 0"),
    "line linewidth": (lambda ax: ax.line(X, linewidth=-1), "linewidth must be 0 or more"),
    "line marker": (lambda ax: ax.line(X, marker="none"), "None for no marker"),
    "line color": (lambda ax: ax.line(X, color="stelblue"), "did you mean 'steelblue'"),
    "stem linewidth": (lambda ax: ax.stem(X, linewidth=-1), "linewidth must be 0 or more"),
    "step where": (lambda ax: ax.step(X, X, where="before"), "where must be"),
    "scatter limits": (lambda ax: ax.scatter(X, X, c=X, vmin=5, vmax=1), "vmin must not be above"),
    "bar width": (lambda ax: ax.bar(X, X, width=-1), "width must be 0 or more"),
    "bar hatch": (lambda ax: ax.bar(X, X, hatch="o"), "hatch must be made of"),
    "boxplot": (lambda ax: ax.boxplot([X], orientation="h"), "'vertical' or 'horizontal'"),
    "violinplot": (lambda ax: ax.violinplot([X], points=1), "points must be 2 or more"),
    "eventplot": (lambda ax: ax.eventplot([X], orientation="up"), "orientation must be"),
    "streamplot": (lambda ax: ax.streamplot([0, 1], [0, 1], Z, Z, density=0), "more than 0"),
    "scalebar loc": (
        lambda ax: ax.scalebar(x=1, loc="bottom right"),
        "'lower right', 'lower left'",
    ),
    "scalebar x": (lambda ax: ax.scalebar(x=-1), "x must be more than 0"),
    "axis": (lambda ax: ax.axis("tight"), "'on', 'off', 'equal' or 'auto'"),
    "legend loc": (lambda ax: ax.legend("bottom"), "expected one of best"),
    "legend ncols": (lambda ax: ax.legend(ncols=0), "ncols must be 1 or more"),
    "limits": (_set(xlim=5), r"xlim must be a pair \(lo, hi\)"),
    "equal limits": (_set(ylim=(2, 2)), "ylim needs two different"),
    "grid": (_set(grid="x"), "grid must be True or False"),
    "aspect": (_set(aspect=2), "aspect must be 'auto' or 'equal'"),
    "title_loc": (_set(title_loc="top"), "title_loc must be"),
    "formatter": (_set(xformatter="%.2f"), r"like '\{x:.2f\}', got '%.2f'"),
    "broken formatter": (_set(yformatter="{y:.2f}"), "cannot format a number"),
    "labels": (_set(xticks=[1, 2, 3], xticklabels=["a", "b"]), "each of the 3 ticks, got 2"),
}


@pytest.mark.parametrize(("call", "message"), WRONG.values(), ids=WRONG)
def test_wrong_values_raise_in_the_call_that_got_them(call, message):
    _, ax = pp.subplots()
    ax.line(X, X, label="a")
    with pytest.raises((ValueError, TypeError), match=message):
        call(ax)
    assert len(ax.artists) == 1


def test_figures_check_their_options():
    fig, ax = pp.subplots()
    points = ax.scatter([1, 2], [1, 2], c=[1, 2])
    for call, message in {
        lambda: pp.subplots(sharex="rows"): "sharex must be True, False, 'all', 'row'",
        lambda: pp.subplots(0): "nrows must be 1 or more",
        lambda: fig.colorbar(points, orientation="up"): "orientation must be",
        lambda: fig.colorbar(points, shrink=0): "shrink must be more than 0",
        lambda: fig.colorbar(points, formatter="%d"): "a place for the number",
        lambda: fig.legend("left"): "loc must be 'right' or 'bottom'",
        lambda: fig.to_bytes("jpg"): "format must be 'png', 'pdf', 'svg' or 'html'",
        lambda: fig.to_bytes(dpi=0): "dpi must be more than 0",
        lambda: pp.set_theme(title_weight="heavy"): "title_weight must be 'normal' or 'bold'",
        lambda: pp.set_theme(line_width=-1): "line_width must be 0 or more",
        lambda: pp.set_theme(grid="y"): "grid must be True or False",
        lambda: pp.set_theme(spines=("lef",)): "each of spines must be 'left'",
        lambda: pp.set_theme(linewidth=2): "did you mean 'line_width'",
    }.items():
        with pytest.raises((ValueError, TypeError), match=message):
            call()


@pytest.mark.parametrize(
    ("share", "want"),
    [
        ("all", [1000] * 4),
        (True, [1000] * 4),
        ("none", [1, 10, 100, 1000]),
        ("row", [10, 10, 1000, 1000]),
        ("col", [100, 1000, 100, 1000]),
    ],
)
def test_shared_limits(share, want):
    _, axs = pp.subplots(2, 2, sharex=share)
    axs = [ax for row in axs for ax in row]
    for i, ax in enumerate(axs):
        ax.line([0, 10**i], [0, 1])
        ax.set(xmargin=0)
    assert [ax.get_xlim()[1] for ax in axs] == want


def test_brackets_join_groups_that_exist():
    _, ax = pp.subplots()
    ax.bar(["a", "b"], [1, 2])
    with pytest.raises(ValueError, match="'c' is not a category on the x axis; it has 'a' or 'b'"):
        ax.bracket("a", "c", 0.01)
    assert ax.get_xticklabels() == ["a", "b"]


def test_a_legend_of_nothing_warns():
    fig, ax = pp.subplots()
    ax.line(X)
    for call in (ax.legend, fig.legend):
        with pytest.warns(UserWarning, match="no mark has a label") as caught:
            call()
        assert caught[0].filename == __file__


def test_new_ticks_drop_the_names_of_the_old_ones():
    _, ax = pp.subplots()
    ax.line([0, 5])
    ax.set(yticks=[1, 2], yticklabels=["a", "b"])
    ax.set(yticks=[1, 2, 3])
    assert ax.get_yticklabels() == ["1", "2", "3"]


def test_options_take_numpy_values():
    fig, ax = pp.subplots()
    ax.line(X, linewidth=np.float32(2), alpha=np.int64(1), simplify=np.bool_(False))
    ax.set(grid=np.bool_(True), xminor=np.int64(2), xlim=np.array([0, 3]))
    ax.hist(X, bins=np.int64(3))
    fig.to_bytes("svg")


def test_no_color_at_all():
    fig, ax = pp.subplots()
    ax.bar([1], [1], color="none", edgecolor="red")
    ax.scatter([1], [1], color="none", edgecolor="red")
    assert {s.stroke for s in marks(fig)} == {(255, 0, 0, 255)}
    assert not any(s.fill and s.fill[3] for s in marks(fig))
