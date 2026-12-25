# Changelog

Below 1.0 the API may change in a minor release. Every such change is listed here
with its replacement.

## 0.2.0 (not released yet)

A rewrite for a smaller, clearer codebase. Output and speed are equal or better,
and a number of names changed; [Moving from 0.1](#moving-from-01) lists them.

**Added**

- `ax.line(x, y, c=values)` colors a line along its length through a
  colormap; pass it to `fig.colorbar`.
- `ax.scalebar(x=..., y=...)` draws labeled scale bars in a corner or at a
  data point.
- `ax.bracket(x0, x1, text)` marks a comparison between groups; a p-value
  becomes stars, and brackets stack above the data automatically.
- `ax.set(xbreak=(lo, hi))` and `ybreak` draw a broken axis.
- `bar` and `barh` take a list of colors, one per bar, and a `hatch`.
- `boxplot` and `violinplot` take a dict or a data frame and name the groups.
- `title_loc="left"` for panel letters, partial limits such as `xlim=(0, None)`,
  and `ax.line(y)` to plot against 0, 1, 2, ...
- `fig.legend(loc="bottom")`, `hist(cumulative=True, histtype="step")`,
  `pie(autopct=...)`, polar `fill`, `fig.to_bytes(format)`, and
  `ax.text(..., coords="axes")`.
- Documentation: [recipes](recipes.md) for paper panels, a page for [matplotlib
  users](migrating-from-matplotlib.md), and every argument explained.

**Changed**

- Plotting methods return the artist they create, not the axes, so calls no
  longer chain. The artist goes to `fig.colorbar`.
- Plots align across rows and columns, and `width_ratios` sizes the plots rather
  than the cells around them.
- Narrow axes use fewer ticks instead of crowding or rotating labels.
- Fonts, tick marks and the minus sign are part of the [theme](guide.md#themes).
- Python 3.11 or newer, with one wheel per platform for all versions. There are
  no more wheels for 32-bit ARM, s390x and ppc64le; those build from source.

**Removed**

- MathJax in HTML files; math is drawn as text and paths there too.
- Color science (`pyplotrs.color`), and `resolved_font_name` and
  `resolved_font_variants`.
- Secondary axes, and the 3D marks `contour3d`, `plot_trisurf` and `voxels`.
- `alpha` on `boxplot`, `contour`, `errorbar`, `eventplot`, `hlines`, `quiver`,
  `stem`, `streamplot` and `vlines` (give a color with an opacity instead, such as
  `(0, 0, 0, 128)`), and on `hexbin` and `hist2d`.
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
| `ax.eventplot(t, color="k")` | `ax.eventplot(t, colors="k")` |
| `ax.matshow(z)`, `ax.spy(z)` | `ax.imshow(z)`, `ax.imshow(z != 0, cmap="Greys")` |
| `ax.pcolor(x, x, z)` | `ax.pcolormesh(x, x, z)` |
| `ax.text(1, 2, "a", fontsize=8)` | `ax.text(1, 2, "a", size=8)` |
| `ax.annotate("a", (1, 2), xytext=(2, 3), fontsize=8)` | `ax.annotate("a", (1, 2), (2, 3), size=8)` |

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
| `ax.quiver3d(x, y, v, x, y, v)` | `ax3.quiver(x, y, v, x, y, v)` |

## 0.1.0

2026-08-20. First release.
