#!/usr/bin/env python3
"""pngkit — a pure-standard-library raster toolkit for LOCAL figure edits.

Why it exists: the platform AI edits the figure with an image model, but the
Skill must still be able to (1) read the bytes back, (2) prove which pixels
changed and which did not, and (3) build the before/after comparison — offline,
with no NumPy/PIL. This module therefore implements the minimum PNG codec plus
the geometry/diff helpers the guard needs.

Supported PNG subset (decode): 8-bit, non-interlaced, colour types 0/2/3/4/6,
filters 0-4. Everything else raises `RasterError`, and the caller records an
honest `unsupported_raster` reason instead of guessing.

Supported PNG subset (encode): 8-bit RGBA (colour type 6), filter 0.

All functions are deterministic: same bytes in -> same bytes out.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import pathlib
import struct
import zlib

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
REQUIRED_PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
TEXT_SUFFIXES = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".py",
                 ".sh", ".js", ".css", ".svg", ".html", ".tex", ".gitignore", ""}


class RasterError(Exception):
    """Raised when a raster cannot be read exactly; callers must record it, never crash."""


# --------------------------------------------------------------------------- format
def sniff_format(path) -> str:
    p = pathlib.Path(path)
    head = p.read_bytes()[:16] if p.exists() else b""
    if head.startswith(PNG_MAGIC):
        return "png"
    if head[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:2] == b"BM":
        return "bmp"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if head[:5] in (b"<?xml", b"<svg ") or b"<svg" in head:
        return "svg"
    if head[:5] == b"%PDF-":
        return "pdf"
    return "text" if p.suffix.lower() in TEXT_SUFFIXES else "unknown"


def read_dimensions(path):
    """Best-effort (width, height) from a file header. Returns None on failure."""
    p = pathlib.Path(path)
    if not p.exists():
        return None
    data = p.read_bytes()[:4096]
    try:
        if data.startswith(PNG_MAGIC):
            return struct.unpack(">II", data[16:24])
        if data[:3] == b"\xff\xd8\xff":
            pos = 2
            while pos + 9 < len(data):
                if data[pos] != 0xFF:
                    pos += 1
                    continue
                marker = data[pos + 1]
                if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                    pos += 2
                    continue
                seg_len = struct.unpack(">H", data[pos + 2:pos + 4])[0]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                              0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", data[pos + 5:pos + 9])
                    return (w, h)
                pos += 2 + seg_len
            return None
        if data[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", data[6:10])
        if data[:2] == b"BM":
            return struct.unpack("<ii", data[18:26])
        if data[:4] == b"II*\x00":
            ifd = struct.unpack("<I", data[4:8])[0]
            count = struct.unpack("<H", data[ifd:ifd + 2])[0]
            for k in range(count):
                off = ifd + 2 + 12 * k
                tag, typ, cnt = struct.unpack("<HHI", data[off:off + 8])
                if tag in (256, 257) and cnt == 1:
                    val = struct.unpack("<I", data[off + 8:off + 12])[0]
                    return (val, val)
        if data[:4] == b"MM\x00*":
            return None
    except Exception:  # noqa: BLE001 - header math is best-effort
        return None
    return None


def is_raster(path) -> bool:
    return sniff_format(path) in ("png", "jpeg", "gif", "bmp", "tiff")


# --------------------------------------------------------------------------- decode
def read_png(path):
    """Return (width, height, bytearray RGBA). Raises RasterError."""
    p = pathlib.Path(path)
    if not p.exists():
        raise RasterError("file missing: %s" % p)
    data = p.read_bytes()
    if not data.startswith(PNG_MAGIC):
        raise RasterError("not a PNG: %s" % p)
    pos, ihdr, idat, plte, trns = 8, None, bytearray(), None, None
    while pos + 8 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        ctype = data[pos + 4:pos + 8].decode("latin1")
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == "IHDR":
            ihdr = chunk
        elif ctype == "IDAT":
            idat.extend(chunk)
        elif ctype == "PLTE":
            plte = chunk
        elif ctype == "tRNS":
            trns = chunk
        elif ctype == "IEND":
            break
    if ihdr is None or len(ihdr) < 13:
        raise RasterError("missing IHDR")
    width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(
        ">IIBBBBB", ihdr[:13])
    if comp != 0 or filt != 0:
        raise RasterError("unsupported compression/filter method")
    if interlace != 0:
        raise RasterError("interlaced PNG unsupported")
    if bit_depth != 8:
        raise RasterError("bit depth %d unsupported (only 8)" % bit_depth)
    if color_type not in REQUIRED_PNG_CHANNELS:
        raise RasterError("colour type %d unsupported" % color_type)
    if width <= 0 or height <= 0:
        raise RasterError("degenerate image %dx%d" % (width, height))
    channels = REQUIRED_PNG_CHANNELS[color_type]
    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    if len(raw) < height * (stride + 1):
        raise RasterError("truncated IDAT")
    rows = bytearray(width * height * channels)
    prev = bytearray(stride)
    off = 0
    for y in range(height):
        ft = raw[off]
        off += 1
        cur = bytearray(raw[off:off + stride])
        off += stride
        if ft == 1:
            for i in range(channels, stride):
                cur[i] = (cur[i] + cur[i - channels]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                cur[i] = (cur[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                left = cur[i - channels] if i >= channels else 0
                cur[i] = (cur[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                a = cur[i - channels] if i >= channels else 0
                b = prev[i]
                c = prev[i - channels] if i >= channels else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                cur[i] = (cur[i] + pr) & 0xFF
        elif ft != 0:
            raise RasterError("filter type %d unsupported" % ft)
        rows[y * stride:(y + 1) * stride] = cur
        prev = cur
    pix = bytearray(width * height * 4)
    if color_type == 6:
        pix[:] = rows
    elif color_type == 2:
        for i in range(width * height):
            pix[4 * i] = rows[3 * i]
            pix[4 * i + 1] = rows[3 * i + 1]
            pix[4 * i + 2] = rows[3 * i + 2]
            pix[4 * i + 3] = 255
    elif color_type == 0:
        for i in range(width * height):
            v = rows[i]
            pix[4 * i] = pix[4 * i + 1] = pix[4 * i + 2] = v
            pix[4 * i + 3] = 255
    elif color_type == 4:
        for i in range(width * height):
            v = rows[2 * i]
            pix[4 * i] = pix[4 * i + 1] = pix[4 * i + 2] = v
            pix[4 * i + 3] = rows[2 * i + 1]
    else:
        if plte is None:
            raise RasterError("palette PNG without PLTE")
        alpha = list(trns) if trns else []
        for i in range(width * height):
            idx = rows[i]
            if 3 * idx + 2 >= len(plte):
                raise RasterError("palette index out of range")
            pix[4 * i] = plte[3 * idx]
            pix[4 * i + 1] = plte[3 * idx + 1]
            pix[4 * i + 2] = plte[3 * idx + 2]
            pix[4 * i + 3] = alpha[idx] if idx < len(alpha) else 255
    return width, height, pix


def write_png(path, width, height, pix):
    """Write an 8-bit RGBA PNG (filter 0, deterministic). pix is w*h*4 bytes."""
    if len(pix) != width * height * 4:
        raise RasterError("pixel buffer %d != %d" % (len(pix), width * height * 4))
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        raw.extend(pix[y * stride:(y + 1) * stride])

    def chunk(tag: bytes, body: bytes) -> bytes:
        return (len(body).to_bytes(4, "big") + tag + body
                + zlib.crc32(tag + body).to_bytes(4, "big"))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    blob = (PNG_MAGIC + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))
    pathlib.Path(path).write_bytes(blob)
    return len(blob)


# --------------------------------------------------------------------------- geometry
def norm_to_px(rect, width, height):
    """Normalised rect [x0,y0,x1,y1] in [0,1] -> clamped pixel rect (x0,y0,x1,y1)."""
    x0, y0, x1, y1 = (float(v) for v in rect)
    px0 = max(0, min(width - 1, int(round(x0 * width))))
    py0 = max(0, min(height - 1, int(round(y0 * height))))
    px1 = max(px0 + 1, min(width, int(round(x1 * width))))
    py1 = max(py0 + 1, min(height, int(round(y1 * height))))
    return px0, py0, px1, py1


def norm_point(point, width, height):
    """Normalised polygon vertex [x,y] -> continuous pixel vertex (x,y).

    Unlike a rect's x1/y1 (exclusive pixel edge), a polygon vertex at 1.0
    denotes the canvas boundary `width` / `height`; clamping it to width-1
    would silently drop the last column/row of a target touching the edge.
    Out-of-range vertices are clamped to the canvas for tolerant rendering.
    """
    x = max(0.0, min(1.0, float(point[0])))
    y = max(0.0, min(1.0, float(point[1])))
    px = min(width, max(0, int(round(x * width))))
    py = min(height, max(0, int(round(y * height))))
    return px, py


def rect_area_ratio(rect_px, width, height):
    x0, y0, x1, y1 = rect_px
    return ((x1 - x0) * (y1 - y0)) / float(max(1, width * height))


def blend_fill_rect(pix, width, height, rect_px, rgba, alpha):
    """Alpha-blend a solid colour into a pixel rect (RGB only, alpha preserved)."""
    x0, y0, x1, y1 = rect_px
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(width, x1), min(height, y1)
    r, g, b = rgba[0], rgba[1], rgba[2]
    inv = 1.0 - alpha
    for y in range(y0, y1):
        base = y * width
        for x in range(x0, x1):
            i = 4 * (base + x)
            pix[i] = int(pix[i] * inv + r * alpha)
            pix[i + 1] = int(pix[i + 1] * inv + g * alpha)
            pix[i + 2] = int(pix[i + 2] * inv + b * alpha)


def draw_rect_outline(pix, width, height, rect_px, rgba, thickness):
    x0, y0, x1, y1 = rect_px
    for t in range(thickness):
        for y in (y0 + t, y1 - 1 - t):
            if 0 <= y < height:
                blend_fill_rect(pix, width, height, (x0, y, x1, y + 1), rgba, 1.0)
        for x in (x0 + t, x1 - 1 - t):
            if 0 <= x < width:
                blend_fill_rect(pix, width, height, (x, y0, x + 1, y1), rgba, 1.0)


def blend_fill_poly(pix, width, height, points_px, rgba, alpha):
    """Even-odd scanline fill for a normalised polygon (deterministic)."""
    if len(points_px) < 3:
        return
    ys = [p[1] for p in points_px]
    y0, y1 = max(0, int(min(ys))), min(height, int(max(ys)) + 1)
    for y in range(y0, y1):
        yc = y + 0.5
        xs = []
        n = len(points_px)
        for k in range(n):
            ax, ay = points_px[k]
            bx, by = points_px[(k + 1) % n]
            if (ay <= yc < by) or (by <= yc < ay):
                t = (yc - ay) / (by - ay) if by != ay else 0.0
                xs.append(ax + t * (bx - ax))
        xs.sort()
        for k in range(0, len(xs) - 1, 2):
            xa = max(0, int(round(xs[k])))
            xb = min(width, int(round(xs[k + 1])))
            if xb > xa:
                blend_fill_rect(pix, width, height, (xa, y, xb, y + 1), rgba, alpha)


# --------------------------------------------------------------------------- diff
def channel_delta(base, edited, index):
    j = 4 * index
    return max(abs(base[j] - edited[j]), abs(base[j + 1] - edited[j + 1]),
               abs(base[j + 2] - edited[j + 2]))


def diff_masks(base, edited, width, height, tol):
    """Return (changed_mask bytearray 0/1, changed_count, bbox or None)."""
    mask = bytearray(width * height)
    count = 0
    x0, y0, x1, y1 = width, height, -1, -1
    for i in range(width * height):
        if channel_delta(base, edited, i) > tol:
            mask[i] = 1
            count += 1
            x = i % width
            y = i // width
            if x < x0:
                x0 = x
            if y < y0:
                y0 = y
            if x > x1:
                x1 = x
            if y > y1:
                y1 = y
    bbox = None if count == 0 else (x0, y0, x1 + 1, y1 + 1)
    return mask, count, bbox


def mask_count_inside(mask, width, height, rect_px):
    x0, y0, x1, y1 = rect_px
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(width, x1), min(height, y1)
    n = 0
    for y in range(y0, y1):
        row = y * width
        n += sum(mask[row + x0:row + x1])
    return n


def mask_count_inside_poly(mask, width, height, points_px):
    n = 0
    ys = [p[1] for p in points_px]
    y0, y1 = max(0, int(min(ys))), min(height, int(max(ys)) + 1)
    for y in range(y0, y1):
        yc = y + 0.5
        xs = []
        m = len(points_px)
        for k in range(m):
            ax, ay = points_px[k]
            bx, by = points_px[(k + 1) % m]
            if (ay <= yc < by) or (by <= yc < ay):
                t = (yc - ay) / (by - ay) if by != ay else 0.0
                xs.append(ax + t * (bx - ax))
        xs.sort()
        row = y * width
        for k in range(0, len(xs) - 1, 2):
            xa = max(0, int(round(xs[k])))
            xb = min(width, int(round(xs[k + 1])))
            if xb > xa:
                n += sum(mask[row + xa:row + xb])
    return n


def region_identity_ratio(mask, width, height, rect_px):
    x0, y0, x1, y1 = rect_px
    area = max(1, (x1 - x0) * (y1 - y0))
    return 1.0 - (mask_count_inside(mask, width, height, rect_px) / float(area))


def bbox_within_grown(bbox, rect_px, growth):
    if bbox is None:
        return True
    x0, y0, x1, y1 = rect_px
    gw = (x1 - x0) * growth
    gh = (y1 - y0) * growth
    return (bbox[0] >= x0 - gw and bbox[1] >= y0 - gh
            and bbox[2] <= x1 + gw and bbox[3] <= y1 + gh)


# --------------------------------------------------------------------------- compose
def compose_panels(panels, gap, background=(255, 255, 255, 255)):
    """Horizontal composition of (width, height, pix) panels with a gap."""
    height = max(p[1] for p in panels)
    width = sum(p[0] for p in panels) + gap * (len(panels) - 1)
    out = bytearray(width * height * 4)
    for i in range(width * height):
        out[4 * i:4 * i + 4] = bytes(background)
    xoff = 0
    for w, h, pix in panels:
        for y in range(h):
            src = y * w * 4
            dst = (y * width + xoff) * 4
            out[dst:dst + w * 4] = pix[src:src + w * 4]
        xoff += w + gap
    return width, height, out


def diff_panel(base, edited, width, height, tol, background=(255, 255, 255, 255),
               highlight=(220, 30, 30, 255)):
    """White panel with changed pixels painted in the highlight colour."""
    mask, _count, _bbox = diff_masks(base, edited, width, height, tol)
    panel = bytearray(width * height * 4)
    for i in range(width * height):
        panel[4 * i:4 * i + 4] = bytes(background)
    for i in range(width * height):
        if mask[i]:
            j = 4 * i
            panel[j:j + 3] = bytes(highlight[:3])
    return width, height, panel
