//! Per-axis image resampling.
//!
//! An image drawn into a rect is magnified along one axis and often reduced
//! along the other, and the two want different filters: reducing must average
//! (or rows are dropped and moire appears), magnifying must not (or bands smear).
//! No backend offers per-axis filtering, so images are resampled here, onto the
//! grid they will occupy, with a separable box filter: an area average when
//! reducing, and a copy with one antialiased pixel at block edges when
//! magnifying. The backend's own filter then has a near 1:1 copy to do.
//! This is also what puts samples that are not evenly spaced (see [`Cells`])
//! where they belong.
//!
//! [`ImageData::raster_grid`] picks the grid for raster output and
//! [`ImageData::vector_grid`] for PDF/SVG, where the viewer's filter smooths
//! and so magnified axes are resampled too.

use crate::kernels::color_index;
use crate::parallel;
use crate::scene::{Cells, ColorField, ImageData, Samples};

/// Default resolution, in pixels per inch, of images embedded in PDF and SVG.
/// Matches the default PNG dpi; `Figure.save(dpi=...)` overrides it.
pub const VECTOR_IMAGE_PPI: f64 = 200.0;

/// Largest grid [`vector_grid`] returns (about 20 x 20 inches at 200 ppi); a
/// larger target is scaled down, keeping the aspect ratio.
const MAX_GRID_PIXELS: f64 = 16.0e6;

/// Round a target to whole pixels, capping the total; `None` if it is empty.
fn whole(w: f64, h: f64) -> Option<(u32, u32)> {
    if !(w.is_finite() && h.is_finite() && w > 0.0 && h > 0.0) {
        return None;
    }
    let (mut w, mut h) = (w.round().max(1.0), h.round().max(1.0));
    let pixels = w * h;
    if pixels > MAX_GRID_PIXELS {
        let k = (MAX_GRID_PIXELS / pixels).sqrt();
        w = (w * k).round().max(1.0);
        h = (h * k).round().max(1.0);
    }
    Some((w as u32, h as u32))
}

/// Magnification beyond which raster output skips resampling: nearest-neighbor
/// is then within a few percent of exact and much cheaper.
const RASTER_MAGNIFY_LIMIT: f64 = 8.0;

/// How many samples one axis should carry in a raster backend.
fn raster_axis(src: u32, dst_px: f64) -> f64 {
    if f64::from(src) >= dst_px {
        // Reducing. Never skipped: this is what stops rows being dropped.
        return dst_px;
    }
    if dst_px / f64::from(src) > RASTER_MAGNIFY_LIMIT {
        return f64::from(src);
    }
    dst_px
}

/// How many samples one axis should carry in a vector backend, for a source of
/// `src` samples drawn across `grid` pixels, `per_pt` to a point.
fn vector_axis(src: u32, grid: f64, per_pt: f64) -> f64 {
    if f64::from(src) > grid {
        // Reducing. Always worth it: it is what stops the viewer decimating,
        // and it makes the embedded image smaller rather than larger.
        return grid;
    }
    // Magnifying costs bytes, so stop once the source has a sample per point:
    // the viewer's smear is then thinner than any line on the page.
    if src <= 1 || f64::from(src) >= grid / per_pt {
        return f64::from(src);
    }
    grid
}

impl ImageData {
    /// The grid to resample onto when the image is drawn `dst_w` x `dst_h`
    /// device pixels across, or `None` to copy its samples as they are.
    pub fn raster_grid(&self, dst_w: f64, dst_h: f64) -> Option<(u32, u32)> {
        self.grid(dst_w, dst_h, raster_axis)
    }

    /// The pixel grid a **vector** backend should embed for an image drawn
    /// across `dst_w` x `dst_h` **points**, or `None` to embed the source
    /// unchanged.
    ///
    /// Each axis decides for itself, so the tall case this module exists for -
    /// hundreds of rows reduced onto a short page span, four columns stretched
    /// across a wide one - reduces one axis and magnifies the other in one pass.
    pub fn vector_grid(&self, dst_w: f64, dst_h: f64, ppi: f64) -> Option<(u32, u32)> {
        let ppi = if ppi.is_finite() && ppi > 0.0 {
            ppi
        } else {
            VECTOR_IMAGE_PPI
        };
        let k = ppi / 72.0;
        self.grid(dst_w * k, dst_h * k, |src, px| vector_axis(src, px, k))
    }

    fn grid(&self, w: f64, h: f64, axis: impl Fn(u32, f64) -> f64) -> Option<(u32, u32)> {
        if self.width == 0 || self.height == 0 {
            return None;
        }
        match self.cells {
            Cells::Even => whole(axis(self.width, w), axis(self.height, h))
                .filter(|&grid| grid != (self.width, self.height)),
            _ => whole(w, h),
        }
    }

    /// The RGBA bytes of this image, resampled onto `grid` if one is given, and
    /// their width and height.
    ///
    /// A colormapped image resamples its **data** and then applies the colormap,
    /// so every output pixel is a color on the colormap; averaging colors would
    /// invent some that are not on the colorbar. Anything else resamples its pixels.
    pub fn pixels(&self, grid: Option<(u32, u32)>) -> (Vec<u8>, u32, u32) {
        let Some((w, h)) = grid else {
            let rgba = match &self.samples {
                Samples::Pixels(rgba) => rgba.to_vec(),
                Samples::Field(ColorField { t, lut }) => {
                    let color = |t: &f32| (!t.is_nan()).then(|| table_entry(lut, *t));
                    t.iter().flat_map(|t| color(t).unwrap_or([0; 4])).collect()
                }
            };
            return (rgba, self.width, self.height);
        };
        let taps = |src: u32, dst: u32, edges: Option<&Vec<f64>>| {
            let edges: Vec<f64> = match edges {
                Some(edges) => edges.iter().map(|e| e * f64::from(dst)).collect(),
                None => even_edges(src, dst),
            };
            Taps::new(&edges, dst, self.nearest)
        };
        let (ex, ey) = match &self.cells {
            Cells::Grid { xs, ys } => (Some(&**xs), Some(&**ys)),
            _ => (None, None),
        };
        let rgba = match (&self.samples, &self.cells) {
            (Samples::Field(field), Cells::Quads { xs, ys }) => {
                let fine = if self.nearest { 1 } else { supersampling(w, h) };
                let size = (self.width as usize, self.height as usize);
                let t = paint_quads(&field.t, size, xs, ys, (w * fine, h * fine));
                resample_field(
                    &t,
                    &taps(w * fine, w, None),
                    &taps(h * fine, h, None),
                    &field.lut,
                )
            }
            (Samples::Field(field), _) => resample_field(
                &field.t,
                &taps(self.width, w, ex),
                &taps(self.height, h, ey),
                &field.lut,
            ),
            (Samples::Pixels(rgba), _) => {
                resample_rgba(rgba, &taps(self.width, w, ex), &taps(self.height, h, ey))
            }
        };
        (rgba, w, h)
    }
}

/// The RGBA entry of a 256-entry table at a position in `0..=1`.
fn table_entry(lut: &[u8], t: f32) -> [u8; 4] {
    let k = color_index(t) * 4;
    [lut[k], lut[k + 1], lut[k + 2], lut[k + 3]]
}

/// The edges of `src` equal cells across `dst` pixels.
fn even_edges(src: u32, dst: u32) -> Vec<f64> {
    let s = f64::from(dst) / f64::from(src);
    (0..=src).map(|i| f64::from(i) * s).collect()
}

/// The source samples feeding each destination sample along one axis, with
/// their weights.
struct Taps {
    src: usize,
    /// `taps[offsets[j]..offsets[j + 1]]` feeds destination sample `j`.
    offsets: Vec<u32>,
    /// `(source index, weight)`, the weights for one destination summing to 1.
    taps: Vec<(u32, f32)>,
}

impl Taps {
    /// Box-filter weights mapping cells between `edges` (increasing, in
    /// destination pixels) onto `dst` pixels: each cell counts by how much of
    /// the pixel it covers. With `nearest`, the cell at the pixel's center
    /// counts alone.
    fn new(edges: &[f64], dst: u32, nearest: bool) -> Self {
        let src = edges.len() - 1;
        let mut offsets = Vec::with_capacity(dst as usize + 1);
        let mut taps: Vec<(u32, f32)> = Vec::with_capacity(src + 2 * dst as usize);
        offsets.push(0);
        let mut first = 0;
        for j in 0..dst {
            let (lo, hi) = (f64::from(j), f64::from(j) + 1.0);
            let from = if nearest { lo + 0.5 } else { lo };
            while first + 1 < src && edges[first + 1] <= from {
                first += 1;
            }
            let start = taps.len();
            let mut total = 0.0;
            if !nearest {
                for i in (first..src).take_while(|&i| edges[i] < hi) {
                    let overlap = hi.min(edges[i + 1]) - lo.max(edges[i]);
                    // Slivers are rounding noise in the edges.
                    if overlap > 1e-6 {
                        taps.push((i as u32, overlap as f32));
                        total += overlap;
                    }
                }
            }
            if total > 0.0 {
                let inv = (1.0 / total) as f32;
                for tap in &mut taps[start..] {
                    tap.1 *= inv;
                }
            } else {
                taps.push((first as u32, 1.0));
            }
            offsets.push(taps.len() as u32);
        }
        Self { src, offsets, taps }
    }

    /// The number of destination samples.
    fn dst(&self) -> usize {
        self.offsets.len() - 1
    }

    fn of(&self, j: usize) -> &[(u32, f32)] {
        &self.taps[self.offsets[j] as usize..self.offsets[j + 1] as usize]
    }
}

/// How many samples per output pixel and axis to paint curved cells at, before
/// averaging them: enough for smooth edges, fewer on a grid so large that the
/// edges are smooth anyway.
fn supersampling(w: u32, h: u32) -> u32 {
    let pixels = f64::from(w) * f64::from(h);
    let fits = |s: &u32| pixels * f64::from(s * s) <= MAX_GRID_PIXELS;
    [4, 2].into_iter().find(fits).unwrap_or(1)
}

/// The values `t` of a `w x h` mesh of quadrilaterals, sampled at the centers
/// of a `dw x dh` grid; NaN where there is no cell. Cells that share an edge
/// share its rounding too, so no sample falls between them or into both.
fn paint_quads(
    t: &[f32],
    (w, h): (usize, usize),
    xs: &[f64],
    ys: &[f64],
    (dw, dh): (u32, u32),
) -> Vec<f32> {
    let (sx, sy) = (f64::from(dw), f64::from(dh));
    let mut out = vec![f32::NAN; dw as usize * dh as usize];
    // The first sample whose center lies at or past `v`.
    let sample = |v: f64, n: f64| (v - 0.5).ceil().clamp(0.0, n) as usize;
    for (cell, &value) in t.iter().enumerate().take(w * h) {
        if value.is_nan() {
            continue;
        }
        let a = cell + cell / w;
        let quad = [a, a + 1, a + w + 2, a + w + 1].map(|i| (xs[i] * sx, ys[i] * sy));
        if quad.iter().any(|p| !(p.0.is_finite() && p.1.is_finite())) {
            continue;
        }
        let top = quad.iter().map(|p| p.1).fold(f64::INFINITY, f64::min);
        let bottom = quad.iter().map(|p| p.1).fold(f64::NEG_INFINITY, f64::max);
        for row in sample(top, sy)..sample(bottom, sy) {
            let y = row as f64 + 0.5;
            let mut cuts = [f64::INFINITY; 4];
            for s in 0..4 {
                let (mut p, mut q) = (quad[s], quad[(s + 1) % 4]);
                if p.1 > q.1 {
                    (p, q) = (q, p);
                }
                if p.1 <= y && y < q.1 {
                    cuts[s] = p.0 + (y - p.1) / (q.1 - p.1) * (q.0 - p.0);
                }
            }
            cuts.sort_unstable_by(f64::total_cmp);
            for span in cuts.as_chunks::<2>().0.iter().filter(|c| c[1].is_finite()) {
                let line = row * dw as usize;
                out[line + sample(span[0], sx)..line + sample(span[1], sx)].fill(value);
            }
        }
    }
    out
}

/// Read pixel `i` as premultiplied RGBA, with alpha kept on a 0..255 scale.
///
/// Averaging has to happen in premultiplied space: a colormapped image makes
/// its non-finite samples fully transparent *black*, and blending that
/// straight would drag the neighboring colors toward black instead of just
/// lowering their coverage.
fn premultiplied(src: &[u8], i: usize) -> [f32; 4] {
    let p = &src[i * 4..i * 4 + 4];
    let a = f32::from(p[3]);
    let k = a * (1.0 / 255.0);
    [
        f32::from(p[0]) * k,
        f32::from(p[1]) * k,
        f32::from(p[2]) * k,
        a,
    ]
}

/// Undo [`premultiplied`], writing the straight RGBA8 that images carry.
///
/// The *last* pass writes through this rather than filling another `f32`
/// plane for a whole separate conversion sweep: at 16 bytes a pixel that plane
/// is the largest allocation in the resample (288 MB for a small image blown
/// up onto a poster-sized canvas), and it exists only to be read once.
fn store_straight(o: &mut [u8], p: [f32; 4]) {
    let a = p[3];
    if a <= 0.0 {
        return; // fully transparent stays RGBA = 0
    }
    let inv = 255.0 / a;
    o[0] = (p[0] * inv + 0.5).clamp(0.0, 255.0) as u8;
    o[1] = (p[1] * inv + 0.5).clamp(0.0, 255.0) as u8;
    o[2] = (p[2] * inv + 0.5).clamp(0.0, 255.0) as u8;
    o[3] = (a + 0.5).clamp(0.0, 255.0) as u8;
}

/// Each sample of `out` as the weighted sum of those that `taps` names in a row.
fn along<const N: usize>(out: &mut [[f32; N]], taps: &Taps, sample: impl Fn(usize) -> [f32; N]) {
    for (x, acc) in out.iter_mut().enumerate() {
        *acc = [0.0; N];
        for &(i, weight) in taps.of(x) {
            for (a, v) in acc.iter_mut().zip(sample(i as usize)) {
                *a += v * weight;
            }
        }
    }
}

/// `out` as the weighted sum of whole rows. `sample(i, x)` reads column `x` of row `i`.
fn across<const N: usize>(
    out: &mut [[f32; N]],
    rows: &[(u32, f32)],
    sample: impl Fn(usize, usize) -> [f32; N],
) {
    out.fill([0.0; N]);
    for &(i, weight) in rows {
        for (x, acc) in out.iter_mut().enumerate() {
            for (a, v) in acc.iter_mut().zip(sample(i as usize, x)) {
                *a += v * weight;
            }
        }
    }
}

/// Resample a grid of `N`-channel samples along both axes into RGBA bytes. Reads
/// through `get` and writes through `put`, so that neither end needs a plane of
/// its own.
fn resample<const N: usize>(
    tx: &Taps,
    ty: &Taps,
    get: impl Fn(usize) -> [f32; N] + Sync,
    put: impl Fn(&mut [u8], [f32; N]) + Sync,
) -> Vec<u8> {
    let (sw, sh, dw, dh) = (tx.src, ty.src, tx.dst(), ty.dst());
    let mut out = vec![0u8; dw * dh * 4];
    let empty = || vec![[0.0f32; N]; dw];
    let store = |line: &[[f32; N]], row: &mut [u8]| {
        for (pixel, value) in row.as_chunks_mut::<4>().0.iter_mut().zip(line) {
            put(pixel, *value);
        }
    };
    let threads = |work: usize| parallel::threads_for(work, 1 << 18);
    // Run whichever pass shrinks the buffer first, so the plane between them
    // is the smaller of the two it could be.
    let across_first = dw * sh > sw * dh;
    let columns = if across_first { sw } else { dw };
    let mut mid = vec![[0.0f32; N]; columns * if across_first { dh } else { sh }];
    let rows = mid.chunks_exact_mut(columns).enumerate();
    parallel::map(
        rows,
        threads(sw * sh),
        || (),
        |(), (y, row)| {
            if across_first {
                across(row, ty.of(y), |i, x| get(i * sw + x));
            } else {
                along(row, tx, |i| get(y * sw + i));
            }
        },
    );
    let rows = out.chunks_exact_mut(dw * 4).enumerate();
    parallel::map(rows, threads(mid.len()), empty, |line, (y, row)| {
        if across_first {
            along(line, tx, |i| mid[y * sw + i]);
        } else {
            across(line, ty.of(y), |i, x| mid[i * dw + x]);
        }
        store(line, row);
    });
    out
}

/// Resample straight RGBA8 pixels.
fn resample_rgba(src: &[u8], tx: &Taps, ty: &Taps) -> Vec<u8> {
    resample(tx, ty, |i| premultiplied(src, i), store_straight)
}

/// Resample a field of colormap positions, then look the colors up. NaN samples
/// are masked and lower the coverage.
fn resample_field(t: &[f32], tx: &Taps, ty: &Taps, lut: &[u8]) -> Vec<u8> {
    resample(
        tx,
        ty,
        // Position weighted by coverage, and the coverage.
        |i| if t[i].is_nan() { [0.0; 2] } else { [t[i], 1.0] },
        |pixel, [sum, coverage]| {
            if coverage > 0.0 {
                pixel.copy_from_slice(&table_entry(lut, (sum / coverage).min(1.0)));
                pixel[3] = (f32::from(pixel[3]) * coverage + 0.5) as u8;
            }
        },
    )
}

/// The device lengths of `rect`'s own x and y edges under `transform`.
///
/// Not the transformed bounding box: under a 90-degree rotation a bbox's width
/// is the rect's *height*, which would hand each axis the other one's target
/// and resample both the wrong way. These stay paired with the image's axes.
pub fn device_extent(rect: kurbo::Rect, transform: kurbo::Affine) -> (f64, f64) {
    let [a, b, c, d, _, _] = transform.as_coeffs();
    let (w, h) = (rect.width(), rect.height());
    ((a * w).hypot(b * w), (c * h).hypot(d * h))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Build a `w` x `h` opaque image from a per-pixel gray value.
    fn gray(w: u32, h: u32, f: impl Fn(u32, u32) -> u8) -> Vec<u8> {
        let mut v = Vec::with_capacity((w * h * 4) as usize);
        for y in 0..h {
            for x in 0..w {
                let g = f(x, y);
                v.extend_from_slice(&[g, g, g, 255]);
            }
        }
        v
    }

    fn red(px: &[u8], w: u32, x: u32, y: u32) -> u8 {
        px[((y * w + x) * 4) as usize]
    }

    /// `src` on a `dw` x `dh` grid.
    fn resample_rgba(src: &[u8], sw: u32, sh: u32, dw: u32, dh: u32) -> Vec<u8> {
        let image = ImageData::from_rgba8(src.to_vec(), sw, sh);
        image.pixels(Some((dw, dh))).0
    }

    fn mapped(t: &[f32], w: u32, h: u32) -> ImageData {
        ImageData::from_field(t.to_vec(), two_tone_lut(), w, h)
    }

    /// An image whose samples do not matter, only their number.
    fn blank(w: u32, h: u32) -> ImageData {
        ImageData {
            width: w,
            height: h,
            ..ImageData::from_rgba8(Vec::new(), 0, 0)
        }
    }

    fn target_grid(w: u32, h: u32, dw: f64, dh: f64) -> Option<(u32, u32)> {
        blank(w, h).raster_grid(dw, dh)
    }

    fn vector_grid(w: u32, h: u32, dw: f64, dh: f64, ppi: f64) -> Option<(u32, u32)> {
        blank(w, h).vector_grid(dw, dh, ppi)
    }

    #[test]
    fn box_weights_sum_to_one() {
        for (src, dst) in [(1, 1), (4, 300), (1000, 215), (7, 7), (3, 1000), (999, 1)] {
            let taps = Taps::new(&even_edges(src, dst), dst, false);
            for j in 0..dst as usize {
                let total: f32 = taps.of(j).iter().map(|t| t.1).sum();
                assert!(
                    (total - 1.0).abs() < 1e-5,
                    "src {src} dst {dst} sample {j} weights sum to {total}"
                );
                assert!(taps.of(j).iter().all(|t| t.0 < src));
            }
        }
    }

    /// The defect this module exists for: reducing an axis must average, not
    /// drop. 1000 alternating rows onto 215 must come out uniformly mid-gray.
    #[test]
    fn reducing_an_axis_averages_instead_of_dropping() {
        let src = gray(4, 1000, |_, y| if y % 2 == 0 { 0 } else { 255 });
        let out = resample_rgba(&src, 4, 1000, 4, 215);
        // Skip the outermost rows: they cover a fractional span of the source
        // and legitimately land off 50%.
        for y in 2..213 {
            for x in 0..4 {
                let v = red(&out, 4, x, y);
                assert!(
                    (100..=155).contains(&v),
                    "row {y} col {x} came out {v}, not an average of black and white"
                );
            }
        }
    }

    /// The other half: magnifying an axis must stay sharp. Four alternating
    /// columns across 280 pixels must stay four flat blocks, with at most one
    /// pixel of antialiasing at each boundary.
    #[test]
    fn magnifying_an_axis_stays_sharp() {
        let src = gray(4, 8, |x, _| if x % 2 == 0 { 0 } else { 255 });
        let out = resample_rgba(&src, 4, 8, 280, 8);
        let row: Vec<u8> = (0..280).map(|x| red(&out, 280, x, 3)).collect();
        let blurred = row.iter().filter(|&&v| (8..247).contains(&v)).count();
        assert!(
            blurred <= 3,
            "{blurred} intermediate pixels across 3 boundaries: the columns smeared"
        );
        // Block interiors are flat and exact.
        for (x, want) in [(10u32, 0u8), (80, 255), (150, 0), (250, 255)] {
            assert_eq!(red(&out, 280, x, 3), want, "block interior at x={x}");
        }
    }

    /// A box filter places block boundaries at their exact fractional position:
    /// three columns over 100 pixels put pixel 33 two thirds of the way to the next
    /// color and pixel 34 flat.
    #[test]
    fn magnified_block_edges_land_at_their_exact_position() {
        let src = gray(3, 4, |x, _| if x == 1 { 255 } else { 0 });
        let out = resample_rgba(&src, 3, 4, 100, 4);
        let row: Vec<u8> = (0..100).map(|x| red(&out, 100, x, 1)).collect();
        let two_thirds = (255.0_f64 * 2.0 / 3.0).round() as u8;
        assert_eq!(row[33], two_thirds, "left edge is not at 33.33");
        assert_eq!(row[66], two_thirds, "right edge is not at 66.67");
        assert!(row[..33].iter().all(|&v| v == 0), "left block is not flat");
        assert!(
            row[34..66].iter().all(|&v| v == 255),
            "middle block is not flat"
        );
        assert!(row[67..].iter().all(|&v| v == 0), "right block is not flat");
    }

    /// A box filter conserves the total: reducing must move the average onto
    /// the output, which is exactly what dropping rows fails to do.
    #[test]
    fn reducing_conserves_the_average() {
        let src = gray(1, 1000, |_, y| ((y * 37) % 256) as u8);
        let want: f64 = (0..1000)
            .map(|y| f64::from((y * 37 % 256) as u8))
            .sum::<f64>()
            / 1000.0;
        let out = resample_rgba(&src, 1, 1000, 1, 215);
        let got: f64 = (0..215).map(|y| f64::from(red(&out, 1, 0, y))).sum::<f64>() / 215.0;
        assert!(
            (got - want).abs() < 1.0,
            "mean drifted from {want:.2} to {got:.2}"
        );
    }

    #[test]
    fn a_transparent_neighbor_does_not_darken_its_neighbors() {
        // Left half opaque red, right half fully transparent black - what a
        // colormapped image looks like next to a NaN sample.
        let mut src = Vec::new();
        for _ in 0..8 {
            src.extend_from_slice(&[255, 0, 0, 255]);
            src.extend_from_slice(&[0, 0, 0, 0]);
        }
        let out = resample_rgba(&src, 2, 8, 1, 8);
        for y in 0..8 {
            let p = &out[(y * 4) as usize..(y * 4 + 4) as usize];
            assert_eq!(p[0], 255, "row {y} red channel was dragged toward black");
            assert_eq!(
                p[3], 128,
                "row {y} should be half covered, got alpha {}",
                p[3]
            );
        }
    }

    #[test]
    fn resampling_to_the_same_grid_is_a_no_op() {
        let src = gray(5, 7, |x, y| (x * 31 + y * 7) as u8);
        assert_eq!(resample_rgba(&src, 5, 7, 5, 7), src);
    }

    #[test]
    fn target_grid_skips_a_matching_source() {
        assert_eq!(target_grid(300, 200, 300.4, 199.6), None);
        assert_eq!(target_grid(4, 1000, 0.0, 215.0), None);
        assert_eq!(target_grid(4, 1000, f64::NAN, 215.0), None);
    }

    /// A reduced axis is always resampled - that is the aliasing fix. A
    /// magnified one only while the gain is small enough that nearest's
    /// half-pixel rounding would show; past that nearest is already sharp and
    /// resampling a small image onto a poster is pure cost.
    #[test]
    fn target_grid_reduces_always_but_magnifies_only_when_it_shows() {
        // 1000 rows down onto 215 px: reduced, so resampled.
        assert_eq!(target_grid(1000, 1000, 1000.0, 215.0), Some((1000, 215)));
        // 100 rows up onto 215 px (2.15x): the runs-of-1-2-3 case, resampled.
        assert_eq!(target_grid(100, 100, 100.0, 215.0), Some((100, 215)));
        // 200 rows up onto 3670 px (18x): nearest is already sharp, skipped.
        assert_eq!(target_grid(200, 200, 200.0, 3670.0), None);
        // Mixed: reduce one axis, leave the hugely magnified one to nearest.
        assert_eq!(target_grid(4, 1000, 592.0, 481.0), Some((4, 481)));
    }

    /// The requested dpi drives the embedded resolution, so a 600-dpi save
    /// really does put 600-dpi pixels in the PDF rather than the 200-dpi
    /// default the constant names.
    #[test]
    fn a_higher_ppi_asks_for_a_denser_grid() {
        let at200 = vector_grid(4000, 4000, 200.0, 200.0, 200.0).unwrap();
        let at600 = vector_grid(4000, 4000, 200.0, 200.0, 600.0).unwrap();
        assert_eq!(at200.0, (200.0f64 * 200.0 / 72.0).round() as u32);
        assert_eq!(at600.0, (200.0f64 * 600.0 / 72.0).round() as u32);
        assert!(at600.0 > at200.0 * 2);
        // A nonsense ppi falls back to the default rather than producing a
        // zero-pixel or absurd grid.
        for bad in [0.0, -10.0, f64::NAN] {
            assert_eq!(vector_grid(4000, 4000, 200.0, 200.0, bad), Some(at200));
        }
    }

    #[test]
    fn a_huge_vector_grid_is_capped() {
        let (w, h) = vector_grid(10, 10, 20_000.0, 20_000.0, VECTOR_IMAGE_PPI).unwrap();
        assert!(f64::from(w) * f64::from(h) <= MAX_GRID_PIXELS);
        assert_eq!(w, h, "the cap must keep the aspect ratio");
    }

    /// The tall case, in a vector backend: 4 columns across 213 pt magnify to
    /// the 200 ppi grid so they stay sharp, while 1000 rows down 173 pt reduce
    /// onto it so they stop aliasing - opposite directions, one pass.
    #[test]
    fn vector_grid_magnifies_a_coarse_axis_and_reduces_a_dense_one() {
        let (w, h) = vector_grid(4, 1000, 213.0, 173.0, VECTOR_IMAGE_PPI).unwrap();
        assert_eq!(w, (213.0 * VECTOR_IMAGE_PPI / 72.0).round() as u32);
        assert_eq!(h, (173.0 * VECTOR_IMAGE_PPI / 72.0).round() as u32);
        assert!(w > 4 && h < 1000);
    }

    /// Magnifying costs file size, so an axis already carrying a sample per
    /// point is left alone: the viewer's own smear is under a point there, and
    /// paying 3x the bytes to shorten it is not a trade worth making.
    #[test]
    fn vector_grid_leaves_a_dense_enough_axis_alone() {
        assert_eq!(vector_grid(500, 500, 400.0, 300.0, VECTOR_IMAGE_PPI), None);
        // One sample has no neighbor to blend with, so it cannot smear.
        assert_eq!(vector_grid(1, 256, 10.0, 250.0, VECTOR_IMAGE_PPI), None);
        // ...but a coarse axis still gets magnified.
        let (w, _) = vector_grid(40, 256, 400.0, 250.0, VECTOR_IMAGE_PPI).unwrap();
        assert!(w > 40);
    }

    /// A viridis-like table: two far-apart entries whose RGB midpoint is not
    /// itself in the table.
    fn two_tone_lut() -> Vec<u8> {
        let mut lut = vec![0u8; 256 * 4];
        for i in 0..256 {
            // A hard step at the middle, so an averaged *color* lands on a
            // gray that the table contains nowhere.
            let (r, g, b) = if i < 128 {
                (0u8, 0u8, 255u8)
            } else {
                (255, 255, 0)
            };
            lut[i * 4] = r;
            lut[i * 4 + 1] = g;
            lut[i * 4 + 2] = b;
            lut[i * 4 + 3] = 255;
        }
        lut
    }

    /// Reducing a colormapped image must produce colors the colormap actually
    /// assigns. Averaging the RGBA instead gives the mean of two table entries,
    /// which for a stepped map is a color that appears nowhere on the colorbar
    /// - so a reader matching a pixel against the bar gets no answer.
    #[test]
    fn reducing_a_field_stays_on_the_colormap() {
        // Two source samples straddling the step, reduced onto one pixel.
        let t = vec![0.0f32, 1.0];
        let out = mapped(&t, 2, 1).pixels(Some((1, 1))).0;
        assert_eq!(out.len(), 4);
        let px = (out[0], out[1], out[2]);
        // Mean t = 0.5 -> index 128 -> the upper entry, which is on the map.
        assert_eq!(
            px,
            (255, 255, 0),
            "resampled pixel {px:?} is not a table entry"
        );

        // What averaging the *colors* would have given, for contrast.
        let rgba = [0u8, 0, 255, 255, 255, 255, 0, 255];
        let naive = resample_rgba(&rgba, 2, 1, 1, 1);
        assert_eq!(
            (naive[0], naive[1], naive[2]),
            (128, 128, 128),
            "the color-space average is the gray this test exists to avoid"
        );
    }

    /// A masked sample lowers coverage instead of pulling its neighbors
    /// toward an arbitrary value.
    #[test]
    fn a_masked_field_sample_only_lowers_coverage() {
        let t = vec![1.0f32, f32::NAN];
        let out = mapped(&t, 2, 1).pixels(Some((1, 1))).0;
        assert_eq!((out[0], out[1], out[2]), (255, 255, 0), "value was dragged");
        assert!(
            (120..=134).contains(&out[3]),
            "half-masked pixel should be about half covered, got alpha {}",
            out[3]
        );

        // Fully masked stays clear.
        let all_nan = vec![f32::NAN; 2];
        let out = mapped(&all_nan, 2, 1).pixels(Some((1, 1))).0;
        assert_eq!(out[3], 0, "a fully masked pixel must stay transparent");
    }

    /// Which entry of the two-tone table each pixel shows; `None` where clear.
    fn tones(rgba: &[u8]) -> Vec<Option<bool>> {
        let px = rgba.as_chunks::<4>().0.iter();
        px.map(|p| (p[3] > 0).then_some(p[0] == 255)).collect()
    }

    /// Classes 0 and 1 in unequal shares of every output pixel: no averages, so
    /// a map whose middle is a third class never shows it.
    #[test]
    fn nearest_sampling_takes_one_sample_per_pixel() {
        let t: Vec<f32> = (0..70).map(|i| f32::from(u8::from(i % 7 < 3))).collect();
        let mut image = mapped(&t, 70, 1);
        image.nearest = true;
        for width in [9, 33, 70, 400] {
            let (out, ..) = image.pixels(Some((width, 1)));
            for (j, tone) in tones(&out).into_iter().enumerate() {
                let source = ((j as f64 + 0.5) * 70.0 / f64::from(width)) as usize;
                assert_eq!(tone, Some(t[source] == 1.0), "pixel {j} of {width}");
            }
        }
    }

    #[test]
    fn uneven_cells_land_between_their_edges() {
        let mut image = mapped(&[1.0, 0.0, 1.0], 3, 1);
        let edges = vec![0.0, 0.1, 0.65, 1.0];
        image.cells = Cells::Grid {
            xs: edges.into(),
            ys: vec![0.0, 1.0].into(),
        };
        // Even a grid of the image's own size has to move the samples.
        assert_eq!(image.raster_grid(3.0, 1.0), Some((3, 1)));
        let got = tones(&image.pixels(Some((20, 1))).0);
        let want = (0..20).map(|j| Some(!(2..13).contains(&j)));
        assert_eq!(got, want.collect::<Vec<_>>());
    }

    /// Two skewed quads sharing an edge, one of them sampled at every pixel
    /// either side of it.
    #[test]
    fn quads_meet_without_a_gap_or_an_overlap() {
        let mut image = mapped(&[0.0, 1.0], 2, 1);
        image.cells = Cells::Quads {
            xs: vec![0.0, 0.3, 1.0, 0.0, 0.7, 1.0].into(),
            ys: vec![0.0, 0.0, 0.0, 1.0, 1.0, 1.0].into(),
        };
        image.nearest = true;
        let got = tones(&image.pixels(Some((50, 40))).0);
        for (i, tone) in got.into_iter().enumerate() {
            let (x, y) = ((i % 50) as f64 + 0.5, (i / 50) as f64 + 0.5);
            assert_eq!(tone, Some(x / 50.0 >= 0.3 + 0.4 * y / 40.0), "pixel {i}");
        }
        // Averaged, every pixel is still fully covered.
        image.nearest = false;
        let (out, ..) = image.pixels(Some((50, 40)));
        assert!(out.as_chunks::<4>().0.iter().all(|p| p[3] == 255));
    }

    #[test]
    fn device_extent_keeps_axes_paired_under_rotation() {
        use kurbo::{Affine, Rect};
        let rect = Rect::new(0.0, 0.0, 200.0, 50.0);
        let (x, y) = device_extent(rect, Affine::scale(2.0));
        assert!((x - 400.0).abs() < 1e-9 && (y - 100.0).abs() < 1e-9);
        // Rotated a quarter turn, the x edge is 200 long *on screen* still.
        let (x, y) = device_extent(rect, Affine::rotate(std::f64::consts::FRAC_PI_2));
        assert!((x - 200.0).abs() < 1e-9 && (y - 50.0).abs() < 1e-9);
    }
}
