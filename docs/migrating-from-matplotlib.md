# Coming from matplotlib

Most names are the same: `subplots`, `scatter`, `errorbar`, `imshow`, `twinx`,
`colorbar` and `subplot_mosaic` do what you expect. This page lists what
differs. Calling one of matplotlib's common names that does not exist here raises
an error that says what to use instead.

## What differs

### Every figure is an object

There is no current figure and no `plt.plot`. You hold the figure and its axes,
and call methods on them:

```python title="matplotlib"
import matplotlib.pyplot as plt

plt.figure(figsize=(3.5, 2.8))
plt.plot(x, y, "--", label="fit")
plt.xlabel("time (s)")
plt.xlim(0, 10)
plt.legend()
plt.savefig("fit.pdf")
```

```python title="pyplotrs"
import pyplotrs as pp

fig, ax = pp.subplots(figsize=(3.5, 2.8), units="in")
ax.line(x, y, linestyle="--", label="fit")
ax.set(xlabel="time (s)", xlim=(0, 10))
ax.legend()
fig.save("fit.pdf")
```

### One `set` for all axes settings

Labels, limits, scales, ticks, grid and aspect are arguments of one call,
`ax.set(...)`. Read them back with `get_xlim()`, `get_xticks()` and so on, which
report what will be drawn.

### `line` for lines, `scatter` for markers

`ax.line` also draws markers on its points (`marker="o"`), but there are no format
strings such as `"r--o"`: write `color="r", linestyle="--", marker="o"`.

### Sizes are in points

- `figsize` is in points (72 to the inch) unless you pass `units="in"`, `"mm"` or
  `"cm"`. The default, 250 x 200 points, is one journal column.
- A marker's `size` is its **diameter** in points, not an area: matplotlib's
  `s=36` is `size=6`.
- `linewidth` is always a stroke in points, and `width` an extent in data units.
  The short forms `lw`, `ls` and `ms` do not exist.

### Colors follow the theme

`"C0"`, `"C1"`, ... are the colors of the figure's theme, not of `tab10`. Named
colors, hex strings, `"0.7"`, `"tab:blue"`, `("red", 0.5)` and tuples of 0-1
fractions work as they do in matplotlib; a
tuple of integers is 0-255 bytes, so write red as `(1.0, 0.0, 0.0)`.

To keep matplotlib's colors:

```python
pp.set_theme(palette=pp.colormaps.palette("tab10"))
```

### Themes instead of `rcParams`

A [`Theme`][pyplotrs.Theme] holds every default. Pass one per figure, or change
the default for the session:

```python
mine = pp.themes.default.replace(grid=True, tick_direction="in")
fig, ax = pp.subplots(theme=mine)
pp.set_theme(font_family=("Helvetica", "Arial"), axis_label_size=8)
```

### Layout needs no call

Room for titles, tick labels, colorbars and legends is measured before anything
is drawn, so there is no `tight_layout` or `constrained_layout`, and plots in a
grid line up.

## Translation table

Every entry on the right runs as written, given an `ax`, or a 3D `ax3`, and your data.

### Figures

| matplotlib | pyplotrs |
|---|---|
| `plt.subplots(2, 2, sharex=True)` | `pp.subplots(2, 2, sharex=True)` |
| `plt.subplots(figsize=(4, 3))` | `pp.subplots(figsize=(4, 3), units="in")` |
| `plt.subplots(subplot_kw={"projection": "polar"})` | `pp.subplots(projection="polar")` |
| `axs[0, 1]` | `axs[0][1]` |
| `plt.subplot_mosaic("AB;CD")` | `pp.subplot_mosaic("AB;CD")` |
| `fig.add_gridspec(2, 3)` and `fig.add_subplot(gs[0, :2])` | `pp.figure(nrows=2, ncols=3).add_axes(0, 0, colspan=2)` |
| `fig.suptitle("Title")` | `fig.suptitle("Title")` |
| `fig.colorbar(im, ax=ax, label="mV")` | `fig.colorbar(im, label="mV")` |
| `fig.colorbar(im, ax=axs, extend="max")` | `fig.colorbar(im, ax=axs, extend="max")`; by default the ends show by themselves whether there are values beyond |
| `ax.legend(bbox_to_anchor=(1.05, 1), loc="upper left")` | `ax.legend("outside right")` |
| `fig.savefig("f.png", dpi=300)` | `fig.save("f.png", dpi=300)` |
| `fig.savefig(buffer, format="pdf")` | `fig.save(buffer, format="pdf")` |
| `ax.scatter(x, y, rasterized=True)` | `ax.scatter(x, y).rasterized = True` |
| `ax.text(1, 2, "a", path_effects=[withStroke(...)])` | `ax.text(1, 2, "a", halo="w")` |
| `fig.tight_layout()` | not needed |
| `plt.show()` | not needed in a notebook; elsewhere, save and open the file |

### Marks

| matplotlib | pyplotrs |
|---|---|
| `ax.plot(x, y)` | `ax.line(x, y)` |
| `ax.plot(x, y, "o", ms=4)` | `ax.scatter(x, y, size=4)` |
| `ax.plot(x, y, "r--", lw=2)` | `ax.line(x, y, color="r", linestyle="--", linewidth=2)` |
| `ax.semilogy(x, y)` | `ax.line(x, y)` and `ax.set(yscale="log")` |
| `ax.scatter(x, y, s=36, c=v)` | `ax.scatter(x, y, size=6, c=v)` |
| `LineCollection` colored by value | `ax.line(x, y, c=v, cmap="viridis")` |
| `ax.errorbar(x, y, yerr=0.2, fmt="o")` | `ax.errorbar(x, y, yerr=0.2, marker="o")` |
| `ax.bar(names, h, yerr=e, ecolor="k")` | `ax.bar(names, h, yerr=e, errorcolor="k")` |
| `ax.fill_between(x, y, where=m, interpolate=True)` | `ax.fill_between(x, y, where=y > 2)` |
| `ax.grouped_bar({"a": h, "b": h}, tick_labels=names)` | `ax.grouped_bar(names, {"a": h, "b": h})` |
| `ax.boxplot([a, b], labels=["a", "b"])` | `ax.boxplot({"a": a, "b": b})` |
| `sns.swarmplot(...)` | `ax.swarmplot({"a": a, "b": b})` |
| `ax.clabel(ax.contour(Z))` | `ax.contour(Z, labels=True)` |
| `ax.indicate_inset_zoom(ax.inset_axes(bounds))` | `ax.inset_axes((0.6, 0.6, 0.35, 0.35), zoom=True)` |
| `ax.fill(x, y)` | `ax.polygon([(0, 0), (1, 0), (1, 1)])` |
| `ax.add_patch(Rectangle((0, 0), 1, 2))` | `ax.rectangle((0, 0), 1, 2)` |
| `ax.text(0.05, 0.9, "n = 5", transform=ax.transAxes)` | `ax.text(0.05, 0.9, "n = 5", coords="axes")` |
| `ax.annotate("peak", (1, 2), (2, 3), arrowprops={})` | `ax.annotate("peak", (1, 2), (2, 3))` |

### Axes settings

| matplotlib | pyplotrs |
|---|---|
| `ax.set_title("a", loc="left")` | `ax.set(title="a", title_loc="left")`, or `ax.set(letter="a")` for a panel letter |
| `ax.set_xlim(left=0)` | `ax.set(xlim=(0, None))` |
| `ax.set_xticks([0, 1], ["off", "on"])` | `ax.set(xticks=[0, 1], xticklabels=["off", "on"])` |
| `ax.xaxis.set_major_formatter("{x:.1f} s")` | `ax.set(xformatter="{x:.1f} s")` |
| `ax.yaxis.set_major_formatter(PercentFormatter(1))` | `ax.set(yformatter=pp.ticker.Percent())` |
| `ax.tick_params(axis="x", rotation=45)` | `ax.set(xtickrotation=45)` |
| `ax.margins(0)` | `ax.set(margin=0)` |
| `ax.invert_yaxis()` | `ax.set(yinverted=True)` |
| `ax.set_aspect("equal")` | `ax.set(aspect="equal")` |
| `ax.secondary_xaxis("top", functions=(f, f_inverse))` | `ax.secondary_xaxis(lambda v: v / 60)` |
| `ax.axis("off")` | `ax.set(frame=False)` |
| `ax.spines[["top", "right"]].set_visible(False)` | `pp.subplots(theme=pp.themes.default.replace(spines=("left", "bottom")))` |
| `plt.rcParams["font.sans-serif"]` | `pp.set_theme(font_family=("Helvetica", "Arial"))` |
| `with plt.style.context("dark_background"):` | `with pp.theme_context("dark"): fig, ax = pp.subplots()` |
| `plt.rcParams["mathtext.fontset"] = "stix"` | `pp.set_theme(math_fontset="stix")` |

### Polar axes

Here `axp` is a polar axes.

| matplotlib | pyplotrs |
|---|---|
| `ax.bar(theta, height, width=0.2)` | `axp.bar([0, 1, 2], [3, 1, 2], width=0.2)` |
| `ax.set_theta_zero_location("N")` | `axp.set(theta_zero="N")` |
| `ax.set_theta_direction(-1)` | `axp.set(theta_direction=-1)` |
| `ax.set_thetagrids([0, 180], ["front", "back"])` | `axp.set(thetagrids=[0, 180], thetalabels=["front", "back"])` |

### 3D axes

| matplotlib | pyplotrs |
|---|---|
| `ax.plot(x, y, v)` | `ax3.line(x, y, v)` |
| `ax.plot_surface(X, Y, Z)` | `ax3.surface(X, Y, Z)` |
| `ax.plot_wireframe(X, Y, Z)` | `ax3.wireframe(X, Y, Z)` |
| `ax.scatter(x, y, v, c=t)` | `ax3.scatter(x, y, v, c=t)` |
| `ax.view_init(elev=30, azim=-60)` | `ax3.set(elev=30, azim=-60)` |
| `ax.set_aspect("equal")` | `ax3.set(aspect="equal")` |
| `ax.set_box_aspect((2, 1, 1))` | `ax3.set(aspect=(2, 1, 1))` |

## What is not here

- `pyplot`'s current figure, `plt.show()`, interactive windows and widgets.
  pyplotrs writes files and displays in notebooks.
- `rcParams` and style sheets; use a theme.
- Statistics such as means, fits and confidence intervals. Compute them with
  NumPy or SciPy, and plot the result.
- Many specialized marks. The [API reference](api.md) lists what there is; if
  something you rely on is missing, please open an issue.
