"""Legends and colorbars: keys, order, position, and that they match the marks."""

import pytest

import pyplotrs as pp
from pyplotrs._legend import LOCATIONS

from .conftest import decode_png, pixel
from .drawn import RED, frame, shapes, texts
from .lettering import collisions, off_page, written

GRID = [[0.0, 1.0], [2.0, 3.0]]


# -- keys ---------------------------------------------------------------------------------


def key_shapes(fig, label="k"):
    """The shapes drawn left of ``label`` in its legend row."""
    x, y = dict(texts(fig))[label]
    return [
        s
        for s in shapes(fig)
        if s.kind != "image"
        and not s.clipped
        and x - 30 < s.bounds[0]
        and s.bounds[2] < x
        and abs((s.bounds[1] + s.bounds[3]) / 2 - (y - 3)) < 4
    ]


LINE = {"color": RED, "label": "k"}
PATCH = {**LINE, "alpha": 1}
D2 = ([0, 1, 2], [1, 3, 2])

KEYS = {
    "line": (lambda ax: ax.line(*D2, **LINE, linewidth=2, linestyle="--"), "line"),
    "line marker": (lambda ax: ax.line(*D2, **LINE, marker="s"), "line+marker"),
    "scatter": (lambda ax: ax.scatter(*D2, **LINE), "marker"),
    "step": (lambda ax: ax.step(*D2, **LINE), "line"),
    "stairs": (lambda ax: ax.stairs([1, 2], **LINE), "line"),
    "stairs fill": (lambda ax: ax.stairs([1, 2], fill=True, **LINE), "patch"),
    "stem": (lambda ax: ax.stem(*D2, **LINE), "line+marker"),
    "errorbar": (lambda ax: ax.errorbar(*D2, yerr=1, **LINE), "bar+marker"),
    "bar": (lambda ax: ax.bar(*D2, **LINE), "patch"),
    "barh": (lambda ax: ax.barh(*D2, **LINE), "patch"),
    "grouped_bar": (lambda ax: ax.grouped_bar([1], {"k": [1]}, color=RED), "patch"),
    "hist": (lambda ax: ax.hist([1, 2, 2], **LINE), "patch"),
    "hist step": (lambda ax: ax.hist([1, 2, 2], histtype="step", **LINE), "line"),
    "fill_between": (lambda ax: ax.fill_between(*D2, **PATCH), "patch"),
    "fill_betweenx": (lambda ax: ax.fill_betweenx(*D2, **PATCH), "patch"),
    "boxplot": (lambda ax: ax.boxplot([[1, 2, 3]], **LINE), "patch"),
    "violinplot": (lambda ax: ax.violinplot([[1, 2, 3]], **LINE), "patch"),
    "swarmplot": (lambda ax: ax.swarmplot([[1, 2, 3]], color=RED, label="k"), "marker"),
    "contour": (lambda ax: ax.contour(GRID, color="r", label="k"), "line"),
    "quiver": (lambda ax: ax.quiver([0], [0], [1], [1], **LINE), "line"),
    "streamplot": (lambda ax: ax.streamplot([0, 1], [0, 1], GRID, GRID, **LINE), "line"),
    "hlines": (lambda ax: ax.hlines([1], 0, 1, **LINE), "line"),
    "vlines": (lambda ax: ax.vlines([1], 0, 1, **LINE), "line"),
    "eventplot": (lambda ax: ax.eventplot([1, 2], color=RED, label="k"), "line"),
    "axhline": (lambda ax: ax.axhline(1, **LINE), "line"),
    "axvline": (lambda ax: ax.axvline(1, **LINE), "line"),
    "axhspan": (lambda ax: ax.axhspan(0, 1, **PATCH), "patch"),
    "axvspan": (lambda ax: ax.axvspan(0, 1, **PATCH), "patch"),
    "axline": (lambda ax: ax.axline((0, 0), slope=1, **LINE), "line"),
    "polygon": (lambda ax: ax.polygon([(0, 0), (1, 0), (0, 1)], color=RED, label="k"), "patch"),
    "rectangle": (lambda ax: ax.rectangle((0, 0), 1, 1, color=RED, label="k"), "patch"),
    "ellipse": (lambda ax: ax.ellipse((0, 0), 1, 1, color=RED, label="k"), "patch"),
    "circle": (lambda ax: ax.circle((0, 0), 1, color=RED, label="k"), "patch"),
    "arrow": (lambda ax: ax.arrow(0, 0, 1, 1, **LINE), "line"),
}
NO_LABEL = "stackplot pie imshow pcolormesh contourf hist2d hexbin scalebar bracket text annotate"


def test_every_mark_is_covered():
    """A new plotting method has to say here how it appears in a legend."""
    settings = "set axis legend twinx twiny inset_axes secondary_xaxis secondary_yaxis"
    marks = {n for n in vars(pp.Axes) if not n.startswith("_") and not n.startswith("get_")}
    marks = {n for n in marks if callable(getattr(pp.Axes, n))}
    assert marks == {*KEYS, *NO_LABEL.split(), *settings.split()} & marks
    assert {k.split()[0] for k in KEYS} <= marks


@pytest.mark.parametrize("name", KEYS)
def test_the_legend_key_looks_like_its_mark(name):
    draw, kind = KEYS[name]
    fig, ax = pp.subplots()
    ax.set(xlim=(90, 91), ylim=(90, 91))  # keep the mark itself out of sight
    draw(ax)
    ax.legend("upper left")
    key = [s for s in key_shapes(fig) if RED in (s.fill, s.stroke)]
    wide = [s for s in key if s.stroke == RED and s.bounds[2] - s.bounds[0] > 15]
    tall = [s for s in key if s.stroke == RED and s.bounds[3] - s.bounds[1] > 5]
    markers = [s for s in key if s.kind == "marker"]
    patches = [s for s in key if s.kind == "path" and (s.fill or len(s.points) > 2)]
    assert (bool(wide), bool(markers), bool(patches), bool(tall)) == {
        "line": (True, False, False, False),
        "line+marker": (True, True, False, False),
        "marker": (False, True, False, False),
        "bar+marker": (False, True, False, True),
        "patch": (bool(wide), False, True, bool(tall)),
    }[kind]
    if name == "line":
        assert wide[0].width == 2 and wide[0].dash
    if markers and wide:
        left, _, right, _ = wide[0].bounds
        assert markers[0].points[0][0] == pytest.approx((left + right) / 2, abs=0.05)


def test_stacks_and_pies_label_each_part():
    fig, (ax, bx) = pp.subplots(1, 2)
    colors = ["r", (0, 0, 255), (0, 128, 0)]
    ax.stackplot([0, 1], [1, 2], [2, 1], [1, 1], labels=["a", "b", "c"], color=colors)
    bx.pie([1, 2, 1], labels=["d", "e", "f"], color=colors)
    ax.legend("upper left")
    bx.legend("upper left")
    fig.to_bytes("svg")
    seen = {}
    for s, (x, y) in texts(fig):
        beside = [q for q in shapes(fig) if q.fill and x - 26 < q.bounds[0] < q.bounds[2] < x]
        beside = [q for q in beside if q.bounds[1] < y - 2 < q.bounds[3] and not q.clipped]
        if beside and s in "abcdef":
            seen[s] = beside[-1].fill[:3]
    assert seen == dict(zip("abcdef", [(255, 0, 0), (0, 0, 255), (0, 128, 0)] * 2, strict=True))


# -- layout -------------------------------------------------------------------------------------


def legend_box(fig, ax):
    """``(left, top, right, bottom)`` of the legend's frame."""
    edge = ax.theme.legend_edgecolor
    return next(s.bounds for s in shapes(fig) if s.stroke == edge and s.fill and not s.clipped)


@pytest.mark.parametrize("loc", [loc for loc in LOCATIONS[1:] if "outside" not in loc])
def test_the_legend_goes_where_it_is_told(loc):
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1], label="a")
    ax.legend(loc)
    left, top, right, bottom = legend_box(fig, ax)
    fl, ft, fr, fb = frame(ax)
    x = "left" if "left" in loc else "right" if "right" in loc else "center"
    y = "upper" if "upper" in loc else "lower" if "lower" in loc else "center"
    assert {"left": left - fl, "right": fr - right, "center": 6}[x] == pytest.approx(6, abs=0.05)
    assert {"upper": top - ft, "lower": fb - bottom, "center": 6}[y] == pytest.approx(6, abs=0.05)
    if x == "center":
        assert left + right == pytest.approx(fl + fr, abs=0.05)
    if y == "center":
        assert top + bottom == pytest.approx(ft + fb, abs=0.05)


def test_entries_run_down_the_columns_in_order():
    def box(**options):
        fig, ax = pp.subplots(figsize=(400, 300))
        for name in "abcde":
            ax.line([0, 1], [0, 1], label=name)
        ax.legend("upper left", **options)
        at = {s: p for s, p in texts(fig) if s in "abcde"}
        left, top, right, bottom = legend_box(fig, ax)
        assert all(left < x < right and top < y < bottom for x, y in at.values())
        return at, (right - left, bottom - top), fig, ax

    one, (w1, h1), fig, _ = box()
    assert sorted(one, key=lambda s: one[s][1]) == list("abcde")
    assert one["b"][1] - one["a"][1] > 1.5 * fig.theme.legend_size
    two, (w2, h2), *_ = box(ncols=2)
    assert w2 > w1 and h2 < h1
    assert [two[s][0] for s in "ab"] == [two["c"][0]] * 2 and two["d"][0] == two["e"][0]
    assert two["d"][0] > two["a"][0] and two["d"][1] == two["a"][1]
    _, (_, h3), fig, _ = box(title="Title")
    assert h3 > h1 and "Title" in dict(texts(fig))
    assert box(fontsize=14)[1][1] > h1
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1], label="a")
    ax.legend(frameon=False)
    with pytest.raises(StopIteration):
        legend_box(fig, ax)


@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: ax.line([0, 1, 2, 3], [0, 0.1, 0.2, 3], color=RED),
        lambda ax: ax.bar([0, 1, 2, 3], [4, 3, 1, 1], color=RED),
        lambda ax: ax.hist([1] * 9 + [2] * 5 + [3, 4], 4, color=RED),
        lambda ax: ax.fill_between([0, 1, 2, 3], [3, 3, 0.5, 0.2], color=RED, alpha=1),
        lambda ax: ax.scatter([0, 0.1, 3, 2.9], [0, 3, 0, 0.1], color=RED),
        lambda ax: ax.polygon([(0, 0), (3, 0), (0, 3)], color=RED),
        pytest.param(
            lambda ax: (ax.vlines([2.7], -9, 9, color=RED), ax.set(xlim=(0, 3), ylim=(0, 3))),
            id="line crossing",
        ),
        pytest.param(
            lambda ax: ax.boxplot([[0, 1, 2], [0, 1, 2], [0, 5, 9]], color=RED, width=0.9),
            id="boxplot",
        ),
    ],
)
def test_best_leaves_the_data_uncovered(draw):
    fig, ax = pp.subplots()
    draw(ax)
    ax._artists[0].label = "a label"
    ax.legend()
    left, top, right, bottom = legend_box(fig, ax)
    _, _, bare = decode_png(fig.to_bytes("png", dpi=72))
    ax._legend = None
    _, _, rows = decode_png(fig.to_bytes("png", dpi=72))
    covered = [
        (x, y)
        for y in range(round(top), round(bottom))
        for x in range(round(left), round(right))
        if pixel(rows, x, y)[1] < 100
    ]
    assert not covered and rows != bare


def test_a_figure_legend_collects_every_axes_once():
    fig = pp.figure(nrows=1, ncols=3, figsize=(600, 200))
    a, b, c = fig.add_axes(0, 0), fig.add_axes(0, 1, projection="polar"), fig.add_axes(0, 2)
    a.line([0, 1], [0, 1], label="both")
    a.twinx().line([0, 1], [0, 1], label="twin")
    b.line([0, 1], [0, 1], label="polar")
    c.line([0, 1], [0, 1], label="both")
    fig.legend()
    names = [s for s, _ in texts(fig)]
    assert [names.count(n) for n in ("both", "twin", "polar")] == [1, 1, 1]
    x = dict(texts(fig))["both"][0]
    assert x > frame(c)[2]


# -- colorbars -----------------------------------------------------------------------------------


def strip(fig):
    """The colorbar's ``(bounds, rows)``: the only image outside the plot."""
    (s,) = [s for s in shapes(fig) if s.kind == "image" and not s.clipped]
    _, _, rows = decode_png(s.png)
    return s.bounds, rows


@pytest.mark.parametrize("orientation", ["vertical", "horizontal"])
@pytest.mark.parametrize("norm", ["linear", "log", pp.norms.TwoSlopeNorm(3), "boundary"])
def test_colorbar_labels_stand_beside_their_colors(norm, orientation):
    edges = [1, 2, 5, 10]
    given = pp.norms.BoundaryNorm(edges) if norm == "boundary" else norm
    fig, ax = pp.subplots()
    im = ax.imshow([[1.0, 2.0], [5.0, 10.0]], norm=None if norm == "linear" else given)
    fig.colorbar(im, orientation=orientation, ticks=[1, 2, 5, 10], formatter="v{x:g}")
    (left, top, right, bottom), rows = strip(fig)
    assert left > frame(ax)[2] if orientation == "vertical" else top > frame(ax)[3]
    measure = fig._render().measure
    size = ax.theme.tick_label_size
    drawn = [(float(s[1:]), p) for s, p in texts(fig) if s.startswith("v")]
    assert [v for v, _ in drawn] == [1, 2, 5, 10]
    for v, (x, y) in drawn:
        e = measure(f"v{v:g}", size)
        if orientation == "vertical":
            f = (bottom - (y - (e.ascent - e.depth) / 2)) / (bottom - top)
        else:
            f = (x + e.width / 2 - left) / (right - left)
        want = edges.index(v) / 3 if norm == "boundary" else im.norm(v)
        assert f == pytest.approx(want, abs=0.01), v
        if norm == "boundary":
            continue
        i = min(int(f * 256), 255)
        px = pixel(rows, 0, 255 - i) if orientation == "vertical" else pixel(rows, i, 0)
        assert px == pytest.approx(im.cmap(im.norm(v)), abs=4), v


def test_colorbar_options():
    def bounds(**options):
        fig, ax = pp.subplots()
        im = ax.imshow(GRID)
        fig.colorbar(im, **options)
        return strip(fig)[0], texts(fig), frame(ax)

    (_, top, _, bottom), _, (_, ft, _, fb) = bounds()
    assert (top, bottom) == pytest.approx((ft, fb), abs=0.01)
    (_, t2, _, b2), _, _ = bounds(shrink=0.5)
    assert b2 - t2 == pytest.approx((bottom - top) / 2, abs=0.01)
    assert t2 + b2 == pytest.approx(top + bottom, abs=0.01)
    assert "units" in dict(bounds(label="units")[1])
    fig, ax = pp.subplots()
    with pytest.raises(ValueError, match="orientation"):
        fig.colorbar(ax.imshow(GRID), orientation="sideways")
    other, _ = pp.subplots()
    with pytest.raises(ValueError, match="not in this figure"):
        other.colorbar(ax.imshow(GRID))


@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: ax.scatter([0, 1], [0, 1], c=[0, 1]),
        lambda ax: ax.line([0, 1], [0, 1], c=[0, 1]),
        lambda ax: ax.imshow(GRID),
        lambda ax: ax.pcolormesh([0, 1, 5], [0, 1, 2], GRID),
        lambda ax: ax.contourf(GRID),
        lambda ax: ax.hist2d([0, 1], [0, 1], bins=2),
        lambda ax: ax.hexbin([0, 1, 1], [0, 1, 1], gridsize=3),
    ],
    ids=["scatter", "line", "imshow", "mesh", "contourf", "hist2d", "hexbin"],
)
def test_every_colormapped_mark_takes_a_colorbar(draw):
    fig, ax = pp.subplots()
    fig.colorbar(draw(ax), label="value")
    assert strip(fig) and "value" in dict(texts(fig))


def test_columns_are_as_wide_as_their_own_entries():
    fig, ax = pp.subplots(figsize=(400, 300))
    names = ["a long entry", "a longer entry still", "c", "d"]
    for name in names:
        ax.line([0, 1], [0, 1], label=name)
    ax.legend("upper left", ncols=2)
    measure, size = fig._render().measure, ax.theme.legend_size
    at = {s: x for s, (x, _) in texts(fig) if s in names}
    ends = {s: x + measure(s, size).width for s, x in at.items()}
    assert at["c"] == at["d"]
    # Between the columns: a gap, a key and the space after the key.
    assert 25 < at["c"] - ends["a longer entry still"] < 45
    assert 0 < legend_box(fig, ax)[2] - max(ends["c"], ends["d"]) < 10


def test_a_crowded_colorbar_labels_the_right_levels():
    fig, ax = pp.subplots()
    ramp = [[float(c) for c in range(21)]] * 2
    fig.colorbar(ax.contourf(ramp, levels=list(range(0, 21))))
    drawn = texts(fig)
    right = frame(ax)[2]
    labels = sorted((y, float(s)) for s, (x, y) in drawn if x > right)
    assert 4 <= len(labels) <= 8
    # Evenly spaced levels: position and value are proportional.
    (y0, v0), (y1, v1) = labels[0], labels[-1]
    top, bottom = next(
        (s.bounds[1], s.bounds[3]) for s in shapes(fig) if s.kind == "image" and s.bounds[0] > right
    )
    assert (v0 - v1) / (y1 - y0) == pytest.approx(20 / (bottom - top), rel=0.01)
    assert all(
        v == pytest.approx(v1 + (y1 - y) * (v0 - v1) / (y1 - y0), abs=0.05) for y, v in labels
    )


def test_marks_on_a_twin_join_the_legend():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1], label="left")
    ax.twinx().bar([0, 1], [5, 6], label="right", edgecolor=RED)
    ax.legend("upper left")
    assert {"left", "right"} <= set(dict(texts(fig)))
    (edge,) = [s for s in shapes(fig) if s.stroke == RED and not s.clipped]
    assert 0 < edge.width <= 1


@pytest.mark.parametrize("orientation", ["vertical", "horizontal"])
def test_a_colorbar_clears_the_tick_labels(orientation):
    fig, ax = pp.subplots()
    cs = ax.contourf([[0.0, 1.0, 5.0]] * 3, levels=[0, 1, 2, 5])
    fig.colorbar(cs, orientation=orientation)
    ax.set(xlabel="below")
    canvas, size = fig._render(), ax.theme.tick_label_size
    _, _, right, bottom = frame(ax)
    strip = [s for s in shapes(fig) if s.kind == "image" and not s.clipped][-1]
    if orientation == "horizontal":
        assert strip.bounds[1] > dict(texts(fig))["below"][1] > bottom
        assert strip.bounds[3] < max(y for _, (_, y) in texts(fig)) < fig.size[1]
    else:
        assert strip.bounds[0] > right
        ends = [x + canvas.measure(s, size).width for s, (x, _) in texts(fig) if x > right]
        assert len(ends) == 4 and max(ends) <= fig.size[0]
    # One flat color per band, the same as in the plot.
    w, h, rows = decode_png(strip.png)
    colors = {pixel(rows, x, y) for x in range(w) for y in range(h)}
    assert colors == {cs.cmap((i + 0.5) / 3) for i in range(3)}


def test_a_colorbar_clears_a_twin_axis():
    fig, ax = pp.subplots()
    fig.colorbar(ax.imshow([[0.0, 1.0]], aspect="auto"))
    ax.twinx().line([0, 1], [5000, 6000])
    canvas, size = fig._render(), ax.theme.tick_label_size
    strip = [s for s in shapes(fig) if s.kind == "image"][-1].bounds
    ends = [x + canvas.measure(s, size).width for s, (x, _) in texts(fig) if s in ("5000", "6000")]
    assert len(ends) == 2 and max(ends) < strip[0]


def test_colorbar_ticks_outside_the_range_are_left_out():
    fig, ax = pp.subplots()
    fig.colorbar(ax.imshow([[1.0, 2.0]]), ticks=[0, 1, 1.5, 2, 3], formatter="v{x:g}")
    assert [s for s, _ in texts(fig) if s.startswith("v")] == ["v1", "v1.5", "v2"]


@pytest.mark.parametrize("loc", ["right", "bottom"])
def test_a_figure_legend_stands_beside_the_plots(loc):
    fig, axs = pp.subplots(1, 2, figsize=(500, 200))
    for i, ax in enumerate(axs):
        ax.line([0, 1], [0, 1], label=f"entry {i}")
    fig.legend(loc)
    canvas = fig._render()
    ends = [
        (x, y, x + canvas.measure(s, fig.theme.legend_size).width)
        for s, (x, y) in texts(fig)
        if s.startswith("entry")
    ]
    w, h = fig.size
    (l0, top, _, bottom), (_, _, r1, _) = map(frame, axs)
    assert len(ends) == 2 and all(0 < x < end < w and 0 < y < h for x, y, end in ends)
    if loc == "right":
        assert min(x for x, _, _ in ends) > r1 + 10
        middle = sum(y for _, y, _ in ends) / 2
        assert middle == pytest.approx((top + bottom) / 2, abs=15)
    else:
        assert min(y for _, y, _ in ends) > bottom + 20 and ends[0][1] == ends[1][1]
        assert (ends[0][0] + ends[1][2]) / 2 == pytest.approx((l0 + r1) / 2, abs=25)


def test_3d_marks_have_keys_like_themselves():
    fig, ax = pp.subplots(projection="3d")
    ax.scatter([0], [0], [0], color=RED, label="points")
    ax.line([0, 1], [0, 1], [0, 1], color="lime", linewidth=2, label="line")
    ax.bar3d([0], [0], [0], 1, 1, 1, color="b", label="boxes")
    ax.legend()
    left = min(x for s, (x, _) in texts(fig) if s in ("points", "line", "boxes"))
    keys = [s for s in shapes(fig) if left - 30 < s.bounds[0] and s.bounds[2] < left]
    dot = [s for s in keys if s.fill == RED]
    rule = [s for s in keys if s.stroke == (0, 255, 0, 255)]
    patch = [s for s in keys if s.fill == (0, 0, 255, 255)]
    assert (len(dot), len(rule), len(patch)) == (1, 1, 1)
    assert rule[0].width == 2 and rule[0].bounds[1] == rule[0].bounds[3]
    height = patch[0].bounds[3] - patch[0].bounds[1]
    assert 4 < height < fig.theme.legend_size


# -- outside the plot ----------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["2d", "polar", "3d"])
@pytest.mark.parametrize("loc", ["outside right", "outside bottom"])
def test_a_legend_outside_has_its_own_room(kind, loc):
    def draw(loc):
        fig, ax = pp.subplots(projection=None if kind == "2d" else kind, figsize=(300, 240))
        values = [[1, 2, 3]] * (3 if kind == "3d" else 2)
        mark = ax.line(*values, c=[1, 2, 3], label="a line with a name")
        fig.colorbar(mark, label="beside", orientation="vertical")
        if kind == "2d":
            ax.set(xlabel="below")
        ax.legend(loc)
        assert not collisions(fig) and not off_page(fig)
        return {t.text: t.corners for t in written(fig)}

    at, before = draw(loc), draw("upper left")
    xs, ys = zip(*at["a line with a name"], strict=True)
    others = [p for text, corners in at.items() if text != "a line with a name" for p in corners]
    if loc == "outside right":  # beyond the colorbar as well
        assert min(xs) > max(x for x, _ in others)
        assert max(x for x, _ in at["beside"]) < max(x for x, _ in before["beside"]) - 50
    else:
        assert min(ys) > max(y for _, y in others)


def test_a_legend_below_may_be_wider_than_its_plot():
    fig, axs = pp.subplots(1, 3, figsize=(640, 200))
    for ax in axs:
        ax.line([1, 2], [1, 2], label="a name that is wider than this plot")
    axs[0].legend("outside bottom")
    axs[1].legend("outside right")
    assert not off_page(fig) and not collisions(fig)


def test_a_legend_beside_lines_up_with_the_top():
    fig, ax = pp.subplots(figsize=(300, 200))
    for i in range(12):
        ax.line([1, 2], [1, i], label=f"line {i}")
    ax.legend("outside right")  # taller than the plot would be
    assert not off_page(fig)
