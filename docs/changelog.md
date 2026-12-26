# Changelog

Below 1.0 the API may change in a minor release. Every such change is listed here
with its replacement.

## 0.2.0 (not released yet)

A rewrite for a smaller, clearer codebase. Output and speed are equal or better,
and a number of names changed; [Moving from 0.1](#moving-from-01) lists them.

**Added**

- `ax.line(x, y, c=values)` colors a line along its length through a
  colormap; pass it to `fig.colorbar`.
- `scatter` takes a `size` or a `color` for each marker, on 2D and 3D axes.
- `scatter(x, y, z, c=values)` and `line(x, y, z, c=values)` color 3D points, or a
  3D path along its length, and `ax.set(aspect="equal")` draws 3D space to scale.
- `ax.legend("outside right")` and `"outside bottom"` give a legend room beside its plot.
- Colors may be written as `"0.7"`, `"tab:blue"` and `("red", 0.5)`, and there are the
  markers `< > d p h * P X`.
- `fig.save` writes TIFF files, and to open files and buffers with `format=`.
- `mark.rasterized = True` holds a mark as pixels in PDF and SVG files, which keeps those
  with very many points small.
- `text(..., halo="w")` and `annotate` set the letters off from an image.
- `with pp.theme_context("dark"):` sets the theme for a few figures.
- `ax.swarmplot(groups)` draws every value as a point, beside the ones it would cover.
- `contour(..., labels=True)` writes the levels into the lines.
- `ax.inset_axes(bounds, zoom=True)` shows which part of the plot an inset magnifies.
- `fig.colorbar(im, ax=axs)` puts one colorbar beside several plots, and its ends are
  pointed where there are values beyond its limits (`extend=...`).
- `fill_between(where=...)` shades only some of the points, up to where the curves cross.
- `hist(weights=...)`, and `hist(bins="auto")` for the number of bins that suits the data.
- `bar(yerr=...)` and `barh(xerr=...)` draw error bars, in a color that shows on the bar
  and beside it.
- `ax.grouped_bar(x, {"control": [...], "drug": [...]})` draws bars side by side.
- Polar axes have `bar`, `hist` for a rose of directions, `text`, `c=values` for `line`
  and `scatter`, colorbars, and `ax.set(thetalabels=...)`.
- `ax.secondary_xaxis(convert)` and `secondary_yaxis` take one function, or a
  factor, and find the round values to show and their places from it, also for
  conversions such as a wavelength to an energy.
- `ax.scalebar(x=..., y=...)` draws labeled scale bars in a corner or at a
  data point.
- `ax.bracket(x0, x1, text)` marks a comparison between groups; a p-value
  becomes stars, and brackets stack above the data automatically.
- `ax.set(xbreak=(lo, hi))` and `ybreak` draw a broken axis.
- `ax.set(letter="a")` for panel letters, which line up across a row, and
  `title_loc`.
- `bar` and `barh` take a list of colors, one per bar, and a `hatch`.
- `boxplot` and `violinplot` take a dict or a data frame and name the groups.
- `pcolormesh`, `contour` and `contourf` take 2D `x` and `y` that describe a
  curvilinear grid, and `hist2d(bins=...)` takes bin edges.
- `imshow(interpolation="nearest")` for maps of labels, whose averages are
  other labels. A `BoundaryNorm` does the same by itself.
- Several colorbars per axes, and colorbars for 3D marks.
- Partial limits such as `xlim=(0, None)`, `ax.line(y)` to plot against
  0, 1, 2, ..., and dates and categories wherever a position is expected.
- `fig.legend(loc="bottom")`, `hist(cumulative=True, histtype="step")`,
  `pie(autopct=...)`, polar `fill`, `fig.to_bytes(format)`, `mark.remove()`, and
  `ax.text(..., coords="axes")`.
- Line breaks in every kind of label, right-to-left text, and more TeX math, such as
  `\overset`, `\underbrace` and `\dfrac`.
- `title=` and `alt=` describe a figure to screen readers in every format, and
  the parts of an SVG have names such as `axes_line_control` in an editor.
- Themes also set the colormap, the page size and the resolution, and
  `theme.resolved_font` tells which font is used.
- Documentation: [recipes](recipes.md) for paper panels, a page for [matplotlib
  users](migrating-from-matplotlib.md), and every argument explained.

**Changed**

- Plotting methods return the mark they create, not the axes, so calls no
  longer chain. The mark goes to `fig.colorbar`, and its attributes can be changed.
- Unknown options and attributes, and values that make no sense, are errors that
  say what to use instead. That includes limits a scale cannot show, such as 0 on
  a log axis, and `xticklabels` without matching `xticks`.
- Lines, markers and bands each go through the palette from its start, so a line
  matches its band. Yellow is the last color of the palette.
- `contour` colors its lines by level unless `color` is given, and its colorbar
  shows those lines and labels them. `contourf` draws shapes rather than a bitmap.
  Both take `norm`, `vmin` and `vmax`, and `norm="log"` spreads levels by decades.
- Plots align across rows and columns, and `width_ratios` sizes the plots rather
  than the cells around them. Axes that share an axis show its labels once, at the
  edge of the grid; `fig.set(inner_labels=True)` shows them on every axes.
- PNG files have an alpha channel only where a pixel needs one, as with
  `transparent=True`, and are up to half as large.
- Arrows of a 3D `quiver` have a head, drawn as a cone, instead of ending in a dot.
- Limits of 3D axes may leave an end automatic, as in `zlim=(0, None)`, and
  settings of polar and 3D axes are checked like those of 2D axes.
- A mark that is given one `color` loses the colorbar of its former values.
- Shared axes are one axis, as in matplotlib: limits, a scale, ticks, their names or
  a direction set on one of them hold for all, categories are one list, and empty
  axes have no say. `xticklabels=[]` hides the labels of one axes alone.
- An axis with categories also shows data beyond the last one. A mark that runs past
  an image has a margin there, whichever was drawn first.
- Dates and categories on the same axis are an error, as one would hide the other.
- Long titles and labels wrap, and `legend(loc="best")` looks for the spot that
  hides the least of what is drawn.
- Narrow axes use fewer ticks instead of crowding or rotating labels. An offset or
  multiplier is written once, in full, at the end of the axis, and date axes write
  the day and year there.
- Unnamed boxes and violins stand at 0, 1, 2, ..., as named ones and bars do.
- `None` makes limits, ticks, tick labels and formatters automatic again.
- Dash patterns grow with lines wider than 1.2 pt, and `linewidth=0` draws no line.
- SVG files embed only the characters they use, and name the real font for editors
  such as Inkscape and Illustrator.
- Fonts, tick marks and the minus sign are part of the [theme](guide.md#themes).
- Python 3.11 or newer, with one wheel per platform for all versions. There are
  no more wheels for 32-bit ARM, s390x and ppc64le; those build from source.

**Drawn as the data say**

A review of every mark, scale and norm, with a test for each of these:

- Lines keep every peak, however many points they have, and leave a gap at NaN, as
  do bands. Values far outside the limits do no harm.
- Bars, histograms, bands and error bars that reach 0 on a log axis end at the edge
  of the plot.
- `hist` and `hist2d` put values that lie on a bin edge into the bin above it, as
  NumPy does.
- Images, meshes, `hist2d` and `contourf` are placed by their coordinates, also on
  uneven grids and on log and other scales. Hexagons have their true size.
- Norms are applied exactly to every value, also those you define yourself, and
  impossible limits are errors.
- Tick labels are exact and distinct, also on log, date and broken axes, and
  `get_xticks()` returns the ticks that are drawn.

**Removed**

- MathJax in HTML files; math is drawn as text and paths there too.
- Color science (`pyplotrs.color`), and `resolved_font_name` and
  `resolved_font_variants`.
- The 3D marks `contour3d`, `plot_trisurf` and `voxels`.
- `upsample` of `contourf`, `weight`, `style` and `rotation` of `annotate`, `closed` and `fill` of shapes (`color="none"` leaves
  them empty), and `label` of `hexbin`, `hist2d`, `imshow` and `pcolormesh`.
- `xmin`/`xmax` of `axhspan` and `ymin`/`ymax` of `axvspan`, `baseline` of
  `stackplot`, `maxlength` of `streamplot`, and `get_aspect`, `get_view`,
  `get_rticks`, `get_thetagrids` and `get_theta_direction`.

### Moving from 0.1

!!! warning "One name changed its meaning"
    `size=` in `scatter` was an **area** in square points and is now a **diameter**
    in points, on every kind of axes. `size=36` becomes `size=6`.

Everything in the right column runs as written, given a figure `fig`, an axes `ax`
(`axp` polar, `ax3` 3D) and your data.

**Figures**

| 0.1 | 0.2 |
|---|---|
| `fig.add_gridspec(2, 3)` and `fig.add_subplot(gs[0, :2])` | `pp.figure(nrows=2, ncols=3).add_axes(0, 0, colspan=2)` |
| `fig.legend(ncol=2)`, `ax.legend(ncol=2)` | `fig.legend(ncols=2)`, `ax.legend(ncols=2)` |
| `ax.line(x, y).scatter(x, y)` | `ax.line(x, y)` and `ax.scatter(x, y)` |
| `fig.colorbar(im, format="{x:.1f}")` | `fig.colorbar(im, formatter="{x:.1f}")` |
| `pp.animate(f, 10).save("m.gif", fps=30)` | `pp.animate(f, 10, fps=30).save("m.gif")` |

**Marks**

| 0.1 | 0.2 |
|---|---|
| `ax.scatter(x, y, markersize=6)` or `size=36` | `ax.scatter(x, y, size=6)` |
| `ax.semilogx(x, y)` | `ax.line(x, y)` and `ax.set(xscale="log")` |
| `ax.semilogy(x, y)` | `ax.line(x, y)` and `ax.set(yscale="log")` |
| `ax.loglog(x, y)` | `ax.line(x, y)` and `ax.set(xscale="log", yscale="log")` |
| `ax.fill(x, y)` | `ax.polygon(list(zip(x, y)))` |
| `ax.broken_barh([(1, 2), (5, 1)], (0, 1))` | `ax.barh([0.5, 0.5], [2, 1], left=[1, 5], height=1)` |
| `ax.boxplot([a, b], widths=0.3)`, and `violinplot` | `ax.boxplot([a, b], width=0.3)` |
| `ax.contour(z, colors="k")`, and `pie`, `stackplot` | `ax.contour(z, color="k")` |
| `ax.eventplot(t, lineoffsets=2, linelengths=1)` | `ax.eventplot(t, lineoffset=2, linelength=1)` |
| `ax.rectangle((0, 0), 1, 2, facecolor="r", linewidth=1)`, and other shapes | `ax.rectangle((0, 0), 1, 2, color="r", edgewidth=1)` |
| `ax.stairs(h, baseline=1)` | `ax.stairs(h, bottom=1)` |
| `ax.matshow(z)`, `ax.spy(z)` | `ax.imshow(z)`, `ax.imshow(z != 0, cmap="Greys")` |
| `ax.pcolor(x, x, z)` | `ax.pcolormesh(x, x, z)` |

**Axes, scales and tick labels**

| 0.1 | 0.2 |
|---|---|
| `ax.set(minor=4)` | `ax.set(xminor=4, yminor=4)` |
| `ax.set(tick_direction="in", tick_length=4)` | `pp.set_theme(tick_direction="in", tick_length=4)` |
| `ax.set(yscale=pp.scales.SymlogScale(0.1))` | `ax.set(yscale=pp.scales.Symlog(linthresh=0.1))` |
| `LogScale`, `LogitScale`, `DateScale`, `CategoricalScale` | `pp.scales.Log`, `pp.scales.Logit`, `pp.scales.Date`, `pp.scales.Categorical` |
| `pp.ticker.PercentFormatter(1)` | `pp.ticker.Percent()` |
| `pp.ticker.EngFormatter("Hz")` | `pp.ticker.Eng("Hz")` |
| `pp.ticker.DateFormatter("%b")` | `pp.ticker.Date("%b")` |
| `pp.ticker.ScalarFormatter(scientific=True)` | `pp.ticker.Scientific()` |
| `pp.ticker.StrMethodFormatter("{x:.1f}")` | `ax.set(xformatter="{x:.1f}")` |
| `pp.ticker.FuncFormatter(f)` | `ax.set(xformatter=str)`, any function |
| `pp.ticker.FixedFormatter(["a", "b"])` | `ax.set(xticks=[1, 2], xticklabels=["a", "b"])` |

**Colors, norms and themes**

| 0.1 | 0.2 |
|---|---|
| `pp.get_cmap("magma")` | `pp.colormaps.get("magma")` |
| `pp.colormaps.available()` | `pp.colormaps.names()` |
| `pp.palettes.get("tab10")`, `pp.palettes.available()` | `pp.colormaps.palette("tab10")`, `pp.colormaps.palette_names()` |
| `pp.Colormap("mine", [(0, "navy"), (1, "white")])` | `pp.Colormap.from_colors(["navy", "white"], "mine")` |
| `pp.norms.Normalize(0, 1)` | `pp.norms.Norm(0, 1)` |
| `theme.with_(grid=True)` | `pp.themes.default.replace(grid=True)` |
| `pp.set_font_family("Arial")` | `pp.set_theme(font_family="Arial")` |
| `pp.set_mathtext_fontset("stix")` | `pp.set_theme(math_fontset="stix")` |
| `pp.set_unicode_minus(False)` | `pp.set_theme(unicode_minus=False)` |

**Polar and 3D axes**

| 0.1 | 0.2 |
|---|---|
| `ax.plot(theta, r)` | `axp.line(theta, r)` |
| `ax.set(theta_zero_location="N", rlabel_position=30)` | `axp.set(theta_zero="N", rlabel_angle=30)` |
| `ax.plot(x, y, v)` | `ax3.line(x, y, v)` |
| `ax.plot_wireframe(X, Y, Z)` | `ax3.wireframe(X, Y, Z)` |
| `ax.plot_surface(X=X, Y=Y, Z=Z)` | `ax3.surface(x=X, y=Y, z=Z)` |
| `ax.quiver3d(x, y, v, x, y, v, length=2)` | `ax3.quiver(x, y, v, x, y, v, scale=2)` |

## 0.1.0

2026-08-20. First release.
