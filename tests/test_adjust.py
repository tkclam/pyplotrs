"""Marks can be changed after they are drawn, by the names the methods use."""

import copy
import dataclasses
import inspect
import pickle

import numpy as np
import pytest

import pyplotrs as pp

from .drawn import marks, shapes, texts

RED, BLUE = (255, 0, 0, 255), (0, 0, 255, 255)
X = [0.0, 1.0, 2.0]
GRID = np.arange(12.0).reshape(3, 4)

MARKS = {
    "line": lambda ax, **kw: ax.line(X, X, **kw),
    "scatter": lambda ax, **kw: ax.scatter(X, X, **kw),
    "step": lambda ax, **kw: ax.step(X, X, **kw),
    "stairs": lambda ax, **kw: ax.stairs(X, **kw),
    "stem": lambda ax, **kw: ax.stem(X, [1, 2, 3], **kw),
    "errorbar": lambda ax, **kw: ax.errorbar(X, X, yerr=1, **kw),
    "bar": lambda ax, **kw: ax.bar(X, [1, 2, 3], yerr=0.5, **kw),
    "barh": lambda ax, **kw: ax.barh(X, [1, 2, 3], xerr=0.5, **kw),
    "hist": lambda ax, **kw: ax.hist([1, 2, 2, 3], **kw),
    "fill_between": lambda ax, **kw: ax.fill_between(X, X, **kw),
    "boxplot": lambda ax, **kw: ax.boxplot([[*X, 99.0]], **kw),
    "violinplot": lambda ax, **kw: ax.violinplot([X], **kw),
    "swarmplot": lambda ax, **kw: ax.swarmplot([X, X], **kw),
    "quiver": lambda ax, **kw: ax.quiver(X, X, X, X, **kw),
    "streamplot": lambda ax, **kw: ax.streamplot(X, X, np.ones((3, 3)), np.ones((3, 3)), **kw),
    "contour": lambda ax, **kw: ax.contour(GRID, **kw),
    "hlines": lambda ax, **kw: ax.hlines(X, 0, 1, **kw),
    "vlines": lambda ax, **kw: ax.vlines(X, 0, 1, **kw),
    "eventplot": lambda ax, **kw: ax.eventplot([X, X], **kw),
    "axhline": lambda ax, **kw: ax.axhline(1, **kw),
    "axvline": lambda ax, **kw: ax.axvline(1, **kw),
    "axhspan": lambda ax, **kw: ax.axhspan(0, 1, **kw),
    "axvspan": lambda ax, **kw: ax.axvspan(0, 1, **kw),
    "axline": lambda ax, **kw: ax.axline((0, 0), (1, 1), **kw),
    "polygon": lambda ax, **kw: ax.polygon([(0, 0), (1, 0), (1, 1)], **kw),
    "circle": lambda ax, **kw: ax.circle((0, 0), 1, **kw),
    "arrow": lambda ax, **kw: ax.arrow(0, 0, 1, 1, **kw),
    "scalebar": lambda ax, **kw: ax.scalebar(x=1, **kw),
    "bracket": lambda ax, **kw: ax.bracket(0, 1, y=1, **kw),
    "text": lambda ax, **kw: ax.text(0, 0, "a", **kw),
    "annotate": lambda ax, **kw: ax.annotate("a", (0, 0), (1, 1), **kw),
}
FIELDS = {
    "imshow": lambda ax, **kw: ax.imshow(GRID, **kw),
    "rgb": lambda ax, **kw: ax.imshow(np.full((2, 2, 3), 100), **kw),
    "pcolormesh": lambda ax, **kw: ax.pcolormesh([0, 1, 3, 4, 9], [0, 1, 2, 4], GRID, **kw),
    "contourf": lambda ax, **kw: ax.contourf(GRID, **kw),
    "hist2d": lambda ax, **kw: ax.hist2d(X, X, **kw),
    "hexbin": lambda ax, **kw: ax.hexbin(
        [0, 1, 1, 2, 2, 2, 2], [0, 1, 1, 2, 2, 2, 2], gridsize=3, **kw
    ),
}
VALUES = {
    "color": "red",
    "alpha": 0.4,
    "linewidth": 3,
    "linestyle": "--",
    "marker": "s",
    "markersize": 9,
    "size": 9,
    "fontsize": 15,
    "edgewidth": 4,
    "edgecolor": "blue",
    "hatch": "/",
    "cmap": "magma",
    "norm": "log",
    "capsize": 6,
    "weight": "bold",
    "style": "italic",
    "ha": "right",
    "va": "top",
    "rotation": 30,
    "zorder": 5,
    "label": "new",
}


def draw(make, kwargs, *changes):
    fig, ax = pp.subplots(theme=pp.themes.default.replace(font_family=("Liberation Sans",)))
    mark = make(ax, **kwargs)
    for name, value in changes:
        setattr(mark, name, value)
    return fig.to_bytes("svg")


def _cases():
    for name, make in {**MARKS, **FIELDS}.items():
        method = {"rgb": "imshow"}.get(name, name)
        params = set(inspect.signature(getattr(pp.Axes, method)).parameters)
        params |= {"step": {"color", "alpha"}, "circle": {"color", "alpha"}}.get(name, set())
        if name in ("rgb",):
            params = {"alpha"}
        for option in sorted(params & set(VALUES)):
            if not (name in ("contour", "contourf") and option in ("cmap", "norm")):
                yield pytest.param(make, option, id=f"{name}-{option}")


@pytest.mark.parametrize(("make", "option"), list(_cases()))
def test_an_attribute_does_what_the_option_does(make, option):
    base = {}
    if option == "edgewidth" or make is MARKS["polygon"]:
        base["edgecolor"] = "k"
    if option == "fontsize" and make is MARKS["contour"]:
        base["labels"] = True
    if option == "markersize" and make is MARKS["line"]:
        base["marker"] = "o"
    if option in ("cmap", "norm") and make in (MARKS["line"], MARKS["scatter"]):
        base["c"] = [1, 2, 4]
    want = draw(make, {**base, option: VALUES[option]})
    if option not in ("zorder", "label"):
        assert want != draw(make, base)
    assert draw(make, base, (option, VALUES[option])) == want


@pytest.mark.parametrize("make", MARKS.values(), ids=MARKS)
def test_alpha_and_color_can_be_changed_in_any_order(make):
    red, faint, gone = ("color", "red"), ("alpha", 0.4), ("alpha", 0.0)
    want = draw(make, {}, red, faint)
    assert draw(make, {}, faint, red) == want
    assert draw(make, {}, faint, gone, red, faint) == want
    assert draw(make, {}, red, gone, faint) == want


@pytest.mark.parametrize("make", FIELDS.values(), ids=FIELDS)
def test_fields_fade(make):
    assert draw(make, {}, ("alpha", 0.4)) == draw(make, {"alpha": 0.4})


@pytest.mark.parametrize(
    ("name", "value", "error", "match"),
    [
        ("color", "notacolor", ValueError, "notacolor"),
        ("linestyle", "wavy", ValueError, "wavy"),
        ("linestyle", None, ValueError, "'none' for no line"),
        ("marker", "star", ValueError, "expected one of o"),
        ("linewidth", -1, ValueError, "linewidth must be 0 or more"),
        ("linewidth", "thick", TypeError, "linewidth must be a number"),
        ("alpha", 50, ValueError, "alpha runs from 0"),
        ("clip", "yes", TypeError, "True or False"),
        ("xs", [1, 2], ValueError, "keep its 3 values"),
        ("cmap", "magma", AttributeError, "not colored by value"),
        ("lw", 5, AttributeError, "did you mean 'linewidth'"),
        ("ls", "-", AttributeError, "did you mean 'linestyle'"),
        ("ms", 5, AttributeError, "did you mean 'markersize'"),
        ("colour", "red", AttributeError, "did you mean 'color'"),
        ("nonsense", 5, AttributeError, "it has alpha, "),
    ],
)
def test_wrong_attributes_raise_when_they_are_set(name, value, error, match):
    fig, ax = pp.subplots()
    line = ax.line(X, X)
    before = fig.to_bytes("svg")
    with pytest.raises(error, match=match):
        setattr(line, name, value)
    assert fig.to_bytes("svg") == before


def test_attributes_used_up_in_the_making_are_fixed():
    _, ax = pp.subplots()
    with pytest.raises(AttributeError, match="cmap of ContourSet cannot be changed"):
        ax.contour(GRID).cmap = "magma"
    with pytest.raises(AttributeError, match="yerr of ErrorBars"):
        ax.errorbar(X, X, yerr=1).yerr = 2
    with pytest.raises(AttributeError, match="'color'"):
        ax.contourf(GRID).color = "red"


def test_data_can_be_replaced():
    x = np.array([0.0, 1.0, 5.0])
    fig, ax = pp.subplots()
    line = ax.line(X, X, color=RED)
    line.xs = x
    x[:] = 0
    assert ax.get_xlim()[1] > 5
    fig.to_bytes("svg")


def test_one_color_replaces_the_colors_of_parts():
    fig, ax = pp.subplots()
    ax.bar(X, X, color=["r", "g", "b"]).color = "red"
    ax.scatter(X, X, c=X).color = "red"
    ax.set(frame=False)
    assert {s.fill for s in marks(fig)} == {RED}


def test_norm_scales_to_the_data_of_the_mark():
    _, ax = pp.subplots()
    points = ax.scatter(X, X, c=[1, 10, 100])
    points.norm = "log"
    assert points.norm.limits == (1, 100)
    points.values = [1, 10, 1000]
    points.norm = pp.norms.Norm()
    assert points.norm.limits == (1, 1000)


@pytest.mark.parametrize("make", {**MARKS, **FIELDS}.values(), ids={**MARKS, **FIELDS})
def test_remove(make):
    fig, ax = pp.subplots()
    empty = fig.to_bytes("svg")
    mark = make(ax)
    mark.remove()
    assert ax.artists == ()
    ax.set(margin=0.05)
    if make not in (
        *FIELDS.values(),
        MARKS["boxplot"],
        MARKS["violinplot"],
        MARKS["swarmplot"],
    ):  # they set the axes up
        assert fig.to_bytes("svg") == empty
    with pytest.raises(ValueError, match="not on an axes"):
        mark.remove()


def test_a_removed_pie_takes_its_labels_along():
    fig, ax = pp.subplots()
    ax.pie([1, 2], labels=["a", "b"], autopct="{:.0f}%").remove()
    with pytest.warns(UserWarning, match="no mark has a label"):
        ax.legend()
    assert texts(fig) == []


def test_removal_on_polar_and_3d_axes():
    for projection, data in (("polar", (X, X)), ("3d", (X, X, X))):
        fig, ax = pp.subplots(projection=projection)
        ax.line(*data, color=RED).remove()
        assert RED not in [s.stroke for s in shapes(fig)]
        ax.scatter(*data).color = BLUE
        assert BLUE in [s.fill for s in shapes(fig)]


def test_the_list_of_artists_cannot_be_mistaken_for_the_marks():
    _, ax = pp.subplots()
    line = ax.line(X)
    with pytest.raises(AttributeError):
        ax.artists.remove(line)


def test_changed_marks_survive_copying():
    fig, ax = pp.subplots()
    ax.line(X).color = "red"
    ax.stem(X, X).alpha = 0.5
    ax.pcolormesh([0, 1, 3, 4, 9], [0, 1, 2, 4], GRID).cmap = "magma"
    want = fig.to_bytes("svg")
    for twin in (pickle.loads(pickle.dumps(fig)), copy.deepcopy(fig)):
        assert (twin.to_bytes("svg") == want) is True
        line = twin.axes[0].artists[0]
        with pytest.raises(AttributeError, match="linewidth"):
            line.lw = 3
        line.color = "blue"
        assert line.color == BLUE
        line.remove()
        assert len(twin.axes[0].artists) == 2
    assert len(ax.artists) == 3


def test_style_options_are_attributes_of_the_mark():
    styles = set(VALUES)
    for name, make in {**MARKS, **FIELDS}.items():
        if name == "rgb":
            continue
        _, ax = pp.subplots()
        mark = make(ax)
        known = {f.name for f in dataclasses.fields(mark)} | set(dir(mark))
        params = set(inspect.signature(getattr(pp.Axes, name)).parameters)
        assert params & styles <= known, name


def test_axes_and_figures_take_no_unknown_attributes():
    fig, ax = pp.subplots()
    for name, value in (("xlabel", "t"), ("xlim", (0, 1)), ("grid", True)):
        with pytest.raises(AttributeError, match=rf"use set\({name}=...\)"):
            setattr(ax, name, value)
    with pytest.raises(AttributeError, match="did you mean 'title'"):
        ax.titel = "a"
    ax.title = "a"
    _, polar = pp.subplots(projection="polar")
    with pytest.raises(AttributeError, match=r"use set\(rmax=...\)"):
        polar.rmax = 3
    _, ax3 = pp.subplots(projection="3d")
    ax3.xlabel, ax3.elev = "x", 10
    with pytest.raises(AttributeError, match=r"use set\(xlim=...\)"):
        ax3.xlim = (0, 1)
    with pytest.raises(AttributeError, match="Figure has no attribute 'dpi'"):
        fig.dpi = 300
    with pytest.raises(AttributeError, match=r"use set\(suptitle=...\)"):
        fig.suptitle = "a"
