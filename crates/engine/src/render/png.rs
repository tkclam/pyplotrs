//! A PNG writer that filters and compresses in parallel.
//!
//! Rows are filtered independently (each needs only the unfiltered row above),
//! and the filtered stream is deflated in chunks joined by sync flushes into
//! one valid stream, as `pigz` does. Output is standard PNG and deterministic:
//! chunking depends on data length only, never on the core count.
//!
//! [`encode_apng`] writes animations through the same stages.

use crate::parallel;
use flate2::{Compress, Compression, FlushCompress, Status};

/// zlib compression level. Matches what the `png` crate's default does, so
/// output size stays comparable; the speed comes from parallelism, not from
/// compressing less hard.
const LEVEL: u32 = 6;
/// How much of the filtered stream each parallel DEFLATE chunk takes. Large
/// enough that restarting LZ77 (a 32 KB window) costs little ratio, small enough
/// that a few-megapixel image yields many more chunks than there are cores, so
/// the load evens out.
const DEFLATE_CHUNK: usize = 256 * 1024;

/// Rows filtered at a time, and the least data to start a thread for.
const FILTER_ROWS: usize = 16;
const FILTER_GRAIN: usize = 128 * 1024;

/// Encode straight (non-premultiplied) RGBA8 `rgba` as a PNG, without the alpha
/// channel if every pixel is opaque.
///
/// `ppu` is the physical resolution in pixels per meter, written as a `pHYs`
/// chunk so consumers such as LaTeX's `\includegraphics` place the image at its
/// intended physical size.
pub fn encode_rgba8(
    rgba: &[u8],
    width: u32,
    height: u32,
    ppu: Option<u32>,
) -> Result<Vec<u8>, String> {
    let opaque = (rgba.chunks(4096))
        .all(|part| part.iter().skip(3).step_by(4).fold(255, |all, a| all & a) == 255);
    let zlib = compress(rgba, width, height, opaque)?;

    let mut out = Vec::with_capacity(zlib.len() + 128);
    out.extend_from_slice(b"\x89PNG\r\n\x1a\n");
    write_ihdr(&mut out, width, height, opaque);
    if let Some(ppu) = ppu {
        write_phys(&mut out, ppu);
    }
    write_chunk(&mut out, b"IDAT", &zlib);
    write_chunk(&mut out, b"IEND", &[]);
    Ok(out)
}

/// An animated PNG of opaque frames, each `width x height` pixels put through
/// [`compress`] and shown `delay_num / delay_den` seconds; `num_plays = 0` loops
/// forever. Every frame is a full-canvas keyframe.
pub fn encode_apng(
    streams: &[Vec<u8>],
    width: u32,
    height: u32,
    ppu: u32,
    delay_num: u16,
    delay_den: u16,
    num_plays: u32,
) -> Result<Vec<u8>, String> {
    if streams.is_empty() {
        return Err("animation needs at least one frame".to_string());
    }
    let total: usize = streams.iter().map(Vec::len).sum();
    let mut out = Vec::with_capacity(total + 64 * streams.len() + 128);
    out.extend_from_slice(b"\x89PNG\r\n\x1a\n");
    write_ihdr(&mut out, width, height, true);
    write_phys(&mut out, ppu);

    // `acTL` has to precede the first `IDAT`, which is what marks the file as
    // animated rather than a still with trailing junk.
    let mut actl = Vec::with_capacity(8);
    actl.extend_from_slice(&(streams.len() as u32).to_be_bytes());
    actl.extend_from_slice(&num_plays.to_be_bytes());
    write_chunk(&mut out, b"acTL", &actl);

    // `fcTL` and `fdAT` share one sequence-number space. Frame 0 is the default
    // image: an ordinary `IDAT` preceded by its own `fcTL`, carrying no sequence
    // number itself, so it spends one. Every later frame spends two.
    let mut seq = 0u32;
    write_fctl(&mut out, seq, width, height, delay_num, delay_den);
    seq += 1;
    write_chunk(&mut out, b"IDAT", &streams[0]);

    for stream in &streams[1..] {
        write_fctl(&mut out, seq, width, height, delay_num, delay_den);
        seq += 1;
        let mut fdat = Vec::with_capacity(stream.len() + 4);
        fdat.extend_from_slice(&seq.to_be_bytes());
        fdat.extend_from_slice(stream);
        write_chunk(&mut out, b"fdAT", &fdat);
        seq += 1;
    }
    write_chunk(&mut out, b"IEND", &[]);
    Ok(out)
}

/// Filter and deflate one frame's straight RGBA8 pixels into the zlib stream an
/// `IDAT` or `fdAT` carries, leaving out the alpha channel if they are `opaque`.
pub fn compress(rgba: &[u8], width: u32, height: u32, opaque: bool) -> Result<Vec<u8>, String> {
    let (len, pixels) = (rgba.len(), width as usize * height as usize);
    if pixels == 0 || len != pixels * 4 {
        return Err(format!(
            "pixel buffer is {len} bytes, expected {} for {width} x {height}",
            pixels * 4
        ));
    }
    let filtered = if opaque {
        let mut rgb = vec![0; pixels * 3];
        for (to, &[r, g, b, _]) in rgb.as_chunks_mut().0.iter_mut().zip(rgba.as_chunks().0) {
            *to = [r, g, b];
        }
        filter_scanlines::<3>(&rgb, width as usize)
    } else {
        filter_scanlines::<4>(rgba, width as usize)
    };
    Ok(deflate_parallel(&filtered))
}

fn write_ihdr(out: &mut Vec<u8>, width: u32, height: u32, opaque: bool) {
    let mut ihdr = Vec::with_capacity(13);
    ihdr.extend_from_slice(&width.to_be_bytes());
    ihdr.extend_from_slice(&height.to_be_bytes());
    let color = if opaque { 2 } else { 6 };
    ihdr.extend_from_slice(&[8, color, 0, 0, 0]); // 8-bit, deflate, adaptive filtering, no interlace
    write_chunk(out, b"IHDR", &ihdr);
}

fn write_phys(out: &mut Vec<u8>, ppu: u32) {
    let mut phys = Vec::with_capacity(9);
    phys.extend_from_slice(&ppu.to_be_bytes());
    phys.extend_from_slice(&ppu.to_be_bytes());
    phys.push(1); // unit: meter
    write_chunk(out, b"pHYs", &phys);
}

/// A frame-control chunk for a full-canvas keyframe (no dispose, no blend).
fn write_fctl(
    out: &mut Vec<u8>,
    seq: u32,
    width: u32,
    height: u32,
    delay_num: u16,
    delay_den: u16,
) {
    let mut fctl = Vec::with_capacity(26);
    fctl.extend_from_slice(&seq.to_be_bytes());
    fctl.extend_from_slice(&width.to_be_bytes());
    fctl.extend_from_slice(&height.to_be_bytes());
    fctl.extend_from_slice(&0u32.to_be_bytes()); // x_offset
    fctl.extend_from_slice(&0u32.to_be_bytes()); // y_offset
    fctl.extend_from_slice(&delay_num.to_be_bytes());
    fctl.extend_from_slice(&delay_den.to_be_bytes());
    fctl.push(0); // dispose_op: none
    fctl.push(0); // blend_op: source
    write_chunk(out, b"fcTL", &fctl);
}

fn write_chunk(out: &mut Vec<u8>, kind: &[u8; 4], data: &[u8]) {
    out.extend_from_slice(&(data.len() as u32).to_be_bytes());
    out.extend_from_slice(kind);
    out.extend_from_slice(data);
    let mut crc = flate2::Crc::new();
    crc.update(kind);
    crc.update(data);
    out.extend_from_slice(&crc.sum().to_be_bytes());
}

/// Add text chunks, such as `("Title", "Growth")`, to a finished PNG.
pub fn add_text(png: &mut Vec<u8>, entries: &[(&str, &str)]) {
    let mut chunks = Vec::new();
    for (keyword, text) in entries {
        // No compression, no language, no translated keyword.
        let data = [keyword.as_bytes(), &[0; 5], text.as_bytes()].concat();
        write_chunk(&mut chunks, b"iTXt", &data);
    }
    let after_header = 8 + 25;
    png.splice(after_header..after_header, chunks);
}

/// The PNG filter types, in the order the format numbers them.
#[derive(Clone, Copy)]
enum Filter {
    None = 0,
    Sub = 1,
    Up = 2,
    Average = 3,
    Paeth = 4,
}

/// Written without branches, so that the compiler can vectorize it.
#[inline(always)]
fn paeth(a: u8, b: u8, c: u8) -> u8 {
    let (x, y, z) = (i16::from(a), i16::from(b), i16::from(c));
    let (pa, pb, pc) = ((y - z).abs(), (x - z).abs(), (x + y - 2 * z).abs());
    let bc = if pb <= pc { b } else { c };
    if pa <= pb.min(pc) { a } else { bc }
}

/// Apply one filter to `row`, of `BPP` bytes a pixel (with `prev` the unfiltered
/// row above, or zeros for the first row), writing `row.len()` bytes into `out`.
fn apply_filter<const BPP: usize>(f: Filter, row: &[u8], prev: &[u8], out: &mut [u8]) {
    // `predict(left, up, upper left)`; what lies before the row counts as 0.
    #[inline(always)]
    fn run<const BPP: usize>(
        row: &[u8],
        prev: &[u8],
        out: &mut [u8],
        predict: impl Fn(u8, u8, u8) -> u8,
    ) {
        let (first, rest) = out.split_at_mut(BPP);
        for ((o, &v), &up) in first.iter_mut().zip(row).zip(prev) {
            *o = v.wrapping_sub(predict(0, up, 0));
        }
        let around = row.iter().zip(&prev[BPP..]).zip(prev);
        for ((o, &v), ((&left, &up), &upleft)) in rest.iter_mut().zip(&row[BPP..]).zip(around) {
            *o = v.wrapping_sub(predict(left, up, upleft));
        }
    }
    match f {
        Filter::None => out.copy_from_slice(row),
        Filter::Sub => run::<BPP>(row, prev, out, |left, _, _| left),
        Filter::Up => run::<BPP>(row, prev, out, |_, up, _| up),
        Filter::Average => run::<BPP>(row, prev, out, |left, up, _| {
            ((u16::from(left) + u16::from(up)) / 2) as u8
        }),
        Filter::Paeth => run::<BPP>(row, prev, out, paeth),
    }
}

/// The usual minimum-sum-of-absolute-differences heuristic: the filter whose
/// output has the smallest total magnitude (reading bytes as signed) is the one
/// most likely to deflate well.
fn magnitude(buf: &[u8]) -> u64 {
    buf.iter()
        .map(|&b| u64::from(b.cast_signed().unsigned_abs()))
        .sum()
}

/// How often a pixel differs from the one before it, counted in bytes.
fn changes<const BPP: usize>(buf: &[u8]) -> u64 {
    buf.iter()
        .zip(&buf[BPP..])
        .map(|(a, b)| u64::from(a != b))
        .sum()
}

/// The colors met in one row, each in the slot its hash gives it. A slot holds
/// the number of the row too, so that none has to be cleared.
struct Colors(Vec<u64>);

impl Colors {
    fn new() -> Self {
        Self(vec![0; 4096])
    }

    /// Whether at most half of the pixels in row `y` are the first of their color.
    fn are_few<const BPP: usize>(&mut self, row: &[u8], y: usize) -> bool {
        let mut fresh = 0;
        for pixel in row.as_chunks::<BPP>().0 {
            let color = pixel.iter().fold(0, |all, &v| all << 8 | u32::from(v));
            let slot = &mut self.0[(color.wrapping_mul(0x9E37_79B1) >> 20) as usize];
            let entry = (y as u64 + 1) << 32 | u64::from(color);
            fresh += usize::from(*slot != entry);
            *slot = entry;
        }
        fresh * BPP * 2 <= row.len()
    }
}

/// Filter every scanline into the layout PNG expects, one byte and the row.
/// Rows only read `pixels`, never each other's output, so they run in parallel.
///
/// Most rows of a plot, those of a noisy heatmap included, take their pixels from
/// a few colors. The compressor finds those again if they are left alone, and a
/// filter would only hide them. The rows of a photo are what filters are made for.
fn filter_scanlines<const BPP: usize>(pixels: &[u8], width: usize) -> Vec<u8> {
    let stride = width * BPP;
    let mut filtered = vec![0u8; pixels.len() / stride * (stride + 1)];
    let zeros = vec![0u8; stride];
    let threads = parallel::threads_for(pixels.len(), FILTER_GRAIN);
    parallel::map(
        filtered.chunks_mut((stride + 1) * FILTER_ROWS).enumerate(),
        threads,
        || (vec![0u8; stride], Colors::new()),
        |(scratch, colors), (block, rows)| {
            for (i, out) in rows.chunks_exact_mut(stride + 1).enumerate() {
                let y = block * FILTER_ROWS + i;
                let row = &pixels[y * stride..][..stride];
                let prev = match y {
                    0 => &zeros[..],
                    _ => &pixels[(y - 1) * stride..][..stride],
                };
                let (kind, body) = out.split_at_mut(1);
                if row == prev {
                    // Many rows repeat the one above. Filtered, that is all zeros,
                    // as `body` already is.
                    let blank = row.iter().all(|&b| b == 0);
                    kind[0] = if blank { Filter::None } else { Filter::Up } as u8;
                    continue;
                }
                let mut cost = |f, measure: fn(&[u8]) -> u64| {
                    apply_filter::<BPP>(f, row, prev, scratch);
                    measure(scratch)
                };
                let best = if colors.are_few::<BPP>(row, y) {
                    // Going back and forth between the two costs too.
                    let up = cost(Filter::Up, changes::<BPP>);
                    let clear = up * 5 < changes::<BPP>(row) * 4;
                    if clear { Filter::Up } else { Filter::None }
                } else {
                    let all = [
                        Filter::None,
                        Filter::Sub,
                        Filter::Up,
                        Filter::Average,
                        Filter::Paeth,
                    ];
                    all.into_iter()
                        .min_by_key(|&f| cost(f, magnitude))
                        .unwrap_or(Filter::None)
                };
                kind[0] = best as u8;
                apply_filter::<BPP>(best, row, prev, body);
            }
        },
    );
    filtered
}

/// Deflate `data` into a zlib stream, compressing independent chunks of it in
/// parallel and concatenating them (see the module docs).
fn deflate_parallel(data: &[u8]) -> Vec<u8> {
    // A fixed chunk size, deliberately not one derived from the core count:
    // where the cuts fall changes the compressed bytes (not the pixels), and a
    // PNG should not differ between a laptop and a build machine.
    let n_chunks = data.len().div_ceil(DEFLATE_CHUNK).max(1);

    let pieces = parallel::map(
        data.chunks(DEFLATE_CHUNK).enumerate(),
        n_chunks,
        || (),
        |(), (i, c)| (deflate_chunk(c, i + 1 == n_chunks), adler32(c), c.len()),
    );

    // zlib header: deflate, 32K window, no preset dictionary, default level.
    // 0x789C is the canonical pair and satisfies the (CMF<<8|FLG) % 31 == 0 check.
    let total: usize = pieces.iter().map(|(d, _, _)| d.len()).sum();
    let mut out = Vec::with_capacity(total + 6);
    out.extend_from_slice(&[0x78, 0x9C]);
    let mut adler = 1u32;
    for (deflated, chunk_adler, len) in &pieces {
        out.extend_from_slice(deflated);
        adler = adler_combine(adler, *chunk_adler, *len as u64);
    }
    out.extend_from_slice(&adler.to_be_bytes());
    out
}

/// Raw-deflate one chunk. Non-final chunks end with a sync flush, which emits an
/// empty stored block and leaves the output byte-aligned so the next chunk's
/// blocks can simply follow; the final chunk closes the stream.
fn deflate_chunk(data: &[u8], last: bool) -> Vec<u8> {
    let mut c = Compress::new(Compression::new(LEVEL), false);
    let flush = if last {
        FlushCompress::Finish
    } else {
        FlushCompress::Sync
    };
    // Deflate only exceeds its input for incompressible data, and then only by
    // ~5 bytes per 64 KB stored block, so this is a one-shot in practice.
    let mut out = Vec::with_capacity(data.len() + data.len() / 64 + 128);
    loop {
        if out.len() == out.capacity() {
            out.reserve(out.capacity().max(4096));
        }
        let consumed = c.total_in() as usize;
        let status = c
            .compress_vec(&data[consumed..], &mut out, flush)
            .expect("deflate of an in-memory buffer cannot fail");
        match status {
            Status::StreamEnd => break,
            // zlib reports a flush complete by leaving output space unused once
            // it has taken all the input.
            _ if !last && c.total_in() as usize == data.len() && out.len() < out.capacity() => {
                break;
            }
            _ => out.reserve(out.capacity().max(4096)),
        }
    }
    out
}

const ADLER_BASE: u32 = 65521;

fn adler32(data: &[u8]) -> u32 {
    let (mut a, mut b) = (1u32, 0u32);
    // 5552 is the most bytes that can be summed before `b` can overflow u32.
    for block in data.chunks(5552) {
        for &byte in block {
            a += u32::from(byte);
            b += a;
        }
        a %= ADLER_BASE;
        b %= ADLER_BASE;
    }
    (b << 16) | a
}

/// zlib's `adler32_combine`: the checksum of `A ++ B` from those of `A` and `B`.
fn adler_combine(adler1: u32, adler2: u32, len2: u64) -> u32 {
    let rem = (len2 % u64::from(ADLER_BASE)) as u32;
    let mut sum1 = adler1 & 0xffff;
    let mut sum2 = ((u64::from(rem) * u64::from(sum1)) % u64::from(ADLER_BASE)) as u32;
    sum1 += (adler2 & 0xffff) + ADLER_BASE - 1;
    sum2 += ((adler1 >> 16) & 0xffff) + ((adler2 >> 16) & 0xffff) + ADLER_BASE - rem;
    if sum1 >= ADLER_BASE {
        sum1 -= ADLER_BASE;
    }
    if sum1 >= ADLER_BASE {
        sum1 -= ADLER_BASE;
    }
    if sum2 >= ADLER_BASE << 1 {
        sum2 -= ADLER_BASE << 1;
    }
    if sum2 >= ADLER_BASE {
        sum2 -= ADLER_BASE;
    }
    sum1 | (sum2 << 16)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn image(w: u32, h: u32) -> Vec<u8> {
        // Gradients plus a hard edge, so every filter type is plausibly the
        // winner somewhere and the adaptive choice actually varies by row.
        let mut v = Vec::with_capacity((w * h * 4) as usize);
        for y in 0..h {
            for x in 0..w {
                let edge = if x > w / 2 { 255 } else { 0 };
                v.extend_from_slice(&[(x % 256) as u8, (y % 256) as u8, edge, 255]);
            }
        }
        v
    }

    /// The bytes of an opaque image without its alpha channel.
    fn rgb(rgba: &[u8]) -> Vec<u8> {
        rgba.as_chunks::<4>()
            .0
            .iter()
            .flat_map(|p| p[..3].to_vec())
            .collect()
    }

    /// The color type and pixels another implementation reads from `png`.
    fn decode(png: &[u8]) -> (png::ColorType, Vec<u8>) {
        let decoder = png::Decoder::new(std::io::Cursor::new(png));
        let mut reader = decoder.read_info().unwrap();
        let mut buf = vec![0; reader.output_buffer_size().unwrap()];
        let info = reader.next_frame(&mut buf).unwrap();
        buf.truncate(info.buffer_size());
        (info.color_type, buf)
    }

    /// Every pixel comes back, with alpha where one of them needs it, and at every
    /// size that takes a different number of deflate chunks.
    #[test]
    fn round_trips_through_a_decoder() {
        for (w, h) in [(1u32, 1u32), (7, 3), (64, 64), (600, 400)] {
            let mut src = image(w, h);
            let png = encode_rgba8(&src, w, h, Some(3780)).unwrap();
            assert_eq!(decode(&png), (png::ColorType::Rgb, rgb(&src)), "{w}x{h}");
            let last = src.len() - 1;
            src[last] = 100;
            let png = encode_rgba8(&src, w, h, None).unwrap();
            assert_eq!(decode(&png), (png::ColorType::Rgba, src), "{w}x{h}");
        }
        assert!(encode_rgba8(&image(8, 7), 8, 8, None).is_err());
    }

    /// Noise in a few colors is stored as it is, noise in many colors filtered.
    #[test]
    fn rows_of_few_colors_are_not_filtered() {
        let mut state = 1u32;
        let mut noise = || {
            state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            state >> 24
        };
        let (w, h) = (900usize, 40usize);
        let few: Vec<u8> = (0..w * h)
            .flat_map(|_| {
                let v = noise() as u8;
                [v, v.wrapping_mul(7), v.wrapping_mul(31)]
            })
            .collect();
        let many: Vec<u8> = (0..w * h)
            .flat_map(|i| [0, 1, 2].map(|c| (i % w / 5 + noise() as usize % 24 + c * 20) as u8))
            .collect();
        let kinds = |pixels: &[u8]| {
            let rows = filter_scanlines::<3>(pixels, w);
            let plain = rows.chunks(w * 3 + 1).filter(|r| r[0] == 0).count();
            plain as f64 / h as f64
        };
        assert_eq!(kinds(&few), 1.0);
        assert_eq!(kinds(&many), 0.0);
    }

    /// Forces several deflate chunks (and so several sync-flush joins) and
    /// checks the concatenated stream is still one valid zlib stream carrying
    /// the right adler32 - the part a decoder would reject if the pigz-style
    /// framing were wrong.
    #[test]
    fn multi_chunk_stream_is_valid() {
        let (w, h) = (900u32, 700u32);
        let src = image(w, h);
        assert!(
            src.len() > 4 * DEFLATE_CHUNK,
            "test image must span several deflate chunks"
        );
        let png = encode_rgba8(&src, w, h, Some(3780)).unwrap();
        assert_eq!(decode(&png).1, rgb(&src));
    }

    /// `adler_combine` must agree with checksumming the concatenation directly.
    #[test]
    fn adler_combine_matches_whole() {
        let data = image(37, 11);
        for split in [1usize, 64, 1000, data.len() - 1] {
            let (a, b) = data.split_at(split);
            assert_eq!(
                adler_combine(adler32(a), adler32(b), b.len() as u64),
                adler32(&data),
                "split at {split}"
            );
        }
    }

    /// The pHYs chunk has to survive, since PDF/LaTeX placement depends on it.
    #[test]
    fn text_is_kept_beside_the_pixels() {
        let rgba = image(8, 5);
        let mut png = encode_rgba8(&rgba, 8, 5, Some(1000)).unwrap();
        add_text(&mut png, &[("Title", "Größe"), ("Description", "a rise")]);
        let mut reader = png::Decoder::new(std::io::Cursor::new(png))
            .read_info()
            .unwrap();
        let mut pixels = vec![0; reader.output_buffer_size().unwrap()];
        reader.next_frame(&mut pixels).unwrap();
        assert_eq!(pixels, rgb(&rgba));
        let text: Vec<_> = (reader.info().utf8_text.iter())
            .map(|t| (t.keyword.clone(), t.get_text().unwrap()))
            .collect();
        assert_eq!(text[0], ("Title".into(), "Größe".into()));
        assert_eq!(text[1], ("Description".into(), "a rise".into()));
    }

    #[test]
    fn writes_phys_density() {
        let png = encode_rgba8(&image(8, 8), 8, 8, Some(11811)).unwrap();
        let decoder = png::Decoder::new(std::io::Cursor::new(&png));
        let reader = decoder.read_info().unwrap();
        let phys = reader.info().pixel_dims.unwrap();
        assert_eq!((phys.xppu, phys.yppu), (11811, 11811));
        assert_eq!(phys.unit, png::Unit::Meter);
    }

    /// Same input, same bytes - the golden suite compares whole files.
    #[test]
    fn encoding_is_deterministic() {
        let src = image(300, 200);
        assert_eq!(
            encode_rgba8(&src, 300, 200, Some(3780)).unwrap(),
            encode_rgba8(&src, 300, 200, Some(3780)).unwrap()
        );
    }

    /// A frame set where every frame differs from the last, so a decoder that
    /// mixed up `fdAT` sequence numbers or reused a stream would be caught.
    fn frames(w: u32, h: u32, n: usize) -> Vec<Vec<u8>> {
        (0..n)
            .map(|i| {
                let mut v = image(w, h);
                for px in v.as_chunks_mut::<4>().0 {
                    px[2] = px[2].wrapping_add((i * 37) as u8);
                }
                v
            })
            .collect()
    }

    /// `src` as an animated PNG at 20 frames a second.
    fn animate(src: &[Vec<u8>], w: u32, h: u32, plays: u32) -> Vec<u8> {
        let streams: Vec<_> = src
            .iter()
            .map(|f| compress(f, w, h, true).unwrap())
            .collect();
        encode_apng(&streams, w, h, 3780, 1, 20, plays).unwrap()
    }

    /// Every frame must come back out, in order and pixel-exact, through a
    /// decoder that is not ours - the whole point of hand-rolling the container.
    #[test]
    fn apng_round_trips_through_a_decoder() {
        for (w, h, n) in [(1u32, 1u32, 1usize), (7, 3, 2), (64, 48, 5), (300, 200, 3)] {
            let src = frames(w, h, n);
            let apng = animate(&src, w, h, 0);

            let decoder = png::Decoder::new(std::io::Cursor::new(&apng));
            let mut reader = decoder.read_info().unwrap();
            let info = reader.info();
            let actl = info.animation_control.expect("no acTL - not an APNG");
            assert_eq!(actl.num_frames, n as u32, "{w}x{h}x{n} frame count");
            assert_eq!(actl.num_plays, 0, "should loop forever");
            assert_eq!(info.pixel_dims.unwrap().xppu, 3780, "pHYs lost");

            let mut buf = vec![0; reader.output_buffer_size().unwrap()];
            for (i, want) in src.iter().enumerate() {
                let frame = reader.next_frame(&mut buf).unwrap();
                assert_eq!(
                    &buf[..frame.buffer_size()],
                    &rgb(want)[..],
                    "{w}x{h}x{n} frame {i}"
                );
            }
        }
    }

    /// `num_plays` reaches the file: 0 loops forever, anything else plays that
    /// many times. `render_apng` maps its `infinite` flag onto this.
    #[test]
    fn apng_records_the_play_count() {
        let src = frames(8, 8, 2);
        for plays in [0u32, 1, 7] {
            let apng = animate(&src, 8, 8, plays);
            let decoder = png::Decoder::new(std::io::Cursor::new(&apng));
            let reader = decoder.read_info().unwrap();
            assert_eq!(reader.info().animation_control.unwrap().num_plays, plays);
        }
    }

    /// The animated container carries the same determinism guarantee as the
    /// still one, for the same reason: the frames deflate in parallel, and where
    /// their chunks are cut must not depend on how many cores did the cutting.
    #[test]
    fn apng_encoding_does_not_depend_on_core_count() {
        let src = frames(200, 150, 4);
        let expected = animate(&src, 200, 150, 0);
        for threads in [1usize, 2, 7, 24] {
            let got = parallel::with_threads(threads, || animate(&src, 200, 150, 0));
            assert_eq!(got, expected, "output changed with {threads} threads");
        }
    }

    #[test]
    fn an_animation_needs_a_frame() {
        assert!(encode_apng(&[], 8, 8, 3780, 1, 20, 0).is_err());
    }

    /// ...and the same bytes on any machine. Where the deflate chunks are cut
    /// changes the compressed output, so cutting them by core count would make
    /// a PNG differ between a laptop and a build box.
    #[test]
    fn encoding_does_not_depend_on_core_count() {
        let (w, h) = (900u32, 700u32);
        let src = image(w, h);
        assert!(
            src.len() > 4 * DEFLATE_CHUNK,
            "test image must span several deflate chunks"
        );
        let expected = encode_rgba8(&src, w, h, Some(3780)).unwrap();
        for threads in [1usize, 2, 7, 24] {
            let got =
                parallel::with_threads(threads, || encode_rgba8(&src, w, h, Some(3780)).unwrap());
            assert_eq!(got, expected, "output changed with {threads} threads");
        }
    }
}
