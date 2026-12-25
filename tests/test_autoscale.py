"""Where the view ends: margins, the values marks rest on, pins and sharing."""

import math

import pytest

import pyplotrs as pp

from .drawn import RED, red

GRID = [[1.0, 2.0, 3.0], [3.0, 4.0, 5.0]]
FLIERS = [[1, 2, 3, 4, 5, 6, 7, 8, 9, 40, -20]]


def middle(shape):
    x0, y0, x1, y1 = shape.bounds
    return (x0 + x1) / 2, (y0 + y1) / 2


def view(draw, axis="y", **settings):
    _, ax = pp.subplots()
    draw(ax)
    ax.set(**settings)
    return ax.get_xlim() if axis == "x" else ax.get_ylim()


@pytest.mark.parametrize(
    ("draw", "axis", "want"),
    [
        # Marks with a base stop there; the other end keeps its 5%.
        (lambda ax: ax.stackplot([0, 1], [3, 4], [2, 6]), "y", (0, 10.5)),
        (lambda ax: ax.stackplot([0, 1], [-3, -4]), "y", (-4.2, 0)),
        (lambda ax: ax.bar([0, 1], [3, 5], bottom=10), "y", (10, 15.25)),
        (lambda ax: ax.bar([0, 1], [3, 5], bottom=-4), "y", (-4, 1.25)),
        (lambda ax: ax.bar([0, 1], [-3, -5]), "y", (-5.25, 0)),
        (lambda ax: ax.bar([0, 1], [-5, 5]), "y", (-5.5, 5.5)),
        (lambda ax: ax.bar([0, 1], [4, 2], bottom=[0, 4]), "y", (-0.3, 6.3)),
        (lambda ax: ax.bar([0, 1], [4, 2], width=1), "x", (-0.6, 1.6)),
        (lambda ax: ax.barh([0, 1], [3, 5], left=10), "x", (10, 15.25)),
        (lambda ax: ax.hist([1, 2, 2, 3], 3), "y", (0, 2.1)),
        (lambda ax: ax.stairs([3, 5], bottom=1, fill=True), "y", (1, 5.2)),
        (lambda ax: ax.fill_between([0, 1], [1, 3], 0), "y", (0, 3.15)),
        (lambda ax: ax.fill_between([0, 1], [1, 3], [0, 0]), "y", (-0.15, 3.15)),
        (lambda ax: ax.fill_betweenx([0, 1], [1, 3], 0), "x", (0, 3.15)),
        (lambda ax: ax.stem([0, 1], [3, 5]), "y", (-0.25, 5.25)),
        # Error bars and whiskers count to their ends, hidden fliers do not.
        (lambda ax: ax.errorbar([0, 1], [0, 10], yerr=([1, 2], [3, 4])), "y", (-1.75, 14.75)),
        (lambda ax: ax.errorbar([0, 10], [0, 1], xerr=1), "x", (-1.6, 11.6)),
        (lambda ax: ax.boxplot(FLIERS, showfliers=False), "y", (0.6, 9.4)),
        (lambda ax: ax.boxplot(FLIERS), "y", (-23, 43)),
        (lambda ax: ax.violinplot([[0, 1, 5]]), "y", (-0.25, 5.25)),
        (lambda ax: ax.quiver([0, 1], [0, 1], [9, 1], [1, 1]), "x", (-0.45, 9.45)),
        (lambda ax: ax.hlines([1, 2], -2, [3, 8]), "x", (-2.5, 8.5)),
        (lambda ax: ax.vlines([1, 2], -2, [3, 8]), "y", (-2.5, 8.5)),
        (lambda ax: ax.eventplot([[1], [2]]), "y", (-0.49, 1.49)),
        (lambda ax: ax.circle((5, 5), 5), "x", (-0.5, 10.5)),
        # Images fill the plot; a mark that runs past one keeps its margin.
        (lambda ax: ax.imshow(GRID, extent=(0, 1, 0, 4)), "y", (0, 4)),
        (lambda ax: ax.pcolormesh([1, 2, 4], [1, 2], GRID), "x", (0.5, 5)),
        (lambda ax: ax.pcolormesh([0, 2, 3, 9], [0, 1, 2], GRID), "x", (0, 9)),
        (lambda ax: ax.hist2d([0, 4], [1, 5]), "y", (1, 5)),
        (lambda ax: ax.contourf([0, 1, 2], [5, 9], GRID), "y", (5, 9)),
        # Guides are kept in view on their own axis and ignored on the other.
        (lambda ax: (ax.line([0, 1], [0, 1]), ax.axhline(19)), "y", (-0.95, 19.95)),
        (lambda ax: (ax.line([0, 1], [0, 1]), ax.axhline(19)), "x", (-0.05, 1.05)),
        (lambda ax: (ax.line([0, 1], [0, 1]), ax.axvspan(9, 4)), "x", (-0.45, 9.45)),
        (lambda ax: (ax.line([0, 1], [0, 1]), ax.axline((90, 90), slope=1)), "x", (-0.05, 1.05)),
        (lambda ax: ax.axhline(5), "x", (0, 1)),
        # Text and scale bars never move the view; an arrow's target does.
        (lambda ax: (ax.line([0, 1], [0, 1]), ax.text(50, 50, "t")), "x", (-0.05, 1.05)),
        (lambda ax: (ax.line([0, 1], [0, 1]), ax.annotate("t", (3, 1), (9, 9))), "x", (-0.15, 3.15)),
        # A constant series gets 5% of its value on each side, plus the margin.
        (lambda ax: ax.scatter([5], [1]), "y", (0.945, 1.055)),
        (lambda ax: ax.scatter([5], [1000]), "y", (945, 1055)),
        (lambda ax: ax.scatter([5], [-1e-9]), "y", (-1.055e-9, -0.945e-9)),
        (lambda ax: ax.scatter([5], [0]), "y", (-0.55, 0.55)),
        (lambda ax: None, "y", (0, 1)),
    ],
)  # fmt: skip
def test_view_of(draw, axis, want):
    assert view(draw, axis) == pytest.approx(want, rel=1e-9, abs=1e-12)


@pytest.mark.parametrize(
    ("settings", "want"),
    [
        ({}, (-0.5, 10.5)),
        ({"margin": 0}, (0, 10)),
        ({"margin": 0.3}, (-3, 13)),
        ({"margin": -0.1}, (1, 9)),
        ({"xmargin": 0}, (-0.5, 10.5)),
        ({"ymargin": 0, "xmargin": 1}, (0, 10)),
        ({"margin": 0.5, "ylim": (0, 20)}, (0, 20)),
        ({"ylim": (None, 20)}, (-0.5, 20)),
        ({"ylim": (2, None)}, (2, 10.5)),
        ({"ylim": (10, 0)}, (10, 0)),
        ({"yinverted": True}, (10.5, -0.5)),
        ({"yinverted": False}, (-0.5, 10.5)),
        ({"yscale": pp.scales.Symlog(100), "margin": 0}, (0, 10)),
    ],
)
def test_settings_shape_the_view(settings, want):
    assert view(lambda ax: ax.line([0, 1], [0, 10]), **settings) == pytest.approx(want)


@pytest.mark.parametrize(("margin", "want"), [(0, (1, 100)), (0.5, (0.1, 1000))])
def test_the_margin_is_a_share_of_the_decades_on_a_log_axis(margin, want):
    draw = lambda ax: ax.line([1, 2, 3], [1, 10, 100])  # noqa: E731
    assert view(draw, yscale="log", ymargin=margin) == pytest.approx(want)


def test_settings_can_be_undone():
    _, ax = pp.subplots()
    ax.line([0, 1], [0, 10])
    before = ax.get_ylim()
    ax.set(ylim=(3, 4), yinverted=True, xbreak=(0.2, 0.4))
    ax.set(ylim=None, yinverted=False, xbreak=None)
    assert ax.get_ylim() == before
    assert ax.xaxis.pieces(ax.get_xlim()) == [ax.get_xlim()]


@pytest.mark.parametrize("bad", [-0.5, -1, math.nan, math.inf])
def test_a_margin_that_would_flip_the_axis_is_rejected(bad):
    _, ax = pp.subplots()
    with pytest.raises(ValueError, match=r"greater than -0\.5"):
        ax.set(ymargin=bad)


def test_a_mark_keeps_its_margin_beside_an_image():
    _, ax = pp.subplots()
    ax.imshow(GRID, extent=(0, 1, 0, 4), aspect="auto")
    ax.line([-1, 3], [0, 4])
    ax.set(margin=0.05)
    assert ax.get_xlim() == pytest.approx((-1.2, 3.2))
    assert ax.get_ylim() == (0, 4)  # the image alone reaches these ends


def test_box_width_does_not_zoom_the_group_axis():
    views = [view(lambda ax, w=w: ax.boxplot([[1, 2, 3]], width=w), "x") for w in (0.2, 0.9)]
    assert views[0] == pytest.approx(views[1])


def test_a_span_beyond_the_float_limit_is_refused():
    with pytest.raises(ValueError, match="too far apart"):
        view(lambda ax: ax.line([0, 1], [-1e308, 1e308]))


def test_an_undrawn_point_moves_neither_axis():
    assert view(lambda ax: ax.scatter([1, 2, 100], [1, 2, math.nan]), "x")[1] < 3


@pytest.mark.parametrize("i", [0, 1], ids=["sharex", "sharey"])
def test_shared_axes_cover_both_panels_and_their_direction(i):
    _, (a, b) = pp.subplots(1, 2, sharex=i == 0, sharey=i == 1)
    a.line([0, 10], [0, 10])
    b.line([5, 20], [5, 20])
    b.set(xinverted=i == 0, yinverted=i == 1)
    one, other = ((ax.get_xlim(), ax.get_ylim())[i] for ax in (a, b))
    assert one == other
    assert 20 < one[0] < 22 and -2 < one[1] < 0
    alone = [(ax.get_xlim(), ax.get_ylim())[1 - i] for ax in (a, b)]
    assert alone == [pytest.approx((-0.5, 10.5)), pytest.approx((4.25, 20.75))]


@pytest.mark.parametrize(
    ("share", "want"),
    [("row", (10, 10, 1000, 1000)), ("col", (100, 1000, 100, 1000)), (True, (1000,) * 4)],
)
def test_sharing_groups(share, want):
    _, grid = pp.subplots(2, 2, sharey=share)
    axes = [ax for row in grid for ax in row]
    for i, ax in enumerate(axes):
        ax.scatter([0, 1], [0, 10**i])
    assert [ax.get_ylim()[1] for ax in axes] == pytest.approx([1.05 * v for v in want])


@pytest.mark.parametrize(
    ("change", "want"),
    [
        (lambda a, b: a.set(xlim=(0, 5)), (0, 5)),
        (lambda a, b: a.set(xlim=(105, None)), (105, 110.5)),
        (lambda a, b: b._artists.clear(), (99.5, 110.5)),
        (lambda a, b: a.set(xscale="log"), None),
        (lambda a, b: b.set(xmargin=0), (100, 110)),
    ],
    ids=["pinned", "half pinned", "empty", "scale", "margin"],
)
def test_sharing_shares_the_axis_itself(change, want):
    _, (a, b) = pp.subplots(1, 2, sharex=True)
    a.line([100, 110], [0, 1])
    b.line([100, 110], [0, 1])
    change(a, b)
    assert a.get_xlim() == b.get_xlim()
    assert a.get_xscale() == b.get_xscale()
    assert want is None or a.get_xlim() == pytest.approx(want)


@pytest.mark.parametrize("change", [{"yinverted": True}, {"ylim": (3, 0)}])
def test_shared_axes_run_the_same_way(change):
    _, (a, b) = pp.subplots(1, 2, sharey=True)
    for ax in (a, b):
        ax.line([0, 1], [0, 3])
    b.set(**change)
    assert a.get_ylim() == b.get_ylim() and a.get_ylim()[0] > a.get_ylim()[1]


def test_a_scale_set_on_one_shared_axis_draws_all_of_them():
    fig, (a, b) = pp.subplots(1, 2, sharey=True)
    for ax in (a, b):
        ax.scatter([0, 1, 2], [1, 10, 100], color=RED)
    b.set(yscale="log")
    ys = [middle(s)[1] for s in red(fig)]
    assert len(ys) == 6
    assert ys[0] - ys[1] == pytest.approx(ys[1] - ys[2], abs=0.01) and ys[:3] == ys[3:]


def test_a_trace_below_an_image_ends_where_the_image_does():
    _, (image, trace) = pp.subplots(2, 1, sharex=True)
    image.pcolormesh([0, 1, 2, 3], [0, 1, 2], GRID)
    trace.line([0, 1, 3], [0, 1, 0])
    assert trace.get_xlim() == image.get_xlim() == (0, 3)
    trace.line([3, 5], [0, 1])  # past the image it has its margin
    assert image.get_xlim() == pytest.approx((0, 5.25))


def test_shared_categories_are_one_list():
    fig, (a, b) = pp.subplots(1, 2, sharex=True)
    a.bar(["x", "y"], [1, 2], color=RED)
    b.bar(["z", "x"], [3, 4], color=RED)
    assert a.xaxis.scale.categories == ["x", "y", "z"]
    assert a.get_xticklabels() == b.get_xticklabels() == ["x", "y", "z"]
    x, y, z, x2 = [middle(s)[0] for s in red(fig)]
    assert x < y < x2 < z
    assert y - x == pytest.approx((z - x2) / 2)


def test_values_past_the_categories_are_shown():
    assert view(lambda ax: (ax.bar(["a", "b"], [1, 2]), ax.line([0, 1], [1, 2])), "x") == (
        -0.5,
        1.5,
    )
    lo, hi = view(lambda ax: (ax.bar(["a", "b"], [1, 2]), ax.line([0, 5], [1, 2])), "x")
    assert lo == -0.5 and 5 < hi < 5.5


@pytest.mark.parametrize("scale", ["linear", "log", "symlog", "logit"])
def test_an_empty_axis_has_a_usable_view(scale):
    fig, ax = pp.subplots()
    ax.set(yscale=scale)
    lo, hi = ax.get_ylim()
    t = ax.yaxis.scale.transform
    assert lo < hi and math.isfinite(t(lo)) and math.isfinite(t(hi))
    assert len(ax.get_yticks()) >= 2 and fig.to_bytes("svg")
