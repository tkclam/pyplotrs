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

use kurbo::{Affine, BezPath, Circle, Point, Rect, Shape};

use crate::geometry::{
    MARGIN, Transform, clip_polygon, clip_polyline, clip_segment, dashes, marker_is_stroked,
    marker_path, polyline, settle, simplify_polyline,
};
use crate::kernels::ColorMapper;
use crate::scene::{
    ClipPath, Color, FillRule, Group, ImageData, ImageNode, LineCap, LineJoin, MarkerNode, Node,
    PathNode, Scene, Stroke,
};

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

    pub fn push(&mut self, node: impl Into<Node>) {
        match self.stack.last_mut() {
            Some(group) => group.children.push(node.into()),
            None => self.scene.push(node),
        }
    }

    /// Open a group: children are transformed by `transform`, clipped to
    /// `clip` (in the group's own coordinates) and composited at `opacity`.
    pub fn begin_group(&mut self, transform: Affine, clip: Option<ClipPath>, opacity: f32) {
        self.stack.push(Group {
            transform,
            clip,
            opacity,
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

/// A line whose color follows `values` through `mapper`: each segment
/// takes the color of its midpoint value. Consecutive segments that land on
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
    lut: &[u8],
    stroke: &Stroke,
    simplify: Option<f64>,
) {
    // The runs of one color: (entry, distance since the last gap, vertices).
    let mut runs: Vec<(usize, f64, Vec<Point>)> = Vec::new();
    let mut along = None;
    let mut prev: Option<(Point, f64)> = None;
    for i in 0..xs.len().min(ys.len()).min(values.len()) {
        let here = tf.point(xs[i], ys[i]).map(|p| (p, values[i]));
        let segment = prev.zip(here).and_then(|((a, va), (b, vb))| {
            let t = mapper.position((va + vb) / 2.0)?;
            Some((a, b, ((t * 255.0).round() as usize).min(255)))
        });
        along = segment.map(|(a, b, k)| {
            match runs.last_mut() {
                Some((entry, _, run)) if along.is_some() && *entry == k => run.push(b),
                _ => runs.push((k, along.unwrap_or(0.0), vec![a, b])),
            }
            along.unwrap_or(0.0) + (b - a).hypot()
        });
        prev = here;
    }

    let cut = tf.cut(reach(Some(stroke)));
    let mut parts: Vec<(Color, BezPath)> = Vec::new();
    for (k, start, run) in runs {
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
        if let (Some(color), false) = (color_at(lut, k), geometry.elements().is_empty()) {
            parts.push((color, geometry));
        }
    }
    // The parts overlap at their round caps, so they are made translucent together.
    let alpha = parts.iter().map(|(c, _)| c.a).max().unwrap_or(0);
    let grouped = parts.len() > 1 && (1..255).contains(&alpha);
    if grouped {
        out.begin_group(Affine::IDENTITY, None, f32::from(alpha) / 255.0);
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
    let margin = reach(Some(stroke));
    let (cut, edge) = (tf.cut(margin), tf.edge(margin));
    let mut stroke = stroke.clone();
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
    if !phase.is_empty() {
        stroke.dash = None;
    }
    if !geometry.elements().is_empty() {
        out.push(Paint::stroke(stroke).node(geometry));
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

/// The region between `lo` and `hi` along `seq` (filled band), split wherever
/// one of the three is missing. With `swap`, `seq` runs along y and the band
/// extends in x.
pub fn band(
    out: &mut SceneBuilder,
    seq: &[f64],
    lo: &[f64],
    hi: &[f64],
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
    let (mut front, mut back) = (Vec::new(), Vec::new());
    let n = seq.len().min(lo.len()).min(hi.len());
    for i in 0..=n {
        let ends = (i < n).then(|| at(seq[i], lo[i]).zip(at(seq[i], hi[i])));
        if let Some(Some((a, b))) = ends {
            front.push(a);
            back.push(b);
            continue;
        }
        front.extend(back.drain(..).rev());
        let area = clip_polygon(std::mem::take(&mut front), cut);
        if area.len() >= 3 {
            geometry.extend(polyline(area, true));
        }
    }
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

/// A `width x height` grid of values colormapped into an image placed at
/// `rect`. The normalized values travel with the pixels so a resampling
/// backend can average data rather than colors.
#[allow(clippy::too_many_arguments)]
pub fn colormapped_image(
    values: &[f64],
    width: usize,
    height: usize,
    mapper: &ColorMapper,
    lut: &[u8],
    origin_upper: bool,
    flip_x: bool,
    rect: Rect,
) -> ImageNode {
    let mut rgba = vec![0u8; width * height * 4];
    let mut plane = vec![f32::NAN; width * height];
    for row in 0..height {
        let src_row = if origin_upper { row } else { height - 1 - row };
        for col in 0..width {
            let src_col = if flip_x { width - 1 - col } else { col };
            let Some(&v) = values.get(src_row * width + src_col) else {
                continue;
            };
            if let Some(t) = mapper.position(v) {
                let o = row * width + col;
                plane[o] = t;
                let i = ((t * 255.0).round() as usize).min(255) * 4;
                rgba[o * 4..o * 4 + 4].copy_from_slice(&lut[i..i + 4]);
            }
        }
    }
    ImageNode::new(
        ImageData::from_rgba8(rgba, width as u32, height as u32).with_field(plane, lut.to_vec()),
        rect,
    )
}

/// An RGBA image placed at `rect`, optionally mirrored.
pub fn image(
    rgba: &[u8],
    width: usize,
    height: usize,
    flip_x: bool,
    flip_y: bool,
    rect: Rect,
) -> ImageNode {
    let mut buf = vec![0u8; width * height * 4];
    for row in 0..height {
        let src_row = if flip_y { height - 1 - row } else { row };
        for col in 0..width {
            let src_col = if flip_x { width - 1 - col } else { col };
            let (s, d) = ((src_row * width + src_col) * 4, (row * width + col) * 4);
            if let Some(px) = rgba.get(s..s + 4) {
                buf[d..d + 4].copy_from_slice(px);
            }
        }
    }
    ImageNode::new(
        ImageData::from_rgba8(buf, width as u32, height as u32),
        rect,
    )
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

    fn colored(xs: &[f64], vs: &[f64], alpha: u8, dash: Option<Vec<f32>>) -> Vec<PathNode> {
        let lut = red_ramp(alpha);
        let mapper = ColorMapper::new(&lut, Scale::Linear, 0.0, 1.0);
        let stroke = Stroke {
            dash,
            ..Stroke::default()
        };
        let ys = vec![0.0; xs.len()];
        let tf = Transform::IDENTITY;
        drawn(|out| colored_line(out, xs, &ys, vs, &tf, &mapper, &lut, &stroke, None))
    }

    #[test]
    fn colored_line_joins_runs_of_one_color() {
        let xs = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0];
        // Two segments at 0, a NaN gap, then two segments at 1.
        let nodes = colored(&xs, &[0.0, 0.0, 0.0, NAN, 1.0, 1.0], 255, None);
        let reds: Vec<u8> = nodes
            .iter()
            .map(|n| n.stroke.as_ref().unwrap().color.r)
            .collect();
        assert_eq!(reds, vec![0, 255]);
    }

    #[test]
    fn colored_line_keeps_its_dashes_and_its_opacity() {
        let xs: Vec<f64> = (0..=70).map(f64::from).collect();
        let vs: Vec<f64> = xs.iter().map(|x| x / 70.0).collect();
        let nodes = colored(&xs, &vs, 102, Some(vec![4.0, 3.0]));
        let length: f64 = nodes.iter().map(|n| n.geometry.perimeter(1e-3)).sum();
        assert!((length - 40.0).abs() < 1e-9, "{length} of 70 pt drawn");
        // Opaque inside the group that carries the opacity.
        assert!(
            nodes
                .iter()
                .all(|n| n.stroke.as_ref().unwrap().color.a == 255)
        );
        let lone = colored(&[0.0, 1.0], &[0.5, 0.5], 102, None);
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
        let bands = on_log(|out, tf| band(out, &seq, &lo, &hi, tf, Color::BLACK, false));
        assert_eq!(bands.len(), 1);
        assert_eq!(subpaths(&bands[0]), 2);
        assert_eq!(bands[0].geometry.area().abs(), 2.0 * 10.0 * 12.5);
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
                band(out, &[0.0, 1.0, 2.0, 3.0], &xs, &ys, tf, Color::BLACK, true);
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
