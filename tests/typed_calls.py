"""Calls as users write them, read by a type checker in ``test_typing.py``.

Lines that end in ``# error`` must be refused, and every other line accepted.
"""

import datetime as dt
import io
from typing import assert_type

import numpy as np

import pyplotrs as pp

x = np.arange(10.0)
days = [dt.date(2026, 1, d) for d in (1, 5, 9)]

fig, ax = pp.subplots()
assert_type(ax, pp.Axes)

# Grids know what they hold.
assert_type(pp.subplots(1, 3)[1], list[pp.Axes])
assert_type(pp.subplots(3)[1], list[pp.Axes])
assert_type(pp.subplots(2, 3, figsize=(6, 4), units="in", sharex="all")[1], list[list[pp.Axes]])
assert_type(pp.subplot_mosaic("AB")[1], dict[str, pp.Axes])
pp.subplots(projection="3d")[1].surface(x, x, x)
pp.subplots(1, 2, projection="polar")[1][0].fill(x, x)
pp.subplots(projection="polar")[1].hist(x, bins=[0, 1, 3])
pp.subplots(projection="polar")[1].bar(x, 2, color=["red", "blue"])
pp.subplots(2, 2, width_ratios=np.ones(2), figsize=[300, 200])
pp.subplots(sharex="rows")  # error
pp.subplots(units="inch")  # error
pp.subplots(nrow=2)  # error

# Names that do not exist, though they answer with a hint.
ax.lien(x, x)  # error
ax.set_xlabel("time")  # error
ax.title_loc = "left"  # error
fig.savefig("a.png")  # error
pp.plot(x)  # error

# Every kind of input.
ax.line(x, [1, 2, 3], marker="o", color=(0.1, 0.2, 0.3))
ax.line(days, x, color="C1")
ax.bar(["a", "b"], [1, 2], color=["red", (0, 0, 0)])
ax.bar(x, x, yerr=([1, 2], [3, 4]), capsize=3)
ax.fill_between(x, x, where=[True, False])
ax.hist(x, "auto", weights=x)
ax.hist(x, bins="fd")  # error
ax.text(0, 0, "a", halo="white", halowidth=2).rasterized = True
fig.save(io.BytesIO(), format="tiff")
fig.save("a.pdf", format="docx")  # error
with pp.theme_context("dark", line_width=2) as theme:
    assert_type(theme, pp.Theme)
ax.swarmplot({"a": x}, color=["red"], size=3).marker = "s"
ax.contour(x, labels=True, formatter="{x:.1f}")
ax.inset_axes((0, 0, 1, 1), zoom=True)
ax.grouped_bar(["a", "b"], {"one": [1, 2], "two": [3, 4]}, yerr=0.5)[0].errorcolor = "red"
ax.hist(x, bins=x)
ax.hist(x, bins=np.linspace(0, 1, 5), range=(0, 1))
ax.boxplot([x, x], positions=np.array([1, 2]))
ax.pie(x, labels=["a", "b"])
ax.eventplot(x)
ax.contour(x, levels=x)
ax.polygon(np.ones((3, 2)), color="none")
ax.axvline(days[0])
ax.axvspan(np.datetime64("2026-01-01"), days[1])
ax.text("a", 2, "text", ha="center")
ax.annotate("text", xy=(days[0], 2), xytext=(days[1], 3))
ax.bracket("a", "b", 0.01)
ax.line(x, lw=2)  # error
ax.line(x, linewidth="2")  # error
ax.text(1, 2, "text", ha="middle")  # error
ax.boxplot(x, orientation="h")  # error

# Options passed on to another method.
ax.step(x, x, where="mid", linewidth=2)
ax.circle((0, 0), 1, color="red", edgewidth=2)
ax.step(x, x, lw=2)  # error
ax.circle((0, 0), 1, facecolor="red")  # error

# Settings.
ax.set(xticks=x, xticklabels=["a", "b"], xlim=(0, None), ylim=x[:2])
ax.set(xticks=days, xlim=(days[0], days[-1]), xbreak=(days[0], days[1]), xscale="date")
ax.set(yscale=pp.scales.Log(), yformatter="{x:.0%}", xformatter=str, ybreak=[(1, 2), (3, 4)])
ax.set(xlim=None, xbreak=None, xtickrotation="auto", grid=True).set(title=pp.bold("a"))
ax.set(xlim=(0, 1, 2))  # error
ax.set(xscale="ln")  # error
ax.set(xlable="x")  # error
ax.legend("upper left", ncols=2)
ax.legend("top left")  # error
ax.legend("outside right")
ax.bar([1, 2], [1, 2], color=("red", 0.5))
ax.scatter(x, x, color="0.5", marker="*")

ax.secondary_xaxis(1 / 30, label="time (s)").set(ticks=[0, 1], minor=2)
ax.secondary_yaxis(lambda v: v + 273.15)
ax.secondary_yaxis("log")  # error

# Colorbars.
image = ax.imshow(np.eye(3))
fig.colorbar(image, ticks=x, formatter="{x:.2f}")
fig.colorbar(image, ax=[ax], extend="max")
fig.colorbar(image, extend="up")  # error
fig.colorbar(ax.scatter(x, x, c=x))
ax.scatter(x, x, size=[1.0, 2.0], color=["red", "C1"])
ax.scatter(x, x, size=x)
fig.colorbar(ax.hexbin(x, x))
fig.colorbar(ax.hist2d(x, x))
fig.colorbar(ax.contourf(x, x, x))
fig.colorbar(ax.pcolormesh(x, x, x))
fig.colorbar(ax)  # error

# Marks take back what the methods take.
line = ax.line(x)
line.color = "red"
line.linewidth = 2
red: int = line.color[0]
image.cmap = "magma"
lowest: float | None = image.norm.vmin
line.linewidth = "thick"  # error
line.lw = 2  # error

data: bytes = fig.to_bytes("png", dpi=300)
fig.to_bytes("jpg")  # error
fig.save("a.pdf")
