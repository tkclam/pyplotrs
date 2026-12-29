"""Histograms, images, meshes, contours, streamlines and norms show the data."""

import itertools
import math

import pytest

import pyplotrs as pp
from pyplotrs import _core, _data, colormaps
from pyplotrs.norms import BoundaryNorm, LogNorm, Norm, TwoSlopeNorm

from .conftest import decode_png
from .drawn import box, data, frame, marks, page, shapes

np = pytest.importorskip("numpy")

RED = (255, 0, 0, 255)
WHITE = (255, 255, 255, 255)
UNEVEN = [1, 1.5, 3, 4, 9, 20, 100]
ROWS = [0.5, 1, 2, 6, 10]


class Pixels:
    """A rendered figure, read by data coordinates."""

    def __init__(self, fig, dpi=100):
        self.scale = dpi / 72
        self.w, self.h, self.rows = decode_png(fig.to_bytes("png", dpi=dpi))

    def at(self, x, y):
        """The color at the page point ``(x, y)``."""
        i = int(x * self.scale) * 4
        return tuple(self.rows[int(y * self.scale)][i : i + 4])

    def show(self, ax, x, y):
        return self.at(*page(ax, x, y))


def shown(values, cmap="viridis", norm=None):
    """The color each of ``values`` should have."""
    cm = colormaps.get(cmap)
    nrm = (norm or Norm()).autoscale(_data.f64(np.ravel(values)))
    return [cm(nrm(float(v))) if np.isfinite(v) else WHITE for v in np.ravel(values)]


def middles(edges, log=False):
    return [math.sqrt(a * b) if log else (a + b) / 2 for a, b in itertools.pairwise(edges)]


# -- histograms --------------------------------------------------------------------

RNG = np.random.default_rng(3)
SAMPLES = {
    "tenths": np.round(RNG.uniform(0, 6, 5000), 1),
    "hundredths": np.round(RNG.normal(size=5000), 2),
    "integers": RNG.integers(0, 50, 5000),
    "thirds": RNG.integers(-30, 30, 5000) / 3,
    "one value": np.full(7, 2.5),
    "far off": 1e9 + RNG.integers(0, 9, 500) / 10,
}


@pytest.mark.parametrize("name", SAMPLES)
@pytest.mark.parametrize(
    ("bins", "span"),
    [(10, None), (60, None), (33, (0.1, 4.7)), (7, (-1, 1)), ([0, 0.1, 0.3, 0.7, 2.5, 6], None)],
)
def test_histogram_matches_numpy(name, bins, span):
    values = SAMPLES[name]
    for density in (False, True):
        if density and not np.histogram(values, bins, span)[0].any():
            continue  # NumPy divides by zero
        counts, edges = np.histogram(values, bins, span, density=density)
        arg = bins if isinstance(bins, int) else _data.f64(bins)
        got_edges, got = _core.histogram(_data.f64(values), arg, span, density)
        assert got_edges == edges.tolist()
        assert got == pytest.approx(counts.tolist(), rel=1e-12)


@pytest.mark.parametrize("name", SAMPLES)
@pytest.mark.parametrize("span", [None, (0.1, 4.7)])
def test_weights_and_automatic_bins_match_numpy(name, span):
    values = SAMPLES[name]
    weights = RNG.uniform(-1, 3, len(values))
    counts, edges = np.histogram(values, 9, span, weights=weights)
    got_edges, got = _core.histogram(_data.f64(values), 9, span, False, _data.f64(weights))
    assert got_edges == edges.tolist()
    assert got == pytest.approx(counts.tolist(), abs=1e-9)
    if name != "one value":  # these are not whole numbers, but our bins cannot know it
        want = len(np.histogram_bin_edges(values, "auto", span)) - 1
        assert _core.auto_bins(_data.f64(values), span) == want


def test_automatic_bins_have_limits():
    few = {"nothing": [], "missing": [math.nan], "one": [3.0], "the same": [2.5] * 9}
    assert {_core.auto_bins(_data.f64(v)) for v in few.values()} == {1}
    # Far outliers would ask for millions of bins.
    assert _core.auto_bins(_data.f64([*np.linspace(0, 1, 999), 1e9])) == 1000
    # Whole numbers have no empty bins between them.
    _, ax = pp.subplots()
    bars = ax.hist(np.repeat(np.arange(8.0), 400), bins="auto")
    assert len(bars.y1) == 7 and min(bars.y1) > 0


def test_a_value_counts_as_much_as_its_weight():
    _, ax = pp.subplots()
    bars = ax.hist([1, 1, 2, 3], bins=[0, 1.5, 4], weights=[2, 0.5, math.nan, 4])
    assert list(bars.y1) == [2.5, 4]
    share = ax.hist([1, 1, 3], bins=2, weights=[1, 1, 2], density=True)
    assert list(share.y1) == [0.5, 0.5]
    with pytest.raises(ValueError, match="equal length"):
        ax.hist([1, 2, 3], weights=[1, 2])
    with pytest.raises(ValueError, match="bins must be 'auto'"):
        ax.hist([1, 2, 3], bins="fd")


@pytest.mark.parametrize("bins", [7, (12, 30), [[0, 0.1, 0.3, 2], [1, 2.5, 4, 6]]])
def test_hist2d_matches_numpy(bins):
    x, y = SAMPLES["tenths"], SAMPLES["tenths"][::-1]
    want, xe, ye = np.histogram2d(x, y, bins)
    _, ax = pp.subplots()
    mesh = ax.hist2d(x, y, bins=bins)
    assert (list(mesh.xs), list(mesh.ys)) == (xe.tolist(), ye.tolist())
    assert list(mesh.values) == want.T.ravel().tolist()


@pytest.mark.parametrize("bins", [40, [0, 0.1, 0.3, 0.7, 2.5, 6]])
def test_hist_draws_its_counts_as_one_shape(bins):
    fig, ax = pp.subplots()
    ax.hist(SAMPLES["tenths"], bins=bins, color=RED)
    (bars,) = [s for s in marks(fig) if s.fill == RED]
    counts, edges = np.histogram(SAMPLES["tenths"], bins)
    drawn = []
    for run in bars.runs:
        (x0, y0), (x1, y1) = (data(ax, f(run)) for f in (min, max))
        drawn.append((min(x0, x1), max(x0, x1), max(y0, y1)))
    want = [t for t in zip(edges, edges[1:], counts, strict=False) if t[2]]
    assert len(drawn) == len(want)
    for got, bar in zip(drawn, want, strict=True):
        assert got == pytest.approx(bar, abs=counts.max() * 1e-3)


@pytest.mark.parametrize("alpha", [1.0, 0.5])
def test_narrow_bars_keep_their_color(alpha):
    fig, ax = pp.subplots()
    ax.hist(np.arange(4000) % 400, bins=400, color="r", alpha=alpha)
    ax.set(xlim=(0, 400), ylim=(0, 10))
    px = Pixels(fig)
    fade = round(255 * (1 - alpha))
    for x in np.linspace(5, 390, 97):
        assert px.show(ax, x, 5) == pytest.approx((255, fade, fade, 255), abs=1)


def test_filled_stairs_have_no_seams():
    fig, ax = pp.subplots()
    ax.stairs([5] * 50, list(range(51)), fill=True, color="r", alpha=0.5)
    px = Pixels(fig)
    x0, x1 = page(ax, 1, 0)[0], page(ax, 49, 0)[0]
    y = page(ax, 0, 2)[1]
    assert {px.at(x, y) for x in np.arange(x0, x1, 0.5)} == {px.show(ax, 2, 3)}


@pytest.mark.parametrize("bins", [0, -3, 2.5, 10**13, [1], [0, float("nan"), 2]])
def test_impossible_bins_are_refused(bins):
    _, ax = pp.subplots()
    with pytest.raises((TypeError, ValueError), match="bin"):
        ax.hist([1, 2, 3], bins=bins)
    with pytest.raises((TypeError, ValueError), match="bin"):
        ax.hist2d([1, 2, 3], [1, 2, 3], bins=bins)


def test_empty_histograms_draw():
    for values in ([], [float("nan")]):
        fig, (a, b) = pp.subplots(1, 2)
        a.hist(values)
        b.hist2d(values, values)
        fig.to_bytes("png", dpi=40)


# -- hexbin ------------------------------------------------------------------------


def test_hexagons_tile_the_plane_and_hold_the_nearest_points():
    x, y = RNG.normal(size=800), RNG.normal(size=800)
    x[0] = np.nan
    fig, ax = pp.subplots()
    ax.hexbin(x, y, gridsize=12, mincount=0)
    cells, sx, sy = _core.hexbin(_data.f64(x), _data.f64(y), 12, 0)
    at, counts = np.array([c[:2] for c in cells]), np.array([c[2] for c in cells])
    p = np.column_stack([x, y])[1:]
    far = ((p[:, None, :] - at) / (sx, sy)) ** 2 * (1, 3)
    nearest = far.sum(-1).argmin(-1)
    assert np.bincount(nearest, minlength=len(cells)).tolist() == counts.tolist()
    tiles = [s for s in marks(fig) if s.fill]
    runs = [run for s in tiles for run in s.runs]
    assert len(runs) == len(cells)
    # Regular in units of the grid, and exactly large enough to meet.
    (x0, y0), (x1, y1) = np.min(runs[0], 0), np.max(runs[0], 0)
    (ax0, ay0), (ax1, ay1) = data(ax, (x0, y1)), data(ax, (x1, y0))
    assert ax1 - ax0 == pytest.approx(sx, rel=1e-2)
    assert ay1 - ay0 == pytest.approx(sy * 2 / 3, rel=1e-2)


def test_hexbin_leaves_out_bins_below_mincount():
    _, ax = pp.subplots()
    tiles = ax.hexbin([0, 0, 0, 1, 5], [0, 0, 0, 1, 5], gridsize=5, mincount=2)
    assert list(tiles.values) == [3]


# -- images and meshes ---------------------------------------------------------------


def grid(rows=4, columns=6):
    z = np.arange(rows * columns, dtype=float).reshape(rows, columns)
    z = (z * 7) % (rows * columns)
    z[1, 2] = np.nan
    return z


def assert_cells(fig, ax, z, xs, ys, colors):
    """Each cell shows its color at the center ``(xs[j], ys[i])``."""
    px = Pixels(fig)
    left, top, right, bottom = frame(ax)
    seen = 0
    for (i, y), (j, x) in itertools.product(enumerate(ys), enumerate(xs)):
        p = page(ax, x, y)
        if left + 1 < p[0] < right - 1 and top + 1 < p[1] < bottom - 1:
            assert px.at(*p) == pytest.approx(colors[i * z.shape[1] + j], abs=1), (i, j)
            seen += 1
    return seen


@pytest.mark.parametrize("scales", list(itertools.product(["linear", "log", "symlog"], repeat=2)))
@pytest.mark.parametrize("even", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_mesh_cells_lie_between_their_edges(scales, even, reverse):
    xe, ye = ([1, 21, 41, 61, 81, 101, 121], [1, 4, 7, 10, 13]) if even else (UNEVEN, ROWS)
    z = grid()
    fig, ax = pp.subplots()
    ax.pcolormesh(xe, ye, z)
    ax.set(xscale=scales[0], yscale=scales[1])  # after the call: decided when drawing
    if reverse:
        ax.set(xlim=(xe[-1], xe[0]), ylim=(ye[-1], ye[0]))
    xs, ys = (middles(e, s == "log") for e, s in zip((xe, ye), scales, strict=True))
    assert assert_cells(fig, ax, z, xs, ys, shown(z)) >= 20


def test_mesh_edges_in_a_vector_file():
    """The image embedded in SVG and PDF changes color at the cell edges."""
    fig, ax = pp.subplots()
    ax.pcolormesh(UNEVEN, [0, 1], [[0, 1, 0, 1, 0, 1]], cmap="gray")
    ax.set(xscale="log")
    (image,) = [s for s in marks(fig) if s.kind == "image"]
    w, _, rows = decode_png(image.png)
    left, _, right, _ = image.bounds
    tone = [rows[0][i * 4] for i in range(w)]
    jumps = [i for i in range(1, w) if (tone[i] > 127) != (tone[i - 1] > 127)]
    want = [page(ax, x, 0)[0] for x in UNEVEN[1:-1]]
    assert [left + (right - left) * i / w for i in jumps] == pytest.approx(want, abs=0.25)


def test_a_mesh_may_reach_outside_the_domain():
    z = np.array([[0.0, 1, 2, 3]])
    fig, ax = pp.subplots()
    ax.pcolormesh([-5, 0, 1, 10, 100], [-0.5, 0.5], z)
    ax.set(xscale="log", yscale="log", xlim=(0.1, 100), ylim=(0.01, 1))
    px = Pixels(fig)
    want = shown(z)
    for x, color in ((0.15, want[1]), (0.8, want[1]), (3, want[2]), (30, want[3])):
        for y in (0.015, 0.4):
            assert px.show(ax, x, y) == color
        assert px.show(ax, x, 0.8) == WHITE


def test_zooming_in_shows_the_cells_there():
    z = grid()
    fig, ax = pp.subplots()
    ax.pcolormesh(UNEVEN, ROWS, z)
    ax.set(xlim=(3.999, 4.001), ylim=(1.5, 3))
    px, want = Pixels(fig), shown(z)
    for (x, j), (y, i) in itertools.product([(3.9995, 2), (4.0005, 3)], [(1.8, 1), (2.5, 2)]):
        assert px.show(ax, x, y) == want[i * 6 + j]


def test_centers_sit_in_the_middle_of_their_cells():
    z = grid(3, 5)
    for scale, xs in (("linear", [0, 1, 2, 3, 4]), ("log", [1, 10, 100, 1e3, 1e4])):
        fig, ax = pp.subplots()
        ax.pcolormesh(xs, [3, 2, 1], z)
        ax.set(xscale=scale)
        assert assert_cells(fig, ax, z, xs, [3, 2, 1], shown(z)) == 15
        x0, x1 = ax.get_xlim()
        half = 0.5 if scale == "linear" else 10**0.5
        assert (x0, x1) == pytest.approx(
            (xs[0] - half, xs[-1] + half) if scale == "linear" else (1 / half, 1e4 * half)
        )


@pytest.mark.parametrize("corners", [True, False])
def test_curvilinear_mesh(corners):
    """A quarter ring: each cell is found at its own radius and angle."""
    r, a = np.linspace(1, 2, 6), np.linspace(0, np.pi / 2, 9)
    rc, ac = np.array(middles(r)), np.array(middles(a))
    rr, aa = np.meshgrid(r, a) if corners else np.meshgrid(rc, ac)
    z = RNG.permutation(40).reshape(8, 5).astype(float)
    z[3, 1] = np.nan
    fig, ax = pp.subplots()
    ax.pcolormesh(rr * np.cos(aa), rr * np.sin(aa), z)
    px, want = Pixels(fig), shown(z)
    for (i, t), (j, s) in itertools.product(enumerate(ac), enumerate(rc)):
        assert px.show(ax, s * math.cos(t), s * math.sin(t)) == want[i * 5 + j]
    assert px.show(ax, 0.5, 0.5) == WHITE


def test_a_meshgrid_is_the_plain_grid_it_repeats():
    xx, yy = np.meshgrid([0, 1, 3], [0, 2, 3, 7])
    _, ax = pp.subplots()
    mesh = ax.pcolormesh(xx, yy, np.ones((3, 2)))
    assert not mesh.curvilinear
    assert (list(mesh.xs), list(mesh.ys)) == ([0, 1, 3], [0, 2, 3, 7])


def test_mesh_lines_run_along_the_edges():
    fig, ax = pp.subplots()
    ax.pcolormesh(UNEVEN, ROWS, grid(), edgecolor="r")
    (lines,) = [s for s in marks(fig) if s.stroke == RED]
    ends = [(data(ax, a), data(ax, b)) for a, b in lines.runs]
    upright = [a[0] for a, b in ends if abs(a[0] - b[0]) < 1e-6]
    level = [a[1] for a, b in ends if abs(a[1] - b[1]) < 1e-6]
    assert sorted(upright) == pytest.approx(UNEVEN, abs=0.02)
    assert sorted(level) == pytest.approx(ROWS, abs=0.02)


@pytest.mark.parametrize("origin", ["upper", "lower"])
@pytest.mark.parametrize(
    ("extent", "scale"),
    [(None, "linear")]  # the default extent starts below zero
    + [(e, s) for e in ((1, 100, 1, 20), (100, 1, 20, 1)) for s in ("linear", "log")],
)
@pytest.mark.parametrize("rgb", [False, True])
def test_image_pixels_lie_in_the_extent(origin, extent, scale, rgb):
    z = grid()
    want = shown(z)
    image = np.array(want, dtype=np.uint8).reshape(4, 6, 4) if rgb else z
    fig, ax = pp.subplots()
    ax.imshow(image, extent=extent, origin=origin, aspect="auto")
    ax.set(xscale=scale, yscale=scale)
    x0, x1, y0, y1 = extent or (-0.5, 5.5, *((3.5, -0.5) if origin == "upper" else (-0.5, 3.5)))
    top, bottom = (y1, y0) if origin == "upper" else (y0, y1)
    xs, ys = middles(np.linspace(x0, x1, 7)), middles(np.linspace(top, bottom, 5))
    assert assert_cells(fig, ax, z, xs, ys, want) >= 20


def test_rgb_images_take_alpha_booleans_and_gaps():
    def first(z, **kw):
        fig, ax = pp.subplots(figsize=(60, 60))
        ax.imshow(z, **kw)
        return Pixels(fig).show(ax, 0, 0)

    black = np.zeros((2, 2, 3), dtype=np.uint8)
    for z in (black, black.tolist()):
        assert first(z, alpha=0.3) == pytest.approx((178, 178, 178, 255), abs=1)
    for z in (np.ones((2, 2, 3), dtype=bool), [[[True, True, True]] * 2] * 2):
        assert first(z) == WHITE
    half = [[[0.5, 0, 1]] * 2] * 2
    assert first(half) == first(np.array(half)) == (128, 0, 255, 255)
    # A float anywhere makes the image one of floats.
    assert first([[[1, 0, 0], [0.5, 0, 0]]] * 2) == RED
    gap = [[[math.nan, 0, 0]] * 2] * 2
    assert first(gap) == first(np.array(gap)) == WHITE
    masked = np.ma.masked_equal(np.full((2, 2, 3), 200), 7)
    assert first(masked) == (200, 200, 200, 255)
    for z in (np.full((2, 2, 3), 300), [[[-1, 0, 0]] * 2] * 2):
        with pytest.raises(ValueError, match="0 to 255"):
            first(z)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (([1, 2], [1, 2, 3], np.ones((3, 4))), "x must have 4 values"),
        (([1, 2, 2, 3], [1, 2, 3], np.ones((3, 4))), "strictly increasing"),
        (([1, 2, math.nan, 3], [1, 2, 3], np.ones((3, 4))), "finite"),
        ((np.ones((3, 4)), [1, 2, 3], np.ones((3, 4))), "both 1D or both 2D"),
        ((RNG.random((5, 5)), RNG.random((5, 5)), np.ones((3, 4))), "must match the 3x4"),
    ],
)
def test_coordinates_that_do_not_fit_are_refused(args, message):
    _, ax = pp.subplots()
    for mark in (ax.pcolormesh, ax.contour, ax.contourf):
        with pytest.raises(ValueError, match=message):
            mark(*args)


def test_contours_refuse_cell_edges_and_single_rows():
    _, ax = pp.subplots()
    for mark in (ax.contour, ax.contourf):
        with pytest.raises(ValueError, match="x must have 4 values"):
            mark(range(5), range(4), np.ones((3, 4)))
        with pytest.raises(ValueError, match="at least 2x2"):
            mark([[1, 2, 3]])


# -- contours ------------------------------------------------------------------------

LEVELS = [0, 25, 50, 75, 100]


@pytest.mark.parametrize("scale", ["linear", "log"])
@pytest.mark.parametrize("reverse", [False, True])
def test_bands_end_where_the_data_reach_their_levels(scale, reverse):
    """``z = x`` on uneven columns: each band spans the x of its two levels."""
    xs = [1, 2, 5, 11, 40, 43, 100]
    fig, ax = pp.subplots()
    ax.contourf(xs, [1, 2, 9], [xs] * 3, levels=LEVELS)
    ax.contour(xs, [1, 2, 9], [xs] * 3, levels=LEVELS, color="r")
    ax.set(xscale=scale, xlim=(100, 1) if reverse else (1, 100))
    lines = [data(ax, p)[0] for s in marks(fig) if s.stroke == RED for p in s.points]
    assert {round(x, 1) for x in lines} == {25, 50, 75, 100}
    assert not [s for s in shapes(fig) if s.kind == "image"]
    fig, ax2 = pp.subplots()
    ax2.contourf(xs, [1, 2, 9], [xs] * 3, levels=LEVELS)
    ax2.set(xscale=scale, xlim=(100, 1) if reverse else (1, 100))
    px = Pixels(fig)
    want = [colormaps.get("viridis")((k + 0.5) / 4) for k in range(4)]
    for x in (1.3, 12, 24, 26, 49, 51, 74, 76, 98):
        for y in (1.2, 5, 8.5):
            assert px.show(ax2, x, y) == want[int(x // 25)]


def test_bands_agree_with_the_contour_lines_everywhere():
    """On rough data with a hole, a point takes the color of the band holding
    the value that a line of any level, traced there, puts it at."""
    z = np.round(RNG.normal(size=(9, 11)), 1)
    z[4, 5] = np.nan
    levels = [-3, -1, -0.5, 0, 0.3, 1, 3.5]
    fig, ax = pp.subplots()
    ax.contourf(z, levels=levels)
    px = Pixels(fig)
    want = [colormaps.get("viridis")((k + 0.5) / 6) for k in range(6)]
    # Along the grid lines the value is known: linear between the grid points.
    for i, j, t in itertools.product(range(1, 8), range(10), (0.2, 0.5, 0.8)):
        v = z[i, j] * (1 - t) + z[i, j + 1] * t
        around = z[max(i - 1, 0) : i + 2, j : j + 2]
        slope = abs(z[i, j + 1] - z[i, j]) / (page(ax, 1, 0)[0] - page(ax, 0, 0)[0])
        if np.isnan(around).any() or min(abs(v - lv) for lv in levels) < max(slope, 0.05) * 2:
            continue
        got = px.show(ax, j + t, i)
        band = next(k for k in range(6) if levels[k] <= v < levels[k + 1])
        assert got == want[band], (i, j, t)
    assert px.show(ax, 5, 4) == WHITE


@pytest.mark.parametrize("alpha", [1.0, 0.4])
def test_bands_meet_without_a_seam(alpha):
    fig, ax = pp.subplots()
    x = np.linspace(0, 1, 30)
    z = np.add.outer(x, x)
    ax.contourf(z, levels=np.linspace(0, 2, 21), cmap="gray", alpha=alpha)
    px = Pixels(fig)
    left, top, right, bottom = (round(v) for v in frame(ax))
    y = (top + bottom) / 2
    tones = [px.at(x, y)[0] for x in np.arange(left + 2, right - 2, 0.5)]
    # Gray only ever rises from left to right; a seam would be a notch.
    assert tones == sorted(tones)
    assert len(set(tones)) >= 10


def test_the_extremes_belong_to_the_outer_bands():
    fig, ax = pp.subplots()
    ax.contourf([[0, 0, 1], [0, 0, 1], [1, 1, 1]], levels=[0, 0.5, 1])
    px = Pixels(fig)
    low, high = (colormaps.get("viridis")(t) for t in (0.25, 0.75))
    assert px.show(ax, 0.4, 0.4) == low
    assert px.show(ax, 1.98, 1.98) == high
    fig, ax = pp.subplots()
    ax.contourf(np.full((3, 3), 5.0))
    assert Pixels(fig).show(ax, 1, 1) != WHITE


def test_curvilinear_contours():
    r, a = np.meshgrid(np.linspace(1, 2, 15), np.linspace(0, np.pi / 2, 40))
    x, y = r * np.cos(a), r * np.sin(a)
    fig, ax = pp.subplots()
    ax.contourf(x, y, r, levels=[1, 1.5, 2])
    ax.contour(x, y, r, levels=[1.5], color="r")
    radii = [math.hypot(*data(ax, p)) for s in marks(fig) if s.stroke == RED for p in s.points]
    assert len(radii) == 40
    assert radii == pytest.approx([1.5] * 40, abs=0.01)
    px = Pixels(fig)
    low, high = (colormaps.get("viridis")(t) for t in (0.25, 0.75))
    assert px.show(ax, 0.9, 0.9) == low
    assert px.show(ax, 1.25, 1.25) == high
    assert px.show(ax, 0.5, 0.5) == WHITE


def test_contour_lines_carry_the_colors_of_the_colorbar():
    fig, ax = pp.subplots()
    x = np.linspace(-2, 2, 30)
    lines = ax.contour(np.exp(-np.add.outer(x**2, x**2)), levels=[0.2, 0.4, 0.6, 0.8], linewidth=2)
    fig.colorbar(lines)
    colors = [s.stroke for s in marks(fig)]
    assert len(set(colors)) == 4
    inside = frame(ax)[2]
    bar = [s for s in shapes(fig) if s.stroke in colors and s.bounds[0] > inside]
    assert [s.stroke for s in bar] == colors
    assert {s.width for s in bar} == {2}
    # Level by level up the strip, evenly spaced as the levels are.
    heights = [s.bounds[1] for s in bar]
    steps = [b - a for a, b in itertools.pairwise(heights)]
    assert steps == pytest.approx([steps[0]] * 3, abs=0.02)
    assert steps[0] < 0


def bar_labels(fig, ax):
    """The labels of a colorbar 200 points long, from the bottom up."""
    return ax._colorbars[0].located(True, fig._render(), 200.0).labels


DIP = np.linspace(-0.5, 1, 40) * np.ones((3, 1))


@pytest.mark.parametrize("kw", [{"vmin": -1, "vmax": 1}, {"norm": TwoSlopeNorm(0, -1, 1)}])
def test_bands_take_the_color_of_their_values(kw):
    fig, ax = pp.subplots()
    fig.colorbar(ax.contourf(DIP, levels=[-0.5, 0, 0.5, 1], cmap="RdBu_r", **kw))
    want = [colormaps.get("RdBu_r")((v + 1) / 2) for v in (-0.25, 0.25, 0.75)]
    px = Pixels(fig)
    assert [px.show(ax, x, 1) for x in (5, 20, 35)] == want
    (strip,) = [s for s in shapes(fig) if s.kind == "image"]
    left, top, right, bottom = strip.bounds
    ys = [bottom + (top - bottom) * f for f in (1 / 6, 3 / 6, 5 / 6)]
    assert [px.at((left + right) / 2, y) for y in ys] == want


def test_contour_lines_take_a_norm():
    _, ax = pp.subplots()
    lines = ax.contour(DIP, levels=[0, 0.5], cmap="RdBu_r", vmin=-1, vmax=1)
    cmap = colormaps.get("RdBu_r")
    assert [line.color for line in lines.children] == [cmap(0.5), cmap(0.75)]


@pytest.mark.parametrize("mark", ["contour", "contourf"])
def test_levels_of_a_log_norm_are_decades(mark):
    fig, ax = pp.subplots(figsize=(300, 300))
    z = np.logspace(-6, -0.01, 40) * np.ones((3, 1))
    bands = getattr(ax, mark)(z, norm="log")
    decades = [float(f"1e{k}") for k in range(-6, 1)]
    assert bands.levels == (decades if mark == "contourf" else decades[1:-1])
    fig.colorbar(bands)
    exponents = [f"$10^{{{k}}}$" for k in range(-6, 1)]
    assert bar_labels(fig, ax) == (exponents if mark == "contourf" else exponents[1:-1])


@pytest.mark.parametrize(
    ("lo", "hi", "n", "want"),
    [
        (1, 9.5, 7, [1, 2, 3, 5, 7, 10]),
        (3, 95, 7, [3, 5, 7, 10, 20, 30, 50, 70, 100]),
        (1, 990, 7, [1, 3, 10, 30, 100, 300, 1000]),
        (1, 1e6, 7, [10.0**k for k in range(7)]),
        (1e-12, 1, 5, [1e-12, 1e-10, 1e-8, 1e-6, 1e-4, 1e-2, 1]),
        (100, 100.5, 7, [100 + 0.08 * k for k in range(8)]),
    ],
)
def test_log_levels_bracket_the_data(lo, hi, n, want):
    got = _data.levels(_data.f64([lo, hi]), n, filled=True, log=True)
    assert got == pytest.approx(want)


def test_a_colorbar_labels_the_levels_of_contours():
    fig, ax = pp.subplots(figsize=(300, 300))
    fig.colorbar(ax.contour(DIP, levels=[-0.3, 0.1, 0.12, 0.6]))
    assert bar_labels(fig, ax) == ["\N{MINUS SIGN}0.3", "0.1", "0.6"]  # 0.12 would touch 0.1


def test_levels():
    values = _data.f64([0.0, 1.0])
    assert _data.levels(values, np.int64(4), filled=False) == _data.levels(values, 4, filled=False)
    for bad in ([0, math.inf], [math.nan, 1], [2], [1, 1]):
        with pytest.raises(ValueError, match=r"levels|contours"):
            _data.levels(values, bad, filled=True)
    with pytest.raises(ValueError, match="levels"):
        _data.levels(values, 0, filled=True)
    with pytest.raises(ValueError, match="levels"):
        _data.levels(_data.f64([-1e308, 1e308]), None, filled=True)
    for lo, hi in ((0.1, 0.7), (-3, 1e6), (1e9, 1e9 + 1), (2e-300, 3e-300)):
        out = _data.levels(_data.f64([lo, hi]), None, filled=True)
        assert out[0] <= lo + (hi - lo) * 1e-9 and out[-1] >= hi - (hi - lo) * 1e-9


# -- streamlines ---------------------------------------------------------------------


@pytest.mark.parametrize("descending", [False, True])
def test_streamlines_follow_the_field_on_an_uneven_grid(descending):
    xs, ys = [0, 0.2, 0.3, 1, 1.1, 2], [0, 0.01, 0.03, 0.1, 0.3, 1]
    if descending:
        xs, ys = xs[::-1], ys[::-1]
    one = np.ones((6, 6))
    fig, ax = pp.subplots()
    ax.streamplot(xs, ys, one, one, color="r")
    ax.set(xlim=(0, 2), ylim=(0, 1))
    slopes = []
    for run in (r for s in marks(fig) if s.stroke == RED for r in s.runs if len(r) > 1):
        (x0, y0), (x1, y1) = data(ax, run[0]), data(ax, run[-1])
        if abs(x1 - x0) > 0.1:
            slopes.append((y1 - y0) / (x1 - x0))
    assert len(slopes) > 10
    assert slopes == pytest.approx([1.0] * len(slopes), abs=0.02)


def test_streamlines_circle_a_vortex():
    x = np.linspace(-1, 1, 25) ** 3  # uneven, dense at the center
    xx, yy = np.meshgrid(x, x)
    for px, py in _data.streamlines(list(x), list(x), (-yy).tolist(), xx.tolist()):
        radii = np.hypot(px, py)
        assert np.ptp(radii) < 0.02


def test_streamplot_refuses_curvilinear_grids():
    r, a = np.meshgrid([1.0, 2, 3], [0.0, 1, 2])
    _, ax = pp.subplots()
    with pytest.raises(ValueError, match="straight rows and columns"):
        ax.streamplot(r * np.cos(a), r * np.sin(a), r, r)


# -- norms ----------------------------------------------------------------------------


class Root(Norm):
    def __call__(self, v):
        lo, hi = self.limits
        return math.sqrt((v - lo) / (hi - lo)) if v >= lo else math.nan


NORMS = {
    "linear": Norm(),
    "clipped": Norm(1, 3),
    "log": LogNorm(),
    "two slopes": TwoSlopeNorm(0.5),
    "lopsided": TwoSlopeNorm(0, vmin=-0.1, vmax=100),
    "bins": BoundaryNorm([0, 0.001, 0.01, 0.05, 1, 4]),
    "labels": BoundaryNorm(range(21)),
    "own": Root(),
}
VALUES = [1.0, 0.0, 0.0005, 0.001, 0.0015, 0.04999, 0.05, 0.5, 1.5, 2.0, 3.0, 4.0, 19.0, math.nan]


@pytest.mark.parametrize("name", NORMS)
def test_every_mark_and_the_colorbar_apply_the_norm_exactly(name):
    values = _data.f64(VALUES)
    norm = NORMS[name].autoscale(values)
    cm = colormaps.get("viridis")
    want = [cm(norm(v)) if norm(v) == norm(v) else (0, 0, 0, 0) for v in VALUES]
    rgba = norm.colors(values, cm)
    assert [tuple(rgba[i : i + 4]) for i in range(0, len(rgba), 4)] == want

    n = len(VALUES)
    fig, ax = pp.subplots(1, 3, figsize=(480, 80))
    dots = ax[0].scatter(range(n), [0] * n, c=VALUES, norm=NORMS[name])
    ax[1].pcolormesh([VALUES], norm=NORMS[name])
    ax[2].imshow([VALUES], norm=NORMS[name], aspect="auto")
    fig.colorbar(dots)
    fills = [s.fill for s in marks(fig) if s.kind == "marker"]
    assert [c for c in fills if c and c[3]] == [c for c in want if c[3]]
    px = Pixels(fig)
    for i, c in enumerate(want):
        assert px.show(ax[1], i, 0) == (c if c[3] else WHITE)
        assert px.show(ax[2], i, 0) == (c if c[3] else WHITE)


@pytest.mark.parametrize("name", NORMS)
def test_line_segments_take_the_color_of_their_value(name):
    values = [0.2, 0.2, 0.6, 0.6, 3.0, 3.0]
    norm = NORMS[name].autoscale(_data.f64(values))
    fig, ax = pp.subplots()
    ax.line(range(6), [0] * 6, c=values, norm=NORMS[name])
    cm = colormaps.get("viridis")
    drawn = [s.stroke for s in marks(fig) if s.stroke]
    for v in (0.2, 0.6, 3.0):
        assert cm(norm(v)) in drawn
    if norm.discrete:  # nothing between two classes
        assert set(drawn) == {cm(norm(v)) for v in values}
    else:
        assert cm(norm(0.4)) in drawn


def test_integer_labels_get_their_own_colors():
    for n in range(2, 40):
        norm = BoundaryNorm(range(n + 1))
        got = norm.colors(_data.f64(range(n)), colormaps.get("viridis"))
        want = [colormaps.get("viridis")((k + 0.5) / n) for k in range(n)]
        assert [tuple(got[i * 4 : i * 4 + 4]) for i in range(n)] == want


def test_norm_limits_that_cannot_work_are_refused():
    values = _data.f64([1.0, 5.0])
    for norm in (Norm(10, 0), Norm(vmax=math.inf), LogNorm(0, 10), LogNorm(-3), TwoSlopeNorm(0, 1)):
        with pytest.raises(ValueError, match="vmin"):
            norm.autoscale(values)
    with pytest.raises(ValueError, match="increasing"):
        BoundaryNorm([0, 1, 1])
    _, ax = pp.subplots()
    with pytest.raises(ValueError, match="vmin"):
        ax.imshow([[0, 8]], vmin=8, vmax=0)
    with pytest.raises(ValueError, match="contradicts"):
        ax.imshow([[1, 8]], norm=LogNorm(1, 10), vmax=20)


def test_limits_missing_from_the_data_are_filled_sensibly():
    def limits(norm, *values):
        return norm.autoscale(_data.f64(values)).limits

    assert limits(Norm()) == (0, 1)
    assert limits(Norm(), 3) == (3, 4)
    assert limits(Norm(vmin=5), 1, 2) == (5, 6)
    assert limits(Norm(vmax=5), 7, 9) == (4, 5)
    assert limits(LogNorm(), -1, 0) == (1, 10)
    assert limits(LogNorm(), -1, 100) == (100, 1000)
    assert limits(TwoSlopeNorm(0), 1, 4) == (-4, 4)
    assert limits(TwoSlopeNorm(2), 2, 2) == (1, 3)
    assert limits(TwoSlopeNorm(0), -1, 4) == (-1, 4)


@pytest.mark.parametrize("kw", [{"norm": BoundaryNorm(range(11))}, {"interpolation": "nearest"}])
def test_label_maps_show_no_class_that_is_not_there(kw):
    labels = RNG.choice([0, 4, 9], size=(150, 150)).astype(float)
    labels[:, 70:] = 9
    fig, ax = pp.subplots(figsize=(150, 150))
    ax.imshow(labels, cmap="nipy_spectral", **kw)
    norm = kw.get("norm", Norm()).autoscale(_data.f64(labels.ravel()))
    own = {colormaps.get("nipy_spectral")(norm(v)) for v in (0.0, 4.0, 9.0)}
    left, top, right, bottom = frame_of(fig, ax)
    for dpi in (60, 144, 300):
        px = Pixels(fig, dpi)
        seen = {
            px.at(x, y)
            for x in np.linspace(left + 2, right - 2, 90)
            for y in np.linspace(top + 2, bottom - 2, 90)
        }
        assert seen == own
    (image,) = [s for s in marks(fig) if s.kind == "image"]
    w, h, rows = decode_png(image.png)
    embedded = {tuple(rows[r][c * 4 : c * 4 + 4]) for r in range(h) for c in range(w)}
    assert embedded == own


def frame_of(fig, ax):
    fig.to_bytes("svg")
    return frame(ax)


def test_unknown_interpolation_is_refused():
    _, ax = pp.subplots()
    with pytest.raises(ValueError, match="interpolation"):
        ax.imshow([[1]], interpolation="cubic")


def test_boundary_colorbar_has_one_block_per_bin():
    norm = BoundaryNorm([0, 1, 10, 100])
    fig, ax = pp.subplots()
    fig.colorbar(ax.scatter([1, 2, 3], [1, 2, 3], c=[0.5, 5, 50], norm=norm))
    (strip,) = [s for s in shapes(fig) if s.kind == "image"]
    left, top, right, bottom = strip.bounds
    px = Pixels(fig)
    tones = [px.at((left + right) / 2, y) for y in np.linspace(bottom - 1, top + 1, 60)]
    want = [colormaps.get("viridis")((k + 0.5) / 3) for k in range(3)]
    assert [c for c, _ in itertools.groupby(tones) if c in want] == want
    assert set(want) >= {c for c in tones[2:18] + tones[22:38] + tones[42:58]}


def test_empty_fields_draw_nothing():
    for z in ([], [[]]):
        fig, ax = pp.subplots(1, 2)
        ax[0].imshow(z)
        ax[1].pcolormesh(z)
        assert [s for s in marks(fig) if s.kind == "image"] == []


def test_single_fields_draw():
    for z in ([[5.0]], [[math.nan]], [[math.nan, math.nan], [math.nan, math.nan]]):
        fig, ax = pp.subplots(1, 3)
        fig.colorbar(ax[0].imshow(z))
        ax[1].pcolormesh(z)
        if len(z) > 1:
            ax[2].contour(z)
            fig.colorbar(ax[2].contourf(z))
        for kind in ("png", "svg", "pdf"):
            fig.to_bytes(kind)


def test_a_mesh_fills_its_axes():
    fig, ax = pp.subplots()
    ax.pcolormesh(UNEVEN, ROWS, grid())
    (image,) = [s for s in marks(fig) if s.kind == "image"]
    assert box(ax, image) == pytest.approx((1, 0.5, 100, 10), rel=1e-2)


def test_a_first_point_without_a_value_does_not_hide_the_others():
    fig, ax = pp.subplots()
    ax.scatter([0, 1, 2], [0, 0, 0], c=[math.nan, 5, 8])
    assert [s.fill[3] for s in marks(fig) if s.kind == "marker"][-2:] == [255, 255]
