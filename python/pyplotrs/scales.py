"""Axis scales: how data values map onto an axis, and where its ticks go.

Pass a name or an instance to ``Axes.set``::

    ax.set(yscale="log")
    ax.set(xscale=pp.scales.Symlog(linthresh=1e-3))

Each scale's ``code`` names the same transform in the Rust engine, so drawing
never calls back into Python per point. That is why a subclass can change where
ticks go, but not the transform.
"""

from __future__ import annotations

import calendar
import datetime as dt
import math
from array import array
from collections.abc import Callable, Iterator, Sequence
from typing import Any, ClassVar

from . import ticker
from ._data import is_missing
from .ticker import Exact, value

__all__ = [
    "Categorical",
    "Date",
    "Linear",
    "Log",
    "Logit",
    "Scale",
    "Symlog",
    "date2num",
    "get",
    "nice_ticks",
    "num2date",
]

Tick = tuple[float, str]


def _nice(lo: float, hi: float, max_ticks: int) -> list[Exact]:
    """The multiples in ``[lo, hi]`` of the smallest step from {1, 2, 2.5, 5} x
    10^k that gives at most ``max_ticks``."""
    room = max(max_ticks, 2) - 1
    ulp = math.ulp(max(abs(lo), abs(hi)))
    each = max(hi / room - lo / room, 4 * ulp)  # so that no two ticks are the same float
    k = math.floor(math.log10(each)) - 1
    m = next(m for m in (10, 20, 25, 50, 100, 200) if value((m, k)) >= each * (1 - 1e-9))
    while m % 10 == 0:
        m, k = m // 10, k + 1
    # A limit a rounding error away from a tick still shows it.
    slack = round((1e-9 + ulp / 2 / value((m, k))) * 10**12)

    def steps(v: float) -> int:
        """``floor(v / step + slack)``, exactly."""
        p, q = v.as_integer_ratio()
        p, q = p * 10 ** max(-k, 0), q * 10 ** max(k, 0) * m
        return (p * 10**12 + q * slack) // (q * 10**12)

    return [(i * m, k) for i in range(-steps(-lo), steps(hi) + 1)]


def nice_ticks(lo: float, hi: float, max_ticks: int = 7, minus: bool = True) -> list[Tick]:
    """Round-number ticks covering ``[lo, hi]``, labeled to the step's precision."""
    lo, hi = min(lo, hi), max(lo, hi)
    if not (math.isfinite(lo) and math.isfinite(hi)) or lo == hi:
        return [(lo, ticker.plain(lo, minus))]
    ticks = _nice(lo, hi, max_ticks)
    return list(zip(map(value, ticks), ticker.write(ticks, minus), strict=True))


class Scale:
    """An axis scale. A subclass may place other ticks, by overriding ``ticks``, but
    keeps the transform of the scale it derives from."""

    name: ClassVar[str] = "linear"
    #: What a limit must be to exist on this scale.
    domain: ClassVar[str] = "finite"

    def __init_subclass__(cls) -> None:
        if "ticks" in vars(cls) and "locate" not in vars(cls):
            cls.locate = Scale.locate  # use these ticks, not an inherited locate

    @property
    def code(self) -> str:
        """The transform's name in the Rust engine."""
        return "linear"

    def transform(self, v: float) -> float:
        return v

    def inverse(self, t: float) -> float:
        return t

    def ticks(self, lo: float, hi: float, max_ticks: int = 7, minus: bool = True) -> list[Tick]:
        """Tick positions in ``[lo, hi]``, each with a label that says it all."""
        return nice_ticks(lo, hi, max_ticks, minus)

    def locate(
        self, lo: float, hi: float, max_ticks: int = 7, minus: bool = True
    ) -> tuple[list[Tick], str]:
        """`ticks` as an axis shows them, with what their labels have in common
        (an offset, a multiplier, a date) lifted out into one text."""
        return self.ticks(lo, hi, max_ticks, minus), ""

    def labels(self, values: Sequence[float], minus: bool = True) -> tuple[list[str], str]:
        """Labels for ticks at given positions, and any text they share."""
        return ticker.write(ticker.exact(values), minus), ""

    def format(self, formatter: Callable[..., str], values: list[float], minus: bool) -> list[str]:
        return ticker.format_ticks(formatter, values, minus)

    def minor_ticks(self, lo: float, hi: float, majors: Sequence[float]) -> list[list[float]]:
        """Sets of minor ticks to choose from, densest first."""
        return []

    def widen(self, t: float) -> float:
        """How far to each side of the only value to show the view reaches, in
        transformed units."""
        return 0.5

    def default_range(self) -> tuple[float, float]:
        """The view shown when there is no data."""
        return (0.0, 1.0)

    def fixed_range(self) -> tuple[float, float] | None:
        """What the view always covers, whatever the data, if the scale has such a range."""
        return None

    def __repr__(self) -> str:
        return f"<{type(self).__name__} scale>"


class Linear(Scale):
    name = "linear"

    def locate(
        self, lo: float, hi: float, max_ticks: int = 7, minus: bool = True
    ) -> tuple[list[Tick], str]:
        ticks = _nice(lo, hi, max_ticks)
        labels, shared = ticker.share(ticks, minus)
        return list(zip(map(value, ticks), labels, strict=True)), shared

    def widen(self, t: float) -> float:
        return abs(t) * 0.05 or 0.5


# -- logarithmic scales ---------------------------------------------------------


def _exp10(t: float) -> float:
    """``10**t``, kept within what a float can hold."""
    return 10.0 ** min(max(t, -323.0), 308.25)


def _multiples(lo: float, hi: float, mults: Sequence[int], stride: int = 1) -> list[Exact]:
    """Every ``m x 10^k`` in ``[lo, hi]``, for ``k`` a multiple of ``stride``."""
    if not 0 < lo <= hi:
        return []
    a, b = math.log10(lo) - 1e-9, math.log10(hi) + 1e-9
    ks = range(math.floor(a), math.floor(b) + 1)
    return [(m, k) for k in ks if k % stride == 0 for m in mults if a <= k + math.log10(m) <= b]


class _Decades(Scale):
    """A scale ticked at powers of ten, or at finer steps where the view holds
    too few of them."""

    #: Fewer ticks than this at the powers of ten are too few.
    _enough: ClassVar[int] = 3

    def _pick(self, lo: float, hi: float, mults: Sequence[int], stride: int = 1) -> list[Exact]:
        """This scale's ticks at ``mults`` times every ``stride``-th power of ten."""
        raise NotImplementedError

    def _write(self, ticks: list[Exact], minus: bool) -> list[str]:
        return ticker.write(ticks, minus)

    def ticks(self, lo: float, hi: float, max_ticks: int = 7, minus: bool = True) -> list[Tick]:
        lo, hi = min(lo, hi), max(lo, hi)
        ticks = self._locate(lo, hi, max(max_ticks, 3))
        ticks = [d for d in ticks if math.isfinite(self.transform(value(d)))]
        return list(zip(map(value, ticks), self._write(ticks, minus), strict=True))

    def _locate(self, lo: float, hi: float, max_ticks: int) -> list[Exact]:
        decades = self._pick(lo, hi, (1,))
        if len(decades) >= self._enough:
            stride = 1
            while len(decades) > max_ticks:
                stride = max(stride + 1, -(-len(decades) * stride // max_ticks))
                decades = self._pick(lo, hi, (1,), stride)
            return decades
        for mults in ((1, 2, 5), (1, 3)):
            ticks = self._pick(lo, hi, mults)
            if 3 <= len(ticks) <= max_ticks:
                return ticks
        return _nice(lo, hi, max_ticks) if lo < hi else decades

    def minor_ticks(self, lo: float, hi: float, majors: Sequence[float]) -> list[list[float]]:
        def minors(mults: Sequence[int]) -> list[float]:
            return [v for v in map(value, self._pick(lo, hi, mults)) if v not in shown]

        shown = set(majors)
        skipped = minors((1,))
        if skipped and shown.issubset(map(value, self._pick(lo, hi, (1,)))):
            return [skipped]  # anything finer would hide which decades are missing
        return [minors(range(1, 10)), minors((1, 2, 5))]


class Log(_Decades):
    """Base-10 logarithmic. Non-positive values are not drawn."""

    name = "log"
    domain = "positive"
    _enough = 2

    @property
    def code(self) -> str:
        return "log"

    def transform(self, v: float) -> float:
        return math.log10(v) if v > 0 else math.nan

    def inverse(self, t: float) -> float:
        return _exp10(t)

    def default_range(self) -> tuple[float, float]:
        return (0.1, 1.0)

    def _pick(self, lo: float, hi: float, mults: Sequence[int], stride: int = 1) -> list[Exact]:
        return _multiples(lo, hi, mults, stride)

    def _write(self, ticks: list[Exact], minus: bool) -> list[str]:
        if len(ticks) > 1 and all(n == 1 for n, _ in ticks):
            return [f"${ticker.power(*d)}$" for d in ticks]
        return super()._write(ticks, minus)

    def labels(self, values: Sequence[float], minus: bool = True) -> tuple[list[str], str]:
        return ticker.write(ticker.exact(values, linear=False), minus), ""


class Symlog(_Decades):
    """Linear within ``±linthresh`` and logarithmic beyond, so zero and negative
    values can be shown. Choose ``linthresh`` to match the data's small scale."""

    name = "symlog"
    _ADJ = 1.0 / (1.0 - 1.0 / 10.0)

    def __init__(self, linthresh: float = 1.0) -> None:
        if not (math.isfinite(linthresh) and linthresh > 0):
            raise ValueError(f"linthresh must be positive and finite, got {linthresh!r}")
        self.linthresh = float(linthresh)

    @property
    def code(self) -> str:
        return f"symlog:{self.linthresh!r}"

    def transform(self, v: float) -> float:
        t, a = self.linthresh, abs(v)
        if a <= t:
            return v * self._ADJ
        return math.copysign(t * (self._ADJ + math.log10(a / t)), v)

    def inverse(self, t: float) -> float:
        u = t
        t, a = self.linthresh, abs(u)
        if a <= t * self._ADJ:
            return u / self._ADJ
        return math.copysign(_exp10(a / t - self._ADJ + math.log10(t)), u)

    def widen(self, t: float) -> float:
        return 0.5 * self.linthresh

    def default_range(self) -> tuple[float, float]:
        return (-self.linthresh, self.linthresh)

    def _pick(self, lo: float, hi: float, mults: Sequence[int], stride: int = 1) -> list[Exact]:
        t = self.linthresh * 10.0 ** (stride - 1)  # as far from 0 as from each other
        below = _multiples(max(t, -hi), -lo, mults, stride)
        above = _multiples(max(t, lo), hi, mults, stride)
        zero = [(0, 0)] if lo <= 0 <= hi else []
        return [*((-n, e) for n, e in reversed(below)), *zero, *above]

    def _write(self, ticks: list[Exact], minus: bool) -> list[str]:
        return ticker.write(ticks, minus, longest=3)


class Logit(_Decades):
    """``log10(p / (1 - p))`` for probabilities in (0, 1)."""

    name = "logit"
    domain = "between 0 and 1"

    @property
    def code(self) -> str:
        return "logit"

    def transform(self, v: float) -> float:
        return math.log10(v / (1.0 - v)) if 0.0 < v < 1.0 else math.nan

    def inverse(self, t: float) -> float:
        e = _exp10(t)
        return min(e / (1.0 + e), 1.0 - 2.0**-53)

    def default_range(self) -> tuple[float, float]:
        return (0.01, 0.99)

    def _pick(self, lo: float, hi: float, mults: Sequence[int], stride: int = 1) -> list[Exact]:
        low = _multiples(lo, min(hi, 0.49), mults, stride)
        high = _multiples(1.0 - hi, min(1.0 - lo, 0.49), mults, stride)
        half = [(5, -1)] if lo <= 0.5 <= hi else []
        return [*low, *half, *((10**-e - n, e) for n, e in reversed(high))]

    def _write(self, ticks: list[Exact], minus: bool) -> list[str]:
        others = [(10**-e - n, e) for n, e in ticks]  # 1 - p
        if all(value(d) >= 0.99e-4 for d in (*ticks, *others)):
            return ticker.write(ticks, minus)
        out = []
        for p, q in zip(ticks, others, strict=True):
            if p == q:
                out.append("0.5")
            else:
                out.append(f"${ticker.power(*p)}$" if p < q else f"$1-{ticker.power(*q)}$")
        return out

    def labels(self, values: Sequence[float], minus: bool = True) -> tuple[list[str], str]:
        return ticker.write(ticker.exact(values, linear=False), minus), ""


class Categorical(Scale):
    """Discrete categories at positions 0, 1, 2, ... in first-seen order. Set
    automatically when string data is plotted."""

    name = "categorical"

    def __init__(self, categories: Sequence[str] = ()) -> None:
        self.categories: list[str] = []
        self.index: dict[str, int] = {}
        for c in categories:
            self.position(c)

    def position(self, category: object) -> float:
        key = str(category)
        if key not in self.index:
            self.index[key] = len(self.categories)
            self.categories.append(key)
        return float(self.index[key])

    def fixed_range(self) -> tuple[float, float]:
        return (-0.5, max(len(self.categories), 1) - 0.5)

    def ticks(self, lo: float, hi: float, max_ticks: int = 7, minus: bool = True) -> list[Tick]:
        lo, hi = min(lo, hi), max(lo, hi)
        return [(float(i), c) for i, c in enumerate(self.categories) if lo - 1e-9 <= i <= hi + 1e-9]

    def labels(self, values: Sequence[float], minus: bool = True) -> tuple[list[str], str]:
        names = {float(i): c for i, c in enumerate(self.categories)}
        return [names.get(v) or ticker.plain(v, minus) for v in values], ""


# -- dates ------------------------------------------------------------------

_DAY = dt.timedelta(days=1)
_EPOCH = dt.datetime(1970, 1, 1)


def is_datetime(v: object) -> bool:
    return (
        isinstance(v, (dt.datetime, dt.date))
        or hasattr(v, "to_pydatetime")
        or type(v).__name__ == "datetime64"
    )


def date2num(v: Any) -> float:
    """A datetime as float days since 1970-01-01, in UTC if it has a time zone.
    ``None`` and NaT are NaN, and a number stays as it is."""
    if is_missing(v):
        return math.nan
    if type(v).__name__ == "datetime64":
        return float(_from_datetime64(v))
    if not isinstance(v, dt.date) and hasattr(v, "to_pydatetime"):
        v = v.to_pydatetime()
    if isinstance(v, dt.datetime):
        if v.tzinfo is not None:
            v = v.astimezone(dt.UTC).replace(tzinfo=None)
        return (v - _EPOCH) / _DAY
    if isinstance(v, dt.date):
        return float((v - _EPOCH.date()).days)
    return float(v)


def _from_datetime64(a: Any) -> Any:
    """Day numbers for a ``datetime64`` array or scalar of any unit."""
    import numpy as np

    days = a.astype("datetime64[D]")
    return days.astype("float64") + (a - days) / np.timedelta64(1, "D")


def _resolution(x: float) -> int:
    """What a float day number can tell apart, as a power of ten in
    microseconds: 1 from 1791 to 2149, 100 in the year 9999."""
    return 10 ** max(0, math.ceil(math.log10(math.ulp(x) * 86400e6)))


def num2date(x: float) -> dt.datetime:
    """The inverse of `date2num`, to the microsecond in this century (and to 0.1
    milliseconds at worst)."""
    days, unit = math.floor(x), _resolution(x)
    return _EPOCH + dt.timedelta(days, microseconds=round((x - days) * 86400e6 / unit) * unit)


_SECOND, _MINUTE, _HOUR = 10**6, 60 * 10**6, 3600 * 10**6
#: Tick steps that divide a day, in microseconds; then days, and months.
_CLOCK_STEPS = (
    *(m * 10**k for k in range(6) for m in (1, 2, 5)),
    *(unit * m for unit in (_SECOND, _MINUTE) for m in (1, 2, 5, 10, 15, 30)),
    *(_HOUR * m for m in (1, 2, 3, 6, 12)),
)
_DAY_STEPS = (1, 2, 3, 7, 14)
_MONTH_STEPS = (1, 2, 3, 4, 6, *(12 * m * 10**k for k in range(4) for m in (1, 2, 5)))


def _clock_times(lo: dt.datetime, hi: dt.datetime, step: int) -> Iterator[dt.datetime]:
    """Every ``step`` microseconds from midnight."""
    midnight, delta = dt.datetime(lo.year, lo.month, lo.day), dt.timedelta(microseconds=step)
    t = midnight + (lo - midnight) // delta * delta
    while t <= hi:
        yield t
        t += delta


def _month_times(lo: dt.datetime, hi: dt.datetime, step: int) -> Iterator[dt.datetime]:
    """The first of every ``step``-th month, counted from year 0."""
    first, last = (12 * t.year + t.month - 1 for t in (lo, hi))
    for i in range(first // step * step, last + 1, step):
        if i >= 12:
            yield dt.datetime(i // 12, i % 12 + 1, 1)


def _day_times(lo: dt.datetime, hi: dt.datetime, step: int) -> Iterator[dt.datetime]:
    """Every ``step`` days from the first of each month, leaving out a last one
    that would crowd the next month's first."""
    for month in _month_times(lo, hi, 1):
        length = calendar.monthrange(month.year, month.month)[1]
        for d in range(0, length, step):
            if length - d > step / 2:
                yield month + d * _DAY


class Date(Scale):
    """Time on float day numbers (see `date2num`), ticked on calendar
    boundaries. Set automatically when datetime data is plotted.

    Times with a time zone are drawn at their UTC position and labeled in
    ``tz``, by default the zone of the first ones plotted."""

    name = "date"

    def __init__(self, tz: dt.tzinfo | None = None) -> None:
        self.tz = tz
        self._naive = False

    def numbers(self, values: Any) -> Any:
        """A column of datetimes as day numbers, with missing ones as NaN. The
        axis takes on the column's time zone."""
        if getattr(getattr(values, "dtype", None), "kind", "") == "M":
            out, zones = _from_datetime64(values), [None]
        elif set(map(type, values)) == {dt.datetime}:  # the common case, much faster
            zones = list(dict.fromkeys(v.tzinfo for v in values))
            epoch = _EPOCH.replace(tzinfo=dt.UTC) if zones[0] else _EPOCH
            mixed = None in zones and len(zones) > 1  # refused below
            out = array("d", () if mixed else [(v - epoch) / _DAY for v in values])
        else:
            out = array("d", map(date2num, values))
            zones = [getattr(v, "tzinfo", None) for v in values if not is_missing(v)]
        naive = None in zones
        aware = next((tz for tz in zones if tz is not None), None)
        if (naive and (aware or self.tz)) or (aware and self._naive):
            raise ValueError("times with and without a time zone can't share an axis")
        self._naive = self._naive or naive
        self.tz = self.tz or aware
        return out

    def _wall(self, x: float) -> dt.datetime:
        """What a clock in the axis's time zone shows at ``x``."""
        t = num2date(x)
        if self.tz is None:
            return t
        return t.replace(tzinfo=dt.UTC).astimezone(self.tz).replace(tzinfo=None)

    def _when(self, wall: dt.datetime) -> list[float]:
        """The day numbers at which the clock shows ``wall``: two in the hour
        that autumn repeats, none in the hour that spring skips."""
        if self.tz is None:
            return [date2num(wall)]
        x = date2num(wall)
        offsets = {self._wall(x + d) - num2date(x + d) for d in (-1.0, 1.0)}
        xs = (date2num(wall - offset) for offset in offsets)
        return sorted(x for x in xs if self._wall(x) == wall)

    def _positions(self, lo: float, hi: float, max_ticks: int) -> list[float]:
        """The finest calendar steps that give at most ``max_ticks``."""
        # Stay clear of the first and last days a datetime can hold.
        lo, hi = max(lo, -719160.0), min(hi, 2932890.0)
        if not lo < hi:
            return []
        span, eps = hi - lo, (hi - lo) * 1e-9
        first, last = sorted((self._wall(lo), self._wall(hi)))
        steps: list[tuple[float, Any, int]] = [
            *((n / (24 * _HOUR), _clock_times, n) for n in _CLOCK_STEPS),
            *((n, _day_times, n) for n in _DAY_STEPS),
            *((n * 30.4, _month_times, n) for n in _MONTH_STEPS),
        ]
        finest = _resolution(max(abs(lo), abs(hi))) / (24 * _HOUR)
        for days, times, n in steps:
            if days >= finest and span / days <= max_ticks + 1:
                xs = [x for t in times(first, last, n) for x in self._when(t)]
                xs = sorted({x for x in xs if lo - eps <= x <= hi + eps})
                if len(xs) <= max_ticks:
                    return xs
        return []

    def ticks(self, lo: float, hi: float, max_ticks: int = 7, minus: bool = True) -> list[Tick]:
        return self.locate(lo, hi, max_ticks, minus)[0]

    def locate(
        self, lo: float, hi: float, max_ticks: int = 7, minus: bool = True
    ) -> tuple[list[Tick], str]:
        xs = self._positions(min(lo, hi), max(lo, hi), max_ticks)
        labels, shared = self.labels(xs, minus)
        return list(zip(xs, labels, strict=True)), shared

    def labels(self, values: Sequence[float], minus: bool = True) -> tuple[list[str], str]:
        times = [self._wall(x) for x in values]
        if not times:
            return [], ""
        if all(t == dt.datetime(t.year, t.month, 1) for t in times):
            if all(t.month == 1 for t in times):
                return [str(t.year) for t in times], ""
            return [f"{t:%b} {t.year}" for t in times], ""

        dates = [t.date() for t in times]
        first, last = min(dates), max(dates)
        years = "–".join(dict.fromkeys((str(first.year), str(last.year))))
        far = last - first >= 365 * _DAY  # the same day may come twice: write every year
        days = [f"{d:%b %d}, {d.year}" if far else f"{d:%b %d}" for d in dates]
        shared = "" if far else years
        midnight = [t.time() == dt.time() for t in times]
        if all(midnight):
            return days, shared

        clock = "%H:%M:%S" if any(t.second or t.microsecond for t in times) else "%H:%M"
        digits = max(len(f"{t.microsecond:06d}".rstrip("0")) for t in times)
        fraction = [f".{t.microsecond:06d}"[: digits + 1] if digits else "" for t in times]
        labels = [f"{t:{clock}}{f}" for t, f in zip(times, fraction, strict=True)]
        if first == last:
            shared = f"{days[0]}, {years}"
        else:
            # A midnight tick names the day that starts there. The others need no
            # date if that tells their day, and no time comes twice.
            named = [d for d, m in zip(dates, midnight, strict=True) if m]
            rest = [(d, s) for d, s, m in zip(dates, labels, midnight, strict=True) if not m]
            dated = len({s for _, s in rest}) < len(rest) or any(
                d not in named and d + _DAY != min(named, default=None) for d, _ in rest
            )
            labels = [
                day if m else f"{day} {s}" if dated else s
                for day, s, m in zip(days, labels, midnight, strict=True)
            ]
        if self.tz is not None:
            aware = (num2date(x).replace(tzinfo=dt.UTC).astimezone(self.tz) for x in values)
            shared += " " + "/".join(dict.fromkeys(t.tzname() or "" for t in aware))
        return labels, shared.strip()

    def format(self, formatter: Callable[..., str], values: list[float], minus: bool) -> list[str]:
        if isinstance(formatter, ticker.Date):
            return [self._wall(x).strftime(formatter.fmt) for x in values]
        return super().format(formatter, values, minus)


_BY_NAME: dict[str, type[Scale]] = {
    "linear": Linear,
    "log": Log,
    "symlog": Symlog,
    "logit": Logit,
    "date": Date,
}


def get(scale: Scale | str) -> Scale:
    """A scale from an instance or a name: linear, log, symlog, logit or date."""
    if isinstance(scale, Scale):
        _check_code(type(scale))
        return scale
    try:
        return _BY_NAME[scale]()
    except (KeyError, TypeError):
        raise ValueError(f"unknown scale {scale!r}; expected one of {sorted(_BY_NAME)}") from None


def _check_code(cls: type[Scale]) -> None:
    """Refuse a transform the engine does not know: the points would be drawn
    with another one than the ticks."""

    def owner(name: str) -> type:
        return next(c for c in cls.__mro__ if name in vars(c))

    if not issubclass(owner("code"), owner("transform")):
        raise TypeError(
            f"{cls.__name__} has its own transform(), but marks are drawn by the Rust engine, "
            f"which knows only the built-in ones. Plot transformed data on a linear axis and "
            f"label it with a formatter instead"
        )
