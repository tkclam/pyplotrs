"""Right-to-left and mixed-direction labels, read back from the SVG.

Hebrew letters are written as escapes so that editors keep the source in order:
alef is ``\\u05d0``, bet ``\\u05d1``, gimel ``\\u05d2``.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

import pyplotrs as pp

HEBREW = "\u05d0\u05d1\u05d2"


def drawn(label: object) -> str:
    """The characters of a title from left to right."""
    fig, ax = pp.subplots()
    ax.set(xticks=[], yticks=[], title=label)
    root = ET.fromstring(fig.to_bytes("svg"))
    out = []
    for t in root.iter("{http://www.w3.org/2000/svg}text"):
        xs = [float(x) for x in t.attrib["x"].split()]
        out += zip(xs, "".join(t.itertext()), strict=True)
    return "".join(c for _, c in sorted(out, key=lambda p: p[0]) if c != "\u200f")


@pytest.mark.parametrize(
    ("label", "order"),
    [
        (HEBREW, HEBREW[::-1]),
        (f"Time ({HEBREW}) 5", f"Time ({HEBREW[::-1]}) 5"),
        (f"{HEBREW} 12.5%", f"12.5% {HEBREW[::-1]}"),
        (f"{HEBREW} $x+1$", f"x+1 {HEBREW[::-1]}"),
        (f"{HEBREW} abc $x+1$", f"abc x+1 {HEBREW[::-1]}"),
        (f"$x$ {HEBREW}", f"{HEBREW[::-1]} x"),
        ("Time (s)", "Time (s)"),
    ],
)
def test_labels_are_drawn_in_reading_order(label, order):
    assert drawn(label) == order


def test_rich_text_follows_the_same_order():
    label = pp.rich(pp.bold("\u05d0\u05d1"), "\u05d2 abc", pp.italic(" def"), " 5")
    assert drawn(label) == drawn(label.text)
    math = pp.rich(pp.bold(HEBREW), " (abc) $x+1$")
    assert drawn(math) == drawn(math.text)


def test_brackets_face_the_text_they_enclose():
    # The opening bracket is on the right of Hebrew text and must look like ")".
    fig, ax = pp.subplots()
    ax.set(xticks=[], yticks=[], title=f"({HEBREW})")
    canvas = fig._render()
    assert canvas.measure(f"({HEBREW})", 10) == canvas.measure(f"){HEBREW}(", 10)


def test_accents_sit_above_capitals():
    fig, ax = pp.subplots()
    ax.set(xticks=[], yticks=[], title="X\u0302")
    root = ET.fromstring(fig.to_bytes("svg"))
    (t,) = root.iter("{http://www.w3.org/2000/svg}text")
    ys = [float(y) for y in t.attrib["y"].split()]
    assert len(ys) == 1 or ys[1] <= ys[0]
