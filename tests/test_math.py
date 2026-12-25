"""TeX math in labels, read back from the SVG."""

from __future__ import annotations

import warnings

import pytest

import pyplotrs as pp

from .drawn import texts


def title(expr: str) -> str:
    """The characters a title draws, without the tick labels."""
    fig, ax = pp.subplots()
    ax.set(xticks=[], yticks=[], title=expr)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        return "".join(t for t, _ in texts(fig))


@pytest.mark.parametrize(
    ("expr", "drawn"),
    [
        (r"$\phi\varphi$", "ϕφ"),
        (r"$\epsilon\varepsilon$", "ϵε"),
        ("$x'$", "x′"),
        ("$f''(x)$", "f′′(x)"),
        (r"$\|x\|$", "‖x‖"),
        (r"$5\%$", "5%"),
        (r"$3\,\AA$", "3Å"),
        (r"${\rm d}x$", "dx"),
        (r"$\boldsymbol{\beta}$", "β"),
        (r"$\overset{a}{=}$", "=a"),
        (r"$a \not= b$", "a≠b"),
        (r"$\text{50\% done}$", "50% done"),
        (r"$A \rightleftharpoons B$", "A⇌B"),
    ],
)
def test_commands_draw_what_tex_draws(expr, drawn):
    assert title(expr) == drawn


def test_symbols_typed_as_themselves_are_spaced_like_commands():
    fig, ax = pp.subplots()
    canvas = fig._render()
    assert canvas.measure("$x ≤ 5$", 10) == canvas.measure(r"$x \leq 5$", 10)
    assert canvas.measure("$a → b$", 10) == canvas.measure(r"$a \to b$", 10)


@pytest.mark.parametrize("label", ["cost ($)", "price $ 5", "$"])
def test_a_lone_dollar_sign_is_drawn(label):
    assert title(label) == label
