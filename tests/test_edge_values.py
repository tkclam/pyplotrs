"""Missing, infinite, out-of-domain, far-away, single and absent values."""

import math
import subprocess
import sys

import pytest

import pyplotrs as pp

from .conftest import decode_png, pixel
from .drawn import RED, box, data, frame, outlines, page, red

NAN, INF = math.nan, math.inf


def known(*ids):
    return pytest.mark.xfail(strict=True, reason=", ".join(ids))


# -- gaps ---------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [NAN, INF, -INF])
def test_missing_vertices_cut_a_line(bad):
    fig, ax = pp.subplots()
    ax.line([0, 1, 2, 3, 4], [1, 3, bad, 2, 5], color=RED)
    ax.line([0, 1, 2, bad, 4, 5, 6], [2, 1, 2, 9, 1, 2, 1], color=RED)
    want = [[(0, 1), (1, 3)], [(3, 2), (4, 5)], [(0, 2), (1, 1), (2, 2)], [(4, 1), (5, 2), (6, 1)]]
    for run, points in zip(outlines(ax, fig), want, strict=True):
        for got, p in zip(run, points, strict=True):
            assert got == pytest.approx(p, abs=0.01)


@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: ax.scatter([0, 1, 2], [1, NAN, 3], color=RED),
        lambda ax: ax.line([0, 1, 2], [1, INF, 3], color=RED, linestyle="none", marker="s"),
        lambda ax: ax.bar([0, 1, 2], [1, NAN, 3], color=RED),
        lambda ax: ax.barh([0, 1, 2], [1, NAN, 3], color=RED),
        lambda ax: ax.bar([0, NAN, 2], [1, 2, 3], color=RED),
        lambda ax: ax.hlines([0, 1, 2], 0, [1, NAN, 3], color=RED),
        lambda ax: ax.vlines([0, NAN, 2], 0, [1, 2, 3], color=RED),
        lambda ax: ax.eventplot([0, NAN, 2], colors=RED),
        lambda ax: ax.quiver([0, 1, 2], [0, 1, 2], [1, NAN, 1], [1, 1, 1], color=RED),
        lambda ax: ax.stairs([1, NAN, 3], fill=True, color=RED),
    ],
    ids=[
        "scatter",
        "markers",
        "bar",
        "barh",
        "bar_position",
        "hlines",
        "vlines",
        "eventplot",
        "quiver",
        "stairs",
    ],
)
def test_items_with_a_missing_value_are_left_out(draw):
    """Only the bad item goes; its neighbors are drawn as if it were not there."""
    fig, ax = pp.subplots()
    draw(ax)
    runs = [r for s in red(fig) for r in s.runs if not s.fill or len(r) != 3]  # arrow shafts
    assert len(runs) == 2
    assert all(math.isfinite(v) for lim in (ax.get_xlim(), ax.get_ylim()) for v in lim)


def test_an_error_bar_survives_a_missing_error():
    fig, ax = pp.subplots()
    ax.errorbar([1, 2], [1, 2], yerr=[0.5, NAN], capsize=0, color=RED)
    assert [len(s.runs) for s in red(fig)] == [1, 1, 1]  # one bar, two markers


@pytest.mark.parametrize("column", ["y1", "y2", "x"])
@known("ENG-07")
def test_bands_leave_a_gap(column):
    fig, ax = pp.subplots()
    cols = {"x": [0, 1, 2, 3, 4, 5], "y1": [1, 2, 3, 3, 2, 1], "y2": [0, 0, 1, 1, 0, 0]}
    cols[column] = [NAN if i == 3 else float(v) for i, v in enumerate(cols[column])]
    ax.fill_between(cols["x"], cols["y1"], cols["y2"], color=RED, alpha=1)
    runs = [sorted({round(x) for x, _ in run}) for run in outlines(ax, fig)]
    assert runs == [[0, 1, 2], [4, 5]]


def test_statistics_marks_drop_missing_values():
    fig, (ax, bx) = pp.subplots(1, 2)
    good = [1.0, 2.0, 3.0, 4.0, 5.0]
    for a, values in ((ax, good), (bx, [*good, NAN, INF, -INF])):
        a.boxplot([values], color=RED)
    shapes = red(fig)
    half = len(shapes) // 2
    for one, two in zip(shapes[:half], shapes[half:], strict=True):
        assert [data(ax, p) for p in one.points] == [
            pytest.approx(data(bx, p), abs=0.01) for p in two.points
        ]
    _, counts = pp.subplots()
    h = counts.hist([*good, NAN, INF, -INF], bins=5, density=True)
    assert sum(t * (b - a) for t, a, b in zip(h.y1, h.x0, h.x1, strict=True)) == pytest.approx(1)


@pytest.mark.parametrize(
    "values", [[1, 2, 3, NAN], pytest.param([5, 5, 5]), [5]], ids=["nan", "constant", "single"]
)
@known("ENG-16", "ACCURACY-V2")
def test_a_violin_never_vanishes(values):
    fig, ax = pp.subplots()
    ax.violinplot([values, [1, 2, 3]], color=RED)
    assert len(outlines(ax, fig)) >= 2
    assert ax.get_ylim()[0] <= min(values) <= ax.get_ylim()[1]


# -- values outside a scale's domain ------------------------------------------------------


@pytest.mark.parametrize("reversed_", [False, True], ids=["up", "down"])
@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: ax.bar([1], [100], color=RED),
        lambda ax: ax.hist([1] * 100, bins=[0.5, 1.5], color=RED),
        lambda ax: ax.stairs([100], [0.5, 1.5], fill=True, color=RED),
        lambda ax: ax.fill_between([0.5, 1.5], [100, 100], color=RED, alpha=1),
        lambda ax: ax.stackplot([0.5, 1.5], [100, 100], colors=[RED]),
        lambda ax: ax.stem([1], [100], color=RED, marker=None),
        lambda ax: ax.vlines([1], 0, 100, color=RED),
        lambda ax: ax.errorbar([1], [60], yerr=([70], [40]), capsize=0, marker=None, color=RED),
        lambda ax: ax.axhspan(0, 100, color=RED, alpha=1),
    ],
    ids=[
        "bar",
        "hist",
        "stairs",
        "fill_between",
        "stackplot",
        "stem",
        "vlines",
        "errorbar",
        "axhspan",
    ],
)
@known("ENG-03/AXS-08")
def test_shapes_reaching_zero_run_to_the_edge_of_a_log_axis(draw, reversed_):
    fig, ax = pp.subplots()
    ax.line([0.5, 1.5], [1, 100])
    draw(ax)
    ax.set(yscale="log", yinverted=reversed_)
    ends = [y for s in red(fig) for _, y in s.points]
    _, top, _, bottom = frame(ax)
    assert min(ends) <= bottom and max(ends) >= top
    hundred = page(ax, 1, 100)[1]
    edge = min(ends) if not reversed_ else max(ends)
    assert edge == pytest.approx(hundred, abs=0.05)
    zero = max(ends) if not reversed_ else min(ends)
    assert zero >= bottom - 0.01 if not reversed_ else zero <= top + 0.01


def test_points_outside_the_domain_are_gaps():
    fig, ax = pp.subplots()
    ax.line([1, 2, 3, 4, 5], [10, 100, 0, 20, 30], color=RED)
    ax.scatter([1, 2, 3], [-1, 0, 50], color=RED)
    ax.set(yscale="log")
    runs = outlines(ax, fig)
    assert [[round(x) for x, _ in run] for run in runs] == [[1, 2], [4, 5], [3]]
    ax.set(yscale="logit")
    ax._artists.clear()
    ax.line([1, 2, 3, 4, 5], [0.1, 0.9, 1.0, 0.5, 0.2], color=RED)
    assert [[round(x) for x, _ in run] for run in outlines(ax, fig)] == [[1, 2], [4, 5]]


def test_autoscaling_skips_values_outside_the_domain():
    _, ax = pp.subplots()
    ax.scatter([1, 2, 3], [-5, 10, 1000])
    ax.errorbar([1], [100], yerr=[200])
    ax.set(yscale="log", margin=0)
    assert ax.get_ylim() == pytest.approx((10, 1000))


# -- far away -------------------------------------------------------------------------------


@pytest.mark.parametrize("far", [1e3, 1e12, 1e30, -1e12])
def test_a_line_leaves_the_view_in_the_right_direction(far):
    fig, ax = pp.subplots()
    ax.line([0, 1, 2], [0, 1, far], color=RED)
    ax.set(ylim=(0, 2), xlim=(0, 2))
    points = [p for run in outlines(ax, fig) for p in run]
    assert points[0] == pytest.approx((0, 0), abs=0.01)
    assert any(p == pytest.approx((1, 1), abs=0.01) for p in points)
    x, y = next(p for p in points if p[0] > 0.999 and abs(p[1] - 1) > 0.5)
    assert (y - 1) * far > 0 and x == pytest.approx(1 + (y - 1) / (far - 1), abs=0.02)


@pytest.mark.parametrize(
    "draw",
    [
        pytest.param("ax.line([0, 1, 2], [0, 1, 1e9])", marks=known("ENG-02")),
        "ax.line([0, 1, 2], [0, 1, 1e300], linestyle='--')",
        pytest.param("ax.fill_between([0, 1, 2], [0, 1, 1e9])", marks=known("ENG-02")),
        pytest.param("ax.bar([0, 1], [1, 1e12])", marks=known("ENG-02")),
        pytest.param("ax.polygon([(0, 0), (1e12, 0), (0, 1e12)])", marks=known("ENG-02")),
        "ax.imshow([[1, 2], [3, 4]], extent=(0, 1e12, 0, 1e12))",
    ],
    ids=["line", "dashed", "band", "bar", "polygon", "image"],
)
def test_far_vertices_do_not_kill_the_process(draw):
    code = f"""if 1:
        import pyplotrs as pp
        fig, ax = pp.subplots(figsize=(100, 80))
        {draw}
        ax.set(xlim=(0, 2), ylim=(0, 2), aspect="auto")
        for fmt in ("png", "pdf", "svg"):
            fig.to_bytes(fmt, dpi=72)
    """
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr[-500:]


@known("ENG-02")
def test_a_huge_fill_value_does_not_hide_the_rest_of_the_line():
    fig, ax = pp.subplots(figsize=(100, 80))
    ax.line([0, 1, 2], [1, 1, 9.97e36], color=RED, linewidth=4)
    ax.set(ylim=(0, 2))
    rows = decode_png(fig.to_bytes("png", dpi=72))[2]
    x, y = page(ax, 0.5, 1)
    assert pixel(rows, int(x), int(y)) == RED


@known("ENG-01")
def test_simplification_keeps_the_peaks():
    n = 5000
    ys = [0.02 * math.sin(i / 3) for i in range(n)]
    for i in range(100, n, 250):
        ys[i] = 1.0
    fig, ax = pp.subplots()
    ax.line(range(n), ys, color=RED)
    xs = {round(x / 5) for run in outlines(ax, fig) for x, y in run if y > 0.99}
    assert xs == {i // 5 for i in range(100, n, 250)}


@known("ENG-01")
def test_simplification_keeps_a_path_that_turns_back():
    fig, ax = pp.subplots()
    ax.line([0, 0, 0, 1], [0, 1, 0, 0], color=RED)
    assert any(p == pytest.approx((0, 1), abs=0.01) for run in outlines(ax, fig) for p in run)


# -- one value, or none ------------------------------------------------------------------------

EMPTY = {
    "line": lambda ax, v: ax.line(v, v, marker="o"),
    "scatter": lambda ax, v: ax.scatter(v, v, c=v),
    "step": lambda ax, v: ax.step(v, v),
    "stem": lambda ax, v: ax.stem(v, v),
    "errorbar": lambda ax, v: ax.errorbar(v, v, yerr=1, xerr=1),
    "bar": lambda ax, v: ax.bar(v, v),
    "barh": lambda ax, v: ax.barh(v, v),
    "hist": lambda ax, v: ax.hist(v),
    "hist step": lambda ax, v: ax.hist(v, histtype="step"),
    "fill_between": lambda ax, v: ax.fill_between(v, v),
    "fill_betweenx": lambda ax, v: ax.fill_betweenx(v, v),
    "stackplot": lambda ax, v: ax.stackplot(v, v),
    "boxplot": lambda ax, v: ax.boxplot([v]),
    "violinplot": lambda ax, v: ax.violinplot([v]),
    "hist2d": lambda ax, v: ax.hist2d(v, v),
    "hexbin": lambda ax, v: ax.hexbin(v, v),
    "quiver": lambda ax, v: ax.quiver(v, v, v, v),
    "hlines": lambda ax, v: ax.hlines(v, 0, 1),
    "vlines": lambda ax, v: ax.vlines(v, 0, 1),
    "eventplot": lambda ax, v: ax.eventplot(v),
    "polygon": lambda ax, v: ax.polygon([(x, x) for x in v]),
}


@pytest.mark.parametrize(
    "values", [[], [3.0], [NAN], [3.0, 3.0]], ids=["empty", "one", "nan", "constant"]
)
@pytest.mark.parametrize("name", EMPTY)
def test_tiny_inputs_give_a_finite_drawing(name, values):
    fig, ax = pp.subplots()
    EMPTY[name](ax, values)
    svg = fig.to_bytes("svg").decode()
    assert "nan" not in svg.partition("</defs>")[2].lower() and '"inf' not in svg
    lo, hi = ax.get_ylim()
    assert math.isfinite(lo) and math.isfinite(hi) and lo != hi
    fig.to_bytes("png", dpi=50)


def test_a_single_bar_is_drawn_whole():
    fig, ax = pp.subplots()
    ax.bar([5], [2], color=RED)
    assert box(ax, red(fig)[0]) == pytest.approx((4.7, 0, 5.3, 2), abs=0.01)
