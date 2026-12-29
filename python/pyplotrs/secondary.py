"""Secondary axes: the scale of an axis once more, in another unit.

    ax.secondary_xaxis(1 / 30, label="time (s)")  # frames at 30 Hz
    top = ax.secondary_xaxis(lambda nm: 1239.8 / nm)
    top.set(label="photon energy (eV)", ticks=[1.5, 2, 3])

The function is all there is to say: which value stands at which place, and so
where the round numbers go, is worked out from it.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Iterator, Sequence
from typing import Any

from . import _check, _hints
from . import scales as _scales
from . import ticker as _ticker
from ._axis import Axis, Range, Side
from .scales import Scale, Tick
from .text import Label, as_label

__all__ = ["SecondaryAxis"]

_UNSET: Any = object()
_SAMPLES = 128  # intervals in which a conversion is looked at, along the axis
_EVEN = 0.8  # how much shorter the longest stretch without a tick must be to choose others


class Converted(Scale):
    """The scale of the values ``convert(v)`` where another axis shows ``v``, over
    the part of its ``view`` in which they rise or fall steadily."""

    name = "converted"

    def __init__(self, base: Scale, convert: Callable[[float], Any], view: Range) -> None:
        self._base, self._convert = base, convert
        t0, t1 = (base.transform(v) for v in sorted(view))
        at = [t0 + (t1 - t0) * i / _SAMPLES for i in range(_SAMPLES + 1)]
        # The ends as they are: a limit such as 0.1 is lost in the transform and back.
        values = [self._value(v) for v in (min(view), *map(base.inverse, at[1:-1]), max(view))]
        runs = [
            [k for k, _ in run]
            for sign, run in itertools.groupby(
                enumerate(itertools.pairwise(values)),
                lambda step: (step[1][1] > step[1][0]) - (step[1][1] < step[1][0]),
            )
            if sign
        ]
        if not runs:
            raise ValueError(
                "the conversion of a secondary axis must rise or fall along the axis, but it "
                f"gives {values[0]:g} at {view[0]:g} and {values[-1]:g} at {view[1]:g}"
            )
        run = max(runs, key=len)
        first, last = run[0], run[-1] + 1
        self._at, self._values = at[first : last + 1], values[first : last + 1]
        self._rises = 1.0 if values[last] > values[first] else -1.0

    def _value(self, v: float) -> float:
        try:
            out = float(self._convert(v))
        except (ArithmeticError, ValueError):  # 1 / 0, or the logarithm of -1
            return math.nan
        return out if math.isfinite(out) else math.nan

    def transform(self, v: float) -> float:
        """Where ``v`` stands on the other axis, turned around if ``convert`` falls."""
        s, at, values = self._rises, self._at, self._values
        slack = 1e-9 * abs(values[-1] - values[0])
        if not s * values[0] - slack <= s * v <= s * values[-1] + slack:
            return math.nan
        i = next((i for i, u in enumerate(values) if s * u >= s * v), len(values) - 1)
        if i == 0 or values[i] == v:
            return s * at[i]
        lo, hi = at[i - 1], at[i]
        exact = 1e-12 * max(abs(values[0]), abs(values[-1]))
        # Halve the interval, but guess first: most conversions are straight lines.
        middle = lo + (hi - lo) * (v - values[i - 1]) / (values[i] - values[i - 1])
        while lo < middle < hi:
            u = self.inverse(s * middle)
            if abs(u - v) <= exact:
                break
            lo, hi = (middle, hi) if s * u < s * v else (lo, middle)
            middle = (lo + hi) / 2
        return s * middle

    def inverse(self, t: float) -> float:
        return self._value(self._base.inverse(self._rises * t))

    def cuts(
        self, axis: Axis, cuts: Sequence[tuple[Range, float, float]], horizontal: bool
    ) -> list[tuple[Range, float, float]]:
        """The pieces of the other ``axis``, with the values here at their ends."""
        s, first, last = axis.scale, self._at[0], self._at[-1]
        out = []
        for (a, b), start, n in cuts:
            ta, tb = s.transform(a), s.transform(b)
            ends = [min(max(t, first), last) for t in (ta, tb)]
            if ends[0] == ends[1]:
                continue
            fa, fb = ((t - ta) / (tb - ta) for t in ends)
            u, v = (
                self._values[0] if t == first else self._values[-1] if t == last else self._value(w)
                for t, w in zip(ends, (a, b), strict=True)
            )
            lower = fa if horizontal else 1 - fb
            out.append(((u, v), start + lower * n, (fb - fa) * n))
        return out

    # -- ticks ------------------------------------------------------------------

    def ticks(self, lo: float, hi: float, max_ticks: int = 7, minus: bool = True) -> list[Tick]:
        return self.locate(lo, hi, max_ticks, minus)[0]

    def locate(
        self, lo: float, hi: float, max_ticks: int = 7, minus: bool = True
    ) -> tuple[list[Tick], str]:
        """Round values at a steady step or, where those crowd at one end of the
        axis, values such as 1, 2, 5, 10, 20, ... that are spread along it."""
        lo, hi = min(lo, hi), max(lo, hi)
        t0, t1 = self.transform(lo), self.transform(hi)

        def longest(at: Sequence[float]) -> float:
            """The longest stretch without a tick."""
            ends = [t0, *map(self.transform, at), t1]
            return max(b - a for a, b in itertools.pairwise(ends))

        steady, offset = _scales.Linear().locate(lo, hi, max_ticks, minus)
        middle = self.transform((lo + hi) / 2)
        if abs(middle - (t0 + t1) / 2) < 0.02 * (t1 - t0):  # a straight line, or nearly
            return steady, offset
        apart = 0.7 * (t1 - t0) / max(max_ticks - 1, 1)
        chosen: list[tuple[float, _ticker.Exact]] = []
        for tick in _roundest(lo, hi):
            t = self.transform(_ticker.value(tick))
            if all(abs(t - other) >= apart for other, _ in chosen):
                chosen.append((t, tick))
        spread = [tick for _, tick in sorted(chosen)]
        values = [_ticker.value(tick) for tick in spread]
        if len(spread) < 2 or longest(values) > _EVEN * longest([v for v, _ in steady]):
            return steady, offset
        return list(zip(values, _scales.Log()._write(spread, minus), strict=True)), ""

    def labels(self, values: Sequence[float], minus: bool = True) -> tuple[list[str], str]:
        return _scales.Linear().labels(values, minus)


def _roundest(lo: float, hi: float) -> Iterator[_ticker.Exact]:
    """Values in ``[lo, hi]`` to choose ticks from, the roundest first: 100, 10, then
    50, then 20 or, if there is a zero, the multiples of ever smaller steps."""
    if lo > 0:
        for m in (1, 5, 2):
            yield from reversed(_scales._multiples(lo, hi, (m,)))
        return
    k = math.floor(math.log10(hi - lo))
    for m, e in ((5, k), (2, k), (1, k), (5, k - 1), (2, k - 1), (1, k - 1)):
        step = _ticker.value((m, e))
        for i in range(math.ceil(lo / step - 1e-9), math.floor(hi / step + 1e-9) + 1):
            if e == k or m == 5 or abs(i) == 1:  # 16 is not round, 2 is
                yield i * m, e


@_hints.explained
class SecondaryAxis(_hints.Strict):
    """An axis on top or on the right that shows the values of the axis across from
    it in another unit. ``Axes.secondary_xaxis`` and ``Axes.secondary_yaxis`` make one."""

    def __init__(self, axes: Any, which: str, convert: Any, label: Label | None) -> None:
        if callable(convert):
            self._convert: Callable[[float], Any] = convert
        else:
            factor = _check.finite("convert", convert)
            if factor == 0:
                raise ValueError("convert must be a function or a factor other than 0")
            self._convert = lambda v: v * factor
        self._axes, self._which = axes, which
        self._side = Side()
        self._own = Axis()  # but for its scale, which follows the other axis
        self.set(label=label)

    def set(
        self,
        *,
        label: Label | None = None,
        ticks: Sequence[float] | None = _UNSET,
        ticklabels: Sequence[Label] | None = _UNSET,
        formatter: _ticker.FormatterLike | None = _UNSET,
        minor: int | None = None,
    ) -> SecondaryAxis:
        """The ``label`` of the axis, and its ticks, in the values it shows.

        ``ticks`` and ``ticklabels`` place and label ticks by hand, ``formatter`` labels
        them by a format string such as ``"{x:.1f}"`` or a function, and ``minor=n``
        draws ``n`` minor intervals per major one, as in `Axes.set`. ``None`` makes
        ticks and labels automatic again.
        """
        own = self._own
        if label is not None:
            self._side.label = as_label(label)
        if ticks is not _UNSET or ticklabels is not _UNSET:
            at = own.ticks if ticks is _UNSET else ticks
            names = (
                (own.ticklabels if ticks is _UNSET else None)
                if ticklabels is _UNSET
                else ticklabels
            )
            own.set_ticks(
                "",
                None
                if at is None
                else [_check.finite("ticks", v) for v in _check.many("ticks", at)],
                None if names is None else _check.many("ticklabels", names),
            )
            self._side.bare = ticklabels is not _UNSET and names is not None and not len(names)
        if formatter is not _UNSET:
            if isinstance(formatter, str):
                _check.template("formatter", formatter, False)
            own.formatter = _ticker.get(formatter)
        if minor is not None:
            own.minor = _check.count("minor", minor, 0)
        return self

    @property
    def _base(self) -> Axis:
        """The axis whose values it converts."""
        return self._axes.xaxis if self._which == "x" else self._axes.yaxis

    def _shown(self, view: Range) -> Axis:
        """The axis to draw when the other one shows ``view``."""
        base, own = self._base, self._own
        return Axis(
            Converted(base.scale, self._convert, view),
            ticks=own.ticks,
            ticklabels=own.ticklabels,
            formatter=own.formatter,
            minor=own.minor,
            max_ticks=base.max_ticks,
        )
