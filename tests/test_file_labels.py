"""``title=`` and ``alt=`` reach every file format."""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET

import pyplotrs as pp

from .conftest import decode_png

LABELS = {"title": "Größe & time", "alt": "A <steep> rise"}


def growth() -> pp.Figure:
    fig, ax = pp.subplots()
    ax.set(title="Growth", xlabel="day", ylabel="size")
    return fig


def test_svg():
    svg = "{http://www.w3.org/2000/svg}"
    root = ET.fromstring(growth().to_bytes("svg", **LABELS))
    assert root.findtext(f"{svg}title") == LABELS["title"]
    assert root.findtext(f"{svg}desc") == LABELS["alt"]
    assert root.get("role") == "img"
    # Without them there is no tooltip in browsers.
    assert ET.fromstring(growth().to_bytes("svg")).find(f"{svg}title") is None


def test_png():
    png = growth().to_bytes("png", **LABELS)
    text, pos = {}, 8
    while pos < len(png):
        (length,) = struct.unpack(">I", png[pos : pos + 4])
        if png[pos + 4 : pos + 8] == b"iTXt":
            key, _, value = png[pos + 8 : pos + 8 + length].partition(b"\0" * 5)
            text[key.decode()] = value.decode()
        pos += 12 + length
    assert text == {"Title": LABELS["title"], "Description": LABELS["alt"]}
    assert decode_png(png) == decode_png(growth().to_bytes("png"))


def test_pdf():
    pdf = growth().to_bytes("pdf", title="A title", alt="Alt text")
    assert b"A title" in pdf
    assert b"Alt text" in pdf
    assert b"/StructTreeRoot" in pdf  # alt text needs a tagged file
    plain = growth().to_bytes("pdf")
    assert b"/StructTreeRoot" not in plain
    assert b"Growth" in plain  # the figure's own title
    unlabeled = pp.subplots()[0]
    assert b"/Title" not in unlabeled.to_bytes("pdf")
    assert b"/Title(Figure)" in unlabeled.to_bytes("pdf", tagged=True)


def test_html():
    page = growth().to_bytes("html", **LABELS).decode()
    assert "<title>Größe &amp; time</title>" in page
    assert 'aria-label="A &lt;steep&gt; rise"' in page
