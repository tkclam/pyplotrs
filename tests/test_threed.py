"""3D plots: the projection, depth order, clipping and the browser export."""

import json
import math
from itertools import pairwise

import pytest

import pyplotrs as pp
from pyplotrs import _core
from pyplotrs.axes3d import Camera

from .conftest import decode_png, pixel
from .drawn import RED, red, shapes, texts

LIMITS = {"xlim": (0, 10), "ylim": (-1, 1), "zlim": (100, 200)}
POINTS = [(0, -1, 100), (10, -1, 100), (0, 1, 100), (0, -1, 200), (3, 0.5, 160), (10, 1, 200)]


def screen(elev, azim, p):
    """Where a point of the unit cube lands on a screen facing the camera."""
    e, a = math.radians(elev), math.radians(azim)
    x, y, z = p
    u = -math.sin(a) * x + math.cos(a) * y
    v = math.cos(e) * z - math.sin(e) * (math.cos(a) * x + math.sin(a) * y)
    depth = math.cos(e) * (math.cos(a) * x + math.sin(a) * y) + math.sin(e) * z
    return u, v, depth


def unit(p):
    spans = LIMITS.values()
    return tuple((v - lo) / (hi - lo) - 0.5 for v, (lo, hi) in zip(p, spans, strict=True))


CORNERS = [(x, y, z) for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)]
VIEWS = [(30, -60), (0, -90), (0, 0), (89, -90), (-20, 135), (60, 200)]


def cube(fig):
    """The outline of the cube on the page: that of its three far faces."""
    xs, ys = zip(*(p for s in shapes(fig)[:3] for p in s.points), strict=True)
    return min(xs), min(ys), max(xs), max(ys)


def expected(fig, elev, azim, points):
    """Page positions, given where the cube is and that it is drawn to scale."""
    us, vs, _ = zip(*(screen(elev, azim, c) for c in CORNERS), strict=True)
    left, top, right, bottom = cube(fig)
    k = (right - left) / (max(us) - min(us))
    assert k > 0 and bottom - top == pytest.approx(k * (max(vs) - min(vs)), abs=0.01)
    cx, cy = (left + right) / 2, (top + bottom) / 2
    mid = (max(us) + min(us)) / 2, (max(vs) + min(vs)) / 2
    out = []
    for p in points:
        u, v, _ = screen(elev, azim, unit(p))
        out.append((cx + k * (u - mid[0]), cy - k * (v - mid[1])))
    return out


@pytest.mark.parametrize(("elev", "azim"), VIEWS)
@pytest.mark.parametrize("mark", ["scatter", "line", "quiver"])
def test_points_are_projected_onto_the_page(mark, elev, azim):
    fig, ax = pp.subplots(projection="3d")
    ax.set(elev=elev, azim=azim, **LIMITS)
    xs, ys, zs = zip(*POINTS, strict=True)
    want = expected(fig, elev, azim, POINTS)
    if mark == "scatter":
        ax.scatter(xs, ys, zs, color=RED)
        got = [s.points[0] for s in red(fig)]
        pairs = [[p] for p in want]
    elif mark == "line":
        ax.line(xs, ys, zs, color=RED)
        got = [r for s in red(fig) for r in s.runs]
        pairs = [[a, b] for a, b in pairwise(want)]
    else:
        ax.quiver([0], [-1], [100], [3], [1.5], [60], color=RED)
        shaft, head = red(fig)
        assert math.dist(head.points[0], want[4]) < 0.05
        assert math.dist(want[0], want[4]) == pytest.approx(
            math.dist(*shaft.points) + math.dist(shaft.points[1], want[4]), abs=0.05
        )
        got = [[want[0], shaft.points[0]]]
        pairs = [[want[0], want[0]]]
    got = [g if isinstance(g, list) else [g] for g in got]
    for pair in pairs:
        assert any(
            all(math.dist(a, b) < 0.05 for a, b in zip(g, order, strict=True))
            for g in got
            for order in (pair, pair[::-1])
        ), pair
    assert len(got) == len(pairs)


def test_the_cube_seen_by_the_camera_has_the_bounds_the_engine_gives():
    for elev, azim in VIEWS:
        cam = Camera(elev, azim)
        us, vs, _ = zip(*map(cam.view, CORNERS), strict=True)
        assert _core.cube_bounds(elev, azim) == pytest.approx((min(us), max(us), min(vs), max(vs)))


def test_surface_cells_join_their_corners():
    fig, ax = pp.subplots(projection="3d")
    ax.set(elev=30, azim=-60, **LIMITS)
    ax.surface([0, 10], [-1, 1], [[100, 150], [150, 200]], color=RED, cmap=None)
    corners = [(0, -1, 100), (10, -1, 150), (10, 1, 200), (0, 1, 150)]
    (cell,) = [s for s in shapes(fig) if s.fill == RED]
    for p in expected(fig, 30, -60, corners):
        assert min(math.dist(p, q) for q in cell.points) < 0.05


@pytest.mark.parametrize(("elev", "azim"), [(30, -60), (30, 120), (-30, -60)])
def test_what_is_nearer_is_drawn_last(elev, azim):
    fig, ax = pp.subplots(projection="3d")
    ax.scatter([0, 1, 0, 1], [0, 0, 1, 1], [0, 0, 0, 1], color=RED)
    ax.bar3d([0], [0], [0], 0.3, 0.3, 0.3, color="b")
    ax.set(elev=elev, azim=azim, xlim=(0, 1), ylim=(0, 1), zlim=(0, 1))
    where = {
        tuple(round(v, 1) for v in p): screen(elev, azim, [c - 0.5 for c in q])[2]
        for q in [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 1)]
        for p in [corner(fig, elev, azim, q)]
    }
    order = [tuple(round(v, 1) for v in s.points[0]) for s in red(fig)]
    depths = [where[min(where, key=lambda k: math.dist(k, p))] for p in order]
    assert depths == sorted(depths)


def corner(fig, elev, azim, p):
    x, y, z = p
    return expected(fig, elev, azim, [(10 * x, 2 * y - 1, 100 + 100 * z)])[0]


def test_a_surface_hides_what_is_behind_it():
    def reds(z):
        fig, ax = pp.subplots(projection="3d", figsize=(150, 150))
        ax.surface([0, 0.5, 1], [0, 0.5, 1], [[0.5] * 3] * 3, color="b")
        ax.scatter([0.5], [0.5], [z], color=RED, size=12)
        ax.set(elev=60, azim=-60, xlim=(0, 1), ylim=(0, 1), zlim=(0, 1))
        _, _, rows = decode_png(fig.to_bytes("png", dpi=72))
        return sum(pixel(rows, x, y)[:2] == (255, 0) for y in range(150) for x in range(150))

    assert reds(0.9) > 60 and reds(0.1) == 0


def test_tick_labels_name_the_limits():
    fig, ax = pp.subplots(projection="3d")
    ax.set(xlabel="along", ylabel="across", zlabel="up", title="cube", **LIMITS)
    drawn = [s for s, _ in texts(fig)]
    assert {"along", "across", "up", "cube"} <= set(drawn)
    # The z axis meets the y axis at 100, where one label must do.
    assert {"0.0", "10.0", "125", "200"} <= set(drawn)
    # At this view x grows to the right along the front, and z upward.
    at = dict(texts(fig))
    assert at["2.5"][0] < at["10.0"][0] and at["200"][1] < at["125"][1]


@pytest.mark.parametrize("mark", ["scatter", "line", "surface", "wireframe", "bar3d"])
def test_alpha_and_label_reach_every_3d_mark(mark):
    fig, ax = pp.subplots(projection="3d")
    kw = {"color": RED, "alpha": 0.4, "label": "k"}
    if mark in ("surface", "wireframe"):
        getattr(ax, mark)([0, 1], [0, 1], [[0, 1], [1, 2]], **kw)
    elif mark == "bar3d":
        ax.bar3d([0], [0], [0], 1, 1, 1, **kw)
    else:
        getattr(ax, mark)([0, 1], [0, 1], [0, 1], **kw)
    ax.legend()
    paints = [c for s in shapes(fig) for c in (s.fill, s.stroke) if c and c[:3] == RED[:3]]
    assert paints and all(c[3] == 102 for c in paints)
    assert "k" in dict(texts(fig))


def test_limits_cover_every_mark():
    _, ax = pp.subplots(projection="3d")
    ax.bar3d([0], [0], [0], 4, 2, 10)
    ax.quiver([1], [1], [1], [-3], [0], [0])
    assert ax.get_xlim() == pytest.approx((-2.3, 4.3))
    assert ax.get_ylim() == pytest.approx((-0.1, 2.1))
    assert ax.get_zlim() == pytest.approx((-0.5, 10.5))
    ax.set(zlim=(0, 1))
    assert ax.get_zlim() == (0, 1)


def test_limits_may_leave_an_end_automatic():
    _, ax = pp.subplots(projection="3d")
    ax.line([0, 10], [1, 1], [0.3, 0.1 + 0.2])
    ax.set(xlim=(2, None), ylim=(None, 5))
    assert ax.get_xlim() == pytest.approx((2, 10.5))
    assert ax.get_ylim()[0] < 1 and ax.get_ylim()[1] == 5
    lo, hi = ax.get_zlim()
    assert hi - lo > 0.01  # a rounding error is not a range to zoom into


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"xlim": 5}, "xlim must be a pair"),
        ({"zlim": (0, math.nan)}, "must be finite"),
        ({"ylim": ("a", 1)}, "ylim must be a number"),
        ({"elev": math.inf}, "elev must be finite"),
        ({"azim": "left"}, "azim must be a number"),
    ],
)
def test_settings_are_checked(settings, message):
    _, ax = pp.subplots(projection="3d")
    with pytest.raises((TypeError, ValueError), match=message):
        ax.set(**settings)


def test_points_without_a_height_are_left_out():
    def drawn(z, **kw):
        fig, ax = pp.subplots(projection="3d")
        ax.scatter([0, 1, 2, 3], [0, 1, 2, 3], z, color=RED)
        ax.set(xlim=(-1, 4), ylim=(-1, 4), zlim=(-1, 4))
        return [s.points[0] for s in red(fig)]

    whole, holes = drawn([0, 1, 2, 3]), drawn([0, math.nan, 2, math.inf])
    assert len(whole) == 4 and len(holes) == 2
    assert all(p in whole for p in holes)


def test_an_arrow_shows_where_it_points():
    def heads(elev, **limits):
        fig, ax = pp.subplots(projection="3d")
        ax.quiver([0], [0], [0], [0], [0], [1], color=RED, linewidth=0)
        ax.set(elev=elev, azim=0, xlim=(-1, 1), ylim=(-1, 1), **{"zlim": (-1, 1), **limits})
        return [s.bounds for s in red(fig)]

    ((left, top, right, bottom),) = heads(0)  # across the view
    assert (right - left, bottom - top) == pytest.approx((4.4, 5.0), abs=0.05)
    ((left, top, right, bottom),) = heads(90)  # at the viewer
    assert (right - left, bottom - top) == pytest.approx((4.4, 4.4), abs=0.05)
    assert not heads(0, zlim=(-1, 0.5))  # the head is out of sight


def test_data_outside_the_limits_stay_out():
    fig, ax = pp.subplots(projection="3d")
    ax.line([0, 3], [0, 0.5], [0, 0.5], color=RED)
    ax.scatter([5], [0.5], [0.5], color=RED)
    ax.set(xlim=(0, 1), ylim=(0, 1), zlim=(0, 1))
    panes = [p for s in shapes(fig) if s.fill and len(s.points) == 4 for p in s.points]
    right = max(x for x, _ in panes)
    assert all(x <= right + 1 for s in red(fig) for x, _ in s.points)


def test_looking_straight_down_keeps_the_azimuth():
    a, b = Camera(90, 0), Camera(89.999, 0)
    assert a.right == pytest.approx(b.right, abs=1e-3)


# -- the interactive page --------------------------------------------------------------------


def payload(fig):
    html = fig.to_bytes("html").decode()
    start = html.index("const FIG = ") + len("const FIG = ")
    return html, json.JSONDecoder().raw_decode(html[start:])[0]


def test_the_browser_page_holds_the_data_in_the_unit_cube():
    fig, ax = pp.subplots(projection="3d")
    ax.scatter([0, 10], [-1, 1], [100, 200], color=RED, label="pts")
    ax.line([0, 5], [0, 0], [150, 200], color="b", linestyle="--")
    ax.surface([0, 10], [-1, 1], [[100, 100], [200, 200]], cmap="gray")
    ax.set(title="A </script> title", elev=12, azim=34, **LIMITS)
    ax.legend()
    html, fig3d = payload(fig)
    assert html.count("</script>") == 1
    assert "http://" not in html.replace("http://www.w3.org", "") and "https://" not in html
    (view,) = fig3d["axes"]
    points, line, surface = view["marks"]
    assert [m["kind"] for m in view["marks"]] == ["pt", "seg", "poly"]
    assert (view["elev"], view["azim"]) == (12, 34)
    assert points["verts"] == [[-0.5] * 3, [0.5] * 3] and points["color"] == [255, 0, 0, 255]
    assert line["verts"] == [[-0.5, 0, 0], [0, 0, 0.5]] and line["dash"]
    assert surface["items"] == [[0, 1, 3, 2]]
    assert surface["verts"][1] == [0.5, -0.5, -0.5]
    assert [e["label"] for e in view["legend"]["entries"]] == ["pts"]
    assert view["zticks"][0] == [-0.5, "100"] and view["zticks"][-1] == [0.5, "200"]


@pytest.mark.parametrize("mark", ["bar3d", "quiver", "mixed"])
def test_the_browser_page_leaves_nothing_out(mark):
    fig, axs = pp.subplots(1, 2, projection="3d")
    if mark == "bar3d":
        axs[0].bar3d([0], [0], [0], 1, 1, 1)
    elif mark == "quiver":
        axs[0].quiver([0], [0], [0], [1], [1], [1])
    else:
        fig = pp.figure(nrows=1, ncols=2)
        fig.add_axes(0, 0, projection="3d").scatter([0], [0], [0])
        fig.add_axes(0, 1).line([0, 1], [0, 1])
    assert payload(fig)[1]["axes"][0]["marks"]


@pytest.mark.parametrize(("elev", "azim"), [v for v in VIEWS if v[0] not in (0, 89)])
def test_the_panes_stand_behind_the_data(elev, azim):
    fig, ax = pp.subplots(projection="3d")
    ax.set(elev=elev, azim=azim, **LIMITS)
    panes = [s for s in shapes(fig) if s.fill and s.stroke and len(s.points) == 4]
    faces = []
    for axis in range(3):
        depth = {}
        for side in (-0.5, 0.5):
            center = [0.0, 0.0, 0.0]
            center[axis] = side
            depth[side] = screen(elev, azim, center)[2]
        faces.append((axis, min(depth, key=depth.get)))
    want = [
        {tuple(c > 0 for c in corner) for corner in CORNERS if corner[axis] == side}
        for axis, side in faces
    ]
    got = []
    for pane in panes:
        near = [
            min(CORNERS, key=lambda c: math.dist(corner(fig, elev, azim, [v + 0.5 for v in c]), p))
            for p in pane.points
        ]
        got.append({tuple(v > 0 for v in c) for c in near})
    assert len(got) == 3 and all(face in got for face in want)


def test_boxes_stand_on_their_base():
    fig, ax = pp.subplots(projection="3d")
    ax.bar3d([2], [-0.5], [120], 3, 0.5, 40, color=(200, 100, 40))
    ax.set(elev=30, azim=-60, **LIMITS)
    faces = [s for s in shapes(fig) if s.fill == (200, 100, 40, 255)]
    corners = [(x, y, z) for x in (2, 5) for y in (-0.5, 0) for z in (120, 160)]
    drawn = {(round(x, 1), round(y, 1)) for s in faces for x, y in s.points}
    want = expected(fig, 30, -60, corners)
    assert len(faces) == 6 and all(min(math.dist(p, q) for q in drawn) < 0.1 for p in want)
    assert all(min(math.dist(p, q) for q in want) < 0.1 for p in drawn)
    # Each face joins the four corners that share one coordinate.
    joined = {
        frozenset(min(range(8), key=lambda i: math.dist(want[i], q)) for q in s.points)
        for s in faces
    }
    sides = [(k, v) for k in range(3) for v in {c[k] for c in corners}]
    assert joined == {frozenset(i for i in range(8) if corners[i][k] == v) for k, v in sides}
    assert {s.stroke for s in faces} == {(130, 65, 26, 255)}  # darker edges tell faces apart


def test_surface_cells_take_the_color_of_their_mean_height():
    fig, ax = pp.subplots(projection="3d")
    ax.surface([0, 1, 2], [0, 1], [[0, 4, 8], [2, 2, 8]], cmap="viridis")
    cmap = pp.colormaps.get("viridis")
    fills = {s.fill for s in shapes(fig) if s.fill and s.fill == s.stroke}
    assert fills == {cmap(2 / 8), cmap(5.5 / 8)}


def test_tick_labels_stand_outside_the_box():
    fig, ax = pp.subplots(projection="3d")
    ax.set(elev=30, azim=-60, xlabel="along x", ylabel="along y", zlabel="along z", **LIMITS)
    measure, size = fig._render().measure, ax.theme.axis_label_size
    drawn = dict(texts(fig))
    # Seen from here, x runs along the front left edge, y along the front right, z on the left.
    for label, p in (("x", (5, -1, 100)), ("y", (10, 0, 100)), ("z", (0, -1, 150))):
        x, y = drawn[f"along {label}"]
        e = measure(f"along {label}", size)
        at = (x + e.width / 2, y - (e.ascent - e.depth) / 2)
        (edge,), (center,) = (expected(fig, 30, -60, [q]) for q in (p, (5, 0, 150)))
        out = [b - a for a, b in zip(edge, at, strict=True)]
        away = [b - a for a, b in zip(center, edge, strict=True)]
        assert 10 < math.hypot(*out) < 60 and math.sumprod(out, away) > 0, label


def test_grid_lines_run_across_the_panes_at_the_ticks():
    fig, ax = pp.subplots(projection="3d")
    ax.set(elev=30, azim=-60, **LIMITS)
    lines = {
        frozenset((round(x, 1), round(y, 1)) for x, y in run)
        for s in shapes(fig)
        if s.stroke and not s.fill and s.width == 0.6
        for run in s.runs
    }
    spans = [(0, 10), (-1, 1), (100, 200)]
    ends = set()
    for axis, (lo, hi) in enumerate(spans):
        for v in pp.scales.Linear().ticks(lo, hi, 5):
            for across in range(3):
                if across == axis:
                    continue
                fixed = 3 - axis - across
                # From here the far sides are the low x, the high y and the low z.
                p = [0.0, 0.0, 0.0]
                p[axis], p[fixed] = v[0], (0, 1, 100)[fixed]
                pair = [[*p], [*p]]
                pair[0][across], pair[1][across] = spans[across]
                a, b = expected(fig, 30, -60, pair)
                ends.add(
                    frozenset(((round(a[0], 1), round(a[1], 1)), (round(b[0], 1), round(b[1], 1))))
                )
    assert len(ends) >= 18 and len(lines) == len(ends)
    for line in lines:
        assert any(all(min(math.dist(p, q) for q in end) < 0.2 for p in line) for end in ends), line


@pytest.mark.parametrize("size", [(120, 400), (400, 120)])
def test_the_box_fits_a_narrow_page(size):
    fig, ax = pp.subplots(projection="3d", figsize=size)
    ax.scatter([0, 10], [-1, 1], [100, 200], color=RED)
    ax.set(elev=30, azim=-60, **LIMITS)
    drawn = sorted(s.points[0] for s in red(fig))
    want = sorted(expected(fig, 30, -60, [(0, -1, 100), (10, 1, 200)]))
    assert all(math.dist(p, q) < 0.05 for p, q in zip(drawn, want, strict=True))
    left, top, right, bottom = cube(fig)
    assert 0 < left < right < size[0] and 0 < top < bottom < size[1]
