"""The everyday interface: what calls accept, refuse and suggest."""

import ast
import datetime as dt
import inspect
import re

import numpy as np
import pytest

import pyplotrs as pp
from pyplotrs import _hints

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
OTHER = {
    "set",
    "axis",
    "legend",
    "twinx",
    "twiny",
    "inset_axes",
    "secondary_xaxis",
    "secondary_yaxis",
}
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
    "hist edges": (lambda ax: ax.hist(X, bins=[1]), "at least two finite increasing"),
    "hist2d bins": (lambda ax: ax.hist2d(X, X, bins=(3, 0)), "bins must be 1 or more"),
    "hexbin": (lambda ax: ax.hexbin(X, X, gridsize=0), "gridsize must be 1 or more"),
    "line alpha": (lambda ax: ax.line(X, alpha=50), "alpha runs from 0"),
    "line linewidth": (lambda ax: ax.line(X, linewidth=-1), "linewidth must be 0 or more"),
    "line marker": (lambda ax: ax.line(X, marker="none"), "None for no marker"),
    "line color": (lambda ax: ax.line(X, color="stelblue"), "did you mean 'steelblue'"),
    "stem linewidth": (lambda ax: ax.stem(X, linewidth=-1), "linewidth must be 0 or more"),
    "step where": (lambda ax: ax.step(X, X, where="before"), "where must be"),
    "scatter limits": (lambda ax: ax.scatter(X, X, c=X, vmin=5, vmax=1), "vmin must be below vmax"),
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
    "ticks": (_set(xticks=1.0), "xticks must be a list"),
    "tick labels": (_set(xticks=[1], xticklabels="a"), "xticklabels must be a list"),
    "tick rotation": (_set(xtickrotation=float("nan")), "xtickrotation must be finite"),
    "limits": (_set(xlim=5), r"xlim must be a pair \(lo, hi\)"),
    "grid": (_set(grid="x"), "grid must be True or False"),
    "aspect": (_set(aspect=2), "aspect must be 'auto' or 'equal'"),
    "title_loc": (_set(title_loc="top"), "title_loc must be"),
    "formatter": (_set(xformatter="%.2f"), r"like '\{x:.2f\}', got '%.2f'"),
    "broken formatter": (_set(yformatter="{y:.2f}"), "cannot format a number"),
    "labels": (_set(xticks=[1, 2, 3], xticklabels=["a", "b"]), "got 2 xticklabels for 3 xticks"),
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
        lambda: fig.to_bytes("jpg"): "format must be 'png', 'pdf', 'svg', 'tiff' or 'html'",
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


# -- hints ---------------------------------------------------------------------

OWNERS = {
    "Axes": (pp.Axes, _hints.AXES),
    "Axes3D": (AXES["3d"], _hints.AXES3D),
    "PolarAxes": (AXES["polar"], _hints.POLAR),
    "Figure": (pp.Figure, _hints.FIGURE),
    "pyplotrs": (pp, _hints.MODULE),
    "Artist": (pp.Artist, _hints.MARK),
    "options": (pp, _hints.NOTES),
}


def calls_in(hint):
    """Every call written out in a hint, as ``(path, call)``."""
    for m in re.finditer(r"(?<![\w.])[A-Za-z_][\w.]*\(", hint):
        end = m.end()
        depth = 1
        while depth:
            depth += {"(": 1, ")": -1}.get(hint[end], 0)
            end += 1
        call = ast.parse(hint[m.start() : end], mode="eval").body
        yield m.group()[:-1], call


def resolve(path, owner):
    root, _, rest = path.partition(".")
    if root in ("Axes", "Figure"):
        return getattr(getattr(pp, root), rest)
    if root == "pp":
        out = pp
        for part in rest.split("."):
            out = getattr(out, part)
        return out
    return getattr(owner, path)


@pytest.mark.parametrize(
    ("owner", "name", "hint"),
    [(owner, name, hint) for owner, table in OWNERS.values() for name, hint in table.items()],
)
def test_every_hint_names_what_exists(owner, name, hint):
    if hint != _hints.NOTES.get(name):
        assert not hasattr(owner, name), "a hint for a name that is there is never shown"
    for path, call in calls_in(hint):
        f = resolve(path, owner)
        params = inspect.signature(f).parameters
        if inspect.isfunction(f) and "." in f.__qualname__ and not path.startswith("pp."):
            params = dict(list(params.items())[1:])  # self
        args = [k for k, p in params.items() if p.kind is p.POSITIONAL_OR_KEYWORD]
        if not any(p.kind is p.VAR_POSITIONAL for p in params.values()):
            assert len(call.args) <= len(args), hint
        for k in call.keywords:
            themes = path in ("pp.set_theme", "pp.theme_context")
            known = pp.Theme.__dataclass_fields__ if themes else params
            assert k.arg in known, hint
    for attribute in re.findall(r"attribute (\w+)|are in (\w+)", hint):
        obj = {pp.Axes: pp.subplots()[1], pp.Figure: pp.figure()}.get(owner)
        assert obj is None or hasattr(obj, "".join(attribute)), hint


def test_suggested_options_exist():
    everywhere = {k for _, params in methods() for k in params}
    everywhere |= set(inspect.signature(pp.Figure.colorbar).parameters)
    everywhere |= set(inspect.signature(pp.Axes.legend).parameters)
    everywhere |= set(pp.Theme.__dataclass_fields__)
    for theirs, ours in _hints.OPTIONS.items():
        assert set(ours) <= everywhere, theirs
    for note in _hints.NOTES.values():
        for option in re.findall(r"(?<![\w(])(\w+)=(?![^(]*\))", note):
            assert option in everywhere | set(inspect.signature(pp.subplots).parameters), note


@pytest.mark.parametrize(
    ("owner", "name", "message"),
    [
        ("2d", "set_xlabel", r"use set\(xlabel=...\)"),
        ("2d", "grid", r"use set\(grid=...\)"),
        ("2d", "scater", "did you mean 'scatter'"),
        ("2d", "set_theta_zero_location", "no attribute"),
        ("polar", "set_xlabel", "only 2D axes have it"),
        ("polar", "hexbin", "only 2D axes have it"),
        ("polar", "set_rmax", r"use set\(rmax=...\)"),
        ("3d", "set_zlabel", r"use set\(zlabel=...\)"),
        ("3d", "set_xscale", "only 2D axes have it"),
        ("3d", "grid", "always have a grid"),
        ("3d", "plot_surface", r"surface\(x, y, z\)"),
    ],
)
def test_missing_methods_say_what_to_use(owner, name, message):
    ax = pp.subplots(projection=None if owner == "2d" else owner)[1]
    with pytest.raises(AttributeError, match=message):
        getattr(ax, name)
    assert not hasattr(ax, name)


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("plot", r"pp.subplots\(\), then use Axes.line"),
        ("scatter", r"then use Axes.scatter\(\)"),
        ("xlabel", r"Axes.set\(xlabel=...\)"),
        ("semilogy", "yscale='log'"),
        ("subplot", "returns all the axes"),
        ("subplotss", "did you mean 'subplots'"),
        ("nothing_like_it", "no attribute 'nothing_like_it'$"),
    ],
)
def test_pyplot_names_say_what_to_use(name, message):
    with pytest.raises(AttributeError, match=message):
        getattr(pp, name)


X3 = (X, X, X)


@pytest.mark.parametrize(
    ("call", "message"),
    [
        (lambda fig, ax: ax.line(X, X, lw=2), r"line\(\) has no option 'lw'; .* 'linewidth'"),
        (lambda fig, ax: ax.line(X, X, ls=":"), "'linestyle'"),
        (lambda fig, ax: ax.line(X, X, linewdith=2), "'linewidth'"),
        (lambda fig, ax: ax.line(X, X, "r--"), "takes x, y, and then options by name: c, color"),
        (lambda fig, ax: ax.scatter(X, X, s=9), "did you mean 'size'"),
        (lambda fig, ax: ax.scatter(X, X, markersize=9), "did you mean 'size'"),
        (lambda fig, ax: ax.text(0, 0, "a", size=9), "did you mean 'fontsize'"),
        (lambda fig, ax: ax.text(0, 0, s="a"), "did you mean 'text'"),
        (lambda fig, ax: ax.text(0, 0, "a", transform=1), "coords='axes'"),
        (lambda fig, ax: ax.errorbar(X, X, fmt="o"), "linestyle=, marker= and color="),
        (lambda fig, ax: ax.errorbar(X, X, yer=1), "did you mean 'yerr'"),
        (lambda fig, ax: ax.bar(X, X, facecolor="r"), "did you mean 'color'"),
        (lambda fig, ax: ax.bar(X, X, linewidth=1), "did you mean 'edgewidth'"),
        (lambda fig, ax: ax.bar(X, X, yscale="log"), r"use set\(yscale=...\)"),
        (lambda fig, ax: ax.boxplot([X], labels=["a"]), "named by a dict"),
        (lambda fig, ax: ax.boxplot([X], vert=False), "did you mean 'orientation'"),
        (lambda fig, ax: ax.step(X, X, lw=2), r"step\(\) has no option 'lw'"),
        (lambda fig, ax: ax.circle((0, 0), 1, fc="r"), r"circle\(\) has no option 'fc'.*'color'"),
        (lambda fig, ax: ax.legend(ncol=2), "did you mean 'ncols'"),
        (lambda fig, ax: ax.legend(bbox_to_anchor=(1, 1)), r"Figure.legend\(\)"),
        (lambda fig, ax: ax.set(xlable="x"), "did you mean 'xlabel'"),
        (lambda fig, ax: ax.set(nonsense=1), "it has title, title_loc"),
        (lambda fig, ax: fig.save("a.png", bbox_inches="tight"), "saved whole"),
        (lambda fig, ax: fig.colorbar(None, cax=ax), "puts it beside those axes"),
        (lambda fig, ax: pp.subplots(dpi=300), r"Figure.save\(path, dpi=...\)"),
        (lambda fig, ax: pp.subplots(subplot_kw={}), "use projection="),
        (lambda fig, ax: pp.figure(layout="tight"), "layout is automatic"),
        (lambda fig, ax: pp.subplots(projection="3d")[1].line(*X3, lw=1), "'linewidth'"),
        (lambda fig, ax: pp.subplots(projection="polar")[1].line(X, X, lw=1), "'linewidth'"),
    ],
)
def test_unknown_options_say_what_to_use(call, message):
    with pytest.raises(TypeError, match=message):
        call(*pp.subplots())


def test_other_type_errors_are_left_alone():
    _, ax = pp.subplots()
    with pytest.raises(TypeError, match="missing 1 required positional argument: 'y'"):
        ax.scatter(X)
    with pytest.raises(TypeError, match="must be numbers"):
        ax.scatter(X, X, c=["a", "b", "c"])


def test_marks_hint_at_attributes():
    _, ax = pp.subplots()
    line = ax.line(X)
    for name, message in {
        "set_color": "assign to color",
        "set_lw": "assign to linewidth",
        "get_linewidth": "it is linewidth",
        "set_data": "xs and ys",
        "set_visible": r"remove\(\)",
    }.items():
        with pytest.raises(AttributeError, match=message):
            getattr(line, name)


# -- automatic colors ------------------------------------------------------------


def color_of(mark):
    return pp.themes.default.palette.index((*mark.color[:3], 255))


@pytest.mark.parametrize("band_first", [False, True])
def test_a_line_and_its_band_and_markers_match(band_first):
    _, ax = pp.subplots()
    for i in range(3):
        parts = [
            lambda: ax.line(X, X),
            lambda: ax.fill_between(X, X, 0, alpha=0.3),
            lambda: ax.scatter(X, X),
        ]
        assert [color_of(part()) for part in parts[:: -1 if band_first else 1]] == [i] * 3


def test_error_bars_match_what_they_are_drawn_on():
    _, ax = pp.subplots()
    line, bars = ax.line(X, X), ax.errorbar(X, X, yerr=1)
    assert color_of(line) == color_of(bars) == 0
    joined = ax.errorbar(X, X, yerr=1, linestyle="solid")
    assert color_of(joined) == 1


def test_nothing_drawn_on_a_solid_area_shares_its_color():
    _, ax = pp.subplots()
    marks = [
        ax.bar(X, X),
        ax.scatter(X, X),
        ax.line(X, X),
        ax.errorbar(X, X),
        ax.hist(X),
        ax.line(X),
    ]
    assert [color_of(m) for m in marks] == [0, 1, 1, 2, 3, 4]


def test_marks_of_twins_never_match():
    _, ax = pp.subplots()
    twin = ax.twinx()
    marks = [
        ax.line(X, X),
        twin.scatter(X, X),
        ax.fill_between(X, X),
        twin.line(X, X),
        ax.line(X, X),
    ]
    assert [color_of(m) for m in marks] == [0, 1, 0, 1, 2]


def test_polar_and_3d_marks_match_too():
    ax = AXES["polar"](pp.themes.default)
    assert [color_of(m) for m in (ax.line(X, X), ax.fill(X, X), ax.scatter(X, X))] == [0, 0, 0]
    ax = AXES["3d"](pp.themes.default)
    assert [color_of(m) for m in (ax.line(*X3), ax.scatter(*X3), ax.scatter(*X3))] == [0, 0, 1]


@pytest.mark.parametrize("labels", [True, "ab", 3])
def test_labels_are_a_list(labels):
    _, ax = pp.subplots()
    for name, draw in {
        "grouped_bar": lambda: ax.grouped_bar(["u", "v"], [[1, 2], [3, 4]], labels=labels),
        "stackplot": lambda: ax.stackplot([1, 2], [1, 2], [3, 4], labels=labels),
        "pie": lambda: ax.pie([1, 2], labels=labels),
    }.items():
        with pytest.raises(TypeError, match=rf"{name}\(\): labels must be a list, got"):
            draw()
