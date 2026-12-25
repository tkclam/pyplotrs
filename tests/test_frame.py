"""What surrounds the data: ticks, spines, grids, titles, twins, insets, breaks."""

import math

import pytest

import pyplotrs as pp

from .conftest import decode_png, known
from .drawn import RED, data, frame, page, red, shapes, texts

BOX = pp.themes.default.replace(
    font_family=("Liberation Sans",), spines=("left", "bottom", "top", "right")
)


def lines(fig) -> list[tuple]:
    """Every unclipped straight segment, as ``(x0, y0, x1, y1)``."""
    runs = [r for s in shapes(fig) if s.stroke and not s.clipped for r in s.runs if len(r) == 2]
    return [(*a, *b) for a, b in runs]


def tick_marks(ax, fig, side, length=2.5):
    """Positions along ``side`` of the tick marks ``length`` points long."""
    left, top, right, bottom = frame(ax)
    edge = {"left": left, "right": right, "top": top, "bottom": bottom}[side]
    along, across = (0, 1) if side in ("top", "bottom") else (1, 0)
    return sorted(
        s[along]
        for s in lines(fig)
        if s[along] == s[along + 2]
        and abs(s[across] - edge) < 0.02
        and abs(abs(s[across + 2] - s[across]) - length) < 0.02
    )


def number(label):
    return float(label.replace("−", "-"))


SCALES = [
    {},
    {"xinverted": True, "yinverted": True},
    {"xlim": (12, -3), "ylim": (None, 4.5)},
    {"xticks": [0, 1, 5], "yticks": [-1, 2.5]},
    {"xscale": pp.scales.Symlog(2), "yscale": pp.scales.Symlog(1)},
]


@pytest.mark.parametrize(
    "settings", SCALES, ids=["linear", "reversed", "pinned", "manual", "symlog"]
)
def test_ticks_and_labels_stand_at_their_values(settings):
    fig, ax = pp.subplots()
    ax.line([0, 10], [-2, 7])
    ax.set(**settings)
    drawn = texts(fig)
    measure = fig._render().measure
    size = ax.theme.tick_label_size
    left, _, _, bottom = frame(ax)
    below = [(s, x + measure(s, size).width / 2) for s, (x, y) in drawn if y > bottom + 5]
    beside = [(s, y) for s, (x, y) in drawn if x < left and y <= bottom + size / 2]
    assert len(below) >= 3 and len(beside) >= 2
    up = measure("0", size)
    for s, x in below:
        assert x == pytest.approx(page(ax, number(s), 0)[0], abs=0.05), s
    for s, y in beside:
        middle = y - (up.ascent - up.depth) / 2
        assert middle == pytest.approx(page(ax, 0, number(s))[1], abs=0.05), s
    marks = tick_marks(ax, fig, "bottom"), tick_marks(ax, fig, "left")
    assert marks[0] == pytest.approx(sorted(x for _, x in below), abs=0.05)
    assert marks[1] == pytest.approx(sorted(page(ax, 0, number(s))[1] for s, _ in beside), abs=0.05)


@pytest.mark.parametrize("scale", ["log", "logit"])
def test_ticks_stand_at_their_values_on_curved_scales(scale):
    fig, ax = pp.subplots()
    ax.line([1, 2], [0.02, 0.97] if scale == "logit" else [0.5, 2000])
    ax.set(yscale=scale)
    fig.to_bytes("svg")
    want = sorted(page(ax, 1, v)[1] for v in ax.get_yticks())
    assert len(want) >= 3
    assert tick_marks(ax, fig, "left") == pytest.approx(want, abs=0.05)


def test_minor_ticks_divide_the_majors():
    fig, ax = pp.subplots()
    ax.set(xlim=(-0.6, 2.6), xticks=[0, 1, 2], xminor=4, ylim=(1, 1000), yscale="log")
    fig.to_bytes("svg")
    want = [page(ax, v / 4, 1)[0] for v in range(-2, 11) if v % 4]
    assert tick_marks(ax, fig, "bottom", 1.5) == pytest.approx(want, abs=0.05)
    want = [page(ax, 0, m * 10**k)[1] for k in range(3) for m in range(2, 10)]
    assert tick_marks(ax, fig, "left", 1.5) == pytest.approx(sorted(want), abs=0.05)


def test_ticks_can_point_inward_and_grow():
    theme = BOX.replace(tick_direction="in", tick_length=6)
    fig, ax = pp.subplots(theme=theme)
    ax.set(xlim=(0, 1), ylim=(0, 1))
    fig.to_bytes("svg")
    _, _, _, bottom = frame(ax)
    ticks = [
        s for s in lines(fig) if s[0] == s[2] and abs(s[1] - bottom) < 0.02 and s[1] - s[3] < 7
    ]
    assert len(ticks) >= 3 and all(a - b == pytest.approx(6, abs=0.01) for _, a, _, b in ticks)
    with pytest.raises(ValueError, match="tick_direction"):
        BOX.replace(tick_direction="sideways")


@pytest.mark.parametrize(
    "spines", [("left", "bottom"), ("top",), ("left", "bottom", "top", "right")]
)
def test_spines_run_along_the_plot_edges(spines):
    fig, ax = pp.subplots(theme=BOX.replace(spines=spines))
    ax.line([0, 1], [0, 1])
    got = {
        tuple(sorted(((a, b), (c, d))))
        for a, b, c, d in lines(fig)
        if math.dist((a, b), (c, d)) > 20
    }
    left, top, right, bottom = frame(ax)
    half = BOX.spine_width / 2
    ends = {
        "left": ((left, top), (left, bottom)),
        "bottom": ((left, bottom), (right, bottom)),
        "top": ((left, top), (right, top)),
        "right": ((right, top), (right, bottom)),
    }
    assert len(got) == len(spines)
    for side in spines:
        assert any(
            all(math.dist(p, q) < half + 0.02 for p, q in zip(line, ends[side], strict=True))
            for line in got
        ), side
    # Two spines that meet close their corner.
    if len(spines) == 4:
        assert (min(p[0] for line in got for p in line)) == pytest.approx(left - half, abs=0.01)


def test_grid_lines_run_through_the_ticks():
    fig, ax = pp.subplots(theme=BOX.replace(grid_color="r"))
    ax.set(xlim=(0, 4), ylim=(0, 2), xticks=[1, 3], yticks=[0.5], grid=True)
    got = {tuple(round(v, 1) for p in run for v in p) for s in red(fig) for run in s.runs}
    left, top, right, bottom = (round(v, 1) for v in frame(ax))
    x1, x3 = (round(page(ax, v, 0)[0], 1) for v in (1, 3))
    y = round(page(ax, 0, 0.5)[1], 1)
    assert got == {(x1, top, x1, bottom), (x3, top, x3, bottom), (left, y, right, y)}
    ax.set(grid=False)
    assert not red(fig)


def test_titles_and_axis_labels_are_centered_on_the_plot():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1])
    ax.set(title="Title", xlabel="time", ylabel="size")
    at = dict(texts(fig))
    left, top, right, bottom = frame(ax)
    render = fig._render()
    title = render.measure("Title", ax.theme.title_size, ax.theme.title_weight).width
    assert at["Title"][0] == pytest.approx((left + right - title) / 2, abs=0.05)
    assert at["Title"][1] < top
    label = render.measure("time", ax.theme.axis_label_size, ax.theme.axis_label_weight).width
    assert at["time"][0] == pytest.approx((left + right - label) / 2, abs=0.05)
    assert at["time"][1] > bottom + 10
    # Rotated text is reported in its own frame: centered on its anchor.
    label = render.measure("size", ax.theme.axis_label_size, ax.theme.axis_label_weight).width
    assert at["size"][0] == pytest.approx(-label / 2, abs=0.05)
    (cx, cy) = anchor(fig, "size")
    assert cy == pytest.approx((top + bottom) / 2, abs=0.05) and 0 < cx < left - 10
    for loc, x in (("left", left), ("right", right - title)):
        ax.set(title_loc=loc)
        assert dict(texts(fig))["Title"][0] == pytest.approx(x, abs=0.05)


def anchor(fig, label):
    """Where the group holding a rotated ``label`` is anchored."""
    svg = fig.to_bytes("svg").decode()
    group = svg[: svg.index(f">{label}<")].rpartition("matrix(")[2].partition(")")[0]
    return tuple(float(v) for v in group.split(",")[4:])


def test_hiding_the_frame_leaves_the_data_and_the_labels():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1], color=RED)
    ax.set(title="T", xlabel="x")
    ax.axis("off")
    assert {s for s, _ in texts(fig)} == {"x", "T"}
    assert not lines(fig) and len(red(fig)) == 1
    ax.axis("on")
    assert lines(fig)


@pytest.mark.parametrize("inverted", [False, True])
def test_equal_aspect_makes_units_equal(inverted):
    fig, ax = pp.subplots(figsize=(300, 150))
    ax.line([0, 10], [0, 1], color=RED)
    ax.set(aspect="equal", yinverted=inverted)
    fig.to_bytes("svg")
    (x0, y0), (x1, y1) = page(ax, 0, 0), page(ax, 1, 1)
    assert abs(x1 - x0) == pytest.approx(abs(y1 - y0), rel=1e-6)
    assert (y1 > y0) == inverted
    left, top, right, bottom = frame(ax)
    assert left > 0 and top > 0 and right <= 300 and bottom <= 150


# -- twins and insets -----------------------------------------------------------------------


def test_twinx_draws_on_its_own_scale():
    fig, ax = pp.subplots()
    ax.line([0, 10], [0, 1])
    twin = ax.twinx()
    twin.line([0, 5, 10], [100, 300, 200], color=RED)
    (line,) = red(fig)
    assert [data(twin, p) for p in line.points] == [
        pytest.approx(p, abs=0.05) for p in ((0, 100), (5, 300), (10, 200))
    ]
    assert frame(twin) == frame(ax)
    assert twin.get_ylim() == pytest.approx((90, 310))
    _, _, right, _ = frame(ax)
    labels = [(number(s), y) for s, (x, y) in texts(fig) if x > right]
    assert len(labels) >= 3
    up = fig._render().measure("0", ax.theme.tick_label_size)
    for v, y in labels:
        assert y - (up.ascent - up.depth) / 2 == pytest.approx(page(twin, 0, v)[1], abs=0.05)
    marks = tick_marks(ax, fig, "right")
    assert marks == pytest.approx(sorted(page(twin, 0, v)[1] for v, _ in labels), abs=0.05)


def test_twiny_draws_on_its_own_scale():
    fig, ax = pp.subplots()
    ax.line([0, 10], [0, 1])
    twin = ax.twiny()
    twin.scatter([100, 1000], [0.2, 0.9], color=RED)
    twin.set(xscale="log", xlabel="top")
    got = [data(twin, s.points[0]) for s in red(fig)]
    assert got == [pytest.approx(p, rel=1e-2) for p in ((100, 0.2), (1000, 0.9))]
    left, top, right, _ = frame(ax)
    want = sorted(page(twin, v, 0)[0] for v in twin.get_xticks())
    assert tick_marks(ax, fig, "top") == pytest.approx(want, abs=0.05)
    x, y = dict(texts(fig))["top"]
    assert left < x < right and y < top - 10


def test_a_twin_continues_the_color_cycle():
    _, ax = pp.subplots()
    ax.line([0, 1], [0, 1])
    assert ax.twinx().line([0, 1], [0, 1]).color == ax.theme.palette[1]


@known("AXS-07/AXS-18/UX-04")
def test_a_twin_shares_the_other_axis():
    _, ax = pp.subplots()
    ax.bar(["a", "b", "c"], [1, 2, 3])
    twin = ax.twinx()
    assert list(twin.scatter(["c", "a"], [1, 2]).xs) == [2, 0]
    _, ax = pp.subplots()
    ax.line([0, 10], [0, 1])
    twin = ax.twinx()
    twin.line([0, 20], [0, 1])
    assert ax.get_xlim() == twin.get_xlim() == pytest.approx((-1, 21))


@known("EXPERIENCE-V1")
def test_an_inset_on_a_twin_is_drawn():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1])
    ax.twinx().inset_axes((0.1, 0.1, 0.4, 0.4)).line([0, 1], [0, 1], color=RED)
    assert red(fig)


def test_an_inset_sits_at_its_fractions():
    fig, ax = pp.subplots()
    ax.set(xlim=(0, 10), ylim=(0, 10))
    inset = ax.inset_axes((0.5, 0.6, 0.3, 0.25))
    inset.line([5, 6, 7], [-1, 1, 0], color=RED)
    (line,) = red(fig)
    (x0, y0), (x1, y1) = page(ax, 5, 6), page(ax, 8, 8.5)
    assert frame(inset) == pytest.approx((x0, y1, x1, y0), abs=0.01)
    assert [data(inset, p) for p in line.points] == [
        pytest.approx(p, abs=0.02) for p in ((5, -1), (6, 1), (7, 0))
    ]
    # It hides what lies beneath it.
    order = shapes(fig)
    cover = next(s for s in order if s.fill == (255, 255, 255, 255) and s.bounds == near_box(inset))
    assert order.index(cover) < order.index(line)


def near_box(ax):
    return pytest.approx(frame(ax), abs=0.02)


# -- broken axes --------------------------------------------------------------------------------


@pytest.mark.parametrize("inverted", [False, True])
@pytest.mark.parametrize("axis", "xy")
def test_a_broken_axis_places_each_piece(axis, inverted):
    fig, ax = pp.subplots(figsize=(200, 200))
    values, other = [5, 50, 95], [1, 2, 3]
    ax.scatter(*((values, other) if axis == "x" else (other, values)), color=RED, size=8)
    ax.set(**{f"{axis}break": (10, 90), f"{axis}lim": (0, 100), f"{axis}inverted": inverted})
    if inverted:
        ax.set(**{f"{axis}lim": (100, 0)})
    _, _, rows = decode_png(fig.to_bytes("png", dpi=72))
    left, top, right, bottom = frame(ax)
    # Two equal pieces around a 5 pt gap; 5 and 95 are halfway along theirs.
    start, length = (left, right - left) if axis == "x" else (top, bottom - top)
    quarter = (length - 5) / 4
    ends = [start + quarter, start + length - quarter]
    if inverted == (axis == "x"):
        ends.reverse()
    reds = [
        (i % (len(row) // 4), y)
        for y, row in enumerate(rows)
        for i in range(len(row) // 4)
        if row[4 * i] > 200 and row[4 * i + 1] < 60
    ]
    want = [
        (at, page(ax, 0, v)[1]) if axis == "x" else (page(ax, v, 0)[0], at)
        for at, v in zip(ends, (1, 3), strict=True)
    ]
    for x, y in want:
        near = [p for p in reds if math.dist(p, (x - 0.5, y - 0.5)) < 5]
        assert len(near) == pytest.approx(math.pi * 16, rel=0.35)
        reds = [p for p in reds if p not in near]
    assert not reds  # the point inside the break is not drawn


def test_break_marks_and_ticks_flank_the_gap():
    fig, ax = pp.subplots(theme=BOX)
    ax.line([0, 100], [0, 1])
    ax.set(xbreak=(10, 90), margin=0)
    fig.to_bytes("svg")
    left, top, right, bottom = frame(ax)
    mid = (left + right) / 2
    slanted = [s for s in lines(fig) if s[0] != s[2] and s[1] != s[3]]
    assert {(round((a + c) / 2, 1), round((b + d) / 2, 1)) for a, b, c, d in slanted} == {
        (round(mid + dx, 1), round(y, 1)) for dx in (-2.5, 2.5) for y in (top, bottom)
    }
    ticks = tick_marks(ax, fig, "bottom")
    assert not [x for x in ticks if mid - 2.4 < x < mid + 2.4]
    assert min(ticks) == pytest.approx(left, abs=0.05) and max(ticks) > mid
    assert len(ticks) == len([s for s, (_, y) in texts(fig) if y > bottom + 5])


@pytest.mark.parametrize(
    ("scale", "limits", "cut", "sizes"),
    [("linear", (0, 10), (2, 6), (2, 4)), ("log", (1, 1e5), (10, 1e3), (1, 2))],
)
def test_pieces_are_as_long_as_what_they_show(scale, limits, cut, sizes):
    fig, ax = pp.subplots()
    values = [0, 1, 8, 10] if scale == "linear" else [1, 3, 1e4, 1e5]
    ax.set(xscale=scale, xlim=limits, xbreak=cut, xticks=values)
    fig.to_bytes("svg")
    left, _, right, _ = frame(ax)
    unit = (right - left - 5) / sum(sizes)

    def at(v):
        t = ax.xaxis.scale.transform
        if v <= cut[0]:
            return left + unit * sizes[0] * (t(v) - t(limits[0])) / (t(cut[0]) - t(limits[0]))
        return right - unit * sizes[1] * (t(limits[1]) - t(v)) / (t(limits[1]) - t(cut[1]))

    assert tick_marks(ax, fig, "bottom") == pytest.approx([at(v) for v in values], abs=0.05)


def test_the_last_tick_label_stays_on_the_page():
    fig, ax = pp.subplots()
    ax.set(xlim=(0, 1), xticks=[0, 1], xticklabels=["the first label", "the last label"])
    measure, size = fig._render().measure, ax.theme.tick_label_size
    at = dict(texts(fig))
    assert at["the first label"][0] >= 0
    assert at["the last label"][0] + measure("the last label", size).width <= fig.size[0]


def test_a_manual_label_keeps_its_tick():
    _, ax = pp.subplots()
    ax.set(xlim=(0.5, 3), xticks=[0, 1, 2, 3], xticklabels=["zero", "one", "two", "three"])
    assert (ax.get_xticks(), ax.get_xticklabels()) == ([1, 2, 3], ["one", "two", "three"])


def test_two_twins_stand_side_by_side():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1])
    for lo in (1000, 5000):
        ax.twinx().line([0, 1], [lo, lo + 40])
    canvas = fig._render()
    right = frame(ax)[2]
    columns = {}
    for s, (x, y) in texts(fig):
        if x > right and y < frame(ax)[3] + 5:
            columns.setdefault(s[0], []).append(
                (x, x + canvas.measure(s, ax.theme.tick_label_size).width)
            )
    first, second = columns["1"], columns["5"]
    assert max(b for _, b in first) < min(a for a, _ in second)
    assert max(b for _, b in second) <= fig.size[0]


def test_the_plot_area_can_be_filled():
    fig, ax = pp.subplots(theme=BOX.replace(axes_facecolor=(9, 99, 199)))
    ax.line([0, 1], [0, 1])
    ax.twinx().line([0, 1], [5, 6])
    (face,) = [s for s in shapes(fig) if s.fill == (9, 99, 199, 255)]
    assert face.bounds == pytest.approx(frame(ax), abs=0.02)
    assert shapes(fig)[0] == face  # below everything else


def test_a_broken_axis_keeps_its_minor_ticks():
    fig, ax = pp.subplots()
    ax.set(xlim=(0, 10), xbreak=(3, 7), xticks=[0, 1, 2, 8, 9, 10], xminor=2)
    fig.to_bytes("svg")
    assert len(tick_marks(ax, fig, "bottom", 1.5)) >= 4


@pytest.mark.parametrize("axis", "xy")
def test_break_marks_cross_the_spine_on_both_sides_of_the_gap(axis):
    fig, ax = pp.subplots()
    ax.set(**{f"{axis}lim": (0, 10), f"{axis}break": (3, 7)})
    slanted = [s for s in lines(fig) if s[0] != s[2] and s[1] != s[3]]
    left, _, _, bottom = frame(ax)
    assert len(slanted) == 2 and all(math.dist(s[:2], s[2:]) > 4 for s in slanted)
    middles = [((a + c) / 2, (b + d) / 2) for a, b, c, d in slanted]
    along, across, spine = (0, 1, bottom) if axis == "x" else (1, 0, left)
    assert [m[across] for m in middles] == pytest.approx([spine] * 2, abs=0.02)
    assert abs(middles[0][along] - middles[1][along]) == pytest.approx(5, abs=0.02)


def test_the_shared_multiplier_stays_on_the_page():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 5e7])
    ax.set(title="t")
    measure = fig._render().measure
    ascent = measure("0", ax.theme.tick_label_size).ascent
    raised = [y for s, (_, y) in texts(fig) if s in "×10"]
    top = frame(ax)[1]
    corner = [y for y in raised if y < top]
    assert corner and min(corner) - ascent >= 0
    title = dict(texts(fig))["t"][1]
    assert measure("t", ax.theme.title_size).ascent <= title < min(corner) - ascent


def test_marks_stack_by_zorder_then_by_call():
    fig, ax = pp.subplots()
    ax.bar([1], [1], color=RED, zorder=2)
    ax.bar([1], [2], color="lime")
    ax.bar([1], [3], color="b")
    ax.axhline(1, color="k", zorder=-1)
    drawn = [s.fill or s.stroke for s in shapes(fig) if s.clipped]
    assert drawn == [(0, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255), RED]


def test_a_right_axis_label_is_centered_outside_its_ticks():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1])
    ax.twinx().line([0, 1], [1000, 2000])
    ax._twins[0][0].set(ylabel="right")
    measure = fig._render().measure
    _, top, _, bottom = frame(ax)
    x, y = anchor(fig, "right")
    numbers = [a + measure(s, 8).width for s, (a, _) in texts(fig) if s in ("1000", "2000")]
    assert len(numbers) == 2 and y == pytest.approx((top + bottom) / 2, abs=0.05)
    assert max(numbers) + 2 < x < fig.size[0]


def test_pieces_with_one_multiplier_show_it_once():
    fig, ax = pp.subplots()
    ax.set(xlim=(0, 5e7), xbreak=(1.2e7, 3.8e7), ylim=(0, 1))
    fig.to_bytes("svg")
    assert [s for s, _ in texts(fig)].count("×") == 1
    assert max(len(s) for s, _ in texts(fig)) <= 4  # not written out in full


def test_grid_lines_stand_at_the_ticks_of_each_piece():
    fig, ax = pp.subplots(theme=pp.themes.default.replace(grid=True))
    ax.set(xlim=(0, 10), xbreak=(3, 7), xticks=[0, 1, 2, 8, 9, 10], ylim=(0, 1), yticks=[0, 1])
    fig.to_bytes("svg")
    left, top, right, bottom = frame(ax)
    rules = [s for s in shapes(fig) if s.stroke == ax.theme.grid_color]
    runs = [tuple(v for p in run for v in p) for s in rules for run in s.runs]
    upright = sorted(a for a, b, c, d in runs if a == c)
    assert len(upright) == 6
    assert upright == pytest.approx(sorted(tick_marks(ax, fig, "bottom")), abs=0.02)
    ends = [y for a, b, c, d in runs if a == c for y in sorted((b, d))]
    assert ends == pytest.approx([top, bottom] * 6, abs=0.02)
    level = sorted((min(a, c), max(a, c)) for a, b, c, d in runs if b == d)
    middle = (left + right) / 2  # the gap, which no line crosses
    pieces = [(left, middle - 2.5)] * 2 + [(middle + 2.5, right)] * 2
    assert sum(level, ()) == pytest.approx(sum(pieces, ()), abs=0.02)
