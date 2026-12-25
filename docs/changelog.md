# Changelog

## Unreleased

**Added**

- `ax.line(x, y, c=values)` colors a line along its length through a
  colormap; pass it to `fig.colorbar`.
- `ax.scalebar(x=..., y=...)` draws labeled scale bars in a corner or at a
  data point.
- `ax.bracket(x0, x1, text)` marks a comparison between groups; a p-value
  becomes stars, and brackets stack above the data automatically.
- `ax.set(xbreak=(lo, hi))` and `ybreak` draw a broken axis.
- `bar` and `barh` take a list of colors, one per bar.

**Changed**

- Dash patterns grow with the line above 1.2 pt, so thick dashed lines keep
  their gaps.
- SVG text names the real font with its weight and style, which Inkscape and
  Illustrator need to show it. Ids are different in every file, so several
  figures can be inlined in one web page.
- `linewidth=0` draws no line; a width that is negative or not finite is an error.

**Fixed**

- Lines keep every peak. Simplification dropped spikes, and could move a line
  by many points where it doubled back.
- Bars, histograms, bands, spans, stems and error bars that reach 0 on a log
  axis end at the edge of the plot. They were missing or had the wrong shape.
- `fill_between` and `stackplot` leave a gap at NaN.
- Values far outside the limits no longer hide a line or end the process.
- `axline` shows up however far the view is from its points.
- Dashed `c=` and 3D lines have gaps, and translucent `c=` lines no stripes.
- Bars given a color each are as large as bars given one.
- A `multiprocessing` pool works after its parent has saved a figure.
- Labels with control characters give valid SVG files, and math that nests too
  deeply is an error instead of a crash.

## 0.2.0

A rewrite for a smaller, clearer codebase. Output and speed are equal or
better; a few APIs changed.

**Changed**

- Plotting methods return the artist they create instead of the axes.
- Fonts live on the theme: `pp.set_theme(font_family=(...), math_fontset=...,
  unicode_minus=...)` replaces `set_font_family`, `set_mathtext_fontset` and
  `set_unicode_minus`.
- `Theme.with_` is now `Theme.replace`; `pp.set_theme` sets the default theme.
- `scatter(markersize=...)` is `scatter(size=...)`, a diameter in points.
- `legend(ncol=...)` is `legend(ncols=...)`; tick direction and length are
  theme settings.
- Figure grids: `fig.add_axes(row, col, rowspan, colspan)` replaces
  `add_gridspec` and `add_subplot`; `subplot_mosaic` also accepts `"AB;CD"`.
- Scales are `pp.scales.Log`, `Symlog`, ...; formatters are `pp.ticker.Percent`,
  `Eng`, `Scientific`, `Date`, or any format string or function.
- Norms are `pp.norms.Norm`, `LogNorm`, `TwoSlopeNorm`, `BoundaryNorm`.
- 3D: `plot` is `line`, `plot_wireframe` is `wireframe`, `quiver3d` is `quiver`.
- Python 3.11 or newer; one wheel per platform (abi3).

**Added**

- Plots align across rows and columns, and `width_ratios` sizes the plots.
- Narrow axes use fewer ticks instead of crowding or rotating labels.
- `title_loc="left"` for panel letters; partial limits such as `xlim=(0, None)`.
- `ax.line(y)` plots against 0, 1, 2, ...
- `fig.legend(loc="bottom")`, `hist(cumulative=True, histtype="step")`,
  `pie(autopct=...)`, polar `fill`.

**Removed**

- MathJax in HTML export (math is still rendered, as text and paths).
- Color-science helpers (`pyplotrs.color`), `semilogx`/`semilogy`/`loglog`
  (use `set(xscale="log")`), `broken_barh`, `spy`, `matshow`, `pcolor`,
  secondary axes, and 3D `contour3d`, `plot_trisurf`, `voxels`.

## 0.1.0

First release.
