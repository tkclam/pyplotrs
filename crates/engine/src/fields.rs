//! Shapes that cover an area of the plot by data: images, meshes, histogram
//! bars and contour bands. Their place on the page follows from the axis
//! transform they are drawn with, whatever its scales and direction.

use std::sync::Arc;

use kurbo::{BezPath, Point, Rect, Shape};

use crate::contour::{Field, Tracer};
use crate::geometry::{Scale, Transform, polyline, simplify_polyline};
use crate::kernels::{ColorMapper, Result, finite_range};
use crate::parallel;
use crate::scene::{Cells, Color, FillRule, ImageData, ImageNode, PathNode};

/// How far past the visible area, in points, shapes are cut off. Out of sight,
/// but far enough for the clip there to cut through full color.
const PAST: f64 = 1.0;

/// The largest offset, in points, at which columns still count as evenly
/// spaced: a fraction of a pixel at any resolution.
const EVEN: f64 = 0.01;

/// Where data lands on the page, and the part of the page that shows.
#[derive(Clone, Copy)]
pub struct Page {
    tf: Transform,
    shown: Rect,
}

impl Page {
    pub fn new(tf: Transform, view: Rect) -> Self {
        Self {
            tf,
            shown: view.abs().inflate(PAST, PAST),
        }
    }

    fn x(&self, v: f64) -> f64 {
        reach(self.tf.xscale, self.tf.ax, self.tf.bx, v)
    }

    fn y(&self, v: f64) -> f64 {
        reach(self.tf.yscale, self.tf.ay, self.tf.by, v)
    }

    fn across(&self) -> (f64, f64) {
        (self.shown.x0, self.shown.x1)
    }

    fn down(&self) -> (f64, f64) {
        (self.shown.y0, self.shown.y1)
    }

    /// The point for `(x, y)`, brought to the edge of the visible area where it
    /// lies outside a scale's domain.
    fn point(&self, x: f64, y: f64) -> Point {
        Point::new(
            bounded(self.x(x), self.across()),
            bounded(self.y(y), self.down()),
        )
    }
}

/// The page coordinate `a * scale(v) + b`. Unlike a point, an area can extend
/// past a scale's domain, as a cell from -0.5 to 0.5 does on a log axis: such an
/// end is infinitely far away, on the side it lies. NaN stays NaN.
fn reach(scale: Scale, a: f64, b: f64, v: f64) -> f64 {
    let t = scale.apply(v);
    let t = if t.is_nan() && v <= 0.0 {
        f64::NEG_INFINITY
    } else if t.is_nan() && v >= 1.0 {
        f64::INFINITY
    } else {
        t
    };
    a * t + b
}

fn bounded(v: f64, (lo, hi): (f64, f64)) -> f64 {
    if v.is_infinite() { v.clamp(lo, hi) } else { v }
}

/// The edges of cells around `centers`: halfway between neighbors, and as far
/// beyond the outermost ones.
fn edges_around(centers: &[f64]) -> Vec<f64> {
    let n = centers.len();
    let beyond = |a: f64, b: f64| a - (b - a) / 2.0;
    let mut edges = Vec::with_capacity(n + 1);
    edges.push(beyond(centers[0], centers[1]));
    edges.extend(centers.windows(2).map(|c| f64::midpoint(c[0], c[1])));
    edges.push(beyond(centers[n - 1], centers[n - 2]));
    edges
}

/// The page edges of cells given by their centers, which then sit in the middle
/// of their cells there. Next to a center outside the scale's domain the page
/// has no middle, and that of the data has to do.
fn edges_on_page(centers: &[f64], page: impl Fn(f64) -> f64) -> Vec<f64> {
    let place = |v: &[f64]| v.iter().map(|&v| page(v)).collect::<Vec<f64>>();
    let mut edges = edges_around(&place(centers));
    for (e, d) in edges.iter_mut().zip(place(&edges_around(centers))) {
        if !e.is_finite() {
            *e = d;
        }
    }
    edges
}

/// The one row of x and one column of y that a plain grid of points, `w` to a
/// row, repeats throughout (up to rounding); `None` for a curvilinear grid.
pub fn grid_axes(xs: &[f64], ys: &[f64], w: usize) -> Option<(Vec<f64>, Vec<f64>)> {
    let x = xs.get(..w)?.to_vec();
    let y: Vec<f64> = ys.iter().step_by(w).copied().collect();
    let slack = |v: &[f64]| finite_range(v).map_or(0.0, |(lo, hi)| 1e-9 * (hi - lo));
    let (dx, dy) = (slack(&x), slack(&y));
    let same = (0..xs.len()).all(|i| {
        (xs[i] - x[i % w]).abs() <= dx && ys.get(i).is_some_and(|v| (v - y[i / w]).abs() <= dy)
    });
    same.then_some((x, y))
}

/// The range that cells around `centers`, `w` to a row, cover on an axis, in
/// units of its scale. Ends outside the scale's domain do not count.
pub fn cell_span(centers: &[f64], w: usize, scale: Scale) -> Option<(f64, f64)> {
    let place = |v: f64| reach(scale, 1.0, 0.0, v);
    let mut all: Vec<f64> = centers.iter().map(|&v| place(v)).collect();
    if w == centers.len() && w > 1 {
        all.extend(edges_on_page(centers, place));
    } else if w > 1 && centers.len() > w {
        all.extend(corners_around(&all, w));
    }
    finite_range(&all)
}

/// The corners of cells around `centers`, `w` to a row: edges around them along
/// the rows, then down the columns.
fn corners_around(centers: &[f64], w: usize) -> Vec<f64> {
    let rows: Vec<Vec<f64>> = centers.chunks(w).map(edges_around).collect();
    let mut out = vec![0.0; (w + 1) * (rows.len() + 1)];
    for c in 0..=w {
        let column: Vec<f64> = rows.iter().map(|row| row[c]).collect();
        for (r, e) in edges_around(&column).into_iter().enumerate() {
            out[r * (w + 1) + c] = e;
        }
    }
    out
}

/// The visible cells along one axis, in page order.
struct Track {
    /// Their `len() + 1` edges on the page, increasing.
    edges: Vec<f64>,
    /// The first and last of them, counted in data order.
    first: usize,
    last: usize,
    /// Data order runs against page order.
    flipped: bool,
}

impl Track {
    /// Place `n` cells given by their edges or, if there are only `n`
    /// coordinates, by their centers. `None` if none of them shows.
    fn new(
        coords: &[f64],
        n: usize,
        (lo, hi): (f64, f64),
        page: impl Fn(f64) -> f64,
    ) -> Option<Self> {
        let mut edges = if coords.len() == n + 1 {
            coords.iter().map(|&v| page(v)).collect()
        } else if coords.len() == n && n > 1 {
            edges_on_page(coords, page)
        } else {
            return None;
        };
        if edges.iter().any(|e| e.is_nan()) {
            return None;
        }
        let flipped = edges[n] < edges[0];
        if flipped {
            edges.reverse();
        }
        for e in &mut edges {
            *e = e.clamp(lo, hi);
        }
        let start = edges.partition_point(|&e| e <= lo).saturating_sub(1);
        let end = edges.partition_point(|&e| e < hi).min(n);
        if start >= end || edges[start] >= edges[end] {
            return None;
        }
        edges.truncate(end + 1);
        edges.drain(..start);
        let (first, last) = if flipped {
            (n - end, n - 1 - start)
        } else {
            (start, end - 1)
        };
        Some(Self {
            edges,
            first,
            last,
            flipped,
        })
    }

    fn len(&self) -> usize {
        self.edges.len() - 1
    }

    fn ends(&self) -> (f64, f64) {
        (self.edges[0], self.edges[self.len()])
    }

    /// Data indices of the cells, in page order.
    fn cells(&self) -> impl Iterator<Item = usize> + '_ {
        (0..self.len()).map(|i| {
            if self.flipped {
                self.last - i
            } else {
                self.first + i
            }
        })
    }

    fn is_even(&self) -> bool {
        let ((lo, hi), n) = (self.ends(), self.len() as f64);
        let off = |(i, e): (usize, &f64)| (e - (lo + (hi - lo) * i as f64 / n)).abs();
        self.edges.iter().enumerate().map(off).all(|d| d <= EVEN)
    }

    /// The edges as fractions of the whole.
    fn fractions(&self) -> Arc<Vec<f64>> {
        let (lo, hi) = self.ends();
        let edges = self.edges.iter().map(|e| (e - lo) / (hi - lo));
        Arc::new(edges.collect())
    }
}

/// The cells of an image or mesh: `w x h`, row-major, between the coordinates
/// `xs` and `ys`. These are the edges of the columns and rows, or their centers;
/// or, for a curvilinear mesh, the corners or centers of every cell.
pub struct Mesh<'a> {
    pub w: usize,
    pub h: usize,
    pub xs: &'a [f64],
    pub ys: &'a [f64],
    /// Never average cells; see [`ImageData::nearest`].
    pub nearest: bool,
}

/// The corners of a curvilinear mesh on the page, `w + 1` to a row.
struct Corners {
    xs: Vec<f64>,
    ys: Vec<f64>,
}

impl Mesh<'_> {
    fn is_curvilinear(&self) -> bool {
        let (w, h, n) = (self.w, self.h, self.xs.len());
        n == self.ys.len() && (n == (w + 1) * (h + 1) || w > 1 && h > 1 && n == w * h)
    }

    /// Column and row tracks of a rectilinear mesh.
    fn tracks(&self, page: &Page) -> Option<(Track, Track)> {
        Some((
            Track::new(self.xs, self.w, page.across(), |v| page.x(v))?,
            Track::new(self.ys, self.h, page.down(), |v| page.y(v))?,
        ))
    }

    fn corners(&self, page: &Page) -> Corners {
        let points = self.xs.iter().zip(self.ys);
        let (xs, ys): (Vec<f64>, Vec<f64>) = points.map(|(&x, &y)| page.point(x, y).into()).unzip();
        if xs.len() > self.w * self.h {
            return Corners { xs, ys };
        }
        Corners {
            xs: corners_around(&xs, self.w),
            ys: corners_around(&ys, self.w),
        }
    }

    /// `rgba` (four bytes per cell) as an image; `None` if none of it shows.
    pub fn image(&self, rgba: &[u8], page: &Page) -> Option<ImageNode> {
        let (x, y) = self.tracks(page)?;
        let mut out = Vec::with_capacity(x.len() * y.len() * 4);
        for row in y.cells() {
            for col in x.cells() {
                let i = (row * self.w + col) * 4;
                out.extend_from_slice(rgba.get(i..i + 4)?);
            }
        }
        let data = ImageData::from_rgba8(out, x.len() as u32, y.len() as u32);
        Some(self.node(data, &x, &y))
    }

    /// `values` through `mapper` as an image; `None` if none of it shows. The
    /// colormap positions travel with the pixels, so that resampling averages
    /// data rather than colors.
    pub fn colormapped(
        &self,
        values: &[f64],
        mapper: &ColorMapper,
        page: &Page,
    ) -> Option<ImageNode> {
        let position = |v: &f64| mapper.position(*v).unwrap_or(f32::NAN);
        let field = |t: Vec<f32>, w: usize, h: usize| {
            ImageData::from_field(t, mapper.lut().to_vec(), w as u32, h as u32)
        };
        if !self.is_curvilinear() {
            let (x, y) = self.tracks(page)?;
            let mut plane = vec![0.0; x.len() * y.len()];
            let rows: Vec<_> = y.cells().zip(plane.chunks_exact_mut(x.len())).collect();
            let threads = parallel::threads_for(x.len() * y.len(), 1 << 18);
            parallel::map(
                rows.into_iter(),
                threads,
                || (),
                |(), (row, out)| {
                    let row = &values[row * self.w..][x.first..=x.last];
                    for (out, v) in out.iter_mut().zip(row) {
                        *out = position(v);
                    }
                    if x.flipped {
                        out.reverse();
                    }
                },
            );
            return Some(self.node(field(plane, x.len(), y.len()), &x, &y));
        }
        let Corners { mut xs, mut ys } = self.corners(page);
        let points = xs.iter().zip(&ys).map(|(&x, &y)| Point::new(x, y));
        let finite = points.filter(|p| p.is_finite());
        let bounds = finite
            .map(|p| Rect::from_points(p, p))
            .reduce(|a, b| a.union(b))?;
        let rect = bounds.intersect(page.shown);
        if rect.is_zero_area() {
            return None;
        }
        for (x, y) in xs.iter_mut().zip(&mut ys) {
            *x = (*x - rect.x0) / rect.width();
            *y = (*y - rect.y0) / rect.height();
        }
        let plane = values[..self.w * self.h].iter().map(position).collect();
        let mut data = field(plane, self.w, self.h);
        data.nearest = self.nearest;
        data.cells = Cells::Quads {
            xs: xs.into(),
            ys: ys.into(),
        };
        Some(ImageNode::new(data, rect))
    }

    fn node(&self, mut data: ImageData, x: &Track, y: &Track) -> ImageNode {
        data.nearest = self.nearest;
        if !(x.is_even() && y.is_even()) {
            data.cells = Cells::Grid {
                xs: x.fractions(),
                ys: y.fractions(),
            };
        }
        let ((x0, x1), (y0, y1)) = (x.ends(), y.ends());
        ImageNode::new(data, Rect::new(x0, y0, x1, y1))
    }

    /// The lines between the cells.
    pub fn lines(&self, page: &Page) -> BezPath {
        let mut path = BezPath::new();
        if !self.is_curvilinear() {
            let Some((x, y)) = self.tracks(page) else {
                return path;
            };
            let ((x0, x1), (y0, y1)) = (x.ends(), y.ends());
            for &e in &x.edges {
                path.move_to((e, y0));
                path.line_to((e, y1));
            }
            for &e in &y.edges {
                path.move_to((x0, e));
                path.line_to((x1, e));
            }
            return path;
        }
        let Corners { xs, ys } = self.corners(page);
        let n = self.w + 1;
        let mut run = |corners: &mut dyn Iterator<Item = usize>| {
            let mut last: Option<Point> = None;
            let mut drawing = false;
            for i in corners {
                let here = Some(Point::new(xs[i], ys[i])).filter(|p| p.is_finite());
                // Pieces that do not come near the visible area are left out.
                let piece = last.zip(here).filter(|&(a, b)| {
                    let r = Rect::from_points(a, b);
                    r.x1 >= page.shown.x0
                        && r.x0 <= page.shown.x1
                        && r.y1 >= page.shown.y0
                        && r.y0 <= page.shown.y1
                });
                if let Some((a, b)) = piece {
                    if !drawing {
                        path.move_to(a);
                    }
                    path.line_to(b);
                }
                drawing = piece.is_some();
                last = here;
            }
        };
        for r in 0..=self.h {
            run(&mut (r * n..(r + 1) * n));
        }
        for c in 0..n {
            run(&mut (c..xs.len()).step_by(n));
        }
        path
    }
}

/// Bars this wide on the page, in points, are told apart by a line between them.
const SEPARATE: f64 = 3.0;

/// Bars from `(x0, y0)` to `(x1, y1)` that touch, as in a histogram, in one
/// shape, so that no seam shows between them. Bars with a missing end are left
/// out. The second path separates neighbors: it runs along the side they share
/// where both are wide enough for that.
pub fn bars(x0: &[f64], y0: &[f64], x1: &[f64], y1: &[f64], page: &Page) -> (BezPath, BezPath) {
    let (mut shape, mut between) = (BezPath::new(), BezPath::new());
    let mut last: Option<Rect> = None;
    for i in 0..x0.len().min(y0.len()).min(x1.len()).min(y1.len()) {
        let x = |v: f64| page.x(v).clamp(page.shown.x0, page.shown.x1);
        let y = |v: f64| page.y(v).clamp(page.shown.y0, page.shown.y1);
        let (a, b) = (
            Point::new(x(x0[i]), y(y0[i])),
            Point::new(x(x1[i]), y(y1[i])),
        );
        let bar = (a.is_finite() && b.is_finite()).then(|| Rect::from_points(a, b));
        if let Some(r) = bar.filter(|r| !r.is_zero_area()) {
            shape.extend(r.path_elements(0.1));
        }
        if let Some((p, q)) = last.zip(bar)
            && p.width().min(q.width()) >= SEPARATE
        {
            let side = if q.x0 >= p.x0 {
                (p.x1, q.x0)
            } else {
                (p.x0, q.x1)
            };
            let (top, bottom) = (p.y0.max(q.y0), p.y1.min(q.y1));
            if (side.0 - side.1).abs() < EVEN && top < bottom {
                between.move_to((side.0, top));
                between.line_to((side.0, bottom));
            }
        }
        last = bar;
    }
    (shape, between)
}

/// Filled contour bands, one path per color: `colors[k]` fills the values from
/// `levels[k]` to `levels[k + 1]`, the top level included.
///
/// Each path covers everything from its level to the top one, and the next is
/// painted over it. Neighbors then overlap instead of meeting, so nothing shows
/// between them.
pub fn contour_bands(
    field: &Field,
    levels: &[f64],
    colors: &[Color],
    page: &Page,
) -> Result<Vec<PathNode>> {
    let top = levels.len().saturating_sub(1);
    if top == 0 || colors.len() != top {
        return Err(format!(
            "filled contours need two or more levels and a color between each two; got {} and {}",
            levels.len(),
            colors.len()
        ));
    }
    // Values on the outermost levels belong to the bands, even if they are off
    // by a rounding error.
    let slack = 1e-9 * (levels[top] - levels[0]);
    let mut levels = levels.to_vec();
    levels[0] -= slack;
    levels[top] = (levels[top] + slack).max(levels[top].next_up());
    let mut tracer = Tracer::new(field, &levels)?;
    let mut nodes = Vec::with_capacity(top);
    for (band, &color) in colors.iter().enumerate() {
        let mut path = BezPath::new();
        tracer.trace(band, top, |ring| {
            let ring = ring.iter().map(|v| page.point(v.x, v.y)).collect();
            let ring = simplify_polyline(&cut(ring, page.shown), 0.05);
            if ring.len() > 2 {
                path.extend(polyline(ring, true));
            }
        });
        nodes.push(PathNode {
            fill: Some(color),
            fill_rule: FillRule::NonZero,
            ..PathNode::new(path)
        });
    }
    Ok(nodes)
}

/// The closed polygon `ring` cut to `r`. Pieces that come apart stay joined
/// along the edges of `r`, out of sight.
fn cut(mut ring: Vec<Point>, r: Rect) -> Vec<Point> {
    let sides: [&dyn Fn(Point) -> f64; 4] =
        [&|p| p.x - r.x0, &|p| r.x1 - p.x, &|p| p.y - r.y0, &|p| {
            r.y1 - p.y
        }];
    for inside in sides {
        if ring.iter().all(|&p| inside(p) >= 0.0) {
            continue;
        }
        let mut kept = Vec::with_capacity(ring.len());
        for (i, &p) in ring.iter().enumerate() {
            let q = ring[(i + 1) % ring.len()];
            let (dp, dq) = (inside(p), inside(q));
            if dp >= 0.0 {
                kept.push(p);
            }
            if (dp >= 0.0) != (dq >= 0.0) {
                kept.push(p.lerp(q, dp / (dp - dq)));
            }
        }
        ring = kept;
    }
    ring
}

#[cfg(test)]
mod tests {
    use super::*;

    /// `x -> 10 log10(x)` across a view of 0 to 30 points: 1 to 1000.
    fn log_page() -> Page {
        let tf = Transform {
            ax: 10.0,
            xscale: Scale::Log,
            ..Transform::IDENTITY
        };
        Page::new(tf, Rect::new(0.0, 0.0, 30.0, 30.0))
    }

    #[test]
    fn cells_reaching_outside_a_log_axis_end_at_the_view() {
        let page = log_page();
        let track = |xs: &[f64], n| Track::new(xs, n, page.across(), |v| page.x(v));
        let t = track(&[-1.0, 0.0, 10.0, 100.0, 1e9], 4).unwrap();
        assert_eq!(t.edges, [-1.0, 10.0, 20.0, 31.0]);
        assert_eq!(t.cells().collect::<Vec<_>>(), [1, 2, 3]);
        // The other way around, the same cells in the opposite order.
        let t = track(&[1e9, 100.0, 10.0, 0.0, -1.0], 4).unwrap();
        assert_eq!(t.edges, [-1.0, 10.0, 20.0, 31.0]);
        assert_eq!(t.cells().collect::<Vec<_>>(), [2, 1, 0]);
        // Centers lie midway between their edges on the page.
        let t = track(&[1.0, 10.0, 100.0], 3).unwrap();
        assert_eq!(t.edges, [-1.0, 5.0, 15.0, 25.0]);
        assert!(track(&[-3.0, -2.0, -1.0], 2).is_none());
        assert!(track(&[1e4, 1e5, 1e6], 2).is_none());
    }

    #[test]
    fn only_evenly_spaced_cells_stay_as_they_are() {
        let page = Page::new(Transform::IDENTITY, Rect::new(0.0, 0.0, 30.0, 30.0));
        let node = |xs: &[f64]| {
            let mesh = Mesh {
                w: 2,
                h: 1,
                xs,
                ys: &[0.0, 1.0],
                nearest: false,
            };
            mesh.image(&[9; 8], &page).unwrap()
        };
        assert!(matches!(node(&[0.0, 5.0, 10.0]).data.cells, Cells::Even));
        let uneven = node(&[0.0, 1.0, 10.0]);
        assert!(matches!(&uneven.data.cells, Cells::Grid { xs, .. } if **xs == [0.0, 0.1, 1.0]));
        // Zoomed in, only what shows is kept.
        let zoomed = node(&[-1e9, 15.0, 1e9]);
        assert_eq!(zoomed.rect, Rect::new(-1.0, 0.0, 31.0, 1.0));
    }

    #[test]
    fn a_plain_grid_is_told_from_a_curvilinear_one() {
        let axes = grid_axes(&[1.0, 5.0, 1.0, 5.0], &[2.0, 2.0, 3.0, 3.0], 2);
        assert_eq!(axes, Some((vec![1.0, 5.0], vec![2.0, 3.0])));
        assert!(grid_axes(&[0.0, 2.0, 1.0, 5.0], &[0.0, 1.0, 4.0, 4.0], 2).is_none());
    }

    #[test]
    fn bars_leave_out_missing_ones_and_separate_wide_ones() {
        let page = log_page();
        let (x0, x1) = ([0.0, 10.0, 100.0], [10.0, 100.0, 1000.0]);
        let tops = [5.0, f64::NAN, 3.0];
        let (shape, between) = bars(&x0, &[0.0; 3], &x1, &tops, &page);
        assert_eq!(shape.area(), 11.0 * 5.0 + 10.0 * 3.0);
        assert!(between.elements().is_empty());
        let (_, between) = bars(&x0, &[0.0; 3], &x1, &[5.0, 2.0, 3.0], &page);
        let lines = between.bounding_box();
        assert_eq!((lines.x0, lines.x1, lines.y1), (10.0, 20.0, 2.0));
    }

    /// The bands of `v = x` are upright strips, each reaching to the top level.
    #[test]
    fn bands_nest_up_to_the_top_level() {
        let xs = [0.0, 10.0, 20.0, 30.0];
        let values: Vec<f64> = [xs, xs].concat();
        let field = Field::new(&values, 4, 2, &xs, &[0.0, 30.0]).unwrap();
        let page = Page::new(Transform::IDENTITY, Rect::new(0.0, 0.0, 30.0, 30.0));
        let colors = [Color::BLACK, Color::WHITE];
        let bands = contour_bands(&field, &[4.0, 15.0, 25.0], &colors, &page).unwrap();
        let reach = |k: usize| {
            let r = bands[k].geometry.bounding_box();
            [r.x0, r.x1, bands[k].geometry.area().abs()].map(|v| (v * 1e3).round() / 1e3)
        };
        assert_eq!(reach(0), [4.0, 25.0, 630.0]);
        assert_eq!(reach(1), [15.0, 25.0, 300.0]);
        assert!(contour_bands(&field, &[4.0], &[], &page).is_err());
    }

    #[test]
    fn a_ring_is_cut_to_the_visible_area() {
        let r = Rect::new(0.0, 0.0, 10.0, 10.0);
        let ring = |p: &[(f64, f64)]| cut(p.iter().map(|&p| p.into()).collect(), r);
        let area = |p: Vec<Point>| polyline(p, true).area();
        assert_eq!(
            area(ring(&[(-1e9, 2.0), (1e9, 2.0), (1e9, 7.0), (-1e9, 7.0)])),
            50.0
        );
        assert_eq!(area(ring(&[(5.0, 5.0), (25.0, 5.0), (5.0, 25.0)])), 25.0);
        assert!(ring(&[(20.0, 1.0), (30.0, 1.0), (30.0, 9.0)]).is_empty());
    }
}
