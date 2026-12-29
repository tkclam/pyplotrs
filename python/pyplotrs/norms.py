"""Normalizations: how values map onto a colormap.

``norm(v)`` gives a value's position in ``[0, 1]``, or NaN for a value that has
none and is not drawn. Pass one as ``norm=`` to colormapped marks, or the
shorthand ``"log"``::

    ax.imshow(z, norm="log")
    ax.imshow(anomaly, cmap="RdBu_r", norm=pp.norms.TwoSlopeNorm(0))

A subclass of `Norm` that defines ``__call__`` is evaluated value by value.
"""

from __future__ import annotations

import bisect
import copy
import itertools
import math
from array import array
from collections.abc import Iterable, Sequence
from typing import ClassVar

from . import _core
from ._data import Array
from .colormaps import Colormap
from .scales import Log, Tick, nice_ticks
from .ticker import plain

__all__ = ["BoundaryNorm", "LogNorm", "Norm", "TwoSlopeNorm", "get"]


class Norm:
    """Linear between ``vmin`` and ``vmax``. Limits left as ``None`` are taken
    from the data."""

    #: This norm sorts values into classes. Colors then stay those of single
    #: values, since the average of two classes can be a third.
    discrete: ClassVar[bool] = False
    #: The values `autoscale` looks at: "log" for positive ones only.
    _domain: ClassVar[str] = "linear"
    _empty: ClassVar[tuple[float, float]] = (0.0, 1.0)

    def __init__(self, vmin: float | None = None, vmax: float | None = None) -> None:
        self.vmin = None if vmin is None else float(vmin)
        self.vmax = None if vmax is None else float(vmax)

    @property
    def code(self) -> str:
        """The norm's name in the Rust engine."""
        return "linear"

    def autoscale(self, values) -> Norm:
        """A copy with any missing limit taken from ``values``."""
        out = copy.copy(self)
        lo, hi = _core.finite_range(values, self._domain) or self._empty
        if out.vmin is None:
            out.vmin = lo if out.vmax is None or lo < out.vmax else self._step(out.vmax, -1)
        if out.vmax is None:
            out.vmax = hi if hi > out.vmin else self._step(out.vmin, 1)
        out._check()
        return out

    def _step(self, v: float, sign: int) -> float:
        """A limit to go with ``v`` when the data have none beyond it."""
        return v + sign * max(1.0, abs(v) * 1e-6)

    def _check(self) -> None:
        lo, hi = self.limits
        if not (math.isfinite(hi - lo) and lo <= hi):
            raise ValueError(
                f"vmin must be below vmax, both finite; got vmin={lo:g}, vmax={hi:g} "
                "(to reverse the colors, add '_r' to the colormap's name)"
            )
        if lo == hi:
            self.vmax = self._step(lo, 1)

    @property
    def limits(self) -> tuple[float, float]:
        if self.vmin is None or self.vmax is None:
            raise ValueError("this norm has no limits yet; call autoscale(values) first")
        return self.vmin, self.vmax

    def __call__(self, v: float) -> float:
        return _along(v, *self.limits)

    def ticks(self, max_ticks: int = 6, minus: bool = True) -> list[Tick]:
        return nice_ticks(*self.limits, max_ticks, minus)

    def encode(self, values: Array, *, line: bool = False) -> tuple[Array, float, float, str]:
        """``(values, vmin, vmax, code)`` for the Rust colormapper. It knows the
        norms in this module; any other is applied here, exactly, and its
        positions are passed on as the values. For a ``line`` those are the
        positions of its segments, whose value is the mean of their ends."""
        for cls in type(self).__mro__:
            if "code" in vars(cls):
                return values, *self.limits, self.code
            if "__call__" in vars(cls):
                break
        points: Iterable[float] = memoryview(values)
        if line and not self.discrete:
            points = ((a + b) / 2 for a, b in itertools.pairwise(points))
        at = array("d", (self(v) if math.isfinite(v) else math.nan for v in points))
        return at, 0.0, 1.0, "linear"

    def colors(self, values: Array, cmap: Colormap, alpha: float = 1.0) -> bytes:
        """The RGBA bytes of each value; transparent where it has no color."""
        at, lo, hi, code = self.encode(values)
        return _core.map_colors(at, cmap.lut(alpha), lo, hi, code)

    def __repr__(self) -> str:
        args = ", ".join(f"{k}={v!r}" for k, v in vars(self).items())
        return f"{type(self).__name__}({args})"


def _along(v: float, lo: float, hi: float) -> float:
    """How far ``v`` is from ``lo`` to ``hi``, from 0 to 1."""
    if math.isnan(v):
        return v
    return min(1.0, max(0.0, (v - lo) / (hi - lo))) if hi > lo else 0.0


class LogNorm(Norm):
    """Logarithmic, for positive data. Other values are not drawn."""

    _domain = "log"
    _empty = (1.0, 10.0)

    @property
    def code(self) -> str:
        return "log"

    def _step(self, v: float, sign: int) -> float:
        return v * 10.0**sign

    def _check(self) -> None:
        lo, hi = self.limits
        if not (lo > 0 and hi > 0):
            raise ValueError(f"a log norm needs positive limits; got vmin={lo:g}, vmax={hi:g}")
        super()._check()

    def __call__(self, v: float) -> float:
        lo, hi = self.limits
        return _along(math.log10(v), math.log10(lo), math.log10(hi)) if v > 0 else math.nan

    def ticks(self, max_ticks: int = 6, minus: bool = True) -> list[Tick]:
        return Log().ticks(*self.limits, max_ticks, minus)


class TwoSlopeNorm(Norm):
    """Diverging: ``vcenter`` maps to the middle of the colormap and each side
    is scaled on its own. A side without data is as wide as the other."""

    def __init__(
        self, vcenter: float = 0.0, vmin: float | None = None, vmax: float | None = None
    ) -> None:
        super().__init__(vmin, vmax)
        self.vcenter = float(vcenter)

    @property
    def code(self) -> str:
        return f"twoslope:{self.vcenter!r}"

    def autoscale(self, values) -> Norm:
        out = copy.copy(self)
        c = self.vcenter
        lo, hi = _core.finite_range(values) or (c, c)
        below = c - lo if out.vmin is None else c - out.vmin
        above = hi - c if out.vmax is None else out.vmax - c
        if out.vmin is None:
            out.vmin = c - below if below > 0 else c - above if above > 0 else self._step(c, -1)
        if out.vmax is None:
            out.vmax = c + above if above > 0 else c + below if below > 0 else self._step(c, 1)
        out._check()
        return out

    def _check(self) -> None:
        super()._check()
        lo, hi = self.limits
        if not lo < self.vcenter < hi:
            raise ValueError(
                f"vcenter must lie between vmin and vmax; got vcenter={self.vcenter:g}, "
                f"vmin={lo:g}, vmax={hi:g}"
            )

    def __call__(self, v: float) -> float:
        lo, hi = self.limits
        c = self.vcenter
        return 0.5 * _along(v, lo, c) if v < c else 0.5 + 0.5 * _along(v, c, hi)


class BoundaryNorm(Norm):
    """Discrete bins between ``boundaries``, one color each. A value on a
    boundary belongs to the bin above it."""

    discrete = True

    def __init__(self, boundaries: Sequence[float]) -> None:
        b = tuple(float(v) for v in boundaries)
        if len(b) < 2 or not all(x < y for x, y in itertools.pairwise(b)):
            raise ValueError("boundaries must be at least two increasing values")
        super().__init__(b[0], b[-1])
        self.boundaries = b

    @property
    def code(self) -> str:
        return "boundary:" + ",".join(map(repr, self.boundaries))

    def __call__(self, v: float) -> float:
        if math.isnan(v):
            return v
        n = len(self.boundaries) - 1
        return (bisect.bisect_right(self.boundaries, v, 1, n) - 0.5) / n

    def ticks(self, max_ticks: int = 6, minus: bool = True) -> list[Tick]:
        return [(v, plain(v, minus)) for v in self.boundaries]


def get(norm: Norm | str | None, vmin: float | None = None, vmax: float | None = None) -> Norm:
    """A norm from an instance, ``"linear"``, ``"log"`` or ``None``;
    ``vmin``/``vmax`` set limits the norm leaves open."""
    if norm is None or norm == "linear":
        return Norm(vmin, vmax)
    if norm == "log":
        return LogNorm(vmin, vmax)
    if isinstance(norm, Norm):
        out = copy.copy(norm)
        for name, limit in (("vmin", vmin), ("vmax", vmax)):
            if limit is None:
                continue
            if getattr(out, name) not in (None, limit):
                raise ValueError(
                    f"{name}={limit} contradicts the norm, which has {name}={getattr(out, name):g}"
                )
            setattr(out, name, float(limit))
        return out
    raise ValueError(f"unknown norm {norm!r}; expected 'linear', 'log' or a Norm")
