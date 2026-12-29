"""Labels: rich text, math, fonts, and room for all of it on the page."""

import re
import shutil
import subprocess
import warnings

import pytest

import pyplotrs as pp
from pyplotrs._canvas import Canvas
from pyplotrs.text import flatten

from .drawn import RED, frame, page, red, shapes, texts
from .test_output import fonts

YELLOW = (255, 232, 154, 255)


@pytest.fixture
def measure():
    canvas = Canvas(200, 100, pp.themes.default.replace(font_family=("Liberation Sans",)))
    return canvas.measure


# -- spans --------------------------------------------------------------------------------


def test_helpers_carry_a_style_and_inner_styles_win():
    assert pp.bold("x").style == {"weight": "bold"}
    assert pp.italic("x").style == {"style": "italic"}
    assert pp.underline("x").style == {"underline": True}
    assert pp.strike("x").style == {"strike": True}
    assert set(pp.mark("x").style) == {"bgcolor"}
    nested = pp.bold("all ", pp.rich("not this", weight="normal"), pp.italic("both"), color="r")
    assert flatten(nested) == [
        ("all ", {"weight": "bold", "color": "r"}),
        ("not this", {"weight": "normal", "color": "r"}),
        ("both", {"weight": "bold", "style": "italic", "color": "r"}),
    ]


def test_neighbors_of_one_style_are_one_run():
    """Runs are shaped one by one, so a needless split would lose kerning."""
    assert flatten(pp.rich("a", "b", pp.rich("c"))) == [("abc", {})]


def test_spans_read_back():
    s = pp.rich("Growth ", pp.bold("+42%"), color="teal")
    assert s.text == str(s) == pp.plain(s) == "Growth +42%"
    assert eval(repr(s), {"rich": pp.rich}) == s
    with pytest.raises(TypeError, match="not both"):
        pp.rich("x", size=12, scale=1.5)
    with pytest.raises(TypeError, match="unknown text style"):
        pp.rich("x", colour="red")


def test_spans_can_be_pickled():
    import pickle

    s = pp.rich("a", pp.bold("b"))
    assert pickle.loads(pickle.dumps(s)) == s


# -- measuring ---------------------------------------------------------------------------------


def test_measured_sizes_follow_the_runs(measure):
    assert measure(pp.rich("Hello"), 10) == measure("Hello", 10)
    assert measure(pp.bold("Hello"), 10) == measure("Hello", 10, "bold")
    assert measure("Hello", 10, "bold").width > measure("Hello", 10).width
    parts = measure("a ", 10).width + measure("b", 14, "bold").width
    assert measure(pp.rich("a ", pp.bold("b", scale=1.4)), 10).width == pytest.approx(parts)
    assert measure(pp.rich("x", pp.rich("X", size=30)), 10).ascent == measure("X", 30).ascent
    assert measure(pp.mark("x"), 10).height > measure("x", 10).height
    assert measure("10", 11).width == pytest.approx(measure("$10$", 11).width)
    assert measure("Hello", 20).width == pytest.approx(2 * measure("Hello", 10).width, rel=1e-3)


# -- drawing ----------------------------------------------------------------------------------------


def colors(fig):
    """The color of each piece of text."""
    svg = fig.to_bytes("svg").decode()
    return {t: c for c, t in re.findall(r'<text[^>]*fill="(#\w{6})"[^>]*>([^<]*)<', svg)}


def test_a_styled_run_changes_only_itself():
    fig, ax = pp.subplots()
    ax.set(title=pp.rich("plain ", pp.rich("teal ", color="#008080"), pp.rich("one", color="C1")))
    ink = "#{:02x}{:02x}{:02x}".format(*ax.theme.text_color[:3])
    second = "#{:02x}{:02x}{:02x}".format(*ax.theme.palette[1][:3])
    got = colors(fig)
    assert (got["plain "], got["teal "], got["one"]) == (ink, "#008080", second)
    at = dict(texts(fig))
    assert at["plain "][0] < at["teal "][0] < at["one"][0]
    assert at["plain "][1] == at["teal "][1] == at["one"][1]


def test_highlights_and_rules_sit_around_their_run(measure):
    fig, ax = pp.subplots()
    label = pp.rich(
        pp.mark("lit"), " ", pp.underline("low", color="r"), pp.strike("mid", color="r")
    )
    ax.text(0.1, 0.5, label, fontsize=20)
    (x, y) = dict(texts(fig))["lit"]
    panel = next(s for s in shapes(fig) if s.fill == YELLOW)
    left, top, right, bottom = panel.bounds
    e = measure(label, 20)
    assert left < x and right > x + measure("lit", 20).width
    assert y - e.ascent - 0.01 <= top < y - 10 and y < bottom <= y + e.depth + 0.01
    # The panel is painted before the letters.
    svg = fig.to_bytes("svg").decode()
    assert svg.index("#ffe89a") < svg.index(">lit<")
    lines = sorted(red(fig), key=lambda s: s.bounds[0])
    under, through = (s.bounds for s in lines)
    assert all(0.5 < s.width < 3 for s in lines)
    assert (under[1] + under[3]) / 2 > y > (through[1] + through[3]) / 2 > y - 10
    assert under[0] == pytest.approx(dict(texts(fig))["low"][0], abs=0.05)
    assert under[2] == pytest.approx(through[0], abs=0.05)


def test_a_rotated_label_turns_as_one_piece():
    fig, ax = pp.subplots()
    ax.set(ylabel=pp.rich("y ", pp.mark("units")))
    svg = fig.to_bytes("svg").decode()
    group = svg[: svg.index(">units<")].rpartition("<g transform")[2]
    assert "</g>" not in group and "#ffe89a" in group and ">y <" in group
    # It reads upward: the page y of the text decreases along it.
    a, b, *_ = (float(v) for v in re.search(r"matrix\(([^)]*)\)", group)[1].split(","))
    assert (a, b) == pytest.approx((0, -1))


@pytest.mark.parametrize("fmt", ["png", "pdf", "svg"])
def test_every_label_slot_takes_rich_text(fmt):
    fig, ax = pp.subplots(figsize=(420, 300))
    ax.line([0, 1, 2], [0, 1, 4], label=pp.rich("series ", pp.bold("A")))
    ax.set(
        title=pp.rich("t ", pp.bold("b")),
        xlabel=pp.italic("x"),
        ylabel=pp.mark("y"),
        xticks=[0, 1, 2],
        xticklabels=[pp.bold("zero"), "one", pp.rich("two", color="C2")],
    )
    ax.text(0.5, 2.0, pp.underline("note"))
    ax.annotate(pp.strike("callout"), (1, 1), (1.4, 3.0))
    ax.legend(title=pp.italic("key"))
    fig.colorbar(ax.scatter([1], [1], c=[1]), label=pp.bold("value"))
    fig.set(suptitle=pp.rich("sup ", pp.bold("title")))
    assert fig.to_bytes(fmt, dpi=72)
    drawn = {s for s, _ in texts(fig)}
    assert {"A", "b", "x", "y", "zero", "two", "note", "callout", "key", "value"} <= drawn


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="needs pdftotext")
def test_pdf_text_reads_in_order(tmp_path):
    fig, ax = pp.subplots(figsize=(400, 260))
    ax.set(title=pp.rich("Growth ", pp.bold("+42%"), " over ", pp.italic("6 months")), ylabel="up")
    fig.save(tmp_path / "t.pdf")
    run = subprocess.run(
        ["pdftotext", "-enc", "UTF-8", tmp_path / "t.pdf", "-"],
        capture_output=True,
        encoding="utf-8",
    )
    assert "Growth +42% over 6 months" in " ".join(run.stdout.split())
    assert "up" in run.stdout.split()


def test_descriptions_use_the_plain_text():
    fig, ax = pp.subplots()
    ax.set(title=pp.rich("A ", pp.bold("B")), xlabel=pp.bold("x"), ylabel="y")
    assert fig._description() == ("A B", "A B; y versus x")


def test_a_newline_starts_a_line(measure):
    assert measure("Rate\n(Hz)", 10).height > 1.8 * measure("Rate", 10).height
    assert measure("Rate\n(Hz)", 10).width == pytest.approx(measure("Rate", 10).width, rel=0.05)


# -- faces and math -------------------------------------------------------------------------------------


def embedded(label, theme=None, **style):
    fig, ax = pp.subplots(theme=theme)
    ax.text(0.2, 0.5, label, **style)
    return fonts(fig.to_bytes("pdf"))


SANS = "LiberationSans"


@pytest.mark.parametrize(
    ("label", "style", "want"),
    [
        ("plain", {}, set()),
        ("x", {"weight": "bold"}, {f"{SANS}-Bold"}),
        ("x", {"style": "italic"}, {f"{SANS}-Italic"}),
        ("x", {"weight": "bold", "style": "italic"}, {f"{SANS}-BoldItalic"}),
        (pp.italic("x"), {}, {f"{SANS}-Italic"}),
        (pp.bold("x"), {}, {f"{SANS}-Bold"}),
        (pp.rich("x", style="normal", weight="normal"), {"weight": "bold"}, set()),
        ("$10^{3}$", {}, set()),  # digits match the tick labels around them
        (r"$\alpha + \beta$", {}, {f"{SANS}-Italic"}),
        (r"$A \cup B$", {}, {f"{SANS}-Italic", "DejaVuSans"}),
        (r"$\sqrt{\sum_i x_i}$", {}, {f"{SANS}-Italic", "FiraMath-Regular"}),
        (r"$\mathcal{L}$", {}, {"STIXTwoMath-Regular"}),
        ("$E = mc^2$", {"weight": "bold"}, {f"{SANS}-Bold", f"{SANS}-BoldItalic"}),
    ],
)
def test_each_glyph_comes_from_the_right_face(label, style, want):
    assert embedded(label, **style) == {SANS, *want}


def test_math_can_be_set_in_a_serif():
    theme = pp.themes.default.replace(font_family=("Liberation Sans",), math_fontset="stix")
    assert embedded("$E = mc^2$", theme) == {SANS, "STIXTwoMath-Regular"}
    with pytest.raises(ValueError, match="math_fontset"):
        pp.themes.default.replace(math_fontset="comic")


def test_the_default_theme_has_no_bold_labels():
    t = pp.themes.default
    assert {t.title_weight, t.suptitle_weight, t.axis_label_weight} == {"normal"}


def test_colors_inside_math():
    fig, ax = pp.subplots()
    ax.set(xlabel=r"$\textcolor{#c0392b}{\sigma} + \textcolor{C1}{x} + \textcolor{nocolor}{y}$")
    got = colors(fig)
    second = "#{:02x}{:02x}{:02x}".format(*ax.theme.palette[1][:3])
    assert got["σ"] == "#c0392b" and got["x"] == second
    assert "y" in got  # a bad color costs the color, not the term


def test_a_known_command_does_not_warn():
    fig, ax = pp.subplots()
    ax.set(title=r"$\frac{\partial f}{\partial t} = \nabla^2 \hat{f} \pm \infty$")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        fig.to_bytes("png", dpi=50)


def test_symbols_missing_from_the_body_font_get_another():
    fig, ax = pp.subplots()
    ax.set(title="25 ℃ ⟨x⟩")
    assert fig.to_bytes("svg").decode().count("@font-face") >= 2


# -- fitting the page ----------------------------------------------------------------------------------


def on_page(fig):
    """Every unrotated label ends before the page does."""
    canvas = fig._render()
    w, _ = fig.size
    return [s for s, (x, _) in texts(fig) if not 0 <= x <= w - canvas.measure(s, 7).width]


def test_a_long_suptitle_wraps():
    fig, ax = pp.subplots()
    words = "a rather long figure title that cannot possibly fit on a single line of the page"
    fig.set(suptitle=words)
    ax.set(title="t")
    lines = [s for s, _ in texts(fig) if s in words and len(s) > 3]
    assert len(lines) >= 2 and " ".join(lines) == words
    assert not on_page(fig)
    assert dict(texts(fig))["t"][1] > dict(texts(fig))[lines[-1]][1] + 5


def test_long_categories_turn_instead_of_colliding():
    fig, ax = pp.subplots()
    names = [f"a long category {i}" for i in range(6)]
    ax.bar(names, range(6))
    ax.set(xtickrotation="auto")
    svg = fig.to_bytes("svg").decode()
    turned = re.findall(r'<g transform="matrix\(([^)]*)\)">\s*<text[^>]*>a long category (\d)', svg)
    assert [int(i) for _, i in turned] == list(range(6))
    for matrix, i in turned:
        a, b, _, _, x, y = (float(v) for v in matrix.split(","))
        assert a < 0.8 and b < -0.6  # at least 45 degrees, reading upward
        assert x == pytest.approx(page(ax, int(i), 0)[0], abs=0.05) and y > frame(ax)[3]
    ax.set(xtickrotation=0)
    assert "matrix" not in fig.to_bytes("svg").decode()


def test_pie_labels_stay_on_the_page():
    fig, ax = pp.subplots(figsize=(240, 180))
    ax.pie([1, 1, 1], labels=["Gastrointestinal tract"] * 3)
    assert not on_page(fig)


def test_a_long_title_stays_on_the_page():
    fig, ax = pp.subplots()
    ax.set(title="a title that is much too long to fit on a single line of this small page")
    assert not on_page(fig)


def test_labels_in_data_units_are_not_clipped():
    fig, ax = pp.subplots()
    ax.set(xlim=(0, 1), ylim=(0, 1))
    ax.text(0.99, 1.0, "past the edge", color=RED)
    svg = fig.to_bytes("svg").decode()
    # The groups around it: those that open before it and do not close again.
    around: list[str] = []
    for tag in re.findall(r"</?g\b[^>]*>", svg[: svg.index("past the edge")]):
        if tag == "</g>":
            around.pop()
        else:
            around.append(tag)
    assert around and not any("clip-path" in tag for tag in around)


def test_runs_are_drawn_at_their_own_size():
    fig, ax = pp.subplots()
    ax.text(
        0.1,
        0.5,
        pp.rich("body ", pp.rich("small", scale=0.5), pp.rich("large", size=20)),
        fontsize=10,
    )
    svg = fig.to_bytes("svg").decode()
    sizes = {t: float(v) for v, t in re.findall(r'font-size="([\d.]+)"[^>]*>([^<]*)<', svg)}
    assert (sizes["body "], sizes["small"], sizes["large"]) == (10, 5, 20)
