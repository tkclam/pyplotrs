//! Numeric kernels that would be slow in Python: data ranges, binning, density
//! estimates and colormapping.

use crate::geometry::Scale;
use crate::parallel;

pub type Result<T> = std::result::Result<T, String>;

/// The largest buffer one kernel may allocate (matches the raster backend's
/// limit), so an oversized request fails with a message instead of aborting.
const MAX_KERNEL_BYTES: f64 = 4.0e9;

pub(crate) fn check_alloc(bytes: f64, who: &str, shape: &str) -> Result<()> {
    if bytes > MAX_KERNEL_BYTES {
        return Err(format!(
            "{who} would allocate {shape} ({:.1} GB, limit {:.0} GB); reduce the resolution or bin count",
            bytes / 1e9,
            MAX_KERNEL_BYTES / 1e9
        ));
    }
    Ok(())
}

/// The points at angles `theta` and radii `r`, relative to the center, where the
/// radius is `rmin`. Angles count from `zero`, clockwise if `direction` is -1.
/// Radii below `rmin` become `inside`: 0 for the center, NaN for no point.
pub fn polar(
    theta: &[f64],
    r: &[f64],
    (zero, direction): (f64, f64),
    rmin: f64,
    inside: f64,
) -> (Vec<f64>, Vec<f64>) {
    let point = |(t, r): (&f64, &f64)| {
        let (sin, cos) = (zero + direction * t).sin_cos();
        let r = if *r < rmin { inside } else { r - rmin };
        (r * cos, r * sin)
    };
    theta.iter().zip(r).map(point).unzip()
}

/// `(min, max)` of each of the `N` columns over the rows in which every value lies
/// strictly inside its column's `domain`, or `None` if there is no such row. `get`
/// reads a cell.
///
/// This runs over all data each time a figure is drawn, so it is written for the
/// compiler to turn into vector instructions: no branches, and several rows at once.
pub fn ranges<T, const N: usize>(
    columns: [&[T]; N],
    get: impl Fn(&T) -> f64 + Copy,
    domain: [(f64, f64); N],
) -> Option<[(f64, f64); N]> {
    const ROWS: usize = 8;
    let n = columns.iter().map(|c| c.len()).min().unwrap_or(0);
    let mut lo = [[f64::INFINITY; ROWS]; N];
    let mut hi = [[f64::NEG_INFINITY; ROWS]; N];
    let mut take = |rows: [&[T]; N], len: usize| {
        let mut v = [[f64::NAN; ROWS]; N];
        for c in 0..N {
            for (v, cell) in v[c].iter_mut().zip(&rows[c][..len]) {
                *v = get(cell);
            }
        }
        let mut shown = [true; ROWS];
        for c in 0..N {
            for (shown, v) in shown.iter_mut().zip(v[c]) {
                *shown &= (v > domain[c].0) & (v < domain[c].1); // false for NaN
            }
        }
        for c in 0..N {
            for i in 0..ROWS {
                let (low, high) = if shown[i] {
                    (v[c][i], v[c][i])
                } else {
                    (f64::INFINITY, f64::NEG_INFINITY)
                };
                lo[c][i] = if low < lo[c][i] { low } else { lo[c][i] };
                hi[c][i] = if high > hi[c][i] { high } else { hi[c][i] };
            }
        }
    };
    let whole = n - n % ROWS;
    for at in (0..whole).step_by(ROWS) {
        take(columns.map(|c| &c[at..at + ROWS]), ROWS);
    }
    take(columns.map(|c| &c[whole..n]), n - whole);
    let out = std::array::from_fn(|c| {
        let least = lo[c].into_iter().fold(f64::INFINITY, f64::min);
        (least, hi[c].into_iter().fold(f64::NEG_INFINITY, f64::max))
    });
    out.iter().all(|(lo, hi)| lo <= hi).then_some(out)
}

/// `(min, max)` of the finite values.
pub fn finite_range(values: &[f64]) -> Option<(f64, f64)> {
    ranges([values], |v| *v, [Scale::Linear.domain()]).map(|[r]| r)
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

/// How far aside each of the points `at` these places along a line goes, so that
/// points of diameter `size` do not cover each other: as little as the ones before
/// it, in order along the line, let it. Where that takes more than `room` to either
/// side the points overlap instead: those within one `size` along the line then
/// stand in a row, evenly, and the longest row fills the room.
pub fn swarm(at: &[f64], size: f64, room: f64) -> Vec<f64> {
    let mut order: Vec<usize> = (0..at.len()).filter(|&i| at[i].is_finite()).collect();
    order.sort_by(|&a, &b| at[a].total_cmp(&at[b]));
    let mut aside = vec![f64::NAN; at.len()];
    if beside(at, &order, size, room, &mut aside) {
        return aside;
    }
    let mut rows: Vec<&[usize]> = Vec::new();
    let mut rest = &order[..];
    while let Some(&first) = rest.first() {
        let n = rest.partition_point(|&i| at[i] < at[first] + size).max(1);
        let (row, after) = rest.split_at(n);
        rows.push(row);
        rest = after;
    }
    let longest = rows.iter().map(|r| r.len()).max().unwrap_or(1);
    let step = size.min(2.0 * room / (longest.max(2) - 1) as f64);
    for row in rows {
        // From the middle outward, to the right and to the left in turn.
        let shift = if row.len().is_multiple_of(2) {
            0.5
        } else {
            0.0
        };
        for (k, &i) in row.iter().enumerate() {
            let out = k.div_ceil(2) as f64;
            aside[i] = step * (if k % 2 == 1 { out } else { -out } - shift);
        }
    }
    aside
}

/// Put the points in this `order` beside each other for [`swarm`]; false once one
/// needs more than the `room`.
fn beside(at: &[f64], order: &[usize], size: f64, room: f64, aside: &mut [f64]) -> bool {
    let mut from = 0;
    let mut blocked: Vec<(f64, f64)> = Vec::new();
    for (k, &i) in order.iter().enumerate() {
        while at[order[from]] <= at[i] - size {
            from += 1;
        }
        // What each point nearby leaves no room in.
        blocked.clear();
        blocked.extend(order[from..k].iter().map(|&j| {
            let reach = (size * size - (at[i] - at[j]).powi(2)).max(0.0).sqrt();
            (aside[j] - reach, aside[j] + reach)
        }));
        blocked.sort_unstable_by(|a, b| a.0.total_cmp(&b.0));
        let free = |v: f64| {
            let slack = 1e-9 * size;
            !blocked
                .iter()
                .any(|&(lo, hi)| lo + slack < v && v < hi - slack)
        };
        let ends = blocked.iter().flat_map(|&(lo, hi)| [hi, lo]);
        let best = std::iter::once(0.0)
            .chain(ends)
            .filter(|v| v.abs() <= room)
            .filter(|&v| free(v))
            .min_by(|a, b| a.abs().total_cmp(&b.abs()));
        let Some(best) = best else { return false };
        aside[i] = best;
    }
    true
}

/// The most bins that [`auto_bins`] chooses.
const AUTO_BINS: f64 = 1000.0;

/// How many equal bins suit the finite `values` within `range`: as many as
/// `numpy.histogram(bins="auto")` makes of them, which are those of Sturges or of
/// Freedman and Diaconis, whichever are narrower. Those of whole numbers are at
/// least 1 wide, as narrower ones would be empty in between.
pub fn auto_bins(values: &[f64], range: Option<(f64, f64)>) -> usize {
    let Some((lo, hi)) = range.or_else(|| finite_range(values)) else {
        return 1;
    };
    let mut inside: Vec<f64> = values
        .iter()
        .copied()
        .filter(|v| (lo..=hi).contains(v))
        .collect();
    let Some((least, most)) = finite_range(&inside) else {
        return 1;
    };
    let n = inside.len() as f64;
    let mut width = (most - least) / (n.log2() + 1.0);
    inside.sort_unstable_by(f64::total_cmp);
    let spread = 2.0 * (quantile(&inside, 0.75) - quantile(&inside, 0.25)) / n.cbrt();
    if spread > 0.0 {
        width = width.min(spread);
    }
    if inside.iter().all(|v| v.fract() == 0.0) {
        width = width.max(1.0);
    }
    if width > 0.0 {
        ((hi - lo) / width).ceil().clamp(1.0, AUTO_BINS) as usize
    } else {
        1
    }
}

/// `(edges, counts)` of a histogram, as `numpy.histogram` gives them; values
/// that are not finite are left out. With `weights`, each value counts as much as
/// its weight, and not at all if that is missing.
pub fn histogram(
    values: &[f64],
    bins: &Bins,
    range: Option<(f64, f64)>,
    density: bool,
    weights: Option<&[f64]>,
) -> Result<(Vec<f64>, Vec<f64>)> {
    let range = range.or_else(|| finite_range(values)).unwrap_or((0.0, 1.0));
    let edges = bins.edges(range)?;
    let mut counts = vec![0.0f64; edges.len() - 1];
    for (k, &v) in values.iter().enumerate() {
        let weight = weights.map_or(1.0, |w| w.get(k).copied().unwrap_or(0.0));
        if let Some(i) = bin_index(&edges, v).filter(|_| weight.is_finite()) {
            counts[i] += weight;
        }
    }
    let total: f64 = counts.iter().sum();
    if density && total != 0.0 {
        for (c, e) in counts.iter_mut().zip(edges.windows(2)) {
            *c = if *c != 0.0 {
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

/// Samples from which [`gaussian_kde`] works on counts instead of single samples.
const KDE_MANY: usize = 10_000;
/// Counting bins per bandwidth. Moving samples to the nearest two bins changes a
/// density by at most 1 / 8 / 64^2 = 3e-5 of the peak of a kernel.
const KDE_FINE: f64 = 64.0;

/// Gaussian kernel density of the finite `samples` at `grid`. A `bandwidth` of 0
/// means Scott's rule on the sample standard deviation.
pub fn gaussian_kde(samples: &[f64], grid: &[f64], bandwidth: f64) -> Vec<f64> {
    let samples: Vec<f64> = samples.iter().copied().filter(|v| v.is_finite()).collect();
    let n = samples.len();
    let Some((lo, hi)) = finite_range(&samples) else {
        return vec![0.0; grid.len()];
    };
    let mean = samples.iter().sum::<f64>() / n as f64;
    let var = samples.iter().map(|s| (s - mean).powi(2)).sum::<f64>() / (n.max(2) - 1) as f64;
    let std = var.sqrt();
    let bw = if bandwidth > 0.0 {
        bandwidth
    } else {
        let b = (n as f64).powf(-0.2) * std;
        if b > 0.0 { b } else { 1.0 }
    };
    let norm = 1.0 / (n as f64 * bw * (2.0 * std::f64::consts::PI).sqrt());
    let kernel = |z: f64| (-0.5 * z * z).exp();
    let step = bw / KDE_FINE;
    let bins = (hi - lo) / step;
    if n < KDE_MANY || bins > 1e6 {
        let threads = parallel::threads_for(n * grid.len(), 1 << 18);
        let at = |(): &mut (), &g: &f64| samples.iter().map(|&x| kernel((g - x) / bw)).sum::<f64>();
        let sums = parallel::map(grid.iter(), threads, || (), at);
        return sums.into_iter().map(|s| s * norm).collect();
    }
    let mut weights = vec![0.0; bins as usize + 2];
    for &x in &samples {
        let at = (x - lo) / step;
        let (i, part) = (at as usize, at.fract());
        weights[i] += 1.0 - part;
        weights[i + 1] += part;
    }
    let density = |&g: &f64| {
        let center = (g - lo) / step;
        let reach = 9.0 * KDE_FINE; // beyond this the kernel is below 1e-17
        let end = weights.len() as f64;
        let from = (center - reach).clamp(0.0, end) as usize;
        let to = (center + reach + 1.0).clamp(0.0, end) as usize;
        let near = weights[from..to].iter().zip(from..);
        near.map(|(w, i)| w * kernel((i as f64 - center) / KDE_FINE))
            .sum::<f64>()
            * norm
    };
    grid.iter().map(density).collect()
}

/// What a box plot shows of a sample.
#[derive(Debug, Clone, PartialEq)]
pub struct BoxStats {
    pub q1: f64,
    pub median: f64,
    pub q3: f64,
    /// The furthest points within `whis` interquartile ranges of the box, which
    /// are never inside it.
    pub whiskers: (f64, f64),
    /// The points beyond them, in order.
    pub fliers: Vec<f64>,
}

/// The value a fraction `q` of the way through `sorted`, which must not be empty, as
/// `numpy.quantile` has it.
fn quantile(sorted: &[f64], q: f64) -> f64 {
    let last = sorted.len() - 1;
    let at = q * last as f64;
    let i = at as usize;
    sorted[i] + (sorted[(i + 1).min(last)] - sorted[i]) * at.fract()
}

/// The [`BoxStats`] of the finite `values`, with the quartiles of
/// `numpy.quantile`; `None` if there are none.
pub fn box_stats(values: &[f64], whis: f64) -> Option<BoxStats> {
    let mut s: Vec<f64> = values.iter().copied().filter(|v| v.is_finite()).collect();
    s.sort_unstable_by(f64::total_cmp);
    if s.is_empty() {
        return None;
    }
    let (q1, median, q3) = (quantile(&s, 0.25), quantile(&s, 0.5), quantile(&s, 0.75));
    let reach = whis * (q3 - q1);
    let from = s.partition_point(|&v| v < q1 - reach);
    let to = s.partition_point(|&v| v <= q3 + reach).max(from);
    let ends = s[from..to].first().zip(s[from..to].last());
    let whiskers = ends.map_or((q1, q3), |(lo, hi)| (lo.min(q1), hi.max(q3)));
    let fliers = [&s[..from], &s[to..]].concat();
    Some(BoxStats {
        q1,
        median,
        q3,
        whiskers,
        fliers,
    })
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
    let [x, y] = ranges([xs, ys], |v| *v, [Scale::Linear.domain(); 2]).unwrap_or([(0.0, 1.0); 2]);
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
    fn ranges_take_whole_rows_inside_the_domains() {
        let xs: Vec<f64> = (0..19).map(f64::from).collect();
        let mut ys: Vec<f64> = xs.iter().map(|x| 100.0 - x).collect();
        (ys[0], ys[1], ys[18]) = (f64::NAN, f64::INFINITY, -1.0);
        let (any, positive) = (Scale::Linear.domain(), Scale::Log.domain());
        let of = |domain| ranges([&xs[..], &ys[..]], |v| *v, domain);
        assert_eq!(of([any, any]), Some([(2.0, 18.0), (-1.0, 98.0)]));
        assert_eq!(of([any, positive]), Some([(2.0, 17.0), (83.0, 98.0)]));
        assert_eq!(of([any, Scale::Logit.domain()]), None);
        assert_eq!(finite_range(&ys[..3]), Some((98.0, 98.0)));
        assert_eq!(finite_range(&[]), None);
    }

    /// Whether counted or summed one by one, a density is the same to the eye.
    #[test]
    fn densities_of_many_samples_match_the_sum() {
        let samples: Vec<f64> = (0..KDE_MANY)
            .map(|i| ((i * 7919 % 10_007) as f64 / 10_007.0).powi(3) * 5.0)
            .collect();
        let grid: Vec<f64> = (-20..=120).map(|i| f64::from(i) * 0.05).collect();
        let counted = gaussian_kde(&samples, &grid, 0.1);
        let each = |g: &f64| {
            let k = samples
                .iter()
                .map(|x| (-0.5 * ((g - x) / 0.1).powi(2)).exp());
            k.sum::<f64>() / (samples.len() as f64 * 0.1 * (2.0 * std::f64::consts::PI).sqrt())
        };
        let peak = counted.iter().copied().fold(0.0, f64::max);
        for (g, got) in grid.iter().zip(&counted) {
            assert!(
                (got - each(g)).abs() < 3e-5 * peak,
                "at {g}: {got}, not {}",
                each(g)
            );
        }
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
        let (edges, counts) = histogram(&values, &Bins::Even(60), None, false, None).unwrap();
        for (i, count) in counts.iter().enumerate() {
            let inside = |v: &&f64| edges[i] <= **v && (**v < edges[i + 1] || i == 59);
            assert_eq!(*count, values.iter().filter(inside).count() as f64);
        }
        assert_eq!(counts.iter().sum::<f64>(), 61.0);
    }

    #[test]
    fn oversized_requests_are_refused() {
        assert!(histogram(&[1.0], &Bins::Even(1 << 40), None, false, None).is_err());
        assert!(hexbin(&[1.0], &[1.0], 1 << 30, 1.0).is_err());
        assert!(hexbin(&[1.0], &[1.0], 0, 1.0).is_err());
    }
}
