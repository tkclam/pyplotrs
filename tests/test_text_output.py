"""Text as the backends write it: fonts, ids, odd characters, deep math."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pytest

import pyplotrs as pp

TEXT = "{http://www.w3.org/2000/svg}text"


@pytest.mark.parametrize("fmt", ["png", "pdf", "svg"])
def test_math_nested_too_deeply_is_an_error(fmt):
    fig, ax = pp.subplots()
    ax.set(title="$" + "{" * 100_000 + "x" + "}" * 100_000 + "$")
    with pytest.raises(ValueError, match="nest"):
        fig.to_bytes(fmt)
    ax.set(title="$" + "x^{" * 20 + "x" + "}" * 20 + "$")
    assert fig.to_bytes(fmt)


def _svg(**kwargs):
    fig, ax = pp.subplots()
    ax.line([0, 1], [0, 1], marker="o")
    ax.set(**kwargs)
    return fig.to_bytes("svg").decode()


def _texts(svg):
    return {"".join(t.itertext()): t for t in ET.fromstring(svg).iter(TEXT)}


@pytest.mark.parametrize("char", ["\x00", "\x01", "\x0b", "\x1b", "\ufffe"])
def test_characters_xml_does_not_allow_are_replaced(char):
    with pytest.warns(pp.MathTextWarning, match="no font can draw"):
        svg = _svg(title=f"a{char}<b>")
    t = _texts(svg)["a\ufffd<b>"]
    assert len(t.attrib["x"].split()) == 5


def test_line_breaks_and_tabs_do_not_warn(recwarn):
    _svg(title="a\tb")
    assert not recwarn


def test_text_names_the_real_font():
    svg = _svg(title=pp.rich(pp.bold("Title"), pp.italic("slanted"), " plain"))
    for text, weight, style in (
        ("Title", "700", "normal"),
        ("slanted", "400", "italic"),
        (" plain", "400", "normal"),
    ):
        at = _texts(svg)[text].attrib
        # The embedded font first, then the one it was made from.
        embedded, real = at["font-family"].split(", ")[:2]
        assert real == "'Liberation Sans'"
        assert (at["font-weight"], at["font-style"]) == (weight, style)
        face = f"@font-face{{font-family:{embedded};font-weight:{weight};font-style:{style};"
        assert svg.count(face) == 1


@pytest.mark.parametrize("text", ["efficient flow", "e\u0301a\u0302b", "AVAV To", "plain"])
def test_every_character_has_its_own_position(text):
    xs = [float(v) for v in _texts(_svg(title=text))[text].attrib["x"].split()]
    assert len(xs) == len(text)
    assert xs == sorted(xs)


def test_two_figures_refer_to_different_ids():
    """Ids are global in a web page. Those of the parts are names to read."""
    figures = [_svg(xlim=(0, hi)) for hi in (1, 2, 1)]
    used = [set(re.findall(r'(?:url\(#|href="#)([^")]+)', svg)) for svg in figures]
    assert used[0] and not used[0] & used[1]
    assert figures[0] == figures[2]  # the same figure gives the same file
    given = set(re.findall(r' id="([^"]+)"', figures[0]))
    assert used[0] == {i for i in given if not i.startswith("axes")}
