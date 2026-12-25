"""Histograms, images, meshes, contours, streamlines and norms show the data."""

import itertools
import math

import pytest

import pyplotrs as pp
from pyplotrs import _core, _data, colormaps
from pyplotrs.norms import Norm

from .conftest import decode_png
from .drawn import page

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
