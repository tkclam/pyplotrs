"""The same data draws the same figure, whatever holds it."""

import array
import datetime as dt
import math
import random
from itertools import pairwise

import pytest

import pyplotrs as pp
from pyplotrs import _core, _data

from .drawn import Shape, box, marks, outlines, red

np = pytest.importorskip("numpy")

XS, YS = [1.0, 2.0, 4.0, 8.0], [3.0, -1.0, 0.0, 6.0]
GRID = np.arange(12.0).reshape(3, 4) ** 2

COLUMN = {
    "list": list,
    "tuple": tuple,
    "array": lambda v: array.array("d", v),
    "int list": lambda v: [int(x) for x in v],
    "float64": np.array,
    "float32": lambda v: np.array(v, "float32"),
    "int32": lambda v: np.array(v, "int32"),
    "int8": lambda v: np.array(v, "int8"),
    "object": lambda v: np.array(v, object),
    "strided": lambda v: np.repeat(v, 3)[::3],
    "reversed twice": lambda v: np.array(v[::-1])[::-1],
    "big-endian": lambda v: np.array(v, ">f8"),
    "read-only": lambda v: np.frombuffer(np.array(v).tobytes()),
    "NumPy scalars": lambda v: list(np.array(v, "float32")),
}


@pytest.mark.parametrize("name", COLUMN)
def test_every_kind_of_column_draws_the_same(name):
    def svg(as_column):
        fig, axs = pp.subplots(1, 4)
        axs[0].line(as_column(XS), as_column(YS), marker="o")
        axs[1].bar(as_column(XS), as_column(YS))
        axs[2].errorbar(as_column(XS), as_column(YS), yerr=as_column([1.0, 2.0, 1.0, 2.0]))
        axs[3].fill_between(as_column(XS), as_column(YS))
        return fig.to_bytes("svg")

    assert svg(COLUMN[name]) == svg(list)


GRIDS = {
    "lists": lambda g: g.tolist(),
    "rows": list,
    "fortran": np.asfortranarray,
    "strided": lambda g: np.repeat(np.repeat(g, 2, 0), 3, 1)[::2, ::3],
    "transposed": lambda g: g.T.copy().T,
    **{t: lambda g, t=t: g.astype(t) for t in ("f4", "i2", "i8", "u1", ">f8")},
}


@pytest.mark.parametrize(
    "as_grid",
    [
        *GRIDS.values(),
        lambda g: g.astype(object),
    ],
    ids=[*GRIDS, "object"],
)
def test_every_kind_of_grid_draws_the_same(as_grid):
    def svg(g):
        fig, (a, b) = pp.subplots(1, 2)
        a.imshow(g)
        b.contour(g, levels=[5.0, 50.0])
        return fig.to_bytes("svg")

    assert svg(as_grid(GRID)) == svg(GRID)
    flat, w, h = _data.grid(as_grid(GRID))
    assert (w, h) == (4, 3) and list(flat) == GRID.ravel().tolist()


def test_masked_values_are_missing():
    masked = np.ma.masked_array([1.0, 999.0, 3.0], mask=[False, True, False])
    fig, ax = pp.subplots()
    ax.scatter([0, 1, 2], masked, color="r")
    assert len(marks(fig)) == 2 and ax.get_ylim()[1] < 4
    values, _, _ = _data.grid(np.ma.masked_equal(np.array([[1, 2], [999, 4]]), 999))
    assert math.isnan(values[2]) and values[3] == 4


def test_later_edits_to_an_array_do_not_change_the_figure():
    x, y = np.arange(4.0), np.arange(4.0)
    fig, ax = pp.subplots()
    ax.line(x, y)
    before = fig.to_bytes("svg")
    y[:] = [3, 0, 3, 0]
    assert fig.to_bytes("svg") == before


def test_none_is_a_missing_value():
    fig, ax = pp.subplots()
    ax.scatter([0, 1, 2], [1, None, 3])
    assert len(marks(fig)) == 2


# -- scalars -----------------------------------------------------------------------------------


@pytest.mark.parametrize("scalar", [np.float32, np.int64, np.array], ids=["f4", "i8", "0-d"])
def test_numpy_scalars_count_as_numbers(scalar):
    def svg(n):
        fig, axs = pp.subplots(1, 4)
        axs[0].bar([1, 2, 3], n(2), bottom=n(1), width=n(1))
        axs[1].errorbar([1, 2], [1, 2], yerr=n(1))
        axs[2].fill_between([1, 2], [3, 4], n(1))
        axs[3].hlines(n(1), n(0), n(2))
        return fig.to_bytes("svg")

    assert svg(scalar) == svg(float)


@pytest.mark.parametrize("dtype", ["int64", "float32"])
def test_a_flat_spike_train_is_one_row(dtype):
    fig, ax = pp.subplots()
    ax.eventplot(np.array([10, 20, 30], dtype), color="r")
    ys = {round(y, 2) for run in outlines(ax, fig) for _, y in run}
    assert len(ys) == 2


def test_a_flat_float_spike_train_is_one_row():
    fig, ax = pp.subplots()
    ax.eventplot([10.0, 20.0, 30.0], color="r")
    runs = outlines(ax, fig)
    assert sorted(run[0][0] for run in runs) == pytest.approx([10, 20, 30], abs=0.05)
    assert len({round(y, 2) for run in runs for _, y in run}) == 2


@pytest.mark.parametrize("method", ["boxplot", "violinplot"])
def test_distributions_take_arrays(method):
    data = np.random.default_rng(0).normal(size=(30, 2))

    def svg(values):
        fig, ax = pp.subplots()
        getattr(ax, method)(values)
        return fig.to_bytes("svg")

    assert svg(data[:, 0]) == svg([data[:, 0].tolist()])
    assert svg(data) == svg([data[:, 0].tolist(), data[:, 1].tolist()])


# -- names, dates and columns of other libraries -------------------------------------------------------


def test_text_and_date_arrays_choose_the_axis():
    _, ax = pp.subplots()
    ax.bar(np.array(["ctrl", "drug"]), [1, 2])
    assert (ax.get_xscale(), ax.get_xticklabels()) == ("categorical", ["ctrl", "drug"])
    days = [dt.datetime(2020, 1, 1), dt.datetime(2020, 7, 1), dt.datetime(2021, 1, 1)]
    seen = []
    for column in (days, np.array(days, "datetime64[s]"), np.array(days, "datetime64[ns]")):
        fig, ax = pp.subplots()
        ax.scatter(column, [1, 2, 3])
        assert ax.get_xscale() == "date" and ax.get_xticklabels()[0].endswith("2020")
        seen.append(fig.to_bytes("svg"))
    assert seen[0] == seen[1] == seen[2]


def test_a_missing_date_is_a_gap():
    days = np.array(["2024-01-01", "NaT", "2024-03-01"], "datetime64[D]")
    fig, ax = pp.subplots()
    ax.scatter(days, [1, 2, 3])
    assert len(marks(fig)) == 2


class Series:
    """What a data-frame column looks like: an index that need not start at 0,
    and a buffer only through ``__array__``."""

    def __init__(self, values, index):
        self._values, self._index = np.array(values), list(index)

    def __len__(self):
        return len(self._values)

    def __iter__(self):
        return iter(self._values)

    def __getitem__(self, label):
        return self._values[self._index.index(label)]

    def __array__(self, dtype=None, copy=None):
        return self._values if dtype is None else self._values.astype(dtype)

    def astype(self, dtype, copy=True):
        return Series(self._values.astype(dtype), self._index)

    @property
    def dtype(self):
        return self._values.dtype


def test_data_frame_columns_draw_like_lists():
    def svg(column):
        fig, axs = pp.subplots(1, 3)
        axs[0].line(column(XS), column(YS))
        axs[1].bar(column(XS), column(YS))
        axs[2].hist(column(YS), bins=3)
        return fig.to_bytes("svg")

    assert svg(lambda v: Series(v, range(5, 9))) == svg(list)


# -- the kernels behind autoscaling, histograms and colors -----------------------------------------------


def test_ranges_ignore_what_cannot_be_drawn():
    nan, inf = math.nan, math.inf
    a = array.array("d", [3.0, nan, -5.0, inf, 2.0, 0.0, -inf])
    assert _core.finite_range(a) == (-5, 3)
    assert _core.finite_range(a, "log") == (2, 3)
    assert _core.finite_range(array.array("d", [0.0, 0.5, 1.0, 0.25]), "logit") == (0.25, 0.5)
    for empty in ([], [nan, inf], [-inf]):
        assert _core.finite_range(array.array("d", empty)) is None


@pytest.mark.parametrize(
    "options",
    [{}, {"density": True}, {"cumulative": True}, {"density": True, "cumulative": True}],
    ids=["counts", "density", "cumulative", "distribution"],
)
@pytest.mark.parametrize("bins", [(7, None), (7, (-1.0, 1.5)), ([-2, -1, 0, 0.5, 3], None)])
def test_histograms_agree_with_numpy(options, bins):
    rng = random.Random(1)
    values = [rng.gauss(0, 1) for _ in range(500)] + [math.nan, math.inf]
    finite = [v for v in values if math.isfinite(v)]
    fig, ax = pp.subplots()
    ax.hist(values, bins[0], range=bins[1], color="r", **options)
    counts, edges = np.histogram(finite, *bins, density=options.get("density", False))
    if options.get("cumulative"):
        counts = np.cumsum(counts * np.diff(edges) if options.get("density") else counts)
    (shape,) = red(fig)  # one shape, a run per bar
    bars = [box(ax, Shape("path", [run])) for run in shape.runs]
    unit = counts.max()
    for (x0, y0, x1, y1), n, (a, b) in zip(bars, counts, pairwise(edges), strict=True):
        assert (x0, x1) == pytest.approx((a, b), abs=0.03)
        assert (y0 / unit, y1 / unit) == pytest.approx((0, n / unit), abs=0.01)


@pytest.mark.parametrize("norm", [pp.norms.Norm(-1, 3), pp.norms.LogNorm(0.1, 50)])
def test_the_engine_colors_values_like_the_norm(norm):
    cmap = pp.colormaps.get("magma")
    values = [0.1, 0.5, 1.0, 2.9, 3.0, 40.0, 60.0]
    out = norm.colors(array.array("d", [*values, math.nan]), cmap, 0.5)
    out = [tuple(out[i : i + 4]) for i in range(0, 32, 4)]
    for v, c in zip(values, out, strict=False):
        assert c == pytest.approx((*cmap(norm(v))[:3], 128), abs=2), v
    assert out[-1][3] == 0  # a missing value has no color


@pytest.mark.parametrize("code", "bBhHiIlLqQf")
def test_typed_arrays_are_read_by_their_own_type(code):
    def drawn(y):
        fig, ax = pp.subplots()
        ax.line([0, 1, 2], y)
        return fig.to_bytes("svg")

    assert drawn(array.array(code, [1, 3, 2])) == drawn([1.0, 3.0, 2.0])


def test_time_differences_say_how_to_convert_them():
    _, ax = pp.subplots()
    waits = [dt.timedelta(seconds=s) for s in (1, 60)]
    with pytest.raises(TypeError, match=r"got timedelta; divide each by dt.timedelta\(seconds=1\)"):
        ax.line(waits, [1, 2])
    ax.line([w / dt.timedelta(seconds=1) for w in waits], [1, 2])
