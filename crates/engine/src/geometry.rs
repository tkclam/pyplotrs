//! Data-to-device transforms, polyline simplification and marker shapes.

use kurbo::{BezPath, Circle, Point, Shape};

const LN10: f64 = std::f64::consts::LN_10;

/// An axis scale's forward transform. Values outside its domain (`x <= 0` on a
/// log axis) map to NaN, which every drawing routine treats as a gap.
///
/// Must stay numerically identical to `Scale.transform` in `scales.py`.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Scale {
    Linear,
    Log,
    /// Symmetric log with its linear threshold.
    Symlog(f64),
    Logit,
}

impl Scale {
    /// Parse a scale code: `linear`, `log`, `logit`, `symlog` or
    /// `symlog:<threshold>`. Unknown codes are linear.
    pub fn parse(code: &str) -> Scale {
        match code {
            "log" => Scale::Log,
            "logit" => Scale::Logit,
            "symlog" => Scale::Symlog(1.0),
            _ => match code.split_once(':') {
                Some(("symlog", t)) => Scale::Symlog(
                    t.parse()
                        .ok()
                        .filter(|v: &f64| v.is_finite() && *v > 0.0)
                        .unwrap_or(1.0),
                ),
                _ => Scale::Linear,
            },
        }
    }

    #[inline]
    pub fn apply(self, v: f64) -> f64 {
        match self {
            Scale::Linear => v,
            Scale::Log => {
                if v > 0.0 {
                    v.log10()
                } else {
                    f64::NAN
                }
            }
            Scale::Symlog(t) => {
                // One decade of the linear region spans as much as one log decade.
                let adj = 1.0 / (1.0 - 1.0 / 10.0);
                let a = v.abs();
                if a <= t {
                    v * adj
                } else {
                    v.signum() * t * (adj + (a / t).ln() / LN10)
                }
            }
            Scale::Logit => {
                if v > 0.0 && v < 1.0 {
                    (v / (1.0 - v)).log10()
                } else {
                    f64::NAN
                }
            }
        }
    }
}

/// Maps data coordinates to device points: each axis is scaled, then mapped
/// affinely (`device = a * scale(v) + b`).
#[derive(Debug, Clone, Copy)]
pub struct Transform {
    pub ax: f64,
    pub bx: f64,
    pub ay: f64,
    pub by: f64,
    pub xscale: Scale,
    pub yscale: Scale,
}

impl Transform {
    pub const IDENTITY: Transform = Transform {
        ax: 1.0,
        bx: 0.0,
        ay: 1.0,
        by: 0.0,
        xscale: Scale::Linear,
        yscale: Scale::Linear,
    };

    #[inline]
    pub fn x(&self, x: f64) -> f64 {
        self.ax * self.xscale.apply(x) + self.bx
    }

    #[inline]
    pub fn y(&self, y: f64) -> f64 {
        self.ay * self.yscale.apply(y) + self.by
    }

    /// The device point for `(x, y)`, or `None` if it falls outside a scale's
    /// domain or is not finite.
    #[inline]
    pub fn point(&self, x: f64, y: f64) -> Option<Point> {
        let p = Point::new(self.x(x), self.y(y));
        (p.x.is_finite() && p.y.is_finite()).then_some(p)
    }
}

/// Drop vertices the drawing does not need: every one of them stays within
/// `tol` device points of the result, and the result within `tol` of the line.
/// The first and last vertices are kept.
///
/// The line is split into runs that each fit a straight strip `tol` wide.
/// Whatever a run does inside its strip, going to its two extremes and then to
/// its last vertex covers it.
pub fn simplify_polyline(pts: &[Point], tol: f64) -> Vec<Point> {
    let last = pts.len().saturating_sub(1);
    if last < 2 || !tol.is_finite() || tol <= 0.0 {
        return pts.to_vec();
    }
    let half = tol / 2.0;
    let mut keep = vec![pts[0]];
    let mut start = 0;
    while start < last {
        let a = pts[start];
        // The strip runs towards the first vertex that is not simply at `a`.
        let away = |&i: &usize| (pts[i] - a).hypot2() > half * half;
        let Some(first) = (start + 1..=last).find(away) else {
            break;
        };
        let dir = (pts[first] - a).normalize();
        // Three strips are tried: with `a` on one side, in the middle and on the
        // other side. Each has a range of slopes, relative to `dir`, at which it
        // holds every vertex so far.
        let mut lo = [f64::NEG_INFINITY; 3];
        let mut hi = [f64::INFINITY; 3];
        // The extremes along the strip: (position, index).
        let (mut near, mut far) = ((0.0, start), (0.0, start));
        let mut end = first;
        for (i, &p) in pts.iter().enumerate().skip(first) {
            let v = p - a;
            let along = dir.dot(v);
            let per = 1.0 / if along == 0.0 { 1e-200 } else { along };
            let (middle, side) = (dir.cross(v) * per, half * per);
            let mut fits = false;
            for (k, shift) in [-side, 0.0, side].into_iter().enumerate() {
                let (l, h) = (middle + shift - side.abs(), middle + shift + side.abs());
                lo[k] = if l > lo[k] { l } else { lo[k] };
                hi[k] = if h < hi[k] { h } else { hi[k] };
                fits |= lo[k] <= hi[k];
            }
            if !fits {
                break;
            }
            if along < near.0 {
                near = (along, i);
            }
            if along > far.0 {
                far = (along, i);
            }
            end = i;
        }
        for i in [near.1.min(far.1), near.1.max(far.1), end] {
            if i > start {
                keep.push(pts[i]);
                start = i;
            }
        }
    }
    if start < last {
        keep.push(pts[last]);
    }
    keep
}

/// Marker names understood by [`marker_path`].
pub const MARKERS: &[&str] = &["o", "s", "^", "v", "D", "+", "x", "|", "_"];

/// Markers drawn as strokes only (they have no area to fill).
pub fn marker_is_stroked(marker: &str) -> bool {
    matches!(marker, "+" | "x" | "|" | "_")
}

/// A marker outline of radius `r` centered on the origin.
pub fn marker_path(marker: &str, r: f64) -> BezPath {
    let mut p = BezPath::new();
    let poly = |p: &mut BezPath, pts: &[(f64, f64)]| {
        p.move_to(pts[0]);
        for &q in &pts[1..] {
            p.line_to(q);
        }
        p.close_path();
    };
    match marker {
        "s" => poly(&mut p, &[(-r, -r), (r, -r), (r, r), (-r, r)]),
        "^" => poly(
            &mut p,
            &[(0.0, -r), (0.95 * r, 0.8 * r), (-0.95 * r, 0.8 * r)],
        ),
        "v" => poly(
            &mut p,
            &[(0.0, r), (-0.95 * r, -0.8 * r), (0.95 * r, -0.8 * r)],
        ),
        "D" => poly(
            &mut p,
            &[(0.0, -r), (0.8 * r, 0.0), (0.0, r), (-0.8 * r, 0.0)],
        ),
        "+" => {
            p.move_to((-r, 0.0));
            p.line_to((r, 0.0));
            p.move_to((0.0, -r));
            p.line_to((0.0, r));
        }
        "x" => {
            p.move_to((-r, -r));
            p.line_to((r, r));
            p.move_to((-r, r));
            p.line_to((r, -r));
        }
        "|" => {
            p.move_to((0.0, -r));
            p.line_to((0.0, r));
        }
        "_" => {
            p.move_to((-r, 0.0));
            p.line_to((r, 0.0));
        }
        _ => p.extend(Circle::new(Point::ORIGIN, r).path_elements(0.2)),
    }
    p
}

/// A polyline (closed if `close`) through `pts`.
pub fn polyline(pts: impl IntoIterator<Item = Point>, close: bool) -> BezPath {
    let mut p = BezPath::new();
    let mut it = pts.into_iter();
    if let Some(first) = it.next() {
        p.move_to(first);
        for q in it {
            p.line_to(q);
        }
        if close {
            p.close_path();
        }
    }
    p
}

#[cfg(test)]
mod tests {
    use super::*;
    use kurbo::Vec2;

    #[test]
    fn collinear_points_collapse_to_endpoints() {
        let pts: Vec<Point> = (0..100)
            .map(|i| Point::new(i as f64, 2.0 * i as f64))
            .collect();
        assert_eq!(simplify_polyline(&pts, 0.1), vec![pts[0], pts[99]]);
    }

    /// A small deterministic generator, uniform in `-1..1`.
    fn noise(seed: u64) -> impl FnMut() -> f64 {
        let mut state = seed.wrapping_mul(0x9e37_79b9_7f4a_7c15) | 1;
        move || {
            state ^= state << 13;
            state ^= state >> 7;
            state ^= state << 17;
            (state >> 11) as f64 / (1u64 << 52) as f64 - 1.0
        }
    }

    fn from_segment(p: Point, a: Point, b: Point) -> f64 {
        let d = b - a;
        let t = if d.hypot2() > 0.0 {
            ((p - a).dot(d) / d.hypot2()).clamp(0.0, 1.0)
        } else {
            0.0
        };
        (p - (a + d * t)).hypot()
    }

    /// The largest distance from a vertex of `pts`, or a point between two of
    /// them, to the polyline `line`.
    fn deviation(pts: &[Point], line: &[Point]) -> f64 {
        let mut worst = 0.0_f64;
        for ab in pts.windows(2) {
            let n = ((ab[1] - ab[0]).hypot() / 0.5).ceil().clamp(1.0, 40.0) as usize;
            for k in 0..=n {
                let p = ab[0].lerp(ab[1], k as f64 / n as f64);
                let d = line
                    .windows(2)
                    .map(|s| from_segment(p, s[0], s[1]))
                    .fold(f64::MAX, f64::min);
                worst = worst.max(d);
            }
        }
        worst
    }

    fn series(n: usize, y: impl FnMut(usize) -> f64, width: f64) -> Vec<Point> {
        let step = width / n as f64;
        (0..n)
            .map(|i| i as f64 * step)
            .zip((0..n).map(y))
            .map(|(x, y)| Point::new(x, y))
            .collect()
    }

    /// The one promise simplification makes, over the shapes that break naive
    /// ones: nothing drawn is lost and nothing is invented.
    #[test]
    fn simplification_stays_within_tolerance_both_ways() {
        let mut r = noise(1);
        let mut walk = |n: usize, step: f64| -> Vec<Point> {
            let mut p = Point::new(50.0, 50.0);
            (0..n)
                .map(|_| {
                    p += Vec2::new(r(), r()) * step;
                    p
                })
                .collect()
        };
        let mut lines = vec![
            ("coarse walk", walk(600, 8.0)),
            ("fine walk", walk(1200, 0.2)),
            ("jitter in place", walk(800, 0.01)),
        ];
        let (mut a, mut b, mut c) = (noise(2), noise(3), noise(4));
        lines.push(("white noise", series(600, |_| 60.0 * a(), 60.0)));
        // Hundreds of samples per point of width, as in a long recording.
        lines.push(("dense noise", series(2000, |_| 20.0 * b(), 5.0)));
        lines.push(("faint noise", series(1500, |_| 0.08 * c(), 40.0)));
        lines.push((
            "spikes",
            series(2000, |i| if i % 301 == 300 { 90.0 } else { 0.0 }, 20.0),
        ));
        lines.push((
            "damped oscillation",
            series(
                1500,
                |i| 50.0 * (-(i as f64) / 400.0).exp() * (i as f64).cos(),
                2.0,
            ),
        ));
        let there = series(300, |i| (i as f64 / 9.0).sin() * 20.0, 100.0);
        let back = there.iter().rev().copied();
        lines.push(("retraced", there.iter().copied().chain(back).collect()));
        lines.push((
            "on one straight line",
            [0.0, 10.0, 3.0, 25.0, -7.0, 4.0, 4.0, 9.0]
                .map(|t| Point::new(t, 2.0 * t))
                .to_vec(),
        ));
        lines.push((
            "closed circle, twice round",
            (0..=1000)
                .map(|i| Point::new(50.0, 50.0) + Vec2::from_angle(i as f64 * 0.0125664) * 40.0)
                .collect(),
        ));
        for (name, pts) in &lines {
            for tol in [0.1, 1.0] {
                let out = simplify_polyline(pts, tol);
                assert_eq!((out[0], out[out.len() - 1]), (pts[0], pts[pts.len() - 1]));
                let (lost, invented) = (deviation(pts, &out), deviation(&out, pts));
                assert!(
                    lost <= tol * (1.0 + 1e-9) && invented <= tol * (1.0 + 1e-9),
                    "{name}, tolerance {tol}: {lost} lost, {invented} invented"
                );
            }
        }
    }

    /// Simplification is what keeps a long recording cheap to draw.
    #[test]
    fn dense_lines_shrink() {
        let mut r = noise(5);
        let noisy = series(200_000, |_| 50.0 * r(), 100.0);
        assert!(simplify_polyline(&noisy, 0.1).len() < 5_000);
        let smooth = series(100_000, |i| 50.0 * (i as f64 / 2e4).sin(), 100.0);
        assert!(simplify_polyline(&smooth, 0.1).len() < 200);
        // A tracked point at rest: jitter far below the tolerance.
        let still: Vec<Point> = (0..100_000)
            .map(|_| Point::new(0.02 * r(), 0.02 * r()))
            .collect();
        assert!(simplify_polyline(&still, 0.1).len() < 5);
    }

    #[test]
    fn peaks_are_kept_exactly() {
        let up_and_back = [(0.0, 0.0), (0.0, 9.0), (0.0, 0.0), (5.0, 0.0)].map(Point::from);
        assert_eq!(simplify_polyline(&up_and_back, 0.1), up_and_back);
    }

    #[test]
    fn corners_survive_simplification() {
        let pts = [
            Point::new(0.0, 0.0),
            Point::new(10.0, 0.0),
            Point::new(10.0, 10.0),
        ];
        assert_eq!(simplify_polyline(&pts, 0.1).len(), 3);
    }

    #[test]
    fn scales_map_out_of_domain_values_to_nan() {
        assert!(Scale::Log.apply(0.0).is_nan());
        assert!(Scale::Logit.apply(1.0).is_nan());
        assert_eq!(Scale::Log.apply(100.0), 2.0);
        assert_eq!(Scale::parse("symlog:0.5"), Scale::Symlog(0.5));
    }

    #[test]
    fn symlog_is_odd_and_continuous_at_threshold() {
        let s = Scale::Symlog(1.0);
        assert_eq!(s.apply(-3.0), -s.apply(3.0));
        assert!((s.apply(1.0 - 1e-9) - s.apply(1.0 + 1e-9)).abs() < 1e-6);
    }
}
