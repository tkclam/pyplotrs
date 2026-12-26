"""Colorbars for several axes, and the pointed ends that show there is more."""

import math
import pickle
import warnings

import pytest

import pyplotrs as pp

from .drawn import frame, marks, shapes
from .lettering import collisions, off_page, written

GRID = [[0.0, 1.0], [2.0, 3.0]]
VIRIDIS = pp.colormaps.get("viridis")


def strips(fig):
    """The boxes of the colorbars, without their pointed ends."""
    return [s.bounds for s in shapes(fig) if s.kind == "image" and not s.clipped]


def panels(rows, cols, **options):
    fig, axs = pp.subplots(rows, cols, figsize=(150 * cols, 130 * rows), **options)
    axs = [ax for row in axs for ax in (row if isinstance(row, list) else [row])]
    norm = pp.norms.Norm(0, 3)
    ims = [ax.imshow(GRID, norm=norm, aspect="auto") for ax in axs]
    return fig, axs, ims


def outer(fig, members):
    """The plots of these axes taken together, on the page."""
    boxes = [frame(ax) for ax in members]
    return [f(b[i] for b in boxes) for i, f in enumerate((min, min, max, max))]


@pytest.mark.parametrize(
    "members", [range(6), [0, 1, 2], [3, 4, 5], [2, 5], [1, 4], [0, 1, 3, 4], [4]]
)
@pytest.mark.parametrize("orientation", ["vertical", "horizontal"])
def test_a_colorbar_runs_along_the_axes_it_is_for(members, orientation):
    fig, axs, ims = panels(2, 3)
    for ax in axs:
        ax.set(xlabel="x", ylabel="y", title="title")
    group = [axs[i] for i in members]
    fig.colorbar(ims[0], ax=group, orientation=orientation, label="speed")
    (bar,) = strips(fig)
    left, top, right, bottom = outer(fig, group)
    if orientation == "vertical":
        assert (bar[1], bar[3]) == pytest.approx((top, bottom), abs=0.02)
        assert bar[0] > right
    else:
        assert (bar[0], bar[2]) == pytest.approx((left, right), abs=0.02)
        assert bar[1] > bottom
    assert not collisions(fig) and not off_page(fig)
    # It covers no plot, no text, and stands before the next column or row.
    boxes = [frame(ax) for ax in axs] + [w.box for w in written(fig)]
    for x0, y0, x1, y1 in boxes:
        assert x1 <= bar[0] + 0.01 or x0 >= bar[2] - 0.01 or y1 <= bar[1] + 0.01 or y0 >= bar[3]


def test_all_the_forms_axes_come_in():
    fig, axs = pp.subplots(2, 2)
    im = next([ax.imshow(GRID) for ax in row] for row in axs)[0]
    fig.colorbar(im, ax=axs)
    want = strips(fig)
    np = pytest.importorskip("numpy")
    for form in (np.array(axs), [axs[1], axs[0]], tuple(ax for row in axs for ax in row)):
        fig.colorbar(im, ax=form)
        assert strips(fig) == want
    fig, named = pp.subplot_mosaic("AB;CC")
    im = named["A"].imshow(GRID)
    fig.colorbar(im, ax=named)
    assert len(strips(fig)) == 1


def test_one_axes_has_its_colorbar_as_usual():
    fig, axs, ims = panels(1, 2)
    fig.colorbar(ims[0])
    want = strips(fig)
    fig.colorbar(ims[0], ax=axs[0])
    assert strips(fig) == want
    fig.colorbar(ims[0], ax=axs[1])  # beside another than its own
    (bar,) = strips(fig)
    assert bar[0] > frame(axs[1])[2]


def test_colorbars_on_the_same_side_stand_side_by_side():
    fig, axs, ims = panels(2, 2)
    fig.colorbar(ims[0], ax=axs, label="first")
    fig.colorbar(ims[1], ax=axs, label="second")
    fig.colorbar(ims[3], label="own")
    own, *_ = sorted(strips(fig))
    names = {w.text: w.box for w in written(fig)}
    assert own[2] < names["own"][0] < names["first"][0] < names["second"][0]
    assert not collisions(fig) and not off_page(fig)
    # But not those of different rows.
    fig, axs, ims = panels(2, 2)
    fig.colorbar(ims[0], ax=axs[:2])
    fig.colorbar(ims[2], ax=axs[2:])
    a, b = strips(fig)
    assert a[0] == pytest.approx(b[0], abs=0.02) and a[3] < b[1]


def test_it_stands_next_to_images_that_are_narrower_than_their_room():
    fig, axs = pp.subplots(3, 1, figsize=(300, 300))
    for ax in axs:
        ax.imshow([[0.0, 1.0]] * 2)
    fig.colorbar(axs[0].imshow(GRID, cmap="magma"), ax=axs)
    (bar,) = strips(fig)
    assert 0 < bar[0] - max(frame(ax)[2] for ax in axs) < 10
    assert (bar[1], bar[3]) == pytest.approx((frame(axs[0])[1], frame(axs[2])[3]), abs=0.02)


@pytest.mark.parametrize("projection", ["polar", "3d"])
def test_other_axes_share_colorbars_too(projection):
    fig, axs = pp.subplots(1, 2, projection=projection, figsize=(400, 200))
    more = ([0, 1, 2],) if projection == "3d" else ()
    ms = [ax.scatter([0, 1, 2], [1, 2, 3], *more, c=[0, 1, 2]) for ax in axs]
    fig.colorbar(ms[0], ax=axs, label="speed")
    assert len(strips(fig)) == 1
    assert not collisions(fig) and not off_page(fig)
    html = fig.to_bytes("html").decode()
    assert html.count('class="beside"') == (projection == "3d")


def test_long_labels_wrap_and_offsets_stay_clear():
    fig, axs = pp.subplots(3, 1, figsize=(260, 330))
    for ax in axs:
        m = ax.scatter([0, 1], [0, 1], c=[0, 1e-5])
        ax.set(title="title")
        ax.twinx().line([0, 1], [0, 1000])
    fig.colorbar(m, ax=axs[1:], label="a label that is much too long to go beside two plots")
    assert not collisions(fig) and not off_page(fig)


def test_removing_the_mark_removes_the_colorbar():
    fig, axs, ims = panels(1, 2)
    fig.colorbar(ims[0], ax=axs)
    again = pickle.loads(pickle.dumps(fig))
    assert again.to_bytes("svg") == fig.to_bytes("svg")
    ims[0].remove()
    assert strips(fig) == []


def test_only_axes_of_the_figure_will_do():
    fig, axs, ims = panels(1, 2)
    other = pp.subplots()[1]
    with pytest.raises(ValueError, match="not a panel of this figure"):
        fig.colorbar(ims[0], ax=[axs[0], other])
    with pytest.raises(TypeError, match="ax must be axes or a list of them, got 'right'"):
        fig.colorbar(ims[0], ax="right")
    with pytest.raises(ValueError, match="ax is empty"):
        fig.colorbar(ims[0], ax=[])


def test_marks_with_other_limits_are_pointed_out():
    fig, axs = pp.subplots(1, 2)
    a, b = axs[0].imshow(GRID), axs[1].imshow([[0.0, 9.0]])
    with pytest.warns(UserWarning, match="same colormap with other limits") as seen:
        fig.colorbar(a, ax=axs)
    assert seen[0].filename == __file__
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        b.norm = a.norm
        fig.colorbar(a, ax=axs)
        b.norm = pp.norms.Norm(0, 9)
        fig.colorbar(b, ax=axs[1])  # it has its own
        fig.colorbar(a, ax=axs)


# -- pointed ends ------------------------------------------------------------------


def points(fig):
    """The ends that are pointed, by the color of their triangle."""
    ends = [
        s.fill
        for s in shapes(fig)
        if s.kind == "path"
        and not s.clipped
        and s.fill
        and len(s.points) in (5, 6)
        and not s.stroke
    ]
    return {(VIRIDIS(0.0)): "min", (VIRIDIS(1.0)): "max"}, ends


def pointed(fig):
    names, ends = points(fig)
    return [names[e] for e in ends if e in names]


@pytest.mark.parametrize("orientation", ["vertical", "horizontal"])
@pytest.mark.parametrize(
    ("limits", "want"),
    [
        ({}, []),
        ({"vmin": 0, "vmax": 3}, []),
        ({"vmin": 1}, ["min"]),
        ({"vmax": 2}, ["max"]),
        ({"vmin": 1, "vmax": 2}, ["min", "max"]),
        ({"vmin": -5, "vmax": 5}, []),
    ],
)
def test_ends_are_pointed_where_there_are_values_beyond(limits, want, orientation):
    fig, ax = pp.subplots()
    fig.colorbar(ax.imshow(GRID, **limits), orientation=orientation)
    assert pointed(fig) == want


def test_the_values_of_all_axes_count():
    fig, axs = pp.subplots(1, 2)
    a = axs[0].imshow(GRID)
    axs[1].imshow([[-1.0, 2.0]], norm=a.norm)
    fig.colorbar(a)
    assert pointed(fig) == []
    fig.colorbar(a, ax=axs)
    assert pointed(fig) == ["min"]


@pytest.mark.parametrize(
    ("extend", "want"),
    [("neither", []), ("min", ["min"]), ("max", ["max"]), ("both", ["min", "max"])],
)
def test_ends_can_be_chosen(extend, want):
    fig, ax = pp.subplots()
    im = ax.imshow(GRID, vmin=1)
    fig.colorbar(im, extend=extend)
    assert pointed(fig) == want
    with pytest.raises(ValueError, match="extend must be"):
        fig.colorbar(im, extend="up")
    with pytest.raises(ValueError, match="no colors beyond their levels"):
        fig.colorbar(ax.contourf(GRID), extend="both")


def test_ticks_stay_beside_their_colors_with_pointed_ends():
    fig, ax = pp.subplots()
    im = ax.imshow(GRID, vmin=1, vmax=2)
    fig.colorbar(im, ticks=[1, 2], formatter="v{x:g}")
    (_, top, _, bottom), (_, fl, _, fb) = strips(fig)[0], frame(ax)
    at = {w.text: w.middle[1] for w in written(fig) if w.text.startswith("v")}
    assert (at["v2"], at["v1"]) == pytest.approx((top, bottom), abs=0.5)
    assert top - fl == pytest.approx(11, abs=0.02) and fb - bottom == pytest.approx(11, abs=0.02)


def test_values_that_are_not_drawn_do_not_count():
    fig, ax = pp.subplots()
    fig.colorbar(ax.imshow([[-1.0, 0.0, 1.0], [10.0, math.nan, math.inf]], norm="log"))
    assert pointed(fig) == []
    fig, ax = pp.subplots()
    fig.colorbar(ax.contourf([[0.0, 9.0]] * 2, levels=[2, 3, 4]))
    assert pointed(fig) == []
    assert marks(fig)
