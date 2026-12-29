//! A TIFF writer: 8 bits per channel, LZW-compressed, as journals ask for.

use crate::parallel;

/// Rows compressed together. Readers take strips one at a time.
const STRIP_ROWS: usize = 64;

/// The kinds of value in a directory entry.
const ASCII: u16 = 2;
const SHORT: u16 = 3;
const LONG: u16 = 4;
const RATIONAL: u16 = 5;

/// Encode straight (non-premultiplied) RGBA8 `rgba` as a TIFF of `dpi`, without the
/// alpha channel if `opaque`. `title` and `description` are stored beside the pixels.
pub fn encode(
    rgba: &[u8],
    width: usize,
    opaque: bool,
    dpi: f64,
    title: Option<&str>,
    description: Option<&str>,
) -> Result<Vec<u8>, String> {
    let channels = if opaque { 3 } else { 4 };
    let height = rgba.len() / (width * 4);
    let chunks = rgba.chunks(STRIP_ROWS * width * 4);
    let n = chunks.len();
    let strips = parallel::map(chunks, n, Vec::new, |row: &mut Vec<u8>, strip| {
        row.clear();
        for line in strip.chunks_exact(width * 4) {
            // Each value as its difference from the pixel before.
            let mut before = [0u8; 4];
            for pixel in line.as_chunks::<4>().0 {
                for c in 0..channels {
                    row.push(pixel[c].wrapping_sub(before[c]));
                }
                before = *pixel;
            }
        }
        lzw(row)
    });

    let mut out = b"II*\0\0\0\0\0".to_vec();
    let mut offsets = Vec::with_capacity(n);
    for strip in &strips {
        offsets.push(out.len() as u32);
        out.extend_from_slice(strip);
        if out.len() % 2 == 1 {
            out.push(0);
        }
    }
    if out.len() as u64 > u64::from(u32::MAX) - (1 << 20) {
        return Err("a TIFF cannot be larger than 4 GB; reduce the figure size or the dpi".into());
    }
    let long = |values: &[u32]| {
        values
            .iter()
            .flat_map(|v| v.to_le_bytes())
            .collect::<Vec<u8>>()
    };
    let short = |values: &[u16]| {
        values
            .iter()
            .flat_map(|v| v.to_le_bytes())
            .collect::<Vec<u8>>()
    };
    let text = |s: &str| [s.replace('\0', " ").as_bytes(), b"\0"].concat();
    let sizes: Vec<u32> = strips.iter().map(|s| s.len() as u32).collect();
    let resolution = long(&[(dpi * 1000.0).round() as u32, 1000]);
    // In order of their tags, as they have to be.
    let mut entries: Vec<(u16, u16, Vec<u8>)> = vec![
        (256, LONG, long(&[width as u32])),
        (257, LONG, long(&[height as u32])),
        (258, SHORT, short(&[8, 8, 8, 8][..channels])),
        (259, SHORT, short(&[5])), // LZW
        (262, SHORT, short(&[2])), // RGB
    ];
    if let Some(title) = title {
        entries.push((269, ASCII, text(title)));
    }
    if let Some(description) = description {
        entries.push((270, ASCII, text(description)));
    }
    entries.extend([
        (273, LONG, long(&offsets)),
        (277, SHORT, short(&[channels as u16])),
        (278, LONG, long(&[STRIP_ROWS as u32])),
        (279, LONG, long(&sizes)),
        (282, RATIONAL, resolution.clone()),
        (283, RATIONAL, resolution),
        (296, SHORT, short(&[2])), // per inch
        (317, SHORT, short(&[2])), // the differences
    ]);
    if !opaque {
        entries.push((338, SHORT, short(&[2]))); // the fourth channel is opacity
    }

    let mut directory = (entries.len() as u16).to_le_bytes().to_vec();
    for (tag, kind, bytes) in entries {
        let size = match kind {
            ASCII => 1,
            SHORT => 2,
            LONG => 4,
            _ => 8,
        };
        directory.extend(tag.to_le_bytes());
        directory.extend(kind.to_le_bytes());
        directory.extend(((bytes.len() / size) as u32).to_le_bytes());
        if bytes.len() <= 4 {
            directory.extend(&bytes);
            directory.resize(directory.len() + 4 - bytes.len(), 0);
        } else {
            directory.extend((out.len() as u32).to_le_bytes());
            out.extend(&bytes);
            if out.len() % 2 == 1 {
                out.push(0);
            }
        }
    }
    let at = (out.len() as u32).to_le_bytes();
    out[4..8].copy_from_slice(&at);
    out.extend(directory);
    out.extend([0; 4]); // no other image
    Ok(out)
}

const CLEAR: u32 = 256;
const END: u32 = 257;
/// The slots for sequences that have a code, a power of two.
const SLOTS: usize = 1 << 13;
const EMPTY: u32 = u32::MAX;

/// Bits written from the highest down.
struct Bits {
    out: Vec<u8>,
    held: u64,
    count: u32,
    /// Of the codes now.
    width: u32,
}

impl Bits {
    fn write(&mut self, code: u32) {
        self.held = self.held << self.width | u64::from(code);
        self.count += self.width;
        while self.count >= 8 {
            self.count -= 8;
            self.out.push((self.held >> self.count) as u8);
        }
    }

    /// Count a sequence that got the code `next`. Codes get longer one early, which TIFF
    /// has from its first writers. Whether the table is full, and starts over.
    fn grow(&mut self, next: u32) -> bool {
        match next {
            511 | 1023 | 2047 => self.width += 1,
            4094 => {
                self.write(CLEAR);
                self.width = 9;
                return true;
            }
            _ => {}
        }
        false
    }
}

/// `data` compressed the way TIFF does.
fn lzw(data: &[u8]) -> Vec<u8> {
    let mut bits = Bits {
        out: Vec::with_capacity(data.len() / 4),
        held: 0,
        count: 0,
        width: 9,
    };
    // By hash: a sequence as the code of all but its last byte and that byte, and its code.
    let mut table = vec![(EMPTY, 0u32); SLOTS];
    let mut next = 258;
    bits.write(CLEAR);
    let mut bytes = data.iter();
    let Some(&first) = bytes.next() else {
        bits.write(END);
        bits.width = 7;
        bits.write(0);
        return bits.out;
    };
    let mut code = u32::from(first);
    for &byte in bytes {
        let key = code << 8 | u32::from(byte);
        let mut slot = key.wrapping_mul(0x9E37_79B1) as usize >> 19;
        while table[slot].0 != key && table[slot].0 != EMPTY {
            slot = (slot + 1) % SLOTS;
        }
        if table[slot].0 == key {
            code = table[slot].1;
            continue;
        }
        bits.write(code);
        code = u32::from(byte);
        table[slot] = (key, next);
        if bits.grow(next) {
            table.fill((EMPTY, 0));
            next = 257;
        }
        next += 1;
    }
    bits.write(code);
    bits.grow(next); // a reader counts one here too
    bits.write(END);
    bits.width = 7;
    bits.write(0); // fill the last byte
    bits.out
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What a reader makes of LZW data, by the TIFF 6.0 specification.
    fn unpack(data: &[u8]) -> Vec<u8> {
        let mut out = Vec::new();
        let mut table: Vec<Vec<u8>> = Vec::new();
        let (mut at, mut width, mut old) = (0usize, 9usize, None::<usize>);
        loop {
            let code = (0..width).fold(0usize, |code, i| {
                let bit = data[(at + i) / 8] >> (7 - (at + i) % 8) & 1;
                code << 1 | usize::from(bit)
            });
            at += width;
            if code == END as usize {
                return out;
            }
            if code == CLEAR as usize {
                table = (0..258).map(|i| vec![i as u8]).collect();
                (width, old) = (9, None);
                continue;
            }
            if let Some(old) = old {
                let mut new: Vec<u8> = table[old].clone();
                new.push(if code < table.len() {
                    table[code][0]
                } else {
                    new[0]
                });
                table.push(new);
            }
            out.extend(&table[code]);
            old = Some(code);
            width = match table.len() {
                ..511 => 9,
                511..1023 => 10,
                1023..2047 => 11,
                _ => 12,
            };
        }
    }

    #[test]
    fn lzw_is_read_back() {
        let mut state = 1u32;
        let mut noise = || {
            state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            (state >> 24) as u8
        };
        let noisy: Vec<u8> = (0..70_000).map(|_| noise()).collect();
        let few: Vec<u8> = (0..70_000).map(|_| noise() % 3).collect();
        for data in [&noisy, &few, &vec![7; 70_000]] {
            // Every length around those at which codes get longer.
            for n in (0..1_100).chain(3_700..3_900).chain([20_000, 70_000]) {
                assert_eq!(unpack(&lzw(&data[..n])), data[..n], "{n} bytes");
            }
        }
    }
}
