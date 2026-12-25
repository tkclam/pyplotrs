# Recipes

Panels that papers need, each complete and ready to copy. pyplotrs draws what
you give it: compute means, errors and tests with NumPy or SciPy first.

## Grouped bars with error bars

Give each group of bars an offset, and draw the errors on top with `errorbar`:

```python
import numpy as np
import pyplotrs as pp

groups = ["rest", "walk", "groom"]
mean = {"control": [4.1, 9.8, 6.0], "silenced": [3.8, 5.2, 5.7]}
sem = {"control": [0.5, 0.9, 0.6], "silenced": [0.4, 0.7, 0.8]}

fig, ax = pp.subplots(figsize=(80, 60), units="mm")
x = np.arange(len(groups))
width = 0.38
for i, name in enumerate(mean):
    at = x + (i - 0.5) * width
    ax.bar(at, mean[name], width=width, color=f"C{i + 1}", label=name)
    ax.errorbar(at, mean[name], yerr=sem[name], color="black", marker=None, linestyle="none")
ax.bracket(1 - width / 2, 1 + width / 2, 0.004)
ax.set(xticks=x, xticklabels=groups, ylabel="firing rate (Hz)", ylim=(0, None))
ax.legend(loc="upper right", frameon=False)
fig.save("recipe-bars.png")
```

![Grouped bars with error bars and a significance bracket](gallery/recipe-bars.png)

## Mean and spread over time

```python
import numpy as np
import pyplotrs as pp

rng = np.random.default_rng(0)
t = np.linspace(-1, 3, 200)
trials = np.exp(-np.clip(t, 0, None)) * (t > 0) + rng.normal(0, 0.25, (20, t.size))
mean = trials.mean(axis=0)
sem = trials.std(axis=0, ddof=1) / np.sqrt(len(trials))

fig, ax = pp.subplots(figsize=(80, 55), units="mm")
ax.axvspan(0, 0.5, color="gray", alpha=0.2)
ax.fill_between(t, mean - sem, mean + sem, color="C2", alpha=0.3)
ax.line(t, mean, color="C2")
ax.text(0.95, 0.92, f"n = {len(trials)} flies", coords="axes", ha="right", va="top")
ax.set(xlabel="time from stimulus (s)", ylabel=r"$\Delta F / F_0$", xlim=(-1, 3))
fig.save("recipe-mean.png")
```

![A mean trace with a shaded error band](gallery/recipe-mean.png)

`coords="axes"` places text by fractions of the plot: `(0, 0)` is the lower left
corner and `(1, 1)` the upper right.

## Raw traces with a scale bar

```python
import numpy as np
import pyplotrs as pp

rng = np.random.default_rng(3)
t = np.arange(0, 2, 0.001)
fig, ax = pp.subplots(figsize=(80, 50), units="mm")
for i in range(3):
    v = np.convolve(rng.normal(0, 4, t.size), np.ones(20) / 8, mode="same")
    ax.line(t, v - 25 * i, color="black", linewidth=0.6)
ax.scalebar(x=0.25, y=10, xlabel="250 ms", ylabel="10 mV")
ax.set(frame=False, ylim=(-80, None))  # room for the bars below the traces
fig.save("recipe-traces.png")
```

![Three voltage traces with a scale bar in place of axes](gallery/recipe-traces.png)

## A figure with lettered panels

`subplot_mosaic` names the panels, and `title_loc="left"` puts the letters where
journals want them. Set the size to the journal's column and the type stays at
its real size in points:

```python
import numpy as np
import pyplotrs as pp

rng = np.random.default_rng(1)
fig, ax = pp.subplot_mosaic("AAB;CDB", figsize=(180, 90), units="mm")

t = np.linspace(0, 60, 600)
ax["A"].line(t, 12 + 4 * np.sin(t / 5) + rng.normal(0, 0.6, t.size))
ax["A"].set(xlabel="time (s)", ylabel="speed (mm/s)")

steps = rng.normal(0, 1, (2, 500)).cumsum(axis=1)
path = ax["B"].line(*steps, c=np.arange(500) / 100, cmap="viridis")
ax["B"].set(xlabel="x (mm)", ylabel="y (mm)", aspect="equal")
fig.colorbar(path, label="time (s)")

ax["C"].hist(rng.gamma(3, 2, 400), bins=20)
ax["C"].set(xlabel="bout length (s)", ylabel="bouts")

ax["D"].boxplot({"wt": rng.normal(5, 1, 40), "mut": rng.normal(6.2, 1, 40)})
ax["D"].set(ylabel="turns / min")

for letter, panel in ax.items():
    panel.set(title=pp.bold(letter.lower()), title_loc="left")
fig.save("recipe-panels.png", dpi=150)
```

![Four panels with letters a to d](gallery/recipe-panels.png)

## Heatmaps that share a color scale

Give the images the same `vmin` and `vmax`, and draw one colorbar:

```python
import numpy as np
import pyplotrs as pp

rng = np.random.default_rng(2)
before, after = rng.normal(0, 1, (12, 12)), rng.normal(0.6, 1, (12, 12))
top = max(abs(before).max(), abs(after).max())

fig, axs = pp.subplots(1, 2, figsize=(120, 55), units="mm", sharey=True)
for ax, z, name in zip(axs, (before, after), ("before", "after"), strict=True):
    im = ax.imshow(z, cmap="RdBu_r", vmin=-top, vmax=top)
    ax.set(title=name, xlabel="neuron", xticks=range(0, 12, 3), yticks=range(0, 12, 3))
axs[0].set(ylabel="neuron")
fig.colorbar(im, label="correlation (z)")
fig.save("recipe-heatmaps.png")
```

![Two heatmaps with one colorbar](gallery/recipe-heatmaps.png)

## Look at a figure without a notebook

A figure displays itself in Jupyter, VS Code and other notebooks. In a script,
save it and open the file:

```python
import webbrowser
from pathlib import Path

fig.save("figure.html")
webbrowser.open(Path("figure.html").resolve().as_uri())
```

Most PDF viewers reload a file when it changes, so keeping `figure.pdf` open
while you rerun the script works well too.

## Save many figures at once

Rendering runs outside Python's global lock, so threads speed it up:

```python
from concurrent.futures import ThreadPoolExecutor

import pyplotrs as pp


def panel(i):
    fig, ax = pp.subplots()
    ax.line([0, 1, 2], [0, i, i**2])
    fig.save(f"cell-{i}.pdf")


with ThreadPoolExecutor() as pool:
    list(pool.map(panel, range(8)))
```
