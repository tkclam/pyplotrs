"""The parts of an SVG figure can be found by their ids."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pyplotrs as pp

ID = "{http://www.w3.org/2000/svg}g[@id]"


def ids(node: ET.Element) -> list[str]:
    return [g.attrib["id"] for g in node.iterfind(f".//{ID}")]


def svg(fig: pp.Figure) -> ET.Element:
    return ET.fromstring(fig.to_bytes("svg"))


def test_every_panel_is_a_group_of_named_parts():
    fig, axs = pp.subplots(1, 2, figsize=(500, 200))
    for ax in axs:
        ax.line([0, 1], [0, 1], label="control")
        ax.line([0, 1], [1, 0], label="ΔF/F (%)")
        ax.scatter([0, 1], [1, 0])
        ax.set(title="Growth", xlabel="day", ylabel="size")
        ax.legend()
    fig.suptitle = "Both"
    root = svg(fig)
    names = ["line_control", "line_ΔF_F", "scatter", "spines", "x_axis", "y_axis"]
    names += ["title", "legend"]
    panels = [g for g in root if g.get("id", "").startswith("axes")]
    assert [g.get("id") for g in panels] == ["axes", "axes_2"]
    for g in panels:
        assert ids(g) == [f"{g.get('id')}_{name}" for name in names]
    assert ids(root)[-1] == "suptitle"
    title = next(g for g in root.iter() if g.get("id") == "axes_2_title")
    assert "".join(title.itertext()).strip() == "Growth"


def test_ids_are_unique():
    fig, ax = pp.subplots(figsize=(400, 300))
    for label in (None, None, "2", None, "a", "a", "a 2", "a"):
        ax.line([0, 1], [0, 1], label=label)
    inset = ax.inset_axes((0.6, 0.1, 0.3, 0.3))
    inset.line([0, 1], [0, 1])
    twin = ax.twinx()
    twin.line([0, 1], [5, 6])
    found = ids(svg(fig))
    assert len(found) == len(set(found))
    lines = [i for i in found if re.match("axes_line", i)]
    assert lines[:5] == ["axes_line", "axes_line_2", "axes_line_2_2", "axes_line_3", "axes_line_a"]
    assert "axes_inset_line" in found
    assert "axes_y_axis_2" in found


def test_other_kinds_of_axes_have_parts():
    fig, ax = pp.subplots(projection="polar")
    ax.line([0, 1], [1, 1], label="path")
    ax.set(title="Heading")
    ax.legend()
    assert ids(svg(fig)) == ["axes", "axes_line_path", "axes_title", "axes_legend"]
    fig, ax = pp.subplots(projection="3d")
    ax.line([0, 1], [0, 1], [0, 1])
    ax.set(title="Path")
    assert ids(svg(fig)) == ["axes", "axes_title"]
