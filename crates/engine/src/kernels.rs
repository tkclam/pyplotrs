//! Numeric kernels that would be slow in Python: data ranges, binning, density
//! estimates, contouring and colormapping.

use std::collections::HashMap;

use crate::geometry::Scale;

pub type Result<T> = std::result::Result<T, String>;

/// The largest buffer one kernel may allocate (matches the raster backend's
/// limit), so an oversized request fails with a message instead of aborting.
const MAX_KERNEL_BYTES: f64 = 4.0e9;

fn check_alloc(bytes: f64, who: &str, shape: &str) -> Result<()> {
    if bytes > MAX_KERNEL_BYTES {
        return Err(format!(
            "{who} would allocate {shape} ({:.1} GB, limit {:.0} GB); reduce the resolution or bin count",
            bytes / 1e9,
            MAX_KERNEL_BYTES / 1e9
        ));
    }
    Ok(())
}

fn check_grid(len: usize, w: usize, h: usize, who: &str) -> Result<()> {
    let want = w
        .checked_mul(h)
        .ok_or_else(|| format!("{who}: grid shape {w}x{h} overflows"))?;
    if len < want {
        return Err(format!(
            "{who}: a {w}x{h} grid needs {want} values, got {len}"
        ));
    }
    Ok(())
}

/// `(min, max)` over the finite values for which `keep` holds.
fn range_where(
    values: impl IntoIterator<Item = f64>,
    keep: impl Fn(f64) -> bool,
) -> Option<(f64, f64)> {
    let mut out: Option<(f64, f64)> = None;
    for v in values {
        if v.is_finite() && keep(v) {
            out = Some(match out {
                Some((lo, hi)) => (lo.min(v), hi.max(v)),
                None => (v, v),
            });
        }
    }
    out
}

/// `(min, max)` of the finite values.
pub fn finite_range(values: &[f64]) -> Option<(f64, f64)> {
    range_where(values.iter().copied(), |_| true)
}

/// `(min, max)` of the finite values in `scale`'s domain (positive for log).
pub fn scaled_range(values: &[f64], scale: Scale) -> Option<(f64, f64)> {
    range_where(values.iter().copied(), |v| scale.apply(v).is_finite())
}

/// `(min, max)` over `value + offset` (and `value - offset` if `two_sided`).
pub fn offset_range(values: &[f64], offsets: &[f64], two_sided: bool) -> Option<(f64, f64)> {
    let hi = range_where(values.iter().zip(offsets).map(|(v, e)| v + e), |_| true);
    if !two_sided {
        return hi;
    }
    let lo = range_where(values.iter().zip(offsets).map(|(v, e)| v - e), |_| true);
    match (lo, hi) {
        (Some(a), Some(b)) => Some((a.0.min(b.0), a.1.max(b.1))),
        (a, b) => a.or(b),
    }
}

/// The largest finite `ys[i]` whose `xs[i]` lies in `lo..=hi`.
pub fn peak(xs: &[f64], ys: &[f64], lo: f64, hi: f64) -> Option<f64> {
    xs.iter()
        .zip(ys)
        .filter(|&(&x, &y)| (lo..=hi).contains(&x) && y.is_finite())
        .map(|(_, &y)| y)
        .reduce(f64::max)
}

/// How a value between two color limits becomes a position on the colormap.
///
/// Must stay numerically identical to the norms in `norms.py`.
#[derive(Debug, Clone, PartialEq)]
pub enum Norm {
    Linear,
    Log,
    /// Linear on either side of a center that sits in the middle of the map.
    TwoSlope(f64),
    /// One position per bin between the boundaries.
    Boundary(Vec<f64>),
}

impl Norm {
    /// Parse a norm code: `linear`, `log`, `twoslope:<center>` or
    /// `boundary:<b0>,<b1>,...`.
    pub fn parse(code: &str) -> Result<Norm> {
        let numbers = |s: &str| {
            s.split(',')
                .map(|v| v.parse().ok())
                .collect::<Option<Vec<f64>>>()
        };
        match code.split_once(':') {
            None if code == "linear" => Some(Norm::Linear),
            None if code == "log" => Some(Norm::Log),
            Some(("twoslope", c)) => c.parse().ok().map(Norm::TwoSlope),
            Some(("boundary", b)) => numbers(b).filter(|b| b.len() > 1).map(Norm::Boundary),
            _ => None,
        }
        .ok_or_else(|| format!("unknown norm {code:?}"))
    }
}

/// The entry of a 256-entry color table for a position in `0..=1`.
#[inline]
pub fn color_index(t: f32) -> usize {
    ((t * 255.0).round() as usize).min(255)
}

/// Maps values to positions on a 256-entry lookup table through a norm.
pub struct ColorMapper<'a> {
    lut: &'a [u8],
    norm: Norm,
    lo: f64,
    hi: f64,
}

impl<'a> ColorMapper<'a> {
    pub fn new(lut: &'a [u8], norm: Norm, vmin: f64, vmax: f64) -> Self {
        let (lo, hi) = match norm {
            Norm::Log => (vmin.log10(), vmax.log10()),
            _ => (vmin, vmax),
        };
        Self { lut, norm, lo, hi }
    }

    /// Normalized position in `0..=1`, or `None` for a value that is not
    /// finite or has no place on the norm (0 or less on a log norm).
    #[inline]
    pub fn position(&self, v: f64) -> Option<f32> {
        let along = |v: f64, lo: f64, hi: f64| if hi > lo { (v - lo) / (hi - lo) } else { 0.0 };
        let t = match &self.norm {
            Norm::Linear => along(v, self.lo, self.hi),
            Norm::Log if v > 0.0 => along(v.log10(), self.lo, self.hi),
            Norm::Log => f64::NAN,
            Norm::TwoSlope(c) if v < *c => 0.5 * along(v, self.lo, *c),
            Norm::TwoSlope(c) => 0.5 + 0.5 * along(v, *c, self.hi),
            Norm::Boundary(b) => {
                let bins = b.len() - 1;
                (b[1..bins].partition_point(|&x| x <= v) as f64 + 0.5) / bins as f64
            }
        };
        (v.is_finite() && !t.is_nan()).then(|| t.clamp(0.0, 1.0) as f32)
    }

    /// RGBA at a position from [`Self::position`]; transparent for `None`.
    #[inline]
    pub fn color(&self, position: Option<f32>) -> [u8; 4] {
        position.map_or([0; 4], |t| {
            let i = color_index(t) * 4;
            [
                self.lut[i],
                self.lut[i + 1],
                self.lut[i + 2],
                self.lut[i + 3],
            ]
        })
    }

    pub fn lut(&self) -> &'a [u8] {
        self.lut
    }
}

/// One RGBA quadruple per value, as a flat byte buffer.
pub fn map_colors(values: &[f64], mapper: &ColorMapper) -> Vec<u8> {
    values
        .iter()
        .flat_map(|&v| mapper.color(mapper.position(v)))
        .collect()
}

/// What one histogram bin costs by the time it is drawn, in bytes.
const BIN_BYTES: f64 = 400.0;

/// How to bin one axis.
#[derive(Debug, Clone)]
pub enum Bins {
    /// This many equal bins.
    Even(usize),
    /// Bins between these edges.
    Edges(Vec<f64>),
}

impl Bins {
    /// The bin edges, exactly those of `numpy.histogram`. `range` places even
    /// bins.
    pub fn edges(&self, range: (f64, f64)) -> Result<Vec<f64>> {
        let n = match self {
            Bins::Even(n) => *n,
            Bins::Edges(e) => {
                if e.len() < 2 || !e.is_sorted() || !e.iter().all(|v| v.is_finite()) {
                    return Err("bin edges must be at least two finite increasing numbers".into());
                }
                return Ok(e.clone());
            }
        };
        let (mut lo, mut hi) = range;
        if !(lo <= hi && (hi - lo).is_finite()) {
            return Err(format!(
                "the histogram range must be two finite numbers, the smaller first; got {lo:?}, {hi:?}"
            ));
        }
        if n == 0 {
            return Err("a histogram needs at least one bin".into());
        }
        check_alloc(n as f64 * BIN_BYTES, "histogram", &format!("{n} bins"))?;
        if lo == hi {
            (lo, hi) = (lo - 0.5, hi + 0.5);
        }
        let step = (hi - lo) / n as f64;
        let edge = |i: usize| if i == n { hi } else { i as f64 * step + lo };
        Ok((0..=n).map(edge).collect())
    }
}

/// The bin of `v` judged by the edges themselves: `edges[i] <= v < edges[i + 1]`,
/// the last bin including its upper edge.
fn bin_index(edges: &[f64], v: f64) -> Option<usize> {
    let last = edges.len() - 1;
    if !(edges[0] <= v && v <= edges[last]) {
        return None;
    }
    // Right at once for even bins, up to rounding.
    let guess = ((v - edges[0]) / (edges[last] - edges[0]) * last as f64) as usize;
    if guess < last && edges[guess] <= v && v < edges[guess + 1] {
        return Some(guess);
    }
    Some((edges.partition_point(|&e| e <= v) - 1).min(last - 1))
}

/// `(edges, counts)` of a histogram, as `numpy.histogram` gives them; values
/// that are not finite are left out.
pub fn histogram(
    values: &[f64],
    bins: &Bins,
    range: Option<(f64, f64)>,
    density: bool,
) -> Result<(Vec<f64>, Vec<f64>)> {
    let range = range.or_else(|| finite_range(values)).unwrap_or((0.0, 1.0));
    let edges = bins.edges(range)?;
    let mut counts = vec![0.0f64; edges.len() - 1];
    for &v in values {
        if let Some(i) = bin_index(&edges, v) {
            counts[i] += 1.0;
        }
    }
    let total: f64 = counts.iter().sum();
    if density && total > 0.0 {
        for (c, e) in counts.iter_mut().zip(edges.windows(2)) {
            *c = if *c > 0.0 {
                *c / (e[1] - e[0]) / total
            } else {
                0.0
            };
        }
    }
    Ok((edges, counts))
}

/// Row-major counts of points in the bins between `xedges` and `yedges`.
pub fn hist2d(xs: &[f64], ys: &[f64], xedges: &[f64], yedges: &[f64]) -> Result<Vec<f64>> {
    let (nx, ny) = (xedges.len() - 1, yedges.len() - 1);
    check_alloc(
        nx as f64 * ny as f64 * 40.0,
        "hist2d",
        &format!("{nx} x {ny} bins"),
    )?;
    let mut counts = vec![0.0f64; nx * ny];
    for (&x, &y) in xs.iter().zip(ys) {
        if let (Some(c), Some(r)) = (bin_index(xedges, x), bin_index(yedges, y)) {
            counts[r * nx + c] += 1.0;
        }
    }
    Ok(counts)
}

/// Gaussian kernel density of `samples` at `grid` (Scott's rule when
/// `bandwidth <= 0`).
pub fn gaussian_kde(samples: &[f64], grid: &[f64], bandwidth: f64) -> Vec<f64> {
    let n = samples.len();
    if n == 0 {
        return vec![0.0; grid.len()];
    }
    let mean = samples.iter().sum::<f64>() / n as f64;
    let var = samples.iter().map(|s| (s - mean).powi(2)).sum::<f64>() / n as f64;
    let std = var.sqrt();
    let bw = if bandwidth > 0.0 {
        bandwidth
    } else {
        let b = (n as f64).powf(-0.2) * std;
        if b > 0.0 { b } else { 1.0 }
    };
    let norm = 1.0 / (n as f64 * bw * (2.0 * std::f64::consts::PI).sqrt());
    grid.iter()
        .map(|&g| {
            let s: f64 = samples
                .iter()
                .map(|&x| {
                    let z = (g - x) / bw;
                    (-0.5 * z * z).exp()
                })
                .sum();
            s * norm
        })
        .collect()
}

/// `(min, max)` of x and of y over the points with two finite coordinates.
pub fn point_ranges(xs: &[f64], ys: &[f64]) -> Option<((f64, f64), (f64, f64))> {
    let points = || {
        let pairs = xs.iter().zip(ys);
        pairs.filter(|(x, y)| x.is_finite() && y.is_finite())
    };
    let x = range_where(points().map(|p| *p.0), |_| true)?;
    Some((x, range_where(points().map(|p| *p.1), |_| true)?))
}

/// Hexagonal binning: `(centers with counts, column pitch, row pitch)` for the
/// cells holding at least `mincount` points. Rows of cells alternate between
/// two lattices, half a pitch apart.
#[allow(clippy::type_complexity)]
pub fn hexbin(
    xs: &[f64],
    ys: &[f64],
    gridsize: usize,
    mincount: f64,
) -> Result<(Vec<(f64, f64, f64)>, f64, f64)> {
    if gridsize == 0 {
        return Err("hexbin needs a gridsize of at least 1".into());
    }
    let nx = gridsize;
    let ny = ((nx as f64 / 3.0_f64.sqrt()) as usize).max(1);
    check_alloc(
        nx as f64 * ny as f64 * 80.0,
        "hexbin",
        &format!("about {nx} x {} cells", 2 * ny),
    )?;
    let (x, y) = point_ranges(xs, ys).unwrap_or(((0.0, 1.0), (0.0, 1.0)));
    let (xlo, xhi) = expand_if_singular(x.0, x.1);
    let (ylo, yhi) = expand_if_singular(y.0, y.1);
    let pad = 1e-9 * (xhi - xlo);
    let (xlo, xhi) = (xlo - pad, xhi + pad);
    let sx = (xhi - xlo) / nx as f64;
    let sy = (yhi - ylo) / ny as f64;
    let (nx1, ny1, nx2, ny2) = (nx + 1, ny + 1, nx, ny);
    let mut n1 = vec![0.0_f64; nx1 * ny1];
    let mut n2 = vec![0.0_f64; nx2 * ny2];
    for (&px, &py) in xs.iter().zip(ys) {
        if !(px.is_finite() && py.is_finite()) {
            continue;
        }
        let x = (px - xlo) / sx;
        let y = (py - ylo) / sy;
        let (ix1, iy1) = (x.round_ties_even(), y.round_ties_even());
        let (ix2, iy2) = (x.floor(), y.floor());
        let d1 = (x - ix1).powi(2) + 3.0 * (y - iy1).powi(2);
        let d2 = (x - ix2 - 0.5).powi(2) + 3.0 * (y - iy2 - 0.5).powi(2);
        if d1 < d2 {
            if let (Some(ix), Some(iy)) = (in_grid(ix1, nx1), in_grid(iy1, ny1)) {
                n1[iy * nx1 + ix] += 1.0;
            }
        } else if let (Some(ix), Some(iy)) = (in_grid(ix2, nx2), in_grid(iy2, ny2)) {
            n2[iy * nx2 + ix] += 1.0;
        }
    }
    let mut out = Vec::new();
    for (counts, columns, shift) in [(n1, nx1, 0.0), (n2, nx2, 0.5)] {
        for (i, n) in counts.into_iter().enumerate().filter(|c| c.1 >= mincount) {
            let (ix, iy) = ((i % columns) as f64, (i / columns) as f64);
            out.push((xlo + (ix + shift) * sx, ylo + (iy + shift) * sy, n));
        }
    }
    Ok((out, sx, sy))
}

fn in_grid(v: f64, n: usize) -> Option<usize> {
    (v >= 0.0 && v < n as f64).then_some(v as usize)
}

fn expand_if_singular(lo: f64, hi: f64) -> (f64, f64) {
    if hi > lo {
        return (lo, hi);
    }
    if lo == 0.0 && hi == 0.0 {
        return (-0.1, 0.1);
    }
    (lo - 0.1 * lo.abs(), hi + 0.1 * hi.abs())
}

/// Where along `va..vb` the value crosses `level`.
fn iso_t(va: f64, vb: f64, level: f64) -> f64 {
    let d = vb - va;
    if d == 0.0 { 0.5 } else { (level - va) / d }
}

/// Stable ids for grid edges, shared by the two cells either side.
fn edge_h(r: usize, c: usize, w: usize) -> u64 {
    ((r * w + c) as u64) << 1
}

fn edge_v(r: usize, c: usize, w: usize) -> u64 {
    (((r * w + c) as u64) << 1) | 1
}

/// One marching-squares segment: the grid edges its ends lie on, and the
/// crossing points on them.
struct IsoSeg {
    ends: [u64; 2],
    pts: [(f64, f64); 2],
}

/// A contour polyline in grid coordinates: `(level index, closed, points)`.
pub type ContourLine = (u32, bool, Vec<(f64, f64)>);

/// Join marching-squares segments into polylines by the grid edges they share.
/// Open paths are walked from their free ends first, then closed loops.
fn stitch_polylines(segs: &[IsoSeg]) -> Vec<(bool, Vec<(f64, f64)>)> {
    const NONE: usize = usize::MAX;
    let mut adj: HashMap<u64, [usize; 2]> = HashMap::with_capacity(segs.len() * 2);
    for (i, s) in segs.iter().enumerate() {
        for &e in &s.ends {
            let slot = adj.entry(e).or_insert([NONE; 2]);
            if slot[0] == NONE {
                slot[0] = i;
            } else {
                slot[1] = i;
            }
        }
    }
    let at = |seg: usize, edge: u64| {
        let s = &segs[seg];
        if s.ends[0] == edge {
            s.pts[0]
        } else {
            s.pts[1]
        }
    };
    let walk = |start: u64, si: usize, used: &mut Vec<bool>| {
        let (mut edge, mut seg) = (start, si);
        let mut points = vec![at(seg, edge)];
        loop {
            used[seg] = true;
            let e = segs[seg].ends;
            edge = if e[0] == edge { e[1] } else { e[0] };
            if edge == start {
                return (true, points); // closed loop: back where we began
            }
            points.push(at(seg, edge));
            let n = adj[&edge];
            seg = match n.iter().find(|&&i| i != NONE && !used[i]) {
                Some(&next) => next,
                None => return (false, points),
            };
        }
    };
    let mut used = vec![false; segs.len()];
    let mut out = Vec::new();
    for (i, s) in segs.iter().enumerate() {
        if used[i] {
            continue;
        }
        if let Some(&end) = s.ends.iter().find(|e| adj[e][1] == NONE) {
            out.push(walk(end, i, &mut used));
        }
    }
    for (i, s) in segs.iter().enumerate() {
        if !used[i] {
            out.push(walk(s.ends[0], i, &mut used));
        }
    }
    out
}

/// Marching-squares iso-lines of a `w x h` row-major grid, one set per level.
pub fn contour_lines(
    values: &[f64],
    w: usize,
    h: usize,
    levels: &[f64],
) -> Result<Vec<ContourLine>> {
    check_grid(values.len(), w, h, "contour_lines")?;
    let mut out = Vec::new();
    if w < 2 || h < 2 {
        return Ok(out);
    }
    let mut segs: Vec<IsoSeg> = Vec::new();
    for (li, &level) in levels.iter().enumerate() {
        let li = li as u32;
        segs.clear();
        for r in 0..h - 1 {
            for c in 0..w - 1 {
                let a = values[r * w + c]; // A: (c,   r)
                let b = values[r * w + c + 1]; // B: (c+1, r)
                let cc = values[(r + 1) * w + c + 1]; // C: (c+1, r+1)
                let d = values[(r + 1) * w + c]; // D: (c,   r+1)
                if !(a.is_finite() && b.is_finite() && cc.is_finite() && d.is_finite()) {
                    continue;
                }
                let case = ((a >= level) as u8) << 3
                    | ((b >= level) as u8) << 2
                    | ((cc >= level) as u8) << 1
                    | (d >= level) as u8;
                if case == 0 || case == 15 {
                    continue;
                }
                let (fc, fr) = (c as f64, r as f64);
                let ab = (edge_h(r, c, w), (fc + iso_t(a, b, level), fr));
                let bc = (edge_v(r, c + 1, w), (fc + 1.0, fr + iso_t(b, cc, level)));
                let cd = (edge_h(r + 1, c, w), (fc + iso_t(d, cc, level), fr + 1.0));
                let da = (edge_v(r, c, w), (fc, fr + iso_t(a, d, level)));
                let mut seg = |p: (u64, (f64, f64)), q: (u64, (f64, f64))| {
                    segs.push(IsoSeg {
                        ends: [p.0, q.0],
                        pts: [p.1, q.1],
                    });
                };
                match case {
                    1 | 14 => seg(cd, da),
                    2 | 13 => seg(bc, cd),
                    3 | 12 => seg(bc, da),
                    4 | 11 => seg(ab, bc),
                    6 | 9 => seg(ab, cd),
                    7 | 8 => seg(ab, da),
                    5 | 10 => {
                        if ((a + b + cc + d) * 0.25 >= level) == (case == 10) {
                            seg(ab, bc);
                            seg(cd, da);
                        } else {
                            seg(da, ab);
                            seg(bc, cd);
                        }
                    }
                    _ => {}
                }
            }
        }
        out.extend(
            stitch_polylines(&segs)
                .into_iter()
                .map(|(closed, points)| (li, closed, points)),
        );
    }
    Ok(out)
}

/// Filled contours as an RGBA image, `upsample` pixels per grid cell, with each
/// band painted from `band_lut` (4 bytes per band).
pub fn contourf_image(
    values: &[f64],
    w: usize,
    h: usize,
    edges: &[f64],
    band_lut: &[u8],
    upsample: usize,
) -> Result<(Vec<u8>, usize, usize)> {
    check_grid(values.len(), w, h, "contourf_image")?;
    let up = upsample.max(1);
    if w < 2 || h < 2 || edges.len() < 2 {
        return Ok((Vec::new(), 0, 0));
    }
    let ow = (w - 1) * up + 1;
    let oh = (h - 1) * up + 1;
    check_alloc(
        ow as f64 * oh as f64 * 4.0,
        "contourf_image",
        &format!("{ow} x {oh} px"),
    )?;
    let nbands = edges.len() - 1;
    let pad = 1e-9 * (edges[nbands] - edges[0]).abs();
    let mut buf = vec![0u8; ow * oh * 4];
    for oy in 0..oh {
        let gy = (oh - 1 - oy) as f64 / up as f64;
        let r0 = gy.floor() as usize;
        let r1 = (r0 + 1).min(h - 1);
        let fy = gy - r0 as f64;
        for ox in 0..ow {
            let gx = ox as f64 / up as f64;
            let c0 = gx.floor() as usize;
            let c1 = (c0 + 1).min(w - 1);
            let fx = gx - c0 as f64;
            let v00 = values[r0 * w + c0];
            let v10 = values[r0 * w + c1];
            let v01 = values[r1 * w + c0];
            let v11 = values[r1 * w + c1];
            if !(v00.is_finite() && v10.is_finite() && v01.is_finite() && v11.is_finite()) {
                continue;
            }
            let top = v00 + (v10 - v00) * fx;
            let bot = v01 + (v11 - v01) * fx;
            let val = top + (bot - top) * fy;
            if val < edges[0] - pad || val > edges[nbands] + pad {
                continue;
            }
            let mut band = 0;
            while band + 1 < nbands && val >= edges[band + 1] {
                band += 1;
            }
            let li = band * 4;
            let o = (oy * ow + ox) * 4;
            buf[o] = band_lut[li];
            buf[o + 1] = band_lut[li + 1];
            buf[o + 2] = band_lut[li + 2];
            buf[o + 3] = band_lut[li + 3];
        }
    }
    Ok((buf, ow, oh))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn peak_looks_only_inside_the_range() {
        let xs = [0.0, 1.0, 2.0, 3.0];
        let ys = [5.0, 1.0, f64::NAN, 9.0];
        assert_eq!(super::peak(&xs, &ys, 0.5, 2.5), Some(1.0));
        assert_eq!(super::peak(&xs, &ys, 0.0, 3.0), Some(9.0));
        assert_eq!(super::peak(&xs, &ys, 10.0, 11.0), None);
    }

    #[test]
    fn norm_codes_parse_or_fail() {
        assert_eq!(Norm::parse("twoslope:-1.5"), Ok(Norm::TwoSlope(-1.5)));
        assert_eq!(
            Norm::parse("boundary:0,1e3"),
            Ok(Norm::Boundary(vec![0.0, 1000.0]))
        );
        for code in [
            "",
            "gamma",
            "boundary:1",
            "boundary:1,x",
            "twoslope:",
            "log:2",
        ] {
            assert!(Norm::parse(code).is_err(), "{code:?} was accepted");
        }
    }

    /// Every multiple of a tenth, as rounded data has them, goes into the bin
    /// that starts there, though dividing by the bin width misses many.
    #[test]
    fn values_on_an_edge_open_the_bin_above() {
        let values: Vec<f64> = (0..=60).map(|i| f64::from(i) / 10.0).collect();
        let (edges, counts) = histogram(&values, &Bins::Even(60), None, false).unwrap();
        for (i, count) in counts.iter().enumerate() {
            let inside = |v: &&f64| edges[i] <= **v && (**v < edges[i + 1] || i == 59);
            assert_eq!(*count, values.iter().filter(inside).count() as f64);
        }
        assert_eq!(counts.iter().sum::<f64>(), 61.0);
    }

    #[test]
    fn oversized_requests_are_refused() {
        assert!(histogram(&[1.0], &Bins::Even(1 << 40), None, false).is_err());
        assert!(hexbin(&[1.0], &[1.0], 1 << 30, 1.0).is_err());
        assert!(hexbin(&[1.0], &[1.0], 0, 1.0).is_err());
    }
}
