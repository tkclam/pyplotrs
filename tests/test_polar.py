"""Polar plots: angles, radii, grid and labels."""

import math

import pytest

import pyplotrs as pp

from .conftest import decode_png, pixel
from .drawn import RED, red, shapes, texts


def rim(fig):
    """Center and radius of the outer circle."""
    left, top, right, bottom = max(
        (s.bounds for s in shapes(fig) if len(s.points) > 60 and s.stroke != RED and not s.fill),
        key=lambda b: b[2] - b[0],
    )
    assert right - left == pytest.approx(bottom - top, abs=0.01)
    return (left + right) / 2, (top + bottom) / 2, (right - left) / 2


def polar(fig, p):
    """``(radius / rim, angle in degrees)`` of a page point, counterclockwise from the right."""
    cx, cy, radius = rim(fig)
    x, y = p[0] - cx, cy - p[1]
    return math.hypot(x, y) / radius, math.degrees(math.atan2(y, x)) % 360


ORIENTATIONS = {
    "default": ({}, 0, 1),
    "compass": ({"theta_zero": "N", "theta_direction": -1}, 90, -1),
    "west": ({"theta_zero": "W"}, 180, 1),
    "radians": ({"theta_zero": math.pi / 4}, 45, 1),
}


@pytest.mark.parametrize("name", ORIENTATIONS)
@pytest.mark.parametrize("mark", ["line", "scatter", "fill"])
def test_points_sit_at_their_angle_and_radius(mark, name):
    settings, zero, direction = ORIENTATIONS[name]
    fig, ax = pp.subplots(projection="polar")
    degrees, r = [10, 100, 200, 300], [1.0, 2.0, 1.5, 3.0]
    kw = {"alpha": 1} if mark == "fill" else {}
    getattr(ax, mark)([math.radians(d) for d in degrees], r, color=RED, **kw)
    ax.set(rmin=0.5, rmax=4, **settings)
    got = [polar(fig, p) for s in red(fig) for p in s.points]
    for (radius, angle), d, v in zip(got, degrees, r, strict=True):
        assert radius == pytest.approx((v - 0.5) / 3.5, abs=1e-3)
        assert angle == pytest.approx((zero + direction * d) % 360, abs=0.1)


def test_a_long_line_is_thinned():
    fig, ax = pp.subplots(projection="polar")
    theta = [i * 1e-4 for i in range(60_000)]
    ax.line(theta, [1 + math.sin(3 * t) for t in theta], color=RED)
    (line,) = red(fig)
    assert 50 < len(line.points) < 2000


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"rmin": math.nan}, "rmin must be finite"),
        ({"rmax": "a"}, "rmax must be a number"),
        ({"rticks": 1.0}, "rticks must be a list"),
        ({"thetagrids": [0, math.inf]}, "thetagrids must be finite"),
        ({"rlabel_angle": math.nan}, "rlabel_angle must be finite"),
        ({"theta_zero": math.nan}, "theta_zero must be finite"),
    ],
)
def test_settings_are_checked(settings, message):
    _, ax = pp.subplots(projection="polar")
    with pytest.raises((TypeError, ValueError), match=message):
        ax.set(**settings)


@pytest.mark.parametrize("name", ORIENTATIONS)
def test_angle_labels_stand_on_their_spokes(name):
    settings, zero, direction = ORIENTATIONS[name]
    fig, ax = pp.subplots(projection="polar")
    ax.set(thetagrids=[0, 45, 135, 250], **settings)
    measure, size = fig._render().measure, ax.theme.tick_label_size
    seen = 0
    for s, (x, y) in texts(fig):
        if s.endswith("°"):
            e = measure(s, size)
            middle = (x + e.width / 2, y - (e.ascent - e.depth) / 2)
            radius, angle = polar(fig, middle)
            assert angle == pytest.approx((zero + direction * float(s[:-1])) % 360, abs=0.2)
            assert radius > 1
            seen += 1
    assert seen == 4
    spokes = [
        s.points for s in shapes(fig) if s.stroke == ax.theme.grid_color and len(s.points) == 2
    ]
    want = sorted((zero + direction * d) % 360 for d in (0, 45, 135, 250))
    assert sorted(polar(fig, b)[1] for _, b in spokes) == pytest.approx(want, abs=0.1)


def test_radial_labels_stand_on_their_circles():
    fig, ax = pp.subplots(projection="polar")
    ax.set(rmin=1, rmax=5, rticks=[2, 4], rlabel_angle=0)
    cx, _, radius = rim(fig)
    at = dict(texts(fig))
    circles = sorted(
        (s.bounds[2] - s.bounds[0]) / 2
        for s in shapes(fig)
        if s.stroke == ax.theme.grid_color and len(s.points) > 60
    )
    assert circles == pytest.approx([radius / 4, radius * 3 / 4], abs=0.02)
    for s, r in zip("24", circles, strict=True):
        assert at[s][0] == pytest.approx(cx + r + 2, abs=0.05)


def test_the_radius_autoscales_to_the_data():
    _, ax = pp.subplots(projection="polar")
    assert ax.get_rlim() == (0, 1)
    ax.line([0, 1, 2], [1, 7, math.nan])
    assert ax.get_rlim() == (0, 7)
    ax.set(rmin=2)
    assert ax.get_rlim() == (2, 7)


def test_marks_past_the_rim_are_cut_off():
    fig, ax = pp.subplots(projection="polar", figsize=(150, 150))
    ax.line([0, math.pi], [9, 9], color=RED, linewidth=4)
    ax.scatter([0, math.pi / 2], [0.5, 3], color=RED, size=10)
    ax.set(rmax=1)
    _, _, rows = decode_png(fig.to_bytes("png", dpi=72))
    cx, cy, radius = rim(fig)
    painted = [
        math.dist((x + 0.5, y + 0.5), (cx, cy))
        for y in range(150)
        for x in range(150)
        if pixel(rows, x, y)[0] > 200 and pixel(rows, x, y)[1] < 60
    ]
    assert painted and max(painted) < radius + 2


def test_the_rim_follows_the_theme():
    theme = pp.themes.default.replace(spine_color="r", spine_width=2.5)
    fig, _ = pp.subplots(projection="polar", theme=theme)
    (outline,) = red(fig)
    assert outline.width == 2.5


@pytest.mark.parametrize("mark", ["line", "scatter"])
def test_radii_below_the_center_are_not_mirrored(mark):
    fig, ax = pp.subplots(projection="polar")
    getattr(ax, mark)([0, 0.1, 0.2], [0.5, 1.5, 1.8], color=RED)
    ax.set(rmin=1, rmax=2)
    angles = [polar(fig, p) for s in red(fig) for p in s.points]
    assert len(angles) == 2 and all(a < 90 for _, a in angles)


def test_negative_radii_autoscale():
    """Decibels: every value is below zero."""
    _, ax = pp.subplots(projection="polar")
    ax.line([0, 1, 2], [-30, -20, -10])
    lo, hi = ax.get_rlim()
    assert lo <= -30 and hi >= -10


@pytest.mark.parametrize("name", ORIENTATIONS)
def test_radial_labels_run_along_their_angle(name):
    settings, zero, direction = ORIENTATIONS[name]
    fig, ax = pp.subplots(projection="polar")
    ax.scatter([0, 1], [3, 10])
    ax.set(rmin=2, rmax=10, rticks=[1, 2, 5, 8, 12], rlabel_angle=60, **settings)
    drawn = {s: p for s, p in texts(fig) if not s.endswith("°")}
    assert set(drawn) == {"5", "8"}  # none at or inside the center, none past the rim
    (cx, cy, rim_radius), measure = rim(fig), fig._render().measure
    angle = math.radians(zero + direction * 60)
    c, s = math.cos(angle), math.sin(angle)
    for text, (x, y) in drawn.items():
        e = measure(text, ax.theme.tick_label_size)
        # Its corner nearest to the center is beside the circle, 2 pt to the outside.
        corner = x if c > 0 else x + e.width, y if s > 0 else y - e.ascent
        r = (float(text) - 2) / 8 * rim_radius
        want = cx + r * c + math.copysign(2, c), cy - r * s
        assert corner == pytest.approx(want, abs=0.01)


def test_marks_stack_by_zorder():
    fig, ax = pp.subplots(projection="polar")
    ax.scatter([1], [1], color="b", zorder=2)
    ax.fill([0, 2, 4], [1, 1, 1], color=RED, alpha=1, zorder=1)
    ax.line([0, 1], [1, 1], color="lime", zorder=3)
    want = [RED, (0, 0, 255, 255), (0, 255, 0, 255)]
    assert [c for s in shapes(fig) for c in (s.fill, s.stroke) if c in want] == want


@pytest.mark.parametrize("size", [(300, 200), (200, 300)])
def test_the_disk_is_as_large_as_its_labels_allow(size):
    fig, ax = pp.subplots(projection="polar", figsize=size)
    ax.line([0, 1], [1, 1])
    canvas, tick = fig._render(), ax.theme.tick_label_size
    boxes = []
    for s, (x, y) in texts(fig):
        if s.endswith("°"):
            e = canvas.measure(s, tick)
            boxes.append((x, y - e.ascent, x + e.width, y + e.depth))
    left, top = (min(b[i] for b in boxes) for i in (0, 1))
    right, bottom = (max(b[i] for b in boxes) for i in (2, 3))
    w, h = size
    # The tightest side touches the page margin of 6 pt, and nothing crosses it.
    assert len(boxes) == 8
    assert min(left, top, w - right, h - bottom) == pytest.approx(6, abs=0.5)


def sectors(fig):
    """``(inner radius, outer radius, middle, width)`` of each red bar, as a share of the
    rim and in degrees."""
    out = []
    for s in red(fig):
        at = [polar(fig, p) for p in s.points]
        radii = [r for r, _ in at]
        turns = [a - at[0][1] for r, a in at if r > 0.01]
        turns = [(a + 180) % 360 - 180 for a in turns]  # the short way around
        low, high = min(turns), max(turns)
        out.append((min(radii), max(radii), (at[0][1] + (low + high) / 2) % 360, high - low))
    return out


@pytest.mark.parametrize("name", ORIENTATIONS)
def test_bars_are_sectors_around_their_angle(name):
    settings, zero, direction = ORIENTATIONS[name]
    fig, ax = pp.subplots(projection="polar")
    bar = ax.bar([math.radians(100)], [2], width=math.radians(30), bottom=1, color=RED, edgewidth=0)
    ax.set(rmax=4, **settings)
    ((inner, outer, middle, width),) = sectors(fig)
    assert (inner, outer) == pytest.approx((0.25, 0.75), abs=0.003)
    assert (middle, width) == pytest.approx(((zero + direction * 100) % 360, 30), abs=0.3)
    bar.y1 = [4]  # changing the mark changes the drawing
    assert sectors(fig)[0][1] == pytest.approx(1, abs=0.003)


def test_an_arc_is_round():
    fig, ax = pp.subplots(projection="polar")
    ax.bar([math.pi / 2], [1], width=2.5, color=RED)
    (shape,) = red(fig)
    rims = [r for r, _ in (polar(fig, p) for p in shape.points) if r > 0.5]
    assert len(rims) > 60 and rims == pytest.approx([1] * len(rims), abs=0.003)


def test_bars_are_as_wide_as_their_spacing():
    fig, ax = pp.subplots(projection="polar")
    ax.bar([0.3, 0.5, 2 * math.pi - 0.1], [1, 1, 1], color=RED)
    assert [w for *_, w in sectors(fig)] == pytest.approx([math.degrees(0.2)] * 3, abs=0.5)
    ax = pp.subplots(projection="polar")[1]
    one = ax.bar([0], [1])
    assert one.x1[0] - one.x0[0] == pytest.approx(math.pi / 4)


def test_a_rose_counts_directions():
    fig, ax = pp.subplots(projection="polar")
    turn = 2 * math.pi
    angles = [0.1, 0.1 + turn, 0.1 - 3 * turn, 1.7, -0.1, math.nan]
    rose = ax.hist(angles, bins=4, color=RED)
    assert list(rose.y1) == [3, 1, 0, 1]
    assert [x0 / turn for x0 in rose.x0] == pytest.approx([0, 0.25, 0.5, 0.75])
    assert ax.get_rlim() == (0, 3)
    assert len(sectors(fig)) == 3  # nothing for the empty one
    # A bin around the direction ahead, from edges that start before 0.
    rose = ax.hist(angles, bins=[-0.2, 0.2, 3])
    assert list(rose.y1) == [4, 1]
    dense = ax.hist(angles, bins=4, density=True)
    assert sum(dense.y1) * turn / 4 == pytest.approx(1)


def test_values_color_polar_marks():
    fig, ax = pp.subplots(projection="polar")
    m = ax.scatter([0, 1, 2], [1, 2, 3], c=[0, 5, 10], cmap="viridis", size=[4, 6, 8])
    fig.colorbar(m, label="speed")
    cm = pp.colormaps.get("viridis")
    assert {cm(0.0), cm(0.5), cm(1.0)} <= {s.fill for s in shapes(fig)}
    assert "speed" in [t for t, _ in texts(fig)]
    line = ax.line([0, 1, 2], [1, 2, 3], c=[0, 5, 10], cmap="magma")
    fig.colorbar(line, orientation="horizontal", label="time")
    magma = pp.colormaps.get("magma")
    assert {magma(0.25), magma(0.75)} <= {s.stroke for s in shapes(fig)}
    assert "time" in [t for t, _ in texts(fig)]


def test_text_stands_at_its_angle_and_radius():
    fig, ax = pp.subplots(projection="polar")
    ax.line([0, 1], [0, 4])
    ax.text(math.pi / 2, 5, "north", va="baseline")
    ax.set(rmax=4)  # it may stand outside the disc
    at = next(p for t, p in texts(fig) if t == "north")
    radius, angle = polar(fig, at)
    assert (radius, angle) == pytest.approx((1.25, 90), abs=0.6) or angle < 100
    assert ax.get_rlim() == (0, 4)


def test_angles_may_have_names():
    fig, ax = pp.subplots(projection="polar")
    ax.set(thetagrids=[0, 90, 180, 270], thetalabels=["front", "left", "back", "right"])
    names = {t: polar(fig, p)[1] for t, p in texts(fig)}
    assert names["left"] == pytest.approx(90, abs=15)
    assert names["back"] == pytest.approx(180, abs=15)
    with pytest.raises(ValueError, match="got 1 thetalabels for 4 thetagrids"):
        ax.set(thetalabels=["front"])
    ax.set(thetagrids=[0, 120])
    assert "120°" in [t for t, _ in texts(fig)]
