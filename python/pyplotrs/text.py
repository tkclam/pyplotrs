"""Rich text: style part of a label.

Anywhere a label is accepted (titles, axis and tick labels, legend entries,
``Axes.text``) a rich-text span works too::

    ax.set(title=pp.rich("Growth ", pp.bold("+42%", color="C3"), " in 6 months"))

Helpers nest, and inner styles win. Style keys: ``weight`` ("normal"/"bold"),
``style`` ("normal"/"italic"), ``color``, ``bgcolor`` (highlight), ``underline``,
``strike``, and ``scale`` (relative to the label's size) or ``size`` (points).

Labels may contain ``$...$`` math. Inside math, ``\\textcolor{C1}{x}`` tints a
term.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any
from unicodedata import bidirectional

from . import _core

__all__ = ["Span", "bold", "italic", "mark", "plain", "rich", "strike", "underline"]

_STYLE_KEYS = frozenset(
    {"weight", "style", "color", "bgcolor", "underline", "strike", "size", "scale"}
)
_HIGHLIGHT = "#ffe89a"
_FORMULA = re.compile(r"(?<!\\)\$.*?(?<!\\)\$")


@dataclass(frozen=True)
class Span:
    """Text plus the style to draw it in. Build with `rich` and friends."""

    parts: tuple[Any, ...]
    style: Mapping[str, Any]

    def __post_init__(self) -> None:
        unknown = set(self.style) - _STYLE_KEYS
        if unknown:
            raise TypeError(
                f"unknown text style {sorted(unknown)}; expected any of {sorted(_STYLE_KEYS)}"
            )
        if "size" in self.style and "scale" in self.style:
            raise TypeError("pass size= (points) or scale= (relative), not both")

    def __reduce__(self) -> tuple[Any, ...]:
        return _span, (self.parts, dict(self.style))  # a mapping proxy cannot be pickled

    @property
    def text(self) -> str:
        """The plain characters, without styling."""
        return "".join(t for t, _ in flatten(self))

    def __str__(self) -> str:
        return self.text

    def __repr__(self) -> str:
        args = [repr(p) for p in self.parts] + [f"{k}={v!r}" for k, v in sorted(self.style.items())]
        return f"rich({', '.join(args)})"


Label = str | Span


def _span(parts: tuple[Any, ...], style: dict[str, Any]) -> Span:
    return Span(parts, MappingProxyType(style))


def rich(*parts: Any, **style: Any) -> Span:
    """A span of strings and nested spans, all in ``style``.

    Styles are ``color``, ``size`` (points), ``weight``, ``style``, ``underline``,
    ``strike`` and ``bgcolor``.
    """
    return _span(tuple(parts), dict(style))


def bold(*parts: Any, **style: Any) -> Span:
    """`rich` text in bold."""
    return rich(*parts, **{"weight": "bold", **style})


def italic(*parts: Any, **style: Any) -> Span:
    """`rich` text in italics."""
    return rich(*parts, **{"style": "italic", **style})


def underline(*parts: Any, **style: Any) -> Span:
    """`rich` text with a line under it."""
    return rich(*parts, **{"underline": True, **style})


def strike(*parts: Any, **style: Any) -> Span:
    """`rich` text with a line through it."""
    return rich(*parts, **{"strike": True, **style})


def mark(*parts: Any, **style: Any) -> Span:
    """Highlighted text, drawn over a ``bgcolor`` panel (pale yellow by default)."""
    return rich(*parts, **{"bgcolor": _HIGHLIGHT, **style})


def plain(s: Any) -> str:
    """The unstyled text of a label."""
    return s.text if isinstance(s, Span) else str(s)


def as_label(s: Any) -> Label:
    """A user-supplied label: spans pass through, anything else becomes ``str``."""
    return s if isinstance(s, Span) else str(s)


def flatten(obj: Any, base: Mapping[str, Any] | None = None) -> list[tuple[str, dict]]:
    """Leaves of a rich-text tree as ``(text, style)``, merging neighbors that
    share a style so they shape (and kern) as one run."""
    leaves: list[tuple[str, dict]] = []

    def walk(node: Any, style: dict) -> None:
        if isinstance(node, Span):
            inner = {**style, **node.style}
            for p in node.parts:
                walk(p, inner)
        elif isinstance(node, (list, tuple)):
            for p in node:
                walk(p, style)
        elif s := str(node):
            if leaves and leaves[-1][1] == style:
                leaves[-1] = (leaves[-1][0] + s, style)
            else:
                leaves.append((s, style))

    walk(obj, dict(base or {}))
    return leaves


def visual_order(leaves: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """The leaves of a label in the order they are drawn, left to right, cut
    where right-to-left text begins and ends."""
    text = "".join(t for t, _ in leaves)
    # U+FFFC stands for a formula, which counts as one left-to-right letter.
    whole = _FORMULA.sub(lambda m: "\ufffc" * len(m[0]), text)
    runs = [] if text.isascii() else _core.visual_runs(whole)
    if not any(rtl for *_, rtl in runs):
        return leaves
    out: list[tuple[str, dict]] = []
    for start, end, rtl in runs:
        pieces, pos = [], 0
        for t, style in leaves:
            a, b = max(start, pos), min(end, pos + len(t))
            if a < b:
                piece = text[a:b]
                if rtl and not any(bidirectional(c) in ("R", "AL") for c in piece):
                    piece = "\u200f" + piece  # an invisible letter, to turn it around
                pieces.append((piece, style))
            pos += len(t)
        out += reversed(pieces) if rtl else pieces
    return out
