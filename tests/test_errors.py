"""Wrong input fails at the call, says what was wrong, and leaves nothing behind."""

import math
import subprocess
import sys

import pytest

import pyplotrs as pp
from pyplotrs import scales, ticker

from .conftest import known

Z = [[1.0, 2.0], [3.0, 4.0]]
RAGGED = [[1.0, 2.0, 3.0], [1.0, 2.0], [1.0, 2.0, 3.0]]

#: Columns of unequal length. The figure must not silently use the shorter one.
MISMATCHED = {
    "line": lambda ax: ax.line([1, 2, 3], [1, 2]),
    "line c": lambda ax: ax.line([1, 2, 3], [1, 2, 3], c=[1, 2]),
    "scatter": lambda ax: ax.scatter([1, 2, 3], [1, 2]),
    "scatter c": lambda ax: ax.scatter([1, 2, 3], [1, 2, 3], c=[1, 2]),
    "step": lambda ax: ax.step([1, 2, 3], [1, 2]),
    "stairs": lambda ax: ax.stairs([1, 2, 3], [1, 2]),
    "stem": lambda ax: ax.stem([1, 2, 3], [1, 2]),
    "errorbar": lambda ax: ax.errorbar([1, 2, 3], [1, 2]),
    "errorbar yerr": lambda ax: ax.errorbar([1, 2, 3], [1, 2, 3], yerr=[1, 2]),
    "errorbar xerr": lambda ax: ax.errorbar([1, 2, 3], [1, 2, 3], xerr=([1, 2], [1, 2, 3])),
    "bar": lambda ax: ax.bar([1, 2, 3], [1, 2]),
    "bar bottom": lambda ax: ax.bar([1, 2, 3], [1, 2, 3], bottom=[1, 2]),
    "bar color": lambda ax: ax.bar([1, 2, 3], [1, 2, 3], color=["r", "g"]),
    "barh": lambda ax: ax.barh([1, 2, 3], [1, 2]),
    "fill_between": lambda ax: ax.fill_between([1, 2, 3], [1, 2]),
    "fill_between y2": lambda ax: ax.fill_between([1, 2, 3], [1, 2, 3], [1, 2]),
    "fill_betweenx": lambda ax: ax.fill_betweenx([1, 2, 3], [1, 2]),
    "hlines": lambda ax: ax.hlines([1, 2, 3], [0, 1], 2),
    "vlines": lambda ax: ax.vlines([1, 2, 3], 0, [1, 2]),
    "quiver": lambda ax: ax.quiver([1, 2], [1, 2], [1], [1, 2]),
    "streamplot": lambda ax: ax.streamplot([1, 2, 3], [1, 2], Z, Z),
    "hist2d": lambda ax: ax.hist2d([1, 2, 3], [1, 2]),
    "hexbin": lambda ax: ax.hexbin([1, 2, 3], [1, 2]),
    "pcolormesh": lambda ax: ax.pcolormesh([1, 2, 3, 4], [1, 2], Z),
    "contour": lambda ax: ax.contour([1, 2, 3, 4], [1, 2], Z),
    "contourf": lambda ax: ax.contourf([1, 2], [1, 2, 3, 4], Z),
    "violinplot": lambda ax: ax.violinplot([[1, 2], [2, 3]], positions=[1]),
    "imshow ragged": lambda ax: ax.imshow(RAGGED),
    "pcolormesh ragged": lambda ax: ax.pcolormesh(RAGGED),
    "contour ragged": lambda ax: ax.contour(RAGGED),
    "contourf ragged": lambda ax: ax.contourf(RAGGED),
}


@pytest.mark.parametrize("name", MISMATCHED)
def test_mismatched_lengths_are_rejected(name):
    _, ax = pp.subplots()
    with pytest.raises(ValueError) as error:
        MISMATCHED[name](ax)
    assert not ax.artists and ax.get_xlim() == (0.0, 1.0)
    if name not in ("violinplot", "streamplot"):
        assert sum(c.isdigit() for c in str(error.value)) >= 2  # both lengths


@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: ax.pie([1, 2, 3], labels=["a"]),
        lambda ax: ax.stackplot([1, 2], [1, 2], [1, 2], labels=["a"]),
        lambda ax: ax.stackplot([1, 2, 3], [1, 2, 3], [1, 2]),
    ],
    ids=["pie", "stackplot labels", "stackplot"],
)
@known("new: a rejected call leaves part of its drawing in the axes")
def test_a_rejected_call_leaves_nothing_behind(draw):
    _, ax = pp.subplots()
    with pytest.raises((ValueError, IndexError)):
        draw(ax)
    assert not ax.artists


OPTIONS = {
    "linestyle": lambda ax: ax.line([0], [0], linestyle="dashdotted"),
    "hlines linestyle": lambda ax: ax.hlines([0], 0, 1, linestyle="Solid"),
    "marker": lambda ax: ax.scatter([0], [0], marker="*"),
    "line marker": lambda ax: ax.line([0], [0], marker="circle"),
    "color": lambda ax: ax.fill_between([0, 1], [0, 1], color="rde"),
    "cmap": lambda ax: ax.imshow(Z, cmap="virids"),
    "norm": lambda ax: ax.imshow(Z, norm="cubic"),
    "where": lambda ax: ax.step([0], [0], where="after"),
    "hist2d bins": lambda ax: ax.hist2d([1, 2], [1, 2], bins=0),
    "axline": lambda ax: ax.axline((0, 0)),
    "axline both": lambda ax: ax.axline((0, 0), (1, 1), slope=1),
    "xscale": lambda ax: ax.set(xscale="cubic"),
    "legend": lambda ax: ax.legend("top right"),
}


@pytest.mark.parametrize("name", OPTIONS)
def test_unknown_options_are_rejected_at_the_call(name):
    _, ax = pp.subplots()
    with pytest.raises(ValueError, match=r"\S+ \S+"):
        OPTIONS[name](ax)
    assert not ax.artists


SILENT = {
    "imshow origin": lambda ax: ax.imshow(Z, origin="bottom"),
    "text coords": lambda ax: ax.text(0, 0, "a", coords="figure"),
    "text ha": lambda ax: ax.text(0, 0, "a", ha="middle"),
    "histtype": lambda ax: ax.hist([1, 2], histtype="stepfilled"),
    "hist bins": lambda ax: ax.hist([1, 2], bins=0),
    "boxplot positions": lambda ax: ax.boxplot([[1, 2], [2, 3]], positions=[1]),
    "alpha": lambda ax: ax.line([0], [0], alpha=50),
    "linewidth": lambda ax: ax.line([0], [0], linewidth=-1),
    "formatter": lambda ax: ax.set(xformatter="%.2f"),
    "bracket": lambda ax: (ax.bar(["a", "b"], [1, 2]), ax.bracket("a", "c", 0.01)),
}


@known("UX-14")
@pytest.mark.parametrize("name", SILENT)
def test_every_option_is_checked(name):
    with pytest.raises(ValueError):
        SILENT[name](pp.subplots()[1])


@known("UX-14")
@pytest.mark.parametrize("mode", ["all", "none"])
def test_sharing_modes(mode):
    _, axs = pp.subplots(2, 2, sharex=mode)
    for i, ax in enumerate(axs[0] + axs[1]):
        ax.line([0, 10**i], [0, 1])
    limits = {ax.get_xlim() for ax in axs[0] + axs[1]}
    assert len(limits) == (1 if mode == "all" else 4)


@known("QUALITY-V2")
@pytest.mark.parametrize("sizes", [[1, -2, 3], [1, math.nan], [math.inf, 1]])
def test_pies_need_sizes(sizes):
    with pytest.raises(ValueError, match="pie"):
        pp.subplots()[1].pie(sizes)


@known("UX-23")
@pytest.mark.parametrize(
    ("args", "match"), [(([[1, 2, 3]] * 4,), "1-D"), (([1, 2, 3], [1, 2]), r"height|bar")]
)
def test_messages_name_the_argument(args, match):
    _, ax = pp.subplots()
    with pytest.raises((TypeError, ValueError), match=match):
        ax.line(*args) if len(args) == 1 else ax.bar(*args)


@pytest.mark.parametrize(
    "figure",
    [
        lambda: pp.subplots(figsize=(0, 100)),
        lambda: pp.subplots(figsize=(math.nan, 100)),
        lambda: pp.subplots(figsize=(3, 2), units="ft"),
        lambda: pp.subplots(1, 2, width_ratios=[1, 2, 3]),
        lambda: pp.subplots(2, 1, height_ratios=[1]),
        lambda: pp.subplot_mosaic("AB\nA"),
        lambda: pp.subplot_mosaic("AB\nBA"),
    ],
    ids=["figsize", "nan", "units", "widths", "heights", "ragged", "not a rectangle"],
)
def test_bad_layouts_are_rejected(figure):
    with pytest.raises(ValueError):
        figure()


@pytest.mark.parametrize(
    "code",
    [
        "a.hist2d([1, 2, 3], [1, 2, 3], bins=10**8)",
        pytest.param("a.hist([1, 2, 3], bins=10**13)", marks=known("QLT-03")),
        pytest.param("a.hexbin([1, 2], [1, 2], gridsize=10**9)", marks=known("QLT-03")),
        pytest.param(
            "a.set(title='$' + '{' * 200000 + 'x' + '}' * 200000 + '$'); f.to_bytes('svg')",
            marks=known("QLT-03"),
        ),
    ],
    ids=["hist2d", "hist", "hexbin", "braces"],
)
def test_oversized_arguments_raise_ordinary_errors(code):
    """In a process of its own, because the failure is losing the process."""
    src = f"import pyplotrs as pp; f, a = pp.subplots()\ntry: {code}\nexcept Exception: print('ok')"
    run = subprocess.run([sys.executable, "-c", src], capture_output=True, text=True, timeout=60)
    assert (run.returncode, run.stdout.strip()) == (0, "ok")


# -- reprs and hints ------------------------------------------------------------------------------


def test_objects_describe_themselves():
    fig, axs = pp.subplots(2, 2)
    _, polar = pp.subplots(projection="polar")
    _, space = pp.subplots(projection="3d")
    axs[0][0].line([1], [1])
    line = axs[0][0].artists[0]
    objects = [fig, axs[0][0], polar, space, line, pp.themes.dark, pp.colormaps.get("viridis")]
    objects += [scales.Symlog(2), scales.Categorical(["a"]), ticker.Eng("V"), ticker.get("{x}")]
    objects += [pp.animate(lambda i: fig, 3), pp.rich("a")]
    assert not [o for o in objects if " object at 0x" in repr(o) or len(repr(o)) > 200]
    assert "4 axes" in repr(fig)


@pytest.mark.parametrize("projection", [None, "polar", "3d"])
def test_hints_name_only_missing_methods(projection):
    """A hint for a name that exists could never be seen, and would be wrong."""
    from pyplotrs.axes import MATPLOTLIB_HINTS

    ax = pp.subplots(projection=projection)[1] if projection else pp.subplots()[1]
    for name in MATPLOTLIB_HINTS:
        with pytest.raises(AttributeError):
            getattr(ax, name)


def test_a_typo_gets_an_ordinary_error():
    fig, ax = pp.subplots()
    for owner in (fig, ax):
        with pytest.raises(AttributeError) as error:
            owner.lien  # noqa: B018
        assert "matplotlib" not in str(error.value)
