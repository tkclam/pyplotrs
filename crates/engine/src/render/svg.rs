//! Renders a scene to SVG. Text is real `<text>` with the fonts embedded as
//! base64 `@font-face` rules; groups become `<g>` and images embedded PNGs.

use crate::resample;
use crate::scene::{
    Color, FillRule, FontData, GlyphRun, Group, ImageNode, MarkerNode, Node, PathNode, Scene,
    TextNode,
};
use base64::Engine;
use kurbo::{Affine, PathEl};
use skrifa::{FontRef, MetadataProvider, attribute::Style, string::StringId};
use std::fmt::Write as _;

fn fmt_num(v: f64) -> String {
    format!("{v:.3}")
}

fn color_hex(c: Color) -> String {
    format!("#{:02x}{:02x}{:02x}", c.r, c.g, c.b)
}

/// Emit an `opacity="..."` fragment if `a < 255`, else nothing.
fn opacity_attr(a: u8) -> String {
    if a == 255 {
        String::new()
    } else {
        format!(r#" opacity="{:.3}""#, a as f64 / 255.0)
    }
}

// Writes numbers straight into the destination buffer via `write!`'s `{:.3}`
// precision spec rather than through `fmt_num`, which would heap-allocate a
// throwaway `String` per coordinate - the dominant cost for large paths and
// scatters (one path element or `<use>` per point).
fn path_data(path: &kurbo::BezPath) -> String {
    let mut d = String::new();
    for el in path.elements() {
        match *el {
            PathEl::MoveTo(p) => write!(d, "M{:.3} {:.3} ", p.x, p.y).unwrap(),
            PathEl::LineTo(p) => write!(d, "L{:.3} {:.3} ", p.x, p.y).unwrap(),
            PathEl::QuadTo(p1, p2) => {
                write!(d, "Q{:.3} {:.3} {:.3} {:.3} ", p1.x, p1.y, p2.x, p2.y).unwrap()
            }
            PathEl::CurveTo(p1, p2, p3) => write!(
                d,
                "C{:.3} {:.3} {:.3} {:.3} {:.3} {:.3} ",
                p1.x, p1.y, p2.x, p2.y, p3.x, p3.y
            )
            .unwrap(),
            PathEl::ClosePath => d.push_str("Z "),
        }
    }
    d.trim_end().to_string()
}

/// Escape text for XML. A character no XML document may hold, such as most
/// control characters, becomes U+FFFD, so that the count stays the same.
fn escape_xml(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\0'..='\x08' | '\x0b' | '\x0c' | '\x0e'..='\x1f' | '\u{fffe}' | '\u{ffff}' => {
                out.push('\u{fffd}')
            }
            _ => out.push(c),
        }
    }
    out
}

/// Encode raw RGBA8 pixels as a PNG byte stream (for `<image>` embedding).
fn rgba_to_png(rgba: &[u8], width: u32, height: u32) -> Vec<u8> {
    let mut out = Vec::new();
    {
        let mut encoder = png::Encoder::new(&mut out, width, height);
        encoder.set_color(png::ColorType::Rgba);
        encoder.set_depth(png::BitDepth::Eight);
        let mut writer = encoder.write_header().expect("png header");
        writer.write_image_data(rgba).expect("png data");
    }
    out
}

/// How each embedded font is referred to: the `<text>` attributes that select it.
type FontTable = Vec<(*const Vec<u8>, String)>;

/// The family, weight and slant a font gives itself.
fn describe(font: &FontData) -> (String, f32, bool) {
    let font = FontRef::from_index(&font.data, font.index).expect("invalid font data");
    let name = |id| font.localized_strings(id).english_or_first();
    let family: String = name(StringId::TYPOGRAPHIC_FAMILY_NAME)
        .or_else(|| name(StringId::FAMILY_NAME))
        .into_iter()
        .flat_map(|s| s.chars().collect::<Vec<_>>())
        .filter(|c| c.is_alphanumeric() || " -_.".contains(*c)) // safe in CSS and XML
        .collect();
    let at = font.attributes();
    (family, at.weight.value(), at.style != Style::Normal)
}

/// Embed the fonts `nodes` use. Each is declared under its real family, weight
/// and style, so a program that ignores embedded fonts (Inkscape, Illustrator)
/// picks the installed one.
fn collect_fonts(nodes: &[Node], table: &mut FontTable, css: &mut String) {
    for node in nodes {
        match node {
            Node::Text(text) => {
                for run in &text.runs {
                    let key = run.font.key();
                    if !table.iter().any(|(k, _)| *k == key) {
                        let (family, weight, italic) = describe(&run.font);
                        let style = if italic { "italic" } else { "normal" };
                        let attrs = |family: &str| {
                            format!(
                                r#"font-family="'{family}', Arial, 'Liberation Sans', sans-serif" font-weight="{weight}" font-style="{style}""#
                            )
                        };
                        let mut family = family;
                        while family.is_empty() || table.iter().any(|(_, a)| *a == attrs(&family)) {
                            family.push_str(" embedded"); // two fonts with one name
                        }
                        let b64 = base64::engine::general_purpose::STANDARD.encode(&*run.font.data);
                        writeln!(
                            css,
                            "@font-face{{font-family:'{family}';font-weight:{weight};font-style:{style};src:url(data:font/ttf;base64,{b64}) format('truetype');}}"
                        )
                        .unwrap();
                        table.push((key, attrs(&family)));
                    }
                }
            }
            Node::Group(g) => collect_fonts(&g.children, table, css),
            Node::Path(_) | Node::Image(_) | Node::Markers(_) => {}
        }
    }
}

/// Where each character of a run's text goes, relative to the run's origin. SVG
/// positions characters, not glyphs, and the two differ in number for ligatures
/// and combining marks.
fn char_positions(run: &GlyphRun) -> Vec<(f32, f32)> {
    let text = &run.source_text;
    let clusters: Vec<_> = run.glyphs.chunk_by(|a, b| a.cluster == b.cluster).collect();
    let mut out = Vec::with_capacity(text.len());
    for (k, cluster) in clusters.iter().enumerate() {
        let start = cluster[0].cluster as usize;
        let next = clusters.get(k + 1).map(|c| c[0].cluster as usize);
        let end = next.unwrap_or(text.len()).max(start);
        let chars = text[start..end].chars().count();
        let first = cluster[0];
        out.extend((0..chars).map(|i| match cluster.get(i) {
            Some(g) if cluster.len() >= chars => (g.x, g.y),
            // More characters than glyphs: they share the width of the ligature.
            _ => (first.x + first.advance * i as f32 / chars as f32, first.y),
        }));
    }
    out
}

/// Stands for the document's own prefix in an id until its content is known.
/// Never part of a text, as XML does not allow it.
const PREFIX: char = '\u{1}';

/// SVG serialization state for one document.
struct SvgWriter<'a> {
    fonts: &'a FontTable,
    body: String,
    /// Extra `<defs>` content (clip-path and marker definitions) emitted as we
    /// recurse.
    defs: String,
    clip_counter: usize,
    marker_counter: usize,
    /// Resolution embedded images are resampled to, in pixels per inch.
    ppi: f64,
    /// Linear part of the transform accumulated down the group stack. Groups
    /// emit their own `transform` attribute rather than baking it into
    /// coordinates, so this is not needed to *place* anything - only to size
    /// the pixel grid an image is resampled onto (see `render_image`).
    transform: Affine,
}

impl SvgWriter<'_> {
    fn font_attrs(&self, key: *const Vec<u8>) -> &str {
        let font = self.fonts.iter().find(|(k, _)| *k == key);
        font.map_or("", |(_, attrs)| attrs)
    }

    fn render_path(&mut self, p: &PathNode) {
        let d = path_data(&p.geometry);
        let fill = match p.fill {
            Some(c) => color_hex(c),
            None => "none".to_string(),
        };
        write!(self.body, r#"<path d="{d}" fill="{fill}""#).unwrap();
        if let Some(c) = p.fill {
            self.body.push_str(&opacity_attr_named("fill-opacity", c.a));
        }
        if matches!(p.fill_rule, FillRule::EvenOdd) {
            self.body.push_str(r#" fill-rule="evenodd""#);
        }
        if let Some(stroke) = &p.stroke {
            write!(
                self.body,
                r#" stroke="{}" stroke-width="{}""#,
                color_hex(stroke.color),
                fmt_num(stroke.width)
            )
            .unwrap();
            self.body
                .push_str(&opacity_attr_named("stroke-opacity", stroke.color.a));
            match stroke.cap {
                crate::scene::LineCap::Round => self.body.push_str(r#" stroke-linecap="round""#),
                crate::scene::LineCap::Square => self.body.push_str(r#" stroke-linecap="square""#),
                crate::scene::LineCap::Butt => {}
            }
            match stroke.join {
                crate::scene::LineJoin::Round => self.body.push_str(r#" stroke-linejoin="round""#),
                crate::scene::LineJoin::Bevel => self.body.push_str(r#" stroke-linejoin="bevel""#),
                crate::scene::LineJoin::Miter => {}
            }
            if let Some(dash) = &stroke.dash {
                let dashes: Vec<String> = dash.iter().map(|d| fmt_num(*d as f64)).collect();
                write!(self.body, r#" stroke-dasharray="{}""#, dashes.join(",")).unwrap();
            }
        } else {
            self.body.push_str(r#" stroke="none""#);
        }
        writeln!(self.body, "/>").unwrap();
    }

    /// One `<text>` per run with an `x` per character, so glyphs sit where the
    /// shaper put them even if a viewer substitutes the font. `xml:space="preserve"`
    /// keeps repeated spaces.
    fn render_text(&mut self, t: &TextNode) {
        for run in &t.runs {
            if run.glyphs.is_empty() {
                continue;
            }
            let font = self.font_attrs(run.font.key()).to_string();
            let mut xs = String::new();
            let mut ys = String::new();
            for (i, (x, y)) in char_positions(run).into_iter().enumerate() {
                if i > 0 {
                    xs.push(' ');
                    ys.push(' ');
                }
                write!(xs, "{:.3}", t.origin.x + f64::from(x)).unwrap();
                write!(ys, "{:.3}", t.origin.y + f64::from(y)).unwrap();
            }
            writeln!(
                self.body,
                r#"<text x="{}" y="{}" {} font-size="{}" fill="{}"{} xml:space="preserve">{}</text>"#,
                xs,
                ys,
                font,
                run.size,
                color_hex(t.color),
                opacity_attr(t.color.a),
                escape_xml(&run.source_text)
            )
            .unwrap();
        }
    }

    fn render_markers(&mut self, m: &MarkerNode) {
        if m.positions.is_empty() {
            return;
        }
        // Define the marker outline once in <defs>, then place it with a <use>
        // per point: the SVG stays small and every marker is still a real,
        // editable shape (not flattened pixels).
        let id = format!("{PREFIX}m{}", self.marker_counter);
        self.marker_counter += 1;
        writeln!(
            self.defs,
            r#"<path id="{id}" d="{}"/>"#,
            path_data(&m.marker)
        )
        .unwrap();

        // A wrapping <g> carries the shared paint; the <use> children inherit
        // it, so the fill/stroke is described once for the whole scatter.
        let mut attrs = String::new();
        match (m.fill, &m.colors) {
            // Every marker has its own. An opacity here would reach the opaque ones.
            (_, Some(_)) => {}
            (Some(c), None) => {
                write!(attrs, r#" fill="{}""#, color_hex(c)).unwrap();
                attrs.push_str(&opacity_attr_named("fill-opacity", c.a));
            }
            (None, None) => attrs.push_str(r#" fill="none""#),
        }
        if matches!(m.fill_rule, FillRule::EvenOdd) {
            attrs.push_str(r#" fill-rule="evenodd""#);
        }
        if let Some(stroke) = &m.stroke {
            write!(
                attrs,
                r#" stroke="{}" stroke-width="{}""#,
                color_hex(stroke.color),
                fmt_num(stroke.width)
            )
            .unwrap();
            attrs.push_str(&opacity_attr_named("stroke-opacity", stroke.color.a));
            match stroke.cap {
                crate::scene::LineCap::Round => attrs.push_str(r#" stroke-linecap="round""#),
                crate::scene::LineCap::Square => attrs.push_str(r#" stroke-linecap="square""#),
                crate::scene::LineCap::Butt => {}
            }
            match stroke.join {
                crate::scene::LineJoin::Round => attrs.push_str(r#" stroke-linejoin="round""#),
                crate::scene::LineJoin::Bevel => attrs.push_str(r#" stroke-linejoin="bevel""#),
                crate::scene::LineJoin::Miter => {}
            }
        } else {
            attrs.push_str(r#" stroke="none""#);
        }
        writeln!(self.body, "<g{attrs}>").unwrap();
        match &m.colors {
            // Colormapped scatter: each <use> has its own point color (the shared
            // <path>/edge are still defined once).
            Some(colors) => {
                for (pos, c) in m.positions.iter().zip(colors) {
                    writeln!(
                        self.body,
                        r##"<use xlink:href="#{id}" x="{:.3}" y="{:.3}" fill="#{:02x}{:02x}{:02x}"{}/>"##,
                        pos.x,
                        pos.y,
                        c.r,
                        c.g,
                        c.b,
                        opacity_attr_named("fill-opacity", c.a),
                    )
                    .unwrap();
                }
            }
            None => {
                for pos in &m.positions {
                    writeln!(
                        self.body,
                        r##"<use xlink:href="#{id}" x="{:.3}" y="{:.3}"/>"##,
                        pos.x, pos.y
                    )
                    .unwrap();
                }
            }
        }
        self.body.push_str("</g>\n");
    }

    fn render_image(&mut self, im: &ImageNode) {
        // Resampled per axis first (see [`resample`]): `<image>` has one smoothing
        // mode for both axes. The rect is re-normalized since negative sizes are
        // invalid SVG.
        let rect = im.rect.abs();
        let (ex, ey) = resample::device_extent(rect, self.transform);
        let grid = im.data.vector_grid(ex, ey, self.ppi);
        let resampled = grid.map(|(w, h)| im.data.resampled_to(w, h));
        let data = resampled.as_ref().unwrap_or(&im.data);
        let png = rgba_to_png(&data.rgba, data.width, data.height);
        let b64 = base64::engine::general_purpose::STANDARD.encode(&png);
        writeln!(
            self.body,
            r#"<image x="{}" y="{}" width="{}" height="{}" preserveAspectRatio="none"{} xlink:href="data:image/png;base64,{}"/>"#,
            fmt_num(rect.x0),
            fmt_num(rect.y0),
            fmt_num(rect.width()),
            fmt_num(rect.height()),
            // Keeps the viewer from blending classes either.
            if im.data.nearest {
                r#" style="image-rendering:pixelated""#
            } else {
                ""
            },
            b64
        )
        .unwrap();
    }

    fn render_group(&mut self, g: &Group) {
        let mut attrs = String::new();
        if g.transform != Affine::IDENTITY {
            let [a, b, c, d, e, f] = g.transform.as_coeffs();
            write!(
                attrs,
                r#" transform="matrix({},{},{},{},{},{})""#,
                fmt_num(a),
                fmt_num(b),
                fmt_num(c),
                fmt_num(d),
                fmt_num(e),
                fmt_num(f)
            )
            .unwrap();
        }
        if g.opacity < 1.0 {
            write!(attrs, r#" opacity="{:.3}""#, g.opacity).unwrap();
        }
        if let Some(clip) = &g.clip {
            let id = format!("{PREFIX}clip{}", self.clip_counter);
            self.clip_counter += 1;
            let rule = if matches!(clip.rule, FillRule::EvenOdd) {
                r#" clip-rule="evenodd""#
            } else {
                ""
            };
            writeln!(
                self.defs,
                r#"<clipPath id="{id}" clipPathUnits="userSpaceOnUse"><path d="{}"{rule}/></clipPath>"#,
                path_data(&clip.geometry)
            )
            .unwrap();
            write!(attrs, r#" clip-path="url(#{id})""#).unwrap();
        }
        writeln!(self.body, "<g{attrs}>").unwrap();
        let outer = self.transform;
        self.transform = outer * g.transform;
        for child in &g.children {
            self.render_node(child);
        }
        self.transform = outer;
        self.body.push_str("</g>\n");
    }

    fn render_node(&mut self, node: &Node) {
        match node {
            Node::Path(p) => self.render_path(p),
            Node::Text(t) => self.render_text(t),
            Node::Image(im) => self.render_image(im),
            Node::Markers(m) => self.render_markers(m),
            Node::Group(g) => self.render_group(g),
        }
    }
}

fn opacity_attr_named(name: &str, a: u8) -> String {
    if a == 255 {
        String::new()
    } else {
        format!(r#" {name}="{:.3}""#, a as f64 / 255.0)
    }
}

/// Render `scene` to an SVG document, embedding images at `ppi` pixels per
/// inch (see [`resample::VECTOR_IMAGE_PPI`] for the default).
pub fn render_svg_at(scene: &Scene, ppi: f64) -> String {
    let w = scene.size.width;
    let h = scene.size.height;

    let mut fonts: FontTable = Vec::new();
    let mut font_face_css = String::new();
    collect_fonts(&scene.nodes, &mut fonts, &mut font_face_css);

    let mut writer = SvgWriter {
        fonts: &fonts,
        body: String::new(),
        defs: String::new(),
        clip_counter: 0,
        marker_counter: 0,
        ppi,
        transform: Affine::IDENTITY,
    };
    for node in &scene.nodes {
        writer.render_node(node);
    }
    // Ids are global in an HTML page, so two figures in one must not share any.
    let mut crc = flate2::Crc::new();
    crc.update(writer.defs.as_bytes());
    crc.update(writer.body.as_bytes());
    let prefix = format!("p{:08x}-", crc.sum());
    let body = writer.body.replace(PREFIX, &prefix);
    let defs = writer.defs.replace(PREFIX, &prefix);

    let mut out = String::new();
    // Size in `pt` (scene units are points; bare SVG lengths are CSS pixels).
    // The viewBox keeps user units 1:1 with the scene.
    writeln!(
        out,
        r#"<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{w}pt" height="{h}pt" viewBox="0 0 {w} {h}">"#
    )
    .unwrap();

    if !font_face_css.is_empty() || !defs.is_empty() {
        out.push_str("<defs>");
        if !font_face_css.is_empty() {
            write!(out, "<style>\n{font_face_css}</style>").unwrap();
        }
        out.push_str(&defs);
        out.push_str("</defs>\n");
    }

    out.push_str(&body);
    out.push_str("</svg>\n");
    out
}

/// Render `scene` to an SVG document at the default image resolution.
pub fn render_svg(scene: &Scene) -> String {
    render_svg_at(scene, resample::VECTOR_IMAGE_PPI)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn text_escapes_to_valid_xml_of_the_same_length() {
        assert_eq!(
            escape_xml("a<b&\"c\">\t\n"),
            "a&lt;b&amp;&quot;c&quot;&gt;\t\n"
        );
        assert_eq!(
            escape_xml("\0\u{b}\u{1b}\u{ffff}é"),
            "\u{fffd}\u{fffd}\u{fffd}\u{fffd}é"
        );
    }
}
