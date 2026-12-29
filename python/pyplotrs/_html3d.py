"""Interactive HTML for figures with 3D axes: a canvas you can orbit (drag),
zoom (scroll) and pan (shift-drag), with nothing fetched at view time. Other
axes in the figure are embedded as still images."""

from __future__ import annotations

import base64
import html
import json
from importlib.resources import files
from typing import TYPE_CHECKING

from . import _core
from .axes3d import Axes3D
from .colors import to_hex
from .text import plain

if TYPE_CHECKING:
    from .figure import Figure


def _image(svg: bytes, name: str, size: tuple[float, float] | None = None) -> str:
    data = base64.b64encode(svg).decode()
    fixed = f' width="{size[0]:.0f}" height="{size[1]:.0f}"' if size else ""
    return f'<img class="{name}" alt=""{fixed} src="data:image/svg+xml;base64,{data}">'


def interactive_html(fig: Figure, title: str, alt: str) -> str:
    th = fig.theme
    payload = {"axes": [ax._payload() for ax in fig.axes if isinstance(ax, Axes3D)]}
    script = (
        "const FIG = " + json.dumps(payload, separators=(",", ":")).replace("</", "<\\/") + ";\n"
    )
    script += files("pyplotrs").joinpath("viewer3d.js").read_text(encoding="utf-8")
    font = base64.b64encode(_core.Scene(1, 1, list(th.font_family)).font_data()).decode()
    w, h = fig.size
    cw, ch = w / fig.ncols, h / fig.nrows
    cells = []
    for ax, (r, c, rs, cs) in fig._slots:
        if isinstance(ax, Axes3D):
            body = '<canvas class="pyplotrs3d"></canvas>'
            for name, size, svg in ax._colorbar_images(cw * cs, ch * rs, fig._last_of(ax)):
                body += _image(svg, name, size)
        else:
            body = _image(fig._alone(ax, (cw * cs, ch * rs)).to_bytes("svg"), "still")
        area = f"{r + 1} / {c + 1} / span {rs} / span {cs}"
        cells.append(f'<div class="figcell" style="grid-area:{area}">{body}</div>')
    bg = to_hex(th.figure_facecolor) if th.figure_facecolor else "#fff"
    ink = to_hex(th.text_color)
    suptitle = (
        f'<div class="suptitle">{html.escape(plain(fig._suptitle))}</div>\n'
        if fig._suptitle
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
@font-face{{font-family:'PyplotrsBody';font-display:block;src:url(data:font/ttf;base64,{font}) format('truetype')}}
html,body{{margin:0;height:100%}}
body{{display:flex;flex-direction:column;align-items:center;justify-content:center;background:{bg};color:{ink};font-family:'PyplotrsBody',sans-serif}}
.suptitle{{font-size:{th.suptitle_size}px;margin:10px 0 4px}}
.grid{{display:grid;grid-template-columns:repeat({fig.ncols},{cw:.1f}px);grid-template-rows:repeat({fig.nrows},{ch:.1f}px);gap:6px}}
.figcell{{position:relative;width:100%;height:100%;display:grid;grid-template:minmax(0,1fr) auto / minmax(0,1fr) auto}}
.figcell>*{{min-width:0;min-height:0}}
.figcell img{{display:block}}
.still{{width:100%;height:100%}}
.below{{grid-area:2 / 1}}
canvas.pyplotrs3d{{width:100%;height:100%;display:block;cursor:grab;touch-action:none}}
canvas.pyplotrs3d:active{{cursor:grabbing}}
.hint{{font-size:11px;opacity:.6;margin:6px 0 10px}}
</style>
</head>
<body>
{suptitle}<div class="grid" role="img" aria-label="{html.escape(alt)}">
{chr(10).join(cells)}
</div>
<div class="hint">drag to rotate &middot; scroll to zoom &middot; shift-drag to pan &middot; double-click to reset</div>
<script>
{script}
</script>
</body>
</html>
"""
