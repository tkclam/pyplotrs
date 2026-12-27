"""What users pass in: every container of numbers, colors, groups and twins."""

import copy
import datetime as dt
import math
import pickle
import re
import warnings
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest

import pyplotrs as pp
from pyplotrs import _data, scales

from .drawn import box, data, marks, shapes, texts

RED = (255, 0, 0, 255)


# -- stand-ins for table libraries ---------------------------------------------


class NAType:
    """pandas.NA: has no truth value and is no number."""

    def __bool__(self):
        raise TypeError("boolean value of NA is ambiguous")

    def __float__(self):
        raise TypeError("float() argument must be a number, not 'NAType'")


NA = NAType()


class Series:
    """A pandas Series after filtering: looked up by label, not by position."""

    def __init__(self, values, index=None):
        self._values = np.asarray(values)
        self.index = list(index or range(10, 10 + len(self._values)))
        self.dtype = self._values.dtype

    def __len__(self):
        return len(self._values)

    def __iter__(self):
        return iter(self._values)

    def __getitem__(self, label):
        if label not in self.index:
            raise KeyError(label)
        return self._values[self.index.index(label)]

    def to_numpy(self):
        return self._values


class Frame:
    def __init__(self, columns):
        self._columns = columns
        self.columns = list(columns)

    def __len__(self):
        return len(next(iter(self._columns.values())))

    def __getitem__(self, name):
        return Series(self._columns[name])


class Tensor:
    """A PyTorch tensor that tracks gradients: NumPy may not read it as it is."""

    def __init__(self, values, attached=True):
        self._values, self._attached = np.asarray(values), attached

    def __len__(self):
        return len(self._values)

    def detach(self):
        return Tensor(self._values, attached=False)

    def cpu(self):
        return self

    def __array__(self, dtype=None, copy=None):
        if self._attached:
            raise RuntimeError("Can't call numpy() on Tensor that requires grad.")
        return self._values


CONTAINERS = {
    "list": list,
    "tuple": tuple,
    "iterator": iter,
    "int array": lambda v: np.array(v, dtype="int32"),
    "float32 array": lambda v: np.array(v, dtype="float32"),
    "object array": lambda v: np.array(v, dtype=object),
    "one-column array": lambda v: np.array(v).reshape(-1, 1),
    "series": Series,
    "tensor": Tensor,
}


@pytest.mark.parametrize("make", CONTAINERS.values(), ids=CONTAINERS)
def test_every_container_draws_the_same_line(make):
    fig, ax = pp.subplots()
    ax.line(make([1, 2, 4]), make([3, 1, 2]), color=RED)
    (line,) = [s for s in marks(fig) if s.stroke == RED]
    got = [data(ax, p) for p in line.points]
    for p, want in zip(got, [(1, 3), (2, 1), (4, 2)], strict=True):
        assert p == pytest.approx(want, abs=0.01)


@pytest.mark.parametrize("make", [list, np.array, Series, Tensor], ids=lambda f: f.__name__)
def test_every_mark_takes_every_container(make):
    x, y, e = make([1.0, 2.0, 3.0]), make([2.0, 1.0, 3.0]), make([0.1, 0.2, 0.3])
    fig, ax = pp.subplots()
    ax.scatter(x, y, c=y)
    ax.errorbar(x, y, yerr=e, xerr=(e, e))
    ax.bar(x, y, bottom=e)
    ax.barh(x, y, left=e)
    ax.fill_between(x, y, e)
    ax.fill_betweenx(x, y, e)
    ax.stem(x, y)
    ax.hlines(x, e, y)
    ax.vlines(x, e, y)
    ax.stackplot(x, y, e)
    ax.quiver(x, y, e, e)
    ax.boxplot([x, y])
    ax.violinplot([x, y])
    ax.eventplot([x, y])
    ax.pie(x)
    ax.hist(x, bins=make([0.0, 2.0, 4.0]))
    ax.hist2d(x, y, bins=np.int64(3))
    ax.hexbin(x, y, gridsize=np.int64(3))
    for name in ("pcolormesh", "contour", "contourf"):
        getattr(ax, name)(x, e, np.arange(9.0).reshape(3, 3))
    fig.to_bytes("svg")


@pytest.mark.parametrize("missing", [None, math.nan, NA], ids=["None", "nan", "NA"])
def test_missing_values_leave_a_gap(missing):
    fig, ax = pp.subplots()
    ax.line([0, 1, 2, 3, 4], [1, 2, missing, 4, 5], color=RED)
    runs = [r for s in marks(fig) if s.stroke == RED for r in s.runs]
    assert [len(r) for r in runs] == [2, 2]


def test_a_missing_category_or_date_is_no_category_and_no_date():
    fig, ax = pp.subplots()
    ax.scatter(["wt", None, "mut", math.nan], [1, 2, 3, 4], color=RED)
    assert [s.kind for s in marks(fig)] == ["marker"] * 2
    assert {"wt", "mut"} <= {t for t, _ in texts(fig)}
    assert not {"None", "nan"} & {t for t, _ in texts(fig)}

    fig, ax = pp.subplots()
    ax.scatter([None, dt.date(2026, 1, 1), dt.date(2026, 3, 1)], [1, 2, 3])
    assert isinstance(ax.xaxis.scale, pp.scales.Date)
    assert len(marks(fig)) == 2


@pytest.mark.parametrize("one", [2, 2.0, np.int64(2), np.float32(2), np.array(2.0), Decimal(2)])
def test_every_kind_of_scalar_is_one_number(one):
    fig, ax = pp.subplots()
    ax.scatter(one, one)
    ax.bar([1, 2], one, bottom=one)
    ax.errorbar([1, 2], [1, 2], yerr=one)
    ax.fill_between([1, 2], [3, 4], one)
    ax.hlines([1, 2], one, 5)
    bars = [box(ax, s) for s in marks(fig) if s.fill and s.kind == "path"][:2]
    assert [b[1::2] for b in bars] == [pytest.approx((2, 4), abs=0.02)] * 2


def test_changing_the_data_afterwards_does_not_change_the_figure():
    x, y, z = np.arange(4.0), np.array([1.0, 3.0, 2.0, 4.0]), np.arange(16.0).reshape(4, 4)
    fig, axs = pp.subplots(1, 3, figsize=(500, 200))
    axs[0].line(x, y)
    axs[1].errorbar(x, y, yerr=y)
    axs[2].imshow(z)
    before = fig.to_bytes("svg")
    x[:], y[:], z[:] = 0, 0, 0
    assert fig.to_bytes("svg") == before


def test_errors_name_the_argument():
    _, ax = pp.subplots()
    with pytest.raises(ValueError, match=r"line\(\): y must be one-dimensional.*\(10, 3\)"):
        ax.line(np.arange(10), np.zeros((10, 3)))
    with pytest.raises(ValueError, match=r"bar\(\): height needs one number or 3 values, got 2"):
        ax.bar([1, 2, 3], [1, 2])
    with pytest.raises(ValueError, match=r"errorbar\(\): yerr needs one number or 3 values"):
        ax.errorbar([1, 2, 3], [1, 2, 3], yerr=[1, 2])
    with pytest.raises(ValueError, match=r"errorbar\(\): yerr must not be negative"):
        ax.errorbar([1, 2], [1, 2], yerr=[0.1, -0.1])
    with pytest.raises(TypeError, match=r"scatter\(\): c must be numbers.*color="):
        ax.scatter([1, 2], [1, 2], c="r")


# -- colors --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("color", "rgba"),
    [
        ((1.0, 0.0, 0.0), RED),
        ((0.5, 0.5, 1), (128, 128, 255, 255)),  # an integer among fractions
        ((255, 128, 0), (255, 128, 0, 255)),
        ((255.0, 128.0, 0.0), (255, 128, 0, 255)),
        ((255, 0, 0, 128), (255, 0, 0, 128)),
        ((0.0, 0.0, 0.0, 0.5), (0, 0, 0, 128)),
        (np.array([0.2, 0.4, 0.6], dtype="float32"), (51, 102, 153, 255)),
        (np.array([0, 1, 0], dtype="uint8"), (0, 1, 0, 255)),
        ((0, 0, 0), (0, 0, 0, 255)),
    ],
)
def test_color_tuples(color, rgba):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert pp.colors.to_rgba(color) == rgba


@pytest.mark.parametrize("bad", [(255, 0, 0, 0.5), (1.5, 0.0, 0.0), (300, 0, 0), (-1, 0, 0)])
def test_ambiguous_color_tuples_are_refused(bad):
    with pytest.raises(ValueError, match="0"):
        pp.colors.to_rgba(bad)


def test_integer_red_warns_at_the_line_that_wrote_it():
    _, ax = pp.subplots()
    with pytest.warns(UserWarning, match=r"write \(1\.0, 0\.0, 0\.0\)") as caught:
        ax.line([1, 2], color=(1, 0, 0))
    assert caught[0].filename == __file__


def test_an_array_of_colors_gives_each_bar_its_own():
    fig, ax = pp.subplots()
    ax.bar([1, 2], [1, 2], color=np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]))
    assert [s.fill for s in marks(fig)] == [RED, (0, 0, 255, 255)]


# -- groups --------------------------------------------------------------------


def test_events_in_a_flat_sequence_are_one_row():
    for flat in ([1, 2, 3], np.array([1, 2, 3]), np.array([1.0, 2.0]), Series([1, 2])):
        _, ax = pp.subplots()
        assert len(set(ax.eventplot(flat).y0)) == 1
    _, ax = pp.subplots()
    assert len(set(ax.eventplot([[1, 2], [3], []]).y0)) == 2


@pytest.mark.parametrize("name", ["boxplot", "violinplot"])
@pytest.mark.parametrize("table", [dict, Frame], ids=["dict", "frame"])
def test_named_groups_become_categories(name, table):
    fig, ax = pp.subplots()
    getattr(ax, name)(table({"ctrl": [1.0, 2.0, 3.0], "drug": [2.0, 4.0, 6.0]}))
    ax.bracket("ctrl", "drug", 0.003)
    drawn = [t for t, _ in texts(fig)]
    assert {"ctrl", "drug", "**"} <= set(drawn)
    assert (ax.artists[-1].x0, ax.artists[-1].x1) == (0, 1)


def test_a_table_as_an_array_has_one_box_per_column():
    _, ax = pp.subplots()
    boxes = ax.boxplot(np.array([[1.0, 10.0], [2.0, 20.0], [3.0, 30.0]]))
    assert list(boxes.positions) == [0, 1]
    assert [s["med"] for s in boxes.stats] == [2, 20]
    assert len(ax.boxplot([1.0, 2.0, 3.0]).stats) == 1


def test_positions_must_match_the_groups():
    _, ax = pp.subplots()
    with pytest.raises(ValueError, match="3 positions for 2 datasets"):
        ax.boxplot([[1, 2], [3, 4]], positions=[1, 2, 3])


def test_whiskers_never_end_inside_the_box():
    stats = _data.boxstats([0, 0, 0, 0, 10, 10, 10, 100])
    assert stats["lo"] <= stats["q1"] <= stats["q3"] <= stats["hi"]


def test_violins_skip_missing_values_and_show_groups_without_spread():
    fig, ax = pp.subplots()
    ax.violinplot([[1.0, math.nan, 2.0, 3.0], [5.0], [4.0, 4.0]], width=0.8, color=RED)
    violins = [box(ax, s) for s in marks(fig)]
    assert len(violins) == 3
    assert violins[0][1::2] == pytest.approx((1, 3), abs=0.02)
    assert violins[1] == pytest.approx((0.6, 5, 1.4, 5), abs=0.02)
    assert violins[2] == pytest.approx((1.6, 4, 2.4, 4), abs=0.02)


def test_density_uses_the_sample_standard_deviation():
    s = [1.0, 2.0, 4.0, 7.0]
    h = np.std(s, ddof=1) * len(s) ** -0.2
    want = np.mean([math.exp(-0.5 * ((3 - v) / h) ** 2) for v in s]) / (h * math.sqrt(2 * math.pi))
    assert pp._core.gaussian_kde(s, [3.0], 0.0)[0] == pytest.approx(want)


@pytest.mark.parametrize("bad", [math.nan, -1.0, math.inf])
def test_pie_refuses_sizes_that_are_no_share(bad):
    _, ax = pp.subplots()
    with pytest.raises(ValueError, match=r"sizes\[1\]"):
        ax.pie([1.0, bad, 2.0])


# -- twins ---------------------------------------------------------------------


def test_twins_share_scale_limits_and_categories():
    fig, ax = pp.subplots()
    ax.line([1, 10], [1, 2], color=RED)
    twin = ax.twinx()
    twin.line([1, 1000], [5, 6], color=(0, 0, 255))
    twin.set(xscale="log")
    assert ax.get_xlim() == twin.get_xlim()
    assert ax.get_xlim()[1] >= 1000
    red, blue = marks(fig)
    assert red.points[0][0] == pytest.approx(blue.points[0][0], abs=0.01)
    assert ax.get_ylim() != twin.get_ylim()

    _, ax = pp.subplots()
    ax.bar(["wt", "mutA", "mutB"], [1, 2, 3])
    twin = ax.twinx()
    assert list(twin.scatter(["mutB", "wt"], [1, 2]).xs) == [2, 0]


def test_twins_take_different_colors_whoever_draws_next():
    _, ax = pp.subplots()
    first = ax.line([1, 2])
    twin = ax.twinx()
    colors = [first.color, twin.line([1, 2]).color, ax.line([1, 2]).color, twin.line([1, 2]).color]
    assert len(set(colors)) == 4


def test_a_twin_passes_frame_settings_and_insets_to_its_host():
    fig, ax = pp.subplots()
    ax.line([1, 2], label="left")
    twin = ax.twinx()
    twin.line([5, 6], label="right")
    twin.set(title="both")
    twin.legend()
    twin.inset_axes((0.1, 0.6, 0.3, 0.3)).line([1, 2])
    assert {"both", "left", "right"} <= {t for t, _ in texts(fig)}
    assert len(ax._insets) == 1
    assert twin.twinx()._host is ax
    with pytest.raises(ValueError, match="original axes"):
        twin.twiny()


# -- polar ---------------------------------------------------------------------


def _center(ax):
    v = ax._last_view
    return v.tf.x(0), v.tf.y(0)


def test_polar_points_inside_the_center_are_not_drawn_opposite():
    fig, ax = pp.subplots(projection="polar")
    ax.scatter([0.0, 0.0], [0.5, 3.0], color=RED)
    ax.set(rmin=1, rmax=4)
    assert len([s for s in shapes(fig) if s.kind == "marker"]) == 1


def test_polar_radii():
    def rlim(r, **kw):
        _, ax = pp.subplots(projection="polar")
        ax.line([0.0] * len(r), r)
        return ax.set(**kw).get_rlim()

    assert rlim([1.0, 3.0]) == (0.0, 3.0)
    assert rlim([-30.0, -10.0]) == (-30.0, -10.0)
    assert rlim([5.0, 9.0], rmax=3) == (0.0, 3.0)
    assert rlim([1.0, 3.0], rmax=-2) == (-3.0, -2.0)
    with pytest.raises(ValueError, match="rmax must be greater than rmin"):
        rlim([1.0], rmin=2, rmax=1)


# -- 3D ------------------------------------------------------------------------


def test_3d_marks_stop_at_the_limits():
    fig, ax = pp.subplots(projection="3d")
    ax.line([0, 1, 2, 50], [0, 1, 2, 50], [0, 1, 2, 50])
    ax.scatter([1, 50], [1, 50], [1, 50])
    ax.bar3d([0], [0], [0], 1, 1, 50)
    ax.set(xlim=(0, 2), ylim=(0, 2), zlim=(0, 2))
    line, points, bars = ax._payload()["marks"]
    assert (len(line["items"]), len(points["items"]), len(bars["items"])) == (2, 1, 6)
    used = [m["verts"][i] for m in (line, points, bars) for item in m["items"] for i in item]
    assert all(-0.5 <= v <= 0.5 for p in used for v in p)
    fig.to_bytes("svg")


def test_3d_skips_missing_points():
    fig, ax = pp.subplots(projection="3d")
    ax.line([0, 1, None, 3, 4], [0, 1, 2, 3, 4], [0, 1, 2, 3, 4])
    ax.scatter([0, math.nan], [0, 1], [0, 1])
    line, points = ax._payload()["marks"]
    assert line["items"] == [(0, 1), (3, 4)]
    assert points["items"] == [(0,)]
    assert all(math.isfinite(v) for s in shapes(fig) for p in s.points for v in p)


def test_interactive_html_has_every_mark_and_every_axes():
    fig = pp.figure(nrows=1, ncols=2, figsize=(400, 200))
    ax = fig.add_axes(0, 0, projection="3d")
    ax.bar3d([0], [0], [0], 1, 1, 2)
    ax.quiver([0], [0], [0], [1], [1], [1])
    fig.add_axes(0, 1).line([1, 2, 3])
    page = fig.to_bytes("html").decode()
    assert page.count("<canvas") == 1
    assert page.count("data:image/svg+xml") == 1
    assert {m["kind"] for m in ax._payload()["marks"]} == {"poly", "arrow"}


# -- figures -------------------------------------------------------------------


def test_a_page_too_small_for_a_plot_suggests_inches():
    with pytest.raises(ValueError, match="units='in'"):
        pp.subplots(figsize=(8, 3))
    fig, _ = pp.subplots(figsize=(8, 3), units="in")
    assert fig.size == (576, 216)


def test_a_grid_too_large_for_the_page_says_what_it_needs():
    def grid(size):
        fig, axs = pp.subplots(5, 5, figsize=size)
        for ax in axs.flat if hasattr(axs, "flat") else [a for row in axs for a in row]:
            ax.line([1, 2, 3])
            ax.set(xlabel="time", ylabel="speed", title="fly")
        return fig

    with pytest.warns(UserWarning, match="figsize needs at least") as caught:
        grid((250, 200)).to_bytes("svg")
    assert caught[0].filename == __file__
    w, h = re.search(r"\((\d+), (\d+)\)", str(caught[0].message)).groups()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        grid((int(w), int(h))).to_bytes("svg")


def _rich(fig):
    ax = fig.add_axes(0, 0)
    ax.line([1, 2], label=pp.rich("a", pp.italic("b")))
    ax.twinx().line([3, 4])
    ax.set(title=pp.bold("a"), xlabel=pp.rich("x ", pp.bold("y", color="C1")))


def _fields(fig):
    ax, z = fig.add_axes(0, 0), np.arange(12.0).reshape(3, 4)
    fig.colorbar(ax.imshow(z, norm="log", vmin=1), label="z")
    ax.contour(z)
    ax.contourf(z)
    ax.scatter([1, 2], [1, 2], c=[1, 2])


def _groups(fig):
    ax = fig.add_axes(0, 0)
    ax.boxplot({"a": [1, 2, 3], "b": [2, 3, 5]})
    ax.bracket("a", "b", 0.01)
    ax.scalebar(x=1, xlabel="1 s")


def _polar(fig):
    fig.add_axes(0, 0, projection="polar").line([0, 1, 2], [1, 2, 3])


def _3d(fig):
    fig.add_axes(0, 0, projection="3d").surface([0, 1], [0, 1], [[1, 2], [3, 4]])


@pytest.mark.parametrize("draw", [_rich, _fields, _groups, _polar, _3d])
def test_figures_can_be_copied_before_and_after_drawing(draw):
    fig = pp.figure()
    draw(fig)
    early = pickle.loads(pickle.dumps(fig))
    want = fig.to_bytes("svg")
    for twin in (early, pickle.loads(pickle.dumps(fig)), copy.deepcopy(fig)):
        assert (twin.to_bytes("svg") == want) is True


def test_the_guide_marks_the_groups_it_names():
    guide = (Path(__file__).parents[1] / "docs/guide.md").read_text(encoding="utf-8")
    code = next(c for c in re.findall(r"```python\n(.*?)```", guide, re.S) if "ax.bracket(" in c)
    fig, ax = pp.subplots()
    exec(code, {"ax": ax, "control": [1, 2, 3], "drug_a": [2, 3, 4], "drug_b": [4, 5, 6]})
    boxes, *brackets = ax.artists
    assert [(b.x0, b.x1) for b in brackets] == [(0, 1), (0, 2)]
    assert list(boxes.positions) == [0, 1, 2]
    fig.to_bytes("svg")


# -- one position ----------------------------------------------------------------

DAYS = [dt.date(2026, 1, d) for d in (1, 5, 9)]


@pytest.mark.parametrize("wrap", [list, lambda days: np.array(days, dtype="datetime64[D]")])
def test_single_positions_take_dates(wrap):
    days = wrap(DAYS)
    _, ax = pp.subplots()
    ax.line(days, [1, 2, 3])
    n = [scales.date2num(d) for d in DAYS]
    assert ax.axvline(days[1]).value == n[1]
    assert ax.text(days[1], 2, "a").x == n[1]
    note = ax.annotate("a", (days[0], 1), (days[2], 2))
    assert (note.target, note.x) == ((n[0], 1.0), n[2])
    assert list(ax.rectangle((days[0], 1), 2, 1).xs) == [n[0], n[0] + 2, n[0] + 2, n[0]]
    ax.axvspan(days[0], days[1])
    ax.axline((days[0], 1), (days[1], 2))
    ax.arrow(days[0], 1, 1, 1)
    ax.set(xlim=(days[0], days[2]), xticks=days, xbreak=(days[0], days[1]))
    assert ax.get_xlim() == (n[0], n[2])
    assert list(ax.get_xticks()) == n


def test_single_positions_take_the_categories_that_are_there():
    _, ax = pp.subplots()
    ax.bar(["a", "b", "c"], [1, 2, 3])
    assert ax.text("b", 2, "here").x == 1.0
    ax.set(xlim=("a", "b"), xticks=["a", "c"])
    assert ax.get_xlim() == (0.0, 1.0)
    for call in (
        lambda: ax.text("z", 1, "a"),
        lambda: ax.axvline("z"),
        lambda: ax.set(xticks=["z"]),
    ):
        with pytest.raises(
            ValueError, match="'z' is not a category on the x axis; it has 'a', 'b'"
        ):
            call()
    with pytest.raises(
        ValueError, match="'z' is not a category on the y axis; plot the data first"
    ):
        ax.axhline("z")
    with pytest.raises(TypeError, match="must be a number, a date or a category"):
        ax.axhline(None)


# -- dates in marks that take spans and samples ---------------------------------------------------


def test_dates_work_wherever_positions_do():
    days = [dt.datetime(2026, 3, d) for d in (1, 5, 11)]
    at = [pp.scales.date2num(d) for d in days]
    for draw in (
        lambda ax: ax.hlines([1, 2], days[0], [days[1], days[2]]),
        lambda ax: ax.eventplot(days),
        lambda ax: ax.eventplot([days, days[:1]]),
        lambda ax: ax.eventplot(np.array(days, "datetime64[s]")),
        lambda ax: ax.hist(days, bins=days),
        lambda ax: ax.hist(np.array(days, "datetime64[us]"), 5, range=(days[0], days[2])),
        lambda ax: ax.stairs([1, 2], days),
        lambda ax: ax.pcolormesh(days, [0, 1], [[1, 2], [3, 4]]),
        lambda ax: ax.contourf(days, [0, 1], [[1, 2, 3], [3, 4, 5]]),
        lambda ax: ax.contour(np.array(days, "datetime64[D]"), [0, 1], [[1, 2, 3], [3, 4, 5]]),
        lambda ax: ax.hist2d(days, [1, 2, 3], bins=(days, 3)),
    ):
        _, ax = pp.subplots()
        draw(ax)
        assert ax.get_xscale() == "date"
        lo, hi = ax.get_xlim()
        assert lo == pytest.approx(at[0], abs=0.6) and hi == pytest.approx(at[2], abs=0.6)
    _, ax = pp.subplots()
    ax.vlines([1], days[0], days[2])
    ax.eventplot(days, orientation="vertical")
    assert ax.get_yscale() == "date" and ax.get_xscale() == "linear"


@pytest.mark.parametrize("mark", ["hist", "eventplot"])
def test_samples_are_not_categories(mark):
    _, ax = pp.subplots()
    with pytest.raises(TypeError, match="must be numbers"):
        getattr(ax, mark)(["a", "b"])


def test_dates_and_categories_do_not_share_an_axis():
    day = dt.datetime(2026, 3, 1)
    for first, then in (([day], ["a"]), (["a"], [day])):
        _, ax = pp.subplots()
        ax.line(first, [1])
        with pytest.raises(ValueError, match="can't share the x axis with"):
            ax.line(then, [1])
