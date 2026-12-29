"""Time saving figures with pyplotrs and, if installed, matplotlib.

    uv run --group bench python benchmarks/benchmark.py
    uv run --group bench python benchmarks/benchmark.py --check image

Each case builds a figure and saves it, over and over for half a second, and the
best run counts. Names pick the cases that contain them. With ``--check`` it fails
if one of them takes clearly longer than in matplotlib, as continuous integration
does to notice when something became slow.
"""

from __future__ import annotations

import argparse
import io
import time
from collections.abc import Callable
from typing import Any

import numpy as np

import pyplotrs as pp

try:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ImportError:  # pragma: no cover
    plt = None

rng = np.random.default_rng(0)
X = np.linspace(0, 100, 1_000_000)
Y = np.sin(X) + rng.normal(0, 0.01, X.size)
WALK = rng.normal(size=(2, 100_000)).cumsum(1)
SX, SY = rng.normal(size=(2, 100_000))
TRAINS = [np.sort(rng.random(2000) * 10) for _ in range(50)]
IMG = rng.random((1000, 1000))
G = np.linspace(-3, 3, 200)
Z = np.exp(-np.add.outer(G**2, G**2)) * (1 + G)
XG, YG = np.meshgrid(G, G)
NAMES = [f"group {i}" for i in range(8)]


def labeled(ax: Any, **labels: str) -> None:
    ax.bar(NAMES, range(8), label="mean")
    ax.errorbar(range(8), range(8), yerr=1, color="k")
    ax.legend()
    ax.set(title="A title", ylabel=r"speed (mm s$^{-1}$)", **labels)


def panels(axs: Any, line: str) -> None:
    for row in axs:
        for ax in row:
            getattr(ax, line)(X[::5000], Y[::5000])
            ax.set(title="t", xlabel="x", ylabel="y")


#: What pyplotrs draws, what matplotlib draws (the same if it reads the same), and
#: how the figure is set up.
CASES: dict[str, tuple[Callable[..., Any], Callable[..., Any] | None, dict[str, Any]]] = {
    "bars, labels, a legend": (labeled, None, {}),
    "48 panels": (lambda a: panels(a, "line"), lambda a: panels(a, "plot"), {"grid": (6, 8)}),
    "line, 1M points": (lambda a: a.line(X, Y), lambda a: a.plot(X, Y), {}),
    "path, 100k points": (lambda a: a.line(*WALK), lambda a: a.plot(*WALK), {}),
    "band, 1M points": (lambda a: a.fill_between(X, Y - 1, Y + 1), None, {}),
    "scatter, 100k points": (
        lambda a: a.scatter(SX, SY, size=3),
        lambda a: a.scatter(SX, SY, s=9),
        {},
    ),
    "scatter, 100k colors": (
        lambda a: a.scatter(SX, SY, size=3, c=SX),
        lambda a: a.scatter(SX, SY, s=9, c=SX),
        {},
    ),
    "raster, 100k events": (lambda a: a.eventplot(TRAINS), None, {}),
    "error bars, 1000": (
        lambda a: a.errorbar(X[::1000], Y[::1000], yerr=0.1),
        lambda a: a.errorbar(X[::1000], Y[::1000], yerr=0.1, fmt="o"),
        {},
    ),
    "histogram, 1M values": (lambda a: a.hist(Y, bins=50), None, {}),
    "box plot, 1M values": (lambda a: a.boxplot([Y]), None, {}),
    "violins, 100k values": (lambda a: a.violinplot([SX, SY]), None, {}),
    "hexagons, 100k points": (lambda a: a.hexbin(SX, SY), None, {}),
    "image, 1000x1000": (lambda a: a.imshow(IMG), None, {}),
    "mesh, 200x200": (lambda a: a.pcolormesh(G, G, Z), None, {}),
    "filled contours": (lambda a: a.contourf(G, G, Z), None, {}),
    "arrows, 2500": (
        lambda a: a.quiver(XG[::4, ::4], YG[::4, ::4], Z[::4, ::4] / 5, Z[::4, ::4] / 5),
        None,
        {},
    ),
    "3D surface, 50x50": (
        lambda a: a.surface(XG[::4, ::4], YG[::4, ::4], Z[::4, ::4]),
        lambda a: a.plot_surface(
            XG[::4, ::4], YG[::4, ::4], Z[::4, ::4], cmap="viridis", rcount=50, ccount=50
        ),
        {"projection": "3d"},
    ),
}


def best(fn: Callable[[], None], seconds: float = 0.5) -> float:
    """The shortest run in milliseconds, of at least two after one to warm up."""
    fn()
    times: list[float] = []
    end = time.perf_counter() + seconds
    while len(times) < 2 or time.perf_counter() < end:
        start = time.perf_counter()
        fn()
        times.append(time.perf_counter() - start)
    return min(times) * 1e3


def ours(draw: Callable[..., Any], fmt: str, projection: str = "", grid: Any = (1, 1)) -> None:
    kwargs = {"projection": projection} if projection else {}
    fig, ax = pp.subplots(*grid, figsize=(480, 360), **kwargs)
    draw(ax)
    fig.to_bytes(fmt, dpi=100)


def theirs(draw: Callable[..., Any], fmt: str, projection: str = "", grid: Any = (1, 1)) -> None:
    kwargs = {"subplot_kw": {"projection": projection}} if projection else {}
    fig, ax = plt.subplots(*grid, figsize=(480 / 72, 360 / 72), layout="constrained", **kwargs)
    draw(ax)
    fig.savefig(io.BytesIO(), format=fmt, dpi=100)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("names", nargs="*", help="only the cases with one of these in their name")
    parser.add_argument("--formats", nargs="+", default=["png", "pdf"], help="png, pdf or svg")
    parser.add_argument("--check", action="store_true", help="fail if matplotlib is faster")
    args = parser.parse_args()
    if args.check and plt is None:
        parser.error("--check needs matplotlib")
    slower = []
    print(f"{'case':24s} {'format':6s} {'pyplotrs':>10s} {'matplotlib':>11s} {'speedup':>8s}")
    for name, (draw, other, setup) in CASES.items():
        if args.names and not any(part in name for part in args.names):
            continue
        for fmt in args.formats:
            t = best(lambda draw=draw, fmt=fmt, setup=setup: ours(draw, fmt, **setup))
            line = f"{name:24s} {fmt:6s} {t:8.1f}ms"
            if plt is not None:
                call = other or draw
                t_mpl = best(lambda draw=call, fmt=fmt, setup=setup: theirs(draw, fmt, **setup))
                line += f" {t_mpl:9.1f}ms {t_mpl / t:7.1f}x"
                if t > 1.5 * t_mpl:  # timings on shared machines vary
                    slower.append(f"{name} ({fmt})")
            print(line, flush=True)
    if args.check and slower:
        print("slower than matplotlib:", ", ".join(slower))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
