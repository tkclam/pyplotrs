"""MkDocs hooks: tidy the docstrings, and keep the 0.1 addresses working.

The 0.1.0 README on PyPI links to pages of its time. Each becomes a small page
that sends the reader on to where its content is now.
"""

import html
from pathlib import Path

REPOSITORY = "https://github.com/tkclam/pyplotrs/blob/main/"

#: Old address: the page, and heading, that covers it now.
REDIRECTS = {
    "installation": "index.md#install",
    "quickstart": "guide.md#figures-and-axes",
    "tutorial": "recipes.md",
    "notebooks": "guide.md",
    "notebooks/01_quickstart": "guide.md#figures-and-axes",
    "notebooks/02_from_matplotlib": "migrating-from-matplotlib.md",
    "notebooks/03_plot_types": "guide.md#plotting",
    "notebooks/04_layout_and_composition": "guide.md#figures-and-axes",
    "notebooks/05_styling_and_color": "guide.md#themes",
    "notebooks/06_text_and_math": "guide.md#text-and-math",
    "notebooks/07_animation": "guide.md#polar-3d-and-animation",
    "notebooks/08_output_and_performance": "guide.md#saving",
    "guide/figure-and-axes": "guide.md#figures-and-axes",
    "guide/layout": "guide.md#figures-and-axes",
    "guide/plot-types": "guide.md#plotting",
    "guide/scales-and-ticks": "guide.md#configuring-an-axes",
    "guide/styling-and-themes": "guide.md#themes",
    "guide/colormaps-and-images": "guide.md#colormaps-and-colorbars",
    "guide/math-and-annotations": "guide.md#text-and-math",
    "guide/polar": "guide.md#polar-3d-and-animation",
    "guide/3d": "guide.md#polar-3d-and-animation",
    "guide/animation": "guide.md#polar-3d-and-animation",
    "guide/saving": "guide.md#saving",
    "guide/performance": "guide.md#large-data",
    "api/figure": "api.md#figures",
    "api/norms": "api.md#norms",
    "api/scales": "api.md#scales",
    "api/ticker": "api.md#tick-labels",
    "api/colormaps": "api.md#colors-and-colormaps",
    "api/palettes": "api.md#colors-and-colormaps",
    "api/color": "api.md#colors-and-colormaps",
    "api/text": "api.md#text",
    "api/themes": "api.md#themes",
    "api/animation": "api.md#animation",
    "about/changelog": "changelog.md",
    "about/contributing": REPOSITORY + "CONTRIBUTING.md",
    "about/security": REPOSITORY + "SECURITY.md",
    "about/license": REPOSITORY + "THIRD-PARTY-NOTICES.md",
}

PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<title>Moved</title>
<link rel="canonical" href="{url}">
<meta http-equiv="refresh" content="0; url={url}">
<p>This page has moved to <a href="{url}">{url}</a>.</p>
</html>
"""


def on_page_content(content, **_):
    """Docstrings announce code with ``::``, which Markdown shows as it is."""
    return content.replace("::</p>", ":</p>")


def on_post_build(config, **_):
    for old, new in REDIRECTS.items():
        if not new.startswith("https://"):
            page, _, heading = new.partition(".md")
            new = "../" * (old.count("/") + 1) + ("" if page == "index" else page + "/") + heading
        target = Path(config["site_dir"], old, "index.html")
        if target.exists():
            raise ValueError(f"{old} is a page again; remove its redirect")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(PAGE.format(url=html.escape(new)), encoding="utf-8")
