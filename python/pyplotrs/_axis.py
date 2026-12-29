"""One axis of a 2D plot: its scale, limits and ticks. Axes that share an axis
hold the same `Axis`; what each of them says about it is in its `Side`."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

from . import scales as _scales
from .scales import Scale
from .text import Label, as_label

Range = tuple[float, float]

DEFAULT_MARGIN = 0.05
MINOR_GAP = 1.5  # points between minor ticks, below which they fuse into a bar


@dataclass
class Ticks:
    values: list[float]
    labels: list[Label]
    minor: list[float] = field(default_factory=list)
    #: Shared offset, multiplier or date lifted out of the labels ("" for none).
    offset: str = ""

    def bare(self) -> Ticks:
        """The same ticks without labels."""
        return Ticks(self.values, [""] * len(self.values), self.minor)


@dataclass
class Side:
    """How one axes shows an axis that others may share with it."""

    label: Label | None = None
    #: Tick labels are left out here.
    bare: bool = False


@dataclass(eq=False)
class Axis:
    scale: Scale = field(default_factory=_scales.Linear)
    #: Pinned limits; either end may be None to autoscale it.
    limits: tuple[float | None, float | None] | None = None
    margin: float = DEFAULT_MARGIN
    #: The axis runs downward (or leftward), also between pinned limits.
    inverted: bool = False
    ticks: list[float] | None = None
    #: Where unnamed groups (boxes, violins) stand: one tick each, unless
    #: `ticks` says otherwise.
    groups: list[float] = field(default_factory=list)
    #: One label per tick set by hand, group or category.
    ticklabels: list[Label] | None = None
    formatter: Callable[..., str] | None = None
    #: Minor intervals per major interval on a linear axis (0 = none).
    minor: int = 0
    max_ticks: int = 7
    #: Ranges cut out of the axis (a broken axis), sorted, each ``(lo, hi)``.
    breaks: list[Range] = field(default_factory=list)

    @property
    def placed(self) -> list[float] | None:
        """Where the ticks are if not chosen for the view: set by hand, or groups."""
        return self.ticks if self.ticks is not None else self.groups or None

    def set_view(
        self, name: str, limits: Sequence[Any] | None, scale: Scale | str | None = None
    ) -> None:
        """Set the limits and scale of the axis ``name``, if they fit together."""
        s = self.scale
        if scale is not None and not (scale == "date" and isinstance(s, _scales.Date)):
            s = _scales.get(scale)
        if limits is not None:
            lo, hi = (None if v is None else _position(s, v) for v in limits)
            for v in (lo, hi):
                if v is not None and not math.isfinite(s.transform(v)):
                    raise ValueError(
                        f"{name}lim={(lo, hi)}: the limits of a {s.name} axis must be {s.domain}, "
                        f"or None for an automatic one"
                    )
            limits = (lo, hi)
        self.limits, self.scale = limits, s

    def set_ticks(
        self, name: str, ticks: Iterable[Any] | None, labels: Iterable[Any] | None
    ) -> None:
        """Set the ticks and tick labels of the axis ``name``, if they match."""
        at = None if ticks is None else [_position(self.scale, v) for v in ticks]
        texts = None if labels is None else [as_label(s) for s in labels]
        if at is not None and not all(map(math.isfinite, at)):
            raise ValueError(f"{name}ticks must be finite, got {at}")
        placed = at if at is not None else self.groups or None
        if texts and not (placed is None and isinstance(self.scale, _scales.Categorical)):
            self.check_ticklabels(placed, texts, name)
        self.ticks, self.ticklabels = at, texts or None

    def pieces(self, view: Range) -> list[Range]:
        """The parts of ``view`` left after cutting out the breaks, in view
        order. Breaks not strictly inside the view are ignored."""
        v0, v1 = view
        lo, hi = min(v0, v1), max(v0, v1)
        out, start = [], lo
        for a, b in self.breaks:
            if start < a and b < hi:
                out.append((start, a))
                start = b
        out.append((start, hi))
        return out if v0 <= v1 else [(b, a) for a, b in reversed(out)]

    def locate_view(self, view: Range, minus: bool = True) -> Ticks:
        """Ticks for the whole view, located piece by piece on a broken axis."""
        return self.join([self.locate(*p, minus=minus) for p in self.pieces(view)], minus)

    def view(self, data: Range | None, sticky: Sequence[float] = ()) -> Range:
        """The visible range for data spanning ``data``."""
        s = self.scale
        lo_pin, hi_pin = self.limits or (None, None)
        if lo_pin is not None and hi_pin is not None:
            lo, hi = lo_pin, hi_pin
            if lo == hi:
                lo, hi = self._around(lo)
            elif self.inverted:
                lo, hi = min(lo, hi), max(lo, hi)
            return (hi, lo) if self.inverted else (lo, hi)
        fixed = s.fixed_range()
        if data is None:
            lo, hi = fixed or s.default_range()
        else:
            lo, hi = self._pad(data, sticky)
            if fixed is not None:  # more than that only if there is something to see
                lo = lo if data[0] < fixed[0] - 1e-9 else fixed[0]
                hi = hi if data[1] > fixed[1] + 1e-9 else fixed[1]
        # With all data on the far side of a pinned end, the axis is empty
        # rather than turned around.
        if lo_pin is not None:
            lo, hi = lo_pin, hi if hi > lo_pin else self._around(lo_pin)[1]
        if hi_pin is not None:
            lo, hi = lo if lo < hi_pin else self._around(hi_pin)[0], hi_pin
        return (hi, lo) if self.inverted else (lo, hi)

    def _around(self, v: float) -> Range:
        """A view to show a single value in."""
        s = self.scale
        t = s.transform(v)
        return s.inverse(t - s.widen(t)), s.inverse(t + s.widen(t))

    def _pad(self, data: Range, sticky: Sequence[float]) -> Range:
        """Add the margin in transformed space (so it means the same on any
        scale), but never past a value the data rests on."""
        s = self.scale
        t0, t1 = s.transform(data[0]), s.transform(data[1])
        if not (math.isfinite(t0) and math.isfinite(t1)):
            return s.default_range()
        # A few rounding errors (0.3 and 0.1 + 0.2) are not a range to zoom into.
        if t0 == t1 or data[1] - data[0] <= 1e-15 * max(map(abs, data)):
            t0, t1 = t0 - s.widen(t0), t1 + s.widen(t1)
        # On a broken axis the padding is a fraction of what is shown.
        cut = sum(
            s.transform(b) - s.transform(a) for a, b in self.breaks if data[0] < a and b < data[1]
        )
        pad = (t1 - t0 - cut) * self.margin
        lo, hi = s.inverse(t0 - pad), s.inverse(t1 + pad)
        if not math.isfinite(hi - lo):
            raise ValueError(f"data from {data[0]:g} to {data[1]:g} are too far apart to draw")
        tol = 1e-5 * abs(data[1] - data[0])
        below = [v for v in sticky if v <= data[0] + tol]
        above = [v for v in sticky if v >= data[1] - tol]
        if below:
            lo = max(lo, max(below))
        if above:
            hi = min(hi, min(above))
        return (lo, hi) if lo < hi else (s.inverse(t0 - pad), s.inverse(t1 + pad))

    def locate(
        self,
        lo: float,
        hi: float,
        minus: bool = True,
        max_ticks: int | None = None,
        length: float | None = None,
    ) -> Ticks:
        """Tick positions and labels for the view ``lo..hi``, drawn ``length``
        points long."""
        a, b = min(lo, hi), max(lo, hi)
        s = self.scale
        count = max_ticks or self.max_ticks
        labels: Sequence[Label]
        if (placed := self.placed) is not None:
            t0, t1 = s.transform(a), s.transform(b)
            eps = (t1 - t0) * 1e-9
            values = [v for v in placed if t0 - eps <= s.transform(v) <= t1 + eps]
            labels, offset = s.labels(values, minus)
        else:
            pairs, offset = s.locate(a, b, count, minus)
            values, labels = [v for v, _ in pairs], [t for _, t in pairs]
        if self.ticklabels is not None:
            labels, offset = self._given_labels(values), ""
        elif self.formatter is not None:
            labels, offset = s.format(self.formatter, values, minus), ""
        minor = self._minor(values, a, b, length or 20.0 * count)
        return Ticks(values, [*labels], minor, offset)

    def _given_labels(self, values: list[float]) -> list[Label]:
        assert self.ticklabels is not None
        at = self.placed
        if at is None and isinstance(self.scale, _scales.Categorical):
            at = [float(i) for i in range(len(self.scale.categories))]
        self.check_ticklabels(at, self.ticklabels)
        by_value = dict(zip(at or [], self.ticklabels, strict=True))
        return [by_value[v] for v in values]

    @staticmethod
    def check_ticklabels(
        ticks: Sequence[float] | None, labels: Sequence[Label], name: str = ""
    ) -> None:
        """Every label needs its position: refuse to deal them out to whatever
        ticks an axis happens to have."""
        if ticks is None:
            raise ValueError(
                f"{name}ticklabels need {name}ticks to say where they go, "
                f"e.g. set({name or 'x'}ticks=[0, 1], {name or 'x'}ticklabels=['a', 'b'])"
            )
        if len(ticks) != len(labels):
            raise ValueError(f"got {len(labels)} {name}ticklabels for {len(ticks)} {name}ticks")

    def _minor(self, majors: list[float], lo: float, hi: float, length: float) -> list[float]:
        s = self.scale
        if not majors:
            return []
        t0, t1 = s.transform(lo), s.transform(hi)
        for minor in s.minor_ticks(lo, hi, majors):
            at = sorted(s.transform(v) for v in (*majors, *minor))
            gap = min((q - p for p, q in pairwise(at)), default=math.inf)
            if gap * length >= MINOR_GAP * (t1 - t0):
                return minor
        if self.minor < 2 or len(majors) < 2 or s.minor_ticks(lo, hi, majors):
            return []
        # Divide each interval between majors, and go on like that to the ends.
        first, last = majors[1] - majors[0], majors[-1] - majors[-2]
        if min(first, last) / self.minor * length < MINOR_GAP * (hi - lo):
            return []
        before = [majors[0] - k * first for k in range(math.ceil((majors[0] - lo) / first), 0, -1)]
        after = [majors[-1] + k * last for k in range(1, math.ceil((hi - majors[-1]) / last) + 1)]
        ends = [*before, *majors, *after]
        parts = [(p, (q - p) / self.minor) for p, q in pairwise(ends)]
        return [v for p, d in parts for k in range(1, self.minor) if lo <= (v := p + k * d) <= hi]

    def join(self, parts: list[Ticks], minus: bool = True) -> Ticks:
        """One tick list from the ticks of each piece of a broken axis."""
        first = parts[0]
        for p in parts[1:]:
            again = first.values and p.values and first.values[-1] == p.values[0]
            values = [*first.values, *p.values[1 if again else 0 :]]
            if first.offset == p.offset:
                labels, offset = [*first.labels, *p.labels[1 if again else 0 :]], p.offset
            else:  # label every tick in full
                labels, offset = self.scale.labels(values, minus)
            first = Ticks(values, [*labels], [*first.minor, *p.minor], offset)
        return first


def _position(scale: Scale, v: Any) -> float:
    """A limit or tick, given as a number or a datetime."""
    if isinstance(scale, _scales.Date) and _scales.is_datetime(v):
        return float(scale.numbers([v])[0])
    return _scales.date2num(v)
