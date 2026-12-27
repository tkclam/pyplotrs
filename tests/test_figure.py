"""Figures: construction, layout and output."""

import re
import shutil
import subprocess
from base64 import b64decode

import pytest

import pyplotrs as pp
from tests.conftest import decode_png, pixel

from .drawn import shapes, texts


def test_subplots_shapes():
    _, ax = pp.subplots()
    assert isinstance(ax, pp.Axes)
    _, row = pp.subplots(1, 3)
    assert len(row) == 3
    fig, grid = pp.subplots(2, 3)
    assert len(grid) == 2 and len(grid[0]) == 3
    assert len(fig.axes) == 6


def test_mosaic_spans_cells():
    fig, axd = pp.subplot_mosaic("""
        AAB
        CDB
    """)
    assert set(axd) == {"A", "B", "C", "D"}
    assert fig.nrows == 2 and fig.ncols == 3
    _, axd = pp.subplot_mosaic("AB;CC")
    assert set(axd) == {"A", "B", "C"}
    with pytest.raises(ValueError, match="rectangle"):
        pp.subplot_mosaic("AB;BA")


def test_figure_add_axes_checks_the_grid():
    fig = pp.figure(nrows=2, ncols=2)
    fig.add_axes(0, 0, colspan=2)
    with pytest.raises(ValueError, match="outside"):
        fig.add_axes(1, 1, colspan=2)


def test_sizes_and_units():
    fig, _ = pp.subplots(figsize=(3, 2), units="in")
    assert fig.size == (216.0, 144.0)
    for units, k in (("cm", 72 / 2.54), ("mm", 72 / 25.4), ("pt", 1)):
        assert pp.figure((60, 50), units=units).size == pytest.approx((60 * k, 50 * k))
    w, h, _ = decode_png(fig.to_bytes("png", dpi=100))
    assert (w, h) == (300, 200)
    with pytest.raises(ValueError, match="units"):
        pp.subplots(units="furlong")
    with pytest.raises(ValueError, match="positive"):
        pp.subplots(figsize=(0, 100))
    with pytest.raises(ValueError, match="dpi"):
        fig.to_bytes("png", dpi=0)


def _plot_rects(fig):
    fig.to_bytes("png", dpi=50)
    return [(v.x, v.y, v.w, v.h) for v in (ax._last_view for ax in fig.axes)]


def test_grid_plots_align_and_respect_ratios():
    fig, grid = pp.subplots(2, 2, width_ratios=[2, 1])
    for row in grid:
        for i, ax in enumerate(row):
            ax.line([0, 1], [0, 10 ** (3 * i)])  # very different label widths
    (a, b), (c, d) = (r[:2] for r in [_plot_rects(fig)[:2], _plot_rects(fig)[2:]])
    assert a[0] == pytest.approx(c[0]) and b[0] == pytest.approx(d[0])  # columns align
    assert a[1] == pytest.approx(b[1]) and c[1] == pytest.approx(d[1])  # rows align
    assert a[2] == pytest.approx(2 * b[2])


def test_everything_stays_on_the_page():
    fig, grid = pp.subplots(2, 2, figsize=(300, 240))
    for row in grid:
        for ax in row:
            ax.line([0, 1e5], [0, 1e5])
            ax.set(title="Title", xlabel="x label", ylabel="y label")
    fig.set(suptitle="Suptitle")
    w, h = fig.size
    for x, y, pw, ph in _plot_rects(fig):
        assert x > 20 and x + pw < w and y > 30 and y + ph < h - 20


def test_figure_legend_and_colorbar_reserve_space():
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1], label="a")
    plain = _plot_rects(fig)[0]
    fig.legend()
    with_legend = _plot_rects(fig)[0]
    assert with_legend[2] < plain[2]
    fig2, ax2 = pp.subplots()
    fig2.colorbar(ax2.imshow([[1, 2], [3, 4]]), label="z", orientation="horizontal")
    assert _plot_rects(fig2)[0][3] < plain[3]
    with pytest.raises(TypeError, match="colormapped"):
        fig.colorbar(ax.line([0], [0]))


def test_png_background_and_transparency():
    fig, _ = pp.subplots(figsize=(50, 40), theme="dark")
    _, _, rows = decode_png(fig.to_bytes("png", dpi=72))
    assert pixel(rows, 1, 1)[:3] == (18, 18, 18)
    _, _, rows = decode_png(fig.to_bytes("png", dpi=72, transparent=True))
    assert pixel(rows, 1, 1)[3] == 0


def test_svg_is_sized_in_points_with_real_text():
    fig, ax = pp.subplots()
    ax.set(title="Temperature")
    svg = fig.to_bytes("svg").decode()
    assert re.search(r'width="250(\.0+)?pt"', svg)
    assert "Temperature" in svg and "@font-face" in svg


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="needs pdftotext")
def test_pdf_text_is_selectable(tmp_path):
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1])
    ax.set(title="Membrane potential", xlabel="time (s)")
    fig.save(tmp_path / "f.pdf")
    text = subprocess.run(
        ["pdftotext", "-enc", "UTF-8", str(tmp_path / "f.pdf"), "-"],
        capture_output=True,
        encoding="utf-8",
    ).stdout
    assert "Membrane potential" in text and "time (s)" in text


def test_tagged_pdf_and_html(tmp_path):
    fig, ax = pp.subplots()
    ax.set(title="Growth", xlabel="day", ylabel="size")
    pdf = fig.to_bytes("pdf", tagged=True)
    assert b"/StructTreeRoot" in pdf
    fig.save(tmp_path / "f.html")
    page = (tmp_path / "f.html").read_text(encoding="utf-8")
    assert page.startswith("<!DOCTYPE html>") and 'aria-label="Growth; size versus day"' in page


def test_save_picks_format_from_extension(tmp_path):
    fig, _ = pp.subplots()
    for ext, magic in (("png", b"\x89PNG"), ("pdf", b"%PDF"), ("svg", b"<"), ("htm", b"<!DOCTYPE")):
        fig.save(tmp_path / f"f.{ext}")
        assert (tmp_path / f"f.{ext}").read_bytes().startswith(magic)
    with pytest.raises(ValueError, match="format"):
        fig.save(tmp_path / "f.jpeg")


def test_notebook_display():
    fig, _ = pp.subplots()
    png, shown = fig._repr_png_()
    # The size in print, at 96 pixels per inch, with twice the pixels.
    assert shown == {"width": round(fig.size[0] * 96 / 72), "height": round(fig.size[1] * 96 / 72)}
    assert decode_png(png)[0] == pytest.approx(2 * shown["width"], abs=1)


def test_theme_selection():
    fig, ax = pp.subplots(theme="grayscale")
    assert ax.theme is fig.theme
    assert ax.line([0], [0]).color == (0, 0, 0, 255)
    with pytest.raises(ValueError, match="theme"):
        pp.subplots(theme="neon")
    custom = pp.themes.default.replace(grid=True, spines=("left", "bottom", "top", "right"))
    fig, _ = pp.subplots(theme=custom)
    assert fig.theme.grid
    with pytest.raises(ValueError, match="spines"):
        pp.Theme(spines=("middle",))


def test_set_theme_changes_the_default():
    pp.set_theme("dark")
    assert pp.subplots()[0].theme == pp.themes.dark
    pp.set_theme()
    assert pp.get_theme() == pp.themes.default


def test_threads_render_independently():
    from concurrent.futures import ThreadPoolExecutor

    def render(i):
        fig, ax = pp.subplots()
        ax.line(list(range(1000)), [v * i for v in range(1000)])
        return fig.to_bytes("png", dpi=72)

    with ThreadPoolExecutor(4) as pool:
        outputs = list(pool.map(render, range(8)))
    assert outputs[1] == render(1)


def test_axes_spanning_rows_line_up_with_their_neighbors():
    fig, axs = pp.subplot_mosaic("AB\nAC", figsize=(300, 240))
    axs["A"].set(xlabel="time")
    fig.to_bytes("svg")
    a, b, c = (axs[k]._last_view for k in "ABC")
    assert a.y == pytest.approx(b.y) and a.y + a.h == pytest.approx(c.y + c.h)
    # The gap between B and C holds only B's own tick labels, not A's label.
    label = fig._render().measure("time", axs["A"].theme.axis_label_size).height
    axs["C"].set(xlabel="time")
    fig.to_bytes("svg")
    assert axs["C"]._last_view.y == pytest.approx(c.y, abs=0.01) and label > 5


def test_panels_clear_each_other_and_the_title():
    fig, axs = pp.subplot_mosaic("AA\nBC", figsize=(320, 260))
    for name, ax in axs.items():
        ax.set(title=f"title {name}", xlabel=f"x {name}", ylabel="y", ylim=(0, 1000))
    fig.set(suptitle="Everything")
    canvas = fig._render()
    a, b, c = (axs[k]._last_view for k in "ABC")
    assert (a.x, a.x + a.w) == (pytest.approx(b.x), pytest.approx(c.x + c.w))
    at = dict(texts(fig))
    beside = [x for s, (x, y) in texts(fig) if s.isdigit() and b.x + b.w < x < c.x and y > b.y]
    assert len(beside) >= 3 and min(beside) > b.x + b.w + 10  # room for the label of C
    theme = fig.theme
    assert at["title B"][1] > at["x A"][1] + 5 > a.y + a.h
    top = at["title A"][1] - canvas.measure("title A", theme.title_size).ascent
    below = at["Everything"][1] + canvas.measure("Everything", theme.suptitle_size).depth
    assert top - below > 3


def test_axes_go_to_the_first_cell_unless_told():
    fig = pp.figure(nrows=2, ncols=2)
    first, last = fig.add_axes(), fig.add_axes(1, 1)
    fig._render()
    a, b = first._last_view, last._last_view
    assert a.x + a.w < b.x and a.y + a.h < b.y


# -- colorbars -----------------------------------------------------------------------

Z = [[1.0, 2.0], [3.0, 4.0]]


def strips(fig):
    """Where each colorbar starts and ends on the page, from left to right."""
    bounds = [s.bounds for s in shapes(fig) if s.kind == "image" and not s.clipped]
    return sorted((left, right) for left, _, right, _ in bounds)


def names(fig):
    return {t for t, _ in texts(fig)} & {"one", "two"}


def test_colorbars_of_one_axes_stand_side_by_side():
    fig, ax = pp.subplots()
    image = ax.imshow(Z)
    points = ax.scatter([0, 1], [0, 1], c=[1, 2])
    fig.colorbar(image, label="one")
    [alone] = strips(fig)
    fig.colorbar(points, label="two")
    first, second = strips(fig)
    assert first[1] < second[0] and second[1] < fig.size[0]
    assert first[0] < alone[0]  # it made room
    assert names(fig) == {"one", "two"}
    fig.colorbar(image, label="one", ticks=[1, 4])  # again: replaced, not doubled
    assert len(ax._colorbars) == 2


def test_colorbars_belong_to_the_axes_of_their_mark():
    fig, ax = pp.subplots()
    inset = ax.inset_axes((0.1, 0.5, 0.3, 0.4))
    fig.colorbar(inset.imshow(Z), label="one")
    fig.colorbar(ax.twinx().scatter([1, 2], [1, 2], c=[1, 2]), label="two")
    assert (len(inset._colorbars), len(ax._colorbars)) == (1, 1)
    assert names(fig) == {"one", "two"}
    _, other = pp.subplots()
    with pytest.raises(ValueError, match="not in this figure"):
        fig.colorbar(other.imshow(Z))


def test_a_removed_mark_takes_its_colorbar_along():
    fig, ax = pp.subplots()
    first, second = ax.scatter([1, 2], [1, 2], c=[1, 2]), ax.scatter([1, 2], [1, 2], c=[1, 2])
    fig.colorbar(first, label="one")
    fig.colorbar(second, label="two")
    first.remove()
    assert names(fig) == {"two"}


def test_surfaces_have_colorbars_and_norms():
    fig, ax = pp.subplots(projection="3d")
    surface = ax.surface([0, 1], [0, 1], Z, vmin=0, vmax=10)
    assert surface.norm.limits == (0, 10)
    fig.colorbar(surface, label="one")
    assert names(fig) == {"one"}
    assert "10" in {t for t, _ in texts(fig)}
    page = fig.to_bytes("html").decode()
    (bar,) = re.findall(
        r'<img class="beside" alt="" width="\d+" height="\d+" src="data:image/svg\+xml;base64,([^"]*)"',
        page,
    )
    assert {">one</text>", ">10</text>"} <= set(
        re.findall(r">[^<>]*</text>", b64decode(bar).decode())
    )
    surface.norm = pp.norms.Norm(0, 5)
    assert "10" not in {t for t, _ in texts(fig)}
    surface.color = "red"
    with pytest.raises(TypeError, match="colormapped"):
        fig.colorbar(surface)


def test_a_figure_legend_lists_the_marks_in_insets():
    fig, ax = pp.subplots()
    ax.line([1, 2], label="outer")
    ax.inset_axes((0.1, 0.5, 0.3, 0.4)).line([1, 2], label="inner")
    fig.legend()
    assert {"outer", "inner"} <= {t for t, _ in texts(fig)}


def test_marks_print_short():
    _, ax = pp.subplots()
    grid = [[float((i * j) % 7) for i in range(30)] for j in range(30)]
    marks = [
        ax.contour(grid),
        ax.contourf(grid),
        ax.streamplot(range(30), range(30), grid, grid),
        ax.pcolormesh(grid),
        ax.boxplot(grid),
        ax.violinplot(grid),
        ax.hist2d([1, 2], [1, 2], bins=50),
        *ax.stackplot(range(30), *grid),
    ]
    for mark in marks:
        assert len(repr(mark)) < 300, type(mark)
