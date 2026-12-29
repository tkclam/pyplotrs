//! Renders a scene to a raster image with tiny-skia, drawing glyph outlines
//! via skrifa.
//!
//! Groups carry an accumulated transform and a device-space clip mask down the
//! walk; translucent groups are composited through an offscreen layer.
//!
//! Expensive scenes are drawn in horizontal bands in parallel, each band
//! replaying the scene into its own rows of one canvas. The band count depends
//! only on the canvas size, never on the core count, so output is the same on
//! every machine.

use super::png as png_encode;

use std::collections::HashMap;

use crate::parallel;
use crate::resample;
use crate::scene::{
    Color, FillRule as CoreFillRule, Group, ImageNode, LineCap as CoreLineCap,
    LineJoin as CoreLineJoin, MarkerNode, Node, PathNode, Scene, Stroke as CoreStroke, TextNode,
};
use kurbo::{Affine, BezPath, PathEl, Point, Rect, Vec2};
use skrifa::instance::Size as GlyphSize;
use skrifa::outline::OutlinePen;
use skrifa::{FontRef, GlyphId, MetadataProvider};
use tiny_skia::{
    FillRule, IntSize, LineCap, LineJoin, Mask, Paint, PathBuilder, PathStroker, Pixmap, PixmapMut,
    PixmapPaint, PremultipliedColorU8, Stroke, StrokeDash, Transform,
};

fn to_tiny_skia_path(geometry: &kurbo::BezPath) -> Option<tiny_skia::Path> {
    let mut pb = PathBuilder::new();
    for el in geometry.elements() {
        match *el {
            PathEl::MoveTo(p) => pb.move_to(p.x as f32, p.y as f32),
            PathEl::LineTo(p) => pb.line_to(p.x as f32, p.y as f32),
            PathEl::QuadTo(p1, p2) => {
                pb.quad_to(p1.x as f32, p1.y as f32, p2.x as f32, p2.y as f32)
            }
            PathEl::CurveTo(p1, p2, p3) => pb.cubic_to(
                p1.x as f32,
                p1.y as f32,
                p2.x as f32,
                p2.y as f32,
                p3.x as f32,
                p3.y as f32,
            ),
            PathEl::ClosePath => pb.close(),
        }
    }
    pb.finish()
}

fn solid_paint(color: Color) -> Paint<'static> {
    let mut paint = Paint::default();
    paint.set_color_rgba8(color.r, color.g, color.b, color.a);
    paint.anti_alias = true;
    paint
}

fn to_ts_transform(a: Affine) -> Transform {
    let [a, b, c, d, e, f] = a.as_coeffs();
    Transform::from_row(a as f32, b as f32, c as f32, d as f32, e as f32, f as f32)
}

fn to_ts_fill_rule(rule: CoreFillRule) -> FillRule {
    match rule {
        CoreFillRule::NonZero => FillRule::Winding,
        CoreFillRule::EvenOdd => FillRule::EvenOdd,
    }
}

fn to_ts_stroke(s: &CoreStroke) -> Stroke {
    Stroke {
        width: s.width as f32,
        line_cap: match s.cap {
            CoreLineCap::Butt => LineCap::Butt,
            CoreLineCap::Round => LineCap::Round,
            CoreLineCap::Square => LineCap::Square,
        },
        line_join: match s.join {
            CoreLineJoin::Miter => LineJoin::Miter,
            CoreLineJoin::Round => LineJoin::Round,
            CoreLineJoin::Bevel => LineJoin::Bevel,
        },
        dash: s
            .dash
            .as_ref()
            .and_then(|array| StrokeDash::new(array.clone(), 0.0)),
        ..Default::default()
    }
}

/// Collects glyph outline commands into a [`PathBuilder`], translating from
/// font space (y-up, origin at baseline) into local scene space (y-down) and
/// positioning the glyph at `(origin_x, origin_y)`. The resulting path is then
/// mapped to device space by the caller's accumulated transform.
struct GlyphPen {
    builder: PathBuilder,
    origin_x: f32,
    origin_y: f32,
}

impl GlyphPen {
    fn new(origin_x: f32, origin_y: f32) -> Self {
        Self {
            builder: PathBuilder::new(),
            origin_x,
            origin_y,
        }
    }
}

impl OutlinePen for GlyphPen {
    fn move_to(&mut self, x: f32, y: f32) {
        self.builder.move_to(self.origin_x + x, self.origin_y - y);
    }

    fn line_to(&mut self, x: f32, y: f32) {
        self.builder.line_to(self.origin_x + x, self.origin_y - y);
    }

    fn quad_to(&mut self, cx0: f32, cy0: f32, x: f32, y: f32) {
        self.builder.quad_to(
            self.origin_x + cx0,
            self.origin_y - cy0,
            self.origin_x + x,
            self.origin_y - y,
        );
    }

    fn curve_to(&mut self, cx0: f32, cy0: f32, cx1: f32, cy1: f32, x: f32, y: f32) {
        self.builder.cubic_to(
            self.origin_x + cx0,
            self.origin_y - cy0,
            self.origin_x + cx1,
            self.origin_y - cy1,
            self.origin_x + x,
            self.origin_y - y,
        );
    }

    fn close(&mut self) {
        self.builder.close();
    }
}

/// `path` cut into its dashes, if `stroke` has any.
fn dashed(path: tiny_skia::Path, stroke: &mut Stroke, ts: &Transform) -> tiny_skia::Path {
    let scale = PathStroker::compute_resolution_scale(ts);
    match stroke.dash.take() {
        // Beyond a million dashes tiny-skia gives up, and the line would vanish.
        // They run together at that point, so draw it solid.
        Some(dash) => path.dash(&dash, scale).unwrap_or(path),
        None => path,
    }
}

fn render_path(pixmap: &mut PixmapMut, p: &PathNode, transform: Affine, clip: Option<&Mask>) {
    let ts = to_ts_transform(transform);
    if let Some(stroke) = &p.stroke
        && p.fill.is_none()
        && let Some(near) = near_rows(&p.geometry, stroke, transform, pixmap.height())
    {
        if let Some(path) = to_tiny_skia_path(&near) {
            pixmap.stroke_path(
                &path,
                &solid_paint(stroke.color),
                &to_ts_stroke(stroke),
                ts,
                clip,
            );
        }
        return;
    }
    let Some(path) = to_tiny_skia_path(&p.geometry) else {
        return;
    };
    if let Some(fill) = p.fill {
        pixmap.fill_path(
            &path,
            &solid_paint(fill),
            to_ts_fill_rule(p.fill_rule),
            ts,
            clip,
        );
    }
    if let Some(stroke) = &p.stroke {
        let mut style = to_ts_stroke(stroke);
        let path = dashed(path, &mut style, &ts);
        pixmap.stroke_path(&path, &solid_paint(stroke.color), &style, ts, clip);
    }
}

/// The segments of a long line that can show in the pixel rows `0..rows`, so that
/// each band strokes its own part. `None` if the line is short, dashed or curved.
fn near_rows(path: &BezPath, stroke: &CoreStroke, transform: Affine, rows: u32) -> Option<BezPath> {
    if path.elements().len() < 512 || stroke.dash.is_some() {
        return None;
    }
    // A segment left out is out of sight with both of its ends, and so is
    // whatever the stroke does there: a cap where there was a corner.
    let reach = 5.0 * stroke.width * transform.determinant().abs().sqrt() + 2.0;
    let (top, bottom) = (-reach, f64::from(rows) + reach);
    let mut out = BezPath::new();
    let (mut last, mut last_y, mut drawing) = (Point::ZERO, 0.0_f64, false);
    for element in path.elements() {
        let (p, line) = match *element {
            PathEl::MoveTo(p) => (p, false),
            PathEl::LineTo(p) => (p, true),
            _ => return None,
        };
        let y = (transform * p).y;
        let shows = line && last_y.max(y) >= top && last_y.min(y) <= bottom;
        if shows {
            if !drawing {
                out.move_to(last);
            }
            out.line_to(p);
        }
        (last, last_y, drawing) = (p, y, shows);
    }
    Some(out)
}

fn render_text(pixmap: &mut PixmapMut, text: &TextNode, transform: Affine, clip: Option<&Mask>) {
    let paint = solid_paint(text.color);
    let ts = to_ts_transform(transform);
    for run in &text.runs {
        let font = FontRef::from_index(&run.font.data, run.font.index).expect("invalid font data");
        let outlines = font.outline_glyphs();
        let size = GlyphSize::new(run.size);
        for glyph in &run.glyphs {
            let gx = text.origin.x as f32 + glyph.x;
            let gy = text.origin.y as f32 + glyph.y;
            if let Some(outline) = outlines.get(GlyphId::from(glyph.glyph_id)) {
                let mut pen = GlyphPen::new(gx, gy);
                let _ = outline.draw(size, &mut pen);
                if let Some(glyph_path) = pen.builder.finish() {
                    pixmap.fill_path(&glyph_path, &paint, FillRule::Winding, ts, clip);
                }
            }
        }
    }
}

/// Sub-pixel phases per axis for marker stamping: every stamp lands within
/// 1/16 px of its true position.
const STAMP_PHASES: i32 = 8;
/// Only stamp when there are enough markers to amortize the per-phase tile
/// setup, and each marker is small enough that a tile blit beats a path fill.
const STAMP_MIN_COUNT: usize = 64;
const STAMP_MAX_PX: f32 = 96.0;

/// Largest raster we will try to allocate, in bytes (4 GB - about a 32000 x
/// 32000 px image). Past this the request is almost certainly a units or dpi
/// mistake, and honoring it would abort the process instead of raising.
const MAX_RASTER_BYTES: f64 = 4.0e9;

fn render_markers(
    pixmap: &mut PixmapMut,
    m: &MarkerNode,
    transform: Affine,
    clip: Option<&Mask>,
    stamps: Option<&StampCache>,
) {
    let Some(path) = to_tiny_skia_path(&m.marker) else {
        return;
    };
    let fill_paint = m.fill.map(solid_paint);
    let stroke_paint = m
        .stroke
        .as_ref()
        .map(|s| (solid_paint(s.color), to_ts_stroke(s)));
    let fill_rule = to_ts_fill_rule(m.fill_rule);

    // Fast path for many small markers: rasterize the marker once per sub-pixel
    // phase into a tile, then blit the tile at every position. Colormapped markers
    // use coverage-only tiles tinted per point. `stamps` holds tiles shared across
    // bands; without it the tiles are built here.
    if m.positions.len() >= STAMP_MIN_COUNT {
        let built;
        let tiles = match stamps.and_then(|c| c.get(&stamp_key(m))) {
            Some(t) => Some(t),
            None if stamps.is_some() => None, // pre-pass judged it ineligible
            None => {
                built = build_stamp_tiles(
                    &path,
                    &fill_paint,
                    &stroke_paint,
                    fill_rule,
                    m.colors.is_some(),
                    transform,
                );
                built.as_ref()
            }
        };
        if let Some(tiles) = tiles {
            blit_stamps(
                pixmap,
                tiles,
                &m.positions,
                m.colors.as_deref(),
                transform,
                clip,
            );
            return;
        }
    }

    for (i, pos) in m.positions.iter().enumerate() {
        let ts = to_ts_transform(transform * Affine::translate(Vec2::new(pos.x, pos.y)));
        // A per-point color overrides the shared fill; the stroke stays uniform.
        let paint = match &m.colors {
            Some(colors) => colors.get(i).copied().map(solid_paint),
            None => fill_paint.clone(),
        };
        if let Some(paint) = &paint {
            pixmap.fill_path(&path, paint, fill_rule, ts, clip);
        }
        if let Some((paint, stroke)) = &stroke_paint {
            pixmap.stroke_path(&path, paint, stroke, ts, clip);
        }
    }
}

/// One marker pre-rasterized at every sub-pixel phase, ready to be stamped.
///
/// The tiles depend only on the marker outline and the **linear** part of the
/// transform, never on the translation, so one set serves every position - and,
/// because a band only shifts the translation, every band too.
struct StampTiles {
    tiles: Vec<Pixmap>,
    /// Separate uniform-stroke tiles, used only for a tinted (colormapped)
    /// marker where fill and stroke must stay separable. Empty otherwise.
    stroke_tiles: Vec<Pixmap>,
    tw: i32,
    /// Tile-local pixel of the marker origin at phase 0.
    anchor_x: f32,
    anchor_y: f32,
}

/// Tile sets for the whole scene, built once before a banded render and shared
/// by every band. Keyed by node identity: the scene is immutable for the
/// duration of the render, so a `&MarkerNode`'s address uniquely names it. The
/// key is the address as a `usize` rather than a raw pointer so the map stays
/// `Sync` and can be shared across the band threads.
type StampCache = HashMap<usize, StampTiles>;

/// Images resampled onto their device grid and premultiplied, shared across
/// bands. Keyed by pixel buffer address and grid size.
type ImageCache = HashMap<(usize, Option<(u32, u32)>), Pixmap>;

/// Everything a banded render can compute once up front and share, because it
/// depends on the root transform's linear part alone.
#[derive(Default)]
struct RenderCache {
    stamps: StampCache,
    images: ImageCache,
}

fn stamp_key(m: &MarkerNode) -> usize {
    m as *const MarkerNode as usize
}

/// Rasterize `path` into `P x P` sub-pixel phase tiles, or `None` if the marker
/// is too large (the caller then fills each marker as a path). With `tinted`,
/// fill tiles hold pure coverage, to be tinted per point when blitted.
fn build_stamp_tiles(
    path: &tiny_skia::Path,
    fill_paint: &Option<Paint<'static>>,
    stroke_paint: &Option<(Paint<'static>, Stroke)>,
    fill_rule: FillRule,
    tinted: bool,
    transform: Affine,
) -> Option<StampTiles> {
    // Linear part of the transform (translation dropped): it scales/rotates the
    // marker shape; per-instance translation comes from `positions`.
    let [a, b, c, d, _, _] = transform.as_coeffs();
    let lin = Affine::new([a, b, c, d, 0.0, 0.0]);
    let dev = path.clone().transform(to_ts_transform(lin))?;
    let bounds = dev.bounds();
    let margin = 1.5_f32;
    let x0 = (bounds.left() - margin).floor();
    let y0 = (bounds.top() - margin).floor();
    let tw = ((bounds.right() + margin).ceil() - x0) as i32;
    let th = ((bounds.bottom() + margin).ceil() - y0) as i32;
    if tw <= 0 || th <= 0 || tw as f32 > STAMP_MAX_PX || th as f32 > STAMP_MAX_PX {
        return None;
    }
    let anchor_x = -x0;
    let anchor_y = -y0;

    let coverage_paint = tinted.then(|| solid_paint(Color::rgba(255, 255, 255, 255)));

    let p = STAMP_PHASES;
    let n_tiles = (p * p) as usize;
    let mut tiles: Vec<Pixmap> = Vec::with_capacity(n_tiles);
    let mut stroke_tiles: Vec<Pixmap> = Vec::with_capacity(if tinted { n_tiles } else { 0 });
    for pj in 0..p {
        for pi in 0..p {
            let mut tile = Pixmap::new(tw as u32, th as u32)?;
            let ax = anchor_x + pi as f32 / p as f32;
            let ay = anchor_y + pj as f32 / p as f32;
            let ts = to_ts_transform(Affine::translate(Vec2::new(ax as f64, ay as f64)) * lin);
            if let Some(paint) = coverage_paint.as_ref().or(fill_paint.as_ref()) {
                tile.fill_path(path, paint, fill_rule, ts, None);
            }
            if let Some((paint, stroke)) = stroke_paint {
                if tinted {
                    let mut st = Pixmap::new(tw as u32, th as u32)?;
                    st.stroke_path(path, paint, stroke, ts, None);
                    stroke_tiles.push(st);
                } else {
                    tile.stroke_path(path, paint, stroke, ts, None);
                }
            }
            tiles.push(tile);
        }
    }
    Some(StampTiles {
        tiles,
        stroke_tiles,
        tw,
        anchor_x,
        anchor_y,
    })
}

/// Alpha-composite the nearest-phase tile at every position.
fn blit_stamps(
    pixmap: &mut PixmapMut,
    t: &StampTiles,
    positions: &[Point],
    colors: Option<&[Color]>,
    transform: Affine,
    clip: Option<&Mask>,
) {
    let p = STAMP_PHASES;
    let pw = pixmap.width() as i32;
    let ph = pixmap.height() as i32;
    for (i, pos) in positions.iter().enumerate() {
        let dpt = transform * *pos;
        let (cx, cy) = (dpt.x as f32, dpt.y as f32);
        // Nearest sub-pixel phase; the residual is absorbed by rounding the
        // integer destination, so the placement error stays <= 0.5/P px.
        let pi = (((cx - cx.floor()) * p as f32).round() as i32 % p).max(0);
        let pj = (((cy - cy.floor()) * p as f32).round() as i32 % p).max(0);
        let dest_x = (cx - t.anchor_x - pi as f32 / p as f32).round() as i32;
        let dest_y = (cy - t.anchor_y - pj as f32 / p as f32).round() as i32;
        let phase = (pj * p + pi) as usize;
        let tint = colors.map(|cs| cs.get(i).copied().unwrap_or(Color::rgba(0, 0, 0, 255)));
        blit_tile(
            pixmap,
            pw,
            ph,
            &t.tiles[phase],
            t.tw,
            dest_x,
            dest_y,
            clip,
            tint,
        );
        if let Some(st) = t.stroke_tiles.get(phase) {
            blit_tile(pixmap, pw, ph, st, t.tw, dest_x, dest_y, clip, None);
        }
    }
}

/// Source-over composite a premultiplied `tile` at `(dest_x, dest_y)`, clipped
/// to the pixmap and the optional clip mask. Hand-rolled because
/// `Pixmap::draw_pixmap` sets up a shader per call, too slow for a million tiles.
/// With `tint`, the tile's alpha is coverage and the color is `tint * coverage`.
#[allow(clippy::too_many_arguments)]
fn blit_tile(
    pixmap: &mut PixmapMut,
    pw: i32,
    ph: i32,
    tile: &Pixmap,
    tw: i32,
    dest_x: i32,
    dest_y: i32,
    clip: Option<&Mask>,
    tint: Option<Color>,
) {
    let th = tile.height() as i32;
    let sx0 = (-dest_x).max(0);
    let sy0 = (-dest_y).max(0);
    let sx1 = (pw - dest_x).min(tw);
    let sy1 = (ph - dest_y).min(th);
    if sx0 >= sx1 || sy0 >= sy1 {
        return;
    }
    let src = tile.pixels();
    let clip_data = clip.map(|c| c.data());
    let dst = pixmap.pixels_mut();
    for sy in sy0..sy1 {
        let dy = dest_y + sy;
        let src_row = (sy * tw) as usize;
        let dst_row = (dy * pw) as usize;
        for sx in sx0..sx1 {
            let s = src[src_row + sx as usize];
            let mut sa = s.alpha() as u32;
            if sa == 0 {
                continue;
            }
            let dx = dest_x + sx;
            let idx = dst_row + dx as usize;

            // Resolve the clip coverage up front: `k = 255` (full coverage)
            // is the common case away from the clip mask's own edge, and
            // knowing it here lets the opaque fast path below apply under a
            // clip too, not just when there is none.
            let k = match clip_data {
                Some(cd) => {
                    let k = cd[idx] as u32;
                    if k == 0 {
                        continue;
                    }
                    k
                }
                None => 255,
            };

            // Fast path: an opaque, untinted source pixel under full clip
            // coverage source-over-composites to exactly itself (`inv` below
            // would be 0, so every blended channel reduces to the source
            // one). That's the interior of every filled marker, so skipping
            // the divide-by-255 blend arithmetic there is most of the win.
            if tint.is_none() && sa == 255 && k == 255 {
                dst[idx] = s;
                continue;
            }

            let (mut sr, mut sg, mut sb) = match tint {
                // Coverage mask: `sa` is the antialiased coverage. Fold in the
                // tint's own alpha, then premultiply its channels by the result.
                Some(c) => {
                    sa = (sa * c.a as u32 + 127) / 255;
                    if sa == 0 {
                        continue;
                    }
                    (
                        (c.r as u32 * sa + 127) / 255,
                        (c.g as u32 * sa + 127) / 255,
                        (c.b as u32 * sa + 127) / 255,
                    )
                }
                None => (s.red() as u32, s.green() as u32, s.blue() as u32),
            };
            if k != 255 {
                sa = (sa * k + 127) / 255;
                sr = (sr * k + 127) / 255;
                sg = (sg * k + 127) / 255;
                sb = (sb * k + 127) / 255;
            }
            let bg = dst[idx];
            let inv = 255 - sa;
            let oa = (sa + (bg.alpha() as u32 * inv + 127) / 255).min(255);
            let or = (sr + (bg.red() as u32 * inv + 127) / 255).min(oa);
            let og = (sg + (bg.green() as u32 * inv + 127) / 255).min(oa);
            let ob = (sb + (bg.blue() as u32 * inv + 127) / 255).min(oa);
            dst[idx] = PremultipliedColorU8::from_rgba(or as u8, og as u8, ob as u8, oa as u8)
                .unwrap_or(bg);
        }
    }
}

/// The pixel grid to resample `im` onto when drawn under `transform`; `None`
/// where its own samples do.
fn image_grid(im: &ImageNode, transform: Affine) -> Option<(u32, u32)> {
    let (dx, dy) = resample::device_extent(im.rect, transform);
    im.data.raster_grid(dx, dy)
}

/// Resample `im` onto `grid` (per axis, see [`resample`]) and premultiply it.
fn image_pixmap(im: &ImageNode, grid: Option<(u32, u32)>) -> Option<Pixmap> {
    let (mut px, w, h) = im.data.pixels(grid);
    let size = IntSize::from_wh(w, h)?;
    // tiny-skia wants premultiplied RGBA; round rather than truncate so pixels
    // match the PDF and SVG output.
    for p in px.as_chunks_mut::<4>().0 {
        let a = p[3] as u16;
        p[0] = ((p[0] as u16 * a + 127) / 255) as u8;
        p[1] = ((p[1] as u16 * a + 127) / 255) as u8;
        p[2] = ((p[2] as u16 * a + 127) / 255) as u8;
    }
    Pixmap::from_vec(px, size)
}

fn render_image(
    pixmap: &mut PixmapMut,
    im: &ImageNode,
    transform: Affine,
    clip: Option<&Mask>,
    images: Option<&ImageCache>,
) {
    let grid = image_grid(im, transform);
    let built;
    // When rendering in bands, this pixmap was built once for the whole canvas
    // (see [`ImageCache`]); without a cache this call builds its own.
    let key = (im.data.key(), grid);
    let src = match images.and_then(|c| c.get(&key)) {
        Some(p) => p,
        None => {
            built = image_pixmap(im, grid);
            let Some(p) = &built else { return };
            p
        }
    };
    // Map the image's pixel grid to fill the destination rect.
    let img_tf = transform
        * Affine::translate(Vec2::new(im.rect.x0, im.rect.y0))
        * Affine::scale_non_uniform(
            im.rect.width() / src.width() as f64,
            im.rect.height() / src.height() as f64,
        );
    pixmap.draw_pixmap(
        0,
        0,
        src.as_ref(),
        &PixmapPaint::default(),
        to_ts_transform(img_tf),
        clip,
    );
}

fn render_group(
    pixmap: &mut PixmapMut,
    g: &Group,
    transform: Affine,
    clip: Option<&Mask>,
    cache: Option<&RenderCache>,
) {
    let child_tf = transform * g.transform;

    // Resolve the effective clip: intersect this group's clip path (in the
    // child coordinate space) with any inherited clip.
    let new_clip: Option<Mask> = g.clip.as_ref().and_then(|cp| {
        let path = to_tiny_skia_path(&cp.geometry)?;
        let ts = to_ts_transform(child_tf);
        let rule = to_ts_fill_rule(cp.rule);
        let mask = match clip {
            Some(parent) => {
                let mut m = parent.clone();
                m.intersect_path(&path, rule, true, ts);
                m
            }
            None => {
                let mut m = Mask::new(pixmap.width(), pixmap.height())?;
                m.fill_path(&path, rule, true, ts);
                m
            }
        };
        Some(mask)
    });
    let effective_clip = new_clip.as_ref().or(clip);

    if g.opacity < 1.0 {
        // Band-local layer: an opacity group composites per pixel, so doing it
        // over the band's rows alone gives the same result as over the canvas.
        let Some(mut layer) = Pixmap::new(pixmap.width(), pixmap.height()) else {
            return;
        };
        let mut layer_view = layer.as_mut();
        for child in &g.children {
            render_node(&mut layer_view, child, child_tf, effective_clip, cache);
        }
        let paint = PixmapPaint {
            opacity: g.opacity.clamp(0.0, 1.0),
            ..Default::default()
        };
        pixmap.draw_pixmap(0, 0, layer.as_ref(), &paint, Transform::identity(), None);
    } else {
        for child in &g.children {
            render_node(pixmap, child, child_tf, effective_clip, cache);
        }
    }
}

fn render_node(
    pixmap: &mut PixmapMut,
    node: &Node,
    transform: Affine,
    clip: Option<&Mask>,
    cache: Option<&RenderCache>,
) {
    match node {
        Node::Path(p) => render_path(pixmap, p, transform, clip),
        Node::Text(t) => render_text(pixmap, t, transform, clip),
        Node::Image(im) => render_image(pixmap, im, transform, clip, cache.map(|c| &c.images)),
        Node::Markers(m) => render_markers(pixmap, m, transform, clip, cache.map(|c| &c.stamps)),
        Node::Group(g) => render_group(pixmap, g, transform, clip, cache),
    }
}

/// The furthest from the canvas, in pixels, that anything may reach. The marks
/// are cut long before; this stops what is left, such as an ordinary figure at a
/// million dpi. tiny-skia draws wrongly from 2^29 pixels on and panics from 2^31.
const MAX_REACH: f64 = (1u64 << 28) as f64;

/// `r` on the canvas, if it is near enough to be drawn.
fn on_canvas(r: Rect, transform: Affine) -> Result<Rect, String> {
    let r = transform.transform_rect_bbox(r);
    if [r.x0, r.y0, r.x1, r.y1]
        .iter()
        .all(|v| v.abs() <= MAX_REACH)
    {
        Ok(r)
    } else {
        Err(format!(
            "cannot draw a shape that covers pixels {:.0}..{:.0} by {:.0}..{:.0}; \
             reduce its size or the dpi",
            r.x0, r.x1, r.y0, r.y1
        ))
    }
}

/// Estimated rasterization work: paths weigh by the device height their bounds
/// span, since scan conversion costs edges x scanlines. Compared against
/// [`BAND_MIN_WORK`] to decide whether banding pays off. Fails if a shape is
/// too far away for tiny-skia; see [`MAX_REACH`].
fn scene_work(nodes: &[Node], transform: Affine) -> Result<u64, String> {
    let mut work = 0u64;
    for node in nodes {
        work += match node {
            Node::Path(p) => {
                // `control_box` is the hull of the control points - a cheap
                // over-estimate of the true bounds, which is all this needs.
                let pen = p.stroke.as_ref().map_or(0.0, |s| s.width);
                let bounds = p.geometry.control_box();
                on_canvas(bounds.inflate(5.0 * pen, 5.0 * pen), transform)?;
                let rows = transform.transform_rect_bbox(bounds).height().max(1.0) as u64;
                p.geometry.elements().len() as u64 * rows
            }
            Node::Text(t) => t
                .runs
                .iter()
                .map(|r| {
                    let size = f64::from(r.size);
                    let length = r.glyphs.last().map_or(0.0, |g| f64::from(g.x));
                    let bounds = Rect::from_origin_size(t.origin, (length, 0.0));
                    on_canvas(bounds.inflate(size, size), transform)?;
                    let rows = (size * transform.as_coeffs()[3].abs()).max(1.0) as u64;
                    Ok(r.glyphs.len() as u64 * rows)
                })
                .sum::<Result<u64, String>>()?,
            // A stamped marker blits its whole sprite, so it costs per pixel
            // rather than per scanline. Left undiscounted against the path
            // terms: it errs towards banding marker-heavy scenes, which is the
            // safe direction, since stamping comes out bit-identical banded.
            Node::Markers(m) => {
                let shape = m.marker.control_box();
                let b = transform.transform_rect_bbox(shape);
                if let Some(&first) = m.positions.first() {
                    let all = Rect::from_points(first, first);
                    let all = m.positions.iter().fold(all, |r, &p| r.union_pt(p));
                    let size = shape.width().max(shape.height());
                    on_canvas(all.inflate(size, size), transform)?;
                }
                let px = (b.width().max(1.0) * b.height().max(1.0)) as u64;
                m.positions.len() as u64 * px
            }
            Node::Image(im) => {
                // Device area the image covers, discounted: a pixel copy is far
                // cheaper than scan-converting a path segment.
                let r = on_canvas(im.rect.abs(), transform)?;
                ((r.width() * r.height()).max(0.0) as u64) / 32
            }
            Node::Group(g) => {
                let inner = transform * g.transform;
                if let Some(clip) = &g.clip {
                    on_canvas(clip.geometry.control_box(), inner)?;
                }
                scene_work(&g.children, inner)?
            }
        };
    }
    Ok(work)
}

/// Build the work a banded render shares across its bands: marker tile sets
/// (see [`StampTiles`]) and resampled image pixmaps (see [`ImageCache`]).
///
/// The marker half mirrors the eligibility test in `render_markers`, so a node
/// missing from the cache is exactly one the bands will draw per-point instead.
fn build_render_cache(nodes: &[Node], transform: Affine, out: &mut RenderCache) {
    for node in nodes {
        match node {
            Node::Image(im) => {
                let grid = image_grid(im, transform);
                if let Some(pm) = image_pixmap(im, grid) {
                    out.images.insert((im.data.key(), grid), pm);
                }
            }
            Node::Markers(m) if m.positions.len() >= STAMP_MIN_COUNT => {
                let Some(path) = to_tiny_skia_path(&m.marker) else {
                    continue;
                };
                let fill_paint = m.fill.map(solid_paint);
                let stroke_paint = m
                    .stroke
                    .as_ref()
                    .map(|s| (solid_paint(s.color), to_ts_stroke(s)));
                if let Some(tiles) = build_stamp_tiles(
                    &path,
                    &fill_paint,
                    &stroke_paint,
                    to_ts_fill_rule(m.fill_rule),
                    m.colors.is_some(),
                    transform,
                ) {
                    out.stamps.insert(stamp_key(m), tiles);
                }
            }
            Node::Group(g) => build_render_cache(&g.children, transform * g.transform, out),
            _ => {}
        }
    }
}

/// Canvas area (device px) below which banding is never worth its overhead.
const BAND_MIN_PIXELS: u64 = 64_000;
/// Work below which banding is not worth it. Ordinary figures (a few lines or
/// panels) score well under this and render byte-identically in one pass; dense
/// scatters and long noisy lines score above.
const BAND_MIN_WORK: u64 = 400_000;
/// Rows per band. Short enough that even a modest canvas yields more bands than
/// there are cores (which evens out the load - a band over a dense panel costs
/// far more than one over white space), long enough that
/// per-band setup stays amortized.
const BAND_ROWS: u32 = 32;

/// How many horizontal bands to render in (`1` = single pass). Depends only on
/// the canvas, so a figure renders the same on any machine.
fn band_count(width: u32, height: u32, work: u64) -> u32 {
    let pixels = width as u64 * height as u64;
    if pixels < BAND_MIN_PIXELS || work < BAND_MIN_WORK {
        return 1;
    }
    height.div_ceil(BAND_ROWS).max(1)
}

/// Render `scene` to a [`Pixmap`] (RGBA8, white background unless
/// `transparent`) at `scale` device-pixels per scene-point.
///
/// Expensive rasters are split into horizontal bands rendered in parallel; see
/// the module docs. Small ones take the single-band path, which is
/// byte-for-byte what this function did before banding existed.
pub fn render_pixmap(scene: &Scene, scale: f64, transparent: bool) -> Result<Pixmap, String> {
    render_pixmap_banded(scene, scale, transparent, None)
}

/// [`render_pixmap`], with the band count forced rather than chosen by
/// [`band_count`]. Only the tests need this: it is how the banded output is
/// checked against the single-band reference.
fn render_pixmap_banded(
    scene: &Scene,
    scale: f64,
    transparent: bool,
    force_bands: Option<u32>,
) -> Result<Pixmap, String> {
    // `scale` is device-pixels per scene-point (i.e. dpi / 72). Geometry,
    // glyph outlines, images and clips are all mapped by a single root scale,
    // so text is *re-rasterized* crisply at the target resolution rather than
    // upscaled.
    let scale = if scale.is_finite() && scale > 0.0 {
        scale
    } else {
        1.0
    };
    // Round (not ceil) to the nearest pixel so exact cases land exactly, e.g.
    // a 4x3in figure at 300dpi is 1200x900, not 1200x901 from f64 creep.
    let width = (scene.size.width * scale).round().max(1.0) as u32;
    let height = (scene.size.height * scale).round().max(1.0) as u32;
    // Bound the raster *before* allocating. A big figure at a big dpi is an
    // easy mistake (a 4000x3000 in poster at 2400 dpi asks for 276 TB), and
    // Rust's allocator aborts the process on OOM rather than returning - so
    // `Pixmap::new` returning `None` is not a defense we can rely on. Check the
    // arithmetic in f64 to avoid overflowing the multiply itself.
    let bytes = (width as f64) * (height as f64) * 4.0;
    if bytes > MAX_RASTER_BYTES {
        return Err(format!(
            "raster would be {width} x {height} px ({:.1} GB, limit {:.0} GB); \
             reduce the figure size or the dpi",
            bytes / 1e9,
            MAX_RASTER_BYTES / 1e9
        ));
    }
    let size = IntSize::from_wh(width, height)
        .ok_or_else(|| format!("cannot allocate a {width} x {height} px raster"))?;
    let mut data = vec![0u8; (width as usize) * (height as usize) * 4];

    let background = if transparent {
        tiny_skia::Color::TRANSPARENT
    } else {
        tiny_skia::Color::WHITE
    };
    let root = Affine::scale(scale);

    let work = scene_work(&scene.nodes, root)?;
    let bands = match force_bands {
        Some(b) => b.clamp(1, height),
        None => band_count(width, height, work),
    };
    // Marker sprite tiles and resampled images depend only on the linear part
    // of the transform, which a band shift leaves alone - so build them once
    // here rather than once per band.
    let cache = (bands > 1).then(|| {
        let mut cache = RenderCache::default();
        build_render_cache(&scene.nodes, root, &mut cache);
        cache
    });

    let band_rows = height.div_ceil(bands);
    let stride = (width as usize) * 4;
    parallel::map(
        data.chunks_mut(band_rows as usize * stride).enumerate(),
        bands as usize,
        || (),
        |(), (i, chunk)| {
            let rows = (chunk.len() / stride) as u32;
            let Some(mut view) = PixmapMut::from_bytes(chunk, width, rows) else {
                return;
            };
            view.fill(background);
            // Shift the scene up so this band's first row is device row 0.
            let band_tf =
                Affine::translate(Vec2::new(0.0, -((i as u32 * band_rows) as f64))) * root;
            for node in &scene.nodes {
                render_node(&mut view, node, band_tf, None, cache.as_ref());
            }
        },
    );

    Pixmap::from_vec(data, size)
        .ok_or_else(|| format!("cannot allocate a {width} x {height} px raster"))
}

/// Render `scene` to PNG-encoded bytes at `dpi` (dots per inch). The output
/// carries a `pHYs` chunk recording its physical size, so consumers such as
/// LaTeX `\includegraphics` place it at the intended dimensions. `transparent`
/// drops the white page fill in favor of an alpha channel.
pub fn render_png(scene: &Scene, dpi: f64, transparent: bool) -> Result<Vec<u8>, String> {
    let dpi = if dpi.is_finite() && dpi > 0.0 {
        dpi
    } else {
        72.0
    };
    let pixmap = render_pixmap(scene, dpi / 72.0, transparent)?;
    encode_png_with_dpi(pixmap, dpi, transparent)
}

/// Render `scene` to a TIFF at `dpi`, like [`render_png`], with its `title` and `alt` text.
pub fn render_tiff(
    scene: &Scene,
    dpi: f64,
    transparent: bool,
    title: Option<&str>,
    alt: Option<&str>,
) -> Result<Vec<u8>, String> {
    let pixmap = render_pixmap(scene, dpi / 72.0, transparent)?;
    let width = pixmap.width() as usize;
    let data = if transparent {
        pixmap.take_demultiplied()
    } else {
        pixmap.take()
    };
    super::tiff::encode(&data, width, !transparent, dpi, title, alt)
}

/// Encode a pixmap as PNG with a `pHYs` chunk for `dpi`. Transparent pixmaps
/// are un-premultiplied first. Filtering and compression run in parallel.
fn encode_png_with_dpi(pixmap: Pixmap, dpi: f64, transparent: bool) -> Result<Vec<u8>, String> {
    let ppu = (dpi / 0.0254).round() as u32; // pixels per metre
    let (width, height) = (pixmap.width(), pixmap.height());
    let data = if transparent {
        pixmap.take_demultiplied()
    } else {
        pixmap.take()
    };
    png_encode::encode_rgba8(&data, width, height, Some(ppu))
}

/// Render every frame of an animation and `encode` it right away, in parallel, as
/// the pixels of all of them would take gigabytes. Returns the size they share.
fn render_frames<T: Send>(
    scenes: &[&Scene],
    scale: f64,
    encode: impl Fn(Pixmap) -> Result<T, String> + Sync,
) -> Result<(u32, u32, Vec<T>), String> {
    let frame = |s: &&Scene| {
        let pixmap = render_pixmap(s, scale, false)?;
        Ok(((pixmap.width(), pixmap.height()), encode(pixmap)?))
    };
    let frames = parallel::map(scenes.iter(), scenes.len(), || (), |(), s| frame(s))
        .into_iter()
        .collect::<Result<Vec<_>, String>>()?;
    let Some(&((w, h), _)) = frames.first() else {
        return Err("animation needs at least one frame".to_string());
    };
    if let Some(i) = frames.iter().position(|f| f.0 != (w, h)) {
        let (other_w, other_h) = frames[i].0;
        return Err(format!(
            "every animation frame must be {w} x {h} px, got {other_w} x {other_h} at frame {i}"
        ));
    }
    Ok((w, h, frames.into_iter().map(|f| f.1).collect()))
}

/// Render equally sized scenes to an animated GIF. `scale` is pixels per point,
/// `delay_cs` the frame delay in hundredths of a second. Each frame gets its own
/// 256-color palette.
pub fn render_gif(
    scenes: &[&Scene],
    scale: f64,
    delay_cs: u16,
    infinite: bool,
) -> Result<Vec<u8>, String> {
    let (w, h, frames) = render_frames(scenes, scale, |pixmap| {
        let size = (
            u16::try_from(pixmap.width()),
            u16::try_from(pixmap.height()),
        );
        let (Ok(w), Ok(h)) = size else {
            return Err(format!(
                "a GIF frame can be at most {max} x {max} px; this animation is \
                 {} x {}. Reduce the figure size or the dpi, or save \
                 an APNG (`.png`), which has no such limit.",
                pixmap.width(),
                pixmap.height(),
                max = u16::MAX
            ));
        };
        // speed 10: a balance between NeuQuant quality (1) and speed (30) -
        // plots have few distinct colors so quantization is near-lossless.
        let mut frame = gif::Frame::from_rgba_speed(w, h, &mut pixmap.take(), 10);
        frame.delay = delay_cs;
        frame.make_lzw_pre_encoded();
        Ok(frame)
    })?;
    let (w, h) = (w as u16, h as u16);

    let mut out = Vec::new();
    {
        let mut encoder = gif::Encoder::new(&mut out, w, h, &[])
            .map_err(|e| format!("GIF encoder init failed: {e}"))?;
        encoder
            .set_repeat(if infinite {
                gif::Repeat::Infinite
            } else {
                gif::Repeat::Finite(0)
            })
            .map_err(|e| format!("GIF repeat write failed: {e}"))?;
        for frame in &frames {
            encoder
                .write_lzw_pre_encoded_frame(frame)
                .map_err(|e| format!("GIF frame write failed: {e}"))?;
        }
    }
    Ok(out)
}

/// Render equally sized scenes to an animated PNG: full color, frame delay
/// `delay_num / delay_den` seconds. Rasterizing and encoding both run in
/// parallel.
pub fn render_apng(
    scenes: &[&Scene],
    dpi: f64,
    delay_num: u16,
    delay_den: u16,
    infinite: bool,
) -> Result<Vec<u8>, String> {
    let dpi = if dpi.is_finite() && dpi > 0.0 {
        dpi
    } else {
        72.0
    };
    let (w, h, frames) = render_frames(scenes, dpi / 72.0, |pixmap| {
        png_encode::compress(pixmap.data(), pixmap.width(), pixmap.height(), true)
    })?;
    let ppu = (dpi / 0.0254).round() as u32;
    png_encode::encode_apng(
        &frames,
        w,
        h,
        ppu,
        delay_num,
        delay_den,
        u32::from(!infinite),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::scene::{ClipPath, Color, FillRule, Group, MarkerNode, PathNode, Scene};
    use kurbo::{Circle, Shape, Size};

    /// Positions on a deliberately non-integer grid, so the stamped markers
    /// exercise a spread of sub-pixel phases (and a few land past the clip
    /// rect, exercising partial-tile clipping in `blit_tile`).
    fn positions() -> Vec<Point> {
        let mut v = Vec::new();
        for i in 0..12 {
            for j in 0..10 {
                v.push(Point::new(8.0 + i as f64 * 7.31, 6.0 + j as f64 * 7.07));
            }
        }
        v
    }

    fn marker_path() -> kurbo::BezPath {
        Circle::new((0.0, 0.0), 3.5).to_path(0.05)
    }

    fn clip_group(children: Vec<Node>) -> Scene {
        let mut scene = Scene::new(Size::new(100.0, 80.0));
        let mut g = Group::new();
        g.clip = Some(ClipPath::rect(Rect::new(4.0, 4.0, 92.0, 74.0)));
        g.children = children;
        scene.push(g);
        scene
    }

    fn avg_and_content(a: &Pixmap, b: &Pixmap) -> (f64, usize) {
        let (da, db) = (a.data(), b.data());
        assert_eq!(da.len(), db.len());
        let mut total = 0u64;
        let mut non_white = 0usize;
        for (pa, pb) in da.as_chunks::<4>().0.iter().zip(db.as_chunks::<4>().0) {
            let d = (0..3)
                .map(|k| (pa[k] as i32 - pb[k] as i32).unsigned_abs())
                .max()
                .unwrap();
            total += d as u64;
            if pa[0] != 255 || pa[1] != 255 || pa[2] != 255 {
                non_white += 1;
            }
        }
        (total as f64 / (da.len() / 4) as f64, non_white)
    }

    /// Stamping a filled marker at every position must match rendering an
    /// equivalent per-point `PathNode` for each position to within a sub-pixel
    /// average difference - this is the invariant the sprite fast path relies on.
    #[test]
    fn stamped_markers_match_per_path_fill() {
        let fill = Color::rgb(0, 110, 200);
        let pos = positions();
        assert!(
            pos.len() >= STAMP_MIN_COUNT,
            "must trigger the stamp fast path"
        );

        let stamped = render_pixmap(
            &clip_group(vec![Node::Markers(MarkerNode {
                marker: marker_path(),
                fill: Some(fill),
                fill_rule: FillRule::NonZero,
                stroke: None,
                positions: pos.clone(),
                colors: None,
            })]),
            2.0,
            false,
        )
        .unwrap();

        // Reference: one PathNode per position (the per-point fallback path).
        let per_path: Vec<Node> = pos
            .iter()
            .map(|p| {
                Node::Path(PathNode {
                    geometry: Circle::new((p.x, p.y), 3.5).to_path(0.05),
                    fill: Some(fill),
                    fill_rule: FillRule::NonZero,
                    stroke: None,
                })
            })
            .collect();
        let reference = render_pixmap(&clip_group(per_path), 2.0, false).unwrap();

        let (avg, non_white) = avg_and_content(&stamped, &reference);
        assert!(
            non_white > 2000,
            "expected substantial marker coverage, got {non_white}px"
        );
        assert!(
            avg < 2.0,
            "stamped vs per-path avg diff too high: {avg:.3}/255"
        );
    }

    /// The same invariant for a *colormapped* scatter, where the tiles carry
    /// coverage only and each point tints them. Without this, the tinting math
    /// (premultiplying by the point's color and its alpha) could be wrong in a
    /// way no other test would notice - the previous code sidestepped the whole
    /// fast path here and filled one path per point.
    #[test]
    fn tinted_stamped_markers_match_per_path_fill() {
        let pos = positions();
        assert!(
            pos.len() >= STAMP_MIN_COUNT,
            "must trigger the stamp fast path"
        );
        // A per-point ramp, including a translucent entry so the alpha term is
        // exercised rather than always being 255.
        let colors: Vec<Color> = (0..pos.len())
            .map(|i| {
                let t = (i * 255 / pos.len().max(1)) as u8;
                Color::rgba(t, 255 - t, 128, if i % 4 == 0 { 128 } else { 255 })
            })
            .collect();

        let stamped = render_pixmap(
            &clip_group(vec![Node::Markers(MarkerNode {
                marker: marker_path(),
                fill: Some(Color::rgb(0, 0, 0)),
                fill_rule: FillRule::NonZero,
                stroke: None,
                positions: pos.clone(),
                colors: Some(colors.clone()),
            })]),
            2.0,
            false,
        )
        .unwrap();

        let per_path: Vec<Node> = pos
            .iter()
            .zip(&colors)
            .map(|(p, c)| {
                Node::Path(PathNode {
                    geometry: Circle::new((p.x, p.y), 3.5).to_path(0.05),
                    fill: Some(*c),
                    fill_rule: FillRule::NonZero,
                    stroke: None,
                })
            })
            .collect();
        let reference = render_pixmap(&clip_group(per_path), 2.0, false).unwrap();

        let (avg, non_white) = avg_and_content(&stamped, &reference);
        assert!(
            non_white > 2000,
            "expected substantial marker coverage, got {non_white}px"
        );
        assert!(
            avg < 2.0,
            "tinted stamp vs per-path avg diff too high: {avg:.3}/255"
        );
    }

    /// A scene touching every node kind banding has to carry across a seam:
    /// stroked and filled paths, text, an image, stamped markers, a clip group
    /// and a nested opacity group.
    fn mixed_scene() -> Scene {
        let mut scene = Scene::new(Size::new(200.0, 160.0));

        let mut wave = kurbo::BezPath::new();
        wave.move_to((5.0, 80.0));
        for i in 1..400 {
            let x = 5.0 + i as f64 * 0.475;
            wave.line_to((x, 80.0 + 60.0 * (x * 0.21).sin()));
        }
        let mut g = Group::new();
        g.clip = Some(ClipPath::rect(Rect::new(2.0, 2.0, 198.0, 158.0)));
        g.children = vec![
            Node::Path(PathNode {
                geometry: Rect::new(10.0, 10.0, 190.0, 150.0).to_path(0.05),
                fill: Some(Color::rgba(240, 245, 250, 255)),
                fill_rule: FillRule::NonZero,
                stroke: None,
            }),
            Node::Image(crate::scene::ImageNode {
                data: crate::scene::ImageData::from_rgba8(
                    (0..32 * 24 * 4)
                        .map(|i| if i % 4 == 3 { 255 } else { (i % 251) as u8 })
                        .collect(),
                    32,
                    24,
                ),
                rect: Rect::new(20.0, 20.0, 100.0, 90.0),
            }),
            Node::Path(PathNode {
                geometry: wave,
                fill: None,
                fill_rule: FillRule::NonZero,
                stroke: Some(crate::scene::Stroke::new(Color::rgb(200, 40, 40), 1.7)),
            }),
            Node::Markers(MarkerNode {
                marker: marker_path(),
                fill: Some(Color::rgb(0, 110, 200)),
                fill_rule: FillRule::NonZero,
                stroke: Some(crate::scene::Stroke::new(Color::rgb(255, 255, 255), 0.8)),
                positions: positions(),
                colors: None,
            }),
        ];

        let mut faded = Group::new();
        faded.opacity = 0.45;
        faded.children = vec![Node::Markers(MarkerNode {
            marker: marker_path(),
            fill: Some(Color::rgb(20, 160, 90)),
            fill_rule: FillRule::NonZero,
            stroke: None,
            positions: positions().iter().map(|p| Point::new(p.y, p.x)).collect(),
            colors: Some(
                (0..positions().len())
                    .map(|i| Color::rgba((i * 3 % 256) as u8, 120, 200, 255))
                    .collect(),
            ),
        })];
        g.children.push(Node::Group(faded));

        scene.push(g);
        scene
    }

    /// Banded and single-pass rendering agree to within a small, bounded error:
    /// antialiasing differs slightly for paths crossing a band seam, and image rows
    /// near a source-pixel boundary can round differently. Filled paths, stamped
    /// markers and opacity groups are identical.
    #[test]
    fn banded_render_matches_single_band() {
        let scene = mixed_scene();
        let reference = render_pixmap_banded(&scene, 2.0, false, Some(1)).unwrap();
        for bands in [2u32, 3, 7, 16, 64] {
            let banded = render_pixmap_banded(&scene, 2.0, false, Some(bands)).unwrap();
            assert_eq!(
                (banded.width(), banded.height()),
                (reference.width(), reference.height())
            );
            let (avg, non_white) = avg_and_content(&banded, &reference);
            assert!(
                non_white > 5000,
                "expected substantial content, got {non_white}px"
            );
            assert!(
                avg < 0.5,
                "{bands} bands differ from a single band by {avg:.4}/255 on average"
            );
        }
    }

    /// A long line is cut to the rows of a band before it is stroked, which one with
    /// a curve at its end is not. Both have to look the same.
    #[test]
    fn a_line_cut_to_a_band_looks_like_the_whole_line() {
        let render = |curved: bool| {
            let mut wave = BezPath::new();
            wave.move_to((5.0, 60.0));
            for i in 1..3000 {
                let t = f64::from(i) * 0.05;
                wave.line_to((5.0 + t, 60.0 + 55.0 * (t * 7.1).sin() * (t * 0.3).cos()));
            }
            if curved {
                wave.quad_to((154.95, 300.0), (154.95, 300.0));
            } else {
                wave.line_to((154.95, 300.0));
            }
            let mut scene = Scene::new(Size::new(160.0, 120.0));
            scene.push(PathNode {
                stroke: Some(CoreStroke::new(Color::rgba(20, 60, 200, 128), 2.5)),
                ..PathNode::new(wave)
            });
            render_pixmap_banded(&scene, 2.0, false, Some(8)).unwrap()
        };
        let (cut, whole) = (render(false), render(true));
        let off = cut.data().iter().zip(whole.data());
        let off = off.map(|(a, b)| a.abs_diff(*b)).max().unwrap();
        assert!(off <= 1, "off by {off}");
    }

    /// The band count must depend on the canvas alone. If it were derived from
    /// the core count, the same figure would render differently on a different
    /// machine - the AA and resampling differences above are small, but they
    /// are not nothing, and reproducibility is the point of the golden suite.
    #[test]
    fn band_count_is_machine_independent() {
        let heavy = (2000u32, 1500u32, 500_000u64);
        let expected = band_count(heavy.0, heavy.1, heavy.2);
        assert!(expected > 1);
        // Re-derive it with different numbers of threads; nothing may change.
        for threads in [1usize, 3, 32] {
            let got = parallel::with_threads(threads, || band_count(heavy.0, heavy.1, heavy.2));
            assert_eq!(got, expected, "band count changed with {threads} threads");
        }
    }

    /// The band decomposition is fixed, so a banded render must be repeatable
    /// byte for byte - the golden suite compares whole PNG files.
    #[test]
    fn banded_render_is_deterministic() {
        let scene = mixed_scene();
        let a = render_pixmap_banded(&scene, 2.0, false, Some(16)).unwrap();
        for _ in 0..4 {
            let b = render_pixmap_banded(&scene, 2.0, false, Some(16)).unwrap();
            assert_eq!(a.data(), b.data(), "banded render is not deterministic");
        }
    }

    /// tiny-skia aborts the process on coordinates it cannot hold.
    #[test]
    fn shapes_out_of_reach_are_errors() {
        let path = |geometry, stroke| {
            Node::Path(PathNode {
                geometry,
                fill: Some(Color::BLACK),
                fill_rule: FillRule::NonZero,
                stroke,
            })
        };
        let bar = |x: f64| Rect::new(0.0, 0.0, 10.0, x).to_path(0.1);
        let mut clipped = Group::new();
        clipped.clip = Some(ClipPath::rect(Rect::new(0.0, 0.0, 9.0, 1e12)));
        let mut turned = Group::new();
        turned.transform = Affine::translate((0.0, -1e12));
        turned.children = vec![path(bar(1.0), None)];
        let markers = MarkerNode {
            marker: marker_path(),
            fill: Some(Color::BLACK),
            fill_rule: FillRule::NonZero,
            stroke: None,
            positions: vec![Point::ORIGIN, Point::new(-1e10, 0.0)],
            colors: None,
        };
        let pen = crate::scene::Stroke::new(Color::BLACK, 1e9);
        for node in [
            path(bar(1e10), None),
            path(bar(1.0), Some(pen)),
            Node::Group(clipped),
            Node::Group(turned),
            Node::Markers(markers),
        ] {
            let mut scene = Scene::new(Size::new(40.0, 30.0));
            scene.nodes.push(node);
            assert!(render_pixmap(&scene, 2.0, false).is_err());
        }
        // As far as anything may reach.
        let mut scene = Scene::new(Size::new(40.0, 30.0));
        scene.nodes.push(path(bar(MAX_REACH), None));
        assert!(render_pixmap(&scene, 1.0, false).is_ok());
    }

    /// tiny-skia draws nothing for a line with over a million dashes.
    #[test]
    fn lines_with_too_many_dashes_are_solid() {
        let ink = |pm: &Pixmap| {
            pm.data()
                .as_chunks::<4>()
                .0
                .iter()
                .filter(|p| p[0] != 255)
                .count()
        };
        let zigzag = (0..200_000).map(|i| Point::new(20.0, if i % 2 == 0 { 0.0 } else { 30.0 }));
        let mut stroke = crate::scene::Stroke::new(Color::BLACK, 2.0);
        stroke.dash = Some(vec![1.0, 1.0]);
        let line = PathNode {
            geometry: crate::geometry::polyline(zigzag, false),
            fill: None,
            fill_rule: FillRule::NonZero,
            stroke: Some(stroke),
        };
        let mut scene = Scene::new(Size::new(40.0, 30.0));
        scene.push(line);
        assert!(ink(&render_pixmap(&scene, 1.0, false).unwrap()) > 0);
    }

    /// Ordinary figures must keep the exact single-pass path: banding trades a
    /// little antialiasing fidelity for speed, and there is nothing to win on a
    /// raster that takes a millisecond.
    #[test]
    fn small_figures_are_not_banded() {
        // A typical single-panel figure at 200 dpi: ~1 Mpx, a few hundred
        // primitives.
        assert_eq!(
            band_count(1000, 722, 400),
            1,
            "typical figure must not band"
        );
        assert_eq!(band_count(1556, 1167, 5_000), 1, "golden-sized figure");
        // Too small to matter however busy it is.
        assert_eq!(band_count(300, 200, 10_000_000), 1, "tiny canvas");
        // A big, busy raster is what banding is for.
        assert!(
            band_count(2000, 1500, 500_000) > 1,
            "a heavy raster must band"
        );
    }

    /// A few distinct frames -> a valid 89a GIF with the canvas size of frame 0,
    /// one Graphic Control Extension per frame, and a NETSCAPE loop block iff
    /// `infinite`. (0x21F904 is unambiguous as a GCE introducer + block size.)
    #[test]
    fn render_gif_structure() {
        let frames: Vec<Scene> = (0..4).map(frame_scene).collect();
        let refs: Vec<&Scene> = frames.iter().collect();

        let looping = render_gif(&refs, 1.0, 5, true).unwrap();
        assert_eq!(&looping[..6], b"GIF89a");
        let w = u16::from_le_bytes([looping[6], looping[7]]);
        let h = u16::from_le_bytes([looping[8], looping[9]]);
        assert_eq!((w, h), (40, 30), "canvas = frame 0 size at scale 1.0");
        let gce = looping.windows(3).filter(|w| w == b"\x21\xf9\x04").count();
        assert_eq!(gce, 4, "one Graphic Control Extension per frame");
        assert!(
            looping.windows(11).any(|w| w == b"NETSCAPE2.0"),
            "infinite loop must emit a NETSCAPE2.0 application extension"
        );

        let once = render_gif(&refs, 1.0, 5, false).unwrap();
        assert!(
            !once.windows(11).any(|w| w == b"NETSCAPE2.0"),
            "play-once must not emit a loop block"
        );
    }

    /// A few frames -> a valid APNG: PNG signature, an `acTL` recording the
    /// frame count and play count, and one frame chunk-group per frame
    /// (frame 0 = `IDAT`, the rest = `fdAT`).
    #[test]
    fn render_apng_structure() {
        let frames: Vec<Scene> = (0..3).map(frame_scene).collect();
        let refs: Vec<&Scene> = frames.iter().collect();
        let png = render_apng(&refs, 96.0, 1, 20, true).unwrap();
        assert_eq!(&png[..8], b"\x89PNG\r\n\x1a\n");

        // Walk the chunk stream: [len:4][type:4][data:len][crc:4].
        let (mut i, mut actl, mut idat, mut fdat, mut fctl) = (8usize, None, 0, 0, 0);
        while i + 8 <= png.len() {
            let len = u32::from_be_bytes(png[i..i + 4].try_into().unwrap()) as usize;
            let typ = &png[i + 4..i + 8];
            match typ {
                b"acTL" => {
                    let d = &png[i + 8..i + 16];
                    actl = Some((
                        u32::from_be_bytes(d[0..4].try_into().unwrap()),
                        u32::from_be_bytes(d[4..8].try_into().unwrap()),
                    ));
                }
                b"IDAT" => idat += 1,
                b"fdAT" => fdat += 1,
                b"fcTL" => fctl += 1,
                _ => {}
            }
            i += 12 + len;
        }
        assert_eq!(actl, Some((3, 0)), "acTL: 3 frames, num_plays=0 (infinite)");
        assert_eq!(fctl, 3, "one fcTL per frame");
        assert_eq!(idat, 1, "frame 0 is encoded as IDAT");
        assert_eq!(fdat, 2, "frames 1..n are encoded as fdAT");
    }

    /// A small scene whose content depends on `i`, for animation tests.
    fn frame_scene(i: u32) -> Scene {
        let mut scene = Scene::new(Size::new(40.0, 30.0));
        scene.push(Node::Path(PathNode {
            geometry: Circle::new((6.0 + i as f64 * 8.0, 15.0), 4.0).to_path(0.05),
            fill: Some(Color::rgb(20, 120, 200)),
            fill_rule: FillRule::NonZero,
            stroke: None,
        }));
        scene
    }
}
