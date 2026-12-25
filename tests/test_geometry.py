"""Every mark's vertices, read back from the drawing, against a closed form."""

import math

import pytest

import pyplotrs as pp

from .drawn import RED, data, frame, page, red, shapes, texts

X, Y = [1.0, 2.0, 4.0, 8.0], [3.0, 1.0, 5.0, 2.0]
TOP = [y + 1 for y in Y]


def path(*points):
    return list(points)


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def dots(xs, ys):
    return [[p] for p in zip(xs, ys, strict=True)]


#: name: (what to draw, its subpaths). A vertex is ``(x, y)`` in data units, or
#: ``(x, y, dx, dy)`` with an offset in points.
MARKS = {
    "line": (lambda ax: ax.line(X, Y, color=RED), [list(zip(X, Y, strict=True))]),
    "scatter": (lambda ax: ax.scatter(X, Y, color=RED), dots(X, Y)),
    "step pre": (
        lambda ax: ax.step(X, Y, color=RED),
        [path((1, 3), (1, 1), (2, 1), (2, 5), (4, 5), (4, 2), (8, 2))],
    ),
    "step post": (
        lambda ax: ax.step(X, Y, where="post", color=RED),
        [path((1, 3), (2, 3), (2, 1), (4, 1), (4, 5), (8, 5), (8, 2))],
    ),
    "step mid": (
        lambda ax: ax.step(X, Y, where="mid", color=RED),
        [path((1, 3), (1.5, 3), (1.5, 1), (3, 1), (3, 5), (6, 5), (6, 2), (8, 2))],
    ),
    "stairs": (
        lambda ax: ax.stairs([3, 1, 5], X, baseline=0.5, color=RED),
        [path((1, 0.5), (1, 3), (2, 3), (2, 1), (4, 1), (4, 5), (8, 5), (8, 0.5))],
    ),
    "stairs open": (
        lambda ax: ax.stairs([3, 1, 5], X, baseline=None, color=RED),
        [path((1, 3), (2, 3), (2, 1), (4, 1), (4, 5), (8, 5))],
    ),
    "stairs fill": (
        lambda ax: ax.stairs([3, 1, 5], X, baseline=0.5, fill=True, color=RED),
        [rect(1, 0.5, 2, 3), rect(2, 0.5, 4, 1), rect(4, 0.5, 8, 5)],
    ),
    "stem": (
        lambda ax: ax.stem(X, Y, bottom=0.5, color=RED),
        [
            *(path((x, 0.5), (x, y)) for x, y in zip(X, Y, strict=True)),
            path((1, 0.5), (8, 0.5)),
            *dots(X, Y),
        ],
    ),
    "errorbar": (
        lambda ax: ax.errorbar(
            [2, 4], [3, 5], yerr=([1, 2], [3, 4]), xerr=[0.5, 1], capsize=3, color=RED
        ),
        [
            path((2, 2), (2, 6)),
            path((4, 3), (4, 9)),
            path((1.5, 3), (2.5, 3)),
            path((3, 5), (5, 5)),
            *(path((x, y, -3, 0), (x, y, 3, 0)) for x, y in ((2, 2), (2, 6), (4, 3), (4, 9))),
            *(path((x, y, 0, -3), (x, y, 0, 3)) for x, y in ((1.5, 3), (2.5, 3), (3, 5), (5, 5))),
            *dots([2, 4], [3, 5]),
        ],
    ),
    "bar": (
        lambda ax: ax.bar([2, 4], [3, 5], width=1, bottom=[1, 2], color=RED),
        [rect(1.5, 1, 2.5, 4), rect(3.5, 2, 4.5, 7)],
    ),
    "barh": (
        lambda ax: ax.barh([2, 4], [3, 5], height=1, left=[1, 2], color=RED),
        [rect(1, 1.5, 4, 2.5), rect(2, 3.5, 7, 4.5)],
    ),
    "fill_between": (
        lambda ax: ax.fill_between(X, Y, TOP, color=RED, alpha=1),
        [[*zip(X, Y, strict=True), *zip(X, TOP, strict=True)]],
    ),
    "fill_betweenx": (
        lambda ax: ax.fill_betweenx(X, Y, 0.95, color=RED, alpha=1),
        [[*zip(Y, X, strict=True), *((0.95, x) for x in X)]],
    ),
    "hlines": (
        lambda ax: ax.hlines([2, 3], [1, 2], 5, color=RED),
        [path((1, 2), (5, 2)), path((2, 3), (5, 3))],
    ),
    "vlines": (
        lambda ax: ax.vlines([2, 3], [1, 2], 5, color=RED),
        [path((2, 1), (2, 5)), path((3, 2), (3, 5))],
    ),
    "polygon": (
        lambda ax: ax.polygon([(1, 2), (5, 3), (2, 6)], facecolor=RED),
        [path((1, 2), (5, 3), (2, 6))],
    ),
    "polygon dashed": (
        lambda ax: ax.polygon([(1, 2), (5, 3), (2, 6)], edgecolor=RED, linestyle="--"),
        [path((1, 2), (5, 3), (2, 6))],
    ),
    "rectangle": (
        lambda ax: ax.rectangle((3, 1), 2, 1, angle=90, facecolor=RED),
        [path((3, 1), (3, 3), (2, 3), (2, 1))],
    ),
    "boxplot": (
        # Quartiles 2.25, 3.5 and 4.75; 20 lies past the upper fence at 8.5.
        lambda ax: ax.boxplot([[20, 5, 3, 1, 4, 2]], positions=[3], widths=2, color=RED),
        [
            rect(2, 2.25, 4, 4.75),
            path((2, 3.5), (4, 3.5)),
            path((3, 2.25), (3, 1)),
            path((3, 4.75), (3, 5)),
            path((2.5, 1), (3.5, 1)),
            path((2.5, 5), (3.5, 5)),
            [(3, 20)],
        ],
    ),
    "boxplot horizontal": (
        lambda ax: ax.boxplot(
            [[1, 2, 3, 4, 5]], positions=[3], widths=2, color=RED, vertical=False
        ),
        [
            rect(2, 2, 4, 4),
            path((3, 2), (3, 4)),
            path((2, 3), (1, 3)),
            path((4, 3), (5, 3)),
            path((1, 2.5), (1, 3.5)),
            path((5, 2.5), (5, 3.5)),
        ],
    ),
}

VIEWS = {
    "linear": {},
    "reversed": {"xinverted": True, "yinverted": True},
    "log": {"xscale": "log", "yscale": "log"},
    "log reversed": {"xscale": "log", "yscale": "log", "xlim": (30, 0.2), "ylim": (30, 0.2)},
    "symlog": {"xscale": pp.scales.Symlog(2), "yscale": pp.scales.Symlog(3)},
    "zoomed": {"xlim": (0.9, 9), "ylim": (0.4, 21)},
}


def near(*v):
    return pytest.approx(v, abs=0.02)


def same_points(got, want, tol=0.06):
    """Whether two outlines have the same corners, in any order."""
    near = [[math.dist(g, w) <= tol for w in want] for g in got]
    return all(map(any, near)) and all(map(any, zip(*near, strict=True)))


def assert_outlines(ax, fig, want):
    """The red subpaths of ``fig`` are exactly those in ``want``."""
    got = [run for s in red(fig) for run in s.runs]
    for run in want:
        corners = []
        for x, y, *offset in run:
            px, py = page(ax, x, y)
            dx, dy = offset or (0, 0)
            corners.append((px + dx, py + dy))
        match = next((g for g in got if same_points(g, corners)), None)
        assert match, f"{run} is not drawn"
        got.remove(match)
    assert not got, f"unexpected {got}"


@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize("name", MARKS)
def test_vertices(name, view):
    draw, want = MARKS[name]
    fig, ax = pp.subplots()
    draw(ax)
    ax.set(**VIEWS[view])
    assert_outlines(ax, fig, want)


# -- marks whose base is zero, or that are drawn in points or fractions ------------------


@pytest.mark.parametrize("view", ["linear", "reversed", "symlog"])
@pytest.mark.parametrize(
    ("draw", "want"),
    [
        (lambda ax: ax.bar([1, 2], [3, -4], width=1, color=RED), [(1, 0, 3), (2, 0, -4)]),
        (lambda ax: ax.stairs([3, -4], [0.5, 1.5, 2.5], fill=True, color=RED), None),
        (
            lambda ax: ax.hist([1, 1, 1, 2, 2], bins=[0.5, 1.5, 2.5], color=RED),
            [(1, 0, 3), (2, 0, 2)],
        ),
        (
            lambda ax: ax.hist([1, 1, 1, 2, 2], 2, range=(0.5, 2.5), density=True, color=RED),
            [(1, 0, 0.6), (2, 0, 0.4)],
        ),
        (
            lambda ax: ax.hist([1, 1, 1, 2, 2], [0.5, 1.5, 2.5], cumulative=True, color=RED),
            [(1, 0, 3), (2, 0, 5)],
        ),
        (
            lambda ax: ax.hist(
                [0, 1, 1, 5], [0.5, 1.5, 2.5], density=True, cumulative=True, color=RED
            ),
            [(1, 0, 1), (2, 0, 1)],
        ),
    ],
    ids=["bar", "stairs", "hist", "hist density", "hist cumulative", "hist cdf"],
)
def test_bars_stand_on_zero(draw, want, view):
    fig, ax = pp.subplots()
    draw(ax)
    ax.set(**VIEWS[view])
    want = want or [(1, 0, 3), (2, 0, -4)]
    assert_outlines(ax, fig, [rect(x - 0.5, base, x + 0.5, top) for x, base, top in want])


def test_step_histogram_outlines_the_same_bins():
    fig, ax = pp.subplots()
    ax.hist([1, 1, 1, 2, 2], [0.5, 1.5, 2.5], histtype="step", color=RED)
    assert_outlines(ax, fig, [path((0.5, 0), (0.5, 3), (1.5, 3), (1.5, 2), (2.5, 2), (2.5, 0))])


def test_stacked_areas_stand_on_each_other():
    fig, ax = pp.subplots()
    ax.stackplot([0, 1, 2], [1, 2, 1], [3, 1, 2], [1, 1, 1], colors=["b", RED, "g"])
    assert_outlines(ax, fig, [[(0, 1), (1, 2), (2, 1), (0, 4), (1, 3), (2, 3)]])
    assert ax.get_ylim()[0] == 0.0
    assert ax.get_ylim()[1] > 5.0


def test_event_rows_sit_at_their_offsets():
    fig, (ax, bx) = pp.subplots(1, 2)
    ax.eventplot([[1, 2], [3]], lineoffsets=2, linelengths=1, colors=RED)
    rows = [path((1, -0.5), (1, 0.5)), path((2, -0.5), (2, 0.5)), path((3, 1.5), (3, 2.5))]
    assert_outlines(ax, fig, rows)
    ax._artists.clear()
    bx.eventplot([[1, 2], [3]], orientation="vertical", lineoffsets=2, linelengths=1, colors=RED)
    assert_outlines(bx, fig, [[(y, x) for x, y in row] for row in rows])


@pytest.mark.parametrize("view", ["linear", "reversed", "log"])
def test_guides_span_the_plot(view):
    fig, ax = pp.subplots()
    ax.scatter([1, 10], [2, 20])
    ax.set(**VIEWS[view])

    def drawn(add):
        art = add()
        shape = red(fig)[0].bounds
        ax._artists.remove(art)
        return shape

    left, top, right, bottom = frame(ax_rendered(fig, ax))
    w, h = right - left, bottom - top
    (x, y), (x2, y2) = page(ax, 3, 5), page(ax, 6, 9)
    assert drawn(lambda: ax.axhline(5, xmin=0.25, xmax=0.5, color=RED)) == near(
        left + w / 4, y, left + w / 2, y
    )
    assert drawn(lambda: ax.axvline(3, ymin=0.25, ymax=0.5, color=RED)) == near(
        x, bottom - h / 2, x, bottom - h / 4
    )
    lo, hi = sorted((y, y2))
    assert drawn(lambda: ax.axhspan(9, 5, color=RED, alpha=1)) == near(left, lo, right, hi)
    lo, hi = sorted((x, x2))
    assert drawn(lambda: ax.axvspan(3, 6, color=RED, alpha=1)) == near(lo, top, hi, bottom)


def ax_rendered(fig, ax):
    fig.to_bytes("svg")
    return ax


@pytest.mark.parametrize("kwargs", [{"xy2": (3, 5)}, {"slope": 1.5}], ids=["two points", "slope"])
def test_axline_runs_through_its_points_and_past_the_plot(kwargs):
    fig, ax = pp.subplots()
    ax.axline((1, 2), **kwargs, color=RED)
    ax.set(xlim=(0, 4), ylim=(0, 6))
    (a, b) = red(fig)[0].points
    for p in ((1, 2), (3, 5)):
        px, py = page(ax, *p)
        along = (px - a[0]) / (b[0] - a[0])
        assert a[1] + along * (b[1] - a[1]) == pytest.approx(py, abs=0.05)
    left, top, right, bottom = frame(ax)
    assert min(a[0], b[0]) <= left + 0.01 or max(a[1], b[1]) >= bottom - 0.01
    assert max(a[0], b[0]) >= right - 0.01 or min(a[1], b[1]) <= top + 0.01


@pytest.mark.parametrize("view", ["linear", "reversed", "log"])
@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: ax.quiver([1, 4], [2, 3], [2, -1], [1, 2.5], scale=2, color=RED),
        lambda ax: (ax.arrow(1, 2, 4, 2, color=RED), ax.arrow(4, 3, -2, 5, color=RED)),
    ],
    ids=["quiver", "arrow"],
)
def test_arrows_run_from_tail_to_tip(draw, view):
    fig, ax = pp.subplots()
    draw(ax)
    ax.set(**VIEWS[view])
    shafts = [s for s in red(fig) if s.stroke]
    heads = [s for s in red(fig) if s.fill]
    ends = [((1, 2), (5, 4)), ((4, 3), (2, 8))]
    for shaft, head, (tail, tip) in zip(shafts, heads, ends, strict=True):
        tail, tip = page(ax, *tail), page(ax, *tip)
        assert shaft.points[0] == pytest.approx(tail, abs=0.05)
        assert head.points[0] == pytest.approx(tip, abs=0.05)
        a, b = head.points[1:3]
        base = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        assert shaft.points[1] == pytest.approx(base, abs=0.05)
        # The head points the way the arrow does.
        dot = (tip[0] - base[0]) * (tip[0] - tail[0]) + (tip[1] - base[1]) * (tip[1] - tail[1])
        assert dot == pytest.approx(math.dist(tip, base) * math.dist(tip, tail), rel=1e-3)


def test_ellipses_follow_their_equation():
    fig, ax = pp.subplots()
    ax.ellipse((2, 1), 4, 2, angle=30, facecolor=RED)
    ax.set(aspect="equal")
    outline = red(fig)[0].points
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    (ox, oy), (ux, _) = page(ax, 2, 1), page(ax, 3, 1)
    unit = ux - ox  # points per data unit, the same on both axes
    for px, py in outline:
        dx, dy = (px - ox) / unit, (oy - py) / unit
        r = ((dx * c + dy * s) / 2) ** 2 + (dy * c - dx * s) ** 2
        assert r == pytest.approx(1, abs=0.01)
    assert len(outline) >= 60
    ax._artists.clear()
    ax.circle((2, 1), 1.5, facecolor=RED)
    assert {round(math.dist(p, page(ax, 2, 1)) / unit_of(ax), 2) for p in red(fig)[0].points} == {
        1.5
    }


def unit_of(ax):
    return page(ax, 1, 0)[0] - page(ax, 0, 0)[0]


@pytest.mark.parametrize("angle", ["/", "\\", "-", "|", "x", "+"])
def test_hatching_stays_inside_its_bar(angle):
    fig, ax = pp.subplots()
    ax.bar([1], [2], color="w", edgecolor=RED, hatch=angle)
    outline, hatch = red(fig)[0], red(fig)[1:]
    left, top, right, bottom = outline.bounds
    runs = [run for s in hatch for run in s.runs]
    assert len(runs) > 3 and all(s.width >= 0.3 for s in hatch)
    slopes = {round(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180) for a, b in runs}
    want = {"/": {135}, "\\": {45}, "-": {0}, "|": {90}, "x": {45, 135}, "+": {0, 90}}
    assert slopes == want[angle]
    # The lines are evenly spaced and leave no corner of the bar empty.
    for corner in ((left, top), (right, top), (left, bottom), (right, bottom)):
        away = [
            abs((b[0] - a[0]) * (corner[1] - a[1]) - (b[1] - a[1]) * (corner[0] - a[0]))
            / math.dist(a, b)
            for a, b in runs
        ]
        assert min(away) < 6.05
    if angle in "-|+":  # diagonals are cut by a clip region
        for x, y in (p for run in runs for p in run):
            assert left - 0.01 <= x <= right + 0.01 and top - 0.01 <= y <= bottom + 0.01


def test_violins_trace_their_density():
    values = [1.0, 2.0, 2.5, 4.0, 7.0]
    fig, ax = pp.subplots()
    ax.violinplot(
        [values, [v + 1 for v in values]], positions=[1, 2], widths=0.8, bandwidth=0.5, color=RED
    )
    bodies = [s for s in red(fig) if s.stroke]
    assert len(bodies) == 2

    def density(y):
        return sum(math.exp(-(((y - v) / 0.5) ** 2) / 2) for v in values)

    peak = max(density(1 + 6 * i / 2000) for i in range(2001))
    for center, shift, body in zip((1, 2), (0, 1), bodies, strict=True):
        pts = [data(ax, p) for p in body.points]
        assert min(y for _, y in pts) == pytest.approx(1 + shift, abs=0.02)
        assert max(y for _, y in pts) == pytest.approx(7 + shift, abs=0.02)
        for x, y in pts:
            assert abs(x - center) == pytest.approx(0.4 * density(y - shift) / peak, abs=0.02)


@pytest.mark.parametrize("counterclock", [True, False])
def test_pie_wedges_take_their_share_in_order(counterclock):
    fig, ax = pp.subplots()
    sizes = [1, 3, 4]
    ax.pie(sizes, colors=["b", RED, "g"], startangle=30, counterclock=counterclock)
    sign = 1 if counterclock else -1
    (wedge,) = [s for s in red(fig) if s.fill]
    center, r = page(ax, 0, 0), unit_of(ax)
    rim = [p for p in wedge.points if math.dist(p, center) > r / 2]
    assert center == pytest.approx(wedge.points[0], abs=0.05)
    assert [math.dist(p, center) for p in rim] == pytest.approx([r] * len(rim), abs=0.05)
    angles = [math.degrees(math.atan2(center[1] - y, x - center[0])) - 30 for x, y in rim]
    swept = [sign * a % 360 for a in angles]
    assert min(swept) == pytest.approx(360 * 1 / 8, abs=0.1)
    assert max(swept) == pytest.approx(360 * 4 / 8, abs=0.1)


def test_streamlines_follow_the_field():
    n = 21
    axis = [-1 + 2 * i / (n - 1) for i in range(n)]
    fig, ax = pp.subplots()
    u, v = [[-y for _ in axis] for y in axis], [[x for x in axis] for _ in axis]
    ax.streamplot(axis, axis, u, v, color=RED)
    lines = [[data(ax, p) for p in s.points] for s in red(fig) if s.stroke]
    heads = [s.points for s in red(fig) if s.fill]
    assert len(lines) > 5
    for line in lines:  # a rotation has circles for streamlines
        radii = [math.hypot(x, y) for x, y in line]
        assert max(radii) - min(radii) < 0.02
    for tip, a, b in heads:  # and turns counterclockwise
        (x, y), (bx, by) = data(ax, tip), data(ax, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
        assert bx * (y - by) - by * (x - bx) > 0
    ax._artists.clear()
    ax.streamplot(axis, axis, u, v, color=RED, arrows=False)
    assert not [s for s in red(fig) if s.fill]


# -- text and annotations --------------------------------------------------------------------


@pytest.mark.parametrize("va", ["baseline", "top", "center", "bottom"])
@pytest.mark.parametrize("ha", ["left", "center", "right"])
def test_text_is_aligned_to_its_point(ha, va):
    fig, ax = pp.subplots()
    ax.set(xlim=(0, 10), ylim=(0, 10))
    ax.text(3, 4, "Rgb", ha=ha, va=va, size=20)
    ax.text(0.5, 0.25, "Axes", ha=ha, va=va, size=20, coords="axes")
    at = dict(texts(fig))
    left, top, right, bottom = frame(ax)
    middle = ((left + right) / 2, bottom - (bottom - top) / 4)
    for s, (x, y) in (("Rgb", page(ax, 3, 4)), ("Axes", middle)):
        e = fig._render().measure(s, 20)
        dx = {"left": 0, "center": -e.width / 2, "right": -e.width}[ha]
        dy = {
            "baseline": 0,
            "top": e.ascent,
            "center": (e.ascent - e.depth) / 2,
            "bottom": -e.depth,
        }[va]
        assert at[s] == near(x + dx, y + dy)


@pytest.mark.parametrize("va", ["center", "top", "bottom", "baseline"])
@pytest.mark.parametrize("ha", ["left", "center", "right"])
def test_annotation_arrow_points_from_the_text_to_the_target(ha, va):
    fig, ax = pp.subplots()
    ax.set(xlim=(0, 10), ylim=(0, 10))
    ax.annotate("peak", (2, 3), (7, 8), ha=ha, va=va)
    head = next(s for s in shapes(fig) if s.fill and len(s.points) == 3)
    shaft = next(
        s for s in shapes(fig) if s.stroke and s.points[1] != s.points[0] and near_tip(s, head)
    )
    target, (x, y) = page(ax, 2, 3), dict(texts(fig))["peak"]
    assert head.points[0] == near(*target)
    start = shaft.points[0]
    e = fig._render().measure("peak", ax.theme.axis_label_size)
    label = (x + e.width / 2, y - (e.ascent - e.depth) / 2)
    # It starts on the box around the text, on the line to its center.
    out = max(
        abs(start[0] - label[0]) / (e.width / 2 + 2), abs(start[1] - label[1]) / (e.height / 2 + 2)
    )
    assert out == pytest.approx(1, abs=0.02)
    across = (start[0] - label[0]) * (target[1] - label[1]) - (start[1] - label[1]) * (
        target[0] - label[0]
    )
    assert across == pytest.approx(0, abs=5)
    ax._artists.clear()
    ax.annotate("no arrow", (2, 3))
    assert not [s for s in shapes(fig) if s.fill and len(s.points) == 3]


def near_tip(shaft, head):
    a, b = head.points[1:]
    return math.dist(shaft.points[-1], ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)) < 0.05


@pytest.mark.parametrize("loc", ["lower right", "lower left", "upper right", "upper left", (1, 2)])
def test_scalebar_is_as_long_as_it_says(loc):
    fig, ax = pp.subplots()
    ax.set(xlim=(0, 10), ylim=(0, 10))
    ax.scalebar(2, 3, xlabel="2 s", ylabel="3 mV", loc=loc, color=RED, pad=6)
    left, top, right, bottom = red(fig)[0].bounds
    (x0, y0), (x1, y1) = page(ax, 0, 0), page(ax, 2, 3)
    assert (right - left, bottom - top) == near(x1 - x0, y0 - y1)
    fl, ft, fr, fb = frame(ax)
    if isinstance(loc, tuple):
        assert (left, bottom) == near(*page(ax, *loc))
        return
    vertical, horizontal = loc.split()
    at = dict(texts(fig))
    # Bars and labels hug the corner, the labels between the bars and the edge.
    assert (
        (fr - 40 < right < at["3 mV"][0] < fr)
        if horizontal == "right"
        else (fl <= at["3 mV"][0] < left < fl + 40)
    )
    assert (
        (ft < at["2 s"][1] < top < ft + 40)
        if vertical == "upper"
        else (fb - 40 < bottom < at["2 s"][1] < fb)
    )


def test_bracket_joins_its_groups():
    fig, ax = pp.subplots()
    ax.bar(["a", "b", "c"], [1, 2, 1])
    b = ax.bracket("a", "c", 0.03, color=RED, tip=5)
    (line,) = red(fig)
    (x0, y), (x1, _) = page(ax, 0, b.y), page(ax, 2, b.y)
    assert same_points(line.points, [(x0, y + 5), (x0, y), (x1, y), (x1, y + 5)])
    x, base = dict(texts(fig))["*"]
    width = fig._render().measure("*", ax.theme.tick_label_size).width
    assert x + width / 2 == pytest.approx((x0 + x1) / 2, abs=0.02)
    assert base < y


def test_outliers_stand_over_their_own_box():
    fig, ax = pp.subplots()
    # Quartiles 1 and 5 and a median near the top: the fences are at -5 and 11.
    skewed = [1, 1, 1, 4.5, 5, 5, 5]
    ax.boxplot([[*skewed, -4.5, 10.5], [*skewed, -5.5, 12]], positions=[1, 4], color=RED)
    dots = [data(ax, s.points[0]) for s in red(fig) if s.kind == "marker"]
    assert dots == [near(4, -5.5), near(4, 12)]
    boxes = [s for s in red(fig) if len(s.points) == 4]
    assert boxes and all(s.stroke == RED for s in boxes)
    assert all(
        40 < s.fill[3] < 90 for s in shapes(fig) if s.fill and s.clipped and len(s.points) == 4
    )
    assert all(s.stroke == RED and s.fill is None for s in red(fig) if s.kind == "marker")


def test_marker_edges():
    fig, ax = pp.subplots()
    ax.scatter([1], [1], color="b", edgecolor=RED, size=9)
    (dot,) = red(fig)
    assert dot.fill == (0, 0, 255, 255) and dot.stroke == RED and dot.width > 0


@pytest.mark.parametrize("counterclock", [True, False])
def test_pie_text_stands_in_the_middle_of_its_wedge(counterclock):
    fig, ax = pp.subplots()
    sizes = [0.1, 0.2, 0.1]  # shares of their sum, which need not be 1
    ax.pie(sizes, labels=list("abc"), autopct="{:.0f}%", startangle=20, counterclock=counterclock)
    drawn, measure, size = texts(fig), fig._render().measure, ax.theme.tick_label_size
    center, r = page(ax, 0, 0), unit_of(ax)
    start, sign = 20, 1 if counterclock else -1
    assert [s for s, _ in drawn] == ["a", "25%", "b", "50%", "c", "25%"]
    for i, share in enumerate((90, 180, 90)):
        middle = math.radians(start + sign * share / 2)
        for j, distance in ((2 * i, 1.1), (2 * i + 1, 0.6)):
            s, (x, y) = drawn[j]
            e = measure(s, size)
            anchor = {0.6: 0.5}.get(
                distance, 0.5 - 0.5 * (math.cos(middle) > 0.1) + 0.5 * (math.cos(middle) < -0.1)
            )
            at = (x + anchor * e.width, y - (e.ascent - e.depth) / 2)
            want = (
                center[0] + distance * r * math.cos(middle),
                center[1] - distance * r * math.sin(middle),
            )
            assert at == pytest.approx(want, abs=0.1), s
        start += sign * share


@pytest.mark.parametrize(
    "styles", [("dashed", "--"), ("dotted", ":"), ("dashdot", "-."), ("solid", "-")]
)
def test_dash_patterns(styles):
    seen = []
    for style in styles:
        fig, ax = pp.subplots()
        ax.line([0, 1], [0, 1], color=RED, linestyle=style)
        seen.append(red(fig)[0].dash or [])
    dash, same = seen
    assert dash == same and len(dash) == {"dashdot": 4, "solid": 0}.get(styles[0], 2)
    if styles[0] == "dashdot":  # dash, gap, dot, gap
        assert dash[0] > dash[1] == dash[3] > dash[2]
    elif dash:
        assert (dash[0] > dash[1]) == (styles[0] == "dashed")


def test_arrow_heads_are_symmetric():
    fig, ax = pp.subplots()
    ax.arrow(0, 0, 3, 1, color=RED)
    (shaft,), (head,) = ([s.points for s in red(fig) if bool(s.fill) == f] for f in (False, True))
    tip, a, b = head[:3]
    assert math.dist(tip, a) == pytest.approx(math.dist(tip, b), abs=0.02) and math.dist(a, b) > 3
    middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    assert middle == pytest.approx(shaft[-1], abs=0.02)


def test_a_pie_shows_its_whole_radius():
    fig, ax = pp.subplots()
    ax.pie([1, 2], radius=3, colors=[RED, RED])
    left, top, right, bottom = frame(ax_rendered(fig, ax))
    bounds = [s.bounds for s in red(fig)]
    assert max(b[2] for b in bounds) - min(b[0] for b in bounds) == pytest.approx(
        6 * unit_of(ax), abs=0.02
    )
    assert min(b[0] for b in bounds) > left and max(b[3] for b in bounds) < bottom
    assert min(b[1] for b in bounds) > top and max(b[2] for b in bounds) < right


def test_streamplot_takes_the_grid_as_coordinates_or_as_a_mesh():
    xs, ys = [0.0, 1.0, 2.0], [5.0, 7.0]
    u, v = [[1.0] * 3] * 2, [[0.5] * 3] * 2

    def drawn(x, y):
        fig, ax = pp.subplots()
        ax.streamplot(x, y, u, v)
        return fig.to_bytes("svg"), ax.get_ylim()

    svg, (lo, hi) = drawn(xs, ys)
    assert 4.5 < lo < hi < 7.5
    assert drawn([xs, xs], [[y] * 3 for y in ys])[0] == svg


def test_pie_percentages_contrast_with_their_wedge():
    _, ax = pp.subplots()
    ax.pie([1, 2], colors=["navy", "#eee"], autopct="{:.0f}%")
    assert [t.color for t in ax._artists if hasattr(t, "text")] == [
        (255, 255, 255, 255),
        (0, 0, 0, 255),
    ]
