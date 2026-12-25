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


def known(*findings: str) -> pytest.MarkDecorator:
    """Marks a test of a known defect. It fails loudly once the defect is fixed."""
    return pytest.mark.xfail(strict=True, reason=", ".join(findings))


def decode_png(data: bytes) -> tuple[int, int, list[bytes]]:
    """``(width, height, rows)`` of an 8-bit RGBA PNG; each row is RGBA bytes."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, width = 8, b"", 0
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        kind = data[pos + 4 : pos + 8]
        body = data[pos + 8 : pos + 8 + length]
        if kind == b"IHDR":
            width, height, depth, color = struct.unpack(">IIBB", body[:10])
            assert (depth, color) == (8, 6), "expected 8-bit RGBA"
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    raw = zlib.decompress(idat)
    stride = width * 4
    rows: list[bytes] = []
    prev = bytearray(stride)
    for y in range(height):
        f = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)])
        if f == 1:
            for i in range(4, stride):
                line[i] = (line[i] + line[i - 4]) & 255
        elif f == 2:
            line = bytearray((a + b) & 255 for a, b in zip(line, prev, strict=True))
        elif f:
            for i in range(stride):
                a, c = (line[i - 4], prev[i - 4]) if i >= 4 else (0, 0)
                b = prev[i]
                if f == 3:
                    guess = (a + b) // 2
                else:
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                    guess = a if pa <= pb and pa <= pc else b if pb <= pc else c
                line[i] = (line[i] + guess) & 255
        rows.append(bytes(line))
        prev = line
    return width, height, rows


def pixel(rows: list[bytes], x: int, y: int) -> tuple[int, int, int, int]:
    r = rows[y]
    return r[4 * x], r[4 * x + 1], r[4 * x + 2], r[4 * x + 3]
