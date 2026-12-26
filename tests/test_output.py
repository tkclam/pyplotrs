"""Files: structure of each format, and that all formats show the same picture."""

import io
import math
import re
import shutil
import struct
import subprocess
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

import pytest

import pyplotrs as pp

from .conftest import decode_png, pixel
from .drawn import RED, frame, page, shapes

GRID = [[0.0, 1.0, 2.0], [3.0, 4.0, 5.0]]


def busy():
    """A figure using most kinds of drawing call."""
    fig, ((a, b), (c, d)) = pp.subplots(2, 2, figsize=(320, 260))
    xs = [i / 10 for i in range(40)]
    a.line(xs, [math.sin(x) for x in xs], linewidth=2, linestyle="--", label="wave")
    a.fill_between(xs, [math.cos(x) for x in xs], color="C1")
    a.set(title="Waves", xlabel="time (s)", ylabel="mV")
    a.legend("lower left")
    b.bar([1, 2, 3], [3, 1, 2], color=[(200, 0, 0), (0, 150, 0), (0, 0, 220)], hatch="/")
    b.errorbar([1, 2, 3], [3, 1, 2], yerr=0.4, color="k")
    im = c.imshow(GRID, aspect="auto")
    fig.colorbar(im)
    d.scatter(xs, [x * x for x in xs], c=xs, size=6, marker="s")
    d.set(yinverted=True, grid=True)
    return fig


# -- the formats agree ---------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="needs pdftoppm")
def test_pdf_and_png_show_the_same_picture(tmp_path):
    fig = busy()
    fig.save(tmp_path / "f.pdf")
    subprocess.run(
        ["pdftoppm", "-r", "144", tmp_path / "f.pdf", tmp_path / "f"],
        check=True,
        capture_output=True,
    )
    ppm = next(tmp_path.glob("*.ppm")).read_bytes()
    _, size, _, body = ppm.split(b"\n", 3)
    w, h, rows = decode_png(fig.to_bytes("png", dpi=144))
    assert size == b"%d %d" % (w, h)
    far = 0
    for y, row in enumerate(rows):
        for x in range(w):
            i = 3 * (y * w + x)
            far += max(abs(row[4 * x + k] - body[i + k]) for k in range(3)) > 100
    # Only antialiased edges and glyphs may differ.
    assert far < 0.015 * w * h


def test_png_paints_what_the_svg_places():
    fig, ax = pp.subplots(figsize=(200, 160))
    ax.bar([1, 3], [2, 4], color=[(200, 0, 0), (0, 150, 0)])
    ax.scatter([2], [3], color=(0, 0, 220), size=10)
    for scale in (1, 3):
        w, h, rows = decode_png(fig.to_bytes("png", dpi=72 * scale))
        assert (w, h) == (200 * scale, 160 * scale)
        for x, y, color in ((1, 1, (200, 0, 0)), (3, 3.8, (0, 150, 0)), (2, 3, (0, 0, 220))):
            px, py = page(ax, x, y)
            assert pixel(rows, int(px * scale), int(py * scale))[:3] == color


def test_rendering_is_deterministic_across_threads():
    first = busy().to_bytes("png", dpi=72), busy().to_bytes("svg"), busy().to_bytes("pdf")
    with ThreadPoolExecutor(4) as pool:
        again = list(pool.map(lambda _: busy().to_bytes("png", dpi=72), range(6)))
    assert set(again) == {first[0]}
    assert (busy().to_bytes("svg"), busy().to_bytes("pdf")) == first[1:]


# -- PNG ---------------------------------------------------------------------------------------------


def test_png_declares_its_resolution():
    png = busy().to_bytes("png", dpi=300)
    x, y, unit = struct.unpack(">IIB", png[png.index(b"pHYs") + 4 :][:9])
    assert unit == 1 and x == y == pytest.approx(300 / 0.0254, abs=1)


def test_transparent_output_drops_only_the_page():
    fig, ax = pp.subplots(theme="dark", figsize=(100, 80))
    ax.bar([1], [1], color=RED)
    _, _, rows = decode_png(fig.to_bytes("png", dpi=72, transparent=True))
    x, y = page(ax, 1, 0.5)
    assert pixel(rows, 0, 0)[3] == 0 and pixel(rows, int(x), int(y)) == RED
    face = (*pp.themes.dark.figure_facecolor[:3], 255)
    assert shapes(fig)[0].fill == face
    opaque = fig.to_bytes("svg").decode()
    clear = fig.to_bytes("svg", transparent=True).decode()
    assert opaque.count("<path") == clear.count("<path") + 1


@pytest.mark.parametrize("dpi", [0, -1, math.nan, math.inf])
def test_impossible_resolutions_are_rejected(dpi):
    with pytest.raises(ValueError, match="dpi"):
        pp.subplots()[0].to_bytes("png", dpi=dpi)


def test_an_absurd_raster_is_an_error_not_a_crash():
    fig, _ = pp.subplots(figsize=(4000, 3000), units="in")
    with pytest.raises((ValueError, MemoryError, OverflowError)):
        fig.to_bytes("png", dpi=2400)


# -- PDF ---------------------------------------------------------------------------------------------


def fonts(pdf):
    """The font families embedded, without their subset tags."""
    names = re.findall(rb"/BaseFont\s*/[A-Z]{6}\+([^\s/>]+)", pdf)
    return {n.decode().removesuffix("-Identity-H") for n in names}


def test_pdf_text_is_real_text():
    fig = busy()
    fig.set(suptitle=r"Total $\sqrt{\sum_i x_i}$")
    pdf = fig.to_bytes("pdf")
    assert pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF")
    # Journals reject Type 3 fonts and outlined text.
    assert b"/Type3" not in pdf and b"/CharProcs" not in pdf
    for part in (b"CIDFontType2", b"/FontFile2", b"/Identity-H", b"/ToUnicode"):
        assert part in pdf, part  # the body font: embedded TrueType, extractable
    for part in (b"CIDFontType0", b"/FontFile3"):
        assert part in pdf, part  # the math font
    named = re.findall(rb"/BaseFont\s*/([^\s/>]+)", pdf)
    assert named and all(re.match(rb"[A-Z]{6}\+", n) for n in named)  # all subset


def test_tagging_a_pdf_adds_its_description():
    fig = busy()
    plain = fig.to_bytes("pdf")
    tagged = fig.to_bytes("pdf", tagged=True, title="A figure", alt="A rising line")
    assert b"/StructTreeRoot" in tagged and b"/StructTreeRoot" not in plain


@pytest.mark.parametrize("fmt", ["pdf", "svg"])
def test_a_marker_is_stored_once(fmt):
    def size(n):
        fig, ax = pp.subplots()
        ax.scatter(range(n), range(n))
        out = fig.to_bytes(fmt)
        if fmt == "pdf":
            assert 1 <= len(re.findall(rb"/Subtype\s*/Form", out)) <= 2
        return len(out)

    assert size(2000) - size(1000) < 60_000


def test_flipping_an_image_moves_its_pixels():
    fig, ax = pp.subplots()
    im = ax.imshow([[float(c * r % 7) for c in range(30)] for r in range(20)])
    ax.set(xinverted=True)
    (image,) = [s for s in shapes(fig) if s.kind == "image"]
    left, top, right, bottom = image.bounds
    assert right > left and bottom > top
    w, h, rows = decode_png(image.png)
    got = [pixel(rows, int((c + 0.5) * w / 30), int(3.5 * h / 20)) for c in range(30)]
    for color, c in zip(got, reversed(range(30)), strict=True):
        assert color == pytest.approx(im.cmap(im.norm(float(c * 3 % 7))), abs=2)
    assert re.search(rb"/Subtype\s*/Image", fig.to_bytes("pdf"))


# -- SVG and HTML ------------------------------------------------------------------------------------


def test_svg_labels_are_text_in_an_embedded_font():
    svg = busy().to_bytes("svg").decode()
    root = ET.fromstring(svg)
    text = ["".join(t.itertext()) for t in root.iter("{http://www.w3.org/2000/svg}text")]
    assert {"Waves", "time (s)", "mV", "wave"} <= set(text)
    assert "@font-face" in svg and "base64," in svg
    assert re.search(r"<g transform=\"matrix\([^\"]*\)\">\s*<text[^>]*>mV<", svg)  # rotated


def test_control_characters_do_not_break_the_svg():
    fig, ax = pp.subplots()
    ax.set(title="a\x00b\x0bc\x1bd")
    ET.fromstring(fig.to_bytes("svg"))


def test_two_svgs_can_share_a_page():
    ids = []
    for size, marker in (((200, 150), "o"), ((400, 300), "s")):
        fig, ax = pp.subplots(figsize=size)
        ax.scatter([0, 1], [0, 1], marker=marker)
        svg = fig.to_bytes("svg").decode()
        ids.append(set(re.findall(r'(?:url\(#|href="#)([^")]+)', svg)))
    assert ids[0] and ids[1] and not ids[0] & ids[1]


def test_html_is_one_self_contained_page():
    fig = busy()
    html = fig.to_bytes("html", title="A <b> title", alt='say "hi"').decode()
    assert html.startswith("<!DOCTYPE html>") and html.rstrip().endswith("</html>")
    assert "<html lang=" in html and "<title>A &lt;b&gt; title</title>" in html
    assert 'aria-label="say &quot;hi&quot;"' in html
    assert not re.search(r"""(?:src|href)\s*=\s*["']https?:|url\(\s*["']?https?:|@import""", html)
    svg = html[html.index("<svg") : html.index("</svg>") + 6]
    assert "Waves" in "".join(ET.fromstring(svg).itertext())


def test_saving_writes_what_to_bytes_returns(tmp_path):
    fig = busy()
    for ext in ("png", "pdf", "svg", "html"):
        fig.save(str(tmp_path / f"f.{ext}"), dpi=60)
        assert (tmp_path / f"f.{ext}").read_bytes() == fig.to_bytes(ext, dpi=60)
    fig.save(tmp_path / "F.PNG", dpi=60)
    assert (tmp_path / "F.PNG").read_bytes()[:4] == b"\x89PNG"
    with pytest.raises(ValueError, match="format"):
        fig.save(tmp_path / "none")


# -- animations -----------------------------------------------------------------------------------------


def wave(i):
    fig, ax = pp.subplots(figsize=(100, 70))
    ax.line(range(20), [math.sin(x / 3 - i) for x in range(20)])
    return fig


def chunks(png):
    pos, out = 8, []
    while pos < len(png):
        (n,) = struct.unpack(">I", png[pos : pos + 4])
        out.append((png[pos + 4 : pos + 8], png[pos + 8 : pos + 8 + n]))
        pos += 12 + n
    return out


@pytest.mark.parametrize("repeat", [True, False])
def test_gifs_hold_every_frame(repeat):
    gif = pp.animate(wave, 5, fps=10, repeat=repeat).to_bytes("gif", dpi=72)
    assert gif[:6] == b"GIF89a" and gif[-1:] == b";"
    assert struct.unpack("<HH", gif[6:10]) == (100, 70)
    delays = [struct.unpack("<H", m)[0] for m in re.findall(rb"\x21\xf9\x04.(..)", gif, re.S)]
    assert delays == [10] * 5  # hundredths of a second
    assert (b"NETSCAPE2.0" in gif) == repeat


@pytest.mark.parametrize("repeat", [True, False])
def test_apngs_number_their_frames(repeat):
    png = chunks(pp.animate(wave, 4, fps=10, repeat=repeat).to_bytes("apng", dpi=72))
    kinds = [k for k, _ in png]
    assert kinds.index(b"acTL") < kinds.index(b"IDAT") and kinds[-1] == b"IEND"
    assert struct.unpack(">II", dict(png)[b"acTL"]) == (4, 0 if repeat else 1)
    # Decoders reject a file whose frame parts are not numbered 0, 1, 2, ...
    numbered = [struct.unpack(">I", d[:4])[0] for k, d in png if k in (b"fcTL", b"fdAT")]
    assert numbered == list(range(len(numbered)))
    controls = [d for k, d in png if k == b"fcTL"]
    assert len(controls) == 4
    for d in controls:
        num, den = struct.unpack(">HH", d[20:24])
        assert num / den == pytest.approx(0.1)


def test_animations_save_and_display(tmp_path):
    anim = pp.animate(wave, [0, 2, 5], fps=10)
    for name, fmt in (("a.gif", "gif"), ("a.apng", "apng"), ("a.png", "apng")):
        anim.save(tmp_path / name, dpi=50)
        assert (tmp_path / name).read_bytes() == anim.to_bytes(fmt, dpi=50)
    bundle = anim._repr_mimebundle_()
    assert bundle["image/gif"][:3] == b"GIF" and "3 frames" in bundle["text/plain"]
    assert len({wave(i).to_bytes("png", dpi=50) for i in (0, 2, 5)}) == 3
    with pytest.raises(ValueError, match="format"):
        anim.to_bytes("mp4")


@pytest.mark.parametrize(
    ("args", "error", "match"),
    [
        ((wave, 0), ValueError, "at least one frame"),
        ((wave, []), ValueError, "at least one frame"),
        ((None, 3), TypeError, "function"),
        ((lambda i: None, 3), TypeError, "return a Figure"),
    ],
)
def test_animations_reject_bad_input(args, error, match):
    with pytest.raises(error, match=match):
        pp.animate(*args).to_bytes()
    with pytest.raises(ValueError, match="fps"):
        pp.animate(wave, 2, fps=0)


# -- themes in every format ----------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["default", "dark", "grayscale"])
def test_text_and_colors_stand_out_from_the_page(name):
    theme = getattr(pp.themes, name)

    def luminance(c):
        linear = [v / 3294.6 if v <= 10 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in c[:3]]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    def contrast(a, b):
        hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)

    assert contrast(theme.text_color, theme.background) > 7
    floor = 4.5 if name == "dark" else 1.2
    assert all(contrast(c, theme.background) >= floor for c in theme.palette)


def test_a_dark_page_reaches_every_format():
    fig, ax = pp.subplots(theme="dark", figsize=(100, 80))
    ax.hist([1, 2, 2, 3], 3)
    dark = pp.themes.dark.figure_facecolor
    assert pixel(decode_png(fig.to_bytes("png", dpi=72))[2], 0, 0) == dark
    code = "#{:02x}{:02x}{:02x}".format(*dark)
    assert code in fig.to_bytes("svg").decode() and code in fig.to_bytes("html").decode()
    assert frame(ax)[0] > 0


# -- TIFF, open files, and marks held as pixels --------------------------------------------------


@pytest.mark.parametrize("transparent", [False, True])
def test_tiff_has_the_pixels_of_the_png(transparent):
    image = pytest.importorskip("PIL.Image")
    fig = busy()
    look = {"dpi": 150, "transparent": transparent, "alt": "waves and bars", "title": "Fig. 1"}
    tiff = image.open(io.BytesIO(fig.to_bytes("tiff", **look)))
    png = image.open(io.BytesIO(fig.to_bytes("png", **look)))
    assert tiff.mode == ("RGBA" if transparent else "RGB")
    assert tiff.tobytes() == png.convert(tiff.mode).tobytes()
    assert tiff.info["dpi"] == (150, 150)
    assert tiff.info["compression"] == "tiff_lzw"
    assert (tiff.tag_v2[270], tiff.tag_v2[269]) == ("waves and bars", "Fig. 1")


def test_the_directory_of_a_tiff_is_in_order():
    data = busy().to_bytes("tiff", dpi=72, alt="a")
    magic, at = struct.unpack("<4sI", data[:8])
    assert magic == b"II*\0" and at % 2 == 0
    (n,) = struct.unpack_from("<H", data, at)
    tags = [struct.unpack_from("<H", data, at + 2 + 12 * i)[0] for i in range(n)]
    assert tags == sorted(set(tags))
    assert len(data) == at + 2 + 12 * n + 4


@pytest.mark.parametrize("name", ["f.tif", "f.tiff", "f.TIFF"])
def test_the_extension_of_a_tiff(tmp_path, name):
    busy().save(tmp_path / name)
    assert (tmp_path / name).read_bytes()[:4] == b"II*\0"


@pytest.mark.parametrize("fmt", ["png", "pdf", "svg", "tiff", "html"])
def test_figures_are_saved_to_open_files(tmp_path, fmt):
    fig = busy()
    buffer = io.BytesIO()
    fig.save(buffer, format=fmt, dpi=72)
    assert buffer.getvalue() == fig.to_bytes(fmt, dpi=72)
    with open(tmp_path / "f", "wb") as f:
        fig.save(f, format=fmt, dpi=72)
    fig.save(tmp_path / "other.name", format=fmt, dpi=72)  # it goes before the extension
    assert (tmp_path / "f").read_bytes() == (tmp_path / "other.name").read_bytes()


def test_what_cannot_be_saved_to():
    fig, _ = pp.subplots()
    with pytest.raises(ValueError, match="needs format="):
        fig.save(io.BytesIO())
    with pytest.raises(TypeError, match="takes a path or an open file, got int"):
        fig.save(3, format="png")
    with pytest.raises(ValueError, match=r"use \.pdf, \.svg, \.png, \.tiff or \.html"):
        fig.save("figure.docx")
    with pytest.raises(ValueError, match="format must be"):
        fig.save("figure.png", format="docx")


def many(rasterized):
    fig, ax = pp.subplots(figsize=(200, 160))
    xs = [i % 97 for i in range(3000)]
    marks = ax.scatter(xs, [i % 89 for i in range(3000)], color="r", size=3)
    marks.rasterized = rasterized
    ax.line([0, 96], [0, 88], color="b")
    return fig


def test_rasterized_marks_are_pixels_in_vector_files():
    sharp, held = many(False), many(True)
    assert held.to_bytes("png") == sharp.to_bytes("png")
    blue = [s for s in shapes(held) if s.stroke == (0, 0, 255, 255)]
    assert len(blue) == 1  # the rest stays as it is
    assert not [s for s in shapes(held) if s.fill == RED]
    (image,) = [s for s in shapes(held) if s.kind == "image"]
    left, top, right, bottom = image.bounds
    x0, y0 = page(held.axes[0], 0, 88)
    x1, y1 = page(held.axes[0], 96, 0)
    assert (left, top) == pytest.approx((x0 - 1.5, y0 - 1.5), abs=0.5)
    assert (right, bottom) == pytest.approx((x1 + 1.5, y1 + 1.5), abs=0.5)
    assert len(held.to_bytes("svg", dpi=72)) < len(sharp.to_bytes("svg")) / 2
    small, large = (len(held.to_bytes("pdf", dpi=dpi)) for dpi in (72, 300))
    assert small < large


@pytest.mark.skipif(shutil.which("pdftocairo") is None, reason="needs pdftocairo")
@pytest.mark.parametrize("dpi", [200, 288])
def test_rasterized_marks_stay_in_place(tmp_path, dpi):
    # Not with pdftoppm, which moves every image to whole pixels of its own.
    def pixels(fig):
        fig.save(tmp_path / "f.pdf", dpi=dpi)
        subprocess.run(
            ["pdftocairo", "-r", "144", "-png", "-singlefile", tmp_path / "f.pdf", tmp_path / "f"],
            check=True,
            capture_output=True,
        )
        return b"".join(map(bytes, decode_png((tmp_path / "f.png").read_bytes())[2]))

    a, b = pixels(many(False)), pixels(many(True))
    assert len(a) == len(b)
    assert sum(abs(p - q) > 100 for p, q in zip(a, b, strict=True)) < 0.001 * len(a)


def test_rasterized_marks_in_other_axes():
    fig, axs = pp.subplots(1, 2, projection="polar")
    for ax in axs:
        ax.scatter([0, 1], [1, 2], color="r").rasterized = True
        ax.bar([2], [1], color="r").rasterized = True
    assert len([s for s in shapes(fig) if s.kind == "image"]) == 4
    fig, ax = pp.subplots(projection="3d")
    dots = ax.scatter([0, 1], [0, 1], [0, 1], color="r")
    ax.surface([[0, 1]] * 2, [[0, 0], [1, 1]], [[0, 1], [1, 0]], color="b")
    same = fig.to_bytes("png")
    dots.rasterized = True  # the surface can hide it, so they are one image
    assert len([s for s in shapes(fig) if s.kind == "image"]) == 1
    assert fig.to_bytes("png") == same
    fig, ax = pp.subplots()
    ax.scatter([], []).rasterized = True  # nothing to hold
    ax.scatter([5], [5]).rasterized = True
    ax.set(xlim=(0, 1), ylim=(0, 1))
    assert not [s for s in shapes(fig) if s.kind == "image"]


# -- text over images ----------------------------------------------------------------------------


def test_a_halo_goes_around_the_letters():
    blue = (0, 0, 255, 255)

    def ink(**options):
        fig, ax = pp.subplots(figsize=(200, 160))
        ax.text(0.5, 0.5, "soma $x^2$\n_two_", color="r", coords="axes", fontsize=30, **options)
        _, _, rows = decode_png(fig.to_bytes("png", dpi=144))
        at = [(x, y) for y, row in enumerate(rows) for x in range(len(row) // 4)]
        return ({p for p in at if pixel(rows, *p) == c} for c in (RED, blue))

    letters, none = ink()
    same, near = ink(halo="b", halowidth=3)
    assert not none and near
    assert same == letters  # the halo covers no letter
    wide = max(min(math.dist(p, q) for q in letters) for p in list(near)[::97])
    assert 4 < wide < 9  # 3 points are 6 pixels


def test_a_halo_fades_with_its_text():
    fig, ax = pp.subplots()
    text = ax.annotate("a", (0, 0), (1, 1), halo="b", alpha=0.5)
    assert (0, 0, 255, 128) in {s.stroke for s in shapes(fig)}
    text.halo = None
    assert (0, 0, 255, 128) not in {s.stroke for s in shapes(fig)}
