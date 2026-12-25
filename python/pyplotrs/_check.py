"""Checks on options, one per kind of value. Plotting methods run them on what
they are given, and marks on what is assigned to their attributes later."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

from ._canvas import NO_LINE, check_linestyle, check_marker
from ._data import is_number

HATCHES = "/\\|-+x"
CORNERS = ("lower right", "lower left", "upper right", "upper left")


def one_of(allowed: Iterable[Any]) -> str:
    names = [repr(a) for a in allowed]
    return " or ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def choice(name: str, value: Any, allowed: Iterable[Any]) -> Any:
    if (value is None or isinstance(value, (str, bool))) and value in allowed:
        return value
    raise ValueError(f"{name} must be {one_of(allowed)}, got {value!r}")


def number(name: str, value: Any) -> float:
    if type(value) is float:
        return value
    if not is_number(value):
        raise TypeError(f"{name} must be a number, got {value!r}")
    return float(value)


def length(name: str, value: Any) -> float:
    v = number(name, value)
    if not 0.0 <= v < math.inf:
        raise ValueError(f"{name} must be 0 or more, got {value!r}")
    return v


def positive(name: str, value: Any) -> float:
    v = number(name, value)
    if not 0.0 < v < math.inf:
        raise ValueError(f"{name} must be more than 0, got {value!r}")
    return v


def alpha(name: str, value: Any) -> float:
    v = number(name, value)
    if not 0.0 <= v <= 1.0:
        raise ValueError(f"{name} runs from 0 (invisible) to 1 (opaque), got {value!r}")
    return v


def count(name: str, value: Any, least: int = 1) -> int:
    if not is_number(value) or value != int(value):
        raise TypeError(f"{name} must be a whole number, got {value!r}")
    if value < least:
        raise ValueError(f"{name} must be {least} or more, got {value!r}")
    return int(value)


def flag(name: str, value: Any) -> bool:
    if isinstance(value, bool) or type(value).__name__ == "bool":  # NumPy has its own
        return bool(value)
    raise TypeError(f"{name} must be True or False, got {value!r}")


def pair(name: str, value: Any, size: int = 2) -> tuple[float, ...]:
    if isinstance(value, str) or not hasattr(value, "__len__") or len(value) != size:
        raise TypeError(f"{name} must be {size} numbers, got {value!r}")
    return tuple(number(name, v) for v in value)


def linestyle(name: str, value: Any) -> str:
    if value is None:
        raise ValueError(f"{name} must be a line style, or {NO_LINE[0]!r} for no line, got None")
    return check_linestyle(value)


def marker(name: str, value: Any) -> str:
    if value in NO_LINE:
        raise ValueError(f"{name} must be a marker, or None for no marker, got {value!r}")
    return check_marker(value) or "o"


def hatch(name: str, value: Any) -> str:
    if isinstance(value, str) and value and not value.strip(HATCHES):
        return value
    raise ValueError(f"{name} must be made of {' '.join(HATCHES)}, got {value!r}")


def corner(name: str, value: Any) -> Any:
    """A corner of the plot or a data point."""
    if value in CORNERS if isinstance(value, str) else value is not None:
        return value if isinstance(value, str) else pair(name, value)
    corners = ", ".join(map(repr, CORNERS))
    raise ValueError(f"{name} must be {corners} or a data point (x, y), got {value!r}")


#: The check for an option with this name, whatever mark has it.
BY_NAME = {
    "alpha": alpha,
    "linestyle": linestyle,
    "marker": marker,
    "hatch": hatch,
    "loc": corner,
}
for _name in ("linewidth", "edgewidth", "size", "markersize", "fontsize", "capsize", "width"):
    BY_NAME[_name] = length
for _name in ("pad", "tip", "head_length", "head_width", "headroom"):
    BY_NAME[_name] = length
