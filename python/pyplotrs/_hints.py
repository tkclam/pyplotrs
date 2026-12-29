"""What to use instead of a name that does not exist here: matplotlib's name for
something, or a typo.

Hints are written as code where they can be: ``set(xlabel=...)`` is a method of
the object at hand, ``Axes.text(...)``, ``Figure.save(path)`` and
``pp.subplots()`` are what they say. ``tests/test_api.py`` checks every call in
every hint against the real signatures.
"""

from __future__ import annotations

import difflib
import functools
import inspect
from collections.abc import Callable, Collection, Iterable
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar

F = TypeVar("F", bound=Callable[..., Any])
C = TypeVar("C", bound=type)

# -- attributes and methods --------------------------------------------------------

_NEW = "make a new figure with pp.subplots()"
_AUTO = "the layout is automatic"
_SHOW = (
    "a figure shows itself as the last line of a notebook cell; "
    "in a script, write it with Figure.save(path)"
)
_SPINES = (
    "choose them with pp.set_theme(spines=('left', 'bottom')), or hide all with set(frame=False)"
)
_COMPUTE = "pyplotrs only plots: compute it first, then use"

_ALL_AXES = {
    "savefig": "use Figure.save(path)",
    "show": _SHOW,
    "colorbar": "use Figure.colorbar(mark)",
    "suptitle": "use Figure.suptitle(text)",
    "tight_layout": _AUTO,
    "cla": _NEW,
    "clear": _NEW,
    "get_figure": "it is the attribute figure",
    "get_legend_handles_labels": "legend() lists every mark that has a label",
    "get_legend": "legend() lists every mark that has a label",
    "get_children": "the marks are in artists",
    "get_lines": "the marks are in artists",
    "lines": "the marks are in artists",
    "patches": "the marks are in artists",
    "collections": "the marks are in artists",
    "containers": "the marks are in artists",
    "images": "the marks are in artists",
    "texts": "the marks are in artists",
    "set_facecolor": "use pp.set_theme(axes_facecolor=...)",
    "set_prop_cycle": "use pp.set_theme(palette=[...])",
    "tick_params": "use pp.set_theme(tick_direction=..., tick_length=..., tick_label_size=...)",
    "relim": "limits follow the data",
    "autoscale_view": "limits follow the data",
}

AXES = {
    **_ALL_AXES,
    "plot": "use line() for lines and scatter() for markers",
    "plot_date": "use line(), which takes dates",
    "semilogx": "use line() and set(xscale='log')",
    "semilogy": "use line() and set(yscale='log')",
    "loglog": "use line() and set(xscale='log', yscale='log')",
    "invert_xaxis": "use set(xinverted=True)",
    "invert_yaxis": "use set(yinverted=True)",
    "margins": "use set(margin=...)",
    "autoscale": "use set(xlim=None, ylim=None)",
    "set_axis_off": "use set(frame=False)",
    "set_axis_on": "use set(frame=True)",
    "spines": _SPINES,
    "minorticks_on": "use set(xminor=5, yminor=5)",
    "minorticks_off": "use set(xminor=0, yminor=0)",
    "ticklabel_format": "use set(xformatter=..., yformatter=...)",
    "locator_params": "use set(xticks=[...], yticks=[...])",
    "get_xaxis": "it is the attribute xaxis",
    "get_yaxis": "it is the attribute yaxis",
    "set_xbound": "use set(xlim=(lo, hi))",
    "set_ybound": "use set(ylim=(lo, hi))",
    "get_xbound": "use get_xlim()",
    "get_ybound": "use get_ylim()",
    "set_box_aspect": "use pp.subplots(figsize=...) for the shape of the page",
    "get_position": _AUTO,
    "set_position": "use Figure.add_axes(row, col) or inset_axes((x, y, width, height))",
    "transAxes": "use text(x, y, text, coords='axes') for fractions of the plot area",
    "transData": "data coordinates are the default",
    "add_patch": "use rectangle(), circle(), ellipse() or polygon()",
    "add_line": "use line()",
    "add_collection": "use the plotting methods, such as polygon() and hlines()",
    "add_artist": "use the plotting methods, such as polygon() and text()",
    "fill": "use polygon(points), or fill_between() for the area under a curve",
    "matshow": "use imshow()",
    "pcolor": "use pcolormesh()",
    "pcolorfast": "use pcolormesh() or imshow()",
    "spy": "use imshow()",
    "violin": "use violinplot()",
    "bxp": "use boxplot()",
    "broken_barh": "use barh(y, width, left=...)",
    "table": "use text(x, y, text)",
    "bar_label": "use text(x, y, text) for each bar",
    "clabel": "use contour(Z, labels=True)",
    "stripplot": "use swarmplot()",
    "beeswarm": "use swarmplot()",
    "tricontour": "interpolate to a grid, then use contour()",
    "tricontourf": "interpolate to a grid, then use contourf()",
    "tripcolor": "interpolate to a grid, then use pcolormesh()",
    "barbs": "use quiver()",
    "quiverkey": "use text(x, y, text) beside an arrow()",
    "ecdf": f"{_COMPUTE} step()",
    "acorr": f"{_COMPUTE} stem()",
    "xcorr": f"{_COMPUTE} stem()",
    "psd": f"{_COMPUTE} line()",
    "csd": f"{_COMPUTE} line()",
    "cohere": f"{_COMPUTE} line()",
    "magnitude_spectrum": f"{_COMPUTE} line()",
    "specgram": f"{_COMPUTE} imshow()",
    "label_outer": "leave out the labels of the inner axes",
    "sharex": "use pp.subplots(sharex=True)",
    "sharey": "use pp.subplots(sharey=True)",
    "indicate_inset": "use inset_axes(bounds, zoom=True)",
    "indicate_inset_zoom": "use inset_axes(bounds, zoom=True)",
}

AXES3D = {
    **_ALL_AXES,
    "plot": "use line(x, y, z) for lines and scatter(x, y, z) for markers",
    "plot3D": "use line(x, y, z)",
    "scatter3D": "use scatter(x, y, z)",
    "plot_surface": "use surface(x, y, z)",
    "plot_wireframe": "use wireframe(x, y, z)",
    "plot_trisurf": "interpolate to a grid, then use surface(x, y, z)",
    "bar": "use bar3d(x, y, z, dx, dy, dz)",
    "view_init": "use set(elev=..., azim=...)",
    "grid": "3D axes always have a grid",
    "set_proj_type": "the projection is always orthographic",
    "set_box_aspect": "use set(aspect=(x, y, z))",
}

POLAR = {
    **_ALL_AXES,
    "plot": "use line() for lines and scatter() for markers",
    "fill_between": "use fill(theta, r)",
    "grid": "use set(rticks=[...], thetagrids=[...]) to place the grid lines",
    "set_theta_zero_location": "use set(theta_zero='N')",
    "set_theta_offset": "use set(theta_zero=...)",
    "set_rlim": "use set(rmin=..., rmax=...)",
    "set_ylim": "use set(rmin=..., rmax=...)",
    "set_rgrids": "use set(rticks=[...])",
    "set_yticks": "use set(rticks=[...])",
    "set_xticks": "use set(thetagrids=[...]), in degrees",
    "set_thetagrids": "use set(thetagrids=[...], thetalabels=[...])",
    "set_xticklabels": "use set(thetalabels=[...])",
    "set_rlabel_position": "use set(rlabel_angle=...)",
    "get_ylim": "use get_rlim()",
    "get_rmax": "use get_rlim()",
    "get_rmin": "use get_rlim()",
}

FIGURE = {
    "savefig": "use save(path)",
    "show": _SHOW,
    "tight_layout": _AUTO,
    "set_tight_layout": _AUTO,
    "set_layout_engine": _AUTO,
    "align_labels": _AUTO,
    "align_xlabels": _AUTO,
    "align_ylabels": _AUTO,
    "subplots_adjust": f"{_AUTO}; pp.subplots(width_ratios=..., height_ratios=...) sizes the plots",
    "add_subplot": "use add_axes(row, col) or pp.subplots(nrows, ncols)",
    "add_gridspec": "use pp.figure(nrows=..., ncols=...) and add_axes(row, col)",
    "subplots": "use pp.subplots(nrows, ncols)",
    "subplot_mosaic": "use pp.subplot_mosaic(layout)",
    "gca": "keep the axes that pp.subplots() returns; all of them are in axes",
    "get_axes": "all of them are in axes",
    "delaxes": _NEW,
    "clf": _NEW,
    "clear": _NEW,
    "close": "there is nothing to close",
    "text": "use Axes.text(x, y, text, coords='axes')",
    "supxlabel": "use Axes.set(xlabel=...) on the axes at the bottom",
    "supylabel": "use Axes.set(ylabel=...) on the axes at the left",
    "autofmt_xdate": "use Axes.set(xtickrotation=45)",
    "set_size_inches": "use pp.subplots(figsize=..., units='in')",
    "set_figwidth": "use pp.subplots(figsize=...)",
    "set_figheight": "use pp.subplots(figsize=...)",
    "get_size_inches": "the attribute size is in points, 72 to the inch",
    "set_dpi": "use save(path, dpi=...)",
    "dpi": "use save(path, dpi=...)",
    "set_facecolor": "use pp.set_theme(figure_facecolor=...)",
    "patch": "use pp.set_theme(figure_facecolor=...)",
    "canvas": "use to_bytes('png') for the image",
}

_AXES_FIRST = "start with fig, ax = pp.subplots(), then use"

MODULE = {
    "plot": f"{_AXES_FIRST} Axes.line(x, y)",
    "savefig": "use Figure.save(path)",
    "show": _SHOW,
    "ion": _SHOW,
    "ioff": _SHOW,
    "draw": _SHOW,
    "pause": "use pp.animate(render, frames)",
    "FuncAnimation": "use pp.animate(render, frames)",
    "close": "there is nothing to close: a figure is an ordinary object",
    "clf": _NEW,
    "cla": _NEW,
    "gca": "keep the axes that pp.subplots() returns",
    "gcf": "keep the figure that pp.subplots() returns",
    "sca": "call the methods of the axes itself",
    "subplot": "use pp.subplots(nrows, ncols), which returns all the axes",
    "subplot2grid": "use pp.figure(nrows=..., ncols=...) and Figure.add_axes(row, col)",
    "GridSpec": "use pp.figure(nrows=..., ncols=...) and Figure.add_axes(row, col)",
    "colorbar": "use Figure.colorbar(mark)",
    "suptitle": "use Figure.suptitle(text)",
    "figtext": "use Axes.text(x, y, text, coords='axes')",
    "figlegend": "use Figure.legend()",
    "tight_layout": _AUTO,
    "subplots_adjust": FIGURE["subplots_adjust"],
    "rcParams": "use pp.set_theme(font_family=..., line_width=...)",
    "rc": "use pp.set_theme(font_family=..., line_width=...)",
    "rc_context": "use pp.theme_context(line_width=...)",
    "rcdefaults": "use pp.set_theme()",
    "style": "use pp.set_theme('dark') or pp.subplots(theme='dark')",
    "cycler": "use pp.set_theme(palette=[...])",
    "cm": "use pp.colormaps.get('viridis')",
    "get_cmap": "use pp.colormaps.get('viridis')",
    "Normalize": "use pp.norms.Norm(vmin, vmax)",
    "LogNorm": "use pp.norms.LogNorm(vmin, vmax)",
    "TwoSlopeNorm": "use pp.norms.TwoSlopeNorm(0)",
    "BoundaryNorm": "use pp.norms.BoundaryNorm([...])",
    "ListedColormap": "use pp.Colormap.from_colors([...])",
    "LinearSegmentedColormap": "use pp.Colormap.from_colors([...])",
    "imread": "read images with a package such as Pillow, then use Axes.imshow(image)",
    "use": "there are no backends",
    "switch_backend": "there are no backends",
}

MARK = {
    "set_data": "assign to its columns, xs and ys",
    "set_xdata": "assign to its column xs",
    "set_ydata": "assign to its column ys",
    "get_data": "its columns are xs and ys",
    "get_xdata": "its column is xs",
    "get_ydata": "its column is ys",
    "set_offsets": "assign to its columns, xs and ys",
    "set_array": "assign to values",
    "set_visible": "take it off with remove()",
    "set_clim": "assign to norm",
    "colorbar": "use Figure.colorbar(mark)",
}

# -- options -----------------------------------------------------------------------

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
    "fontweight": ("weight",),
    "fontstyle": ("style",),
    "horizontalalignment": ("ha",),
    "verticalalignment": ("va",),
    "vert": ("orientation",),
    "widths": ("width",),
    "lineoffsets": ("lineoffset",),
    "linelengths": ("linelength",),
    "baseline": ("bottom",),
    "ncol": ("ncols",),
    "columns": ("ncols",),
    "format": ("formatter",),
    "sym": ("showfliers",),
    "bw_method": ("bandwidth",),
    "font_size": ("tick_label_size",),
    "colormap": ("cmap",),
}

#: Options with no counterpart by another name.
NOTES = {
    "rasterized": "set it on the mark, mark.rasterized = True",
    "path_effects": "Axes.text(x, y, text, halo='w') draws a band around the letters",
    "fmt": "use linestyle=, marker= and color= instead of a format string",
    "cax": "Figure.colorbar(mark, ax=[...]) puts it beside those axes",
    "bbox_inches": "the page is saved whole; choose its size with pp.subplots(figsize=...)",
    "pad_inches": "the page is saved whole; choose its size with pp.subplots(figsize=...)",
    "layout": _AUTO,
    "constrained_layout": _AUTO,
    "tight_layout": _AUTO,
    "dpi": "use Figure.save(path, dpi=...)",
    "facecolor": "use pp.set_theme(figure_facecolor=...)",
    "subplot_kw": "use projection=",
    "gridspec_kw": "use width_ratios= and height_ratios=",
    "polar": "use projection='polar'",
    "fontname": "use pp.set_theme(font_family=...)",
    "fontfamily": "use pp.set_theme(font_family=...)",
    "family": "use pp.set_theme(font_family=...)",
    "transform": "Axes.text(x, y, text, coords='axes') takes fractions of the plot area",
    "arrowprops": "the arrow follows the theme; arrow=False leaves it out",
    "bbox": "pp.mark(text) puts a panel behind text",
    "labels": "groups are named by a dict, {name: values, ...}, and bars by strings as x",
    "tick_labels": "groups are named by a dict, {name: values, ...}, and bars by strings as x",
    "patch_artist": "boxes are always filled",
    "bbox_to_anchor": "use loc='outside right', or Figure.legend() for a legend beside all plots",
    "handles": "a legend lists every mark that has a label",
    "log": "use Axes.set(yscale='log')",
    "align": "bars are centered on their positions",
    "shading": "a mesh takes the edges of its cells or their centers",
    "drawstyle": "use Axes.step(x, y)",
    "ds": "use Axes.step(x, y)",
}


def _public(obj: Any) -> list[str]:
    return [n for n in dir(obj) if n[:1] != "_"]


def suggest(name: str, names: Collection[str]) -> str | None:
    """The one of ``names`` that was meant by ``name``, if any."""
    ours = next((n for n in OPTIONS.get(name, ()) if n in names), None)
    return ours or next(iter(difflib.get_close_matches(name, names, 1, 0.7)), None)


def _settings(cls: Any) -> Collection[str]:
    """The options of the ``set`` method of a class."""
    return list(inspect.signature(cls.set).parameters)[1:]


def no_attribute(owner: type, name: str, hints: dict[str, str]) -> str:
    """What to say when ``name`` is looked up on an ``owner`` that lacks it."""
    text = f"{owner.__name__} has no attribute {name!r}"
    if name in hints:
        return f"{text}; {hints[name]}"
    option = name.removeprefix("set_")
    if option in _settings(owner):
        return f"{text}; use set({option}=...)"
    from .axes import Axes, AxesBase

    if issubclass(owner, AxesBase) and (
        name in AXES or hasattr(Axes, name) or option in _settings(Axes)
    ):
        return f"{text}; only 2D axes have it"
    meant = suggest(name, _public(owner))
    return f"{text}; did you mean {meant!r}?" if meant else text


def no_module_attribute(name: str, names: Iterable[str]) -> str:
    """What to say when ``pp.name`` does not exist."""
    from .axes import Axes

    text = f"pyplotrs has no attribute {name!r}"
    if name in MODULE:
        return f"{text}; {MODULE[name]}"
    if name in _settings(Axes):
        return f"{text}; {_AXES_FIRST} Axes.set({name}=...)"
    if callable(getattr(Axes, name, None)):
        return f"{text}; {_AXES_FIRST} Axes.{name}()"
    if name in AXES:
        return f"{text}; on an axes, {AXES[name]}"
    meant = suggest(name, list(names))
    return f"{text}; did you mean {meant!r}?" if meant else text


def _misuse(f: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> str | None:
    """What is wrong with the arguments of a call that Python refused."""
    params = {k: p for k, p in inspect.signature(f).parameters.items() if k != "self"}
    by_name = [k for k, p in params.items() if p.kind is p.KEYWORD_ONLY]
    unknown = next((k for k in kwargs if k not in params), None)
    if unknown is not None:
        text = f"has no option {unknown!r}"
        ours = next((n for n in OPTIONS.get(unknown, ()) if n in params), None)
        if ours is None and unknown not in NOTES:
            owner = type(args[0]) if args else None
            if f.__name__ != "set" and hasattr(owner, "set") and unknown in _settings(owner):
                return f"{text}; use set({unknown}=...)"
            ours = suggest(unknown, params)
        if ours is not None:
            return f"{text}; did you mean {ours!r}?"
        return (
            f"{text}; {NOTES[unknown]}"
            if unknown in NOTES
            else f"{text}; it has {', '.join(params)}"
        )
    first = [k for k, p in params.items() if p.kind is p.POSITIONAL_OR_KEYWORD]
    if by_name and len(args) - ("self" in inspect.signature(f).parameters) > len(first):
        return (
            f"takes {', '.join(first) or 'nothing'}, and then options by name: {', '.join(by_name)}"
        )
    return None


def explain(f: F) -> F:
    """Make a refused call say which option was meant."""

    @functools.wraps(f)
    def call(*args: Any, **kwargs: Any) -> Any:
        try:
            return f(*args, **kwargs)
        except TypeError as err:
            # Set if ``f`` passed its options on to a method that refused them.
            problem = getattr(err, "problem", None)
            if problem is None and err.__traceback__ and err.__traceback__.tb_next is None:
                problem = _misuse(f, args, kwargs)  # ``f`` never began
            if problem is None:
                raise
            refused = TypeError(f"{f.__name__}() {problem}")
            refused.problem = problem  # type: ignore[attr-defined]
            raise refused from None

    return call  # type: ignore[return-value]


def explained(cls: C) -> C:
    """`explain` for every public method of a class."""
    for name, f in list(vars(cls).items()):
        if name[:1] != "_" and inspect.isfunction(f):
            setattr(cls, name, explain(f))
    return cls


class Strict:
    """An object with a fixed set of public attributes, so that a misspelled
    one, or one that is set by a method, cannot pass unnoticed."""

    #: The attributes users may assign.
    _ATTRIBUTES: ClassVar[frozenset[str]] = frozenset()
    #: What to use instead of names that are not there.
    _HINTS: ClassVar[dict[str, str]] = {}

    if not TYPE_CHECKING:  # so that a type checker still finds a typo

        def __getattr__(self, name: str) -> Any:
            if name[:1] == "_":
                raise AttributeError(f"{type(self).__name__!r} object has no attribute {name!r}")
            raise AttributeError(no_attribute(type(self), name, self._HINTS))

        def __setattr__(self, name: str, value: Any) -> None:
            if name[:1] != "_" and name not in self._ATTRIBUTES:
                text = f"{type(self).__name__} has no attribute {name!r}"
                if name in _settings(type(self)):
                    raise AttributeError(f"{text}; use set({name}=...)")
                meant = suggest(name, sorted(self._ATTRIBUTES))
                raise AttributeError(f"{text}; did you mean {meant!r}?" if meant else text)
            object.__setattr__(self, name, value)
