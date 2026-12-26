//! Data-to-device transforms, clipping, polyline simplification and marker shapes.

use kurbo::{BezPath, Circle, Point, Rect, Shape, Vec2};

const LN10: f64 = std::f64::consts::LN_10;

/// An axis scale's forward transform. Values outside its domain (`x <= 0` on a
/// log axis) map to NaN: a gap in a line. Extended shapes use [`Scale::extend`].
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
    /// `symlog:<threshold>`.
    pub fn parse(code: &str) -> Result<Scale, String> {
        let threshold = match code {
            "linear" => return Ok(Scale::Linear),
            "log" => return Ok(Scale::Log),
            "logit" => return Ok(Scale::Logit),
            "symlog" => Some(1.0),
            _ => code
                .strip_prefix("symlog:")
                .and_then(|t| t.parse().ok())
                .filter(|t: &f64| t.is_finite() && *t > 0.0),
        };
        threshold.map(Scale::Symlog).ok_or_else(|| {
            format!(
                "unknown scale code {code:?}; expected 'linear', 'log', 'logit', 'symlog' or \
                 'symlog:<positive threshold>'"
            )
        })
    }

    /// The ends of the open interval of values that the scale can place.
    pub fn domain(self) -> (f64, f64) {
        match self {
            Scale::Linear | Scale::Symlog(_) => (f64::NEG_INFINITY, f64::INFINITY),
            Scale::Log => (0.0, f64::INFINITY),
            Scale::Logit => (0.0, 1.0),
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
    /// [`apply`](Scale::apply) for the end of a bar, band or segment: a value
    /// past an end of the domain lies infinitely far that way, not nowhere.
    #[inline]
    pub fn extend(self, v: f64) -> f64 {
        match self {
            Scale::Log | Scale::Logit if v <= 0.0 => f64::NEG_INFINITY,
            Scale::Logit if v >= 1.0 => f64::INFINITY,
            _ => self.apply(v),
        }
    }
}

/// Everything drawn lies within this many points of the origin, unless a
/// transform sets tighter bounds: far beyond any page, and still safe for the
/// renderers' 32-bit arithmetic.
pub const FAR: f64 = 1e6;
const EVERYWHERE: Rect = Rect::new(-FAR, -FAR, FAR, FAR);

/// Finite data keep a finite position, with room to subtract two of them.
const HUGE: f64 = 1e300;

/// How far past its bounds geometry is kept, on top of its stroke's reach.
pub const MARGIN: f64 = 10.0;

#[inline]
fn place(k: f64, t: f64, c: f64) -> f64 {
    let d = k * t + c;
    if t.is_finite() {
        d.clamp(-HUGE, HUGE)
    } else {
        d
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
    /// The plot rectangle: where a shape reaching out of a scale's domain ends.
    pub view: Rect,
    /// Where the mark can be seen: `view` for one clipped to the plot, the
    /// page for one that is not. Geometry well outside is cut off.
    pub bounds: Rect,
}

impl Transform {
    pub const IDENTITY: Transform = Transform {
        ax: 1.0,
        bx: 0.0,
        ay: 1.0,
        by: 0.0,
        xscale: Scale::Linear,
        yscale: Scale::Linear,
        view: EVERYWHERE,
        bounds: EVERYWHERE,
    };

    #[inline]
    pub fn x(&self, x: f64) -> f64 {
        place(self.ax, self.xscale.apply(x), self.bx)
    }

    #[inline]
    pub fn y(&self, y: f64) -> f64 {
        place(self.ay, self.yscale.apply(y), self.by)
    }

    /// The device point for `(x, y)`, or `None` if it falls outside a scale's
    /// domain or is not finite.
    #[inline]
    pub fn point(&self, x: f64, y: f64) -> Option<Point> {
        let p = Point::new(self.x(x), self.y(y));
        (p.x.is_finite() && p.y.is_finite()).then_some(p)
    }

    /// Like [`point`](Transform::point) for a vertex of an extended shape: a
    /// coordinate out of its scale's domain, or infinite, comes out infinite.
    /// `None` if either value is missing (NaN).
    #[inline]
    pub fn corner(&self, x: f64, y: f64) -> Option<Point> {
        let p = Point::new(
            place(self.ax, self.xscale.extend(x), self.bx),
            place(self.ay, self.yscale.extend(y), self.by),
        );
        (!p.x.is_nan() && !p.y.is_nan()).then_some(p)
    }

    /// The region geometry is cut to; `margin` is how far its stroke reaches.
    pub fn cut(&self, margin: f64) -> Rect {
        self.bounds.inflate(margin, margin)
    }

    /// Where infinite coordinates end: just out of sight for a mark clipped to
    /// the plot, else on the plot's edge.
    pub fn edge(&self, margin: f64) -> Rect {
        if self.bounds == self.view {
            self.cut(margin)
        } else {
            self.view
        }
    }
}

/// `p` with infinite coordinates brought to the edge of `r`.
#[inline]
pub fn settle(p: Point, r: Rect) -> Point {
    let fit = |v: f64, lo: f64, hi: f64| if v.is_infinite() { v.clamp(lo, hi) } else { v };
    Point::new(fit(p.x, r.x0, r.x1), fit(p.y, r.y0, r.y1))
}

/// One side of a rectangle: the half-plane where `sign * (coordinate - at)` is
/// at least zero.
#[derive(Clone, Copy)]
struct Side {
    vertical: bool,
    at: f64,
    sign: f64,
}

impl Side {
    fn of(r: Rect) -> [Side; 4] {
        [
            (true, r.x0, 1.0),
            (true, r.x1, -1.0),
            (false, r.y0, 1.0),
            (false, r.y1, -1.0),
        ]
        .map(|(vertical, at, sign)| Side { vertical, at, sign })
    }

    /// How far `p` is inside (negative: outside).
    fn depth(self, p: Point) -> f64 {
        self.sign * (if self.vertical { p.x } else { p.y } - self.at)
    }

    /// Where the segment `a`-`b`, with an end on either side, crosses.
    /// Measured from the nearer end, so a distant one costs no precision.
    fn cross(self, a: Point, b: Point) -> Point {
        let (da, db) = (self.depth(a), self.depth(b));
        let (p, q, t) = if da.abs() <= db.abs() {
            (a, b, da / (da - db))
        } else {
            (b, a, db / (db - da))
        };
        if self.vertical {
            Point::new(self.at, p.y + (q.y - p.y) * t)
        } else {
            Point::new(p.x + (q.x - p.x) * t, self.at)
        }
    }
}

fn holds(r: Rect, p: Point) -> bool {
    p.x >= r.x0 && p.x <= r.x1 && p.y >= r.y0 && p.y <= r.y1
}

/// The part of the segment `a`-`b` inside `r`.
pub fn clip_segment(mut a: Point, mut b: Point, r: Rect) -> Option<(Point, Point)> {
    for side in Side::of(r) {
        match (side.depth(a) >= 0.0, side.depth(b) >= 0.0) {
            (true, true) => {}
            (true, false) => b = side.cross(a, b),
            (false, true) => a = side.cross(a, b),
            (false, false) => return None,
        }
    }
    Some((a, b))
}

/// The pieces of a polyline inside `r`. For a dashed line give the length of
/// its dash pattern: each piece then starts early enough (still outside `r`)
/// for its dashes to fall where the whole line's would.
pub fn clip_polyline(pts: Vec<Point>, r: Rect, period: Option<f64>) -> Vec<Vec<Point>> {
    if pts.iter().all(|&p| holds(r, p)) {
        return vec![pts];
    }
    let mut pieces: Vec<Vec<Point>> = Vec::new();
    let mut open = false; // the last piece reaches the current vertex
    let mut along = 0.0; // distance from the start of the line
    for ab in pts.windows(2) {
        let (a, b) = (ab[0], ab[1]);
        let part = clip_segment(a, b, r);
        if let Some((p, q)) = part {
            if !open {
                let lead = match period {
                    Some(len) if p != a => (along + (p - a).hypot()) % len,
                    _ => 0.0,
                };
                let back = if lead > 0.0 {
                    (b - a).normalize() * lead
                } else {
                    Vec2::ZERO
                };
                pieces.push(vec![p - back]);
            }
            pieces.last_mut().unwrap().push(q);
        }
        open = part.is_some_and(|(_, q)| q == b);
        along += (b - a).hypot();
    }
    pieces
}

/// The part of a filled polygon inside `r` (Sutherland-Hodgman). Edges it gains
/// run along the border of `r`.
pub fn clip_polygon(mut pts: Vec<Point>, r: Rect) -> Vec<Point> {
    for side in Side::of(r) {
        if pts.iter().all(|&p| side.depth(p) >= 0.0) {
            continue;
        }
        let mut out = Vec::with_capacity(pts.len() + 2);
        for (i, &b) in pts.iter().enumerate() {
            let a = pts[(i + pts.len() - 1) % pts.len()];
            let inside = side.depth(b) >= 0.0;
            if inside != (side.depth(a) >= 0.0) {
                out.push(side.cross(a, b));
            }
            if inside {
                out.push(b);
            }
        }
        pts = out;
    }
    pts
}

/// The dashes of a polyline that starts `phase` into `pattern` (on and off
/// lengths, in points), for a line drawn in pieces that share one pattern.
pub fn dashes(pts: &[Point], pattern: &[f32], phase: f64) -> Vec<Vec<Point>> {
    let period: f64 = pattern.iter().map(|&d| f64::from(d)).sum();
    let mut left = phase % period; // what remains of the current entry
    let mut k = 0;
    while left >= f64::from(pattern[k]) {
        left -= f64::from(pattern[k]);
        k = (k + 1) % pattern.len();
    }
    left = f64::from(pattern[k]) - left;
    let on = |k: usize| k.is_multiple_of(2);
    let mut out: Vec<Vec<Point>> = Vec::new();
    if on(k) {
        out.push(vec![pts[0]]);
    }
    for ab in pts.windows(2) {
        let (a, step) = (ab[0], ab[1] - ab[0]);
        let length = step.hypot();
        let mut done = 0.0;
        while length - done > left {
            done += left;
            let p = a + step * (done / length);
            if on(k) {
                out.last_mut().unwrap().push(p);
            }
            k = (k + 1) % pattern.len();
            left = f64::from(pattern[k]);
            if on(k) {
                out.push(vec![p]);
            }
        }
        left -= length - done;
        if on(k) {
            out.last_mut().unwrap().push(ab[1]);
        }
    }
    out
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
pub const MARKERS: &[&str] = &[
    "o", "s", "^", "v", "<", ">", "D", "d", "p", "h", "*", "P", "X", "+", "x", "|", "_",
];

/// Markers drawn as strokes only (they have no area to fill).
pub fn marker_is_stroked(marker: &str) -> bool {
    matches!(marker, "+" | "x" | "|" | "_")
}

/// The corners of the filled markers but the circle, for a radius of 1. The 3D viewer
/// has the same table.
#[rustfmt::skip]
fn marker_corners(marker: &str) -> Option<&'static [(f64, f64)]> {
    Some(match marker {
        "s" => &[(-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0)],
        "^" => &[(0.0, -1.0), (0.95, 0.8), (-0.95, 0.8)],
        "v" => &[(0.0, 1.0), (-0.95, -0.8), (0.95, -0.8)],
        "<" => &[(-1.0, 0.0), (0.8, -0.95), (0.8, 0.95)],
        ">" => &[(1.0, 0.0), (-0.8, 0.95), (-0.8, -0.95)],
        "D" => &[(0.0, -1.0), (0.8, 0.0), (0.0, 1.0), (-0.8, 0.0)],
        "d" => &[(0.0, -1.0), (0.5, 0.0), (0.0, 1.0), (-0.5, 0.0)],
        "p" => &[(0.0, -1.0), (0.951, -0.309), (0.588, 0.809), (-0.588, 0.809), (-0.951, -0.309)],
        "h" => &[
            (0.0, -1.0), (0.866, -0.5), (0.866, 0.5), (0.0, 1.0), (-0.866, 0.5), (-0.866, -0.5),
        ],
        "*" => &[
            (0.0, -1.0), (0.225, -0.309), (0.951, -0.309), (0.363, 0.118), (0.588, 0.809),
            (0.0, 0.382), (-0.588, 0.809), (-0.363, 0.118), (-0.951, -0.309), (-0.225, -0.309),
        ],
        "P" => &[
            (-0.35, -1.0), (0.35, -1.0), (0.35, -0.35), (1.0, -0.35), (1.0, 0.35), (0.35, 0.35),
            (0.35, 1.0), (-0.35, 1.0), (-0.35, 0.35), (-1.0, 0.35), (-1.0, -0.35), (-0.35, -0.35),
        ],
        "X" => &[
            (-0.5, -1.0), (0.0, -0.5), (0.5, -1.0), (1.0, -0.5), (0.5, 0.0), (1.0, 0.5),
            (0.5, 1.0), (0.0, 0.5), (-0.5, 1.0), (-1.0, 0.5), (-0.5, 0.0), (-1.0, -0.5),
        ],
        _ => return None,
    })
}

/// A marker outline of radius `r` centered on the origin.
pub fn marker_path(marker: &str, r: f64) -> BezPath {
    if let Some(corners) = marker_corners(marker) {
        return polyline(corners.iter().map(|&(x, y)| Point::new(x * r, y * r)), true);
    }
    let lines: &[[(f64, f64); 2]] = match marker {
        "+" => &[[(-r, 0.0), (r, 0.0)], [(0.0, -r), (0.0, r)]],
        "x" => &[[(-r, -r), (r, r)], [(-r, r), (r, -r)]],
        "|" => &[[(0.0, -r), (0.0, r)]],
        "_" => &[[(-r, 0.0), (r, 0.0)]],
        _ => return Circle::new(Point::ORIGIN, r).to_path(0.2),
    };
    let mut p = BezPath::new();
    for &[from, to] in lines {
        p.move_to(from);
        p.line_to(to);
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

    const BOX: Rect = Rect::new(0.0, 0.0, 100.0, 50.0);

    #[test]
    fn clipping_a_line_keeps_what_is_inside() {
        let line = [
            (-20.0, 10.0),
            (20.0, 10.0),
            (20.0, 90.0),
            (60.0, 90.0),
            (60.0, 20.0),
        ];
        let pieces = clip_polyline(line.map(Point::from).to_vec(), BOX, None);
        let want = [
            vec![(0.0, 10.0), (20.0, 10.0), (20.0, 50.0)],
            vec![(60.0, 50.0), (60.0, 20.0)],
        ];
        assert_eq!(
            pieces,
            want.map(|p| p.into_iter().map(Point::from).collect::<Vec<_>>())
        );
        // Through a corner region but never inside.
        let past = [(-10.0, 40.0), (10.0, 70.0)].map(Point::from).to_vec();
        assert!(clip_polyline(past, BOX, None).is_empty());
    }

    /// A fill value of 1e36, or an end near the limit of f64, must not disturb
    /// the visible end of its segment.
    #[test]
    fn distant_ends_cost_no_precision() {
        for far in [1e9, 1e36, HUGE] {
            for (a, b) in [
                ((30.0, 20.0), (30.0, far)),
                ((-1.0, 10.0), (far, 10.0 + far)),
            ] {
                let (a, b) = (Point::from(a), Point::from(b));
                let (p, q) = clip_segment(a, b, BOX).unwrap();
                let (q2, p2) = clip_segment(b, a, BOX).unwrap();
                assert!((p - p2).hypot() < 1e-9 && (q - q2).hypot() < 1e-9);
                let want = if a.x == b.x {
                    ((30.0, 20.0), (30.0, 50.0))
                } else {
                    ((0.0, 11.0), (39.0, 50.0))
                };
                assert!((p - Point::from(want.0)).hypot() < 1e-6, "{far}: {p:?}");
                assert!((q - Point::from(want.1)).hypot() < 1e-6, "{far}: {q:?}");
            }
        }
    }

    #[test]
    fn clipping_a_polygon_keeps_its_area_inside() {
        let area = |p: &[Point]| polyline(p.iter().copied(), true).area().abs();
        // A concave shape poking out of three sides.
        let shape = [
            (-50.0, 10.0),
            (150.0, 10.0),
            (150.0, 20.0),
            (50.0, 20.0),
            (50.0, 80.0),
            (40.0, 80.0),
            (40.0, 20.0),
            (-50.0, 20.0),
        ];
        let out = clip_polygon(shape.map(Point::from).to_vec(), BOX);
        assert!(out.iter().all(|&p| holds(BOX, p)));
        assert!((area(&out) - (100.0 * 10.0 + 10.0 * 30.0)).abs() < 1e-9);
        let away = [(200.0, 0.0), (300.0, 0.0), (300.0, 9.0)].map(Point::from);
        assert!(clip_polygon(away.to_vec(), BOX).len() < 3);
    }

    /// The dashes of `pts` that reach into `r`, as distances along the x axis.
    fn on(pieces: &[Vec<Point>], pattern: &[f32], r: Rect) -> Vec<(f64, f64)> {
        pieces
            .iter()
            .flat_map(|p| dashes(p, pattern, 0.0))
            .filter_map(|d| clip_segment(d[0], d[d.len() - 1], r))
            .map(|(a, b)| (a.x, b.x))
            .collect()
    }

    #[test]
    fn dashes_do_not_move_when_a_line_is_cut() {
        let (pattern, y) = ([4.0, 3.0, 1.0, 3.0], 10.0);
        let line = vec![Point::new(-1e5 - 0.3, y), Point::new(1e5, y)];
        let whole = on(std::slice::from_ref(&line), &pattern, BOX);
        let cut = on(&clip_polyline(line, BOX, Some(11.0)), &pattern, BOX);
        assert_eq!(whole.len(), cut.len());
        for (a, b) in whole.iter().zip(&cut) {
            assert!(
                (a.0 - b.0).abs() < 1e-6 && (a.1 - b.1).abs() < 1e-6,
                "{a:?} {b:?}"
            );
        }
    }

    #[test]
    fn dashes_continue_from_piece_to_piece() {
        let line: Vec<Point> = (0..=10)
            .map(|i| Point::new(f64::from(i) * 2.5, 0.0))
            .collect();
        let whole = dashes(&line, &[4.0, 3.0], 0.0);
        assert_eq!(whole.len(), 4); // on at 0-4, 7-11, 14-18, 21-25
        assert_eq!(whole[1].first(), Some(&Point::new(7.0, 0.0)));
        assert_eq!(whole[1].last(), Some(&Point::new(11.0, 0.0)));
        let length =
            |ds: &[Vec<Point>]| -> f64 { ds.iter().map(|d| (d[d.len() - 1] - d[0]).hypot()).sum() };
        let pieces: f64 = line
            .windows(2)
            .map(|ab| length(&dashes(ab, &[4.0, 3.0], ab[0].x)))
            .sum();
        assert!((pieces - length(&whole)).abs() < 1e-9);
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
        assert_eq!(Scale::Log.extend(-1.0), f64::NEG_INFINITY);
        assert_eq!(Scale::Logit.extend(1.0), f64::INFINITY);
        assert!(Scale::Log.extend(f64::NAN).is_nan());
    }

    #[test]
    fn unknown_scale_codes_are_errors() {
        assert_eq!(Scale::parse("symlog:0.5"), Ok(Scale::Symlog(0.5)));
        for code in ["sqrt", "", "symlog:", "symlog:0", "symlog:nan", "Log"] {
            assert!(Scale::parse(code).is_err(), "{code:?} was accepted");
        }
    }

    #[test]
    fn symlog_is_odd_and_continuous_at_threshold() {
        let s = Scale::Symlog(1.0);
        assert_eq!(s.apply(-3.0), -s.apply(3.0));
        assert!((s.apply(1.0 - 1e-9) - s.apply(1.0 + 1e-9)).abs() < 1e-6);
    }
}
