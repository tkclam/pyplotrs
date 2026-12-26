//! Python bindings for the pyplotrs engine, imported as `pyplotrs._core`.
//!
//! Keep `python/pyplotrs/_core.pyi` in step with this crate.

mod convert;
mod scene;

use std::collections::BTreeSet;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use pyplotrs_engine::geometry::Scale;
use pyplotrs_engine::kernels::Bins;
use pyplotrs_engine::render::raster;
use pyplotrs_engine::{bidi, color, contour, fields, fonts, kernels, threed};

use convert::{Bytes, Column, F64s, Transform, f64_bytes, mapper, ranges, value_err};
use scene::Scene;

/// `(min, max)` of the finite values that `scale` can place (positive values
/// for `"log"`), or `None` if there are none.
#[pyfunction]
#[pyo3(signature = (values, scale="linear"))]
fn finite_range(py: Python<'_>, values: Column, scale: &str) -> PyResult<Option<(f64, f64)>> {
    let scale = Scale::parse(scale).map_err(value_err)?;
    Ok(ranges(py, [&values], [scale])?.map(|[r]| r))
}

/// The largest finite `ys[i]` with `xs[i]` in `lo..=hi`, or `None`.
#[pyfunction]
fn peak(xs: F64s, ys: F64s, lo: f64, hi: f64) -> Option<f64> {
    kernels::peak(&xs, &ys, lo, hi)
}

/// A number of equal bins, or the edges between bins.
#[derive(FromPyObject)]
enum BinArg {
    Even(usize),
    Edges(F64s),
}

impl From<BinArg> for Bins {
    fn from(bins: BinArg) -> Bins {
        match bins {
            BinArg::Even(n) => Bins::Even(n),
            BinArg::Edges(e) => Bins::Edges(e.0),
        }
    }
}

/// The edges of `bins`, a number of equal bins from `lo` to `hi` or edges.
#[pyfunction]
fn bin_edges(bins: BinArg, lo: f64, hi: f64) -> PyResult<Vec<f64>> {
    Bins::from(bins).edges((lo, hi)).map_err(value_err)
}

/// `(edges, counts)` as `numpy.histogram` gives them. `range` places a number
/// of equal bins; without it they span the finite values. `weights` has how much
/// each value counts.
#[pyfunction]
#[pyo3(signature = (values, bins, range=None, density=false, weights=None))]
fn histogram(
    py: Python<'_>,
    values: F64s,
    bins: BinArg,
    range: Option<(f64, f64)>,
    density: bool,
    weights: Option<F64s>,
) -> PyResult<(Vec<f64>, Vec<f64>)> {
    let bins = bins.into();
    py.detach(|| kernels::histogram(&values, &bins, range, density, weights.as_deref()))
        .map_err(value_err)
}

/// How far aside each point of a line goes, so that points of this size do not cover
/// each other.
#[pyfunction]
fn swarm(py: Python<'_>, at: F64s, size: f64, room: f64) -> Vec<f64> {
    py.detach(|| kernels::swarm(&at, size, room))
}

/// How many equal bins suit these values, as `numpy.histogram(bins="auto")` has it.
#[pyfunction]
#[pyo3(signature = (values, range=None))]
fn auto_bins(py: Python<'_>, values: F64s, range: Option<(f64, f64)>) -> usize {
    py.detach(|| kernels::auto_bins(&values, range))
}

/// Row-major counts of points, a row per y bin. Each axis takes a number of
/// equal bins over its range, or edges.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn hist2d(
    py: Python<'_>,
    xs: F64s,
    ys: F64s,
    xbins: BinArg,
    ybins: BinArg,
    xlo: f64,
    xhi: f64,
    ylo: f64,
    yhi: f64,
) -> PyResult<Vec<f64>> {
    let (xbins, ybins) = (Bins::from(xbins), Bins::from(ybins));
    py.detach(|| {
        let (xe, ye) = (xbins.edges((xlo, xhi))?, ybins.edges((ylo, yhi))?);
        kernels::hist2d(&xs, &ys, &xe, &ye)
    })
    .map_err(value_err)
}

/// Gaussian kernel density of `samples` evaluated at `grid`.
#[pyfunction]
fn gaussian_kde(py: Python<'_>, samples: F64s, grid: F64s, bandwidth: f64) -> Vec<f64> {
    py.detach(|| kernels::gaussian_kde(&samples, &grid, bandwidth))
}

/// `(q1, median, q3, low whisker, high whisker, fliers)` of the finite `values`, or
/// `None` if there are none.
#[pyfunction]
#[allow(clippy::type_complexity)]
fn box_stats(
    py: Python<'_>,
    values: F64s,
    whis: f64,
) -> Option<(f64, f64, f64, f64, f64, Vec<f64>)> {
    let s = py.detach(|| kernels::box_stats(&values, whis))?;
    Some((s.q1, s.median, s.q3, s.whiskers.0, s.whiskers.1, s.fliers))
}

/// `((xmin, xmax), (ymin, ymax))` of the points that the two scales can place.
#[pyfunction]
#[allow(clippy::type_complexity)]
#[pyo3(signature = (xs, ys, xscale="linear", yscale="linear"))]
fn point_ranges(
    py: Python<'_>,
    xs: Column,
    ys: Column,
    xscale: &str,
    yscale: &str,
) -> PyResult<Option<((f64, f64), (f64, f64))>> {
    let scale = |code| Scale::parse(code).map_err(value_err);
    let scales = [scale(xscale)?, scale(yscale)?];
    Ok(ranges(py, [&xs, &ys], scales)?.map(|[x, y]| (x, y)))
}

/// `([(x, y, count), ...], column_pitch, row_pitch)` of the hexagonal bins
/// holding at least `mincount` points.
#[pyfunction]
#[allow(clippy::type_complexity)]
fn hexbin(
    py: Python<'_>,
    xs: F64s,
    ys: F64s,
    gridsize: usize,
    mincount: f64,
) -> PyResult<(Vec<(f64, f64, f64)>, f64, f64)> {
    py.detach(|| kernels::hexbin(&xs, &ys, gridsize, mincount))
        .map_err(value_err)
}

/// The one row of x and one column of y that a plain grid of `h x w` points
/// repeats, as float64 bytes, or `None` for a curvilinear grid.
#[pyfunction]
#[allow(clippy::type_complexity)]
fn grid_axes<'py>(
    py: Python<'py>,
    xs: F64s,
    ys: F64s,
    w: usize,
) -> Option<(Bound<'py, PyBytes>, Bound<'py, PyBytes>)> {
    let (x, y) = py.detach(|| fields::grid_axes(&xs, &ys, w))?;
    Some((f64_bytes(py, &x), f64_bytes(py, &y)))
}

/// `a + k * b`, value by value, as float64 bytes.
#[pyfunction]
fn add<'py>(py: Python<'py>, a: F64s, b: F64s, k: f64) -> PyResult<Bound<'py, PyBytes>> {
    if a.len() != b.len() {
        return Err(PyValueError::new_err("columns of different lengths"));
    }
    let sum: Vec<f64> = a.iter().zip(b.iter()).map(|(a, b)| a + k * b).collect();
    Ok(f64_bytes(py, &sum))
}

/// x and y of points at angles `theta` and radii `r` around a center where the
/// radius is `rmin`, as float64 bytes. Radii below that become `inside`.
#[pyfunction]
fn polar<'py>(
    py: Python<'py>,
    theta: F64s,
    r: F64s,
    turn: (f64, f64),
    rmin: f64,
    inside: f64,
) -> (Bound<'py, PyBytes>, Bound<'py, PyBytes>) {
    let (x, y) = py.detach(|| kernels::polar(&theta, &r, turn, rmin, inside));
    (f64_bytes(py, &x), f64_bytes(py, &y))
}

/// The range covered by mesh cells around `centers`, `width` to a row, on a
/// `scale`, in that scale's units.
#[pyfunction]
fn cell_span(centers: F64s, width: usize, scale: &str) -> PyResult<Option<(f64, f64)>> {
    let scale = Scale::parse(scale).map_err(value_err)?;
    Ok(fields::cell_span(&centers, width, scale))
}

/// The contour lines of each level of a row-major `w x h` grid, as `(xs, ys)`
/// float64 bytes with NaN between lines. `xs` and `ys` hold a coordinate per
/// column and row, or per value.
#[pyfunction]
#[allow(clippy::type_complexity)]
fn contour_lines<'py>(
    py: Python<'py>,
    values: F64s,
    w: usize,
    h: usize,
    xs: F64s,
    ys: F64s,
    levels: F64s,
) -> PyResult<Vec<(Bound<'py, PyBytes>, Bound<'py, PyBytes>)>> {
    let lines = py
        .detach(|| {
            let field = contour::Field::new(&values, w, h, &xs, &ys)?;
            contour::contour_lines(&field, &levels)
        })
        .map_err(value_err)?;
    let bytes = |(x, y): (Vec<f64>, Vec<f64>)| (f64_bytes(py, &x), f64_bytes(py, &y));
    Ok(lines.into_iter().map(bytes).collect())
}

/// One RGBA quadruple per value (flat bytes) through `norm` and a 256-entry
/// RGBA `lut`. Non-finite values come out transparent.
#[pyfunction]
#[pyo3(signature = (values, lut, vmin, vmax, norm="linear"))]
fn map_colors<'py>(
    py: Python<'py>,
    values: F64s,
    lut: Bytes,
    vmin: f64,
    vmax: f64,
    norm: &str,
) -> PyResult<Bound<'py, PyBytes>> {
    let mapper = mapper(&lut, vmin, vmax, norm)?;
    let out = py.detach(|| kernels::map_colors(&values, &mapper));
    Ok(PyBytes::new(py, &out))
}

/// The entry of a 256-entry color table at the position `t` in `0..=1`.
#[pyfunction]
fn color_index(t: f64) -> usize {
    kernels::color_index(t as f32)
}

fn table_bytes(table: color::Table) -> Vec<u8> {
    table.iter().flatten().copied().collect()
}

/// A built-in colormap's 256 RGB entries as 768 bytes, or `None`.
#[pyfunction]
fn colormap_table(py: Python<'_>, name: &str) -> Option<Py<PyBytes>> {
    color::colormap_table(name).map(|t| PyBytes::new(py, &table_bytes(t)).unbind())
}

/// 256 RGB entries (768 bytes) interpolated between `(position, rgb)` stops in
/// `space` (`"oklab"`, `"lab"`, `"linear"` or `"srgb"`).
#[pyfunction]
fn colormap_from_stops<'py>(
    py: Python<'py>,
    stops: Vec<(f64, (u8, u8, u8))>,
    space: &str,
) -> PyResult<Bound<'py, PyBytes>> {
    if color::InterpSpace::parse(space).is_none() {
        return Err(PyValueError::new_err(format!(
            "unknown color space {space:?}"
        )));
    }
    let stops: Vec<(f64, [u8; 3])> = stops
        .into_iter()
        .map(|(p, (r, g, b))| (p, [r, g, b]))
        .collect();
    Ok(PyBytes::new(
        py,
        &table_bytes(color::colormap_table_from_stops(&stops, space)),
    ))
}

/// A built-in categorical palette's colors, or `None`.
#[pyfunction]
fn palette(name: &str) -> Option<Vec<(u8, u8, u8)>> {
    color::categorical_palette(name).map(|c| c.iter().map(|&[r, g, b]| (r, g, b)).collect())
}

/// Names of built-in colormaps, optionally only one category.
#[pyfunction]
#[pyo3(signature = (category=None))]
fn colormap_names(category: Option<&str>) -> Vec<&'static str> {
    color::list_colormaps(category)
}

/// Names of built-in categorical palettes.
#[pyfunction]
fn palette_names() -> Vec<&'static str> {
    color::list_palettes()
}

/// How far right and up a box with these sides, centered on the origin, reaches
/// when seen from `(elev, azim)` degrees.
#[pyfunction]
fn box_reach(elev: f64, azim: f64, sides: (f64, f64, f64)) -> (f64, f64) {
    threed::box_reach(&threed::Camera3D::new(elev, azim), sides)
}

fn frames<'py>(
    py: Python<'py>,
    scenes: &[Py<Scene>],
) -> PyResult<Vec<pyplotrs_engine::scene::Scene>> {
    if scenes.is_empty() {
        return Err(PyValueError::new_err(
            "an animation needs at least one frame",
        ));
    }
    Ok(scenes
        .iter()
        .map(|s| s.borrow(py).with_scene(Clone::clone))
        .collect())
}

/// An animated GIF of `scenes`, each shown `delay_cs` hundredths of a second.
#[pyfunction]
#[pyo3(signature = (scenes, scale, delay_cs, loop_forever=true))]
fn render_gif<'py>(
    py: Python<'py>,
    scenes: Vec<Py<Scene>>,
    scale: f64,
    delay_cs: u16,
    loop_forever: bool,
) -> PyResult<Bound<'py, PyBytes>> {
    let frames = frames(py, &scenes)?;
    let refs: Vec<_> = frames.iter().collect();
    let bytes = py
        .detach(|| raster::render_gif(&refs, scale, delay_cs, loop_forever))
        .map_err(value_err)?;
    Ok(PyBytes::new(py, &bytes))
}

/// An animated PNG of `scenes`, each shown `delay_num / delay_den` seconds.
#[pyfunction]
#[pyo3(signature = (scenes, dpi, delay_num, delay_den, loop_forever=true))]
fn render_apng<'py>(
    py: Python<'py>,
    scenes: Vec<Py<Scene>>,
    dpi: f64,
    delay_num: u16,
    delay_den: u16,
    loop_forever: bool,
) -> PyResult<Bound<'py, PyBytes>> {
    let frames = frames(py, &scenes)?;
    let refs: Vec<_> = frames.iter().collect();
    let bytes = py
        .detach(|| raster::render_apng(&refs, dpi, delay_num, delay_den, loop_forever))
        .map_err(value_err)?;
    Ok(PyBytes::new(py, &bytes))
}

/// The names of the font families that `font_family` can find.
#[pyfunction]
fn font_families() -> BTreeSet<&'static str> {
    fonts::families().collect()
}

/// Stretches of `text` in the order they are drawn, left to right, as
/// `(start, end, right_to_left)` in characters.
#[pyfunction]
fn visual_runs(text: &str) -> Vec<(usize, usize, bool)> {
    let at = |byte: usize| text[..byte].chars().count();
    bidi::visual_runs(text, bidi::starts_rtl(text))
        .into_iter()
        .map(|(range, rtl)| (at(range.start), at(range.end), rtl))
        .collect()
}

#[pymodule]
fn _core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    m.add_class::<Scene>()?;
    m.add_class::<Transform>()?;
    m.add_function(wrap_pyfunction!(finite_range, m)?)?;
    m.add_function(wrap_pyfunction!(peak, m)?)?;
    m.add_function(wrap_pyfunction!(bin_edges, m)?)?;
    m.add_function(wrap_pyfunction!(histogram, m)?)?;
    m.add_function(wrap_pyfunction!(auto_bins, m)?)?;
    m.add_function(wrap_pyfunction!(swarm, m)?)?;
    m.add_function(wrap_pyfunction!(hist2d, m)?)?;
    m.add_function(wrap_pyfunction!(gaussian_kde, m)?)?;
    m.add_function(wrap_pyfunction!(box_stats, m)?)?;
    m.add_function(wrap_pyfunction!(hexbin, m)?)?;
    m.add_function(wrap_pyfunction!(contour_lines, m)?)?;
    m.add_function(wrap_pyfunction!(point_ranges, m)?)?;
    m.add_function(wrap_pyfunction!(grid_axes, m)?)?;
    m.add_function(wrap_pyfunction!(add, m)?)?;
    m.add_function(wrap_pyfunction!(polar, m)?)?;
    m.add_function(wrap_pyfunction!(cell_span, m)?)?;
    m.add_function(wrap_pyfunction!(color_index, m)?)?;
    m.add_function(wrap_pyfunction!(map_colors, m)?)?;
    m.add_function(wrap_pyfunction!(colormap_table, m)?)?;
    m.add_function(wrap_pyfunction!(colormap_from_stops, m)?)?;
    m.add_function(wrap_pyfunction!(palette, m)?)?;
    m.add_function(wrap_pyfunction!(colormap_names, m)?)?;
    m.add_function(wrap_pyfunction!(palette_names, m)?)?;
    m.add_function(wrap_pyfunction!(box_reach, m)?)?;
    m.add_function(wrap_pyfunction!(font_families, m)?)?;
    m.add_function(wrap_pyfunction!(visual_runs, m)?)?;
    m.add_function(wrap_pyfunction!(render_gif, m)?)?;
    m.add_function(wrap_pyfunction!(render_apng, m)?)?;
    Ok(())
}
