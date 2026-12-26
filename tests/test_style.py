"""Colors, colormaps, norms, text and fonts."""

import itertools
import re
import warnings

import pytest

import pyplotrs as pp
from pyplotrs.colors import to_rgba
from tests.conftest import decode_png

from .drawn import shapes


def test_color_spellings():
    assert to_rgba("red") == (255, 0, 0, 255)
    assert to_rgba("#f008") == (255, 0, 0, 136)
    assert to_rgba("k") == (0, 0, 0, 255)
    assert to_rgba((1.0, 0.5, 0.0)) == (255, 128, 0, 255)
    assert to_rgba((255, 128, 0, 10)) == (255, 128, 0, 10)
    with pytest.raises(ValueError):
        to_rgba("#12")
    assert pp.themes.default.color("C1") == pp.themes.default.palette[1]


def test_colormaps():
    vir = pp.colormaps.get("viridis")
    assert vir(0.0) == (68, 1, 84, 255)
    assert pp.colormaps.get("viridis_r")(1.0) == vir(0.0)
    assert vir.reversed()(1.0) == vir(0.0)
    assert len(vir.lut(0.5)) == 1024
    assert "magma" in pp.colormaps.names("perceptually_uniform")
    assert "Blues" in pp.colormaps.names("sequential")
    assert len(pp.colormaps.palette("tab10")) == 10
    custom = pp.Colormap.from_colors(["black", "white"])
    assert custom(0.0)[:3] == (0, 0, 0) and custom(1.0)[:3] == (255, 255, 255)
    with pytest.raises(ValueError, match="unknown colormap"):
        pp.colormaps.get("nope")


def test_norms():
    n = pp.norms.Norm().autoscale([1.0, 3.0])
    assert n.limits == (1.0, 3.0) and n(2.0) == 0.5
    log = pp.norms.LogNorm().autoscale([1, 10, 100])
    assert log(10) == pytest.approx(0.5)
    two = pp.norms.TwoSlopeNorm(0).autoscale([-1, 4])
    assert two(0) == 0.5 and two(4) == 1.0
    bounds = pp.norms.BoundaryNorm([0, 1, 2])
    assert bounds(0.5) == 0.25 and bounds(1.5) == 0.75
    assert pp.norms.get("log", 1, 10).limits == (1, 10)


@pytest.mark.parametrize(
    "norm", ["log", pp.norms.TwoSlopeNorm(0.5), pp.norms.BoundaryNorm([0, 0.5, 1])]
)
def test_colorbars_follow_the_norm(norm):
    fig, ax = pp.subplots()
    fig.colorbar(ax.imshow([[0.1, 0.5], [0.7, 1.0]], norm=norm), label="value")
    fig.to_bytes("svg")


def test_rich_text():
    s = pp.rich("a ", pp.bold("b", color="C1"), pp.mark("c"), pp.italic("d", scale=0.8))
    assert s.text == "a bcd" and pp.plain(s) == "a bcd"
    with pytest.raises(TypeError, match="style"):
        pp.rich("x", colour="red")
    fig, ax = pp.subplots()
    ax.set(title=s, xlabel=pp.underline("u"), ylabel=pp.strike("s"))
    runs = re.findall(r'preserve">([^<]*)<', fig.to_bytes("svg").decode())
    assert {"a ", "b", "c", "d", "u", "s"} <= set(runs)


def test_math_renders_and_unknown_commands_warn():
    fig, ax = pp.subplots()
    ax.set(title=r"$\alpha^2 + \sqrt{\frac{x}{y}}$", xlabel=r"$\textcolor{C1}{\mu}$m")
    fig.to_bytes("png", dpi=72)
    ax.set(ylabel=r"$\notarealcommand$")
    with pytest.warns(pp.MathTextWarning, match="notarealcommand"):
        fig.to_bytes("png", dpi=72)


def test_fonts_come_from_the_theme():
    fig, ax = pp.subplots()
    ax.set(title="x")
    canvas = fig._render()
    assert canvas.scene.font_faces()[0][0] == "Liberation Sans"
    fig, ax = pp.subplots(theme=pp.themes.default.replace(font_family=("No Such Font",)))
    with pytest.warns(UserWarning, match="No Such Font"):
        assert fig._render().scene.font_faces()[0][0] == "Liberation Sans"  # bundled fallback
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        pp.subplots(theme=pp.themes.default.replace(math_fontset="stix"))[0].to_bytes("png", dpi=50)


# -- themes hold every default --------------------------------------------------------

X = [1.0, 2.0, 3.0]
SPREAD = [1.0, 2.0, 3.0, 2.0, 9.0]


def everything(theme):
    """One of each mark whose width or marker size has a default, and which of
    them it uses."""
    _, ax = pp.subplots(theme=theme)
    _, solid = pp.subplots(theme=theme, projection="3d")
    _, polar = pp.subplots(theme=theme, projection="polar")
    grid = [[0.0, 1.0], [1.0, 3.0]]
    return [
        (ax.line(X, marker="o"), "linewidth", "markersize"),
        (ax.scatter(X, X), "size", "edgewidth"),
        (ax.errorbar(X, X, yerr=1), "linewidth", "markersize"),
        (ax.stem(X), "linewidth", "markersize"),
        (ax.bar(X, X), "edgewidth"),
        (ax.barh(X, X), "edgewidth"),
        (ax.hlines(X, 0, 1), "linewidth"),
        (ax.vlines(X, 0, 1), "linewidth"),
        (ax.eventplot([X]), "linewidth"),
        (ax.quiver(X, X, X, X), "linewidth"),
        (ax.arrow(0, 0, 1, 1), "linewidth"),
        (ax.boxplot([SPREAD]), "linewidth", "markersize"),
        (ax.violinplot([SPREAD]), "edgewidth"),
        (ax.polygon([(0, 0), (1, 1), (1, 0)]), "edgewidth"),
        (ax.contour(grid, levels=[0.5]), "linewidth"),
        (ax.streamplot([0, 1], [0, 1], grid, grid), "linewidth"),
        (ax.scalebar(x=1), "linewidth"),
        (polar.line(X, X, marker="o"), "linewidth", "markersize"),
        (polar.scatter(X, X), "size", "edgewidth"),
        (solid.line(X, X, X), "linewidth"),
        (solid.scatter(X, X, X), "size"),
        (solid.quiver(X, X, X, X, X, X), "linewidth"),
        (solid.wireframe([0, 1], [0, 1], grid), "linewidth"),
    ]


def test_every_mark_follows_the_line_width_and_marker_size():
    usual = everything(pp.themes.default)
    scaled = everything(pp.themes.default.replace(line_width=3.6, marker_size=10))
    for (a, *names), (b, *_) in zip(usual, scaled, strict=True):
        for name in names:
            k = 3.0 if name.endswith("width") else 2.0
            assert getattr(b, name) == pytest.approx(k * getattr(a, name)), (a, name)


def test_the_default_widths_are_round_numbers():
    used = {getattr(m, n) for m, *names in everything("default") for n in names}
    assert used <= {0.75, 0.8, 1.0, 1.2, 1.5, 4.0, 5.0}


def test_themes_choose_the_colormap_the_page_and_the_resolution():
    theme = pp.themes.default.replace(cmap="magma", figsize=(300, 100), dpi=72)
    fig, ax = pp.subplots(theme=theme)
    assert fig.size == (300.0, 100.0)
    assert decode_png(fig.to_bytes("png"))[:2] == (300, 100)
    magma = pp.colormaps.get("magma")
    image = ax.imshow([[1, 2], [3, 4]])
    assert image.cmap == ax.scatter(X, X, c=X).cmap == magma
    assert ax.contour([[1, 2], [3, 4]]).cmap == magma
    assert pp.subplots(theme=theme, figsize=(4, 3), units="in")[0].size == (288.0, 216.0)
    for wrong in ({"cmap": "nope"}, {"figsize": (3, 2)}, {"dpi": 0}):
        with pytest.raises(
            ValueError, match=next(iter(wrong)) if "cmap" not in wrong else "colormap"
        ):
            pp.themes.default.replace(**wrong)


@pytest.mark.parametrize("theme", ["default", "dark"])
def test_3d_panes_are_close_to_the_page(theme):
    fig, ax = pp.subplots(theme=theme, projection="3d")
    ax.line(X, X, X)
    page = fig.theme.background
    panes = [s.fill for s in shapes(fig) if s.fill and s.fill[3]]
    assert panes and all(abs(a - b) < 20 for p in panes for a, b in zip(p[:3], page, strict=False))


def luminance(c):
    linear = [
        v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (x / 255 for x in c)
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def test_palettes_are_visible_and_distinct():
    contrast = [1.05 / (luminance(c[:3]) + 0.05) for c in pp.themes.default.palette]
    assert min(contrast[:-1]) > 2 > contrast[-1]  # only yellow, the last, is faint on white
    # Lightness (CIE L*) of the grays: clearly apart, and none too light to see.
    grays = sorted(116 * luminance(c[:3]) ** (1 / 3) - 16 for c in pp.themes.grayscale.palette)
    assert min(b - a for a, b in itertools.pairwise(grays)) > 15 and grays[-1] < 70


def test_a_palette_can_be_named():
    theme = pp.themes.default.replace(palette="tab10")
    assert theme.palette == pp.colormaps.palette("tab10")
    with pytest.raises(ValueError, match="unknown palette 'red'"):
        pp.themes.default.replace(palette="red")


def test_a_theme_for_a_few_figures():
    before = pp.get_theme()
    with pp.theme_context("dark", line_width=3) as theme:
        inside = pp.figure().theme
        with pp.theme_context(line_width=5):
            assert (pp.get_theme().line_width, pp.get_theme().palette) == (5, theme.palette)
        assert pp.get_theme() is theme
    assert inside is theme and inside.line_width == 3
    assert pp.get_theme() is before
    with pytest.raises(KeyError), pp.theme_context("grayscale"):
        raise KeyError
    assert pp.get_theme() is before
    with pytest.raises(ValueError, match="unknown theme"), pp.theme_context("drak"):
        pass
