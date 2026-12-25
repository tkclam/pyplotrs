"""Warnings about fonts, characters and TeX commands: where, how often, what they say."""

from __future__ import annotations

import inspect
import warnings

import pytest

import pyplotrs as pp

# U+0378 and U+0379 are not assigned, so no font has them.


def warned(fig: pp.Figure, times: int = 1) -> list[warnings.WarningMessage]:
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        for _ in range(times):
            fig.to_bytes("svg")
    return list(w)


def labeled(text: str, **theme: object) -> pp.Figure:
    fig, ax = pp.subplots(theme=pp.get_theme().replace(**theme))
    ax.set(xlabel=text)
    return fig


@pytest.mark.parametrize("text", [r"$\nosuch$", "\u0378\u0379", r"$\textcolor{rde}{x}$"])
def test_each_figure_warns_once_at_the_users_line(text):
    for _ in range(2):  # a second figure is as wrong as the first
        (w,) = warned(labeled(text), times=2)
        assert issubclass(w.category, pp.MathTextWarning)
        assert w.filename == inspect.getsourcefile(warned)


def test_characters_without_a_font_are_named_together():
    (w,) = warned(labeled("a\u0378\u0379 b\u0378"))
    assert "U+0378" in str(w.message)
    assert "U+0379" in str(w.message)


def test_a_font_that_is_not_installed():
    (w,) = warned(labeled("time", font_family="Liberaton Sans"))
    assert "'Liberaton Sans'" in str(w.message)
    assert "Did you mean 'Liberation Sans'?" in str(w.message)
    assert not warned(labeled("time", font_family=("No Such Font", "Liberation Sans")))
    assert not warned(labeled("time", font_family="liberation sans"))
    assert not warned(labeled("time", font_family=pp.themes.default.font_family))


def test_the_theme_tells_which_font_is_used():
    assert pp.themes.default.replace(font_family="No Such Font").resolved_font == "Liberation Sans"
