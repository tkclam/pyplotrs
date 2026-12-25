from __future__ import annotations

import struct
import zlib

import pytest

import pyplotrs as pp


@pytest.fixture(autouse=True)
def bundled_font():
    """Render with the bundled font so results do not depend on the host."""
    pp.set_theme(font_family=("Liberation Sans",))
    yield
    pp.set_theme()


def decode_png(data: bytes) -> tuple[int, int, list[bytes]]:
    """``(width, height, rows)`` of an 8-bit RGB or RGBA PNG; each row is RGBA bytes."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, width, size = 8, b"", 0, 4
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        kind = data[pos + 4 : pos + 8]
        body = data[pos + 8 : pos + 8 + length]
        if kind == b"IHDR":
            width, height, depth, color = struct.unpack(">IIBB", body[:10])
            assert depth == 8 and color in (2, 6), "expected 8-bit RGB or RGBA"
            size = 3 if color == 2 else 4
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    raw = zlib.decompress(idat)
    stride = width * size
    rows: list[bytes] = []
    prev = bytearray(stride)
    for y in range(height):
        f = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)])
        if f == 1:
            for i in range(size, stride):
                line[i] = (line[i] + line[i - size]) & 255
        elif f == 2:
            line = bytearray((a + b) & 255 for a, b in zip(line, prev, strict=True))
        elif f:
            for i in range(stride):
                a, c = (line[i - size], prev[i - size]) if i >= size else (0, 0)
                b = prev[i]
                if f == 3:
                    guess = (a + b) // 2
                else:
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                    guess = a if pa <= pb and pa <= pc else b if pb <= pc else c
                line[i] = (line[i] + guess) & 255
        row = bytearray(b"\xff" * (width * 4))
        for channel in range(size):
            row[channel::4] = line[channel::size]
        rows.append(bytes(row))
        prev = line
    return width, height, rows


def pixel(rows: list[bytes], x: int, y: int) -> tuple[int, int, int, int]:
    r = rows[y]
    return r[4 * x], r[4 * x + 1], r[4 * x + 2], r[4 * x + 3]
