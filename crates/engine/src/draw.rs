//! Batched drawing: turns columns of data coordinates into scene nodes in one
//! pass, so a mark with a million points costs one call, not a million.
//!
//! Every function takes a [`Transform`]; pass [`Transform::IDENTITY`] to draw
//! in device points. A value outside a scale's domain is a gap for points and
//! lines; for the end of an extended shape (a bar's base at 0 on a log axis) it
//! lies past the edge of the plot. A NaN end means the shape is missing.
//!
//! Geometry is cut to the transform's bounds before it is stored, so no
//! coordinate, however large, reaches a renderer.

use kurbo::{Affine, BezPath, Circle, Point, Rect, Shape, Vec2};

use crate::geometry::{
    MARGIN, Transform, clip_polygon, clip_polyline, clip_segment, dashes, marker_is_stroked,
    marker_path, polyline, settle, simplify_polyline,
};
use crate::kernels::ColorMapper;
use crate::scene::{
    ClipPath, Color, FillRule, Group, LineCap, LineJoin, MarkerNode, Node, PathNode, Scene, Stroke,
};
use crate::text::text_outline;

/// A scene under construction, with a stack of open groups.
#[derive(Clone)]
pub struct SceneBuilder {
    scene: Scene,
    stack: Vec<Group>,
}

impl SceneBuilder {
    pub fn new(width: f64, height: f64) -> Self {
        Self {
            scene: Scene::new(kurbo::Size::new(width, height)),
            stack: Vec::new(),
        }
    }

    /// What is drawn so far where drawing goes on: in the innermost open group.
    pub fn nodes(&self) -> &[Node] {
        self.stack.last().map_or(&self.scene.nodes, |g| &g.children)
    }

    pub fn push(&mut self, node: impl Into<Node>) {
        match self.stack.last_mut() {
            Some(group) => group.children.push(node.into()),
            None => self.scene.push(node),
        }
    }

    /// Open a group: children are transformed by `transform`, clipped to
    /// `clip` (in the group's own coordinates) and composited at `opacity`.
    /// `name` says what they are.
    pub fn begin_group(
        &mut self,
        name: Option<String>,
        transform: Affine,
        clip: Option<ClipPath>,
        opacity: f32,
        raster: bool,
    ) {
        self.stack.push(Group {
            name,
            transform,
            clip,
            opacity,
            raster,
            children: Vec::new(),
        });
    }

    pub fn end_group(&mut self) {
        // PDF viewers paint the pixels that a clip without an area touches.
        let hides = |c: &ClipPath| c.geometry.control_box().area() == 0.0;
        if let Some(group) = self.stack.pop()
            && !group.clip.as_ref().is_some_and(hides)
        {
            self.push(group);
        }
    }

    /// The finished scene. Groups left open are closed.
    pub fn scene(&self) -> Scene {
        let mut all = self.clone();
        while !all.stack.is_empty() {
            all.end_group();
        }
        all.scene
    }

    /// Borrow the scene directly when no groups are open (the common case for
    /// rendering), avoiding a copy.
    pub fn finished(&self) -> Option<&Scene> {
        self.stack.is_empty().then_some(&self.scene)
    }
}

/// A polygonal clip region. One without an area hides everything.
pub fn clip_path(xs: &[f64], ys: &[f64]) -> ClipPath {
    let everywhere = Transform::IDENTITY;
    let pts = outline(xs, ys, &everywhere, everywhere.view)
        .map(|pts| clip_polygon(pts, everywhere.view))
        .filter(|pts| pts.len() >= 3);
    ClipPath {
        geometry: match pts {
            Some(pts) => polyline(pts, true),
            None => Rect::ZERO.to_path(0.1),
        },
        rule: FillRule::NonZero,
    }
}

pub fn clip_circle(cx: f64, cy: f64, r: f64) -> ClipPath {
    ClipPath {
        geometry: Circle::new(Point::new(cx, cy), r).to_path(0.05),
        rule: FillRule::NonZero,
    }
}

/// How a path is painted. Either part may be absent.
#[derive(Clone, Debug, Default)]
pub struct Paint {
    pub fill: Option<Color>,
    pub stroke: Option<Stroke>,
}

impl Paint {
    fn stroke(stroke: Stroke) -> Paint {
        Paint {
            fill: None,
            stroke: Some(stroke),
        }
    }

    /// The paint of the `i`-th of many shapes, `fills` giving each its color.
    fn for_item(&self, fills: &[u8], i: usize, sealed: bool) -> Paint {
        let mut paint = self.clone();
        if !fills.is_empty() {
            paint.fill = color_at(fills, i);
        }
        if sealed {
            seal(&mut paint);
        }
        paint
    }

    fn node(&self, geometry: BezPath) -> Node {
        Node::Path(PathNode {
            geometry,
            fill: self.fill,
            fill_rule: FillRule::NonZero,
            stroke: self.stroke.clone(),
        })
    }
}

/// Give an opaque, unstroked cell a hairline in its own color, so that no
/// background shows between it and its neighbors.
fn seal(p: &mut Paint) {
    if p.stroke.is_none() && p.fill.is_some_and(|c| c.a == 255) {
        p.stroke = p.fill.map(|c| Stroke {
            join: LineJoin::Round,
            ..Stroke::new(c, 0.5)
        });
    }
}

/// Per-element fill colors: flat RGBA bytes, four per element.
fn color_at(colors: &[u8], i: usize) -> Option<Color> {
    colors
        .get(i * 4..i * 4 + 4)
        .map(|c| Color::rgba(c[0], c[1], c[2], c[3]))
}

/// How far from its geometry a stroke can draw. A mitered corner reaches the
/// furthest: ten half-widths, at PDF's miter limit.
fn reach(stroke: Option<&Stroke>) -> f64 {
    MARGIN + stroke.map_or(0.0, |s| 5.0 * s.width)
}

/// Stroke `runs` as one path, so a translucent line does not darken where it
/// crosses itself.
fn stroke_runs(
    out: &mut SceneBuilder,
    runs: impl IntoIterator<Item = Vec<Point>>,
    tf: &Transform,
    stroke: &Stroke,
) {
    let cut = tf.cut(reach(Some(stroke)));
    let mut geometry = BezPath::new();
    for run in runs {
        for piece in clip_polyline(run, cut, stroke.dash_length()) {
            if piece.len() >= 2 {
                geometry.extend(polyline(piece, false));
            }
        }
    }
    if !geometry.elements().is_empty() {
        out.push(Paint::stroke(stroke.clone()).node(geometry));
    }
}

/// Draw one closed polygon.
fn closed(out: &mut SceneBuilder, pts: Vec<Point>, tf: &Transform, mut paint: Paint) {
    let cut = tf.cut(reach(paint.stroke.as_ref()));
    // A dashed outline that is cut becomes a line, which keeps its dashes in place.
    let dashed = paint
        .stroke
        .take_if(|s| s.dash.is_some() && pts.iter().any(|&p| !cut.contains(p)));
    let ring = dashed.map(|stroke| (pts.iter().chain(pts.first()).copied().collect(), stroke));
    let area = clip_polygon(pts, cut);
    if area.len() >= 3 {
        out.push(paint.node(polyline(area, true)));
    }
    if let Some((ring, stroke)) = ring {
        stroke_runs(out, [ring], tf, &stroke);
    }
}

/// A line through `(xs[i], ys[i])`, or with `close` a polygon. Points that
/// cannot be placed split it into separate runs. With `simplify`, vertices a
/// line does not need to stay within that many device points are dropped.
pub fn path(
    out: &mut SceneBuilder,
    xs: &[f64],
    ys: &[f64],
    tf: &Transform,
    paint: &Paint,
    close: bool,
    simplify: Option<f64>,
) {
    let mut runs = Vec::new();
    let mut run = Vec::new();
    // The vertices before `rough` are simplified. Going block by block keeps a
    // long recording in the processor's cache.
    let mut rough = 0;
    let simplify = |run: &mut Vec<Point>, rough: usize| -> usize {
        if let Some(tol) = simplify {
            let kept = simplify_polyline(&run[rough..], tol);
            run.truncate(rough);
            run.extend(kept);
        }
        run.len().saturating_sub(1)
    };
    for (&x, &y) in xs.iter().zip(ys) {
        match tf.point(x, y) {
            Some(p) => {
                run.push(p);
                if run.len() - rough > 4096 {
                    rough = simplify(&mut run, rough);
                }
            }
            None if run.is_empty() => {}
            None => {
                simplify(&mut run, rough);
                runs.push(std::mem::take(&mut run));
                rough = 0;
            }
        }
    }
    simplify(&mut run, rough);
    runs.push(run);
    if close {
        for run in runs {
            closed(out, run, tf, paint.clone());
        }
    } else if let Some(stroke) = &paint.stroke {
        stroke_runs(out, runs, tf, stroke);
    }
}

/// A line whose color follows `values` through `mapper`. `values` belong to the
/// points: each segment takes the color of the mean of its ends or, with
/// `nearest`, each half the color of its own end. With one value less than there
/// are points, they belong to the segments. Consecutive pieces that land on
/// the same colormap entry are joined into one path, so a slowly varying
/// value costs a few paths, not one per segment. Non-finite points or values
/// leave gaps.
#[allow(clippy::too_many_arguments)]
pub fn colored_line(
    out: &mut SceneBuilder,
    xs: &[f64],
    ys: &[f64],
    values: &[f64],
    tf: &Transform,
    mapper: &ColorMapper,
    nearest: bool,
    stroke: &Stroke,
    simplify: Option<f64>,
) {
    // The runs of one color: (color, distance since the last gap, vertices).
    let mut runs: Vec<([u8; 4], f64, Vec<Point>)> = Vec::new();
    let mut along: Option<f64> = None;
    let mut last: Option<Point> = None;
    let per_segment = values.len() < xs.len();
    for (i, (&x, &y)) in xs.iter().zip(ys).enumerate() {
        let here = tf.point(x, y);
        let ends = last.zip(here);
        last = here;
        let Some((a, b)) = ends else {
            along = None;
            continue;
        };
        let middle = a.midpoint(b);
        let pieces: &[(Point, Point, f64)] = if per_segment {
            &[(a, b, values[i - 1])]
        } else if nearest {
            &[(a, middle, values[i - 1]), (middle, b, values[i])]
        } else {
            &[(a, b, f64::midpoint(values[i - 1], values[i]))]
        };
        for &(a, b, value) in pieces {
            let position = mapper.position(value);
            along = position.map(|_| {
                let color = mapper.color(position);
                match runs.last_mut() {
                    Some((own, _, run)) if along.is_some() && *own == color => run.push(b),
                    _ => runs.push((color, along.unwrap_or(0.0), vec![a, b])),
                }
                along.unwrap_or(0.0) + (b - a).hypot()
            });
        }
    }

    let cut = tf.cut(reach(Some(stroke)));
    let mut parts: Vec<(Color, BezPath)> = Vec::new();
    for ([r, g, b, a], start, run) in runs {
        let mut geometry = BezPath::new();
        for piece in clip_polyline(run, cut, stroke.dash_length()) {
            // Dashes are cut here, as the pattern runs on from color to color.
            let lines = match &stroke.dash {
                Some(pattern) => dashes(&piece, pattern, start),
                None => vec![piece],
            };
            for mut line in lines {
                if let Some(tol) = simplify {
                    line = simplify_polyline(&line, tol);
                }
                geometry.extend(polyline(line, false));
            }
        }
        if a > 0 && !geometry.elements().is_empty() {
            parts.push((Color::rgba(r, g, b, a), geometry));
        }
    }
    layered(out, parts, stroke);
}

/// The parts of a line in several colors. They overlap at their round caps, so they
/// are made translucent together.
fn layered(out: &mut SceneBuilder, parts: Vec<(Color, BezPath)>, stroke: &Stroke) {
    let alpha = parts.iter().map(|(c, _)| c.a).max().unwrap_or(0);
    let grouped = parts.len() > 1 && (1..255).contains(&alpha);
    if grouped {
        let opacity = f32::from(alpha) / 255.0;
        out.begin_group(None, Affine::IDENTITY, None, opacity, false);
    }
    for (mut color, geometry) in parts {
        if grouped {
            color.a = (u32::from(color.a) * 255 / u32::from(alpha)) as u8;
        }
        let solid = Stroke {
            color,
            dash: None,
            ..stroke.clone()
        };
        out.push(Paint::stroke(solid).node(geometry));
    }
    if grouped {
        out.end_group();
    }
}

/// The device corners of a shape reaching from data point `a` to `b`, or `None`
/// if one is missing or the shape lies wholly past one end of an axis.
fn extent(tf: &Transform, a: (f64, f64), b: (f64, f64), edge: Rect) -> Option<(Point, Point)> {
    let (p, q) = (tf.corner(a.0, a.1)?, tf.corner(b.0, b.1)?);
    let gone = |u: f64, v: f64| u.is_infinite() && u == v;
    (!gone(p.x, q.x) && !gone(p.y, q.y)).then(|| (settle(p, edge), settle(q, edge)))
}

/// Independent straight segments from `(x0, y0)` to `(x1, y1)`, as one path.
/// `phase` (optional) is how far into the dash pattern each one starts, for the
/// segments of a dashed line drawn out of order.
#[allow(clippy::too_many_arguments)]
pub fn segments(
    out: &mut SceneBuilder,
    x0: &[f64],
    y0: &[f64],
    x1: &[f64],
    y1: &[f64],
    tf: &Transform,
    stroke: &Stroke,
    phase: &[f64],
) {
    let geometry = segment_path([x0, y0, x1, y1], tf, stroke, phase);
    let mut stroke = stroke.clone();
    if !phase.is_empty() {
        stroke.dash = None; // cut into the path
    }
    if !geometry.elements().is_empty() {
        out.push(Paint::stroke(stroke).node(geometry));
    }
}

/// `segments` with four bytes of color for each.
pub fn colored_segments(
    out: &mut SceneBuilder,
    [x0, y0, x1, y1]: [&[f64]; 4],
    tf: &Transform,
    stroke: &Stroke,
    phase: &[f64],
    colors: &[u8],
) {
    let mut parts = Vec::new();
    let mut start = 0;
    for run in colors.as_chunks::<4>().0.chunk_by(|a, b| a == b) {
        let end = start + run.len();
        let ends = [x0, y0, x1, y1].map(|c| &c[start..end]);
        let geometry = segment_path(ends, tf, stroke, phase.get(start..end).unwrap_or(&[]));
        if run[0][3] > 0 && !geometry.elements().is_empty() {
            let [r, g, b, a] = run[0];
            parts.push((Color::rgba(r, g, b, a), geometry));
        }
        start = end;
    }
    layered(out, parts, stroke);
}

fn segment_path(
    [x0, y0, x1, y1]: [&[f64]; 4],
    tf: &Transform,
    stroke: &Stroke,
    phase: &[f64],
) -> BezPath {
    let margin = reach(Some(stroke));
    let (cut, edge) = (tf.cut(margin), tf.edge(margin));
    let mut geometry = BezPath::new();
    for i in 0..x0.len().min(y0.len()).min(x1.len()).min(y1.len()) {
        // Only a segment along an axis has a direction to go on in.
        let ends = if x0[i] == x1[i] || y0[i] == y1[i] {
            extent(tf, (x0[i], y0[i]), (x1[i], y1[i]), edge)
        } else {
            tf.point(x0[i], y0[i]).zip(tf.point(x1[i], y1[i]))
        };
        let Some((a, b)) = ends else { continue };
        match &stroke.dash {
            None => {
                if let Some((a, b)) = clip_segment(a, b, cut) {
                    geometry.move_to(a);
                    geometry.line_to(b);
                }
            }
            Some(pattern) => {
                for piece in clip_polyline(vec![a, b], cut, stroke.dash_length()) {
                    let lines = match phase.get(i) {
                        Some(&start) => dashes(&piece, pattern, start),
                        None => vec![piece],
                    };
                    for line in lines {
                        geometry.extend(polyline(line, false));
                    }
                }
            }
        }
    }
    geometry
}

/// The caps of error bars from `(x0, y0)` to `(x1, y1)`: at each end a line across
/// that is `half` points long either way. An end outside a scale's domain has none.
#[allow(clippy::too_many_arguments)]
pub fn caps(
    out: &mut SceneBuilder,
    x0: &[f64],
    y0: &[f64],
    x1: &[f64],
    y1: &[f64],
    tf: &Transform,
    half: f64,
    vertical: bool,
    stroke: &Stroke,
) {
    let cut = tf.cut(half + reach(Some(stroke)));
    let across = if vertical {
        Vec2::new(half, 0.0)
    } else {
        Vec2::new(0.0, half)
    };
    let mut geometry = BezPath::new();
    for i in 0..x0.len().min(y0.len()).min(x1.len()).min(y1.len()) {
        let ends = [(x0[i], y0[i]), (x1[i], y1[i])];
        if ends.iter().any(|(x, y)| x.is_nan() || y.is_nan()) {
            continue; // no bar
        }
        for p in ends.iter().filter_map(|&(x, y)| tf.point(x, y)) {
            if cut.contains(p) {
                geometry.move_to(p - across);
                geometry.line_to(p + across);
            }
        }
    }
    if !geometry.elements().is_empty() {
        out.push(Paint::stroke(stroke.clone()).node(geometry));
    }
}

/// Arrows from `(x0, y0)` to `(x1, y1)`, each a line and a filled head, or with a
/// `width` of 0 the head alone. `head` is its length and half its width in points.
#[allow(clippy::too_many_arguments)]
pub fn arrows(
    out: &mut SceneBuilder,
    x0: &[f64],
    y0: &[f64],
    x1: &[f64],
    y1: &[f64],
    tf: &Transform,
    color: Color,
    width: f64,
    head: (f64, f64),
) {
    let stroke = Stroke {
        cap: LineCap::Round,
        ..Stroke::new(color, width)
    };
    let fill = Paint {
        fill: Some(color),
        stroke: None,
    };
    for i in 0..x0.len().min(y0.len()).min(x1.len()).min(y1.len()) {
        let ends = tf.point(x0[i], y0[i]).zip(tf.point(x1[i], y1[i]));
        let Some((from, to)) = ends.filter(|(a, b)| a != b) else {
            continue;
        };
        let along = (to - from).normalize();
        let shaft = width > 0.0;
        let long = if shaft {
            head.0.min((to - from).hypot())
        } else {
            head.0
        };
        let base = to - along * long;
        if shaft {
            stroke_runs(out, [vec![from, base]], tf, &stroke);
        }
        let side = Vec2::new(-along.y, along.x) * head.1;
        closed(out, vec![to, base + side, base - side], tf, fill.clone());
    }
}

/// Axis-aligned rectangles spanning `x0..x1` by `y0..y1`, one node each so
/// overlapping translucent rectangles blend like separate shapes. `fills`
/// (flat RGBA, optional) overrides the paint's fill per rectangle; `sealed`
/// closes the seams between cells that share edges.
#[allow(clippy::too_many_arguments)]
pub fn rects(
    out: &mut SceneBuilder,
    x0: &[f64],
    y0: &[f64],
    x1: &[f64],
    y1: &[f64],
    tf: &Transform,
    paint: &Paint,
    fills: &[u8],
    sealed: bool,
) {
    let margin = reach(paint.stroke.as_ref());
    let (cut, edge) = (tf.cut(margin), tf.edge(margin));
    for i in 0..x0.len().min(y0.len()).min(x1.len()).min(y1.len()) {
        let Some((a, b)) = extent(tf, (x0[i], y0[i]), (x1[i], y1[i]), edge) else {
            continue;
        };
        let r = Rect::from_points(a, b);
        if r.overlaps(cut) {
            let paint = paint.for_item(fills, i, sealed);
            out.push(paint.node(r.intersect(cut).to_path(0.1)));
        }
    }
}

/// The device vertices of a polygon, or `None` if it is missing (a vertex is
/// NaN) or lies wholly past one end of an axis.
fn outline(xs: &[f64], ys: &[f64], tf: &Transform, edge: Rect) -> Option<Vec<Point>> {
    let corners = xs.iter().zip(ys).map(|(&x, &y)| tf.corner(x, y));
    let pts = corners.collect::<Option<Vec<Point>>>()?;
    let first = *pts.first()?;
    let gone = first.x.is_infinite() && pts.iter().all(|p| p.x == first.x)
        || first.y.is_infinite() && pts.iter().all(|p| p.y == first.y);
    (!gone).then(|| pts.into_iter().map(|p| settle(p, edge)).collect())
}

/// Closed polygons, the `k`-th taking the next `counts[k]` vertices. `fills`
/// and `sealed` are as for [`rects`].
#[allow(clippy::too_many_arguments)]
pub fn polygons(
    out: &mut SceneBuilder,
    xs: &[f64],
    ys: &[f64],
    counts: &[u32],
    tf: &Transform,
    paint: &Paint,
    fills: &[u8],
    sealed: bool,
) {
    let edge = tf.edge(reach(paint.stroke.as_ref()));
    let mut start = 0usize;
    for (k, &count) in counts.iter().enumerate() {
        let end = (start + count as usize).min(xs.len()).min(ys.len());
        if let Some(pts) = outline(&xs[start..end], &ys[start..end], tf, edge) {
            closed(out, pts, tf, paint.for_item(fills, k, sealed));
        }
        start = end;
    }
}

/// A band of `color` around the letters and lines of a text, `width` points to each
/// side of them, to set it off from what is behind.
pub fn halo(out: &mut SceneBuilder, text: &[Node], color: Color, width: f64) {
    let around = |line: f64| {
        Some(Stroke {
            cap: LineCap::Round,
            join: LineJoin::Round,
            ..Stroke::new(color, line + 2.0 * width)
        })
    };
    let mut whole = BezPath::new();
    for node in text {
        match node {
            Node::Text(t) => whole.extend(text_outline(t)),
            Node::Path(p) => {
                // The bar of a fraction or the sign of a root.
                let line = p.stroke.as_ref().map_or(0.0, |s| s.width);
                out.push(PathNode {
                    fill: p.fill.map(|_| color),
                    stroke: around(line),
                    ..p.clone()
                });
            }
            _ => {}
        }
    }
    if !whole.elements().is_empty() {
        out.push(PathNode {
            fill: Some(color),
            stroke: around(0.0),
            ..PathNode::new(whole)
        });
    }
}

/// The two sides of a band on the page, with fewer vertices where they are dense.
///
/// A line may go to its extremes and on, as its width covers the rest. An area
/// may not: an edge with rare spikes would come out as dark as one that is up
/// half of the time. So where many points share a [`COLUMN`], both sides are put
/// in order of size there, which moves nothing further than that and leaves as
/// much of every height covered as before. A few points then trace them.
struct Sides {
    swap: bool,
    lo: Vec<Point>,
    hi: Vec<Point>,
    /// The points of the open column: where along the band, and its two sides.
    column: Vec<(f64, f64, f64)>,
    /// Whether the sides are to rise in the next column put in order.
    rise: bool,
}

/// The width in points of the parts in which a band's sides may be reordered.
const COLUMN: f64 = 0.2;
/// Up to this many points in one stay as they are.
const FEW: usize = 16;
/// How far, in points, a side traced by fewer points may be off.
const OFF: f64 = 0.05;

impl Sides {
    fn new(swap: bool) -> Self {
        Self {
            swap,
            lo: Vec::new(),
            hi: Vec::new(),
            column: Vec::new(),
            rise: true,
        }
    }

    fn push(&mut self, lo: Point, hi: Point) {
        let (at, lo, hi) = if self.swap {
            (lo.y, lo.x, hi.x)
        } else {
            (lo.x, lo.y, hi.y)
        };
        let first = self.column.first();
        if first.is_some_and(|c| (at - c.0).abs() > COLUMN) {
            self.close();
        }
        self.column.push((at, lo, hi));
    }

    /// Add the open column to the sides.
    fn close(&mut self) {
        let column = std::mem::take(&mut self.column);
        let steps = column.windows(2).map(|w| w[1].0 - w[0].0);
        let dense = column.len() > FEW
            && one_way(steps)
            // Where the sides cross, each has to stay beside the other.
            && one_way(column.iter().map(|c| c.2 - c.1));
        let lo = column.iter().map(|c| (c.0, c.1)).collect();
        let hi = column.iter().map(|c| (c.0, c.2)).collect();
        for (side, points) in [(&mut self.lo, lo), (&mut self.hi, hi)] {
            let points = if dense {
                ordered(points, self.rise)
            } else {
                points
            };
            let place = |(at, v)| if self.swap { (v, at) } else { (at, v) };
            side.extend(points.into_iter().map(|p| Point::from(place(p))));
        }
        self.rise ^= dense;
    }

    /// The outline of the band so far, leaving nothing.
    fn take(&mut self) -> Vec<Point> {
        self.close();
        self.rise = true;
        let mut outline = std::mem::take(&mut self.lo);
        outline.extend(self.hi.drain(..).rev());
        outline
    }
}

/// Whether no two of these differ in sign.
fn one_way(steps: impl Iterator<Item = f64>) -> bool {
    let (mut up, mut down) = (false, false);
    for step in steps {
        up |= step > 0.0;
        down |= step < 0.0;
    }
    !(up && down)
}

/// The values of `(position, value)` points in order of size, traced by few
/// points: the smallest and largest values and ever fewer of those between them,
/// without those that a straight line does as well.
fn ordered(points: Vec<(f64, f64)>, rise: bool) -> Vec<(f64, f64)> {
    let last = points.len() - 1;
    let (from, to) = (points[0].0, points[last].0);
    let mut values: Vec<f64> = points.into_iter().map(|p| p.1).collect();
    values.sort_unstable_by(f64::total_cmp);
    if !rise {
        values.reverse();
    }
    let near = std::iter::successors(Some(1), |i| Some(i * 2)).take_while(|i| i * 2 < last);
    let mut ranks: Vec<usize> = near.flat_map(|i| [i, last - i]).chain([0, last]).collect();
    ranks.sort_unstable();
    let line = |a: usize, b: usize, i: usize| {
        values[a] + (values[b] - values[a]) * (i - a) as f64 / (b - a) as f64
    };
    let mut kept = vec![0];
    for (k, &rank) in ranks.iter().enumerate().skip(1) {
        // Go on to the next one while a line there passes the ones between.
        let start = kept[kept.len() - 1];
        let passes = |to: usize| {
            let between = ranks.iter().filter(|&&i| i > start && i < to);
            between
                .into_iter()
                .all(|&i| (line(start, to, i) - values[i]).abs() <= OFF)
        };
        if !ranks.get(k + 1).is_some_and(|&next| passes(next)) {
            kept.push(rank);
        }
    }
    let along = |i: usize| from + (to - from) * i as f64 / last as f64;
    kept.into_iter().map(|i| (along(i), values[i])).collect()
}

/// The region between `lo` and `hi` along `seq` (filled band), split wherever
/// one of the three is missing. With `swap`, `seq` runs along y and the band
/// extends in x. Of the points only those are filled that `shown` has a nonzero
/// byte for, unless it is empty, and from them on to where the sides cross.
#[allow(clippy::too_many_arguments)]
pub fn band(
    out: &mut SceneBuilder,
    seq: &[f64],
    lo: &[f64],
    hi: &[f64],
    shown: &[u8],
    tf: &Transform,
    fill: Color,
    swap: bool,
) {
    let (cut, edge) = (tf.cut(MARGIN), tf.edge(MARGIN));
    let at = |s: f64, v: f64| {
        let p = if swap {
            tf.corner(v, s)
        } else {
            tf.corner(s, v)
        }?;
        let along = if swap { p.y } else { p.x };
        along.is_finite().then(|| settle(p, edge))
    };
    let mut geometry = BezPath::new();
    let mut sides = Sides::new(swap);
    let mut finish = |sides: &mut Sides| {
        let area = clip_polygon(sides.take(), cut);
        if area.len() >= 3 {
            geometry.extend(polyline(area, true));
        }
    };
    let gap = |(a, b): (Point, Point)| if swap { b.x - a.x } else { b.y - a.y };
    let mut last = None;
    for i in 0..seq.len().min(lo.len()).min(hi.len()) {
        let ends = at(seq[i], lo[i]).zip(at(seq[i], hi[i]));
        let on = shown.is_empty() || shown.get(i).is_some_and(|&s| s != 0);
        // Where the sides cross between a point that is filled and one that is not.
        let cross = match (last, ends) {
            (Some((before, was)), Some(now)) if was != on => {
                let (g0, g1) = (gap(before), gap(now));
                (g0 * g1 <= 0.0 && g0 != g1).then(|| before.0.lerp(now.0, g0 / (g0 - g1)))
            }
            _ => None,
        };
        if let Some(p) = cross {
            sides.push(p, p);
        }
        match ends {
            Some((a, b)) if on => sides.push(a, b),
            _ => finish(&mut sides),
        }
        last = ends.map(|e| (e, on));
    }
    finish(&mut sides);
    if !geometry.elements().is_empty() {
        let paint = Paint {
            fill: Some(fill),
            stroke: None,
        };
        out.push(paint.node(geometry));
    }
}

/// A marker stamped at every point in sight. `colors` (flat RGBA, optional) gives each
/// point its own fill.
#[allow(clippy::too_many_arguments)]
pub fn markers(
    xs: &[f64],
    ys: &[f64],
    tf: &Transform,
    marker: &str,
    diameter: f64,
    fill: Option<Color>,
    colors: &[u8],
    edge: Option<Stroke>,
) -> MarkerNode {
    let n = xs.len().min(ys.len());
    let cut = tf.cut(diameter + reach(edge.as_ref()));
    let shape = marker_path(marker, diameter / 2.0);
    let per_point = !colors.is_empty();
    let mut positions = Vec::with_capacity(n);
    let mut point_colors = Vec::with_capacity(if per_point { n } else { 0 });
    for i in 0..n {
        if let Some(p) = tf.point(xs[i], ys[i]).filter(|&p| cut.contains(p)) {
            if per_point {
                let Some(c) = color_at(colors, i) else { break };
                point_colors.push(c);
            }
            positions.push(p);
        }
    }
    if marker_is_stroked(marker) {
        let color = edge
            .as_ref()
            .map(|s| s.color)
            .or(fill)
            .unwrap_or(Color::BLACK);
        let width = edge.as_ref().map_or(1.0, |s| s.width).max(1.0);
        return MarkerNode {
            marker: shape,
            fill: None,
            fill_rule: FillRule::NonZero,
            stroke: Some(Stroke {
                cap: LineCap::Round,
                ..Stroke::new(color, width)
            }),
            positions,
            colors: None,
        };
    }
    MarkerNode {
        marker: shape,
        fill: if per_point {
            point_colors.first().copied()
        } else {
            fill
        },
        fill_rule: FillRule::NonZero,
        stroke: edge,
        positions,
        colors: per_point.then_some(point_colors),
    }
}

/// [`markers`] of a diameter each, drawn one by one. Those without a size are left out.
#[allow(clippy::too_many_arguments)]
pub fn sized_markers(
    out: &mut SceneBuilder,
    xs: &[f64],
    ys: &[f64],
    tf: &Transform,
    marker: &str,
    diameters: &[f64],
    fill: Option<Color>,
    colors: &[u8],
    edge: Option<&Stroke>,
) {
    for (i, ((&x, &y), &d)) in xs.iter().zip(ys).zip(diameters).enumerate() {
        let Some(p) = tf.point(x, y).filter(|_| d > 0.0) else {
            continue;
        };
        if !tf.cut(d + reach(edge)).contains(p) {
            continue;
        }
        let own = if colors.is_empty() {
            fill
        } else {
            color_at(colors, i)
        };
        let paint = if marker_is_stroked(marker) {
            let color = edge.map(|s| s.color).or(own).unwrap_or(Color::BLACK);
            Paint::stroke(Stroke {
                cap: LineCap::Round,
                ..Stroke::new(color, edge.map_or(1.0, |s| s.width).max(1.0))
            })
        } else {
            Paint {
                fill: own,
                stroke: edge.cloned(),
            }
        };
        let shape = marker_path(marker, d / 2.0);
        out.push(paint.node(Affine::translate(p.to_vec2()) * shape));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    use crate::geometry::Scale;

    const NAN: f64 = f64::NAN;

    /// What `f` draws, on a 100 x 50 plot showing 0.1 to 1000 on a log y axis
    /// and 0 to 10 on a linear x axis.
    fn on_log(f: impl FnOnce(&mut SceneBuilder, &Transform)) -> Vec<PathNode> {
        let view = Rect::new(0.0, 0.0, 100.0, 50.0);
        let tf = Transform {
            ax: 10.0,
            bx: 0.0,
            ay: -12.5,
            by: 37.5,
            xscale: Scale::Linear,
            yscale: Scale::Log,
            view,
            bounds: view,
        };
        drawn(|out| f(out, &tf))
    }

    fn drawn(f: impl FnOnce(&mut SceneBuilder)) -> Vec<PathNode> {
        let mut out = SceneBuilder::new(100.0, 50.0);
        f(&mut out);
        let mut nodes = out.scene().nodes;
        if let [Node::Group(g)] = &nodes[..] {
            nodes = g.children.clone();
        }
        nodes
            .into_iter()
            .map(|n| match n {
                Node::Path(p) => p,
                other => panic!("expected a path, got {other:?}"),
            })
            .collect()
    }

    fn subpaths(p: &PathNode) -> usize {
        let starts = |e: &&kurbo::PathEl| matches!(e, kurbo::PathEl::MoveTo(_));
        p.geometry.elements().iter().filter(starts).count()
    }

    #[test]
    fn nan_breaks_a_line_into_runs() {
        let xs = [0.0, 1.0, NAN, 3.0, 4.0];
        let ys = [0.0, 1.0, 2.0, 3.0, 4.0];
        let paint = Paint::stroke(Stroke::default());
        let nodes = drawn(|out| path(out, &xs, &ys, &Transform::IDENTITY, &paint, false, None));
        assert_eq!(nodes.len(), 1);
        assert_eq!(subpaths(&nodes[0]), 2);
    }

    fn red_ramp(alpha: u8) -> Vec<u8> {
        (0..=255u8).flat_map(|i| [i, 0, 0, alpha]).collect()
    }

    fn colored(
        xs: &[f64],
        vs: &[f64],
        alpha: u8,
        dash: Option<Vec<f32>>,
        nearest: bool,
    ) -> Vec<PathNode> {
        let lut = red_ramp(alpha);
        let mapper = ColorMapper::new(&lut, crate::kernels::Norm::Linear, 0.0, 1.0);
        let stroke = Stroke {
            dash,
            ..Stroke::default()
        };
        let ys = vec![0.0; xs.len()];
        let tf = Transform::IDENTITY;
        drawn(|out| colored_line(out, xs, &ys, vs, &tf, &mapper, nearest, &stroke, None))
    }

    #[test]
    fn colored_line_joins_runs_of_one_color() {
        let xs = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0];
        let drawn = |values: &[f64], nearest: bool| -> Vec<(u8, f64, f64)> {
            colored(&xs, values, 255, None, nearest)
                .iter()
                .map(|n| {
                    let ends = n.geometry.bounding_box();
                    (n.stroke.as_ref().unwrap().color.r, ends.x0, ends.x1)
                })
                .collect()
        };
        // Two segments at 0, a NaN gap, then a segment at 1.
        assert_eq!(
            drawn(&[0.0, 0.0, 0.0, NAN, 1.0, 1.0], false),
            [(0, 0.0, 2.0), (255, 4.0, 5.0)]
        );
        // Between two classes the color changes halfway; there is no average.
        let vs = [0.0, 0.0, 0.0, 1.0, 1.0, 1.0];
        assert_eq!(drawn(&vs, true), [(0, 0.0, 2.5), (255, 2.5, 5.0)]);
        // One value per segment.
        assert_eq!(drawn(&vs[1..], false), [(0, 0.0, 2.0), (255, 2.0, 5.0)]);
    }

    #[test]
    fn colored_line_keeps_its_dashes_and_its_opacity() {
        let xs: Vec<f64> = (0..=70).map(f64::from).collect();
        let vs: Vec<f64> = xs.iter().map(|x| x / 70.0).collect();
        let nodes = colored(&xs, &vs, 102, Some(vec![4.0, 3.0]), false);
        let length: f64 = nodes.iter().map(|n| n.geometry.perimeter(1e-3)).sum();
        assert!((length - 40.0).abs() < 1e-9, "{length} of 70 pt drawn");
        // Opaque inside the group that carries the opacity.
        assert!(
            nodes
                .iter()
                .all(|n| n.stroke.as_ref().unwrap().color.a == 255)
        );
        let lone = colored(&[0.0, 1.0], &[0.5, 0.5], 102, None, false);
        assert_eq!(lone[0].stroke.as_ref().unwrap().color.a, 102);
    }

    /// A base of 0 on a log axis is below everything; a bar reaches past the
    /// plot's lower edge instead of vanishing. One with a NaN end is missing.
    #[test]
    fn shapes_reach_past_the_edge_of_a_log_axis() {
        let bars = on_log(|out, tf| {
            let (x0, x1) = ([1.0, 3.0, 5.0], [2.0, 4.0, 6.0]);
            let (base, top) = ([0.0, -5.0, NAN], [10.0, 100.0, 10.0]);
            let paint = Paint::default();
            rects(out, &x0, &base, &x1, &top, tf, &paint, &[], false);
        });
        let tops: Vec<Rect> = bars.iter().map(|b| b.geometry.bounding_box()).collect();
        assert_eq!(tops.len(), 2);
        assert_eq!((tops[0].y0, tops[1].y0), (25.0, 12.5));
        assert!(tops.iter().all(|r| r.y1 > 50.0));

        let bars = on_log(|out, tf| {
            let stroke = Stroke::default();
            let (x, lo, hi) = ([1.0, 2.0, 3.0], [-1.0, 1.0, NAN], [3.0, 5.0, 3.0]);
            segments(out, &x, &lo, &x, &hi, tf, &stroke, &[]);
            // A sloping one has no direction to go on in.
            segments(out, &[1.0], &[10.0], &[2.0], &[0.0], tf, &stroke, &[]);
        });
        assert_eq!(bars.len(), 1);
        assert_eq!(subpaths(&bars[0]), 2);

        // Wholly out of the domain: nothing, not a sliver on the edge.
        let none = on_log(|out, tf| {
            let paint = Paint::stroke(Stroke::default());
            rects(out, &[1.0], &[-2.0], &[2.0], &[0.0], tf, &paint, &[], false);
            let free = Transform {
                bounds: Rect::new(-50.0, -50.0, 150.0, 100.0),
                ..*tf
            };
            segments(
                out,
                &[1.0],
                &[0.0],
                &[2.0],
                &[0.0],
                &free,
                &Stroke::default(),
                &[],
            );
        });
        assert!(none.is_empty());
    }

    #[test]
    fn bands_split_where_a_value_is_missing() {
        let seq = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0];
        let hi = [10.0, 10.0, NAN, 10.0, 10.0, 10.0, 10.0];
        let lo = [1.0, 1.0, 1.0, 1.0, 1.0, NAN, 1.0];
        let bands = on_log(|out, tf| band(out, &seq, &lo, &hi, &[], tf, Color::BLACK, false));
        assert_eq!(bands.len(), 1);
        assert_eq!(subpaths(&bands[0]), 2);
        assert_eq!(bands[0].geometry.area().abs(), 2.0 * 10.0 * 12.5);
    }

    /// A dense band keeps its area, one that shares a side with it meets it
    /// without a gap, and rare spikes stay as faint as they are.
    #[test]
    fn dense_bands_are_traced_by_few_points() {
        let seq: Vec<f64> = (0..50_000).map(|i| 1.0 + f64::from(i) * 1e-4).collect();
        let spikes = seq.iter().enumerate();
        let spikes: Vec<f64> = spikes
            .map(|(i, x)| if i % 97 == 0 { 9.0 } else { 2.0 + x.sin() })
            .collect();
        let flat = |v: f64| vec![v; seq.len()];
        for swap in [false, true] {
            let size = |lo: &[f64], hi: &[f64]| {
                let tf = Transform {
                    ax: 10.0,
                    ay: 10.0,
                    ..Transform::IDENTITY
                };
                let mut out = SceneBuilder::new(100.0, 100.0);
                band(&mut out, &seq, lo, hi, &[], &tf, Color::BLACK, swap);
                let Node::Path(p) = &out.nodes()[0] else {
                    panic!("not a path")
                };
                (p.geometry.area().abs(), p.geometry.elements().len())
            };
            let (below, n) = size(&flat(0.0), &spikes);
            let (above, _) = size(&spikes, &flat(10.0));
            let whole = 100.0 * (seq[seq.len() - 1] - seq[0]) * 10.0;
            assert!(n < 6_000, "{n} vertices");
            assert!(
                (below + above - whole).abs() < 1e-6 * whole,
                "{below} + {above} {whole} {swap}"
            );
            let mean = spikes.iter().sum::<f64>() / spikes.len() as f64;
            let want = whole * mean / 10.0;
            assert!((below - want).abs() < 5e-3 * want, "{below} {want}");
        }
    }

    /// Whatever the data, what is stored stays near the plot.
    #[test]
    fn huge_coordinates_are_cut_off() {
        let far = [1e9, 1e36, 1e300, f64::MAX, f64::INFINITY, -1e300];
        for v in far {
            let nodes = on_log(|out, tf| {
                let tf = &Transform {
                    yscale: Scale::Linear,
                    ..*tf
                };
                let (xs, ys) = ([0.0, 1.0, v, 3.0], [0.0, v, 1.0, 2.0]);
                let stroke = Stroke {
                    dash: Some(vec![4.0, 3.0]),
                    ..Stroke::default()
                };
                let paint = Paint {
                    fill: Some(Color::BLACK),
                    stroke: Some(stroke.clone()),
                };
                path(out, &xs, &ys, tf, &paint, false, Some(0.1));
                path(out, &xs, &ys, tf, &paint, true, None);
                polygons(out, &xs, &ys, &[4], tf, &paint, &[], false);
                segments(out, &xs, &xs, &xs, &ys, tf, &stroke, &[]);
                rects(out, &xs, &xs, &ys, &ys, tf, &paint, &[], false);
                band(
                    out,
                    &[0.0, 1.0, 2.0, 3.0],
                    &xs,
                    &ys,
                    &[],
                    tf,
                    Color::BLACK,
                    true,
                );
            });
            assert!(!nodes.is_empty());
            for n in nodes {
                let r = n.geometry.bounding_box();
                assert!(
                    Rect::new(-50.0, -50.0, 150.0, 100.0).contains_rect(r),
                    "{v}: {r:?}"
                );
            }
            let m = markers(
                &[1.0, v],
                &[2.0, 2.0],
                &Transform::IDENTITY,
                "o",
                4.0,
                None,
                &[],
                None,
            );
            assert_eq!(m.positions.len(), 1);
        }
    }

    #[test]
    fn only_sealed_cells_grow() {
        let cells = |sealed| {
            drawn(|out| {
                let tf = Transform::IDENTITY;
                let fills = [9, 9, 9, 255];
                rects(
                    out,
                    &[0.0],
                    &[0.0],
                    &[1.0],
                    &[1.0],
                    &tf,
                    &Paint::default(),
                    &fills,
                    sealed,
                );
            })
        };
        assert!(cells(false)[0].stroke.is_none());
        assert!(cells(true)[0].stroke.is_some());
    }

    #[test]
    fn per_point_colors_follow_surviving_points() {
        let xs = [0.0, f64::NAN, 2.0];
        let ys = [0.0, 0.0, 0.0];
        let colors = [1, 1, 1, 255, 2, 2, 2, 255, 3, 3, 3, 255];
        let m = markers(
            &xs,
            &ys,
            &Transform::IDENTITY,
            "o",
            4.0,
            None,
            &colors,
            None,
        );
        let got: Vec<u8> = m.colors.unwrap().iter().map(|c| c.r).collect();
        assert_eq!(got, vec![1, 3]);
    }
}
