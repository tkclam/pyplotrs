"""Color parsing.

A color can be given as:

* a palette reference, ``"C0"``, ``"C1"``, ... (the figure theme's palette)
* hex: ``"#rgb"``, ``"#rgba"``, ``"#rrggbb"`` or ``"#rrggbbaa"``
* a CSS color name (``"steelblue"``) or a single letter (``"k"``, ``"r"``, ...)
* one of matplotlib's old default colors, ``"tab:blue"``, or a level of gray from
  black to white, ``"0.75"``
* ``"none"``, which paints nothing
* a tuple or array of 3 or 4 numbers: fractions in 0-1 (``(1.0, 0.5, 0)``) or
  bytes in 0-255 (``(255, 128, 0)``). All integers means bytes; otherwise every
  entry must lie in 0-1.
* any of these with an opacity, ``("red", 0.5)``
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence
from numbers import Integral, Real
from typing import Any, TypeAlias

from ._data import warn

RGBA: TypeAlias = tuple[int, int, int, int]
ColorLike: TypeAlias = str | Sequence[float] | tuple[str | Sequence[float], float]

#: ``"tab:blue"`` and the others.
_TAB = {
    "blue": (31, 119, 180),
    "orange": (255, 127, 14),
    "green": (44, 160, 44),
    "red": (214, 39, 40),
    "purple": (148, 103, 189),
    "brown": (140, 86, 75),
    "pink": (227, 119, 194),
    "gray": (127, 127, 127),
    "olive": (188, 189, 34),
    "cyan": (23, 190, 207),
}
_TAB["grey"] = _TAB["gray"]

CSS_COLORS: dict[str, tuple[int, int, int]] = {
    "aliceblue": (240, 248, 255),
    "antiquewhite": (250, 235, 215),
    "aqua": (0, 255, 255),
    "aquamarine": (127, 255, 212),
    "azure": (240, 255, 255),
    "beige": (245, 245, 220),
    "bisque": (255, 228, 196),
    "black": (0, 0, 0),
    "blanchedalmond": (255, 235, 205),
    "blue": (0, 0, 255),
    "blueviolet": (138, 43, 226),
    "brown": (165, 42, 42),
    "burlywood": (222, 184, 135),
    "cadetblue": (95, 158, 160),
    "chartreuse": (127, 255, 0),
    "chocolate": (210, 105, 30),
    "coral": (255, 127, 80),
    "cornflowerblue": (100, 149, 237),
    "cornsilk": (255, 248, 220),
    "crimson": (220, 20, 60),
    "cyan": (0, 255, 255),
    "darkblue": (0, 0, 139),
    "darkcyan": (0, 139, 139),
    "darkgoldenrod": (184, 134, 11),
    "darkgray": (169, 169, 169),
    "darkgreen": (0, 100, 0),
    "darkgrey": (169, 169, 169),
    "darkkhaki": (189, 183, 107),
    "darkmagenta": (139, 0, 139),
    "darkolivegreen": (85, 107, 47),
    "darkorange": (255, 140, 0),
    "darkorchid": (153, 50, 204),
    "darkred": (139, 0, 0),
    "darksalmon": (233, 150, 122),
    "darkseagreen": (143, 188, 143),
    "darkslateblue": (72, 61, 139),
    "darkslategray": (47, 79, 79),
    "darkslategrey": (47, 79, 79),
    "darkturquoise": (0, 206, 209),
    "darkviolet": (148, 0, 211),
    "deeppink": (255, 20, 147),
    "deepskyblue": (0, 191, 255),
    "dimgray": (105, 105, 105),
    "dimgrey": (105, 105, 105),
    "dodgerblue": (30, 144, 255),
    "firebrick": (178, 34, 34),
    "floralwhite": (255, 250, 240),
    "forestgreen": (34, 139, 34),
    "fuchsia": (255, 0, 255),
    "gainsboro": (220, 220, 220),
    "ghostwhite": (248, 248, 255),
    "gold": (255, 215, 0),
    "goldenrod": (218, 165, 32),
    "gray": (128, 128, 128),
    "green": (0, 128, 0),
    "greenyellow": (173, 255, 47),
    "grey": (128, 128, 128),
    "honeydew": (240, 255, 240),
    "hotpink": (255, 105, 180),
    "indianred": (205, 92, 92),
    "indigo": (75, 0, 130),
    "ivory": (255, 255, 240),
    "khaki": (240, 230, 140),
    "lavender": (230, 230, 250),
    "lavenderblush": (255, 240, 245),
    "lawngreen": (124, 252, 0),
    "lemonchiffon": (255, 250, 205),
    "lightblue": (173, 216, 230),
    "lightcoral": (240, 128, 128),
    "lightcyan": (224, 255, 255),
    "lightgoldenrodyellow": (250, 250, 210),
    "lightgray": (211, 211, 211),
    "lightgreen": (144, 238, 144),
    "lightgrey": (211, 211, 211),
    "lightpink": (255, 182, 193),
    "lightsalmon": (255, 160, 122),
    "lightseagreen": (32, 178, 170),
    "lightskyblue": (135, 206, 250),
    "lightslategray": (119, 136, 153),
    "lightslategrey": (119, 136, 153),
    "lightsteelblue": (176, 196, 222),
    "lightyellow": (255, 255, 224),
    "lime": (0, 255, 0),
    "limegreen": (50, 205, 50),
    "linen": (250, 240, 230),
    "magenta": (255, 0, 255),
    "maroon": (128, 0, 0),
    "mediumaquamarine": (102, 205, 170),
    "mediumblue": (0, 0, 205),
    "mediumorchid": (186, 85, 211),
    "mediumpurple": (147, 112, 219),
    "mediumseagreen": (60, 179, 113),
    "mediumslateblue": (123, 104, 238),
    "mediumspringgreen": (0, 250, 154),
    "mediumturquoise": (72, 209, 204),
    "mediumvioletred": (199, 21, 133),
    "midnightblue": (25, 25, 112),
    "mintcream": (245, 255, 250),
    "mistyrose": (255, 228, 225),
    "moccasin": (255, 228, 181),
    "navajowhite": (255, 222, 173),
    "navy": (0, 0, 128),
    "oldlace": (253, 245, 230),
    "olive": (128, 128, 0),
    "olivedrab": (107, 142, 35),
    "orange": (255, 165, 0),
    "orangered": (255, 69, 0),
    "orchid": (218, 112, 214),
    "palegoldenrod": (238, 232, 170),
    "palegreen": (152, 251, 152),
    "paleturquoise": (175, 238, 238),
    "palevioletred": (219, 112, 147),
    "papayawhip": (255, 239, 213),
    "peachpuff": (255, 218, 185),
    "peru": (205, 133, 63),
    "pink": (255, 192, 203),
    "plum": (221, 160, 221),
    "powderblue": (176, 224, 230),
    "purple": (128, 0, 128),
    "rebeccapurple": (102, 51, 153),
    "red": (255, 0, 0),
    "rosybrown": (188, 143, 143),
    "royalblue": (65, 105, 225),
    "saddlebrown": (139, 69, 19),
    "salmon": (250, 128, 114),
    "sandybrown": (244, 164, 96),
    "seagreen": (46, 139, 87),
    "seashell": (255, 245, 238),
    "sienna": (160, 82, 45),
    "silver": (192, 192, 192),
    "skyblue": (135, 206, 235),
    "slateblue": (106, 90, 205),
    "slategray": (112, 128, 144),
    "slategrey": (112, 128, 144),
    "snow": (255, 250, 250),
    "springgreen": (0, 255, 127),
    "steelblue": (70, 130, 180),
    "tan": (210, 180, 140),
    "teal": (0, 128, 128),
    "thistle": (216, 191, 216),
    "tomato": (255, 99, 71),
    "turquoise": (64, 224, 208),
    "violet": (238, 130, 238),
    "wheat": (245, 222, 179),
    "white": (255, 255, 255),
    "whitesmoke": (245, 245, 245),
    "yellow": (255, 255, 0),
    "yellowgreen": (154, 205, 50),
}

# matplotlib's single-letter names.
CSS_COLORS.update(
    {
        "b": (0, 0, 255),
        "g": (0, 128, 0),
        "r": (255, 0, 0),
        "c": (0, 191, 191),
        "m": (191, 0, 191),
        "y": (191, 191, 0),
        "k": (0, 0, 0),
        "w": (255, 255, 255),
    }
)


def _hex(spec: str) -> RGBA:
    body = spec[1:]
    if len(body) in (3, 4):
        body = "".join(c * 2 for c in body)
    try:
        if len(body) not in (6, 8):
            raise ValueError
        vals = [int(body[i : i + 2], 16) for i in range(0, len(body), 2)]
    except ValueError:
        raise ValueError(f"malformed hex color {spec!r}") from None
    return (vals[0], vals[1], vals[2], vals[3] if len(vals) == 4 else 255)


def _byte(v: float) -> int:
    return max(0, min(255, round(v)))


def is_one_color(color: Any) -> bool:
    """Whether ``color`` is one color, not a list of colors."""
    if isinstance(color, str):
        return True
    if not hasattr(color, "__len__"):
        return False
    if len(color) == 2:  # a color and its opacity
        return isinstance(color[1], Real) and not isinstance(color[0], Real)
    return len(color) in (3, 4) and all(isinstance(v, Real) for v in color)


def _from_numbers(values: tuple[Any, ...]) -> RGBA:
    if not all(isinstance(v, Real) for v in values):
        raise TypeError(f"a color tuple needs numbers, got {values!r}")
    if all(isinstance(v, Integral) for v in values):
        if not all(0 <= v <= 255 for v in values):
            raise ValueError(f"color bytes run from 0 to 255, got {values!r}")
        if type(values[0]) is int and max(values) == 1:
            warn(
                f"the color {values!r} is read as 0-255 bytes, so it is nearly black; "
                f"write {tuple(float(v) for v in values)!r} for 0-1 fractions"
            )
        scale = 1.0
    elif all(0.0 <= v <= 1.0 for v in values):
        scale = 255.0
    elif all(0.0 <= v <= 255.0 and v == int(v) for v in values):
        scale = 1.0  # whole numbers that happen to be stored as floats
    else:
        raise ValueError(
            f"a color tuple is either all fractions in 0-1 or all bytes in 0-255, got {values!r}"
        )
    r, g, b, a = (_byte(v * scale) for v in (*values, 255.0 / scale)[:4])
    return (r, g, b, a)


def to_rgba(color: ColorLike, palette: Sequence[RGBA] = ()) -> RGBA:
    """Resolve ``color`` to an ``(r, g, b, a)`` tuple of bytes.

    ``palette`` is what ``"C0"``, ``"C1"``, ... index into (cycling).
    """
    if isinstance(color, str):
        if color[:1] == "C" and color[1:].isdigit():
            if not palette:
                raise ValueError(f"{color!r} needs a palette to resolve against")
            return tuple(palette[int(color[1:]) % len(palette)])  # type: ignore[return-value]
        if color.startswith("#"):
            return _hex(color)
        name = color.lower().replace(" ", "")
        if name == "none":
            return (255, 255, 255, 0)
        if re.fullmatch(r"\d*\.?\d+|\d+\.", name):
            if float(name) > 1:
                raise ValueError(f"a level of gray runs from '0' to '1', got {color!r}")
            level = _byte(255 * float(name))
            return (level, level, level, 255)
        named = _TAB.get(name[4:]) if name.startswith("tab:") else CSS_COLORS.get(name)
        if named is None:
            meant = difflib.get_close_matches(name, CSS_COLORS, 1)
            hint = f"; did you mean {meant[0]!r}?" if meant else ""
            raise ValueError(f"unknown color {color!r}{hint}")
        return (*named, 255)
    try:
        values: tuple[Any, ...] = tuple(color)
    except TypeError:
        raise TypeError(f"expected a color string or tuple, got {color!r}") from None
    if len(values) == 2 and is_one_color(values):
        opacity = float(values[1])
        if not 0 <= opacity <= 1:
            raise ValueError(f"the opacity of a color runs from 0 to 1, got {color!r}")
        return with_alpha(to_rgba(values[0], palette), opacity)
    if len(values) not in (3, 4):
        raise ValueError(f"a color tuple needs 3 or 4 components, got {color!r}")
    return _from_numbers(values)


def with_alpha(color: RGBA, alpha: float) -> RGBA:
    """``color`` with its opacity multiplied by ``alpha`` (0-1)."""
    if alpha >= 1.0:
        return color
    return (color[0], color[1], color[2], _byte(color[3] * max(alpha, 0.0)))


def luminance(color: RGBA) -> float:
    """How bright an opaque ``color`` is, from 0 to 1, as defined for contrast on
    the web (WCAG)."""

    def linear(v: int) -> float:
        c = v / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = map(linear, color[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: RGBA, b: RGBA) -> float:
    """The contrast between two opaque colors, from 1 to 21."""
    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


def over(top: RGBA, below: RGBA) -> RGBA:
    """What ``top`` looks like on an opaque color ``below``."""
    a = top[3] / 255
    r, g, b = (_byte(t * a + u * (1 - a)) for t, u in zip(top[:3], below[:3], strict=True))
    return (r, g, b, 255)


def to_hex(color: RGBA) -> str:
    """``"#rrggbb"``, or ``"#rrggbbaa"`` when not opaque."""
    r, g, b, a = color
    return f"#{r:02x}{g:02x}{b:02x}" + ("" if a == 255 else f"{a:02x}")
