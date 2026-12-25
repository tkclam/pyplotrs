"""Images, meshes, contours and binned counts land in the right place and color."""

import bisect
import math
import random
from itertools import pairwise

import pytest

import pyplotrs as pp

from .conftest import decode_png, known, pixel
from .drawn import RED, box, data, marks, outlines, page, red

GRID = [[0.0, 1.0, 2.0], [3.0, 4.0, 5.0]]
LOG = {"xscale": "log"}


def color_at(ax, rows, x, y):
    """The painted color at the data point ``(x, y)`` of a 144 dpi PNG."""
    px, py = page(ax, x, y)
    return pixel(rows, int(px * 2), int(py * 2))[:3]


def rendered(fig):
    return decode_png(fig.to_bytes("png", dpi=144))[2]


def assert_cells(fig, ax, cells, cmap="viridis", vmin=0.0, vmax=5.0, tol=3):
    """Each ``(x, y, value)`` is painted in the color of its value."""
    rows, cm = rendered(fig), pp.colormaps.get(cmap)
    for x, y, v in cells:
        want = cm((v - vmin) / (vmax - vmin))[:3]
        assert color_at(ax, rows, x, y) == pytest.approx(want, abs=tol), (x, y, v)


# -- images and meshes -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "flip", [{}, {"xinverted": True}, {"yinverted": False}, {"xlim": (0.5, 2.5)}]
)
@pytest.mark.parametrize("origin", ["upper", "lower"])
def test_image_cells_sit_on_their_indices(origin, flip):
    fig, ax = pp.subplots()
    ax.imshow(GRID, origin=origin)
    ax.set(**flip)
    cells = [(c, r, v) for r, row in enumerate(GRID) for c, v in enumerate(row)]
    assert_cells(fig, ax, [c for c in cells if "xlim" not in flip or c[0] > 0])
    if "yinverted" not in flip:  # the first row is on top, or at the bottom
        assert (page(ax, 0, 0)[1] < page(ax, 0, 1)[1]) == (origin == "upper")


@pytest.mark.parametrize(
    ("extent", "first"),
    [((0, 6, 0, 4), (1, 3)), ((6, 0, 0, 4), (5, 3)), ((0, 6, 4, 0), (1, 1))],
)
def test_an_extent_places_the_corners(extent, first):
    """Row 0 is at the fourth value, column 0 at the first."""
    fig, ax = pp.subplots()
    ax.imshow(GRID, extent=extent)
    x, y = first
    assert_cells(fig, ax, [(x, y, 0.0), (6 - x, y, 2.0), (x, 4 - y, 3.0), (6 - x, 4 - y, 5.0)])


@pytest.mark.parametrize("kind", ["ints", "floats", "rgba"])
def test_rgb_images_keep_their_colors(kind):
    colors = [[(255, 0, 0), (0, 255, 0)], [(0, 0, 255), (255, 255, 0)]]
    given = colors
    if kind == "floats":
        given = [[tuple(v / 255 for v in c) for c in row] for row in colors]
    elif kind == "rgba":
        given = [[(*c, 255) for c in row] for row in colors]
    fig, ax = pp.subplots()
    ax.imshow(given)
    rows = rendered(fig)
    for r in range(2):
        for c in range(2):
            assert color_at(ax, rows, c, r) == colors[r][c]


def test_missing_and_masked_cells_are_transparent():
    fig, ax = pp.subplots()
    ax.imshow([[0.0, math.nan], [math.nan, 5.0]])
    rows = rendered(fig)
    assert color_at(ax, rows, 1, 0) == color_at(ax, rows, 0, 1) == (255, 255, 255)
    assert_cells(fig, ax, [(0, 0, 0.0), (1, 1, 5.0)])


@pytest.mark.parametrize(
    ("args", "centers"),
    [
        ((GRID,), ([0, 1, 2], [0, 1])),
        (([10, 20, 30], [5, 7], GRID), ([10, 20, 30], [5, 7])),
        (([0, 1, 2, 3], [0, 2, 4], GRID), ([0.5, 1.5, 2.5], [1, 3])),
        (([0, 1, 4, 10], [0, 1, 9], GRID), ([0.5, 2.5, 7], [0.5, 5])),
        (([1, 2, 6], [0, 5], GRID), ([1, 2, 6], [0, 5])),
    ],
    ids=["indices", "centers", "edges", "uneven edges", "uneven centers"],
)
@pytest.mark.parametrize("reverse", [False, True])
def test_mesh_cells_cover_their_coordinates(args, centers, reverse):
    fig, ax = pp.subplots()
    ax.pcolormesh(*args)
    ax.set(xinverted=reverse, yinverted=reverse)
    cells = [(x, y, GRID[r][c]) for r, y in enumerate(centers[1]) for c, x in enumerate(centers[0])]
    assert_cells(fig, ax, cells)


def test_mesh_edges_meet_where_they_should():
    fig, ax = pp.subplots()
    ax.pcolormesh([1, 2, 10], [0, 3, 4], [[1, 2], [3, 4]], edgecolor=RED)
    ax.set(xscale="log")
    want = [(x0, y0, x1, y1) for y0, y1 in ((0, 3), (3, 4)) for x0, x1 in ((1, 2), (2, 10))]
    assert [box(ax, s) for s in red(fig)] == [pytest.approx(w, abs=0.02) for w in want]


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("mark", ["pcolormesh", "imshow", "hist2d", "contourf"])
def test_fields_follow_a_log_axis(mark, when, request):
    """Six columns with edges 1, 11, ..., 61: on a log axis the first one takes
    more than half of the width."""
    if mark != "pcolormesh" or when == "after":
        request.applymarker(known("ENG-05/AXS-09/VIS-02/VIS-03"))
    fig, ax = pp.subplots()
    if when == "before":
        ax.set(xscale="log")
    edges = [1 + 10 * i for i in range(7)]
    if mark == "pcolormesh":
        ax.pcolormesh(edges, [0, 1], [list(range(6))])
    elif mark == "imshow":
        ax.imshow([list(range(6))], extent=(1, 61, 0, 1), aspect="auto")
    elif mark == "hist2d":
        points = [6 + 10 * i for i in range(6) for _ in range(i)]
        ax.hist2d(points, [0.5] * 15, bins=(6, 1), range=((1, 61), (0, 1)))
    else:
        ax.contourf(edges, [0, 1], [[(e - 1) / 10 for e in edges]] * 2, levels=list(range(7)))
    if when == "after":
        ax.set(xscale="log")
    if mark == "contourf":  # bands take the colors at sixths of the map, plus half
        assert_cells(fig, ax, [(4 + 10 * i, 0.5, i + 0.5) for i in range(6)], vmax=6.0)
    else:
        assert_cells(fig, ax, [(x, 0.5, i) for i in range(6) for x in (4 + 10 * i, 9 + 10 * i)])


@known("ENG-06")
@pytest.mark.parametrize("mark", ["pcolormesh", "contour", "contourf"])
def test_curved_grids_are_followed(mark):
    """A quarter ring from radius 1 to 2."""
    n = 17
    angles = [math.pi / 2 * i / (n - 1) for i in range(n)]
    radii = [1 + i / (n - 1) for i in range(n)]
    x = [[r * math.cos(a) for r in radii] for a in angles]
    y = [[r * math.sin(a) for r in radii] for a in angles]
    fig, ax = pp.subplots()
    getattr(ax, mark)(x, y, [[r for r in radii]] * n)
    assert ax.get_xlim()[0] < 0.1 and ax.get_xlim()[1] >= 2
    rows = rendered(fig)
    if mark != "contour":
        assert color_at(ax, rows, 1.5 * math.sqrt(0.5), 1.5 * math.sqrt(0.5)) != (255, 255, 255)
        assert color_at(ax, rows, 0.4, 0.4) == (255, 255, 255)
        return
    for s in marks(fig):
        radius = [math.hypot(*data(ax, p)) for p in s.points]
        assert max(radius) - min(radius) < 0.02


def test_a_reduced_image_averages_and_a_magnified_one_stays_sharp():
    fig, ax = pp.subplots(figsize=(150, 150))
    n = 600  # one-pixel stripes, far finer than the page
    ax.imshow([[float(c % 2) for c in range(n)] for _ in range(4)], cmap="gray", aspect="auto")
    rows = rendered(fig)
    middle = [color_at(ax, rows, x, 1)[0] for x in range(100, 500, 7)]
    assert max(middle) - min(middle) < 90 and 80 < sum(middle) / len(middle) < 190
    fig, ax = pp.subplots(figsize=(150, 150))
    ax.imshow([[0.0, 1.0]] * 2, cmap="gray")
    rows = rendered(fig)
    y = int(page(ax, 0, 0)[1] * 2)
    xs = [
        pixel(rows, x, y)[0] for x in range(int(page(ax, 0, 0)[0] * 2), int(page(ax, 1, 0)[0] * 2))
    ]
    assert sum(20 < v < 235 for v in xs) <= 2


def test_translucent_images_blend_with_the_page():
    fig, ax = pp.subplots()
    ax.imshow([[1.0, 1.0]], cmap="gray_r", vmin=0, vmax=1, alpha=0.5)
    assert color_at(ax, rendered(fig), 0, 0) == pytest.approx((128, 128, 128), abs=2)


# -- colors of values --------------------------------------------------------------------------


@pytest.mark.parametrize("mark", ["imshow", "pcolormesh", "scatter", "line"])
def test_values_take_the_color_of_the_norm(mark):
    values = [1.0, 10.0, 100.0, 1000.0]
    fig, ax = pp.subplots()
    kw = {"norm": "log", "cmap": "plasma"}
    if mark == "scatter":
        art = ax.scatter(range(4), [0] * 4, c=values, size=12, **kw)
    elif mark == "line":
        art = ax.line(
            range(4), [0] * 4, c=values, marker="o", markersize=12, linestyle="none", **kw
        )
    else:
        art = getattr(ax, mark)([values], **kw)
    ax.set(ylim=(-0.4, 0.4))
    rows = rendered(fig)
    for i, v in enumerate(values):
        want = pp.colormaps.get("plasma")(math.log10(v) / 3)
        assert art.cmap(art.norm(v)) == want
        assert color_at(ax, rows, i, 0) == pytest.approx(want[:3], abs=3)


def test_values_past_the_limits_take_the_end_colors():
    fig, ax = pp.subplots()
    ax.imshow([[-9.0, 0.0, 5.0, 99.0]], vmin=0, vmax=5, aspect="auto")
    assert_cells(fig, ax, [(0, 0, 0.0), (1, 0, 0.0), (2, 0, 5.0), (3, 0, 5.0)])


@known("ENG-11/AXS-10")
@pytest.mark.parametrize(
    ("norm", "values"),
    [
        (pp.norms.TwoSlopeNorm(0), [-0.1, -0.05, 0.0, 50.0, 100.0]),
        (pp.norms.BoundaryNorm([0, 0.001, 0.01, 0.05, 1]), [0.0005, 0.0015, 0.0495, 0.0505, 0.9]),
        (pp.norms.BoundaryNorm([0, 1, 2, 3, 4]), [0, 1, 2, 3, 3.5]),
    ],
    ids=["two slopes", "p-values", "labels"],
)
def test_piecewise_norms_are_exact(norm, values):
    fig, ax = pp.subplots()
    im = ax.imshow([values], norm=norm, cmap="RdBu", aspect="auto")
    fig.colorbar(im)
    rows = rendered(fig)
    for i, v in enumerate(values):
        assert color_at(ax, rows, i, 0) == pytest.approx(im.cmap(im.norm(v))[:3], abs=2), v


@known("ENG-18/AXS-23")
@pytest.mark.parametrize("limits", [{"vmin": 8, "vmax": 0}, {"vmin": 0, "vmax": 8, "norm": "log"}])
def test_impossible_color_limits_are_rejected(limits):
    _, ax = pp.subplots()
    with pytest.raises(ValueError):
        ax.imshow([[1.0, 4.0]], **limits)


@known("ENG-23")
def test_alpha_applies_to_rgb_images():
    fig, ax = pp.subplots()
    ax.imshow([[(0, 0, 0)]], alpha=0.3)
    assert color_at(ax, rendered(fig), 0, 0) == pytest.approx((178,) * 3, abs=2)


# -- contours -------------------------------------------------------------------------------------


def hill(n, scale=1.0):
    axis = [-3 + 6 * i / (n - 1) for i in range(n)]
    return axis, [[scale * math.exp(-(x * x + y * y) / 4) for x in axis] for y in axis]


def test_contour_lines_lie_on_their_level():
    x = [0.0, 1.0, 3.0, 4.0, 10.0]
    y = [0.0, 2.0, 3.0]
    fig, ax = pp.subplots()
    cs = ax.contour(x, y, [[a + 10 * b for a in x] for b in y], levels=[5, 12, 25])
    assert cs.levels == [5, 12, 25]
    lines = [[data(ax, p) for p in s.points] for s in marks(fig)]
    for line in lines:  # the field is a plane, so interpolation is exact
        found = {round(px + 10 * py, 1) for px, py in line}
        assert len(found) == 1 and found <= {5, 12, 25}
    assert len(lines) == 3


def test_contours_of_a_hill_are_one_closed_ring_per_level():
    axis, z = hill(41)
    fig, ax = pp.subplots()
    cs = ax.contour(axis, axis, z)
    rings = [[data(ax, p) for p in s.points] for s in marks(fig)]
    levels = [v for v in cs.levels if v > math.exp(-9 / 4)]
    closed = [r for r in rings if math.dist(r[0], r[-1]) < 0.02]
    assert len(closed) == len(levels)
    radii = sorted(sum(math.hypot(*p) for p in r) / len(r) for r in closed)
    assert radii == pytest.approx(sorted(2 * math.sqrt(-math.log(v)) for v in levels), abs=0.02)
    steps = [math.dist(a, b) for r in closed for a, b in pairwise(r)]
    assert max(steps) < 0.3  # no chord cuts across a ring


@pytest.mark.parametrize("scale", [1.0, 1e-9, 1e12])
def test_default_levels_are_round_and_inside_the_data(scale):
    axis, z = hill(21, scale)
    _, ax = pp.subplots()
    lines, bands = ax.contour(axis, axis, z).levels, ax.contourf(axis, axis, z).levels
    top = max(map(max, z))
    low = min(map(min, z))
    assert 4 <= len(lines) <= 10 and all(low < v < top for v in lines)
    assert set(lines) <= set(bands) and bands[0] <= low and bands[-1] >= top
    step = lines[1] - lines[0]
    assert all(v / step == pytest.approx(round(v / step), abs=1e-6) for v in lines)
    assert float(f"{step:.9e}".partition("e")[0]) in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8)


def test_the_level_count_is_a_hint():
    axis, z = hill(21)
    _, ax = pp.subplots()
    counts = [len(ax.contour(axis, axis, z, levels=n).levels) for n in (3, 7, 20)]
    assert counts == sorted(counts) and counts[0] <= 4 and 15 <= counts[2] <= 21


def test_filled_bands_reach_the_extremes_in_their_own_colors():
    x = [0.0, 1.0, 2.0, 3.0]
    fig, ax = pp.subplots()
    ax.contourf(x, [0, 1], [x, x], levels=[0, 1, 2, 3])
    assert_cells(fig, ax, [(0.5, 0.5, 0.5), (1.5, 0.5, 1.5), (2.5, 0.5, 2.5)], vmax=3.0)
    assert_cells(fig, ax, [(0.05, 0.05, 0.5), (2.95, 0.95, 2.5)], vmax=3.0)


@known("ENG-05/AXS-09/VIS-02/VIS-03", "ENG-13/VIS-30/PRF-02")
def test_filled_bands_change_color_at_the_contour_lines():
    x = [1.0, 2.0, 5.0, 40.0, 100.0]
    fig, ax = pp.subplots()
    ax.contourf(x, [0, 1], [x, x], levels=[0, 25, 50, 75, 100])
    cells = [(v + dv, 0.5, 25 * ((v + dv) // 25) + 12.5) for v in (25, 50, 75) for dv in (-1, 1)]
    assert_cells(fig, ax, cells, vmax=100.0)


# -- binned counts --------------------------------------------------------------------------------


def reference_counts(values, edges):
    counts = [0] * (len(edges) - 1)
    for v in values:
        if edges[0] <= v <= edges[-1]:
            counts[min(bisect.bisect_right(edges, v) - 1, len(counts) - 1)] += 1
    return counts


def rounded(places):
    rng = random.Random(3)
    return [round(rng.gauss(0, 1), places) for _ in range(3000)]


@pytest.mark.parametrize(
    "values",
    [
        pytest.param([random.Random(1).gauss(0, 1) for _ in range(3000)], id="continuous"),
        pytest.param(rounded(1), id="rounded", marks=known("ACCURACY-V1/QUALITY-V1")),
    ],
)
def test_histogram_counts_agree_with_their_edges(values):
    _, ax = pp.subplots()
    h = ax.hist(values, 60, range=(-3, 3))
    edges = [*h.x0, h.x1[-1]]
    assert edges == pytest.approx([-3 + i / 10 for i in range(61)])
    assert list(h.y1) == reference_counts(values, edges)
    exact = ax.hist(values, [-3, -1, 0, 0.5, 3])
    assert list(exact.y1) == reference_counts(values, [-3, -1, 0, 0.5, 3])


def test_histogram_default_range_holds_every_value():
    _, ax = pp.subplots()
    h = ax.hist([2.0, 3.0, 3.0, 7.0])
    assert (h.x0[0], h.x1[-1], sum(h.y1)) == (2.0, 7.0, 4)
    assert h.y1[-1] == 1  # the last bin is closed
    one = ax.hist([5.0, 5.0], 4)
    assert sum(one.y1) == 2 and one.x0[0] <= 5 <= one.x1[-1]


def test_hist2d_counts_land_in_their_cells():
    xs, ys = [0.5, 0.5, 2.5, 1.5], [0.5, 0.5, 0.5, 1.5]
    fig, ax = pp.subplots()
    im = ax.hist2d(xs, ys, bins=(3, 2), range=((0, 3), (0, 2)))
    assert list(im.values) == [2, 0, 1, 0, 1, 0]
    cells = [(0.5, 0.5, 2), (1.5, 0.5, 0), (2.5, 0.5, 1), (0.5, 1.5, 0), (1.5, 1.5, 1)]
    assert_cells(fig, ax, cells, vmax=2.0)


def hex_lattice(art):
    """The corners of each cell, their centers, and the smallest gap between
    two different center columns and rows."""
    cells = [
        list(zip(art.xs[i : i + 6], art.ys[i : i + 6], strict=True))
        for i in range(0, len(art.xs), 6)
    ]
    centers = [(sum(x for x, _ in c) / 6, sum(y for _, y in c) / 6) for c in cells]
    gaps = [
        min(b - a for a, b in pairwise(sorted(set(column))) if b - a > 1e-6)
        for column in zip(*centers, strict=True)
    ]
    return cells, centers, gaps


def scattered(n):
    rng = random.Random(5)
    return [rng.random() for _ in range(n)], [6 * rng.random() for _ in range(n)]


def test_hexbin_puts_every_point_in_its_nearest_cell():
    xs, ys = scattered(500)
    _, ax = pp.subplots()
    art = ax.hexbin(xs, ys, gridsize=8, cmap="gray")
    _, centers, (dx, dy) = hex_lattice(art)
    counts = [0] * len(centers)
    for x, y in zip(xs, ys, strict=True):
        near = [((x - cx) / dx) ** 2 + 3 * ((y - cy) / dy) ** 2 for cx, cy in centers]
        counts[near.index(min(near))] += 1
    assert art.norm.limits == (min(counts), max(counts))
    shades = [art.cmap(art.norm(c))[0] for c in counts]
    assert list(art.fills[::4]) == pytest.approx(shades, abs=1)


@known("ENG-04/VIS-04")
def test_hexbin_tiles_fill_the_plane_once():
    _, ax = pp.subplots()
    cells, _, (dx, dy) = hex_lattice(ax.hexbin(*scattered(4000), gridsize=16))
    for corners in cells:
        x, y = zip(*corners, strict=True)
        assert max(x) - min(x) == pytest.approx(2 * dx)
        assert max(y) - min(y) == pytest.approx(4 / 3 * dy)


def test_mincount_hides_sparse_cells():
    _, ax = pp.subplots()
    points = [0.0] * 5 + [1.0]
    assert len(ax.hexbin(points, points, gridsize=4).counts) == 2
    assert len(ax.hexbin(points, points, gridsize=4, mincount=2).counts) == 1


@known("ENG-08")
def test_narrow_histogram_bins_do_not_fade():
    fig, ax = pp.subplots()
    ax.hist([i / 400 for i in range(400)], 400, color=RED)
    rows = rendered(fig)
    inside = [color_at(ax, rows, x / 50, 0.5) for x in range(5, 45)]
    assert sum(c == RED[:3] for c in inside) > 30


def test_outline_of_a_mesh_follows_uneven_centers():
    fig, ax = pp.subplots()
    ax.pcolormesh([1, 2, 6], [0, 1], GRID, edgecolor=RED)
    xs = sorted({round(x, 1) for run in outlines(ax, fig) for x, _ in run})
    assert xs == [0.5, 1.5, 4, 8]  # halfway between centers, mirrored at the ends


@pytest.mark.parametrize("origin", ["upper", "lower"])
def test_rgb_images_respect_their_origin(origin):
    fig, ax = pp.subplots()
    ax.imshow([[(255, 0, 0)], [(0, 0, 255)]], origin=origin)
    rows = rendered(fig)
    assert color_at(ax, rows, 0, 0)[:3] == (255, 0, 0)
    assert color_at(ax, rows, 0, 1)[:3] == (0, 0, 255)
    top = 0 if origin == "upper" else 1
    assert page(ax, 0, top)[1] < page(ax, 0, 1 - top)[1]


def test_contour_lines_take_the_color_of_their_level():
    ramp = [[float(c) for c in range(5)]] * 3

    def by_level(**options):
        fig, ax = pp.subplots()
        cs = ax.contour(ramp, levels=[1, 2, 3], linewidth=2, **options)
        seen = {
            round(data(ax, s.points[0])[0]): s.stroke
            for s in marks(fig)
            if s.stroke and s.width == 2
        }
        return cs, seen

    cs, seen = by_level(cmap="viridis")
    assert seen == {v: cs.cmap(cs.norm(v)) for v in (1, 2, 3)} and len(set(seen.values())) == 3
    _, seen = by_level(colors=["r", "b"])
    assert seen == {1: RED, 2: (0, 0, 255, 255), 3: RED}
    assert len(set(by_level()[1].values())) == 1


def test_default_levels_reach_both_ends_of_the_data():
    _, ax = pp.subplots()
    lv = ax.contour([[0.3, 4.0], [8.0, 9.7]]).levels
    step = lv[1] - lv[0]
    assert lv[0] - step <= 0.3 < lv[0] and lv[-1] < 9.7 <= lv[-1] + step


@known("new: contour takes cell edges for the grid points, half a cell off")
def test_contour_of_a_grid_given_by_its_edges():
    fig, ax = pp.subplots()
    edges, ramp = [0, 1, 2, 3], [[0.0] * 3, [1.0] * 3, [2.0] * 3]
    try:
        ax.contour(edges, edges, ramp, levels=[1.0001], colors="r")
    except ValueError:
        return
    assert outlines(ax, fig)[0][0][1] == pytest.approx(1.5, abs=0.01)


def test_a_reversed_extent_reverses_the_axis():
    _, ax = pp.subplots()
    ax.imshow([[0.0, 1.0]], extent=(3, 0, 0, 2))
    assert (ax.get_xlim(), ax.get_ylim()) == ((3, 0), (0, 2))


def test_limits_beside_a_norm_fill_what_it_leaves_open():
    _, ax = pp.subplots()
    norm = pp.norms.LogNorm(vmax=50)
    im = ax.imshow([[1.0, 10.0]], norm=norm, vmin=0.5, vmax=9)
    assert im.norm.limits == (0.5, 50) and norm.vmin is None


def test_a_single_filled_band_keeps_its_levels():
    _, ax = pp.subplots()
    cs = ax.contourf([[0.0, 9.0], [0.0, 9.0]], levels=[2, 5])
    assert cs.norm.limits == (2, 5)
