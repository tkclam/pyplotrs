"""What to use instead of a name that does not exist here: matplotlib's name for
something, or a typo."""

from __future__ import annotations

import difflib
import inspect
from collections.abc import Collection
from typing import Any, ClassVar

#: Our names for an option, in order of preference; the first one that the
#: method or mark at hand has is suggested.
OPTIONS: dict[str, tuple[str, ...]] = {
    "lw": ("linewidth", "edgewidth"),
    "linewidths": ("linewidth", "edgewidth"),
    "linewidth": ("edgewidth",),
    "elinewidth": ("linewidth",),
    "ls": ("linestyle",),
    "linestyles": ("linestyle",),
    "c": ("color",),
    "colors": ("color",),
    "facecolor": ("color",),
    "facecolors": ("color",),
    "fc": ("color",),
    "ecolor": ("color",),
    "ec": ("edgecolor",),
    "edgecolors": ("edgecolor",),
    "markeredgecolor": ("edgecolor",),
    "mec": ("edgecolor",),
    "markeredgewidth": ("edgewidth",),
    "mew": ("edgewidth",),
    "markerfacecolor": ("color",),
    "mfc": ("color",),
    "ms": ("markersize", "size"),
    "markersize": ("size",),
    "s": ("size", "text"),
    "size": ("markersize", "fontsize"),
    "opacity": ("alpha",),
}


def suggest(name: str, names: Collection[str]) -> str | None:
    """The one of ``names`` that was meant by ``name``, if any."""
    ours = next((n for n in OPTIONS.get(name, ()) if n in names), None)
    return ours or next(iter(difflib.get_close_matches(name, names, 1, 0.7)), None)


class Strict:
    """An object with a fixed set of public attributes, so that a misspelled
    one, or one that is set by a method, cannot pass unnoticed."""

    #: The attributes users may assign.
    _ATTRIBUTES: ClassVar[frozenset[str]] = frozenset()

    def __setattr__(self, name: str, value: Any) -> None:
        if name[:1] != "_" and name not in self._ATTRIBUTES:
            text = f"{type(self).__name__} has no attribute {name!r}"
            if name in inspect.signature(getattr(self, "set")).parameters:  # noqa: B009
                raise AttributeError(f"{text}; use set({name}=...)")
            meant = suggest(name, sorted(self._ATTRIBUTES))
            raise AttributeError(f"{text}; did you mean {meant!r}?" if meant else text)
        object.__setattr__(self, name, value)
