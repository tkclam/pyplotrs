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
- `pcolormesh`, `contour` and `contourf` take 2D `x` and `y` that describe a
  curvilinear grid. They used only the first row and column before.
- `imshow(interpolation="nearest")` for maps of labels, whose averages are
  other labels. A `BoundaryNorm` does the same by itself.
- `hist2d(bins=...)` also takes bin edges.
- A `Norm` subclass with its own `__call__` is applied to every value.

**Changed**

- `contourf` draws shapes instead of a bitmap, so its bands end where the
  contour lines run, at any size. `upsample` is gone, `pcolormesh` and `hist2d`
  return a `Mesh` and `contourf` a `FilledContours`.
- `contour` colors its lines by level unless `colors` is given, and its colorbar
  shows those lines.
- Impossible norm limits (`vmin` above `vmax`, a zero on a log norm, a center
  outside the limits) are errors, as are limits that contradict the norm's own.
- So are contour coordinates that do not match the values, coordinates that
  are not in order, and integer RGB images beyond 0 to 255.

**Fixed**

- `hist` and `hist2d` put values that lie on a bin edge into the bin above it,
  as NumPy does. Rounded data often fell into the bin below.
- Images, meshes, `hist2d` and `contourf` are placed by their coordinates on
  uneven grids and on log and other scales, not stretched between their ends.
- `hexbin` draws its hexagons in their true size. They were several times too
  large and hid their neighbors.
- `TwoSlopeNorm` and `BoundaryNorm` are applied exactly. Values near a boundary
  could get the color of the next bin.
- Histograms with many bins no longer fade to white.
- `streamplot` follows the field on uneven and descending grids.
- `imshow` applies `alpha` to RGB images, and boolean ones are black and white.

**Changed**

- Limits that a scale cannot show (0 on a log axis) are an error, and so are
  `xticklabels` without matching `xticks`. New `xticks` drop the old labels.
- `None` makes ticks, tick labels and formatters automatic again.
- `xinverted` and `yinverted` also apply between given limits.
- Format strings write negative numbers with a minus sign, not a hyphen.
- A `Scale` subclass with its own `transform` is refused: the engine cannot draw
  with it.

**Fixed**

- Tick labels are exact, distinct, and have the same number of decimals; offsets
  are written in full. Twin axes and colorbars show their offset or multiplier.
- Log, symlog and logit axes label at least two ticks in every view, and minor
  ticks no longer merge into a bar.
- Date axes place ticks on round times from microseconds to centuries, say which
  day and year they show, and leave a gap for NaT.
- A limit on one side no longer turns the axis around when the data lie beyond it.
- `get_xticks()` and `get_xticklabels()` return the ticks that are drawn.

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
