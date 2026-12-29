"""pyplotrs: fast, publication-quality figures, with a Rust rendering core.

    import pyplotrs as pp

    fig, ax = pp.subplots()
    ax.line([0, 1, 2, 3], [0, 1, 4, 9], label="$y = x^2$")
    ax.set(title="Hello", xlabel="x", ylabel="y")
    ax.legend()
    fig.save("hello.pdf")  # vector, with real selectable text

Every figure is an explicit object: there is no current-figure state. The
default style comes from the theme (see `set_theme`).
"""

from typing import TYPE_CHECKING

from . import _hints, colormaps, colors, norms, scales, ticker
from . import theme as themes
from ._canvas import MathTextWarning
from ._core import __version__
from .animation import Animation, animate
from .artists import Artist
from .axes import Axes
from .colormaps import Colormap
from .figure import Figure, figure, subplot_mosaic, subplots
from .text import Span, bold, italic, mark, plain, rich, strike, underline
from .theme import Theme, get_theme, set_theme, theme_context

__all__ = [
    "Animation",
    "Artist",
    "Axes",
    "Colormap",
    "Figure",
    "MathTextWarning",
    "Span",
    "Theme",
    "__version__",
    "animate",
    "bold",
    "colormaps",
    "colors",
    "figure",
    "get_theme",
    "italic",
    "mark",
    "norms",
    "plain",
    "rich",
    "scales",
    "set_theme",
    "strike",
    "subplot_mosaic",
    "subplots",
    "theme_context",
    "themes",
    "ticker",
    "underline",
]

if not TYPE_CHECKING:  # so that a type checker still finds a typo

    def __getattr__(name: str):
        if name[:1] == "_":
            raise AttributeError(f"module 'pyplotrs' has no attribute {name!r}")
        raise AttributeError(_hints.no_module_attribute(name, __all__))
