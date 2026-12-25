//! Renders a scene to SVG. Text is real `<text>`, its fonts embedded as base64
//! `@font-face` rules cut down to the characters drawn (see `webfont`); groups
//! become `<g>` and images embedded PNGs.

use super::webfont::{PlacedChar, WebFonts, placed_chars};
use crate::resample;
use crate::scene::{
    Color, FillRule, Group, ImageNode, MarkerNode, Node, PathNode, Scene, TextNode,
};
use base64::Engine;
use kurbo::{Affine, PathEl};
use std::collections::HashMap;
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

fn escape_xml(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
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

/// Give every character drawn in `nodes` a face that draws it as shaped.
fn collect_fonts(nodes: &[Node], fonts: &mut WebFonts) {
    for node in nodes {
        match node {
            Node::Text(text) => {
                for run in &text.runs {
                    for c in placed_chars(run) {
                        fonts.face(&run.font, c.ch, c.glyph);
                    }
                }
            }
            Node::Group(g) => collect_fonts(&g.children, fonts),
            Node::Path(_) | Node::Image(_) | Node::Markers(_) => {}
        }
    }
}

/// The `@font-face` rules for `fonts`, and the family name of each. Names come
/// from the file's bytes, so figures inlined in one page never swap fonts.
fn font_css(fonts: &WebFonts) -> (String, Vec<String>) {
    let mut css = String::new();
    let names = fonts.pack().map(|file| {
        let hash = (file.iter()).fold(0xcbf2_9ce4_8422_2325_u64, |h, b| {
            (h ^ *b as u64).wrapping_mul(0x100_0000_01b3)
        });
        let name = format!("Pyplotrs-{hash:016x}");
        let b64 = base64::engine::general_purpose::STANDARD.encode(&file);
        writeln!(
            css,
            "@font-face{{font-family:'{name}';src:url(data:font/woff;base64,{b64}) format('woff');}}"
        )
        .unwrap();
        name
    });
    let names = names.collect();
    (css, names)
}

/// SVG serialization state for one document.
struct SvgWriter {
    fonts: WebFonts,
    font_names: Vec<String>,
    body: String,
    /// Extra `<defs>` content (clip-path and marker definitions) emitted as we
    /// recurse.
    defs: String,
    clip_counter: usize,
    marker_counter: usize,
    /// The id of the named group being written.
    group: String,
    /// The ids in use, each with the last number added to it.
    group_ids: HashMap<String, usize>,
    /// Resolution embedded images are resampled to, in pixels per inch.
    ppi: f64,
    /// Linear part of the transform accumulated down the group stack. Groups
    /// emit their own `transform` attribute rather than baking it into
    /// coordinates, so this is not needed to *place* anything - only to size
    /// the pixel grid an image is resampled onto (see `render_image`).
    transform: Affine,
}

impl SvgWriter {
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

    /// One `<text>` per run with an `x` per character, so characters sit where
    /// the shaper put them even if a viewer substitutes the font.
    /// `xml:space="preserve"` keeps repeated spaces.
    fn render_text(&mut self, t: &TextNode) {
        for run in &t.runs {
            let chars: Vec<(PlacedChar, usize)> = (placed_chars(run).into_iter())
                .map(|c| (c, self.fonts.face(&run.font, c.ch, c.glyph)))
                .collect();
            let Some(&(first, face)) = chars.first() else {
                continue;
            };
            // A single `y` holds for the whole line.
            let level = chars.iter().all(|(c, _)| c.y == first.y);
            let mut xs = String::new();
            let mut ys = String::new();
            for (i, (c, _)) in chars.iter().enumerate() {
                let sep = if i > 0 { " " } else { "" };
                write!(xs, "{sep}{:.3}", t.origin.x + c.x as f64).unwrap();
                if i == 0 || !level {
                    write!(ys, "{sep}{:.3}", t.origin.y + c.y as f64).unwrap();
                }
            }
            write!(
                self.body,
                r#"<text x="{xs}" y="{ys}" font-family="'{}', sans-serif" font-size="{}" fill="{}"{} xml:space="preserve">"#,
                self.font_names[face],
                run.size,
                color_hex(t.color),
                opacity_attr(t.color.a),
            )
            .unwrap();
            for part in chars.chunk_by(|a, b| a.1 == b.1) {
                let text = escape_xml(&part.iter().map(|(c, _)| c.ch).collect::<String>());
                if part[0].1 == face {
                    self.body.push_str(&text);
                } else {
                    let name = &self.font_names[part[0].1];
                    write!(self.body, r#"<tspan font-family="'{name}'">{text}</tspan>"#).unwrap();
                }
            }
            self.body.push_str("</text>\n");
        }
    }

    fn render_markers(&mut self, m: &MarkerNode) {
        if m.positions.is_empty() {
            return;
        }
        // Define the marker outline once in <defs>, then place it with a <use>
        // per point: the SVG stays small and every marker is still a real,
        // editable shape (not flattened pixels).
        let id = format!("m{}", self.marker_counter);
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
        match m.fill {
            Some(c) => {
                write!(attrs, r#" fill="{}""#, color_hex(c)).unwrap();
                attrs.push_str(&opacity_attr_named("fill-opacity", c.a));
            }
            None => attrs.push_str(r#" fill="none""#),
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
            // Colormapped scatter: each <use> overrides the group's fill with its
            // own point color (the shared <path>/edge are still defined once).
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
        let resampled = resample::vector_grid(im.data.width, im.data.height, ex, ey, self.ppi)
            .map(|(w, h)| im.data.resampled_to(w, h));
        let data = resampled.as_ref().unwrap_or(&im.data);
        let png = rgba_to_png(&data.rgba, data.width, data.height);
        let b64 = base64::engine::general_purpose::STANDARD.encode(&png);
        writeln!(
            self.body,
            r#"<image x="{}" y="{}" width="{}" height="{}" preserveAspectRatio="none" xlink:href="data:image/png;base64,{}"/>"#,
            fmt_num(rect.x0),
            fmt_num(rect.y0),
            fmt_num(rect.width()),
            fmt_num(rect.height()),
            b64
        )
        .unwrap();
    }

    /// An unused id for a group called `name`: the id of the named group
    /// around it, then its own words, and a number if that is taken, like
    /// `axes_2_line_control`.
    fn group_id(&mut self, name: &str) -> String {
        let words = (self.group.split('_')).chain(name.split(|c: char| !c.is_alphanumeric()));
        let base = words
            .filter(|w| !w.is_empty())
            .collect::<Vec<_>>()
            .join("_");
        let mut n = self.group_ids.get(&base).copied().unwrap_or(0);
        let mut id = base.clone();
        while self.group_ids.contains_key(&id) {
            n += 1;
            id = format!("{base}_{n}");
        }
        self.group_ids.insert(base, n.max(1));
        self.group_ids.insert(id.clone(), 1);
        id
    }

    fn render_group(&mut self, g: &Group) {
        if g.children.is_empty() {
            return;
        }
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
            let id = format!("clip{}", self.clip_counter);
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
        let around = self.group.clone();
        if let Some(name) = &g.name {
            self.group = self.group_id(name);
            write!(attrs, r#" id="{}""#, self.group).unwrap();
        }
        writeln!(self.body, "<g{attrs}>").unwrap();
        let outer = self.transform;
        self.transform = outer * g.transform;
        for child in &g.children {
            self.render_node(child);
        }
        self.transform = outer;
        self.group = around;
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
/// inch. `title` and `alt` become its title and description, which screen
/// readers announce and browsers show as a tooltip.
pub fn render_svg(scene: &Scene, title: Option<&str>, alt: Option<&str>, ppi: f64) -> String {
    let w = scene.size.width;
    let h = scene.size.height;

    let mut fonts = WebFonts::default();
    collect_fonts(&scene.nodes, &mut fonts);
    let (font_face_css, font_names) = font_css(&fonts);

    let mut writer = SvgWriter {
        fonts,
        font_names,
        body: String::new(),
        defs: String::new(),
        clip_counter: 0,
        marker_counter: 0,
        group: String::new(),
        group_ids: HashMap::new(),
        ppi,
        transform: Affine::IDENTITY,
    };
    for node in &scene.nodes {
        writer.render_node(node);
    }

    let mut out = String::new();
    let role = if title.or(alt).is_some() {
        r#" role="img""#
    } else {
        ""
    };
    // Size in `pt` (scene units are points; bare SVG lengths are CSS pixels).
    // The viewBox keeps user units 1:1 with the scene.
    writeln!(
        out,
        r#"<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{w}pt" height="{h}pt" viewBox="0 0 {w} {h}"{role}>"#
    )
    .unwrap();

    for (tag, text) in [("title", title), ("desc", alt)] {
        if let Some(text) = text {
            writeln!(out, "<{tag}>{}</{tag}>", escape_xml(text)).unwrap();
        }
    }
    if !font_face_css.is_empty() || !writer.defs.is_empty() {
        out.push_str("<defs>");
        if !font_face_css.is_empty() {
            write!(out, "<style>\n{font_face_css}</style>").unwrap();
        }
        out.push_str(&writer.defs);
        out.push_str("</defs>\n");
    }

    out.push_str(&writer.body);
    out.push_str("</svg>\n");
    out
}
