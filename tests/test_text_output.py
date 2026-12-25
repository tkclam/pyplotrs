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


def test_two_figures_share_no_ids():
    ids = [set(re.findall(r' id="([^"]+)"', _svg(xlim=(0, hi)))) for hi in (1, 2, 1)]
    assert ids[0] and not ids[0] & ids[1]
    assert ids[0] == ids[2]  # the same figure gives the same file
    svg = _svg(xlim=(0, 1))
    used = set(re.findall(r'(?:url\(#|href="#)([^")]+)', svg))
    assert used == ids[0]
