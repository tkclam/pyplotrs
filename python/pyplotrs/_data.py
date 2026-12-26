"""Input coercion and small numeric helpers. Nothing here draws."""

from __future__ import annotations

import bisect
import datetime as dt
import math
import sys
import warnings
from array import array
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence, Sized
from itertools import pairwise
from typing import Any, Protocol, TypeGuard

from . import _core
from ._check import count
from ._check import is_number as is_number

Array = Any  # array("d") or a float64 NumPy array: anything with a float64 buffer


class ArrayLike(Protocol):
    """An array or a column of any library: NumPy, pandas, polars, torch, ..."""

    def __len__(self) -> int: ...
    def __iter__(self) -> Iterator[Any]: ...
    def __array__(self, *args: Any, **kwargs: Any) -> Any: ...


class Scalar(Protocol):
    """A NumPy number or date."""

    def item(self) -> Any: ...


#: A position on an axis: a number, a date, or the name of a category.
Coord = float | str | dt.date | Scalar
Coords = Sequence[Coord] | ArrayLike
Floats = Sequence[float] | ArrayLike

UNIT_TO_PT = {"pt": 1.0, "in": 72.0, "cm": 72.0 / 2.54, "mm": 72.0 / 25.4}
MIN_PAGE = 40.0  # points; no page this small on both sides holds a plot


def warn(message: str, category: type[Warning] = UserWarning) -> None:
    """Warn at the line of the user's code that led here."""
    level, frame = 1, sys._getframe()
    while frame.f_back and frame.f_globals.get("__name__", "").partition(".")[0] == __package__:
        level, frame = level + 1, frame.f_back
    warnings.warn(message, category, stacklevel=level)


# -- what the user passes ----------------------------------------------------------


def _is_ndarray(values: Any) -> TypeGuard[Any]:
    np = sys.modules.get("numpy")
    return np is not None and isinstance(values, np.ndarray)


def is_missing(v: Any) -> bool:
    """``None``, NaN, NaT or a table library's missing value."""
    if v is None or type(v).__name__ in ("NAType", "NaTType", "MaskedConstant"):
        return True
    return not isinstance(v, str) and bool(v != v)


def unwrap(values: Any) -> Any:
    """Data from pandas, polars, PyTorch, xarray, ... as a NumPy array, and any
    other iterable as a list. Lists, tuples and arrays are returned as they are."""
    if (
        isinstance(values, (list, tuple, array, range, memoryview, str, bytes))
        or _is_ndarray(values)
        or not (hasattr(values, "__len__") or hasattr(values, "__iter__"))
        or getattr(values, "ndim", None) == 0
    ):
        return values
    if hasattr(values, "to_pylist"):  # pyarrow
        return values.to_pylist()
    if hasattr(values, "detach"):  # a tensor, maybe on a GPU or tracking gradients
        values = values.detach().cpu()
    try:
        if hasattr(values, "to_numpy"):
            dtype = getattr(values, "dtype", None)
            if hasattr(dtype, "na_value") and getattr(dtype, "kind", "O") in "biuf":
                return values.to_numpy(dtype="float64", na_value=math.nan)
            return values.to_numpy()
        if hasattr(values, "__array__"):
            import numpy as np

            return np.asarray(values)
    except ImportError:  # a table library installed without NumPy
        pass
    return list(values)


def _number(v: Any, what: str) -> float:
    if v is None or type(v).__name__ in ("NAType", "NaTType", "MaskedConstant"):
        return math.nan
    if hasattr(v, "__len__") and not isinstance(v, (str, bytes)) and not is_number(v):
        raise ValueError(f"{what} must be one-dimensional, got a sequence of sequences")
    if isinstance(v, (str, bytes)):
        hint = " (a color goes in color=)" if what.endswith(": c") else ""
        raise TypeError(f"{what} must be numbers, got {v!r}{hint}")
    try:
        return float(v)
    except (TypeError, ValueError):
        name = type(v).__name__
        hint = ""
        if name in ("timedelta", "timedelta64", "Timedelta"):
            unit = "np.timedelta64(1, 's')" if name == "timedelta64" else "dt.timedelta(seconds=1)"
            hint = f"; divide each by {unit} for seconds"
        raise TypeError(f"{what} must be numbers, got {name}{hint}") from None


def _floats(values: Any, what: str) -> Array:
    """A float64 copy of a 1-D NumPy array; masked entries become NaN."""
    import numpy as np

    kind = values.dtype.kind
    if kind in "biuf":
        if isinstance(values, np.ma.MaskedArray):
            values = np.ma.filled(values.astype("float64"), math.nan)
        return np.array(values, dtype="float64", order="C")
    if kind == "O":
        return array("d", [_number(v, what) for v in values.tolist()])
    raise TypeError(f"{what} must be numbers, got an array of {values.dtype}")


def column(values: Any, what: str = "values") -> Array:
    """One column of numbers as a private float64 copy, so that changing the
    caller's array later does not change the figure. ``None`` becomes NaN."""
    values = unwrap(values)
    if is_number(values):
        return array("d", [float(values)])
    if isinstance(values, (str, bytes)):
        _number(values, what)
    if _is_ndarray(values):
        if values.ndim == 2 and values.shape[1] == 1:
            values = values.reshape(-1)
        if values.ndim != 1:
            raise ValueError(f"{what} must be one-dimensional, got shape {values.shape}")
        return _floats(values, what)
    try:
        return array("d", values)
    except (TypeError, ValueError):
        return array("d", [_number(v, what) for v in values])


def full(value: Any, n: int, what: str = "values") -> Array:
    """``value`` broadcast to length ``n`` if it is one number, else as a `column`."""
    if is_number(value):
        return array("d", [float(value)]) * n
    out = column(value, what)
    if len(out) != n:
        raise ValueError(f"{what} needs one number or {n} values, got {len(out)}")
    return out


def sizes(size: Any, n: int) -> tuple[float, Array | None]:
    """The size that stands for ``n`` markers, their median, and that of each if they
    differ. A marker without a size is not drawn."""
    if is_number(size):
        return float(size), None
    if isinstance(size, str):
        raise TypeError(f"size must be a number, got {size!r}")
    each = full(size, n, "size")
    known = sorted(v for v in each if not math.isnan(v))
    if known and not (known[0] >= 0 and math.isfinite(known[-1])):
        raise ValueError("size must be 0 or more, and finite, for every marker")
    return (known[len(known) // 2] if known else 0.0), each


def datasets(values: Any, what: str) -> tuple[list[str] | None, list[Array]]:
    """Several samples of numbers, and their names if they have any: a mapping
    or data frame (one per key), a 2-D array (one per column), a sequence of
    columns, or a single column."""
    keys = values if isinstance(values, Mapping) else getattr(values, "columns", None)
    if keys is not None:
        names = list(keys)
        return [str(k) for k in names], [column(values[k], f"{what}[{k!r}]") for k in names]
    values = unwrap(values)
    if _is_ndarray(values) and values.ndim == 2:
        return None, [column(values[:, i], what) for i in range(values.shape[1])]
    if not len(values):
        return None, []
    if (_is_ndarray(values) and values.dtype.kind != "O") or _is_flat(values):
        return None, [column(values, what)]
    return None, [column(v, what) for v in values]


def _is_flat(values: Any) -> bool:
    return is_number(values[0]) or values[0] is None


def rows_of(values: Any, read: Callable[[Any], Array]) -> list[Array]:
    """Rows of any lengths, each turned into numbers by ``read``; a flat
    sequence is a single row."""
    values = unwrap(values)
    if not len(values):
        return []
    flat = _is_flat(values) or not hasattr(values[0], "__len__")
    return [read(r) for r in ([values] if flat else values)]


def f64(values: Any) -> Array:
    """Computed values as a float64 buffer, which the Rust engine reads at
    memcpy speed. Not a copy if they already are one: see `column` for input."""
    if (type(values) is array and values.typecode == "d") or (
        _is_ndarray(values)
        and values.dtype == "float64"
        and values.ndim == 1
        and values.flags["C_CONTIGUOUS"]
        and getattr(values, "mask", None) is None
    ):
        return values
    return column(values)


def same_length(mark: str, **columns: Sized) -> None:
    lengths = {k: len(v) for k, v in columns.items()}
    if len(set(lengths.values())) > 1:
        detail = ", ".join(f"{k}={n}" for k, n in lengths.items())
        raise ValueError(f"{mark}() needs {' and '.join(lengths)} of equal length; got {detail}")


def is_2d(a: Any) -> bool:
    if getattr(a, "ndim", None) is not None:
        return a.ndim == 2
    try:
        return len(a) > 0 and hasattr(a[0], "__len__") and not isinstance(a[0], str)
    except (TypeError, KeyError):
        return False


def grid(z: Any, name: str = "Z") -> tuple[Array, int, int]:
    """A 2-D grid as ``(row-major values, width, height)``, copied like a `column`."""
    z = unwrap(z)
    if _is_ndarray(z):
        if z.ndim != 2:
            raise ValueError(f"{name} must be a 2-D grid, got shape {z.shape}")
        h, w = z.shape
        return _floats(z.reshape(-1), name), w, h
    rows = [column(r, name) for r in z]
    if not rows:
        return array("d"), 0, 0
    w = len(rows[0])
    for i, r in enumerate(rows):
        if len(r) != w:
            raise ValueError(
                f"{name} rows must have equal length; row 0 has {w}, row {i} has {len(r)}"
            )
    flat = array("d")
    for r in rows:
        flat.extend(r)
    return flat, w, len(rows)


def rows(values: Array, w: int, h: int) -> list[list[float]]:
    return [list(values[r * w : (r + 1) * w]) for r in range(h)]


def figsize_points(figsize: Sequence[float], units: str) -> tuple[float, float]:
    try:
        k = UNIT_TO_PT[units]
    except KeyError:
        raise ValueError(f"unknown units {units!r}; expected one of {sorted(UNIT_TO_PT)}") from None
    w, h = (float(v) for v in figsize)
    if not (0 < w < math.inf and 0 < h < math.inf):
        raise ValueError(f"figsize must be positive and finite, got {figsize!r}")
    if max(w, h) * k < MIN_PAGE:
        hint = ", or pass units='in' if those are inches" if units == "pt" else ""
        raise ValueError(
            f"figsize={figsize!r} is only {w * k:g} x {h * k:g} points ({w * k / 72:.2g} x "
            f"{h * k / 72:.2g} inches), too small for a plot; make it larger{hint}"
        )
    return w * k, h * k


# -- ranges ----------------------------------------------------------------------


def plus(a: Array, b: Array) -> Array:
    return array("d", _core.add(a, b, 1.0))


def minus(a: Array, b: Array) -> Array:
    return array("d", _core.add(a, b, -1.0))


def times(a: Array, k: float) -> Array:
    return a if k == 1.0 else array("d", _core.add(array("d", bytes(8 * len(a))), a, k))


def union(
    a: tuple[float, float] | None, b: tuple[float, float] | None
) -> tuple[float, float] | None:
    if a is None:
        return b
    if b is None:
        return a
    return (min(a[0], b[0]), max(a[1], b[1]))


# -- statistics ------------------------------------------------------------------


def boxstats(values: Any, whis: float = 1.5) -> dict[str, Any]:
    """Quartiles, median, whisker ends (furthest points within ``whis`` IQRs)
    and the outliers beyond them."""
    q1, med, q3, lo, hi, fliers = _core.box_stats(f64(values), whis) or (*[math.nan] * 5, [])
    return {"q1": q1, "med": med, "q3": q3, "lo": lo, "hi": hi, "fliers": fliers}


def steps(xs: Array, ys: Array, where: str) -> tuple[Array, Array]:
    """A staircase through the points: the step happens ``"pre"``, ``"post"``
    or ``"mid"`` between neighbors."""
    if where not in ("pre", "post", "mid"):
        raise ValueError(f"where must be 'pre', 'post' or 'mid', got {where!r}")
    xs, ys = array("d", xs), array("d", ys)
    if len(xs) < 2:
        return xs, ys
    # The corners between two points take the place of one or of both.
    k = 3 if where == "mid" else 2
    px = array("d", bytes(8 * (k * (len(xs) - 1) + 1)))
    py = px[:]
    px[::k], py[::k] = xs, ys
    if where == "pre":
        px[1::k], py[1::k] = xs[:-1], ys[1:]
    elif where == "post":
        px[1::k], py[1::k] = xs[1:], ys[:-1]
    else:
        px[1::k] = px[2::k] = array("d", [(a + b) / 2 for a, b in pairwise(xs)])
        py[1::k], py[2::k] = ys[:-1], ys[1:]
    return px, py


# -- contour levels --------------------------------------------------------------

_LEVEL_STEPS = (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0)


def _lattice(lo: float, hi: float, n: int) -> list[float]:
    """Round-numbered levels bracketing ``lo..hi`` in about ``n + 1`` bands."""
    raw = (hi - lo) / (n + 1)
    mag = 10.0 ** math.floor(math.log10(raw))
    step = next((m * mag for m in _LEVEL_STEPS if m * mag >= raw * (1 - 1e-12)), 10 * mag)
    mid = (lo + hi) / 2
    origin = (
        0.0
        if abs(mid) / (hi - lo) < 100
        else math.copysign(10.0 ** math.floor(math.log10(abs(mid))), mid)
    )
    places = max(0, -math.floor(math.log10(step))) + 2
    k0 = math.floor((lo - origin) / step + 1e-9)
    k1 = math.ceil((hi - origin) / step - 1e-9)
    return sorted({round(origin + k * step, places) for k in range(k0, k1 + 1)})


def _log_lattice(lo: float, hi: float, n: int) -> list[float]:
    """The same for a log scale: every few decades, or some digits of each."""
    k0, k1 = math.floor(math.log10(lo) + 1e-9), math.ceil(math.log10(hi) - 1e-9)
    if k1 - k0 > n + 1:
        step = math.ceil((k1 - k0) / (n + 1))
        return [10.0**k for k in range(k0, k1 + step, step)]
    for digits in (range(1, 10), (1, 2, 3, 5, 7), (1, 2, 5), (1, 3), (1,)):
        every = [float(f"{d}e{k}") for k in range(k0, k1 + 1) for d in digits]
        i, j = bisect.bisect_right(every, lo * (1 + 1e-9)), bisect.bisect_left(every, hi)
        out = every[max(i - 1, 0) : j + 1]
        if len(out) <= n + 2:
            break
    # Within a fraction of a decade the scale is as good as linear.
    return out if len(out) > min(n, 3) else _lattice(lo, hi, n)


def levels(
    values: Array, spec: int | Floats | None, *, filled: bool, log: bool = False
) -> list[float]:
    """Contour levels. An int is a hint for how many; levels land on round
    numbers, spread evenly or for a ``log`` norm by decades. Lines get the levels
    inside the data range; filled bands get the whole bracketing lattice as edges."""
    if isinstance(spec, Iterable):
        out = sorted({float(v) for v in spec})
        if not all(map(math.isfinite, out)):
            raise ValueError(f"levels must be finite, got {out}")
        if filled and len(out) < 2:
            raise ValueError(f"filled contours need two or more levels, got {out}")
        return out
    n = 7 if spec is None else count("levels", spec)
    lo, hi = _core.finite_range(values, "log" if log else "linear") or (0.1**log, 1.0)
    if not math.isfinite(hi - lo):
        raise ValueError(f"no contour levels fit values from {lo:g} to {hi:g}")
    if hi <= lo:
        return [lo, lo + max(1.0, abs(lo) * 1e-6)] if filled else []
    lattice = _log_lattice(lo, hi, n) if log else _lattice(lo, hi, n)
    return lattice if filled else [v for v in lattice if lo < v < hi]


# -- streamlines -----------------------------------------------------------------


def streamlines(
    xc: Sequence[float],
    yc: Sequence[float],
    u: list[list[float]],
    v: list[list[float]],
    density: float = 1.0,
    max_length: float = 4.0,
) -> Iterator[tuple[list[float], list[float]]]:
    """Trace streamlines of ``(u, v)`` over the grid ``(xc, yc)``, yielding
    ``(xs, ys)`` in data coordinates.

    RK4 along the field's direction, in steps of a quarter of the cell they start
    from (or less, where a cell is so large that curves would look angular), so an
    uneven grid costs no accuracy. Lines are seeded on a lattice; an
    occupancy mask stops them entering squares already covered.
    """
    h, w = len(u), len(u[0]) if u else 0
    if h < 2 or w < 2:
        return
    if xc[-1] < xc[0]:
        xc, u, v = xc[::-1], [r[::-1] for r in u], [r[::-1] for r in v]
    if yc[-1] < yc[0]:
        yc, u, v = yc[::-1], u[::-1], v[::-1]
    x0, y0, wx, wy = xc[0], yc[0], xc[-1] - xc[0], yc[-1] - yc[0]
    # Slower than this, the field counts as standing still.
    still = 1e-12 * max(
        (
            abs(t) * (n - 1) / size
            for g, n, size in ((u, w, wx), (v, h, wy))
            for r in g
            for t in r
            if math.isfinite(t)
        ),
        default=0.0,
    )

    def inside(x: float, y: float) -> bool:
        return xc[0] <= x <= xc[-1] and yc[0] <= y <= yc[-1]

    def locate(x: float, y: float) -> tuple[int, int]:
        return (
            min(bisect.bisect_right(yc, y) - 1, h - 2),
            min(bisect.bisect_right(xc, x) - 1, w - 2),
        )

    def heading(x: float, y: float, dx: float, dy: float) -> tuple[float, float] | None:
        """The way the field points, one cell of ``dx`` by ``dy`` long."""
        if not inside(x, y):
            return None
        r, c = locate(x, y)
        tr, tc = (y - yc[r]) / (yc[r + 1] - yc[r]), (x - xc[c]) / (xc[c + 1] - xc[c])

        def sample(g: list[list[float]]) -> float:
            top = g[r][c] + (g[r][c + 1] - g[r][c]) * tc
            bot = g[r + 1][c] + (g[r + 1][c + 1] - g[r + 1][c]) * tc
            return top + (bot - top) * tr

        uu, vv = sample(u), sample(v)
        speed = math.hypot(uu / dx, vv / dy)
        return (uu / speed, vv / speed) if still < speed < math.inf else None

    ds = 0.25
    nm = max(2, round(25 * density))
    mask = [[False] * nm for _ in range(nm)]

    def square(x: float, y: float) -> tuple[int, int]:
        return min(nm - 1, int((y - y0) / wy * nm)), min(nm - 1, int((x - x0) / wx * nm))

    def step(x: float, y: float, sign: float) -> tuple[float, float] | None:
        r, c = locate(x, y)
        cell = min(xc[c + 1] - xc[c], wx / 24), min(yc[r + 1] - yc[r], wy / 24)
        s = sign * ds
        k1 = heading(x, y, *cell)
        k2 = k1 and heading(x + s / 2 * k1[0], y + s / 2 * k1[1], *cell)
        k3 = k2 and heading(x + s / 2 * k2[0], y + s / 2 * k2[1], *cell)
        k4 = k3 and heading(x + s * k3[0], y + s * k3[1], *cell)
        if not (k1 and k2 and k3 and k4):
            return None
        return (
            x + s / 6 * (k1[0] + 2 * k2[0] + 2 * k3[0] + k4[0]),
            y + s / 6 * (k1[1] + 2 * k2[1] + 2 * k3[1] + k4[1]),
        )

    max_steps = max(1, int(max_length * max(h, w, 25) / ds))

    def trace(x: float, y: float, sign: float) -> list[tuple[float, float]]:
        pts, home = [(x, y)], square(x, y)
        for _ in range(max_steps):
            nxt = step(x, y, sign)
            if nxt is None or not inside(*nxt):
                break
            x, y = nxt
            here = square(x, y)
            if here != home:
                if mask[here[0]][here[1]]:
                    break
                mask[here[0]][here[1]] = True
                home = here
            pts.append((x, y))
        return pts

    for i in range(nm):
        for j in range(nm):
            if mask[i][j]:
                continue
            x, y = x0 + (j + 0.5) / nm * wx, y0 + (i + 0.5) / nm * wy
            if heading(x, y, wx, wy) is None:
                continue
            mask[i][j] = True
            path = trace(x, y, -1.0)[::-1] + trace(x, y, 1.0)[1:]
            if len(path) >= 2:
                yield [p[0] for p in path], [p[1] for p in path]
