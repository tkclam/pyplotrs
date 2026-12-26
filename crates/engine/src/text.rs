//! Text shaping with rustybuzz into [`crate::scene::GlyphRun`]s, which every
//! backend draws identically.

use crate::bidi;
use crate::fonts::LazyFont;
use crate::scene::{FontData, GlyphRun, PositionedGlyph, TextNode};
use kurbo::{BezPath, Point, Vec2};
use rustybuzz::{Direction, Face, UnicodeBuffer};
use skrifa::instance::Size as GlyphSize;
use skrifa::outline::OutlinePen;
use skrifa::{FontRef, GlyphId, MetadataProvider};
use std::collections::HashMap;
use std::sync::{Arc, Mutex, OnceLock};

/// Characters in `text` that `font` has no glyph for (they would draw as
/// `.notdef` boxes).
pub fn missing_glyphs(font: &FontData, text: &str) -> Vec<char> {
    // A face that will not parse covers nothing.
    let face = Face::from_slice(&font.data, font.index);
    let has = |ch| face.as_ref().is_some_and(|f| f.glyph_index(ch).is_some());
    let mut out = Vec::new();
    for ch in text.chars() {
        // Whitespace legitimately has no outline. Other control characters have
        // no meaning in a label.
        let drawn = match ch {
            '\t' | '\n' | '\r' => true,
            _ => !ch.is_control() && (ch.is_whitespace() || has(ch)),
        };
        if !drawn && !out.contains(&ch) {
            out.push(ch);
        }
    }
    out
}

/// Whether `font` can draw every (visible) character of `text`.
fn covers(font: &FontData, text: &str) -> bool {
    missing_glyphs(font, text).is_empty()
}

/// The plain character a superscript or subscript one is a small copy of, and
/// how far it is lowered, in em.
fn script_base(c: char) -> Option<(char, f32)> {
    const RAISED: (&str, &str) = ("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ", "0123456789+−=()ni");
    const LOWERED: (&str, &str) = (
        "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₕₖₗₘₙₚₛₜᵢⱼᵣᵤᵥ",
        "0123456789+−=()aeoxhklmnpstijruv",
    );
    [(RAISED, -0.29), (LOWERED, 0.12)]
        .iter()
        .find_map(|((from, to), shift)| {
            let i = from.chars().position(|f| f == c)?;
            Some((to.chars().nth(i)?, *shift))
        })
}

/// Size of a synthesized superscript or subscript, in em.
const SCRIPT_SIZE: f32 = 0.6;

/// Whether `c` is a superscript or subscript `font` lacks but has the plain
/// character for.
pub fn makes_script(font: &FontData, c: char) -> bool {
    script_base(c).is_some_and(|(base, _)| {
        !covers(font, c.encode_utf8(&mut [0; 4])) && covers(font, base.encode_utf8(&mut [0; 4]))
    })
}

/// Shape a stretch of `text` in `font`. Where the font lacks a superscript or
/// subscript (Arial has no `₂`), all of them are small copies of its plain
/// characters: those of another font would stand out.
fn shape_part(font: &FontData, text: &str, size: f32, rtl: bool, runs: &mut Vec<GlyphRun>) {
    if text.is_ascii() || !text.chars().any(|c| makes_script(font, c)) {
        runs.push(shape_text(font, text, size, rtl));
        return;
    }
    let shift = |c: char| script_base(c).map(|(_, shift)| shift);
    let chars: Vec<char> = text.chars().collect();
    let mut parts: Vec<GlyphRun> = (chars.chunk_by(|a, b| shift(*a) == shift(*b)))
        .map(|part| {
            let Some(shift) = shift(part[0]) else {
                return shape_text(font, &String::from_iter(part), size, rtl);
            };
            let plain: String = (part.iter().filter_map(|c| script_base(*c)))
                .map(|(base, _)| base)
                .collect();
            let mut run = shape_text(font, &plain, SCRIPT_SIZE * size, false);
            run.glyphs.iter_mut().for_each(|g| g.y += shift * size);
            run
        })
        .collect();
    if rtl {
        parts.reverse();
    }
    runs.append(&mut parts);
}

/// Cut `text` where the face changes: each character goes to `primary` or the
/// first fallback that has it, and to `primary` when none does.
fn split_by_face<'a>(
    primary: &'a FontData,
    fallbacks: &'a [LazyFont],
    text: &'a str,
) -> Vec<(&'a FontData, &'a str)> {
    if covers(primary, text) {
        return vec![(primary, text)];
    }
    let mut out: Vec<(&FontData, &str)> = Vec::new();
    let mut start = 0;
    let mut current: Option<&FontData> = None;
    for (i, ch) in text.char_indices() {
        // Spaces, joiners and variation selectors stay in the run they are in
        // rather than splitting it.
        let invisible = matches!(ch, '\u{200B}'..='\u{200F}' | '\u{FE00}'..='\u{FE0F}');
        if ch.is_whitespace() || ch.is_control() || invisible {
            continue;
        }
        let one = &text[i..i + ch.len_utf8()];
        let has = |f: &&FontData| covers(f, one) || makes_script(f, ch);
        let others = fallbacks.iter().filter_map(|f| f.as_ref());
        let face = (std::iter::once(primary).chain(others))
            .find(has)
            .unwrap_or(primary);
        match current {
            Some(f) if f.key() != face.key() => {
                out.push((f, &text[start..i]));
                start = i;
            }
            _ => {}
        }
        current = Some(face);
    }
    out.push((current.unwrap_or(primary), &text[start..]));
    out
}

/// Shape `text` into runs in drawing order, one per change of face or direction.
/// Neighboring characters on the same face shape together, so kerning is kept.
/// Glyph positions are relative to the left end of the text across runs. `rtl`
/// says whether the label as a whole reads from right to left.
pub fn shape_with_fallback(
    primary: &FontData,
    fallbacks: &[LazyFont],
    text: &str,
    size: f32,
    rtl: bool,
) -> Vec<GlyphRun> {
    let mut runs = Vec::new();
    let mut cursor = 0.0f32;
    for (range, rtl) in bidi::visual_runs(text, rtl) {
        let mut parts = split_by_face(primary, fallbacks, &text[range]);
        if rtl {
            parts.reverse();
        }
        for (font, part) in parts {
            let first = runs.len();
            shape_part(font, part, size, rtl, &mut runs);
            // Positions are global, but `source_text` and clusters stay per run: PDF
            // and SVG map each run's glyphs back to its own text.
            for run in &mut runs[first..] {
                for g in &mut run.glyphs {
                    g.x += cursor;
                }
                cursor += run_width(run);
            }
        }
    }
    runs
}

/// Shape `text`, which runs in one direction, at `size` points. Glyphs come out
/// in drawing order, left to right, at positions scaled to `size`.
pub fn shape_text(font: &FontData, text: &str, size: f32, rtl: bool) -> GlyphRun {
    let face = Face::from_slice(&font.data, font.index).expect("invalid font data");
    let units_per_em = face.units_per_em() as f32;
    let scale = size / units_per_em;

    let mut buffer = UnicodeBuffer::new();
    buffer.push_str(text);
    buffer.set_direction(if rtl {
        Direction::RightToLeft
    } else {
        Direction::LeftToRight
    });
    buffer.guess_segment_properties();

    let glyph_buffer = rustybuzz::shape(&face, &[], buffer);

    let mut glyphs = Vec::new();
    let mut cursor_x: f32 = 0.0;
    let mut cursor_y: f32 = 0.0;
    for (info, pos) in glyph_buffer
        .glyph_infos()
        .iter()
        .zip(glyph_buffer.glyph_positions())
    {
        // Fonts measure y upward, the scene downward.
        let x = cursor_x + pos.x_offset as f32 * scale;
        let y = cursor_y - pos.y_offset as f32 * scale;
        let advance = pos.x_advance as f32 * scale;
        glyphs.push(PositionedGlyph {
            glyph_id: info.glyph_id as u16,
            x,
            y,
            advance,
            cluster: info.cluster,
        });
        cursor_x += advance;
        cursor_y -= pos.y_advance as f32 * scale;
    }

    GlyphRun {
        font: font.clone(),
        size,
        glyphs,
        source_text: text.to_string(),
    }
}

/// Total horizontal advance of a shaped run, in points.
pub fn run_width(run: &GlyphRun) -> f32 {
    run.glyphs.iter().map(|g| g.advance).sum()
}

/// Vertical metrics at a size, in points. `ascent` and `descent` are positive
/// magnitudes; decoration offsets are y-down from the baseline (underline
/// positive, strikeout negative).
#[derive(Debug, Clone, Copy)]
pub struct VMetrics {
    /// Distance from baseline up to the top of the ascenders (positive).
    pub ascent: f32,
    /// Distance from baseline down to the bottom of the descenders (positive).
    pub descent: f32,
    /// Baseline-relative y of the underline rule, y-down (so, positive).
    pub underline_offset: f32,
    pub underline_thickness: f32,
    /// Baseline-relative y of the strikeout rule, y-down (so, negative).
    pub strikeout_offset: f32,
    pub strikeout_thickness: f32,
}

/// Unscaled header metrics, in font units and the font's y-up convention.
#[derive(Clone, Copy)]
struct RawVMetrics {
    units_per_em: f32,
    ascender: f32,
    descender: f32,
    underline_position: f32,
    underline_thickness: f32,
    strikeout_position: f32,
    strikeout_thickness: f32,
}

/// Process-wide cache of [`RawVMetrics`] by font buffer. Entries hold the
/// `Arc` so a freed buffer's address can never be reused as a stale key.
type RawVMetricsCache = Mutex<HashMap<usize, (Arc<Vec<u8>>, RawVMetrics)>>;

/// Entries kept before the cache is cleared. A figure uses a handful of faces;
/// clearing wholesale bounds memory if fonts keep being reloaded.
const MAX_VMETRICS_ENTRIES: usize = 64;

fn raw_vmetrics_cache() -> &'static RawVMetricsCache {
    static CACHE: OnceLock<RawVMetricsCache> = OnceLock::new();
    CACHE.get_or_init(|| Mutex::new(HashMap::new()))
}

/// Vertical metrics for `font` at `size` (points). These are font-global (not
/// dependent on any particular string), so the layout engine can reserve
/// label band heights before knowing the exact text. `descent` is returned as
/// a positive magnitude.
pub fn font_vmetrics(font: &FontData, size: f32) -> VMetrics {
    let key = font.key() as usize;
    // `unwrap_or_else(|e| e.into_inner())`, not `unwrap()`: a mutex is poisoned
    // when a thread panics while holding it, and every later lock then fails -
    // so one unrelated panic anywhere would turn this memoization cache into a
    // permanently broken process. What it guards is a cache with no invariant a
    // panic could leave half-updated, so recovering the guard is strictly better
    // than propagating the poison.
    let mut cache = raw_vmetrics_cache()
        .lock()
        .unwrap_or_else(|e| e.into_inner());
    if cache.len() >= MAX_VMETRICS_ENTRIES && !cache.contains_key(&key) {
        cache.clear();
    }
    let (_, raw) = cache.entry(key).or_insert_with(|| {
        let face = Face::from_slice(&font.data, font.index).expect("invalid font data");
        let upem = face.units_per_em() as f32;
        // `post` and `OS/2` are both optional tables, and a subset face can
        // arrive without either. The fallbacks are the usual typographic
        // proportions - a rule one em-twentieth thick, sitting a tenth of an em
        // under the baseline, and a strikeout at about half the x-height - so a
        // font missing its metrics gets a plausible rule rather than one drawn
        // through the baseline at zero thickness.
        let underline = face.underline_metrics();
        let strikeout = face.strikeout_metrics();
        let raw = RawVMetrics {
            units_per_em: upem,
            ascender: face.ascender() as f32,
            descender: face.descender() as f32,
            underline_position: underline.map_or(-0.1 * upem, |m| m.position as f32),
            underline_thickness: underline.map_or(0.05 * upem, |m| m.thickness as f32),
            strikeout_position: strikeout.map_or(0.25 * upem, |m| m.position as f32),
            strikeout_thickness: strikeout.map_or(0.05 * upem, |m| m.thickness as f32),
        };
        (font.data.clone(), raw)
    });
    let scale = size / raw.units_per_em;
    VMetrics {
        ascent: raw.ascender * scale,
        descent: -raw.descender * scale,
        // Negated: the font measures both upward from the baseline, the scene
        // measures downward.
        underline_offset: -raw.underline_position * scale,
        underline_thickness: raw.underline_thickness * scale,
        strikeout_offset: -raw.strikeout_position * scale,
        strikeout_thickness: raw.strikeout_thickness * scale,
    }
}

/// The outlines of all glyphs of `text` as one path, for drawing around them.
pub fn text_outline(text: &TextNode) -> BezPath {
    let mut out = BezPath::new();
    for run in &text.runs {
        let font = FontRef::from_index(&run.font.data, run.font.index).expect("invalid font data");
        let outlines = font.outline_glyphs();
        let size = GlyphSize::new(run.size);
        for glyph in &run.glyphs {
            if let Some(outline) = outlines.get(GlyphId::from(glyph.glyph_id)) {
                let mut pen = PathPen {
                    at: text.origin.to_vec2() + Vec2::new(glyph.x.into(), glyph.y.into()),
                    path: &mut out,
                };
                let _ = outline.draw(size, &mut pen);
            }
        }
    }
    out
}

/// Collects a glyph, whose y runs up, as a path around `at`.
struct PathPen<'a> {
    at: Vec2,
    path: &'a mut BezPath,
}

impl PathPen<'_> {
    fn on_page(&self, x: f32, y: f32) -> Point {
        Point::new(f64::from(x), -f64::from(y)) + self.at
    }
}

impl OutlinePen for PathPen<'_> {
    fn move_to(&mut self, x: f32, y: f32) {
        self.path.move_to(self.on_page(x, y));
    }
    fn line_to(&mut self, x: f32, y: f32) {
        self.path.line_to(self.on_page(x, y));
    }
    fn quad_to(&mut self, cx: f32, cy: f32, x: f32, y: f32) {
        self.path.quad_to(self.on_page(cx, cy), self.on_page(x, y));
    }
    fn curve_to(&mut self, ax: f32, ay: f32, bx: f32, by: f32, x: f32, y: f32) {
        let (a, b) = (self.on_page(ax, ay), self.on_page(bx, by));
        self.path.curve_to(a, b, self.on_page(x, y));
    }
    fn close(&mut self) {
        self.path.close_path();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn scripts_the_font_lacks_are_made_from_its_own_digits() {
        let font = FontData::from_bytes(liberation(), 0);
        assert!(makes_script(&font, '⁻') && !makes_script(&font, '²'));
        let stix = || Some(FontData::from_bytes(crate::fonts::STIX_MATH.to_vec(), 0));
        let runs = shape_with_fallback(&font, &[LazyFont::new(stix)], "H₂O m⁻²", 10.0, false);
        assert!(runs.iter().all(|r| r.font.key() == font.key()));
        let text: Vec<&str> = runs.iter().map(|r| &r.source_text[..]).collect();
        assert_eq!(text, ["H", "2", "O m", "−2"]);
        assert!(runs[1].glyphs[0].y > 0.0 && runs[3].glyphs[0].y < 0.0);
        assert!(runs[1].size < runs[0].size);
        let xs: Vec<f32> = runs.iter().map(|r| r.glyphs[0].x).collect();
        assert!(xs.is_sorted(), "{xs:?}");
    }

    /// The bundled Liberation Sans, so the parse in `font_vmetrics` succeeds.
    fn liberation() -> Vec<u8> {
        crate::fonts::LIBERATION_REGULAR.to_vec()
    }

    #[test]
    fn the_vmetrics_cache_does_not_grow_without_bound() {
        // Every iteration builds a *fresh* `Arc` over the same bytes, which is
        // exactly what `set_sans_serif` causes: it clears the body-font cache,
        // so the next resolve allocates a new buffer at a new address, which is
        // a new key. Before the bound, each one retained a full copy of the
        // font file forever - 0.44 MB a time, 132 MB over 300 figures.
        let bytes = liberation();
        for _ in 0..(MAX_VMETRICS_ENTRIES * 4) {
            let font = FontData::from_bytes(bytes.clone(), 0);
            let m = font_vmetrics(&font, 12.0);
            assert!(
                m.ascent > 0.0,
                "metrics should still be correct after a clear"
            );
        }
        let entries = raw_vmetrics_cache()
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .len();
        assert!(
            entries <= MAX_VMETRICS_ENTRIES,
            "cache holds {entries} entries, above the {MAX_VMETRICS_ENTRIES} ceiling"
        );
    }

    #[test]
    fn repeated_lookups_of_one_font_reuse_its_entry() {
        // The cache has to still *work*: the common case is one `Arc` asked for
        // metrics once per label band, many times per figure.
        //
        // Asserted as key presence rather than as a count. The cache is
        // process-global and `cargo test` runs these concurrently, so any
        // arithmetic on `len()` races with the bound test clearing the map.
        let font = FontData::from_bytes(liberation(), 0);
        let key = font.key() as usize;
        let first = font_vmetrics(&font, 10.0);
        assert!(
            raw_vmetrics_cache()
                .lock()
                .unwrap_or_else(|e| e.into_inner())
                .contains_key(&key),
            "the first lookup did not populate the cache"
        );
        for _ in 0..50 {
            let m = font_vmetrics(&font, 10.0);
            assert_eq!(m.ascent, first.ascent, "a cached lookup changed the answer");
            assert_eq!(m.descent, first.descent);
        }
    }

    #[test]
    fn metrics_scale_linearly_with_size() {
        let font = FontData::from_bytes(liberation(), 0);
        let a = font_vmetrics(&font, 10.0);
        let b = font_vmetrics(&font, 20.0);
        assert!((b.ascent - a.ascent * 2.0).abs() < 1e-3);
        assert!((b.descent - a.descent * 2.0).abs() < 1e-3);
        assert!((b.underline_offset - a.underline_offset * 2.0).abs() < 1e-3);
        assert!((b.strikeout_offset - a.strikeout_offset * 2.0).abs() < 1e-3);
    }

    /// The decoration rules are reported in *scene* coordinates (y-down), which
    /// is the sign flip a caller would otherwise get wrong: an underline sits
    /// below the baseline (positive) and a strikeout above it (negative). Both
    /// must land inside the line's own band, not out past the descenders.
    #[test]
    fn decoration_rules_sit_on_the_right_side_of_the_baseline() {
        let font = FontData::from_bytes(liberation(), 0);
        let m = font_vmetrics(&font, 12.0);
        assert!(
            m.underline_offset > 0.0 && m.underline_offset < m.descent,
            "underline at {} should sit below the baseline, above the descender {}",
            m.underline_offset,
            m.descent
        );
        assert!(
            m.strikeout_offset < 0.0 && -m.strikeout_offset < m.ascent,
            "strikeout at {} should cross above the baseline, below the ascender {}",
            m.strikeout_offset,
            m.ascent
        );
        assert!(m.underline_thickness > 0.0 && m.strikeout_thickness > 0.0);
    }
}
