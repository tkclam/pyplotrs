"""Color names, colormaps, norms, palettes, and that they reach the ink."""

import inspect
import math
import zlib

import pytest

import pyplotrs as pp
from pyplotrs import colormaps, colors, norms
from pyplotrs.colors import to_hex, to_rgba, with_alpha

from .conftest import decode_png, pixel
from .drawn import RED, marks, shapes

X, Y = [0, 1, 2], [1, 3, 2]
GRID = [[0.0, 1.0], [2.0, 3.0]]

# -- names ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("spec", "want"),
    [
        ("Steel Blue", (70, 130, 180, 255)),
        ("grey", (128, 128, 128, 255)),
        ("g", (0, 128, 0, 255)),
        ("#1a2b3c", (26, 43, 60, 255)),
        ("#1a2b3c80", (26, 43, 60, 128)),
        ("#abc", (170, 187, 204, 255)),
        ((1.0, 0.0, 0.2, 0.5), (255, 0, 51, 128)),
        ([10, 20, 30], (10, 20, 30, 255)),
        ("0", (0, 0, 0, 255)),
        ("0.5", (128, 128, 128, 255)),
        (".25", (64, 64, 64, 255)),
        ("1.0", (255, 255, 255, 255)),
        ("tab:blue", (31, 119, 180, 255)),
        ("tab:grey", (127, 127, 127, 255)),
        (("red", 0.5), (255, 0, 0, 128)),
        (("#0000ff80", 0.5), (0, 0, 255, 64)),
        (((0, 255, 0), 1), (0, 255, 0, 255)),
    ],
)
def test_colors_resolve(spec, want):
    assert to_rgba(spec) == want
    assert to_rgba(to_hex(want)) == want


@pytest.mark.parametrize(
    ("spec", "error"),
    [
        ("no color", ValueError),
        ("#ggg", ValueError),
        ("#12345", ValueError),
        ("", ValueError),
        ("C1", ValueError),  # without a palette
        ((1, 2), ValueError),
        (None, TypeError),
        (5, TypeError),
    ],
)
def test_bad_colors_are_rejected(spec, error):
    with pytest.raises(error, match=r"color|palette"):
        to_rgba(spec)


def test_a_tuple_mixing_ints_and_fractions_is_a_fraction():
    assert to_rgba((1, 0.5, 0)) == to_rgba((1.0, 0.5, 0.0))
    assert to_rgba((0.2, 0.4, 0.8, 1)) == to_rgba((0.2, 0.4, 0.8, 1.0))


def test_alpha_multiplies():
    assert with_alpha((10, 20, 30, 128), 0.5) == (10, 20, 30, 64)
    assert with_alpha(RED, 1.0) == RED and with_alpha(RED, 0)[3] == 0


# -- colormaps ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["viridis", "RdBu", "cet_fire", "cmo_haline", "gnuplot", "twilight", "gray"]
)
def test_maps_from_every_source_reverse(name):
    cmap, back = colormaps.get(name), colormaps.get(f"{name}_r")
    assert len(cmap.table) == 768 and len(set(cmap.table)) > 20
    assert [back(i / 255) for i in range(256)] == [cmap(1 - i / 255) for i in range(256)]
    assert cmap.reversed() == back and back.reversed() == cmap


def test_map_categories_partition_the_names():
    everything = set(colormaps.names())
    assert len(everything) > 100
    kinds = ["sequential", "diverging", "cyclic", "perceptually_uniform", "miscellaneous"]
    assert all(0 < len(names) < len(everything) for names in map(colormaps.names, kinds))
    assert set().union(*map(colormaps.names, kinds)) == everything


def test_an_unknown_map_category_is_an_error():
    with pytest.raises(ValueError, match="category"):
        colormaps.names("pretty")


def test_known_table_entries():
    viridis = colormaps.get("viridis")
    assert (viridis(0.0), viridis(1.0)) == ((68, 1, 84, 255), (253, 231, 37, 255))
    assert viridis(-3) == viridis(0.0) and viridis(7) == viridis(1.0)
    assert viridis.lut(0.5)[:4] == bytes((68, 1, 84, 128))
    assert colormaps.get(viridis) is viridis and colormaps.get("viridis") is viridis


def test_custom_maps_blend_between_their_stops():
    stops = ["black", (255, 128, 0), "white"]
    cmap = pp.Colormap.from_colors(stops, positions=[0, 0.25, 1])
    assert [cmap(t)[:3] for t in (0, 0.25, 1)] == [
        (0, 0, 0),
        pytest.approx((255, 128, 0), abs=3),
        (255, 255, 255),
    ]
    middle = {
        space: pp.Colormap.from_colors(["k", "w"], space=space)(0.5)[0]
        for space in ("oklab", "srgb", "linear")
    }
    # Half the lightness is a darker gray than half the byte value.
    assert middle["oklab"] < 115 < 126 <= middle["srgb"] <= 129 < middle["linear"]
    for bad in (
        lambda: pp.Colormap.from_colors(["k"]),
        lambda: pp.Colormap.from_colors(["k", "w"], positions=[0]),
        lambda: pp.Colormap.from_colors(["k", "w"], space="cmyk"),
        lambda: pp.Colormap("short", b"123"),
    ):
        with pytest.raises(ValueError):
            bad()


def test_a_stop_needs_a_finite_position():
    with pytest.raises(ValueError, match="finite"):
        pp.Colormap.from_colors(["k", "w"], positions=[math.nan, 1])


# -- norms --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("norm", "at"),
    [
        (norms.Norm(10, 20), {10: 0, 15: 0.5, 20: 1, 5: 0, 30: 1}),
        (norms.LogNorm(1, 100), {1: 0, 10: 0.5, 100: 1, 0.1: 0, 0: math.nan, -3: math.nan}),
        (norms.TwoSlopeNorm(0, -1, 3), {-1: 0, -0.5: 0.25, 0: 0.5, 1.5: 0.75, 3: 1, 9: 1}),
        (norms.BoundaryNorm([0, 1, 10]), {0.5: 0.25, 1: 0.75, 9: 0.75, -4: 0.25}),
    ],
)
def test_norms_map_values_to_positions(norm, at):
    assert {v: norm(v) for v in at} == pytest.approx(at, nan_ok=True)
    bad = " object at 0x"
    assert bad not in repr(norm)


def test_missing_norm_limits_come_from_the_data():
    data = [math.nan, -2.0, 4.0, 40.0, math.inf]
    assert norms.Norm().autoscale(data).limits == (-2, 40)
    assert norms.Norm(vmax=10).autoscale(data).limits == (-2, 10)
    assert norms.LogNorm().autoscale(data).limits == (4, 40)
    assert norms.Norm().autoscale([]).limits == (0, 1)
    assert norms.LogNorm().autoscale([-1.0]).limits == (1, 10)
    assert norms.Norm().autoscale([5.0]).limits == (5, 6)
    assert norms.TwoSlopeNorm(0).autoscale([1.0, 3.0]).limits == (-3, 3)
    shared = norms.Norm()
    shared.autoscale(data)
    with pytest.raises(ValueError, match="autoscale"):  # the original is not changed
        shared.limits  # noqa: B018
    with pytest.raises(ValueError, match="increasing"):
        norms.BoundaryNorm([0, 0, 1])
    with pytest.raises(ValueError, match="unknown norm"):
        norms.get("cubic")


def test_a_custom_norm_colors_its_marks():
    class Root(norms.Norm):
        def __call__(self, v):
            return math.sqrt(super().__call__(v))

    fig, ax = pp.subplots()
    ax.scatter([0, 1, 2], [0, 1, 2], c=[0, 0.25, 1], cmap="gray", norm=Root(0, 1), size=8)
    fills = [s.fill[0] for s in marks(fig) if s.kind == "marker"]
    assert fills == pytest.approx([0, 128, 255], abs=1)


# -- palettes and themes ---------------------------------------------------------------------------------


def test_palettes():
    tab10 = colormaps.palette("tab10")
    assert len(tab10) == 10 and tab10[0] == (31, 119, 180, 255)
    assert {"okabe_ito", "Set2"} <= set(colormaps.palette_names())
    with pytest.raises(ValueError, match="unknown palette"):
        colormaps.palette("nope")
    _, ax = pp.subplots(theme=pp.themes.default.replace(palette=tab10))
    drawn = [ax.line(X, Y).color for _ in range(12)]
    assert drawn == [*tab10, *tab10[:2]]
    assert ax.scatter(X, Y, color="C13").color == tab10[3]


def test_the_cycle_advances_once_per_unnamed_color():
    _, ax = pp.subplots()
    p = ax.theme.palette
    assert ax.line(X, Y).color == p[0]
    ax.line(X, Y, color="r")
    ax.scatter(X, Y, c=Y)
    ax.axhline(1)
    assert ax.bar(X, Y).color == p[1]


def test_the_theme_sets_the_default_sizes():
    fig, ax = pp.subplots(theme=pp.themes.default.replace(line_width=3.5, marker_size=11))
    assert ax.line(X, Y).linewidth == 3.5 and ax.scatter(X, Y).size == 11
    fig, ax = pp.subplots(theme=pp.themes.default.replace(line_width=3.5))
    ax.line(X, Y, color="r")
    ax.step(X, Y, color="r")
    assert {s.width for s in marks(fig) if s.stroke == RED} == {3.5}


@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: ax.errorbar(X, Y, yerr=1, color="r"),
        lambda ax: ax.stem(X, Y, color="r"),
        lambda ax: ax.hlines([1], 0, 1, color="r"),
        lambda ax: ax.quiver([0], [0], [1], [1], color="r"),
    ],
    ids=["errorbar", "stem", "hlines", "quiver"],
)
def test_the_theme_sets_every_line_width(draw):
    def width(k):
        theme = pp.themes.default
        fig, ax = pp.subplots(theme=theme.replace(line_width=k * theme.line_width))
        draw(ax)
        return max(s.width for s in marks(fig) if s.stroke == RED)

    assert width(3) > 2 * width(1)


# -- alpha ----------------------------------------------------------------------------------------------

ALPHA = {
    "line": lambda ax, **kw: ax.line(X, Y, color="r", **kw),
    "line c": lambda ax, **kw: ax.line(X, Y, c=Y, cmap="_red", **kw),
    "scatter": lambda ax, **kw: ax.scatter(X, Y, color="r", **kw),
    "scatter c": lambda ax, **kw: ax.scatter(X, Y, c=Y, cmap="_red", **kw),
    "stairs": lambda ax, **kw: ax.stairs([1, 2], fill=True, color="r", **kw),
    "bar": lambda ax, **kw: ax.bar(X, Y, color="r", **kw),
    "grouped_bar": lambda ax, **kw: ax.grouped_bar(X, [Y], color="r", **kw),
    "bar list": lambda ax, **kw: ax.bar(X, Y, color=["r"] * 3, **kw),
    "barh": lambda ax, **kw: ax.barh(X, Y, color="r", **kw),
    "hist": lambda ax, **kw: ax.hist(Y, 2, color="r", **kw),
    "fill_between": lambda ax, **kw: ax.fill_between(X, Y, color="r", **kw),
    "fill_betweenx": lambda ax, **kw: ax.fill_betweenx(X, Y, color="r", **kw),
    "stackplot": lambda ax, **kw: ax.stackplot(X, Y, color=["r"], **kw),
    "violinplot": lambda ax, **kw: ax.violinplot([Y], color="r", **kw),
    "swarmplot": lambda ax, **kw: ax.swarmplot([Y], color="r", **kw),
    "swarmplot list": lambda ax, **kw: ax.swarmplot([Y], color=["r"], **kw),
    "axhspan": lambda ax, **kw: ax.axhspan(1, 2, color="r", **kw),
    "axvspan": lambda ax, **kw: ax.axvspan(1, 2, color="r", **kw),
    "polygon": lambda ax, **kw: ax.polygon([(0, 0), (1, 0), (0, 1)], color="r", **kw),
    "contourf": lambda ax, **kw: ax.contourf(GRID, cmap="_red", **kw),
    "pcolormesh": lambda ax, **kw: ax.pcolormesh(GRID, cmap="_red", **kw),
    "imshow": lambda ax, **kw: ax.imshow(GRID, cmap="_red", **kw),
    "hist2d": lambda ax, **kw: ax.hist2d(X, Y, bins=2, cmap="_red", **kw),
    "hexbin": lambda ax, **kw: ax.hexbin(X, Y, gridsize=3, cmap="_red", **kw),
    "contour": lambda ax, **kw: ax.contour(GRID, color="r", **kw),
    "errorbar": lambda ax, **kw: ax.errorbar(X, Y, yerr=1, color="r", **kw),
    "stem": lambda ax, **kw: ax.stem(X, Y, color="r", **kw),
    "pie": lambda ax, **kw: ax.pie([1, 2], color=["r", "r"], **kw),
    "boxplot": lambda ax, **kw: ax.boxplot([Y], color="r", **kw),
    "quiver": lambda ax, **kw: ax.quiver([0], [0], [1], [1], color="r", **kw),
    "streamplot": lambda ax, **kw: ax.streamplot([0, 1], [0, 1], GRID, GRID, color="r", **kw),
    "hlines": lambda ax, **kw: ax.hlines([1], 0, 1, color="r", **kw),
    "vlines": lambda ax, **kw: ax.vlines([1], 0, 1, color="r", **kw),
    "eventplot": lambda ax, **kw: ax.eventplot([1.0, 2.0], color="r", **kw),
    "axhline": lambda ax, **kw: ax.axhline(1, color="r", **kw),
    "axvline": lambda ax, **kw: ax.axvline(1, color="r", **kw),
    "axline": lambda ax, **kw: ax.axline((0, 0), (1, 1), color="r", **kw),
    "arrow": lambda ax, **kw: ax.arrow(0, 0, 1, 1, color="r", **kw),
}


@pytest.fixture
def all_red(monkeypatch):
    """A colormap named ``_red`` that has no other color."""
    cmap, find = pp.Colormap.from_colors(["r", "r"]), colormaps.get
    monkeypatch.setattr(colormaps, "get", lambda c: cmap if c == "_red" else find(c))


def takes(option):
    """The plotting methods that accept ``option``."""
    return {
        n
        for n, m in inspect.getmembers(pp.Axes, inspect.isfunction)
        if not n.startswith("_") and option in inspect.signature(m).parameters
    }


@pytest.mark.parametrize("name", ALPHA)
def test_alpha_reaches_the_ink(name, all_red):
    assert takes("alpha") - {"text", "annotate"} == {k.split()[0] for k in ALPHA}

    def alphas(alpha):
        fig, ax = pp.subplots()
        ALPHA[name](ax, alpha=alpha)
        seen = {c[3] for s in marks(fig) for c in (s.fill, s.stroke) if c and c[:3] == RED[:3]}
        for s in shapes(fig):
            if s.kind == "image":
                w, h, rows = decode_png(s.png)
                assert pixel(rows, w // 2, h // 2)[:3] == RED[:3]
                seen.add(pixel(rows, w // 2, h // 2)[3])
        return seen

    assert min(alphas(0.4)) == (26 if name == "boxplot" else 102)  # a box is a light tint
    assert max(alphas(0.4)) == 102 or name in ("violinplot", "stairs", "fill_between")
    assert 255 in alphas(1.0)


def test_alpha_multiplies_a_translucent_color():
    fig, ax = pp.subplots()
    ax.bar(X, Y, color=(255, 0, 0, 100), alpha=0.5)
    assert {s.fill for s in marks(fig) if s.fill} == {(255, 0, 0, 50)}


# -- strokes ----------------------------------------------------------------------------------------------

STROKED = {
    "line": lambda ax, **kw: ax.line(X, Y, color="r", **kw),
    "line c": lambda ax, **kw: ax.line(X, Y, c=Y, cmap="_red", simplify=False, **kw),
    "stairs": lambda ax, **kw: ax.stairs([1, 2], color="r", **kw),
    "stem": lambda ax, **kw: ax.stem(X, Y, color="r", **kw),
    "errorbar": lambda ax, **kw: ax.errorbar(X, Y, yerr=1, color="r", **kw),
    "contour": lambda ax, **kw: ax.contour(GRID, color="r", **kw),
    "quiver": lambda ax, **kw: ax.quiver([0], [0], [1], [1], color="r", **kw),
    "streamplot": lambda ax, **kw: ax.streamplot([0, 1], [0, 1], GRID, GRID, color="r", **kw),
    "hlines": lambda ax, **kw: ax.hlines([1], 0, 1, color="r", **kw),
    "vlines": lambda ax, **kw: ax.vlines([1], 0, 1, color="r", **kw),
    "eventplot": lambda ax, **kw: ax.eventplot([1.0, 2.0], color="r", **kw),
    "axhline": lambda ax, **kw: ax.axhline(1, color="r", **kw),
    "axvline": lambda ax, **kw: ax.axvline(1, color="r", **kw),
    "axline": lambda ax, **kw: ax.axline((0, 0), (1, 1), color="r", **kw),
    "arrow": lambda ax, **kw: ax.arrow(0, 0, 1, 1, color="r", **kw),
    "scalebar": lambda ax, **kw: ax.scalebar(x=0.5, color="r", **kw),
    "bracket": lambda ax, **kw: ax.bracket(0, 1, "", color="r", **kw),
}


@pytest.mark.parametrize("name", STROKED)
def test_width_and_dashes_reach_the_ink(name, all_red):
    assert takes("linewidth") - {"boxplot"} == {k.split()[0] for k in STROKED}
    fig, ax = pp.subplots()
    dashed = name.split()[0] in takes("linestyle")
    STROKED[name](ax, linewidth=3, **({"linestyle": "--"} if dashed else {}))
    strokes = [s for s in shapes(fig) if s.stroke == RED and len(s.points) > 1]
    assert strokes and all(s.width == 3 for s in strokes)
    # The dashes of a line of many colors are cut before it is drawn.
    assert any(s.dash or (name == "line c" and len(s.runs) > 2) for s in strokes) == dashed


@pytest.mark.parametrize("name", ["bar", "barh", "polygon", "scatter", "swarmplot"])
def test_the_edge_width_reaches_the_ink(name):
    marked = {"bar", "barh", "polygon", "scatter", "swarmplot"}
    assert takes("edgewidth") - {"grouped_bar"} == marked
    fig, ax = pp.subplots()
    points = {"polygon": ([(0, 0), (1, 0), (0, 1)],), "swarmplot": ([Y],)}.get(name, (X, Y))
    getattr(ax, name)(*points, edgecolor="r", edgewidth=3)
    strokes = [s for s in marks(fig) if s.stroke == RED]
    assert strokes and all(s.width == 3 for s in strokes)


def test_the_css_color_table():
    """The checksum of the 148 CSS names as compared with matplotlib's table."""
    css = sorted((k, v) for k, v in colors.CSS_COLORS.items() if len(k) > 1)
    assert (len(css), zlib.crc32(repr(css).encode())) == (148, 1006963815)


def test_a_diverging_norm_is_centered_on_zero_unless_told():
    norm = norms.TwoSlopeNorm(vmin=-1, vmax=4)
    assert [norm(v) for v in (-1, -0.5, 0, 2, 4)] == [0, 0.25, 0.5, 0.75, 1]


# -- a color with an opacity, and lists of two ---------------------------------------------------


def test_a_color_with_an_opacity_is_one_color():
    def fills(color, **options):
        fig, ax = pp.subplots()
        ax.bar([1, 2], [1, 2], color=color, **options)
        return [s.fill for s in marks(fig) if s.kind != "marker"]

    assert fills(("red", 0.5)) == [(255, 0, 0, 128)] * 2
    assert fills(((0.0, 0.0, 1.0), 0.5), alpha=0.5) == [(0, 0, 255, 64)] * 2
    assert fills(["0.2", "0.8"]) == [(51, 51, 51, 255), (204, 204, 204, 255)]
    assert fills([("red", 0.5), "blue"]) == [(255, 0, 0, 128), (0, 0, 255, 255)]


@pytest.mark.parametrize(
    ("color", "message"),
    [
        ("1.5", "a level of gray runs from '0' to '1'"),
        ("255", "a level of gray runs from '0' to '1'"),
        ("tab:bleu", "unknown color 'tab:bleu'"),
        (("red", 2), "the opacity of a color runs from 0 to 1"),
        ((0.5, 0.5), "needs 3 or 4 components"),
    ],
)
def test_colors_that_are_not(color, message):
    with pytest.raises(ValueError, match=message):
        to_rgba(color)
