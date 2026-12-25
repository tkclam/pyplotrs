"""Histograms, images, meshes, contours, streamlines and norms show the data."""

import itertools
import math

import pytest

import pyplotrs as pp
from pyplotrs import _core, _data, colormaps
from pyplotrs.norms import BoundaryNorm, LogNorm, Norm, TwoSlopeNorm

from .conftest import decode_png
from .drawn import data, frame, marks, page, shapes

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


@pytest.mark.parametrize("bins", [7, (12, 30)])
def test_hist2d_matches_numpy(bins):
    x, y = SAMPLES["tenths"], SAMPLES["tenths"][::-1]
    want, _, _ = np.histogram2d(x, y, bins)
    _, ax = pp.subplots()
    image = ax.hist2d(x, y, bins=bins)
    assert list(image.values) == want.T.ravel().tolist()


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


def frame_of(fig, ax):
    fig.to_bytes("svg")
    return frame(ax)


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
