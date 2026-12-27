//! The `Scene` class: a figure being drawn, and its export to PDF/SVG/PNG.

use std::sync::Arc;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use pyplotrs_engine::contour::Field;
use pyplotrs_engine::draw::{self, Paint, SceneBuilder};
use pyplotrs_engine::fields::{self, Mesh};
use pyplotrs_engine::fonts::Fonts;
use pyplotrs_engine::kurbo::{Affine, Rect};
use pyplotrs_engine::math::{self, FaceStyle, FontSet};
use pyplotrs_engine::occupancy;
use pyplotrs_engine::render::{self, pdf, raster, svg};
use pyplotrs_engine::resample::VECTOR_IMAGE_PPI;
use pyplotrs_engine::scene::{self as ir, PathNode};
use pyplotrs_engine::text;
use pyplotrs_engine::threed;

use crate::convert::{
    Bytes, F64s, Pieces, Rgba, Sizes, Transform, Xywh, color, mapper, page, rect, stroke,
    transform, value_err,
};

/// A figure being drawn: device coordinates are points, y down.
#[pyclass(module = "pyplotrs._core")]
pub struct Scene {
    pub(crate) builder: SceneBuilder,
    fonts: Arc<Fonts>,
}

impl Scene {
    /// Render with the finished scene, copying it only if groups are open.
    pub(crate) fn with_scene<R>(&self, f: impl FnOnce(&ir::Scene) -> R) -> R {
        match self.builder.finished() {
            Some(scene) => f(scene),
            None => f(&self.builder.scene()),
        }
    }
}

fn face(bold: bool, italic: bool) -> FaceStyle {
    FaceStyle { bold, italic }
}

#[pymethods]
impl Scene {
    /// `font_family` lists preferred body families, tried in order before the
    /// bundled Liberation Sans. `math_fontset` is `"sans"` or `"stix"`.
    #[new]
    #[pyo3(signature = (width, height, font_family=Vec::new(), math_fontset="sans"))]
    fn new(
        width: f64,
        height: f64,
        font_family: Vec<String>,
        math_fontset: &str,
    ) -> PyResult<Self> {
        let set = match math_fontset {
            "sans" => FontSet::Sans,
            "stix" => FontSet::Stix,
            other => {
                return Err(PyValueError::new_err(format!(
                    "math_fontset must be 'sans' or 'stix', got {other:?}"
                )));
            }
        };
        Ok(Scene {
            builder: SceneBuilder::new(width, height),
            fonts: Fonts::resolve(&font_family, set),
        })
    }

    // -- vector marks ----------------------------------------------------

    /// A polyline through the points; NaN breaks it. With `close` it is a
    /// polygon, which may have a `fill`. `simplify` drops the vertices a line
    /// does not need to stay within that many points of the original.
    #[pyo3(signature = (xs, ys, tf=None, *, stroke=None, width=1.0, fill=None, close=false,
                        dash=None, cap="butt", join="round", simplify=None))]
    #[allow(clippy::too_many_arguments)]
    fn path(
        &mut self,
        py: Python<'_>,
        xs: F64s,
        ys: F64s,
        tf: Option<&Transform>,
        stroke: Option<Rgba>,
        width: f64,
        fill: Option<Rgba>,
        close: bool,
        dash: Option<Vec<f32>>,
        cap: &str,
        join: &str,
        simplify: Option<f64>,
    ) -> PyResult<()> {
        if fill.is_some() && !close {
            return Err(PyValueError::new_err("a filled path needs close=True"));
        }
        let paint = Paint {
            fill: fill.map(color),
            stroke: crate::convert::stroke(stroke, width, dash, cap, join)?,
        };
        let (out, tf) = (&mut self.builder, transform(tf));
        py.detach(|| draw::path(out, &xs, &ys, &tf, &paint, close, simplify));
        Ok(())
    }

    /// A polyline colored by `values` through `norm` and the 256-entry RGBA
    /// `lut`. There is a value per point (each segment shows their mean or, with
    /// `nearest`, each half that of its own end) or per segment.
    #[pyo3(signature = (xs, ys, values, lut, vmin, vmax, tf=None, *, norm="linear", nearest=false,
                        width=1.0, dash=None, simplify=None))]
    #[allow(clippy::too_many_arguments)]
    fn colored_line(
        &mut self,
        py: Python<'_>,
        xs: F64s,
        ys: F64s,
        values: F64s,
        lut: Bytes,
        vmin: f64,
        vmax: f64,
        tf: Option<&Transform>,
        norm: &str,
        nearest: bool,
        width: f64,
        dash: Option<Vec<f32>>,
        simplify: Option<f64>,
    ) -> PyResult<()> {
        let n = xs.len();
        if ys.len() != n || (values.len() != n && values.len() + 1 != n) {
            return Err(PyValueError::new_err(
                "a colored line needs a value per point or per segment",
            ));
        }
        let mapper = mapper(&lut, vmin, vmax, norm)?;
        let Some(stroke) = stroke(Some((0, 0, 0, 255)), width, dash, "round", "round")? else {
            return Ok(());
        };
        let tf = transform(tf);
        let out = &mut self.builder;
        py.detach(|| {
            draw::colored_line(
                out, &xs, &ys, &values, &tf, &mapper, nearest, &stroke, simplify,
            );
        });
        Ok(())
    }

    /// Independent segments `(x0[i], y0[i]) -> (x1[i], y1[i])`. `phase` gives
    /// how far into the dash pattern each one starts.
    #[pyo3(signature = (x0, y0, x1, y1, tf=None, *, color, width=1.0, dash=None, phase=None,
                        cap="butt"))]
    #[allow(clippy::too_many_arguments)]
    fn segments(
        &mut self,
        py: Python<'_>,
        x0: F64s,
        y0: F64s,
        x1: F64s,
        y1: F64s,
        tf: Option<&Transform>,
        color: Rgba,
        width: f64,
        dash: Option<Vec<f32>>,
        phase: Option<F64s>,
        cap: &str,
    ) -> PyResult<()> {
        let Some(stroke) = stroke(Some(color), width, dash, cap, "miter")? else {
            return Ok(());
        };
        let phase = phase.map(|p| p.0).unwrap_or_default();
        let (out, tf) = (&mut self.builder, transform(tf));
        py.detach(|| draw::segments(out, &x0, &y0, &x1, &y1, &tf, &stroke, &phase));
        Ok(())
    }

    /// The caps of error bars `(x0[i], y0[i]) -> (x1[i], y1[i])`, reaching `half`
    /// points to either side of their ends.
    #[pyo3(signature = (x0, y0, x1, y1, tf=None, *, half, vertical, color, width=1.0))]
    #[allow(clippy::too_many_arguments)]
    fn caps(
        &mut self,
        py: Python<'_>,
        x0: F64s,
        y0: F64s,
        x1: F64s,
        y1: F64s,
        tf: Option<&Transform>,
        half: f64,
        vertical: bool,
        color: Rgba,
        width: f64,
    ) -> PyResult<()> {
        if let Some(stroke) = stroke(Some(color), width, None, "butt", "miter")? {
            let (out, tf) = (&mut self.builder, transform(tf));
            py.detach(|| draw::caps(out, &x0, &y0, &x1, &y1, &tf, half, vertical, &stroke));
        }
        Ok(())
    }

    /// Arrows `(x0[i], y0[i]) -> (x1[i], y1[i])` with filled heads. A `width` of 0
    /// leaves out the lines.
    #[pyo3(signature = (x0, y0, x1, y1, tf=None, *, color, width=1.0, head_length=8.0,
                        head_width=3.2))]
    #[allow(clippy::too_many_arguments)]
    fn arrows(
        &mut self,
        py: Python<'_>,
        x0: F64s,
        y0: F64s,
        x1: F64s,
        y1: F64s,
        tf: Option<&Transform>,
        color: Rgba,
        width: f64,
        head_length: f64,
        head_width: f64,
    ) {
        let (out, tf) = (&mut self.builder, transform(tf));
        let (color, head) = (crate::convert::color(color), (head_length, head_width));
        py.detach(|| draw::arrows(out, &x0, &y0, &x1, &y1, &tf, color, width, head));
    }

    /// Axis-aligned rectangles; `fills` (flat RGBA bytes) colors each one and
    /// `sealed` closes the seams between cells that share edges.
    #[pyo3(signature = (x0, y0, x1, y1, tf=None, *, fill=None, fills=None, stroke=None, width=1.0,
                        sealed=false))]
    #[allow(clippy::too_many_arguments)]
    fn rects(
        &mut self,
        py: Python<'_>,
        x0: F64s,
        y0: F64s,
        x1: F64s,
        y1: F64s,
        tf: Option<&Transform>,
        fill: Option<Rgba>,
        fills: Option<Bytes>,
        stroke: Option<Rgba>,
        width: f64,
        sealed: bool,
    ) -> PyResult<()> {
        let paint = Paint {
            fill: fill.map(color),
            stroke: crate::convert::stroke(stroke, width, None, "butt", "miter")?,
        };
        let fills = fills.map(|b| b.0).unwrap_or_default();
        let (out, tf) = (&mut self.builder, transform(tf));
        py.detach(|| draw::rects(out, &x0, &y0, &x1, &y1, &tf, &paint, &fills, sealed));
        Ok(())
    }

    /// Closed polygons; polygon `k` takes the next `counts[k]` vertices.
    /// `fills` and `sealed` are as for `rects`.
    #[pyo3(signature = (xs, ys, counts, tf=None, *, fill=None, fills=None, stroke=None, width=1.0,
                        dash=None, sealed=false))]
    #[allow(clippy::too_many_arguments)]
    fn polygons(
        &mut self,
        py: Python<'_>,
        xs: F64s,
        ys: F64s,
        counts: Vec<u32>,
        tf: Option<&Transform>,
        fill: Option<Rgba>,
        fills: Option<Bytes>,
        stroke: Option<Rgba>,
        width: f64,
        dash: Option<Vec<f32>>,
        sealed: bool,
    ) -> PyResult<()> {
        let paint = Paint {
            fill: fill.map(color),
            stroke: crate::convert::stroke(stroke, width, dash, "butt", "round")?,
        };
        let fills = fills.map(|b| b.0).unwrap_or_default();
        let (out, tf) = (&mut self.builder, transform(tf));
        py.detach(|| draw::polygons(out, &xs, &ys, &counts, &tf, &paint, &fills, sealed));
        Ok(())
    }

    /// The filled region between `lo` and `hi` along `seq`, split where one of
    /// them is NaN; with `swap`, `seq` runs along y. `shown` has a byte for each
    /// point, 0 where it is left out.
    #[pyo3(signature = (seq, lo, hi, tf=None, *, fill, swap=false, shown=None))]
    #[allow(clippy::too_many_arguments)]
    fn band(
        &mut self,
        py: Python<'_>,
        seq: F64s,
        lo: F64s,
        hi: F64s,
        tf: Option<&Transform>,
        fill: Rgba,
        swap: bool,
        shown: Option<Bytes>,
    ) {
        let (out, tf, fill) = (&mut self.builder, transform(tf), color(fill));
        let shown = shown.map(|b| b.0).unwrap_or_default();
        py.detach(|| draw::band(out, &seq, &lo, &hi, &shown, &tf, fill, swap));
    }

    /// A marker of diameter `size` points (one, or one for each) at every point. `fills` (flat RGBA
    /// bytes) colors each marker.
    #[pyo3(signature = (xs, ys, tf=None, *, marker="o", size=Sizes::One(5.0), fill=None, fills=None,
                        edge=None, edge_width=1.0))]
    #[allow(clippy::too_many_arguments)]
    fn markers(
        &mut self,
        py: Python<'_>,
        xs: F64s,
        ys: F64s,
        tf: Option<&Transform>,
        marker: &str,
        size: Sizes,
        fill: Option<Rgba>,
        fills: Option<Bytes>,
        edge: Option<Rgba>,
        edge_width: f64,
    ) -> PyResult<()> {
        let marker = crate::convert::marker(marker)?;
        let edge = stroke(edge, edge_width, None, "round", "round")?;
        let fills = fills.map(|b| b.0).unwrap_or_default();
        let (tf, fill) = (transform(tf), fill.map(color));
        let out = &mut self.builder;
        match size {
            Sizes::One(size) => {
                let size = crate::convert::size("marker size", size)?;
                py.detach(|| {
                    out.push(draw::markers(
                        &xs, &ys, &tf, marker, size, fill, &fills, edge,
                    ))
                });
            }
            Sizes::Each(sizes) => py.detach(|| {
                draw::sized_markers(
                    out,
                    &xs,
                    &ys,
                    &tf,
                    marker,
                    &sizes,
                    fill,
                    &fills,
                    edge.as_ref(),
                );
            }),
        }
        Ok(())
    }

    /// The `parts` of 3D marks seen from `(elev, azim)` degrees, furthest first.
    /// `frame` is `(xmin, xspan, ymin, yspan, zmin, zspan, cx, cy, scale)`.
    #[allow(clippy::type_complexity)]
    fn solids(
        &mut self,
        py: Python<'_>,
        parts: Vec<Pieces>,
        elev: f64,
        azim: f64,
        frame: (f64, f64, f64, f64, f64, f64, f64, f64, f64),
    ) -> PyResult<()> {
        let parts = parts.into_iter().map(Pieces::part);
        let parts = parts.collect::<PyResult<Vec<_>>>()?;
        let (xmin, xspan, ymin, yspan, zmin, zspan, ccx, ccy, scale) = frame;
        let frame = threed::Frame {
            xmin,
            xspan,
            ymin,
            yspan,
            zmin,
            zspan,
            ccx,
            ccy,
            scale,
        };
        let (out, cam) = (&mut self.builder, threed::Camera3D::new(elev, azim));
        py.detach(|| threed::draw(out, &parts, &cam, &frame));
        Ok(())
    }

    // -- fields ------------------------------------------------------------

    // `view` is the visible part `(x, y, w, h)` of the page. What lies beyond is
    // cut away; ends outside a scale's domain are drawn up to there.

    /// An RGBA image (`width * height * 4` bytes, row 0 first) whose columns
    /// and rows lie between the edges `xs` and `ys`.
    #[pyo3(signature = (rgba, width, height, xs, ys, tf=None, *, view, nearest=false))]
    #[allow(clippy::too_many_arguments)]
    fn image(
        &mut self,
        py: Python<'_>,
        rgba: Bytes,
        width: usize,
        height: usize,
        xs: F64s,
        ys: F64s,
        tf: Option<&Transform>,
        view: (f64, f64, f64, f64),
        nearest: bool,
    ) -> PyResult<()> {
        if rgba.0.len() < width * height * 4 {
            return Err(PyValueError::new_err(
                "image buffer is smaller than width * height * 4",
            ));
        }
        let mesh = Mesh {
            w: width,
            h: height,
            xs: &xs,
            ys: &ys,
            nearest,
        };
        let page = page(tf, view);
        if let Some(node) = py.detach(|| mesh.image(&rgba.0, &page)) {
            self.builder.push(node);
        }
        Ok(())
    }

    /// A row-major grid of values colormapped through `norm` and `lut` (256
    /// RGBA entries). `xs` and `ys` are the edges or centers of its columns and
    /// rows, or the corners or centers of all cells of a curvilinear mesh.
    /// `nearest` never averages cells; `edge` draws the lines between them.
    #[pyo3(signature = (values, width, height, xs, ys, lut, vmin, vmax, tf=None, *, view,
                        norm="linear", nearest=false, edge=None, edge_width=0.5))]
    #[allow(clippy::too_many_arguments)]
    fn colormapped_image(
        &mut self,
        py: Python<'_>,
        values: F64s,
        width: usize,
        height: usize,
        xs: F64s,
        ys: F64s,
        lut: Bytes,
        vmin: f64,
        vmax: f64,
        tf: Option<&Transform>,
        view: (f64, f64, f64, f64),
        norm: &str,
        nearest: bool,
        edge: Option<Rgba>,
        edge_width: f64,
    ) -> PyResult<()> {
        if values.len() < width * height {
            return Err(PyValueError::new_err(
                "a colormapped image needs width * height values",
            ));
        }
        let mapper = mapper(&lut, vmin, vmax, norm)?;
        let page = page(tf, view);
        let mesh = Mesh {
            w: width,
            h: height,
            xs: &xs,
            ys: &ys,
            nearest,
        };
        if let Some(node) = py.detach(|| mesh.colormapped(&values, &mapper, &page)) {
            self.builder.push(node);
        }
        if let Some(stroke) = stroke(edge, edge_width, None, "butt", "round")? {
            self.builder.push(PathNode {
                stroke: Some(stroke),
                ..PathNode::new(mesh.lines(&page))
            });
        }
        Ok(())
    }

    /// Touching bars from `(x0, y0)` to `(x1, y1)` as one shape. `separator`
    /// draws a line of that color between bars wide enough for one.
    #[pyo3(signature = (x0, y0, x1, y1, tf=None, *, view, fill, separator=None))]
    #[allow(clippy::too_many_arguments)]
    fn bars(
        &mut self,
        py: Python<'_>,
        x0: F64s,
        y0: F64s,
        x1: F64s,
        y1: F64s,
        tf: Option<&Transform>,
        view: (f64, f64, f64, f64),
        fill: Rgba,
        separator: Option<Rgba>,
    ) -> PyResult<()> {
        let page = page(tf, view);
        let (shape, between) = py.detach(|| fields::bars(&x0, &y0, &x1, &y1, &page));
        self.builder.push(PathNode {
            fill: Some(color(fill)),
            ..PathNode::new(shape)
        });
        if let Some(stroke) = stroke(separator, 0.5, None, "butt", "miter")? {
            self.builder.push(PathNode {
                stroke: Some(stroke),
                ..PathNode::new(between)
            });
        }
        Ok(())
    }

    /// Filled contours of a row-major grid at the points `(xs, ys)` (a
    /// coordinate per column and row, or per value). `fills` (RGBA bytes) colors
    /// the band above each level but the last, painted lowest first and each
    /// over the one before.
    #[pyo3(signature = (values, width, height, xs, ys, levels, fills, tf=None, *, view))]
    #[allow(clippy::too_many_arguments)]
    fn contour_bands(
        &mut self,
        py: Python<'_>,
        values: F64s,
        width: usize,
        height: usize,
        xs: F64s,
        ys: F64s,
        levels: F64s,
        fills: Bytes,
        tf: Option<&Transform>,
        view: (f64, f64, f64, f64),
    ) -> PyResult<()> {
        let page = page(tf, view);
        let rgba = fills.0.as_chunks().0.iter();
        let colors: Vec<_> = rgba.map(|&[r, g, b, a]| color((r, g, b, a))).collect();
        let nodes = py
            .detach(|| {
                let field = Field::new(&values, width, height, &xs, &ys)?;
                fields::contour_bands(&field, &levels, &colors, &page)
            })
            .map_err(value_err)?;
        for node in nodes {
            self.builder.push(node);
        }
        Ok(())
    }

    // -- text --------------------------------------------------------------

    /// Draw `s` (which may contain `$...$` math) with its left end at `x` and
    /// its baseline at `y`. `halo` draws a band of a color and a width around the
    /// letters first, and with `letters=false` only that.
    #[pyo3(signature = (x, y, s, size, color, *, bold=false, italic=false, halo=None,
                        letters=true))]
    #[allow(clippy::too_many_arguments)]
    fn text(
        &mut self,
        x: f64,
        y: f64,
        s: &str,
        size: f64,
        color: Rgba,
        bold: bool,
        italic: bool,
        halo: Option<(Rgba, f64)>,
        letters: bool,
    ) -> PyResult<()> {
        let size = crate::convert::size("font size", size)?;
        rect("text position", (x, y, 0.0, 0.0))?;
        let fonts = self.fonts.math(face(bold, italic));
        let (nodes, _) = math::render(
            &fonts,
            s,
            size as f32,
            x as f32,
            y as f32,
            crate::convert::color(color),
        )
        .map_err(value_err)?;
        if let Some((color, width)) = halo {
            draw::halo(
                &mut self.builder,
                &nodes,
                crate::convert::color(color),
                width,
            );
        }
        if letters {
            for node in nodes {
                self.builder.push(node);
            }
        }
        Ok(())
    }

    /// `(width, ascent, depth)` of `s` in points.
    #[pyo3(signature = (s, size, *, bold=false, italic=false))]
    fn measure(&self, s: &str, size: f64, bold: bool, italic: bool) -> PyResult<(f64, f64, f64)> {
        let size = crate::convert::size("font size", size)?;
        let (w, a, d) = math::measure(&self.fonts.math(face(bold, italic)), s, size as f32)
            .map_err(value_err)?;
        Ok((w as f64, a as f64, d as f64))
    }

    /// The body font's `(ascent, descent, underline_offset, underline_width,
    /// strike_offset, strike_width)` at `size`, offsets measured downward
    /// from the baseline.
    #[pyo3(signature = (size, *, bold=false, italic=false))]
    fn font_metrics(&self, size: f64, bold: bool, italic: bool) -> (f64, f64, f64, f64, f64, f64) {
        let m = text::font_vmetrics(&self.fonts.face(face(bold, italic)).data, size as f32);
        (
            m.ascent as f64,
            m.descent as f64,
            m.underline_offset as f64,
            m.underline_thickness as f64,
            m.strikeout_offset as f64,
            m.strikeout_thickness as f64,
        )
    }

    /// TeX commands in `s` the math engine does not implement.
    fn unknown_commands(&self, s: &str, size: f64) -> Vec<String> {
        math::unknown_commands(&self.fonts.math(FaceStyle::default()), s, size as f32)
    }

    /// Characters in `s` that no available font can draw.
    fn missing_glyphs(&self, s: &str) -> Vec<String> {
        let body = &self.fonts.face(FaceStyle::default()).data;
        text::missing_glyphs(body, s)
            .into_iter()
            .filter(|c| !text::makes_script(body, *c))
            .filter(|c| {
                let one = c.to_string();
                self.fonts
                    .text_fallbacks()
                    .iter()
                    .filter_map(|f| f.as_ref())
                    .all(|f| !text::missing_glyphs(f, &one).is_empty())
            })
            .map(String::from)
            .collect()
    }

    /// Whether any family of `font_family` exists here; if not, text is drawn in
    /// the bundled Liberation Sans.
    #[getter]
    fn font_found(&self) -> bool {
        self.fonts.found
    }

    /// `[(family, postscript name), ...]` for regular, italic, bold and bold
    /// italic body text, as resolved on this machine.
    fn font_faces(&self) -> Vec<(String, String)> {
        [
            face(false, false),
            face(false, true),
            face(true, false),
            face(true, true),
        ]
        .map(|f| {
            let r = self.fonts.face(f);
            (r.family.clone(), r.postscript.clone())
        })
        .to_vec()
    }

    /// The regular body face's font file.
    fn font_data<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
        PyBytes::new(py, &self.fonts.face(FaceStyle::default()).data.data)
    }

    // -- what is drawn so far ----------------------------------------------

    /// How many marks are drawn so far; see `hidden`.
    fn count(&self) -> usize {
        self.builder.nodes().len()
    }

    /// How much of the marks drawn after the first `since` each `(x, y, w, h)`
    /// box would hide, in points of line length (0 where nothing is drawn).
    fn hidden(&self, py: Python<'_>, since: usize, boxes: Vec<(f64, f64, f64, f64)>) -> Vec<f64> {
        let boxes: Vec<Rect> = boxes
            .iter()
            .map(|&(x, y, w, h)| Rect::new(x, y, x + w, y + h))
            .collect();
        let nodes = self.builder.nodes().get(since..).unwrap_or(&[]);
        py.detach(|| occupancy::hidden(nodes, &boxes))
    }

    // -- groups ------------------------------------------------------------

    /// Open a group with an affine `(a, b, c, d, e, f)` transform, an optional
    /// clip (`clip=(x, y, w, h)`, `clip_circle=(cx, cy, r)` or a polygon
    /// `clip_path=(xs, ys)`) and opacity. `name` says what it holds, and with
    /// `raster` PDF and SVG files hold it as pixels.
    #[pyo3(signature = (transform=(1.0, 0.0, 0.0, 1.0, 0.0, 0.0), *, clip=None, clip_circle=None,
                        clip_path=None, opacity=1.0, name=None, raster=false))]
    #[allow(clippy::too_many_arguments)]
    fn begin_group(
        &mut self,
        transform: (f64, f64, f64, f64, f64, f64),
        clip: Option<Xywh>,
        clip_circle: Option<(f64, f64, f64)>,
        clip_path: Option<(F64s, F64s)>,
        opacity: f32,
        name: Option<String>,
        raster: bool,
    ) -> PyResult<()> {
        let (a, b, c, d, e, f) = transform;
        let transform = Affine::new([a, b, c, d, e, f]);
        if !transform.is_finite() {
            return Err(PyValueError::new_err(format!(
                "a group's transform must be finite, got {transform:?}"
            )));
        }
        let clip = match (clip_path, clip_circle, clip) {
            (Some((xs, ys)), _, _) => Some(draw::clip_path(&xs, &ys)),
            (None, Some((cx, cy, r)), _) => {
                rect("clip_circle", (cx, cy, r, r))?;
                Some(draw::clip_circle(cx, cy, r))
            }
            (None, None, Some(r)) => Some(ir::ClipPath::rect(rect("clip", r)?)),
            (None, None, None) => None,
        };
        self.builder
            .begin_group(name, transform, clip, opacity, raster);
        Ok(())
    }

    fn end_group(&mut self) {
        self.builder.end_group();
    }

    // -- export ------------------------------------------------------------

    /// PDF bytes. `dpi` sets the resolution of embedded images; `alt` makes it
    /// an accessible, tagged PDF with that text for the figure.
    #[pyo3(signature = (*, dpi=VECTOR_IMAGE_PPI, title=None, alt=None))]
    fn to_pdf<'py>(
        &self,
        py: Python<'py>,
        dpi: f64,
        title: Option<&str>,
        alt: Option<&str>,
    ) -> PyResult<Bound<'py, PyBytes>> {
        let bytes = py
            .detach(|| {
                self.with_scene(|s| pdf::render_pdf(&*render::flatten(s, dpi)?, title, alt, dpi))
            })
            .map_err(value_err)?;
        Ok(PyBytes::new(py, &bytes))
    }

    /// SVG document text. `dpi` sets the resolution of embedded images; `title`
    /// and `alt` become the document's title and description.
    #[pyo3(signature = (*, dpi=VECTOR_IMAGE_PPI, title=None, alt=None))]
    fn to_svg(
        &self,
        py: Python<'_>,
        dpi: f64,
        title: Option<&str>,
        alt: Option<&str>,
    ) -> PyResult<String> {
        py.detach(|| {
            self.with_scene(|s| Ok(svg::render_svg(&*render::flatten(s, dpi)?, title, alt, dpi)))
        })
        .map_err(|e: String| value_err(e))
    }

    /// TIFF bytes at `dpi`, compressed without loss, with the options of `to_png`.
    #[pyo3(signature = (*, dpi=300.0, transparent=false, title=None, alt=None))]
    fn to_tiff<'py>(
        &self,
        py: Python<'py>,
        dpi: f64,
        transparent: bool,
        title: Option<&str>,
        alt: Option<&str>,
    ) -> PyResult<Bound<'py, PyBytes>> {
        let bytes = py
            .detach(|| self.with_scene(|s| raster::render_tiff(s, dpi, transparent, title, alt)))
            .map_err(value_err)?;
        Ok(PyBytes::new(py, &bytes))
    }

    /// PNG bytes at `dpi`; white background unless `transparent`. `title` and
    /// `alt` are stored as text beside the pixels.
    #[pyo3(signature = (*, dpi=200.0, transparent=false, title=None, alt=None))]
    fn to_png<'py>(
        &self,
        py: Python<'py>,
        dpi: f64,
        transparent: bool,
        title: Option<&str>,
        alt: Option<&str>,
    ) -> PyResult<Bound<'py, PyBytes>> {
        let mut bytes = py
            .detach(|| self.with_scene(|s| raster::render_png(s, dpi, transparent)))
            .map_err(value_err)?;
        let labels = [("Title", title), ("Description", alt)];
        let text: Vec<_> = labels
            .iter()
            .filter_map(|(k, v)| Some((*k, (*v)?)))
            .collect();
        render::add_text(&mut bytes, &text);
        Ok(PyBytes::new(py, &bytes))
    }
}
