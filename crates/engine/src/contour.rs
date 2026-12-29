//! Contour lines and filled contour bands of a gridded field.
//!
//! Both come from one marching-squares tracer that walks the boundary of a
//! region `lo <= value < hi`. A contour line is that boundary without the parts
//! along the edge of the data, so a band's edge and the contour line of its
//! level agree to the last bit, at saddles, plateaus and holes included.

use crate::kernels::{Result, check_alloc};

/// A row-major `w x h` grid of values at the points `(xs, ys)`: one coordinate
/// per column and row, or one per value for a curvilinear grid. A cell with a
/// non-finite corner is a hole.
pub struct Field<'a> {
    values: &'a [f64],
    w: usize,
    h: usize,
    xs: &'a [f64],
    ys: &'a [f64],
    curvilinear: bool,
}

impl<'a> Field<'a> {
    pub fn new(
        values: &'a [f64],
        w: usize,
        h: usize,
        xs: &'a [f64],
        ys: &'a [f64],
    ) -> Result<Self> {
        let n = values.len();
        let curvilinear = xs.len() == n && ys.len() == n;
        if w < 2 || h < 2 || w.checked_mul(h) != Some(n) {
            return Err(format!(
                "contours need a grid of at least 2 x 2 values, got {n} for {h} x {w}"
            ));
        }
        if !curvilinear && (xs.len() != w || ys.len() != h) {
            return Err(format!(
                "contours of a {h} x {w} grid need x and y at its points, got {} and {}",
                xs.len(),
                ys.len()
            ));
        }
        Ok(Self {
            values,
            w,
            h,
            xs,
            ys,
            curvilinear,
        })
    }

    fn point(&self, i: usize) -> (f64, f64) {
        if self.curvilinear {
            (self.xs[i], self.ys[i])
        } else {
            (self.xs[i % self.w], self.ys[i / self.w])
        }
    }
}

/// A corner of a traced region.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Vertex {
    pub x: f64,
    pub y: f64,
    /// A grid point, which only the edge of the data passes through, rather
    /// than a level crossing.
    pub on_grid: bool,
}

const NONE: u32 = u32::MAX;
/// In `sides`: the cell has a missing corner.
const HOLE: u8 = 16;
/// Nodes per grid point: the point itself (twice, since two loops can touch
/// there), and the crossings of the lower and upper level on the grid edge to
/// its right and on the one below.
const NODES: u32 = 6;

/// Traces the boundaries of the regions between `levels`.
pub struct Tracer<'a> {
    field: &'a Field<'a>,
    levels: &'a [f64],
    /// How many levels lie at or below each value.
    rank: Vec<u32>,
    /// Per cell, a bit for each side (as walked around the cell) with no cell
    /// beyond it, or `HOLE`.
    sides: Vec<u8>,
    /// The node each boundary piece leads to, by the node it starts from.
    next: Vec<u32>,
    starts: Vec<u32>,
}

impl<'a> Tracer<'a> {
    /// `levels` must be in increasing order.
    pub fn new(field: &'a Field<'a>, levels: &'a [f64]) -> Result<Self> {
        if !levels.is_sorted_by(|a, b| a < b) {
            return Err("contour levels must be increasing numbers".into());
        }
        let (w, h, n) = (field.w, field.h, field.values.len());
        check_alloc(n as f64 * 40.0, "contouring", &format!("a {h} x {w} grid"))?;
        let rank: Vec<u32> = (0..n)
            .map(|i| {
                let (v, (x, y)) = (field.values[i], field.point(i));
                if v.is_finite() && x.is_finite() && y.is_finite() {
                    levels.partition_point(|&l| l <= v) as u32
                } else {
                    NONE
                }
            })
            .collect();
        let hole: Vec<bool> = (0..n)
            .map(|i| {
                i % w + 1 == w
                    || i + w >= n
                    || [i, i + 1, i + w, i + w + 1]
                        .iter()
                        .any(|&p| rank[p] == NONE)
            })
            .collect();
        let sides = (0..n)
            .map(|i| {
                if hole[i] {
                    return HOLE;
                }
                u8::from(i < w || hole[i - w])
                    | u8::from(hole[i + 1]) << 1
                    | u8::from(hole[i + w]) << 2
                    | u8::from(i % w == 0 || hole[i - 1]) << 3
            })
            .collect();
        Ok(Self {
            field,
            levels,
            rank,
            sides,
            next: vec![NONE; n * NODES as usize],
            starts: Vec::new(),
        })
    }

    /// Calls `emit` with every closed loop around the region
    /// `levels[lo] <= value < levels[hi]`, which has no upper bound if there is
    /// no level `hi`. The region is always on the same side of its loops, so
    /// loops around holes run the other way.
    pub fn trace(&mut self, lo: usize, hi: usize, mut emit: impl FnMut(&[Vertex])) {
        let w = self.field.w;
        for cell in 0..self.sides.len() {
            let sides = self.sides[cell];
            if sides == HOLE {
                continue;
            }
            // Around the cell: corner `s` to corner `s + 1` is side `s`.
            let corners = [cell, cell + 1, cell + w + 1, cell + w];
            let rank = corners.map(|p| self.rank[p] as usize);
            let state = rank.map(|k| u8::from(k > lo) + u8::from(k > hi));
            if state == [0; 4] || state == [2; 4] || (state == [1; 4] && sides == 0) {
                continue;
            }
            let point = corners.map(|p| p as u32 * NODES);
            let crossing = [point[0] + 2, point[1] + 4, point[3] + 2, point[0] + 4];
            for s in (0..4).filter(|s| sides & (1 << s) != 0) {
                let (t, from, to) = ((s + 1) % 4, state[s], state[(s + 1) % 4]);
                let node = |here: u8, corner: usize| match here {
                    1 => point[corner],
                    _ => crossing[s] + u32::from(here == 2),
                };
                if from == 1 || from != to {
                    self.link(node(from, s), node(to, t));
                }
            }
            for (level, upper) in [(lo, 0), (hi, 1)] {
                let inside = rank.map(|k| k > level);
                let leaves = |s: usize| inside[s] && !inside[(s + 1) % 4];
                let saddle = leaves(0) && leaves(2) || leaves(1) && leaves(3);
                // At a saddle the mean decides whether the two inside corners
                // belong together.
                let joined = saddle && {
                    let sum: f64 = corners.iter().map(|&p| self.field.values[p] / 4.0).sum();
                    sum >= self.levels[level]
                };
                for s in (0..4).filter(|&s| leaves(s)) {
                    let back = if joined {
                        (s + 1) % 4
                    } else {
                        let before = |k: &usize| !inside[(s + 4 - k) % 4];
                        (s + 4 - (1..4).find(before).unwrap_or(1)) % 4
                    };
                    let (a, b) = (crossing[s] + upper, crossing[back] + upper);
                    if upper == 0 {
                        self.link(a, b);
                    } else {
                        self.link(b, a);
                    }
                }
            }
        }
        self.walk(lo, hi, &mut emit);
    }

    fn link(&mut self, from: u32, to: u32) {
        let slot = if self.next[from as usize] == NONE {
            from
        } else {
            from + 1
        };
        self.next[slot as usize] = to;
        self.starts.push(slot);
    }

    /// Follow the links into loops. Every node is left as often as it is
    /// reached, so a walk can only end where it began.
    fn walk(&mut self, lo: usize, hi: usize, emit: &mut impl FnMut(&[Vertex])) {
        let mut points = Vec::new();
        for k in 0..self.starts.len() {
            let mut slot = self.starts[k];
            if self.next[slot as usize] == NONE {
                continue;
            }
            let first = slot - u32::from(slot % NODES == 1);
            let mut node = first;
            points.clear();
            loop {
                points.push(self.vertex(node, lo, hi));
                node = std::mem::replace(&mut self.next[slot as usize], NONE);
                if node == first {
                    break;
                }
                slot = node + u32::from(self.next[node as usize] == NONE);
            }
            emit(&points);
        }
        self.starts.clear();
    }

    fn vertex(&self, node: u32, lo: usize, hi: usize) -> Vertex {
        let (i, kind) = ((node / NODES) as usize, node % NODES);
        let (x, y) = self.field.point(i);
        if kind < 2 {
            return Vertex {
                x,
                y,
                on_grid: true,
            };
        }
        let j = if kind < 4 { i + 1 } else { i + self.field.w };
        let level = self.levels[if kind.is_multiple_of(2) { lo } else { hi }];
        // Halved, so that the difference of two huge values stays finite.
        let half = |v: f64| v / 2.0;
        let (a, b) = (half(self.field.values[i]), half(self.field.values[j]));
        let t = (half(level) - a) / (b - a);
        let (x1, y1) = self.field.point(j);
        Vertex {
            x: x + (x1 - x) * t,
            y: y + (y1 - y) * t,
            on_grid: false,
        }
    }
}

/// The contour lines of each level, in the field's coordinates: all of a
/// level's lines in one pair of columns, separated by NaN. Closed lines end on
/// their first point.
pub fn contour_lines(field: &Field, levels: &[f64]) -> Result<Vec<(Vec<f64>, Vec<f64>)>> {
    let mut tracer = Tracer::new(field, levels)?;
    let mut out = Vec::with_capacity(levels.len());
    for level in 0..levels.len() {
        let (mut xs, mut ys) = (Vec::new(), Vec::new());
        let mut push = |x: f64, y: f64| {
            xs.push(x);
            ys.push(y);
        };
        tracer.trace(level, levels.len(), |points| {
            let n = points.len();
            // A loop that runs along the edge of the data is cut there.
            let start = points.iter().position(|p| p.on_grid);
            let steps = if start.is_some() { n } else { n + 1 };
            let mut drawing = false;
            for k in 0..steps {
                let p = points[(start.unwrap_or(0) + k) % n];
                if !p.on_grid {
                    push(p.x, p.y);
                } else if drawing {
                    push(f64::NAN, f64::NAN);
                }
                drawing = !p.on_grid;
            }
            if drawing {
                push(f64::NAN, f64::NAN);
            }
        });
        xs.pop();
        ys.pop();
        out.push((xs, ys));
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A small xorshift generator: the tests need variety, not quality.
    struct Noise(u64);

    impl Noise {
        fn below(&mut self, n: u64) -> u64 {
            self.0 ^= self.0 << 13;
            self.0 ^= self.0 >> 7;
            self.0 ^= self.0 << 17;
            self.0 % n
        }
    }

    fn unit(n: usize) -> Vec<f64> {
        (0..n).map(|i| i as f64).collect()
    }

    /// How often the loops run around `(x, y)`, counting direction.
    fn winding(loops: &[Vec<Vertex>], x: f64, y: f64) -> i32 {
        let mut turns = 0;
        for ring in loops {
            for (i, a) in ring.iter().enumerate() {
                let b = ring[(i + 1) % ring.len()];
                if (a.y <= y) != (b.y <= y) && a.x + (y - a.y) / (b.y - a.y) * (b.x - a.x) > x {
                    turns += if b.y > a.y { 1 } else { -1 };
                }
            }
        }
        turns
    }

    /// On rough data full of holes, plateaus, saddles and values exactly on a
    /// level, a region holds just the points whose value is in it. The value is
    /// known without doubt along the grid edges.
    #[test]
    fn a_region_holds_the_values_between_its_levels() {
        let mut noise = Noise(0x9E37_79B9_7F4A_7C15);
        for round in 0..200 {
            let (w, h) = (2 + noise.below(7) as usize, 2 + noise.below(7) as usize);
            let values: Vec<f64> = (0..w * h)
                .map(|_| match noise.below(9) {
                    0 if round % 2 == 0 => f64::NAN,
                    k => k as f64 / 2.0,
                })
                .collect();
            let (xs, ys) = (unit(w), unit(h));
            let field = Field::new(&values, w, h, &xs, &ys).unwrap();
            let levels = [0.5, 1.25, 2.0, 3.5];
            let mut tracer = Tracer::new(&field, &levels).unwrap();
            for (lo, hi) in [(0, 4), (1, 4), (0, 3), (1, 2), (2, 3)] {
                let mut loops = Vec::new();
                tracer.trace(lo, hi, |ring| loops.push(ring.to_vec()));
                assert!(tracer.next.iter().all(|&n| n == NONE), "links left over");
                for i in 0..w * h {
                    let (r, c) = (i / w, i % w);
                    // Steps along the edges to the right and below, a hair to
                    // either side of the edge.
                    for (j, across) in [(i + 1, false), (i + w, true)] {
                        if (!across && c + 1 == w) || j >= w * h {
                            continue;
                        }
                        for side in [-1e-7, 1e-7] {
                            let row = if across {
                                r
                            } else {
                                r.wrapping_add_signed(-isize::from(side < 0.0))
                            };
                            let col = if across {
                                c.wrapping_add_signed(-isize::from(side < 0.0))
                            } else {
                                c
                            };
                            let whole = row < h - 1
                                && col < w - 1
                                && [0, 1, w, w + 1]
                                    .iter()
                                    .all(|k| values[row * w + col + k].is_finite());
                            for t in [0.13, 0.41, 0.77, 0.93] {
                                let v = values[i] + (values[j] - values[i]) * t;
                                if whole && levels.iter().any(|l| (l - v).abs() < 1e-3) {
                                    continue; // on the boundary, or a plateau at a level
                                }
                                let above = levels.get(hi).is_some_and(|&l| v >= l);
                                let want = whole && v >= levels[lo] && !above;
                                let (x, y) = if across {
                                    (c as f64 + side, r as f64 + t)
                                } else {
                                    (c as f64 + t, r as f64 + side)
                                };
                                let got = winding(&loops, x, y);
                                assert_eq!(got.abs(), i32::from(want), "v={v} at {x}, {y}");
                                assert!(got >= 0, "a loop runs the wrong way");
                            }
                        }
                    }
                }
            }
        }
    }

    #[test]
    fn a_plateau_on_a_level_belongs_to_the_region_above_it() {
        let values = [1.0; 9];
        let xs = unit(3);
        let field = Field::new(&values, 3, 3, &xs, &xs).unwrap();
        let mut tracer = Tracer::new(&field, &[0.0, 1.0, 2.0]).unwrap();
        let mut sizes = Vec::new();
        for lo in 0..2 {
            tracer.trace(lo, lo + 1, |ring| sizes.push((lo, ring.len())));
        }
        assert_eq!(sizes, [(1, 8)]);
    }

    /// Lines are open where they reach the edge of the data or a hole, closed
    /// elsewhere, and cross each grid edge where the value is the level.
    #[test]
    fn contour_lines_end_only_at_the_edge_of_the_data() {
        let xs = unit(3);
        let ramp = [0.0, 1.0, 2.0, 0.0, 1.0, 2.0, 0.0, 1.0, f64::NAN];
        let field = Field::new(&ramp, 3, 3, &xs, &xs).unwrap();
        let lines = contour_lines(&field, &[0.25, 1.5]).unwrap();
        assert_eq!(lines[0].0, [0.25, 0.25, 0.25]);
        assert_eq!(lines[1].0, [1.5, 1.5]);
        let peak = [0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0];
        let field = Field::new(&peak, 3, 3, &xs, &xs).unwrap();
        let (x, y) = &contour_lines(&field, &[0.5]).unwrap()[0];
        assert_eq!((x.len(), x[0], y[0]), (5, x[4], y[4]));
        assert!(
            x.iter()
                .zip(y)
                .all(|(x, y)| (x - 1.0).abs() + (y - 1.0).abs() == 0.5)
        );
    }

    #[test]
    fn curvilinear_points_carry_the_crossings() {
        let (xs, ys) = ([0.0, 2.0, 1.0, 5.0], [0.0, 1.0, 4.0, 4.0]);
        let field = Field::new(&[0.0, 1.0, 0.0, 1.0], 2, 2, &xs, &ys).unwrap();
        let (x, y) = &contour_lines(&field, &[0.25]).unwrap()[0];
        assert_eq!((&x[..], &y[..]), (&[2.0, 0.5][..], &[4.0, 0.25][..]));
    }
}
