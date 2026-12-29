//! Argument conversion between Python and the engine.

use pyo3::buffer::{PyBuffer, ReadOnlyCell};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use pyplotrs_engine::fields::Page;
use pyplotrs_engine::geometry::{self, MARGIN, Scale};
use pyplotrs_engine::kernels::{self, ColorMapper, Norm};
use pyplotrs_engine::kurbo::Rect;
use pyplotrs_engine::scene::{Color, LineCap, LineJoin, Stroke};
use pyplotrs_engine::threed;

/// A column of floats. Anything exporting a 1-D contiguous float64 buffer
/// (NumPy arrays, `array.array("d")`) is copied in at memcpy speed; other
/// sequences go through the generic per-element path.
pub struct F64s(pub Vec<f64>);

impl std::ops::Deref for F64s {
    type Target = [f64];
    fn deref(&self) -> &[f64] {
        &self.0
    }
}

impl<'a, 'py> FromPyObject<'a, 'py> for F64s {
    type Error = PyErr;

    fn extract(obj: pyo3::Borrowed<'a, 'py, PyAny>) -> PyResult<Self> {
        if let Ok(buf) = PyBuffer::<f64>::get(&obj)
            && buf.dimensions() == 1
            && buf.is_c_contiguous()
        {
            return Ok(F64s(buf.to_vec(obj.py())?));
        }
        Ok(F64s(obj.extract()?))
    }
}

/// A column of floats to look through while holding the GIL, which takes no copy
/// of one that exports a buffer.
pub enum Column {
    Shared(PyBuffer<f64>),
    Own(Vec<f64>),
}

impl Column {
    fn shared<'a>(&'a self, py: Python<'a>) -> Option<&'a [ReadOnlyCell<f64>]> {
        match self {
            Column::Shared(buf) => buf.as_slice(py),
            Column::Own(_) => None,
        }
    }

    fn copied(&self, py: Python<'_>) -> PyResult<Vec<f64>> {
        match self {
            Column::Shared(buf) => buf.to_vec(py),
            Column::Own(v) => Ok(v.clone()),
        }
    }
}

impl<'a, 'py> FromPyObject<'a, 'py> for Column {
    type Error = PyErr;

    fn extract(obj: pyo3::Borrowed<'a, 'py, PyAny>) -> PyResult<Self> {
        match PyBuffer::<f64>::get(&obj) {
            Ok(buf) if buf.dimensions() == 1 && buf.is_c_contiguous() => Ok(Column::Shared(buf)),
            _ => Ok(Column::Own(obj.extract()?)),
        }
    }
}

/// [`kernels::ranges`] over the values that `scales` can place.
pub fn ranges<const N: usize>(
    py: Python<'_>,
    columns: [&Column; N],
    scales: [Scale; N],
) -> PyResult<Option<[(f64, f64); N]>> {
    let domains = scales.map(Scale::domain);
    let shared = columns.map(|c| c.shared(py));
    if shared.iter().all(Option::is_some) {
        let cells = shared.map(Option::unwrap_or_default);
        return Ok(kernels::ranges(cells, ReadOnlyCell::get, domains));
    }
    let own = columns.map(|c| c.copied(py));
    if let Some(e) = own.iter().find_map(|c| c.as_ref().err()) {
        return Err(e.clone_ref(py));
    }
    let own = own.map(Result::unwrap_or_default);
    Ok(kernels::ranges(
        own.each_ref().map(|c| &c[..]),
        |v| *v,
        domains,
    ))
}

/// One size for all markers, or one for each.
#[derive(FromPyObject)]
pub enum Sizes {
    One(f64),
    Each(F64s),
}

/// Raw bytes from `bytes`, `bytearray` or any byte buffer.
pub struct Bytes(pub Vec<u8>);

impl<'a, 'py> FromPyObject<'a, 'py> for Bytes {
    type Error = PyErr;

    fn extract(obj: pyo3::Borrowed<'a, 'py, PyAny>) -> PyResult<Self> {
        if let Ok(buf) = PyBuffer::<u8>::get(&obj)
            && buf.is_c_contiguous()
        {
            return Ok(Bytes(buf.to_vec(obj.py())?));
        }
        Ok(Bytes(obj.extract()?))
    }
}

pub type Rgba = (u8, u8, u8, u8);

pub fn color(c: Rgba) -> Color {
    Color::rgba(c.0, c.1, c.2, c.3)
}

pub fn cap(name: &str) -> PyResult<LineCap> {
    Ok(match name {
        "butt" => LineCap::Butt,
        "round" => LineCap::Round,
        "square" => LineCap::Square,
        _ => return Err(PyValueError::new_err(format!("unknown cap {name:?}"))),
    })
}

pub fn join(name: &str) -> PyResult<LineJoin> {
    Ok(match name {
        "miter" => LineJoin::Miter,
        "round" => LineJoin::Round,
        "bevel" => LineJoin::Bevel,
        _ => return Err(PyValueError::new_err(format!("unknown join {name:?}"))),
    })
}

/// Check a line width, marker size or font size. The upper limit (35 m) only
/// keeps arithmetic on them safe.
pub fn size(what: &str, v: f64) -> PyResult<f64> {
    if (0.0..=1e5).contains(&v) {
        Ok(v)
    } else {
        Err(PyValueError::new_err(format!(
            "{what} must be between 0 and 100000 points, got {v}"
        )))
    }
}

pub fn stroke(
    c: Option<Rgba>,
    width: f64,
    dash: Option<Vec<f32>>,
    cap_name: &str,
    join_name: &str,
) -> PyResult<Option<Stroke>> {
    let (cap, join) = (cap(cap_name)?, join(join_name)?);
    let width = size("line width", width)?;
    if let Some(d) = &dash
        && !(d.len().is_multiple_of(2)
            && d.iter().all(|v| (0.0..=1e5).contains(v))
            && d.iter().sum::<f32>() > 0.0)
    {
        return Err(PyValueError::new_err(format!(
            "dash must be pairs of on and off lengths in points, got {d:?}"
        )));
    }
    // Width 0 means no line. PDF would draw its thinnest one instead.
    Ok(c.filter(|_| width > 0.0).map(|c| Stroke {
        color: color(c),
        width,
        cap,
        join,
        dash,
    }))
}

pub fn marker(name: &str) -> PyResult<&str> {
    if geometry::MARKERS.contains(&name) {
        Ok(name)
    } else {
        Err(PyValueError::new_err(format!(
            "unknown marker {name:?}; expected one of {:?}",
            geometry::MARKERS
        )))
    }
}

/// Part of a 3D mark, as the `_Pieces` of `axes3d.py` hold it.
#[derive(FromPyObject)]
pub struct Pieces {
    kind: String,
    cols: (F64s, F64s, F64s),
    items: Vec<Vec<u32>>,
    color: Rgba,
    colors: Option<Vec<Rgba>>,
    edge: Option<Rgba>,
    width: f64,
    dash: Option<Vec<f32>>,
    marker: Option<String>,
    size: f64,
    sizes: Option<F64s>,
}

impl Pieces {
    pub fn part(mut self) -> PyResult<threed::Part> {
        let n = self
            .cols
            .0
            .len()
            .min(self.cols.1.len())
            .min(self.cols.2.len());
        let least = match &self.kind[..] {
            "pt" => 1,
            "seg" | "arrow" => 2,
            _ => 3,
        };
        let fits = |item: &Vec<u32>| item.len() >= least && item.iter().all(|&v| (v as usize) < n);
        if !self.items.iter().all(fits) {
            return Err(PyValueError::new_err("an item lacks some of its vertices"));
        }
        let count = self.items.len();
        if self.colors.as_ref().is_some_and(|c| c.len() != count)
            || self.sizes.as_ref().is_some_and(|s| s.len() != count)
        {
            return Err(PyValueError::new_err("each item needs a color and a size"));
        }
        let bytes = |colors: Vec<Rgba>| colors.iter().flat_map(|c| [c.0, c.1, c.2, c.3]).collect();
        let fills = self.colors.map(bytes);
        let look = match &self.kind[..] {
            "pt" => threed::Look::Points {
                marker: marker(self.marker.as_deref().unwrap_or("o"))?.to_string(),
                size: size("marker size", self.size)?,
                sizes: self.sizes.map(|s| s.0).unwrap_or_default(),
                fill: color(self.color),
                fills: fills.unwrap_or_default(),
                edge: stroke(self.edge, 1.0, None, "round", "round")?,
            },
            "seg" => {
                let line = stroke(Some(self.color), self.width, self.dash, "round", "miter")?;
                if line.is_none() {
                    self.items.clear();
                }
                threed::Look::Segments {
                    stroke: line.unwrap_or_default(),
                    fills: fills.unwrap_or_default(),
                }
            }
            "arrow" => threed::Look::Arrows {
                color: color(self.color),
                shaft: stroke(Some(self.color), self.width, None, "butt", "miter")?,
                head: size("arrow head", self.size)?,
            },
            _ => threed::Look::Faces {
                fills: fills.unwrap_or_else(|| bytes(vec![self.color; count])),
                edge: stroke(self.edge, self.width, None, "butt", "round")?,
            },
        };
        let (xs, ys, zs) = self.cols;
        Ok(threed::Part {
            xs: xs.0,
            ys: ys.0,
            zs: zs.0,
            items: self.items,
            look,
        })
    }
}

/// A rectangle given as `(x, y, w, h)`.
pub type Xywh = (f64, f64, f64, f64);

pub fn rect(what: &str, (x, y, w, h): Xywh) -> PyResult<Rect> {
    if [x, y, w, h].iter().all(|v| v.abs() <= 1e9) {
        Ok(Rect::new(x, y, x + w, y + h).abs())
    } else {
        Err(PyValueError::new_err(format!(
            "{what} must be numbers up to 1e9, got {:?}",
            (x, y, w, h)
        )))
    }
}

/// Maps data coordinates to device points: `device = a * scale(v) + b` per
/// axis. The default is the identity, for drawing directly in points.
#[pyclass(frozen, skip_from_py_object, module = "pyplotrs._core")]
#[derive(Clone, Copy)]
pub struct Transform(pub geometry::Transform);

#[pymethods]
impl Transform {
    /// `view` is the plot rectangle `(x, y, w, h)` in device points. Marks are
    /// taken to be clipped to it; see `within` for one that is not.
    #[new]
    #[pyo3(signature = (ax=1.0, bx=0.0, ay=1.0, by=0.0, xscale="linear", yscale="linear", view=None))]
    fn new(
        ax: f64,
        bx: f64,
        ay: f64,
        by: f64,
        xscale: &str,
        yscale: &str,
        view: Option<Xywh>,
    ) -> PyResult<Self> {
        let view = match view {
            Some(r) => rect("view", r)?,
            None => geometry::Transform::IDENTITY.view,
        };
        Ok(Transform(geometry::Transform {
            ax,
            bx,
            ay,
            by,
            xscale: Scale::parse(xscale).map_err(value_err)?,
            yscale: Scale::parse(yscale).map_err(value_err)?,
            view,
            bounds: view,
        }))
    }

    /// The same mapping for a mark that is not clipped to the view but can be
    /// seen anywhere in the rectangle `(x, y, w, h)`.
    fn within(&self, x: f64, y: f64, w: f64, h: f64) -> PyResult<Self> {
        Ok(Transform(geometry::Transform {
            bounds: rect("bounds", (x, y, w, h))?,
            ..self.0
        }))
    }

    /// Device x for data `x`; NaN outside the scale's domain.
    fn x(&self, x: f64) -> f64 {
        self.0.x(x)
    }

    /// Device y for data `y`; NaN outside the scale's domain.
    fn y(&self, y: f64) -> f64 {
        self.0.y(y)
    }

    /// Device `(x, y)` for a corner of an extended shape: a value outside its
    /// scale's domain is put past the edge of the view. `None` if either is NaN.
    fn corner(&self, x: f64, y: f64) -> Option<(f64, f64)> {
        let p = geometry::settle(self.0.corner(x, y)?, self.0.edge(MARGIN));
        Some((p.x, p.y))
    }
}

pub fn transform(tf: Option<&Transform>) -> geometry::Transform {
    tf.map_or(geometry::Transform::IDENTITY, |t| t.0)
}

pub fn value_err(e: String) -> PyErr {
    PyValueError::new_err(e)
}

/// Floats as the bytes of an `array("d")`, which Python fills at memcpy speed.
pub fn f64_bytes<'py>(py: Python<'py>, values: &[f64]) -> Bound<'py, PyBytes> {
    let bytes: Vec<u8> = values.iter().flat_map(|v| v.to_ne_bytes()).collect();
    PyBytes::new(py, &bytes)
}

/// A color table and the norm that leads to it: the arguments `lut`, `vmin`,
/// `vmax` and `norm` of every colormapped mark.
pub fn mapper<'a>(lut: &'a Bytes, vmin: f64, vmax: f64, norm: &str) -> PyResult<ColorMapper<'a>> {
    if lut.0.len() != 1024 {
        return Err(PyValueError::new_err(
            "lut must be 256 RGBA entries (1024 bytes)",
        ));
    }
    let norm = Norm::parse(norm).map_err(value_err)?;
    Ok(ColorMapper::new(&lut.0, norm, vmin, vmax))
}

/// `(x, y, w, h)`, the part of the page that shows.
pub fn page(tf: Option<&Transform>, (x, y, w, h): (f64, f64, f64, f64)) -> Page {
    Page::new(transform(tf), Rect::new(x, y, x + w, y + h))
}
