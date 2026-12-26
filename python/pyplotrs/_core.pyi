# Stub for the compiled extension (crates/python). Keep in step with it.

from collections.abc import Sequence
from typing import Literal

from typing_extensions import Buffer

_RGBA = tuple[int, int, int, int]
_Floats = Sequence[float] | Buffer
_Bytes = bytes | bytearray | Buffer
_Rect = tuple[float, float, float, float]
_Cap = Literal["butt", "round", "square"]
_Join = Literal["miter", "round", "bevel"]

__version__: str

class Transform:
    def __init__(
        self,
        ax: float = 1.0,
        bx: float = 0.0,
        ay: float = 1.0,
        by: float = 0.0,
        xscale: str = "linear",
        yscale: str = "linear",
        view: tuple[float, float, float, float] | None = None,
    ) -> None: ...
    def within(self, x: float, y: float, w: float, h: float) -> Transform: ...
    def x(self, x: float) -> float: ...
    def y(self, y: float) -> float: ...
    def corner(self, x: float, y: float) -> tuple[float, float] | None: ...

class Scene:
    def __init__(
        self,
        width: float,
        height: float,
        font_family: Sequence[str] = ...,
        math_fontset: Literal["sans", "stix"] = "sans",
    ) -> None: ...
    def path(
        self,
        xs: _Floats,
        ys: _Floats,
        tf: Transform | None = None,
        *,
        stroke: _RGBA | None = None,
        width: float = 1.0,
        fill: _RGBA | None = None,
        close: bool = False,
        dash: Sequence[float] | None = None,
        cap: _Cap = "butt",
        join: _Join = "round",
        simplify: float | None = None,
    ) -> None: ...
    def colored_line(
        self,
        xs: _Floats,
        ys: _Floats,
        values: _Floats,
        lut: _Bytes,
        vmin: float,
        vmax: float,
        tf: Transform | None = None,
        *,
        norm: str = "linear",
        nearest: bool = False,
        width: float = 1.0,
        dash: Sequence[float] | None = None,
        simplify: float | None = None,
    ) -> None: ...
    def segments(
        self,
        x0: _Floats,
        y0: _Floats,
        x1: _Floats,
        y1: _Floats,
        tf: Transform | None = None,
        *,
        color: _RGBA,
        width: float = 1.0,
        dash: Sequence[float] | None = None,
        phase: _Floats | None = None,
        cap: _Cap = "butt",
    ) -> None: ...
    def caps(
        self,
        x0: _Floats,
        y0: _Floats,
        x1: _Floats,
        y1: _Floats,
        tf: Transform | None = None,
        *,
        half: float,
        vertical: bool,
        color: _RGBA,
        width: float = 1.0,
    ) -> None: ...
    def arrows(
        self,
        x0: _Floats,
        y0: _Floats,
        x1: _Floats,
        y1: _Floats,
        tf: Transform | None = None,
        *,
        color: _RGBA,
        width: float = 1.0,
        head_length: float = 8.0,
        head_width: float = 3.2,
    ) -> None: ...
    def rects(
        self,
        x0: _Floats,
        y0: _Floats,
        x1: _Floats,
        y1: _Floats,
        tf: Transform | None = None,
        *,
        fill: _RGBA | None = None,
        fills: _Bytes | None = None,
        stroke: _RGBA | None = None,
        width: float = 1.0,
        sealed: bool = False,
    ) -> None: ...
    def polygons(
        self,
        xs: _Floats,
        ys: _Floats,
        counts: Sequence[int],
        tf: Transform | None = None,
        *,
        fill: _RGBA | None = None,
        fills: _Bytes | None = None,
        stroke: _RGBA | None = None,
        width: float = 1.0,
        dash: Sequence[float] | None = None,
        sealed: bool = False,
    ) -> None: ...
    def band(
        self,
        seq: _Floats,
        lo: _Floats,
        hi: _Floats,
        tf: Transform | None = None,
        *,
        fill: _RGBA,
        swap: bool = False,
        shown: _Bytes | None = None,
    ) -> None: ...
    def markers(
        self,
        xs: _Floats,
        ys: _Floats,
        tf: Transform | None = None,
        *,
        marker: str = "o",
        size: float | _Floats = 5.0,
        fill: _RGBA | None = None,
        fills: _Bytes | None = None,
        edge: _RGBA | None = None,
        edge_width: float = 1.0,
    ) -> None: ...
    def solids(
        self, parts: Sequence[object], elev: float, azim: float, frame: tuple[float, ...]
    ) -> None: ...
    def image(
        self,
        rgba: _Bytes,
        width: int,
        height: int,
        xs: _Floats,
        ys: _Floats,
        tf: Transform | None = None,
        *,
        view: _Rect,
        nearest: bool = False,
    ) -> None: ...
    def colormapped_image(
        self,
        values: _Floats,
        width: int,
        height: int,
        xs: _Floats,
        ys: _Floats,
        lut: _Bytes,
        vmin: float,
        vmax: float,
        tf: Transform | None = None,
        *,
        view: _Rect,
        norm: str = "linear",
        nearest: bool = False,
        edge: _RGBA | None = None,
        edge_width: float = 0.5,
    ) -> None: ...
    def bars(
        self,
        x0: _Floats,
        y0: _Floats,
        x1: _Floats,
        y1: _Floats,
        tf: Transform | None = None,
        *,
        view: _Rect,
        fill: _RGBA,
        separator: _RGBA | None = None,
    ) -> None: ...
    def contour_bands(
        self,
        values: _Floats,
        width: int,
        height: int,
        xs: _Floats,
        ys: _Floats,
        levels: _Floats,
        fills: _Bytes,
        tf: Transform | None = None,
        *,
        view: _Rect,
    ) -> None: ...
    def text(
        self,
        x: float,
        y: float,
        s: str,
        size: float,
        color: _RGBA,
        *,
        bold: bool = False,
        italic: bool = False,
        halo: tuple[_RGBA, float] | None = None,
        letters: bool = True,
    ) -> None: ...
    def measure(
        self, s: str, size: float, *, bold: bool = False, italic: bool = False
    ) -> tuple[float, float, float]: ...
    def font_metrics(
        self, size: float, *, bold: bool = False, italic: bool = False
    ) -> tuple[float, float, float, float, float, float]: ...
    def unknown_commands(self, s: str, size: float) -> list[str]: ...
    def missing_glyphs(self, s: str) -> list[str]: ...
    @property
    def font_found(self) -> bool: ...
    def font_faces(self) -> list[tuple[str, str]]: ...
    def font_data(self) -> bytes: ...
    def count(self) -> int: ...
    def hidden(
        self, since: int, boxes: Sequence[tuple[float, float, float, float]]
    ) -> list[float]: ...
    def begin_group(
        self,
        transform: tuple[float, float, float, float, float, float] = ...,
        *,
        clip: tuple[float, float, float, float] | None = None,
        clip_circle: tuple[float, float, float] | None = None,
        clip_path: tuple[_Floats, _Floats] | None = None,
        opacity: float = 1.0,
        name: str | None = None,
        raster: bool = False,
    ) -> None: ...
    def end_group(self) -> None: ...
    def to_pdf(
        self,
        *,
        dpi: float = 200.0,
        title: str | None = None,
        alt: str | None = None,
    ) -> bytes: ...
    def to_svg(
        self, *, dpi: float = 200.0, title: str | None = None, alt: str | None = None
    ) -> str: ...
    def to_tiff(
        self,
        *,
        dpi: float = 300.0,
        transparent: bool = False,
        title: str | None = None,
        alt: str | None = None,
    ) -> bytes: ...
    def to_png(
        self,
        *,
        dpi: float = 200.0,
        transparent: bool = False,
        title: str | None = None,
        alt: str | None = None,
    ) -> bytes: ...

def finite_range(values: _Floats, scale: str = "linear") -> tuple[float, float] | None: ...
def peak(xs: _Floats, ys: _Floats, lo: float, hi: float) -> float | None: ...
def bin_edges(bins: int | _Floats, lo: float, hi: float) -> list[float]: ...
def histogram(
    values: _Floats,
    bins: int | _Floats,
    range: tuple[float, float] | None = None,
    density: bool = False,
    weights: _Floats | None = None,
) -> tuple[list[float], list[float]]: ...
def swarm(at: _Floats, size: float, room: float) -> list[float]: ...
def auto_bins(values: _Floats, range: tuple[float, float] | None = None) -> int: ...
def hist2d(
    xs: _Floats,
    ys: _Floats,
    xbins: int | _Floats,
    ybins: int | _Floats,
    xlo: float,
    xhi: float,
    ylo: float,
    yhi: float,
) -> list[float]: ...
def gaussian_kde(samples: _Floats, grid: _Floats, bandwidth: float) -> list[float]: ...
def point_ranges(
    xs: _Floats, ys: _Floats, xscale: str = "linear", yscale: str = "linear"
) -> tuple[tuple[float, float], tuple[float, float]] | None: ...
def box_stats(
    values: _Floats, whis: float
) -> tuple[float, float, float, float, float, list[float]] | None: ...
def hexbin(
    xs: _Floats, ys: _Floats, gridsize: int, mincount: float
) -> tuple[list[tuple[float, float, float]], float, float]: ...
def add(a: _Floats, b: _Floats, k: float) -> bytes: ...
def polar(
    theta: _Floats, r: _Floats, turn: tuple[float, float], rmin: float, inside: float
) -> tuple[bytes, bytes]: ...
def grid_axes(xs: _Floats, ys: _Floats, w: int) -> tuple[bytes, bytes] | None: ...
def cell_span(centers: _Floats, width: int, scale: str) -> tuple[float, float] | None: ...
def contour_lines(
    values: _Floats, w: int, h: int, xs: _Floats, ys: _Floats, levels: _Floats
) -> list[tuple[bytes, bytes]]: ...
def map_colors(
    values: _Floats, lut: _Bytes, vmin: float, vmax: float, norm: str = "linear"
) -> bytes: ...
def color_index(t: float) -> int: ...
def colormap_table(name: str) -> bytes | None: ...
def colormap_from_stops(
    stops: Sequence[tuple[float, tuple[int, int, int]]], space: str
) -> bytes: ...
def palette(name: str) -> list[tuple[int, int, int]] | None: ...
def colormap_names(category: str | None = None) -> list[str]: ...
def palette_names() -> list[str]: ...
def box_reach(
    elev: float, azim: float, sides: tuple[float, float, float]
) -> tuple[float, float]: ...
def font_families() -> set[str]: ...
def visual_runs(text: str) -> list[tuple[int, int, bool]]: ...
def render_gif(
    scenes: Sequence[Scene], scale: float, delay_cs: int, loop_forever: bool = True
) -> bytes: ...
def render_apng(
    scenes: Sequence[Scene], dpi: float, delay_num: int, delay_den: int, loop_forever: bool = True
) -> bytes: ...
