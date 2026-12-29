"""Tick label formatters.

Anything that turns a number into a label works as a formatter:

* a format string: ``"{x:.1f} ms"``
* any callable: ``lambda v: f"{v / 1000:g}k"``
* one of the classes here: ``Percent()``, ``Eng("Hz")``, ``Scientific()``,
  ``Date("%b %Y")``.

Labels may contain ``$...$`` math.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from itertools import pairwise
from typing import ClassVar

__all__ = ["MINUS", "Date", "Eng", "Formatter", "Percent", "Scientific", "get"]

MINUS = "−"

FormatterLike = str | Callable[[float], str]


def fix_minus(s: str, minus: bool = True) -> str:
    """Sign a numeric label with U+2212 rather than a hyphen."""
    return s.replace("-", MINUS) if minus else s


# -- exact decimals ------------------------------------------------------------
#
# A tick is a whole number times a power of ten. Its position is the float
# nearest to that decimal, and its label is the decimal itself, written with
# integer arithmetic: a label can not be off by a rounding error.

#: ``(n, e)``, meaning ``n x 10^e``.
Exact = tuple[int, int]


def value(d: Exact) -> float:
    """The float nearest to ``n x 10^e``."""
    n, e = d
    return float(n * 10**e) if e >= 0 else n / 10**-e


def _parse(v: float) -> Exact:
    """The shortest decimal that reads back as ``v``."""
    mantissa, _, e = repr(float(v)).partition("e")
    whole, _, frac = mantissa.partition(".")
    return _trim(int(whole + frac), int(e or 0) - len(frac))


def _trim(n: int, e: int) -> Exact:
    while n and n % 10 == 0:
        n, e = n // 10, e + 1
    return (n, e) if n else (0, 0)


def _decade(d: Exact) -> int:
    """``k`` for a value of ``1..10 x 10^k``."""
    return len(str(abs(d[0]))) - 1 + d[1]


def exact(values: Sequence[float], linear: bool = True) -> list[Exact]:
    """Tick positions chosen by the user, or computed, as decimals. One that is
    not a short decimal (0.1 + 0.2, or a third) is rounded far below the
    distance to its neighbors. ``linear``: a value that is tiny next to that
    distance is a zero with rounding noise."""
    gap = min((b - a for a, b in pairwise(sorted(set(values)))), default=math.inf)
    out = []
    for v in values:
        d = _parse(v)
        if abs(d[0]) >= 10**12:
            if linear and gap < math.inf and abs(v) < 1e-12 * gap:
                d = (0, 0)
            else:
                near = min(gap, abs(v)) or abs(v)
                d = _parse(round(float(v), 3 - math.floor(math.log10(near))))
        out.append(d)
    return out


def _digits(n: int, e: int) -> str:
    """``n x 10^e`` written out, with ``-e`` decimals."""
    if e >= 0:
        return str(n * 10**e)
    s = str(abs(n)).zfill(1 - e)
    return f"{'-' * (n < 0)}{s[:e]}.{s[e:]}"


def power(n: int, e: int) -> str:
    """``n x 10^e`` as math, without the dollar signs: ``m\\times10^{k}``."""
    if n == 0:
        return "0"
    s = str(abs(n)).rstrip("0")
    m = f"{s[0]}.{s[1:]}" if s[1:] else s
    ten = f"10^{{{_decade((n, e))}}}"
    return "-" * (n < 0) + (ten if m == "1" else f"{m}\\times{ten}")


def _width(math_text: str) -> int:
    return len(math_text.replace("\\times", "x").translate(dict.fromkeys(map(ord, "^{}"))))


def write(ticks: Sequence[Exact], minus: bool = True, longest: int = 10) -> list[str]:
    """Labels that each give the whole value, all in one notation: written out,
    or as ``m x 10^k`` if that is shorter and the others would be longer than
    ``longest`` characters."""
    plain = [_digits(n, e) for n, e in ticks]
    powers = [power(n, e) for n, e in ticks]
    size = max((len(s.lstrip("-")) for s in plain), default=0)
    if size > max([longest, *(_width(s.lstrip("-")) for s in powers)]):
        return [f"${s}$" if s != "0" else s for s in powers]
    return [fix_minus(s, minus) for s in plain]


def plain(v: float, minus: bool = True) -> str:
    """One value, in full."""
    return write(exact([v]), minus)[0] if math.isfinite(v) else fix_minus(str(v), minus)


# Ticks crowded far from zero (1000000.00, 1000000.05, ...) or very large/small
# are labeled relative to a shared term written once at the end of the axis.

_OFFSET_DIGITS = 4
_POWER_LIMITS = (-5, 6)


def share(ticks: Sequence[Exact], minus: bool = True) -> tuple[list[str], str]:
    """Labels with one number of decimals, and the multiplier and offset lifted
    out of them (``""`` for none). ``label x multiplier + offset`` is the tick."""
    if len(ticks) < 2:
        return write(ticks, minus), ""
    e = min(e for _, e in ticks)
    ints = [n * 10 ** (own - e) for n, own in ticks]
    lo, hi = min(ints), max(ints)
    far, span = max(-lo, hi), _decade((hi - lo, 0))
    offset = 0
    if (lo > 0 or hi < 0) and _decade((far, 0)) - span >= _OFFSET_DIGITS:
        unit = 10 ** (span + 1)
        offset = far // unit * unit * (1 if hi > 0 else -1)
    rest = [n - offset for n in ints]
    k = max(_decade((n, e)) for n in rest)
    if _POWER_LIMITS[0] <= k < _POWER_LIMITS[1]:
        k = 0
    parts = [f"$\\times10^{{{k}}}$"] if k else []
    if offset:
        sign = "+" if offset > 0 else fix_minus("-", minus)
        parts.append(sign + write([_trim(abs(offset), e)], minus)[0])
    return [fix_minus(_digits(n, e - k), minus) for n in rest], " ".join(parts)


# -- formatters ----------------------------------------------------------------


class Formatter:
    """Base class for the built-in formatters. Subclasses define `labels`, or
    ``__call__`` to label one value at a time."""

    def __call__(self, value: float, minus: bool = True) -> str:
        return self.labels([value], minus)[0]

    def labels(self, values: Sequence[float], minus: bool = True) -> list[str]:
        """Labels for all ticks of an axis, with the digits needed to tell them
        apart."""
        return [self(v, minus) for v in values]

    def __repr__(self) -> str:
        args = ", ".join(f"{k}={v!r}" for k, v in vars(self).items())
        return f"{type(self).__name__}({args})"


class _Signed(float):
    """A number that a format string writes with a true minus sign."""

    def __format__(self, spec: str) -> str:
        return fix_minus(super().__format__(spec))


class Template(Formatter):
    """``fmt.format(x=value)``, e.g. ``"{x:.2f}"``."""

    def __init__(self, fmt: str) -> None:
        self.fmt = fmt

    def labels(self, values: Sequence[float], minus: bool = True) -> list[str]:
        number = _Signed if minus else float
        return [self.fmt.format(number(v), x=number(v)) for v in values]


class Scientific(Formatter):
    """Values outside ``10**lo .. 10**hi`` as ``m × 10^k``."""

    def __init__(self, limits: tuple[int, int] = (-3, 4)) -> None:
        self.limits = limits

    def labels(self, values: Sequence[float], minus: bool = True) -> list[str]:
        lo, hi = self.limits
        return [
            fix_minus(_digits(*d), minus)
            if d[0] == 0 or lo <= _decade(d) < hi
            else f"${power(*d)}$"
            for d in exact(values)
        ]


class Percent(Formatter):
    """``value / xmax`` as a percentage."""

    def __init__(self, xmax: float = 1.0, decimals: int | None = None, symbol: str = "%") -> None:
        self.xmax, self.decimals, self.symbol = float(xmax), decimals, symbol

    def labels(self, values: Sequence[float], minus: bool = True) -> list[str]:
        percent = [v / self.xmax * 100.0 for v in values]
        if self.decimals is None:
            numbers = [_digits(*d) for d in exact(percent)]
        else:
            numbers = [f"{p:.{self.decimals}f}" for p in percent]
        return [fix_minus(s, minus) + self.symbol for s in numbers]


class Eng(Formatter):
    """Engineering notation with an SI prefix: ``1.5 kHz``, ``20 µs``."""

    _PREFIXES: ClassVar[str] = "yzafpnµm kMGTPEZY"

    def __init__(self, unit: str = "", places: int | None = None, sep: str = " ") -> None:
        self.unit, self.places, self.sep = unit, places, sep

    def labels(self, values: Sequence[float], minus: bool = True) -> list[str]:
        out = []
        for n, e in exact(values):
            k = max(-8, min(8, _decade((n, e)) // 3)) if n else 0
            m = _trim(n, e - 3 * k)
            number = _digits(*m) if self.places is None else f"{value(m):.{self.places}f}"
            suffix = self._PREFIXES[k + 8].strip() + self.unit
            out.append(fix_minus(number, minus) + (self.sep + suffix if suffix else ""))
        return out


class Date(Formatter):
    """A day-number tick (see `pyplotrs.scales.date2num`) via ``strftime``. On a
    date axis with a time zone, times are shown in that zone."""

    def __init__(self, fmt: str = "%Y-%m-%d") -> None:
        self.fmt = fmt

    def labels(self, values: Sequence[float], minus: bool = True) -> list[str]:
        from .scales import num2date

        return [num2date(v).strftime(self.fmt) for v in values]


def get(formatter: FormatterLike | None) -> Callable[..., str] | None:
    """A formatter from a format string, a callable, or ``None``."""
    if formatter is None or callable(formatter):
        return formatter
    if isinstance(formatter, str):
        return Template(formatter)
    raise TypeError(f"expected a format string or callable, got {type(formatter).__name__}")


def format_ticks(formatter: Callable[..., str], values: list[float], minus: bool) -> list[str]:
    if isinstance(formatter, Formatter):
        return formatter.labels(values, minus)
    return [str(formatter(v)) for v in values]
