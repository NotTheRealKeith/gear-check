"""Draws Gear Check's logo and saves it as assets/gearcheck.ico (Windows icon) and assets/gearcheck.png.

The logo: a gold gear with a green check mark over it, on a dark rounded square, in Gear Check's own
colours (app/colours.py). Plain Python only (no image library): each pixel is worked out from simple
shapes, with 4 x 4 samples per pixel for smooth edges, and the PNG / ICO files are written by hand.

Run it again after changing the drawing:   py -3 tools/make_icon.py
"""
import math
import os
import struct
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "assets")
SIZES = (16, 24, 32, 48, 64, 128, 256)   # what Windows picks from for the taskbar, desktop, Explorer
SAMPLES = 4                              # per pixel side, for anti-aliasing

BACKGROUND = (0x1f, 0x23, 0x2b)   # BG2
BORDER = (0x3a, 0x40, 0x4b)       # DIVIDER
GOLD = (0xe0, 0xb2, 0x3a)
GOLD_DARK = (0x8a, 0x66, 0x14)
GREEN = (0x4c, 0xd9, 0x64)
OUTLINE = (0x15, 0x17, 0x1c)      # BG, around the check so it stands off the gear


# --- shapes, in a 0..1 square ---

def in_rounded_square(x, y, margin=0.04, radius=0.2):
    lo, hi = margin, 1 - margin
    if not (lo <= x <= hi and lo <= y <= hi):
        return False
    cx = min(max(x, lo + radius), hi - radius)
    cy = min(max(y, lo + radius), hi - radius)
    return (x - cx) ** 2 + (y - cy) ** 2 <= radius ** 2


def gear_radius(angle, teeth=8, inner=0.27, outer=0.35):
    """The gear's edge at an angle: flat-topped teeth with sloped sides."""
    t = (angle * teeth / (2 * math.pi)) % 1.0
    if t < 0.30:
        k = 1.0
    elif t < 0.42:
        k = 1 - (t - 0.30) / 0.12
    elif t < 0.88:
        k = 0.0
    else:
        k = (t - 0.88) / 0.12
    return inner + (outer - inner) * k


def in_gear(x, y, cx=0.5, cy=0.5, hole=0.12):
    dx, dy = x - cx, y - cy
    r = math.hypot(dx, dy)
    return hole <= r <= gear_radius(math.atan2(dy, dx))


def near_polyline(x, y, points, width):
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        vx, vy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, ((x - x1) * vx + (y - y1) * vy) / (vx * vx + vy * vy)))
        if math.hypot(x - (x1 + t * vx), y - (y1 + t * vy)) <= width / 2:
            return True
    return False


CHECK = [(0.30, 0.55), (0.45, 0.70), (0.76, 0.34)]


def colour_at(x, y):
    """The logo's colour at one point, or None for transparent."""
    if not in_rounded_square(x, y):
        return None
    if near_polyline(x, y, CHECK, 0.11):
        return GREEN
    if near_polyline(x, y, CHECK, 0.19):
        return OUTLINE
    if in_gear(x, y):
        # a little shading: lighter at the top left
        return GOLD if (x + y) < 1.05 else GOLD_DARK if math.hypot(x - 0.5, y - 0.5) > 0.31 else GOLD
    if not in_rounded_square(x, y, margin=0.07, radius=0.17):
        return BORDER
    return BACKGROUND


def render(size):
    """RGBA rows for one icon size."""
    rows = []
    n = SAMPLES
    for py in range(size):
        row = bytearray()
        for px in range(size):
            r = g = b = a = 0
            for sy in range(n):
                for sx in range(n):
                    c = colour_at((px + (sx + 0.5) / n) / size, (py + (sy + 0.5) / n) / size)
                    if c:
                        r += c[0]; g += c[1]; b += c[2]; a += 1
            if a:
                row += bytes((r // a, g // a, b // a, 255 * a // (n * n)))
            else:
                row += bytes(4)
        rows.append(bytes(row))
    return rows


def png_bytes(rows, size):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + row for row in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def ico_bytes(pngs):
    """An .ico holding one PNG per size (Windows Vista and later read PNG icons)."""
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, data = b"", b""
    for size, png in pngs:
        s = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", s, s, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    return header + entries + data


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    pngs = [(size, png_bytes(render(size), size)) for size in SIZES]
    with open(os.path.join(OUT_DIR, "gearcheck.ico"), "wb") as f:
        f.write(ico_bytes(pngs))
    with open(os.path.join(OUT_DIR, "gearcheck.png"), "wb") as f:
        f.write(dict(pngs)[256])
    print("Saved assets/gearcheck.ico and assets/gearcheck.png")


if __name__ == "__main__":
    main()
