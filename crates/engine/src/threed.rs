//! Orthographic camera and batch vertex projection for 3D axes. 3D marks are
//! projected to ordinary 2D shapes, so every backend draws them as usual.

use std::f64::consts::TAU;

use kurbo::{Arc, BezPath, Point, Vec2};

use crate::draw::{
    Paint, SceneBuilder, colored_segments, markers, polygons, segments, sized_markers,
};
use crate::geometry::Transform;
use crate::scene::{Color, PathNode, Stroke};

/// A 3D point.
pub type Vec3 = (f64, f64, f64);

fn dot(a: Vec3, b: Vec3) -> f64 {
    a.0 * b.0 + a.1 * b.1 + a.2 * b.2
}

fn cross(a: Vec3, b: Vec3) -> Vec3 {
    (
        a.1 * b.2 - a.2 * b.1,
        a.2 * b.0 - a.0 * b.2,
        a.0 * b.1 - a.1 * b.0,
    )
}

/// An orthographic camera looking at the origin from `(elev, azim)` degrees,
/// matching matplotlib's mplot3d angle convention.
///
/// `elev` is the angle above the x-y plane, `azim` the rotation about the
/// vertical (z) axis. The basis is orthonormal, so projecting is three dot
/// products and no division.
#[derive(Debug, Clone, Copy)]
pub struct Camera3D {
    pub right: Vec3,
    pub up: Vec3,
    pub dir: Vec3,
}

impl Camera3D {
    pub fn new(elev: f64, azim: f64) -> Self {
        let e = elev.to_radians();
        let a = azim.to_radians();
        // Unit vector from the origin toward the camera.
        let dir = (e.cos() * a.cos(), e.cos() * a.sin(), e.sin());
        // Follows `azim` alone, so the view turns smoothly over the poles.
        let right = (-a.sin(), a.cos(), 0.0);
        let up = cross(dir, right); // already unit: orthonormal basis
        Self { right, up, dir }
    }

    /// Project a world point to `(screen_x, screen_y, depth)`. Larger `depth`
    /// is nearer the camera, so back-to-front order is ascending depth.
    #[inline]
    pub fn view(&self, p: Vec3) -> (f64, f64, f64) {
        (dot(p, self.right), dot(p, self.up), dot(p, self.dir))
    }
}

/// How data coordinates become the normalized `[-0.5, 0.5]^3` cube the camera
/// looks at, and how it is placed on the page. The box of the axes is centered in
/// this cube and touches it where it is longest.
#[derive(Debug, Clone, Copy)]
pub struct Frame {
    pub xmin: f64,
    pub xspan: f64,
    pub ymin: f64,
    pub yspan: f64,
    pub zmin: f64,
    pub zspan: f64,
    /// Device center of the plot rect.
    pub ccx: f64,
    pub ccy: f64,
    /// Screen-to-device scale (already includes the cube fill factor).
    pub scale: f64,
}

impl Frame {
    /// Normalize one data point into the unit cube.
    #[inline]
    pub fn normalize_point(&self, x: f64, y: f64, z: f64) -> Vec3 {
        (
            (x - self.xmin) / self.xspan - 0.5,
            (y - self.ymin) / self.yspan - 0.5,
            (z - self.zmin) / self.zspan - 0.5,
        )
    }

    /// Map a projected screen point onto the device rect. Device y runs
    /// downward, hence the sign flip.
    #[inline]
    pub fn to_device(&self, sx: f64, sy: f64) -> (f64, f64) {
        (self.ccx + sx * self.scale, self.ccy - sy * self.scale)
    }
}

/// Points, segments or faces that look alike, each given by the vertices it joins.
pub struct Part {
    pub xs: Vec<f64>,
    pub ys: Vec<f64>,
    pub zs: Vec<f64>,
    pub items: Vec<Vec<u32>>,
    pub look: Look,
}

/// `fills` holds four bytes of color for each item, or nothing if they share one.
pub enum Look {
    /// `sizes` has a diameter for each, or is empty if all have the same `size`.
    Points {
        marker: String,
        size: f64,
        sizes: Vec<f64>,
        fill: Color,
        fills: Vec<u8>,
        edge: Option<Stroke>,
    },
    /// Item after item, dashes run on.
    Segments { stroke: Stroke, fills: Vec<u8> },
    /// From the first vertex to the second. `head` is the length of the head in
    /// points; without a `shaft` it is all there is.
    Arrows {
        color: Color,
        shaft: Option<Stroke>,
        head: f64,
    },
    Faces {
        fills: Vec<u8>,
        edge: Option<Stroke>,
    },
}

/// Half the width of an arrow's head, as a share of its length.
const HEAD_WIDTH: f64 = 0.44;

/// Draw `parts` as `cam` sees them, whatever is furthest away first. What is
/// equally far keeps its order.
pub fn draw(out: &mut SceneBuilder, parts: &[Part], cam: &Camera3D, frame: &Frame) {
    // The vertices of each part on the page, and for each of its items how far into
    // a dashed line it starts, or how far an arrow comes toward the viewer.
    let mut pages: Vec<(Vec<Point>, Vec<f64>)> = Vec::new();
    let mut order: Vec<(f64, usize, usize)> = Vec::new();
    for (k, part) in parts.iter().enumerate() {
        let vertices = part.xs.iter().zip(&part.ys).zip(&part.zs);
        let (points, depths): (Vec<Point>, Vec<f64>) = vertices
            .map(|((&x, &y), &z)| {
                let (sx, sy, depth) = cam.view(frame.normalize_point(x, y, z));
                (Point::from(frame.to_device(sx, sy)), depth)
            })
            .unzip();
        let (mut extra, mut along) = (Vec::new(), 0.0);
        for (i, item) in part.items.iter().enumerate() {
            let sum: f64 = item.iter().map(|&v| depths[v as usize]).sum();
            order.push((sum / item.len() as f64, k, i));
            let &[a, b] = &item[..] else { continue };
            let (a, b) = (a as usize, b as usize);
            match part.look {
                Look::Segments { .. } => {
                    extra.push(along);
                    along += points[a].distance(points[b]);
                }
                Look::Arrows { .. } => extra.push((depths[b] - depths[a]) * frame.scale),
                _ => {}
            }
        }
        pages.push((points, extra));
    }
    order.sort_by(|a, b| a.0.total_cmp(&b.0));

    let page = Transform::IDENTITY;
    for run in order.chunk_by(|a, b| a.1 == b.1) {
        let (part, (points, extra)) = (&parts[run[0].1], &pages[run[0].1]);
        let items = || run.iter().map(|&(_, _, i)| &part.items[i]);
        // Vertex `nth` of every item, or all of them in a row.
        let column = |nth: usize| -> (Vec<f64>, Vec<f64>) {
            let at = |item: &Vec<u32>| points[item[nth] as usize].into();
            items().map(at).unzip()
        };
        let own = |fills: &[u8]| -> Vec<u8> {
            let each = |&(_, _, i): &(f64, usize, usize)| fills.get(4 * i..4 * i + 4);
            run.iter().filter_map(each).flatten().copied().collect()
        };
        match &part.look {
            Look::Points {
                marker,
                size,
                sizes,
                fill,
                fills,
                edge,
            } => {
                let (xs, ys) = column(0);
                let (fill, fills) = (Some(*fill), own(fills));
                if sizes.is_empty() {
                    let edge = edge.clone();
                    out.push(markers(&xs, &ys, &page, marker, *size, fill, &fills, edge));
                } else {
                    let sizes: Vec<f64> = run.iter().map(|&(_, _, i)| sizes[i]).collect();
                    let edge = edge.as_ref();
                    sized_markers(out, &xs, &ys, &page, marker, &sizes, fill, &fills, edge);
                }
            }
            Look::Segments { stroke, fills } => {
                let ((x0, y0), (x1, y1)) = (column(0), column(1));
                let along: Vec<f64> = run.iter().map(|&(_, _, i)| extra[i]).collect();
                if fills.is_empty() {
                    segments(out, &x0, &y0, &x1, &y1, &page, stroke, &along);
                } else {
                    let ends = [&x0[..], &y0, &x1, &y1];
                    colored_segments(out, ends, &page, stroke, &along, &own(fills));
                }
            }
            Look::Arrows { color, shaft, head } => {
                for &(_, _, i) in run {
                    let ends = [0, 1].map(|nth| points[part.items[i][nth] as usize]);
                    arrow(out, ends, extra[i], *color, shaft.as_ref(), *head);
                }
            }
            Look::Faces { fills, edge } => {
                let corners = items().flatten().map(|&v| points[v as usize].into());
                let (xs, ys): (Vec<f64>, Vec<f64>) = corners.unzip();
                let counts: Vec<u32> = items().map(|item| item.len() as u32).collect();
                let paint = Paint {
                    fill: None,
                    stroke: edge.clone(),
                };
                let sealed = edge.is_none();
                polygons(out, &xs, &ys, &counts, &page, &paint, &own(fills), sealed);
            }
        }
    }
}

/// An arrow whose head is a cone, so that it can be told where an arrow points
/// that comes toward the viewer, by `rise` points, or goes away.
fn arrow(
    out: &mut SceneBuilder,
    [from, to]: [Point; 2],
    rise: f64,
    color: Color,
    shaft: Option<&Stroke>,
    head: f64,
) {
    let seen = (to - from).hypot();
    let length = seen.hypot(rise);
    if length <= 0.0 {
        return;
    }
    let along = if seen > 0.0 {
        (to - from) / seen
    } else {
        Vec2::new(1.0, 0.0)
    };
    // The cone shows as its tip and its round base, an ellipse `flat` by `wide`.
    let (cos, wide) = (seen / length, HEAD_WIDTH * head);
    let (high, flat) = (head.min(length) * cos, wide * (rise / length).abs());
    let base = to - along * high;
    if let Some(shaft) = shaft {
        let (from, base) = (from.into(), base.into());
        let ((x0, y0), (x1, y1)): ((f64, f64), (f64, f64)) = (from, base);
        let page = Transform::IDENTITY;
        segments(out, &[x0], &[y0], &[x1], &[y1], &page, shaft, &[]);
    }
    let mut outline = BezPath::new();
    let mut start = 0.0;
    if high > flat {
        start = (flat / high).acos(); // where the lines from the tip touch it
        outline.move_to(to);
    }
    let radii = Vec2::new(flat, wide);
    let arc = Arc::new(base, radii, start, TAU - 2.0 * start, along.atan2());
    let (sin, cos) = start.sin_cos();
    let first = base + along * (flat * cos) + Vec2::new(-along.y, along.x) * (wide * sin);
    if high > flat {
        outline.line_to(first);
    } else {
        outline.move_to(first);
    }
    outline.extend(arc.append_iter(0.02));
    outline.close_path();
    out.push(PathNode {
        fill: Some(color),
        ..PathNode::new(outline)
    });
}

/// How far a box around the origin with sides `sides` reaches right and up as `cam`
/// sees it, and as far left and down. The Python side needs this to compute
/// `Frame::scale` before it can build a `Frame`.
pub fn box_reach(cam: &Camera3D, sides: Vec3) -> (f64, f64) {
    let along = |a: Vec3| (a.0 * sides.0).abs() + (a.1 * sides.1).abs() + (a.2 * sides.2).abs();
    (along(cam.right) / 2.0, along(cam.up) / 2.0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::scene::Node;
    use kurbo::Shape;

    fn approx(a: f64, b: f64) {
        assert!((a - b).abs() < 1e-9, "{a} != {b}");
    }

    #[test]
    fn basis_is_orthonormal() {
        for (elev, azim) in [(30.0, -60.0), (0.0, 0.0), (89.0, 137.0), (-45.0, 200.0)] {
            let c = Camera3D::new(elev, azim);
            approx(dot(c.right, c.right), 1.0);
            approx(dot(c.up, c.up), 1.0);
            approx(dot(c.dir, c.dir), 1.0);
            approx(dot(c.right, c.up), 0.0);
            approx(dot(c.right, c.dir), 0.0);
            approx(dot(c.up, c.dir), 0.0);
        }
    }

    #[test]
    fn looking_straight_down_continues_the_view_from_just_beside_it() {
        for azim in [0.0, -60.0, 137.0] {
            let (at, near) = (Camera3D::new(90.0, azim), Camera3D::new(89.9999, azim));
            for (a, b) in [(at.right, near.right), (at.up, near.up)] {
                assert!(dot(a, b) > 0.999_999);
            }
        }
    }

    #[test]
    fn depth_increases_toward_the_camera() {
        let c = Camera3D::new(0.0, 0.0); // camera on +x
        let near = c.view((1.0, 0.0, 0.0)).2;
        let far = c.view((-1.0, 0.0, 0.0)).2;
        assert!(near > far, "{near} should exceed {far}");
    }

    #[test]
    fn the_head_of_an_arrow_is_a_cone() {
        let head = |to: Point, rise: f64| {
            let mut out = SceneBuilder::new(100.0, 100.0);
            let from = Point::new(20.0, 50.0);
            arrow(&mut out, [from, to], rise, Color::BLACK, None, 5.0);
            match out.nodes() {
                [Node::Path(PathNode { geometry, .. })] => geometry.bounding_box(),
                [] => kurbo::Rect::ZERO,
                _ => panic!("one head"),
            }
        };
        let near = |r: kurbo::Rect, want: [f64; 4]| {
            let off = [
                r.x0 - want[0],
                r.y0 - want[1],
                r.x1 - want[2],
                r.y1 - want[3],
            ];
            assert!(off.iter().all(|v| v.abs() < 0.02), "{r:?} is not {want:?}");
        };
        // Across the view: a triangle.
        near(head(Point::new(40.0, 50.0), 0.0), [35.0, 47.8, 40.0, 52.2]);
        // Straight at the viewer, or away: the round base.
        for rise in [20.0, -20.0] {
            near(head(Point::new(20.0, 50.0), rise), [17.8, 47.8, 22.2, 52.2]);
        }
        // At 45 degrees, the far side of the base sticks out.
        let (high, flat) = (5.0 * 0.5_f64.sqrt(), 2.2 * 0.5_f64.sqrt());
        near(
            head(Point::new(40.0, 50.0), 20.0),
            [40.0 - high - flat, 47.8, 40.0, 52.2],
        );
        near(head(Point::new(20.0, 50.0), 0.0), [0.0; 4]); // no direction, no arrow
    }

    #[test]
    fn normalize_maps_the_data_box_onto_the_unit_cube() {
        let f = Frame {
            xmin: 10.0,
            xspan: 20.0,
            ymin: 0.0,
            yspan: 4.0,
            zmin: -1.0,
            zspan: 2.0,
            ccx: 0.0,
            ccy: 0.0,
            scale: 1.0,
        };
        approx(f.normalize_point(10.0, 0.0, -1.0).0, -0.5);
        approx(f.normalize_point(30.0, 4.0, 1.0).0, 0.5);
        approx(f.normalize_point(20.0, 2.0, 0.0).1, 0.0);
    }

    #[test]
    fn device_y_runs_downward() {
        let f = Frame {
            xmin: 0.0,
            xspan: 1.0,
            ymin: 0.0,
            yspan: 1.0,
            zmin: 0.0,
            zspan: 1.0,
            ccx: 100.0,
            ccy: 100.0,
            scale: 2.0,
        };
        let (_, up_y) = f.to_device(0.0, 1.0);
        let (_, down_y) = f.to_device(0.0, -1.0);
        assert!(up_y < down_y, "screen +y must map to a smaller device y");
    }

    #[test]
    fn the_furthest_comes_first_and_a_dashed_line_keeps_its_pattern() {
        // Seen from +x: depth is x, and y runs to the right.
        let cam = Camera3D::new(0.0, 0.0);
        let frame = Frame {
            xmin: 0.0,
            xspan: 1.0,
            ymin: 0.0,
            yspan: 1.0,
            zmin: 0.0,
            zspan: 1.0,
            ccx: 50.0,
            ccy: -50.0,
            scale: 100.0,
        };
        let line = Part {
            xs: vec![0.9, 0.7, 0.1],
            ys: vec![0.0, 0.1, 0.3],
            zs: vec![0.0; 3],
            items: vec![vec![0, 1], vec![1, 2]],
            look: Look::Segments {
                stroke: Stroke {
                    dash: Some(vec![12.0, 100.0]),
                    ..Stroke::default()
                },
                fills: vec![],
            },
        };
        let dot = Part {
            xs: vec![0.6],
            ys: vec![0.5],
            zs: vec![0.5],
            items: vec![vec![0]],
            look: Look::Points {
                marker: "o".into(),
                size: 4.0,
                sizes: vec![],
                fill: Color::BLACK,
                fills: vec![],
                edge: None,
            },
        };
        let mut out = SceneBuilder::new(100.0, 100.0);
        draw(&mut out, &[line, dot], &cam, &frame);
        let [Node::Path(far), Node::Markers(dot), Node::Path(near)] = out.nodes() else {
            panic!("{:?}", out.nodes());
        };
        // The dash is 12 points long: 10 in the near part and 2 in the far one.
        let ends = |p: &PathNode| (p.geometry.bounding_box().x0, p.geometry.bounding_box().x1);
        approx(ends(near).1 - ends(near).0, 10.0);
        approx(ends(far).0, 10.0);
        approx(ends(far).1, 12.0);
        approx(dot.positions[0].x, 50.0);
        approx(dot.positions[0].y, -50.0);
    }

    #[test]
    fn a_box_reaches_as_far_as_its_corners() {
        let sides = (1.0, 0.4, 0.1);
        for (elev, azim) in [(30.0, -60.0), (0.0, 0.0), (90.0, 45.0), (-20.0, 200.0)] {
            let cam = Camera3D::new(elev, azim);
            let (mut right, mut up) = (0.0_f64, 0.0_f64);
            for corner in 0..8 {
                let at = |bit: u8, side: f64| if corner & bit == 0 { -side } else { side } / 2.0;
                let (x, y, _) = cam.view((at(1, sides.0), at(2, sides.1), at(4, sides.2)));
                (right, up) = (right.max(x), up.max(y));
            }
            let reach = box_reach(&cam, sides);
            approx(reach.0, right);
            approx(reach.1, up);
        }
    }
}
