"""What a type checker says about calls as users write them."""

import inspect
import json
import subprocess
import sys
import typing
from pathlib import Path

import pytest

import pyplotrs as pp
from pyplotrs import _check, _legend, axes, scales

CALLS = Path(__file__).with_name("typed_calls.py")


def test_a_type_checker_finds_typos_and_accepts_the_rest():
    pytest.importorskip("pyright")
    command = [sys.executable, "-m", "pyright", "--outputjson", "--pythonpath", sys.executable]
    done = subprocess.run(
        [*command, str(CALLS)], capture_output=True, encoding="utf-8", timeout=300
    )
    found: dict[int, str] = {}
    for d in json.loads(done.stdout)["generalDiagnostics"]:
        if d["severity"] == "error":
            found.setdefault(d["range"]["start"]["line"] + 1, d["message"])
    lines = CALLS.read_text(encoding="utf-8").splitlines()
    wrong = {i for i, line in enumerate(lines, 1) if line.endswith("# error")}
    accepted = [lines[i - 1] for i in sorted(wrong - set(found))]
    refused = [f"{lines[i - 1]}  -> {found[i]}" for i in sorted(set(found) - wrong)]
    assert (accepted, refused) == ([], [])


def options(f):
    return {k for k, p in inspect.signature(f).parameters.items() if p.kind is p.KEYWORD_ONLY}


def test_the_types_say_what_the_code_checks():
    assert set(axes.LineOptions.__annotations__) == options(pp.Axes.line)
    assert set(axes.ShapeOptions.__annotations__) == options(pp.Axes.polygon)
    assert typing.get_args(axes.LegendLoc) == _legend.LOCATIONS
    assert typing.get_args(axes.Corner) == _check.CORNERS
    assert set(typing.get_args(typing.get_args(axes.ScaleLike)[1])) == set(scales._BY_NAME)
