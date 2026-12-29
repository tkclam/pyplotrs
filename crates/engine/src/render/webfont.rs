//! Web fonts for SVG: each face cut down to the characters a document draws and
//! packed as WOFF.
//!
//! A face maps every character straight to the glyph the shaper picked, so a
//! browser draws the same glyphs as the other backends without the font's own
//! substitution tables. A character drawn in two ways (an Arabic letter joined
//! and alone) needs a second face.

use crate::bidi;
use crate::scene::{FontData, GlyphRun};
use std::borrow::Cow;
use std::collections::BTreeMap;
use std::io::Write as _;
use subsetter::GlyphRemapper;
use ttf_parser::{Face, RawFace};

/// One character of a run as SVG stores it: SVG places characters, not glyphs.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct PlacedChar {
    pub ch: char,
    pub glyph: u16,
    pub x: f32,
    pub y: f32,
}

/// The characters of `run`, in reading order, with the glyph each one draws.
/// Where a cluster has more characters than glyphs (ligatures, composed
/// accents) the rest draw a blank; surplus glyphs get private-use characters.
pub fn placed_chars(run: &GlyphRun) -> Vec<PlacedChar> {
    let mut glyphs = run.glyphs.clone();
    if bidi::has_rtl(&run.source_text) {
        glyphs.reverse(); // they come in drawing order
    }
    glyphs.sort_by_key(|g| g.cluster);
    let mut out = Vec::with_capacity(glyphs.len());
    let mut rest = &glyphs[..];
    while let Some(first) = rest.first() {
        let n = rest.partition_point(|g| g.cluster == first.cluster);
        let (cluster, tail) = rest.split_at(n);
        rest = tail;
        let end = rest.first().map(|g| g.cluster as usize);
        let text = &run.source_text[first.cluster as usize..end.unwrap_or(run.source_text.len())];
        let last = cluster[n - 1];
        let mut chars = text.chars();
        for (i, g) in cluster.iter().enumerate() {
            let private = || (g.glyph_id != 0).then(|| char::from_u32(0xE000 + i as u32))?;
            let Some(ch) = chars.next().or_else(private) else {
                continue;
            };
            out.push(PlacedChar {
                ch,
                glyph: g.glyph_id,
                x: g.x,
                y: g.y,
            });
        }
        for ch in chars {
            out.push(PlacedChar {
                ch,
                glyph: blank_glyph(&run.font),
                x: last.x + last.advance,
                y: last.y,
            });
        }
    }
    out
}

fn blank_glyph(font: &FontData) -> u16 {
    Face::parse(&font.data, font.index)
        .ok()
        .and_then(|f| f.glyph_index(' '))
        .map_or(0, |g| g.0)
}

/// A font and the characters it draws.
struct WebFace {
    font: FontData,
    glyphs: BTreeMap<char, u16>,
}

/// The faces of one document.
#[derive(Default)]
pub struct WebFonts(Vec<WebFace>);

impl WebFonts {
    /// The index of the face that draws `ch` as `glyph`, made if need be.
    pub fn face(&mut self, font: &FontData, ch: char, glyph: u16) -> usize {
        // Glyph 0 means the font lacks the character. It stays unmapped, so a
        // browser that knows a font for it can still draw it.
        let fits = |f: &WebFace, free: bool| {
            f.font.key() == font.key()
                && match f.glyphs.get(&ch) {
                    Some(g) => *g == glyph,
                    None => free || glyph == 0,
                }
        };
        let i = (self.0.iter().position(|f| fits(f, false)))
            .or_else(|| self.0.iter().position(|f| fits(f, true)))
            .unwrap_or_else(|| {
                self.0.push(WebFace {
                    font: font.clone(),
                    glyphs: BTreeMap::new(),
                });
                self.0.len() - 1
            });
        if glyph != 0 {
            self.0[i].glyphs.insert(ch, glyph);
        }
        i
    }

    /// The font of every face, and the face as a WOFF file.
    pub fn pack(&self) -> impl Iterator<Item = (&FontData, Vec<u8>)> {
        self.0.iter().map(|f| {
            let whole = || whole_face(&f.font);
            let tables = subset_face(&f.font, &f.glyphs).or_else(whole);
            (&f.font, woff(&tables.unwrap_or_default()))
        })
    }
}

type Tables<'a> = BTreeMap<[u8; 4], Cow<'a, [u8]>>;

fn tables<'a>(data: &'a [u8], index: u32) -> Option<Tables<'a>> {
    let face = RawFace::parse(data, index).ok()?;
    let records = face.table_records.into_iter();
    Some(
        records
            .filter_map(|r| Some((r.tag.to_bytes(), face.table(r.tag)?.into())))
            .collect(),
    )
}

/// All tables of a font no subset can be made of (bitmap fonts, say).
fn whole_face(font: &FontData) -> Option<Tables<'_>> {
    tables(&font.data, font.index)
}

fn subset_face(font: &FontData, glyphs: &BTreeMap<char, u16>) -> Option<Tables<'static>> {
    let mut remap = GlyphRemapper::new();
    let cmap = cmap(glyphs.iter().map(|(ch, g)| (*ch as u32, remap.remap(*g))));
    let subset = subsetter::subset_with_variations(&font.data, font.index, &[], &remap).ok()?;
    let mut out: Tables = (tables(&subset, 0)?.into_iter())
        .map(|(tag, t)| (tag, Cow::Owned(t.into_owned())))
        .collect();
    // The subset is made for PDF, which needs neither of these; browsers do.
    let os2 = whole_face(font)?.remove(b"OS/2")?.into_owned();
    out.insert(*b"OS/2", os2.into());
    out.insert(*b"cmap", cmap.into());
    Some(out)
}

/// A `cmap` table with one format 12 subtable. `pairs` are sorted.
fn cmap(pairs: impl Iterator<Item = (u32, u16)>) -> Vec<u8> {
    let mut groups: Vec<[u32; 3]> = Vec::new(); // first and last character, first glyph
    for (ch, glyph) in pairs {
        match groups.last_mut() {
            Some([a, b, g]) if ch == *b + 1 && glyph as u32 == *g + ch - *a => *b = ch,
            _ => groups.push([ch, ch, glyph as u32]),
        }
    }
    let n = groups.len() as u32;
    let mut out = be16(&[0, 1, 3, 10]); // version, one subtable: Windows, full Unicode
    out.extend(be32(&[12]));
    out.extend(be16(&[12, 0]));
    out.extend(be32(&[16 + 12 * n, 0, n]));
    out.extend(be32(groups.as_flattened()));
    out
}

fn be16(v: &[u16]) -> Vec<u8> {
    v.iter().flat_map(|v| v.to_be_bytes()).collect()
}

fn be32(v: &[u32]) -> Vec<u8> {
    v.iter().flat_map(|v| v.to_be_bytes()).collect()
}

fn checksum(data: &[u8]) -> u32 {
    data.chunks(4).fold(0, |sum, c| {
        let mut word = [0; 4];
        word[..c.len()].copy_from_slice(c);
        sum.wrapping_add(u32::from_be_bytes(word))
    })
}

/// Pack `tables` as WOFF 1.0: an sfnt whose tables are zlib-compressed.
fn woff(tables: &Tables) -> Vec<u8> {
    let n = tables.len();
    let cff = tables.contains_key(b"CFF ");
    let flavor = if cff { 0x4F54_544F } else { 0x0001_0000 };
    let mut directory = Vec::new();
    let mut body = Vec::new();
    let mut sfnt_size = 12 + 16 * n;
    for (tag, table) in tables {
        // The checksum of `head` leaves out the file's own, at bytes 8 to 12.
        let sum = match tag {
            b"head" if table.len() >= 12 => checksum(table).wrapping_sub(checksum(&table[8..12])),
            _ => checksum(table),
        };
        let mut packed = compress(table);
        if packed.len() >= table.len() {
            packed = table.to_vec();
        }
        let offset = 44 + 20 * n + body.len();
        directory.extend(tag);
        directory.extend(be32(&[
            offset as u32,
            packed.len() as u32,
            table.len() as u32,
            sum,
        ]));
        body.extend(packed);
        body.resize(body.len().next_multiple_of(4), 0);
        sfnt_size += table.len().next_multiple_of(4);
    }
    let length = 44 + directory.len() + body.len();
    let mut out = b"wOFF".to_vec();
    out.extend(be32(&[flavor, length as u32]));
    out.extend(be16(&[n as u16, 0]));
    out.extend(be32(&[sfnt_size as u32, 0x0001_0000])); // font version 1.0
    out.extend(be32(&[0; 5])); // no metadata, no private data
    out.extend(directory);
    out.extend(body);
    out
}

fn compress(data: &[u8]) -> Vec<u8> {
    let mut z = flate2::write::ZlibEncoder::new(Vec::new(), flate2::Compression::default());
    z.write_all(data).expect("writing to memory");
    z.finish().expect("writing to memory")
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::fonts;
    use crate::text::shape_text;
    use std::io::Read as _;

    fn font(bytes: &[u8]) -> FontData {
        FontData::from_bytes(bytes.to_vec(), 0)
    }

    /// The tables of a WOFF file, unpacked.
    fn unpack(woff: &[u8]) -> BTreeMap<[u8; 4], Vec<u8>> {
        let word = |i: usize| u32::from_be_bytes(woff[i..i + 4].try_into().unwrap()) as usize;
        assert_eq!(&woff[..4], b"wOFF");
        assert_eq!(word(8), woff.len());
        (0..word(12) >> 16)
            .map(|i| {
                let at = 44 + 20 * i;
                let (offset, packed, size) = (word(at + 4), word(at + 8), word(at + 12));
                assert_eq!(offset % 4, 0);
                let data = &woff[offset..offset + packed];
                let mut table = Vec::new();
                if packed == size {
                    table.extend(data);
                } else {
                    flate2::read::ZlibDecoder::new(data)
                        .read_to_end(&mut table)
                        .unwrap();
                }
                assert_eq!(table.len(), size);
                (woff[at..at + 4].try_into().unwrap(), table)
            })
            .collect()
    }

    /// Outline commands and advance width of what `ch` draws.
    fn drawing(face: &Face, glyph: ttf_parser::GlyphId) -> (String, Option<u16>) {
        struct Pen(String);
        impl ttf_parser::OutlineBuilder for Pen {
            fn move_to(&mut self, x: f32, y: f32) {
                self.0 += &format!("M{x} {y}");
            }
            fn line_to(&mut self, x: f32, y: f32) {
                self.0 += &format!("L{x} {y}");
            }
            fn quad_to(&mut self, a: f32, b: f32, x: f32, y: f32) {
                self.0 += &format!("Q{a} {b} {x} {y}");
            }
            fn curve_to(&mut self, a: f32, b: f32, c: f32, d: f32, x: f32, y: f32) {
                self.0 += &format!("C{a} {b} {c} {d} {x} {y}");
            }
            fn close(&mut self) {
                self.0 += "Z";
            }
        }
        let mut pen = Pen(String::new());
        face.outline_glyph(glyph, &mut pen);
        (pen.0, face.glyph_hor_advance(glyph))
    }

    #[test]
    fn a_packed_face_draws_what_the_font_draws() {
        for (bytes, text) in [
            (fonts::LIBERATION_REGULAR, "Aé 0.5 (µm)"),
            (fonts::LIBERATION_BOLD_ITALIC, "Growth"),
            (fonts::FIRA_MATH, "x+∑∫𝑥"),
            (fonts::STIX_MATH, "ℒ𝔽𝑥∑"),
            (fonts::MATH_SYMBOLS, "∇⇒"),
        ] {
            let font = font(bytes);
            let original = Face::parse(bytes, 0).unwrap();
            let mut web = WebFonts::default();
            for ch in text.chars() {
                web.face(&font, ch, original.glyph_index(ch).unwrap().0);
            }
            let files: Vec<_> = web.pack().map(|(_, file)| file).collect();
            assert_eq!(files.len(), 1);
            assert!(
                files[0].len() < 15_000,
                "{} bytes for {text}",
                files[0].len()
            );
            let t = unpack(&files[0]);
            for required in [b"OS/2", b"cmap", b"name", b"post"] {
                assert!(t.contains_key(required));
            }
            let get = |tag: &[u8; 4]| t.get(tag).map(|v| &v[..]);
            let face = Face::from_raw_tables(ttf_parser::RawFaceTables {
                head: get(b"head").unwrap(),
                hhea: get(b"hhea").unwrap(),
                maxp: get(b"maxp").unwrap(),
                hmtx: get(b"hmtx"),
                cmap: get(b"cmap"),
                glyf: get(b"glyf"),
                loca: get(b"loca"),
                cff: get(b"CFF "),
                ..Default::default()
            })
            .unwrap();
            for ch in text.chars() {
                let (new, old) = (face.glyph_index(ch), original.glyph_index(ch));
                assert_eq!(
                    drawing(&face, new.unwrap()),
                    drawing(&original, old.unwrap()),
                    "{ch}"
                );
            }
        }
    }

    #[test]
    fn a_character_drawn_two_ways_gets_two_faces() {
        let font = font(fonts::STIX_MATH);
        let mut web = WebFonts::default();
        assert_eq!(web.face(&font, '∑', 7), 0);
        assert_eq!(web.face(&font, '∑', 9), 1);
        assert_eq!(web.face(&font, 'x', 8), 0);
        // Asking again changes nothing, and a missing glyph is never mapped.
        assert_eq!(web.face(&font, '∑', 9), 1);
        assert_eq!(web.face(&font, 'y', 0), 0);
        assert!(!web.0[0].glyphs.contains_key(&'y'));
    }

    #[test]
    fn characters_after_a_ligature_keep_their_place() {
        let font = font(fonts::LIBERATION_REGULAR);
        let run = shape_text(&font, "office e\u{301}x", 10.0, false);
        let chars = placed_chars(&run);
        let text: String = chars.iter().map(|c| c.ch).collect();
        assert_eq!(text, run.source_text);
        let x = chars.last().unwrap();
        let end = run.glyphs.last().unwrap();
        assert_eq!((x.ch, x.glyph, x.x), ('x', end.glyph_id, end.x));
    }
}
