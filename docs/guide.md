# Guide

The examples assume `import pyplotrs as pp`, an axes `ax` and data of your own.
For complete panels to copy, see the [recipes](recipes.md).

## Figures and axes

A **figure** is the page; an **axes** is one plot on it. Make both with
`subplots`:

```python
fig, ax = pp.subplots()  # one axes
fig, axs = pp.subplots(1, 3)  # a list of three
fig, grid = pp.subplots(2, 2, sharex=True)  # a list of rows
```

Sizes are in points (1/72 inch) by default; the 250 x 200 pt default is a
single journal column. Pass `units="in"`, `"cm"` or `"mm"` to use others:

```python
fig, axs = pp.subplots(1, 2, figsize=(183, 60), units="mm", width_ratios=[2, 1])
```

Plots line up across rows and columns automatically, leaving room for every
label. For uneven layouts, name the cells:

```python
fig, axd = pp.subplot_mosaic("""
    AAB
    CDB
""")
axd["A"].line(t, v)
```

Or place axes on a grid yourself with `fig = pp.figure(nrows=2, ncols=3)` and
`fig.add_axes(row, col, rowspan=1, colspan=2)`.

`sharex`/`sharey` take `True` (all axes), `"row"` or `"col"`, in `subplot_mosaic`
too. Shared axes are one axis: its limits, scale, direction, ticks and categories
can be set on any of them and hold for all, and it covers the data of all. Its
labels are shown once, at the edge of the grid; `fig.set(inner_labels=True)` shows
them on every axes.

## Plotting

Every plotting method returns the mark it adds. Pass it on (to `fig.colorbar`,
for example), or change it later by the names the method uses:

```python
line = ax.line(x, y)
line.color = "C3"  # any spelling of a color
line.linewidth = 2
line.remove()
```

| | |
|---|---|
| Lines and points | `line`, `scatter`, `step`, `stairs`, `stem`, `errorbar` |
| Bars and areas | `bar`, `barh`, `grouped_bar`, `hist`, `fill_between`, `fill_betweenx`, `stackplot` |
| Distributions | `boxplot`, `violinplot`, `swarmplot`, `hist2d`, `hexbin`, `pie` |
| Fields | `imshow`, `pcolormesh`, `contour`, `contourf`, `quiver`, `streamplot` |
| Events | `eventplot`, `hlines`, `vlines` |
| Guides | `axhline`, `axvline`, `axhspan`, `axvspan`, `axline` |
| Shapes | `rectangle`, `circle`, `ellipse`, `polygon`, `arrow` |
| Text | `text`, `annotate`; `coords="axes"` places text by fractions of the plot |
| Figure marks | `scalebar`, `bracket` |

Data can be lists, `array.array`, NumPy arrays, or columns from pandas, polars,
xarray or PyTorch. They are copied, so changing your data later does not change
the figure. Strings make a categorical axis and datetimes a date axis, and both
work wherever a position does: `ax.axvline(date)`, `ax.text("control", 3, "n = 5")`,
`xlim=(start, end)`. `boxplot`, `violinplot` and `swarmplot` also take a dict or a data frame,
and name the groups on the axis. Categories and groups stand at 0, 1, 2, ...

NaN and `None` leave a gap in a line or band, and so does a value the axis cannot
show, such as 0 on a log axis, in a line. Bars, bands and error bars that reach
such a value run to the edge of the plot.

Colors are names (`"steelblue"`, `"k"`), hex (`"#1f77b4"`), RGB tuples, levels of
gray (`"0.7"`), or palette entries `"C0"`, `"C1"`, ... from the theme, and
`("red", 0.5)` is a color with an opacity. A tuple of integers is 0-255
bytes, and any other tuple is 0-1 fractions: write red as `(1.0, 0.0, 0.0)` or
`(255, 0, 0)`. Line styles are `"solid"`, `"dashed"`, `"dotted"`, `"dashdot"` (or
`-`, `--`, `:`, `-.`), with dashes in proportion to the width; markers are
`o s ^ v < > D d p h * P X + x | _`.

Without `color=`, lines, markers and bands each go through the palette from its
start, so a line matches its band and its markers. Bars, boxes and other solid
areas take a color that nothing else has.

## Configuring an axes

All axes settings go through `set`, which returns the axes:

```python
ax.set(
    title="Response",
    xlabel="time (s)",
    ylabel=r"$\Delta F / F_0$",
    xlim=(0, 10),  # either end may be None
    yscale="log",  # linear, log, symlog, logit, date
    xticks=[0, 5, 10],
    xticklabels=["start", "mid", "end"],
    yformatter="{x:.0%}",  # a format string, a function, or pyplotrs.ticker.*
    margin=0,  # autoscale padding as a fraction of the span
    grid=True,
    aspect="equal",
)
```

`None` makes limits, ticks, tick labels or a formatter automatic again. Two
things are errors rather than guesses: limits the scale cannot show, such as 0
on a log axis, and `xticklabels` without one `xticks` each. On a categorical axis
`xticklabels` alone renames the categories, and `xticklabels=[]` hides the labels.

Tick labels are exact. When they share an offset or a power of ten, it is written
once at the end of the axis: a label times the multiplier, plus the offset, is
the value of the tick. Date axes write the day, the year and the time zone there.

Read values back with `get_xlim()`, `get_xticks()`, `get_xticklabels()`, and
so on; they report what will be drawn, including autoscaling and sharing.

`fill_between` shades the area between two curves, or a part of it, and the bins of a
histogram may be a number, their edges, or `"auto"`:

```python
ax.fill_between(x, y, 2, where=y > 2, label="above threshold")
ax.hist(control, bins="auto", density=True)
```

Bars may have error bars, and stand in groups with one bar for each series:

```python
ax.bar(names, h, yerr=[0.2, 0.1, 0.3])
ax.grouped_bar(names, {"control": [3, 4, 2], "drug": [2, 3, 5]}, yerr=0.3)
ax.legend()
```

To leave out an empty stretch of an axis, break it. The rest is drawn as
separate pieces, sized by their data span, with break marks on the spines:

```python
ax.bar(["walk", "groom", "rest"], [412, 23, 31])
ax.set(ybreak=(40, 390))  # a list of pairs makes several breaks
```

A secondary axis shows the same axis in another unit, given a factor or the function
that converts one into the other:

```python
ax.set(xlabel="frame", ylabel="temperature (°C)")
ax.secondary_xaxis(1 / 30, label="time (s)")
ax.secondary_yaxis(lambda c: c + 273.15, label="temperature (K)")
```

For other data on the same plot, use `ax.twinx()` or `ax.twiny()`.

Other axes features: `ax.legend(loc="best", ncols=2)`, or beside its plot with
`ax.legend("outside right")`,
`ax.inset_axes((x, y, w, h))`, and `ax.set(frame=False)`. With `zoom=True` an inset
is joined to the part of the plot that it shows.
For panel letters, use `ax.set(letter="a")`: they line up with those of the other
panels.

## Colormaps and colorbars

```python
im = ax.imshow(z, cmap="magma", norm="log")
fig.colorbar(im, label="intensity")
```

Its ends are pointed where there are values beyond its limits. Plots that share
their limits can share a colorbar as well:

```python
left = axs[0][0].imshow(z)
right = axs[0][1].imshow(2 * z, norm=left.norm)
fig.colorbar(left, ax=axs[0], label="intensity")
```

`scatter` and `line` take `c=values` to color points, or a line along its
length, by value (a walking path colored by time, say):

```python
path = ax.line(x, y, c=t, cmap="viridis")
fig.colorbar(path, label="time (s)")
```

The `size` and `color` of `scatter` may also be lists, with one for each marker.

There are about 125 colormaps (`pp.colormaps.names()`) and 25 palettes
(`pp.colormaps.palette("tab10")`); add `_r` to reverse one, or build your own
with `pp.Colormap.from_colors(["navy", "white", "firebrick"])`. Norms are in
`pp.norms`: `LogNorm`, `TwoSlopeNorm` (diverging around a center) and
`BoundaryNorm` (discrete bins). For one of your own, subclass `pp.norms.Norm`
and define `__call__(self, v)`, the position of `v` from 0 to 1.

Where an image has more pixels than the output, each output pixel shows the
mean of the values it covers. For labels and segmentation masks, whose means
are other labels, use a `BoundaryNorm` or `interpolation="nearest"`:

```python
ax.imshow(labels, norm=pp.norms.BoundaryNorm(range(n + 1)))
```

`pcolormesh`, `contour` and `contourf` take the grid as `(Z)` or `(x, y, Z)`.
Contours take a `norm`, or `vmin` and `vmax`, to color each level by its value:
`contourf(Z, cmap="RdBu_r", vmin=-1, vmax=1)` puts white at 0, and
`contour(Z, labels=True)` writes the levels into the lines.
`x` and `y` may be unevenly spaced, or 2D for a curvilinear grid. For
`pcolormesh` they are the centers of the cells or their edges, one more.

On an image, `ax.text(x, y, "soma", color="k", halo="w")` sets the letters off from what
is behind them.

## Scale bars and significance brackets

Scale bars stand in for axes on traces and images:

```python
ax.line(t, v)
ax.scalebar(x=0.2, y=5, xlabel="200 ms", ylabel="5 mV")  # loc="lower right"
ax.set(frame=False)
```

A bracket marks a comparison between two groups. Give it text, or a p-value
to show as stars (`*` < 0.05, `**` < 0.01, `***` < 0.001, `****` < 0.0001,
otherwise `n.s.`). Brackets sit just above the data between their ends, and
stack when they overlap, so add them after the data:

```python
ax.boxplot({"control": control, "drug A": drug_a, "drug B": drug_b})
ax.bracket("control", "drug A", 0.003)
ax.bracket("control", "drug B", "n.s.")
```

## Text and math

Any label can contain `$...$` TeX math, and any label can be rich text:

```python
ax.set(title=pp.rich("Growth ", pp.bold("+42%", color="C3"), " over ", pp.italic("6 months")))
```

A line break in a label (`"\n"`) starts a new line, and titles and axis labels that
are too long for the plot wrap by themselves. Math covers what papers need, from
`\frac` and `\sqrt` to `\overset`, `\underbrace` and matrices. A dollar sign
without a partner is a dollar sign. Arabic and Hebrew are set right to left.

Unknown TeX commands and characters no font can draw give a
`pp.MathTextWarning`.

## Themes

A theme holds every style default: fonts, sizes, colors, spines, ticks, grid,
line widths, marker sizes, the colormap, the page size and the resolution. Pass
one per figure, or set the default:

```python
fig, ax = pp.subplots(theme="dark")
pp.set_theme(font_family=("Helvetica", "Arial"), tick_direction="in")

with pp.theme_context("dark"):  # only for the figures made here
    fig, ax = pp.subplots()
mine = pp.themes.default.replace(grid=True, title_weight="bold")
```

`line_width` and `marker_size` scale every mark: those that are usually thinner
than a line, such as error bars and contours, keep their proportion.

Built in: `default`, `dark` and `grayscale`. Fonts are looked up on your
system in the order given; the bundled Liberation Sans (metric-compatible with
Arial) is the fallback, and the chosen font is embedded in every saved file. You are warned
when none of yours is installed; `theme.resolved_font` tells which one is used.

## Saving

`fig.save(path)` picks the format from the extension:

| | |
|---|---|
| `.pdf` | vector; real embedded text |
| `.svg` | vector; real text and embedded fonts; parts are named for editing |
| `.png` | raster at `dpi` (default 200) |
| `.tiff` | the same for journals that ask for it, compressed without loss |
| `.html` | self-contained page; interactive for 3D figures |

`title=` and `alt=` describe the figure to screen readers in every format. With
`alt=`, a PDF is also tagged, as publishers ask of accessible files;
`tagged=True` does that with a description made from the labels.

`dpi` also sets the resolution of images inside vector files, and
`transparent=True` drops the background. `fig.to_bytes("png")` returns the
data instead of writing a file, and `fig.save(buffer, format="png")` writes to an
open file or a buffer. In a notebook a figure displays itself;
[in a script](recipes.md#look-at-a-figure-without-a-notebook), save it and open
the file.

## Large data

A scatter plot of very many points makes a large PDF or SVG file that opens slowly.
Hold just that mark as pixels, and all else stays sharp:

```python
ax.scatter(x, y, size=2).rasterized = True
fig.save("many.pdf", dpi=300)  # the resolution of the pixels
```

Lines with millions of points save quickly in every format, because points that
would not change the drawing are left out (`simplify=False` keeps them all). A
scatter plot has to keep every marker, so above roughly 100,000 points a PDF or
SVG becomes large and slow to open: save a PNG, or show the density with
`hist2d` or `hexbin`.

Rendering does not hold Python's global lock, so a thread pool
[saves many figures at once](recipes.md#save-many-figures-at-once).

## Polar, 3D and animation

```python
fig, ax = pp.subplots(projection="polar")
ax.line(theta, r)  # also scatter, fill, bar and text
ax.hist(headings, bins=24)  # a rose of directions, in radians
ax.set(theta_zero="N", thetagrids=[0, 90, 180, 270], thetalabels=["front", "left", "back", "right"])

fig, ax = pp.subplots(projection="3d")
ax.surface(X, Y, Z)  # also scatter, line, wireframe, bar3d, quiver
ax.set(elev=25, azim=-60)
fig.save("surface.html")  # drag to rotate in the browser
```

For positions in space, `aspect="equal"` draws a millimeter equally long along all
three axes. `c=` colors points, or a path along its length:

```python
fig, ax = pp.subplots(projection="3d")
path = ax.line(x, y, v, c=t)
fig.colorbar(path, label="time (s)")
ax.set(aspect="equal")
```

An animation is a function that returns the figure for a frame:

```python
def frame(i):
    fig, ax = pp.subplots()
    ax.line(x, np.sin(x + i / 10))
    ax.set(ylim=(-1.1, 1.1))
    return fig


pp.animate(frame, frames=60, fps=24).save("movie.gif")  # or .png, an animated PNG
```

## Coming from matplotlib

The names are mostly the same; [Coming from
matplotlib](migrating-from-matplotlib.md) has a full translation table. The main
differences:

- `plot` is `line` (lines) and `scatter` (markers).
- `set_xlabel(...)`, `set_xlim(...)` and friends are one call: `ax.set(xlabel=..., xlim=...)`.
- `savefig` is `save`; there is no `pyplot` state, so call methods on your
  figure and axes.
- `figsize` is in points; pass `units="in"` for inches (or `"mm"`, `"cm"`).
- Marker `size` is a diameter in points, not an area.
- A matplotlib name that doesn't exist here (`ax.plot`, `plt.show`, `lw=2`) tells you what to
  use instead.
