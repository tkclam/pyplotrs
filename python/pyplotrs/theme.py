"""Themes: every style default a figure is drawn with, in one immutable object.

Pass a theme to a figure, or set the default for new figures::

    fig, ax = pp.subplots(theme="dark")
    pp.set_theme(font_family=("Helvetica",), grid=True)

Derive variants with ``replace``::

    big = pp.themes.default.replace(tick_label_size=10, axis_label_size=11)
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal, get_args, get_origin, get_type_hints

from . import _check, _core, _hints
from ._data import figsize_points
from .colormaps import Colormap
from .colormaps import get as get_colormap
from .colormaps import palette as _palette
from .colors import RGBA, ColorLike, contrast, over, to_rgba

__all__ = ["Theme", "dark", "default", "get_theme", "grayscale", "set_theme", "theme_context"]

# Okabe & Ito (2008): distinguishable under the common color-vision deficiencies.
# Yellow comes last: a yellow line is faint on white, and any darker yellow is
# harder to tell from the orange with those deficiencies.
_OKABE_ITO: tuple[RGBA, ...] = (
    (0, 0, 0, 255),
    (230, 159, 0, 255),
    (86, 180, 233, 255),
    (0, 158, 115, 255),
    (0, 114, 178, 255),
    (213, 94, 0, 255),
    (204, 121, 167, 255),
    (240, 228, 66, 255),
)

# The same hues re-aimed at a dark page: black becomes off-white and the blue
# is lifted to keep 4.5:1 contrast.
_OKABE_ITO_DARK: tuple[RGBA, ...] = (
    (235, 235, 235, 255),
    *_OKABE_ITO[1:4],
    (33, 130, 195, 255),
    *_OKABE_ITO[5:],
)

# Ordered by bisection, so any prefix is as spread out as possible. More than
# four grays cannot be told apart in print.
_GRAYS: tuple[RGBA, ...] = (
    (0, 0, 0, 255),
    (120, 120, 120, 255),
    (60, 60, 60, 255),
    (165, 165, 165, 255),
)

Weight = Literal["normal", "bold"]


@dataclass(frozen=True)
class Theme:
    """Style defaults for a figure. Sizes are in points.

    The defaults are tuned for a single journal column (~3.5 in wide): compact
    type, thin rules, no grid, and only the left and bottom spines.
    """

    # Fonts. `font_family` is tried in order; the bundled Liberation Sans
    # (metric-compatible with Arial) is always the last resort. Whichever face
    # is used is embedded in saved files.
    font_family: tuple[str, ...] = ("Arial", "Helvetica", "Liberation Sans")
    math_fontset: Literal["sans", "stix"] = "sans"
    # Sign negative tick labels with U+2212 MINUS rather than a hyphen.
    unicode_minus: bool = True

    tick_label_size: float = 8.0
    axis_label_size: float = 9.0
    title_size: float = 10.0
    suptitle_size: float = 11.0
    legend_size: float = 8.0
    title_weight: Weight = "normal"
    suptitle_weight: Weight = "normal"
    axis_label_weight: Weight = "normal"

    palette: tuple[RGBA, ...] = _OKABE_ITO
    text_color: RGBA = (0, 0, 0, 255)
    spine_color: RGBA = (0, 0, 0, 255)
    spines: tuple[str, ...] = ("left", "bottom")
    spine_width: float = 0.8
    tick_length: float = 2.5
    tick_direction: Literal["out", "in"] = "out"

    # Lines and markers. Marks that are usually thinner than a line (error
    # bars, contours, the edges of bars) or smaller keep their proportion.
    line_width: float = 1.2
    marker_size: float = 5.0
    cmap: str | Colormap = "viridis"

    grid: bool = False
    grid_color: RGBA = (221, 221, 221, 255)
    grid_width: float = 0.6

    # The page, in points, and the pixels per inch of saved images.
    figsize: tuple[float, float] = (250.0, 200.0)
    dpi: float = 200.0

    # `None` paints nothing: PDF/SVG stay transparent and PNG is white.
    figure_facecolor: RGBA | None = None
    axes_facecolor: RGBA | None = None
    legend_facecolor: RGBA = (255, 255, 255, 255)
    legend_edgecolor: RGBA = (179, 179, 179, 255)

    def __post_init__(self) -> None:
        if isinstance(self.font_family, str):
            object.__setattr__(self, "font_family", (self.font_family,))
        for name, hint in get_type_hints(Theme).items():
            value = getattr(self, name)
            if name.endswith("color"):  # any spelling; stored as bytes
                value = None if value is None else to_rgba(value)
            elif hint is float:
                value = _check.length(name, value)
            elif hint is bool:
                value = _check.flag(name, value)
            elif get_origin(hint) is Literal:
                value = _check.choice(name, value, get_args(hint))
            object.__setattr__(self, name, value)
        sides = ("left", "right", "top", "bottom")
        spines = (self.spines,) if isinstance(self.spines, str) else tuple(self.spines)
        for side in spines:
            _check.choice("each of spines", side, sides)
        object.__setattr__(self, "spines", spines)
        get_colormap(self.cmap)
        object.__setattr__(self, "figsize", figsize_points(self.figsize, "pt"))
        _check.positive("dpi", self.dpi)
        if not self.palette:
            raise ValueError("palette needs at least one color")
        colors = _palette(self.palette) if isinstance(self.palette, str) else self.palette
        object.__setattr__(self, "palette", tuple(to_rgba(c) for c in colors))

    def color(self, spec: ColorLike) -> RGBA:
        """Resolve a color, with ``"C0"``, ``"C1"``, ... taken from this theme's palette."""
        return to_rgba(spec, self.palette)

    def ink_across(self, fill: RGBA) -> RGBA:
        """A color for lines that run over a ``fill`` and on over the background: that
        of the text, or one halfway to the background where it would not show."""
        fill = over(fill, self.background)
        if contrast(self.text_color, fill) >= 2:
            return self.text_color
        return over((*self.text_color[:3], 128), self.background)

    def replace(self, **changes: Any) -> Theme:
        """A copy of this theme with ``changes`` applied."""
        known = [f.name for f in dataclasses.fields(self)]
        for name in changes:
            if name not in known:
                meant = _hints.suggest(name, known)
                hint = f"did you mean {meant!r}?" if meant else f"it has {', '.join(known)}"
                raise TypeError(f"a theme has no {name!r}; {hint}")
        return dataclasses.replace(self, **changes)

    @property
    def resolved_font(self) -> str:
        """The family text is drawn in on this machine: the first of
        ``font_family`` that is installed, or the bundled Liberation Sans."""
        return _core.Scene(1.0, 1.0, list(self.font_family)).font_faces()[0][0]

    @property
    def background(self) -> RGBA:
        """What shows behind the plot: used for hairlines between filled shapes."""
        return self.axes_facecolor or self.figure_facecolor or (255, 255, 255, 255)

    def __repr__(self) -> str:
        for name, preset in PRESETS.items():
            if self == preset:
                return f"<Theme {name!r}>"
        return "<Theme (custom)>"


default = Theme()
grayscale = Theme(palette=_GRAYS)
dark = Theme(
    palette=_OKABE_ITO_DARK,
    text_color=(235, 235, 235, 255),
    spine_color=(235, 235, 235, 255),
    figure_facecolor=(18, 18, 18, 255),
    grid_color=(45, 45, 45, 255),
    legend_facecolor=(18, 18, 18, 255),
    legend_edgecolor=(73, 73, 73, 255),
)

PRESETS: dict[str, Theme] = {"default": default, "grayscale": grayscale, "dark": dark}

_current = default


def resolve(theme: Theme | str | None) -> Theme:
    """A theme from a ``Theme``, a preset name, or ``None`` (the current default)."""
    if theme is None:
        return _current
    if isinstance(theme, Theme):
        return theme
    try:
        return PRESETS[theme]
    except KeyError:
        raise ValueError(f"unknown theme {theme!r}; choose from {sorted(PRESETS)}") from None


def set_theme(theme: Theme | str | None = None, **changes: Any) -> Theme:
    """Set the theme new figures use, optionally with changes. Returns it.

    ``set_theme()`` with no arguments restores the built-in default::

        pp.set_theme("dark")
        pp.set_theme(font_family=("Helvetica",), tick_direction="in")
    """
    global _current
    base = default if theme is None and not changes else resolve(theme)
    _current = base.replace(**changes) if changes else base
    return _current


@contextmanager
def theme_context(theme: Theme | str | None = None, **changes: Any) -> Iterator[Theme]:
    """Like `set_theme`, but only for the figures made in a ``with`` block::

    with pp.theme_context("dark", line_width=2):
        fig, ax = pp.subplots()
    """
    global _current
    before = _current
    _current = resolve(theme).replace(**changes)
    try:
        yield _current
    finally:
        _current = before


def get_theme() -> Theme:
    """The theme new figures use."""
    return _current
