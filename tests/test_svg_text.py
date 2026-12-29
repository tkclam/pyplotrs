"""Text in SVG files: small, selectable, and drawn with the glyphs the other formats use."""

from __future__ import annotations

import base64
import re
import struct
import xml.etree.ElementTree as ET
import zlib

import pytest

import pyplotrs as pp

SVG = "{http://www.w3.org/2000/svg}"


def web_fonts(svg: str) -> dict[str, set[str]]:
    """The characters each embedded font can draw, by family name."""
    out = {}
    for name, data in re.findall(
        r"font-family:'([^']+)';[^{}]*src:url\(data:font/woff;base64,([^)]+)\)", svg
    ):
        woff = base64.b64decode(data)
        chars: set[str] = set()
        for i in range(struct.unpack(">H", woff[12:14])[0]):
            at = 44 + 20 * i
            offset, packed, size = struct.unpack(">3I", woff[at + 4 : at + 16])
            if woff[at : at + 4] == b"cmap":
                table = woff[offset : offset + packed]
                table = table if packed == size else zlib.decompress(table)
                for first, last, _ in struct.iter_unpack(">3I", table[28:]):
                    chars |= {chr(c) for c in range(first, last + 1)}
        out[name] = chars
    return out


def drawn_with(svg: str) -> list[tuple[str, str]]:
    """``(text, family)`` of every stretch of text."""
    out = []
    for t in ET.fromstring(svg).iter(f"{SVG}text"):
        family = t.attrib["font-family"].split("'")[1]
        out.append((t.text or "", family))
        for span in t:
            out += [
                (span.text or "", span.attrib["font-family"].split("'")[1]),
                (span.tail or "", family),
            ]
    return [(text, family) for text, family in out if text]


def svg_of(theme: pp.Theme | None = None, **labels: object) -> str:
    fig, ax = pp.subplots(theme=theme)
    ax.line([0, 1], [0, 1])
    ax.set(**labels)
    return fig.to_bytes("svg").decode()


@pytest.mark.parametrize("fontset", ["sans", "stix"])
def test_svg_embeds_only_the_characters_it_draws(fontset):
    theme = pp.themes.default.replace(font_family="Liberation Sans", math_fontset=fontset)
    svg = svg_of(
        theme,
        title=pp.rich("Bold ", pp.italic("fly"), weight="bold"),
        xlabel=r"$\displaystyle\sum_i x_i^2 \in \mathbb{R}$ (µm)",
    )
    assert len(svg) < 60_000
    fonts = web_fonts(svg)
    used: dict[str, set[str]] = {name: set() for name in fonts}
    for text, family in drawn_with(svg):
        used[family] |= set(text)
    assert used == fonts


def test_font_names_follow_the_content():
    # Two figures pasted into one page must not replace each other's fonts.
    a, b = web_fonts(svg_of(title="abc")), web_fonts(svg_of(title="xyz"))
    assert not a.keys() & b.keys()
    assert web_fonts(svg_of(title="abc")) == a


def test_every_character_has_a_position():
    svg = svg_of(title="AVAST e\u0301 5 µm")
    (title,) = [
        t for t in ET.fromstring(svg).iter(f"{SVG}text") if "AVAST" in "".join(t.itertext())
    ]
    xs = [float(x) for x in title.attrib["x"].split()]
    assert len(xs) == len("AVAST e\u0301 5 µm")
    assert xs == sorted(xs)
    assert len(title.attrib["y"].split()) == 1
