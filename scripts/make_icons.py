"""Generate DishaSaarthi PWA icon PNGs without external dependencies.

Draws a graphite background with a single indigo route marker and an off-white
center; the maskable variant keeps the motif inside the safe zone.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

ICONS_DIR = Path(__file__).resolve().parent.parent / "frontend" / "icons"

BG = (28, 28, 34)        # graphite page background
INDIGO = (79, 70, 229)   # single restrained accent
OFFWHITE = (242, 239, 233)


def _chunk(tag: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + tag
        + payload
        + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
    )


def _write_png(path: Path, size: int, scale: float) -> None:
    rows = []
    cx = cy = size / 2
    r_outer = 0.30 * size * scale
    r_inner = 0.14 * size * scale
    for y in range(size):
        row = bytearray([0])  # filter type 0
        for x in range(size):
            d_outer = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
            d_inner = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
            if d_inner <= r_inner:
                color = OFFWHITE
            elif d_outer <= r_outer:
                color = INDIGO
            else:
                color = BG
            row.extend(color)
        rows.append(bytes(row))
    raw = b"".join(rows)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)  # 8-bit RGB
    png = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw, 9))
        + _chunk(b"IEND", b"")
    )
    path.write_bytes(png)
    print(f"Wrote {path} ({size}x{size}, {len(png)} bytes)")


def main() -> None:
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    _write_png(ICONS_DIR / "icon-192.png", 192, scale=1.0)
    _write_png(ICONS_DIR / "icon-512.png", 512, scale=1.0)
    _write_png(ICONS_DIR / "icon-maskable-512.png", 512, scale=0.6)


if __name__ == "__main__":
    main()
