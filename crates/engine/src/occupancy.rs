//! How much of a drawing a box laid over it would hide. The legend asks this
//! of the finished marks, so it sees them as drawn: lines between their
//! vertices, every axes sharing the plot, text, and anything added later.

use crate::scene::{GlyphRun, Group, MarkerNode, Node, PathNode};
use kurbo::{Affine, BezPath, PathEl, Point, Rect, Shape};

/// Hiding this many square points of a filled area costs as much as hiding
/// one point of a line, so a box rather crosses a line than covers a bar.
const FILL_PER_LINE: f64 = 10.0;
/// Hiding text loses more than hiding as much of a line.
const TEXT_WEIGHT: f64 = 4.0;
/// How far a curve may stray from the segments it is measured as, in points.
const FLATNESS: f64 = 0.25;

/// What each of `boxes` (page points) hides of `nodes`, in points of line
/// length; 0 where nothing is drawn. Translucent marks count for less.
pub fn hidden(nodes: &[Node], boxes: &[Rect]) -> Vec<f64> {
    let mut count = Count {
        boxes: boxes.to_vec(),
        cost: vec![0.0; boxes.len()],
    };
    for node in nodes {
        count.node(node, Affine::IDENTITY, 1.0);
    }
    count.cost
}

struct Count {
    boxes: Vec<Rect>,
    cost: Vec<f64>,
}

impl Count {
    fn node(&mut self, node: &Node, at: Affine, opacity: f64) {
        match node {
            Node::Path(p) => self.path(p, at, opacity),
            Node::Markers(m) => self.markers(m, at, opacity),
            Node::Text(t) => {
                for run in &t.runs {
                    let area = quad(at, run_box(run) + t.origin.to_vec2());
                    let per_area = TEXT_WEIGHT / f64::from(run.size).max(1.0);
                    self.area(&area, per_area * alpha(t.color.a) * opacity);
                }
            }
            Node::Image(i) => self.area(&quad(at, i.rect), opacity / FILL_PER_LINE),
            Node::Group(g) => self.group(g, at * g.transform, opacity * f64::from(g.opacity)),
        }
    }

    fn group(&mut self, g: &Group, at: Affine, opacity: f64) {
        let whole = self.boxes.clone();
        if let Some(clip) = &g.clip {
            let shown = at.transform_rect_bbox(clip.geometry.bounding_box());
            for b in &mut self.boxes {
                *b = b.intersect(shown);
            }
        }
        for node in &g.children {
            self.node(node, at, opacity);
        }
        self.boxes = whole;
    }

    fn path(&mut self, p: &PathNode, at: Affine, opacity: f64) {
        let stroke = p.stroke.as_ref().map_or(0.0, |s| alpha(s.color.a)) * opacity;
        let fill = p.fill.map_or(0.0, |c| alpha(c.a)) * opacity / FILL_PER_LINE;
        for line in polylines(&p.geometry, at) {
            if stroke > 0.0 {
                for ends in line.windows(2) {
                    self.segment(ends[0], ends[1], stroke);
                }
            }
            if fill > 0.0 {
                self.area(&line, fill);
            }
        }
    }

    fn markers(&mut self, m: &MarkerNode, at: Affine, opacity: f64) {
        let size = m.marker.bounding_box();
        let radius = size.width().max(size.height()) / 2.0;
        let ink = |c: Option<crate::scene::Color>| c.map_or(0.0, |c| alpha(c.a));
        let edge = m.stroke.as_ref().map_or(0.0, |s| alpha(s.color.a));
        let shared = ink(m.fill).max(edge);
        let grown: Vec<Rect> = self
            .boxes
            .iter()
            .map(|b| {
                if empty(*b) {
                    *b
                } else {
                    b.inflate(radius, radius)
                }
            })
            .collect();
        for (i, &p) in m.positions.iter().enumerate() {
            let p = at * p;
            let shown = m
                .colors
                .as_ref()
                .map_or(shared, |c| alpha(c[i].a).max(edge));
            for (b, cost) in grown.iter().zip(&mut self.cost) {
                if b.contains(p) {
                    *cost += 2.0 * radius * shown * opacity;
                }
            }
        }
    }

    fn segment(&mut self, a: Point, b: Point, weight: f64) {
        for (r, cost) in self.boxes.iter().zip(&mut self.cost) {
            *cost += weight * length_inside(a, b, *r);
        }
    }

    /// `per_area` is the cost of hiding one square point of the polygon.
    fn area(&mut self, polygon: &[Point], per_area: f64) {
        for (r, cost) in self.boxes.iter().zip(&mut self.cost) {
            *cost += per_area * area_inside(polygon, *r);
        }
    }
}

fn alpha(a: u8) -> f64 {
    f64::from(a) / 255.0
}

fn empty(r: Rect) -> bool {
    r.width() <= 0.0 || r.height() <= 0.0
}

/// The subpaths of `path` on the page, with curves flattened.
fn polylines(path: &BezPath, at: Affine) -> Vec<Vec<Point>> {
    let mut out: Vec<Vec<Point>> = Vec::new();
    kurbo::flatten(path, FLATNESS, |el| match el {
        PathEl::MoveTo(p) => out.push(vec![at * p]),
        PathEl::LineTo(p) => {
            if let Some(line) = out.last_mut() {
                line.push(at * p);
            }
        }
        PathEl::ClosePath => {
            if let Some(line) = out.last_mut() {
                line.push(line[0]);
            }
        }
        PathEl::QuadTo(..) | PathEl::CurveTo(..) => unreachable!("flattened"),
    });
    out
}

fn quad(at: Affine, r: Rect) -> [Point; 4] {
    [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)].map(|p| at * Point::from(p))
}

/// Where a run's letters are, taking them as tall as capitals.
fn run_box(run: &GlyphRun) -> Rect {
    let first = run.glyphs.first().map_or(0.0, |g| g.x);
    let last = run.glyphs.last().map_or(0.0, |g| g.x + g.advance);
    let size = f64::from(run.size);
    Rect::new(f64::from(first), -0.75 * size, f64::from(last), 0.2 * size)
}

/// The length of the segment `a`-`b` inside `r` (Liang-Barsky clipping).
fn length_inside(a: Point, b: Point, r: Rect) -> f64 {
    // Most segments are nowhere near, which costs no division to find out.
    let beside = (a.x < r.x0 && b.x < r.x0)
        || (a.x > r.x1 && b.x > r.x1)
        || (a.y < r.y0 && b.y < r.y0)
        || (a.y > r.y1 && b.y > r.y1);
    if beside || empty(r) || !(a.is_finite() && b.is_finite()) {
        return 0.0;
    }
    let d = b - a;
    let (mut enter, mut leave) = (0.0f64, 1.0f64);
    for (step, lo, hi) in [(d.x, r.x0 - a.x, r.x1 - a.x), (d.y, r.y0 - a.y, r.y1 - a.y)] {
        if step == 0.0 {
            if lo > 0.0 || hi < 0.0 {
                return 0.0;
            }
            continue;
        }
        let (t0, t1) = (lo / step, hi / step);
        enter = enter.max(t0.min(t1));
        leave = leave.min(t0.max(t1));
    }
    if leave > enter {
        (leave - enter) * d.hypot()
    } else {
        0.0
    }
}

/// The area of `polygon` inside `r`: the area under each edge, cut off at the
/// sides of `r`, summed around the outline.
fn area_inside(polygon: &[Point], r: Rect) -> f64 {
    let (Some(&last), false) = (polygon.last(), empty(r)) else {
        return 0.0;
    };
    let height = r.height();
    // The integral of a height cut off at 0 and `height`.
    let integral = |h: f64| {
        let inside = h.clamp(0.0, height);
        inside * inside / 2.0 + (h - inside).max(0.0) * height
    };
    let mut a = last;
    let mut area = 0.0;
    for &b in polygon {
        let (x0, x1) = (a.x.clamp(r.x0, r.x1), b.x.clamp(r.x0, r.x1));
        if x0 != x1 {
            let slope = (b.y - a.y) / (b.x - a.x);
            let (h0, h1) = (
                a.y + (x0 - a.x) * slope - r.y0,
                a.y + (x1 - a.x) * slope - r.y0,
            );
            let mean = if (h1 - h0).abs() > 1e-9 {
                (integral(h1) - integral(h0)) / (h1 - h0)
            } else {
                h0.clamp(0.0, height)
            };
            if mean.is_finite() {
                area += mean * (x1 - x0);
            }
        }
        a = b;
    }
    // Far edges cancel only up to rounding.
    if area.abs() > 1e-6 { area.abs() } else { 0.0 }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::scene::{ClipPath, Color, Stroke};

    fn path(points: &[(f64, f64)], close: bool) -> BezPath {
        let mut p = BezPath::new();
        p.move_to(points[0]);
        for &q in &points[1..] {
            p.line_to(q);
        }
        if close {
            p.close_path();
        }
        p
    }

    fn line(points: &[(f64, f64)]) -> Node {
        let mut n = PathNode::new(path(points, false));
        n.stroke = Some(Stroke::new(Color::BLACK, 1.0));
        n.into()
    }

    const BOX: Rect = Rect::new(10.0, 10.0, 20.0, 20.0);

    #[test]
    fn a_line_is_seen_between_its_vertices() {
        let cost = hidden(&[line(&[(0.0, 15.0), (100.0, 15.0)])], &[BOX]);
        assert!((cost[0] - 10.0).abs() < 1e-9);
        assert_eq!(hidden(&[line(&[(0.0, 5.0), (100.0, 5.0)])], &[BOX]), [0.0]);
    }

    #[test]
    fn a_fill_counts_by_area_and_opacity() {
        let square = [(0.0, 0.0), (15.0, 0.0), (15.0, 100.0), (0.0, 100.0)];
        let mut n = PathNode::new(path(&square, true));
        n.fill = Some(Color::BLACK);
        let solid = hidden(&[n.clone().into()], &[BOX])[0];
        assert!((solid - 50.0 / FILL_PER_LINE).abs() < 1e-9);
        n.fill = Some(Color::rgba(0, 0, 0, 51));
        assert!((hidden(&[n.into()], &[BOX])[0] - solid / 5.0).abs() < 1e-9);
    }

    #[test]
    fn the_area_inside_is_exact() {
        let area = |points: &[(f64, f64)]| {
            let points: Vec<Point> = points.iter().map(|&p| p.into()).collect();
            area_inside(&points, BOX)
        };
        assert!((area(&[(0.0, 0.0), (99.0, 0.0), (99.0, 99.0), (0.0, 99.0)]) - 100.0).abs() < 1e-9);
        assert!((area(&[(10.0, 10.0), (20.0, 10.0), (10.0, 20.0)]) - 50.0).abs() < 1e-9);
        // A diamond around the center, reaching 2 past the middle of each side.
        let diamond = [(15.0, 8.0), (22.0, 15.0), (15.0, 22.0), (8.0, 15.0)];
        assert!((area(&diamond) - (98.0 - 4.0 * 4.0)).abs() < 1e-9);
        assert_eq!(area(&[(0.0, 0.0), (5.0, 0.0), (5.0, 9.0)]), 0.0);
    }

    #[test]
    fn groups_move_and_clip_what_they_hold() {
        let mut g = Group {
            transform: Affine::translate((0.0, 10.0)),
            ..Default::default()
        };
        g.push(line(&[(0.0, 5.0), (100.0, 5.0)]));
        assert!((hidden(&[g.clone().into()], &[BOX])[0] - 10.0).abs() < 1e-9);
        g.clip = Some(ClipPath::rect(Rect::new(0.0, 0.0, 14.0, 50.0)));
        assert!((hidden(&[g.into()], &[BOX])[0] - 4.0).abs() < 1e-9);
    }

    #[test]
    fn markers_count_when_they_touch_the_box() {
        let node = Node::Markers(MarkerNode {
            marker: path(&[(-2.0, -2.0), (2.0, -2.0), (2.0, 2.0), (-2.0, 2.0)], true),
            fill: Some(Color::BLACK),
            fill_rule: crate::scene::FillRule::NonZero,
            stroke: None,
            positions: vec![Point::new(9.0, 15.0), Point::new(5.0, 15.0)],
            colors: None,
        });
        assert_eq!(hidden(&[node], &[BOX]), [4.0]);
    }
}
