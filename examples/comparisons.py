"""Groups side by side, and views that explain each other: grouped bars with errors,
swarms, labeled contours, a zoomed inset, a second scale, a rose histogram, and one
colorbar for two images."""

import os
from pathlib import Path

import numpy as np

import pyplotrs as pp

out = Path(os.environ.get("PYPLOTRS_EXAMPLES_OUT", Path(__file__).parent / "output"))
out.mkdir(exist_ok=True)
rng = np.random.default_rng(4)

fig = pp.figure(nrows=2, ncols=4, figsize=(680, 330))
bars, swarm, contour, zoom = (fig.add_axes(0, i) for i in range(4))

heights = {"control": [3.1, 4.2, 2.4], "drug": [4.0, 6.1, 2.2]}
bars.grouped_bar(
    ["day 1", "day 2", "day 3"],
    heights,
    yerr={"control": [0.3, 0.5, 0.2], "drug": [0.4, 0.6, 0.3]},
)
bars.legend()
bars.set(title="Grouped bars", ylabel="bouts per min", ylim=(0, 12))

swarm.swarmplot(
    {"wild type": rng.normal(5, 1, 60), "mutant": rng.normal(7, 1.4, 60)},
    size=3.5,
    color=["C0", "C3"],
)
swarm.set(title="Every animal", ylabel="speed (mm/s)")

g = np.linspace(-2, 2, 80)
gx, gy = np.meshgrid(g, g)
hill = np.exp(-(gx**2) - gy**2) + 0.6 * np.exp(-((gx - 1) ** 2) * 2 - (gy - 1) ** 2)
contour.contour(g, g, hill, levels=[0.2, 0.4, 0.6, 0.8], labels=True)
contour.set(title="Labeled contours", aspect="equal")

t = np.linspace(0, 10, 2000)
trace = np.sin(t) + 0.15 * np.sin(40 * t) * (abs(t - 5) < 0.6)
zoom.line(t, trace, linewidth=1)
inset = zoom.inset_axes((0.45, 0.68, 0.5, 0.3), zoom=True)
inset.line(t, trace, linewidth=1)
inset.set(xlim=(4.3, 5.7), ylim=(-1.2, -0.6))
zoom.set(title="Zoomed inset", ylim=(-1.4, 4), xlabel="time (s)")

pair = [fig.add_axes(1, 2), fig.add_axes(1, 3)]
images = [
    pair[0].imshow(hill, vmin=0, vmax=1.2),
    pair[1].imshow(hill + 0.5 * hill.T, vmin=0, vmax=1.2),
]
for ax, name in zip(pair, ("before", "after"), strict=True):
    ax.text(5, 12, name, color="k", halo="w")
    ax.set(xticks=[], yticks=[])
fig.colorbar(images[1], ax=pair, label="ΔF/F")

spectrum = fig.add_axes(1, 0)
f = np.geomspace(1, 100, 300)
spectrum.line(f, 1 / f + 0.08 * np.exp(-(((f - 12) / 2) ** 2)))
spectrum.fill_between(
    f, 1 / f, 1 / f + 0.08 * np.exp(-(((f - 12) / 2) ** 2)), where=abs(f - 12) < 5
)
spectrum.set(xscale="log", yscale="log", xlabel="frequency (Hz)", ylabel="power")
spectrum.secondary_xaxis(lambda hz: 1000 / hz, label="period (ms)")

rose = fig.add_axes(1, 1, projection="polar")
rose.hist(rng.vonmises(np.pi / 3, 1.5, 400), bins=20, color="C2")
rose.set(title="Headings")
fig.save(out / "comparisons.png")
