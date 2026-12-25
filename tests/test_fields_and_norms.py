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
    with pytest.raises(ValueError, match="bin"):
        ax.hist([1, 2, 3], bins=bins)
    with pytest.raises(ValueError, match="bin"):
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
    with pytest.raises(ValueError, match=message):
        ax.pcolormesh(*args)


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
        for kind in ("png", "svg", "pdf"):
            fig.to_bytes(kind)


def test_a_mesh_fills_its_axes():
    fig, ax = pp.subplots()
    ax.pcolormesh(UNEVEN, ROWS, grid())
    (image,) = [s for s in marks(fig) if s.kind == "image"]
    assert box(ax, image) == pytest.approx((1, 0.5, 100, 10), rel=1e-2)
