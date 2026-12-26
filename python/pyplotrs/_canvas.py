"""The drawing surface: a Rust scene plus text layout on top of it.

Device coordinates are points with y pointing down. Every label goes through
`Canvas.measure` before it is drawn, so measurements are cached per canvas.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from difflib import get_close_matches
from functools import wraps
from typing import Concatenate, Literal, NamedTuple, ParamSpec, TypeVar
from unicodedata import category

from . import _core, _data
from .colors import RGBA
from .text import Label, Span, flatten, rich, visual_order
from .theme import Theme, default

HAlign = Literal["left", "center", "right"]
VAlign = Literal["baseline", "top", "center", "bottom"]
Weight = Literal["normal", "bold"]
Style = Literal["normal", "italic"]

Affine = tuple[float, float, float, float, float, float]
IDENTITY: Affine = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

DASHES: dict[str, list[float] | None] = {
    "solid": None,
    "-": None,
    "dashed": [4.0, 3.0],
    "--": [4.0, 3.0],
    "dotted": [1.0, 2.5],
    ":": [1.0, 2.5],
    "dashdot": [5.0, 2.0, 1.0, 2.0],
    "-.": [5.0, 2.0, 1.0, 2.0],
}
NO_LINE = ("none", "None", "", " ")

#: Text anchored further than this from the page, in points, is not drawn.
FAR = 1e6


def dash(linestyle: str, width: float) -> list[float] | None:
    """The dash pattern for a line style name, for a line ``width`` points wide."""
    try:
        pattern = DASHES[linestyle]
    except KeyError:
        names = ", ".join(repr(k) for k in DASHES)
        raise ValueError(
            f"unknown linestyle {linestyle!r}; expected one of {names} or 'none'"
        ) from None
    # The patterns suit lines up to 1.2 pt, the default. For wider ones they
    # grow with the width, or the round caps would fill the gaps.
    k = max(1.0, width / 1.2)
    return pattern and [k * v for v in pattern]


def check_linestyle(linestyle: str) -> str:
    if linestyle not in NO_LINE:
        dash(linestyle, 1.0)
    return linestyle


MARKERS = tuple("os^v<>Ddph*PX+x|_")


def check_marker(marker: str | None) -> str | None:
    if marker is not None and marker not in MARKERS:
        dot = "; for a dot use 'o' with a smaller size" if marker in (".", ",") else ""
        raise ValueError(f"unknown marker {marker!r}; expected one of {', '.join(MARKERS)}{dot}")
    return marker


class MathTextWarning(UserWarning):
    """A label uses a TeX command pyplotrs does not implement, or a character
    no available font can draw. The label still renders, but not as intended."""


def _missing_font(families: tuple[str, ...]) -> str:
    asked = " or ".join(repr(f) for f in families)
    near = get_close_matches(families[0], _core.font_families(), n=1) if families else []
    hint = f" Did you mean {near[0]!r}?" if near else ""
    return f"no font named {asked} is installed; text is drawn in Liberation Sans.{hint}"


class Extent(NamedTuple):
    width: float
    ascent: float
    depth: float

    @property
    def height(self) -> float:
        return self.ascent + self.depth


class _Run(NamedTuple):
    text: str
    size: float
    bold: bool
    italic: bool
    color: RGBA | None = None
    bgcolor: RGBA | None = None
    underline: bool = False
    strike: bool = False


class _Line(NamedTuple):
    runs: list[_Run]
    widths: list[float]
    extent: Extent


def _stack(lines: list[_Line]) -> Extent:
    """The extent of lines set below each other: each starts where the one
    above it ends."""
    if len(lines) == 1:
        return lines[0].extent
    first, *rest = (line.extent for line in lines)
    return Extent(
        max(line.extent.width for line in lines),
        first.ascent,
        first.depth + sum(e.height for e in rest),
    )


_BREAK = re.compile(r"\r\n|\r|\n")
_WORD = re.compile(r"(?:\$[^$\r\n]*\$|[^\s])+")  # math is one word, spaces and all


_MATH_COLOR = re.compile(r"\\(textcolor|colorbox)\{([^{}]*)\}")
_PAD_X, _PAD_Y = 0.18, 0.10  # highlight panel padding, as a fraction of size


class Canvas:
    """A figure being drawn. ``warned`` is what its figure has warned about."""

    def __init__(
        self, width: float, height: float, theme: Theme, warned: set[str] | None = None
    ) -> None:
        self.width, self.height, self.theme = width, height, theme
        self.scene = _core.Scene(width, height, list(theme.font_family), theme.math_fontset)
        self._extents: dict[tuple, Extent] = {}
        self._typeset_plain: dict[tuple, tuple[list[_Line], Extent]] = {}
        self._metrics: dict[tuple, tuple[float, ...]] = {}
        self._warned = set() if warned is None else warned
        if not self.scene.font_found and theme.font_family != default.font_family:
            self._warn(_missing_font(theme.font_family), "font", UserWarning)
        s = self.scene
        self.path, self.segments, self.rects = s.path, s.segments, s.rects
        self.arrows, self.caps = s.arrows, s.caps
        self.colored_line = s.colored_line
        self.polygons, self.band, self.markers = s.polygons, s.band, s.markers
        self.image, self.colormapped_image = s.image, s.colormapped_image
        self.bars, self.contour_bands = s.bars, s.contour_bands

    def _warn(self, message: str, key: str, category: type[Warning] = MathTextWarning) -> None:
        """Warn at the user's line, once per figure and ``key``."""
        if key not in self._warned:
            self._warned.add(key)
            _data.warn(message, category)

    # -- text --------------------------------------------------------------

    def font_metrics(
        self, size: float, bold: bool = False, italic: bool = False
    ) -> tuple[float, ...]:
        """``(ascent, descent, underline_offset, underline_width, strike_offset, strike_width)``."""
        key = (size, bold, italic)
        if key not in self._metrics:
            self._metrics[key] = self.scene.font_metrics(size, bold=bold, italic=italic)
        return self._metrics[key]

    def line_height(self, size: float) -> tuple[float, float]:
        """The body font's ``(ascent, descent)`` at ``size``."""
        a, d, *_ = self.font_metrics(size)
        return a, d

    def _prepare(self, s: str) -> str:
        """``s`` with theme colors resolved, and tabs (which fonts cannot draw)
        turned into spaces."""
        s = s.replace("\t", " ")
        if "\\textcolor" not in s and "\\colorbox" not in s:
            return s

        def sub(m: re.Match) -> str:
            try:
                r, g, b, a = self.theme.color(m.group(2))
            except (ValueError, TypeError) as e:
                self._warn(f"{e} (in {s!r}); the text keeps its color", m.group(0))
                return m.group(0)
            return f"\\{m.group(1)}{{#{r:02x}{g:02x}{b:02x}{a:02x}}}"

        return _MATH_COLOR.sub(sub, s)

    def _measure_plain(self, s: str, size: float, bold: bool, italic: bool) -> Extent:
        key = (s, size, bold, italic)
        hit = self._extents.get(key)
        if hit is not None:
            return hit
        if "$" in s and "\\" in s:
            for name in self.scene.unknown_commands(s, size):
                self._warn(
                    f"unknown TeX command \\{name} in {s!r} is drawn as plain letters", f"\\{name}"
                )
        if not (s.isascii() and s.isprintable()):
            # Characters of category Cf, such as direction marks, are invisible.
            missing = [c for c in self.scene.missing_glyphs(s) if category(c) != "Cf"]
            new = [c for c in missing if c not in self._warned]
            if new:
                self._warned.update(new)
                names = ", ".join(f"{c!r} (U+{ord(c):04X})" for c in new)
                _data.warn(
                    f"no font can draw {names} in {s!r}; boxes are drawn instead. Add a font "
                    "that has them to the theme's font_family.",
                    MathTextWarning,
                )
        ext = Extent(*self.scene.measure(s, size, bold=bold, italic=italic))
        self._extents[key] = ext
        return ext

    def _typeset(
        self, s: Label, size: float, bold: bool, italic: bool
    ) -> tuple[list[_Line], Extent]:
        """A label's lines and its extent, remembered for plain text."""
        if isinstance(s, Span):
            lines = self._lines(s, size, bold, italic)
            return lines, _stack(lines)
        key = (s, size, bold, italic)
        hit = self._typeset_plain.get(key)
        if hit is None:
            lines = self._lines(s, size, bold, italic)
            hit = self._typeset_plain[key] = lines, _stack(lines)
        return hit

    def _lines(self, s: Label, size: float, bold: bool, italic: bool) -> list[_Line]:
        """The lines of a label, each split into runs of one style."""
        if isinstance(s, str) and not _BREAK.search(s):
            only = _Run(self._prepare(s), size, bold, italic)
            e = self._measure_plain(only.text, size, bold, italic)
            return [_Line([only], [e.width], e)]
        leaves: list[list[tuple[str, dict]]] = [[]]
        for text, st in flatten(s) if isinstance(s, Span) else [(str(s), {})]:
            for i, piece in enumerate(_BREAK.split(text)):
                if i:
                    leaves.append([])
                if piece or i:  # an empty piece still gives its line a height
                    leaves[-1].append((piece, st))

        def run(text: str, st: dict) -> _Run:
            return _Run(
                self._prepare(text),
                float(st["size"]) if "size" in st else size * float(st.get("scale", 1.0)),
                bold if "weight" not in st else st["weight"] == "bold",
                italic if "style" not in st else st["style"] == "italic",
                None if st.get("color") is None else self.theme.color(st["color"]),
                None if st.get("bgcolor") is None else self.theme.color(st["bgcolor"]),
                bool(st.get("underline")),
                bool(st.get("strike")),
            )

        out = []
        for line in leaves:
            runs = [run(text, st) for text, st in (visual_order(line) if len(line) > 1 else line)]
            widths, ascent, depth, pad = [], 0.0, 0.0, 0.0
            for r in runs:
                e = self._measure_plain(r.text, r.size, r.bold, r.italic)
                widths.append(e.width)
                ascent, depth = max(ascent, e.ascent), max(depth, e.depth)
                if r.bgcolor is not None:
                    pad = max(pad, r.size * _PAD_Y)
            if len(leaves) > 1:  # keep empty lines and lines of math apart from the next
                a, d = self.line_height(max((r.size for r in runs), default=size))
                ascent, depth = max(ascent, a), max(depth, d)
            out.append(_Line(runs, widths, Extent(sum(widths), ascent + pad, depth + pad)))
        return out

    def measure(
        self, s: Label, size: float, weight: str = "normal", style: str = "normal"
    ) -> Extent:
        """``(width, ascent, depth)`` of a label in points. The ascent is that
        of the first line; the lines after it count as depth."""
        return self._typeset(s, size, weight == "bold", style == "italic")[1]

    def wrap(self, s: Label, width: float, size: float, weight: str = "normal") -> Label:
        """``s`` with line breaks added between words, so that no line is
        wider than ``width`` points unless a single word is."""
        if self.measure(s, size, weight).width <= width:
            return s
        leaves = [(_BREAK.sub("\n", t), st) for t, st in flatten(s)]

        def piece(start: int, end: int) -> Label:
            """The characters ``start..end`` of the label, in their styles."""
            parts, at = [], 0
            for text, st in leaves:
                if part := text[max(start - at, 0) : max(end - at, 0)]:
                    parts.append(rich(part, **st) if st else part)
                at += len(text)
            return rich(*parts) if isinstance(s, Span) else "".join(map(str, parts))

        lines, begin = [], 0
        whole = "".join(text for text, _ in leaves)
        for paragraph in _BREAK.split(whole):
            start = end = begin
            for word in _WORD.finditer(whole, begin, begin + len(paragraph)):
                if (
                    end > start
                    and self.measure(piece(start, word.end()), size, weight).width > width
                ):
                    lines.append(piece(start, end))
                    start = word.start()
                end = word.end()
            lines.append(piece(start, end))
            begin += len(paragraph) + 1
        if not isinstance(s, Span):
            return "\n".join(map(str, lines))
        return rich(*(p for i, line in enumerate(lines) for p in (["\n", line] if i else [line])))

    def text(
        self,
        x: float,
        y: float,
        s: Label,
        size: float,
        color: RGBA | None = None,
        *,
        weight: str = "normal",
        style: str = "normal",
        ha: HAlign = "left",
        va: VAlign = "baseline",
        rotation: float = 0.0,
        halo: tuple[RGBA, float] | None = None,
    ) -> Extent:
        """Draw a label anchored at ``(x, y)``; ``rotation`` is degrees
        counter-clockwise about the anchor, and ``halo`` the color and width of a
        band around the letters. Returns its extent."""
        color = self.theme.text_color if color is None else color
        lines, ext = self._typeset(s, size, weight == "bold", style == "italic")
        if not (abs(x) <= FAR and abs(y) <= FAR):
            return ext
        dy = {
            "baseline": 0.0,
            "top": ext.ascent,
            "center": (ext.ascent - ext.depth) / 2,
            "bottom": -ext.depth,
        }[va]
        if rotation:
            t = math.radians(rotation)
            c, s_ = math.cos(t), math.sin(t)
            with self.group((c, -s_, s_, c, x, y)):
                self._draw_lines(0.0, dy, lines, color, ha, halo)
        else:
            self._draw_lines(x, y + dy, lines, color, ha, halo)
        return ext

    def _draw_lines(
        self,
        x: float,
        y: float,
        lines: list[_Line],
        color: RGBA,
        ha: HAlign,
        halo: tuple[RGBA, float] | None = None,
    ) -> None:
        """Draw ``lines`` below each other, the first with its baseline at
        ``y``, each aligned with ``x`` by ``ha``."""
        places = []
        for i, line in enumerate(lines):
            if i:
                y += lines[i - 1].extent.depth + line.extent.ascent
            w = line.extent.width
            places.append((x - {"left": 0.0, "center": w / 2, "right": w}[ha], y, line))
        if halo is not None:  # of all lines first, so that it covers none
            for left, base, line in places:
                self._draw_halo(left, base, line, halo)
        for left, base, line in places:
            self._draw_line(left, base, line, color)

    def _draw_halo(self, x: float, y: float, line: _Line, halo: tuple[RGBA, float]) -> None:
        for r, w in zip(line.runs, line.widths, strict=True):
            if r.text:
                self.scene.text(
                    x, y, r.text, r.size, halo[0],
                    bold=r.bold, italic=r.italic, halo=halo, letters=False,
                )  # fmt: skip
            x += w

    def _draw_line(self, x: float, y: float, line: _Line, color: RGBA) -> None:
        # Panels first, then glyphs, then rules, so later runs never cover
        # earlier ones.
        cursor = x
        for r, w in zip(line.runs, line.widths, strict=True):
            if r.bgcolor is not None:
                px = r.size * _PAD_X
                self.rects(
                    [cursor - px],
                    [y - line.extent.ascent],
                    [cursor + w + px],
                    [y + line.extent.depth],
                    fill=r.bgcolor,
                )
            cursor += w
        cursor = x
        for r, w in zip(line.runs, line.widths, strict=True):
            if r.text:
                self.scene.text(
                    cursor, y, r.text, r.size, r.color or color, bold=r.bold, italic=r.italic
                )
            cursor += w
        cursor = x
        for r, w in zip(line.runs, line.widths, strict=True):
            if r.underline or r.strike:
                _, _, uo, uw, so, sw = self.font_metrics(r.size, r.bold, r.italic)
                for on, off, width in ((r.underline, uo, uw), (r.strike, so, sw)):
                    if on:
                        self.segments(
                            [cursor],
                            [y + off],
                            [cursor + w],
                            [y + off],
                            color=r.color or color,
                            width=width,
                        )
            cursor += w

    # -- groups and helpers --------------------------------------------------

    @contextmanager
    def group(
        self,
        transform: Affine = IDENTITY,
        *,
        clip: tuple[float, float, float, float] | None = None,
        clip_circle: tuple[float, float, float] | None = None,
        clip_path: tuple[list[float], list[float]] | None = None,
        opacity: float = 1.0,
        name: str | None = None,
        raster: bool = False,
    ) -> Iterator[None]:
        """Draw inside a transformed, clipped and/or translucent group. A
        ``name`` makes it easy to find in an editor: SVG uses it for the id. With
        ``raster``, PDF and SVG files hold it as pixels."""
        self.scene.begin_group(
            transform,
            clip=clip,
            clip_circle=clip_circle,
            clip_path=clip_path,
            opacity=opacity,
            name=name,
            raster=raster,
        )
        try:
            yield
        finally:
            self.scene.end_group()

    def hatch(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        pattern: str,
        color: RGBA,
        width: float = 0.6,
        spacing: float = 6.0,
        outline: tuple[list[float], list[float]] | None = None,
    ) -> None:
        """Fill a device rectangle (or the polygon ``outline`` inside it) with
        hatch lines: any of ``/ \\ | - + x``."""
        # A shape can reach far off the page; hatch no more than what shows.
        x0, x1 = (min(max(v, -spacing), self.width + spacing) for v in sorted((x0, x1)))
        y0, y1 = (min(max(v, -spacing), self.height + spacing) for v in sorted((y0, y1)))
        a, b, c, d = [], [], [], []

        def seg(p: float, q: float, r: float, s: float) -> None:
            a.append(p)
            b.append(q)
            c.append(r)
            d.append(s)

        if "|" in pattern or "+" in pattern:
            for i in range(int((x1 - x0) / spacing) + 1):
                seg(x0 + i * spacing, y0, x0 + i * spacing, y1)
        if "-" in pattern or "+" in pattern:
            for i in range(int((y1 - y0) / spacing) + 1):
                seg(x0, y0 + i * spacing, x1, y0 + i * spacing)
        diag = spacing * math.sqrt(2.0)
        n = int((x1 - x0 + y1 - y0) / diag) + 1
        if "/" in pattern or "x" in pattern:
            for i in range(n):
                k = x0 + y0 + i * diag  # lines of constant x + y
                seg(k - y0, y0, k - y1, y1)
        if "\\" in pattern or "x" in pattern:
            for i in range(n):
                k = x0 - y1 + i * diag  # lines of constant x - y
                seg(k + y0, y0, k + y1, y1)
        if a:
            with self.group(clip=(x0, y0, x1 - x0, y1 - y0), clip_path=outline):
                self.segments(a, b, c, d, color=color, width=width)


P = ParamSpec("P")
R = TypeVar("R")


def part(
    name: str | Callable[..., str],
) -> Callable[[Callable[Concatenate[Canvas, P], R]], Callable[Concatenate[Canvas, P], R]]:
    """Decorate a drawing function so that what it draws is a group called
    ``name``, which may be a function of the same arguments."""

    def decorate(
        draw: Callable[Concatenate[Canvas, P], R],
    ) -> Callable[Concatenate[Canvas, P], R]:
        @wraps(draw)
        def grouped(canvas: Canvas, *args: P.args, **kwargs: P.kwargs) -> R:
            called = name if isinstance(name, str) else name(canvas, *args, **kwargs)
            with canvas.group(name=called):
                return draw(canvas, *args, **kwargs)

        return grouped

    return decorate
