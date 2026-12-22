#!/usr/bin/env python3
"""raster.py -- dependency-free PNG codec, text metrics, PDF writer, renderer chain.

Standard library only. All limits come from resources/deck-policy.json (the
single constant source):
  latin_char_width_factor / cjk_char_width_factor / line_height_factor
  overflow_ratio_warn / overflow_ratio_critical / overflow_ratio_tolerance
  render_timeout_seconds

Honesty rules implemented here:
  * a real render records the exact backend that produced it;
  * a backend that is not installed is reported as not_exercised with its reason;
  * the bundled PDF writer substitutes theme fonts with a Latin base-14 font and
    a predefined CJK CID font (declared in the font_substitution record), because
    embedding arbitrary theme fonts offline is not possible;
  * the geometry preview fallback is labelled glyph_fidelity='box_glyph'.

Public data tables (not thresholds): the Helvetica advance-width table below is
the standard Adobe Helvetica AFM data in units of 1000 em.
"""
from __future__ import annotations

import io
import os
import re
import shutil
import struct
import subprocess
import zlib

EMU_PER_POINT = 12700.0


def emu_to_pt(value: float) -> float:
    return float(value) / EMU_PER_POINT


def pt_to_emu(value: float) -> int:
    return int(round(float(value) * EMU_PER_POINT))


# ----------------------------------------------------------------------------
# PNG (encode + decode), stdlib only
# ----------------------------------------------------------------------------


def png_encode(width: int, height: int, rows: list[list[tuple[int, int, int]]]) -> bytes:
    """8-bit RGB PNG from rows of (r,g,b) tuples; deterministic bytes."""
    raw = bytearray()
    for row in rows:
        raw.append(0)                                   # filter type 0 (None)
        for px in row:
            raw.extend((px[0] & 0xFF, px[1] & 0xFF, px[2] & 0xFF))
    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))
    out = bytearray(b"\x89PNG\r\n\x1a\n")
    out += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    out += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    out += chunk(b"IEND", b"")
    return bytes(out)


def png_decode(data: bytes) -> dict:
    """Decode a non-interlaced 8-bit PNG (RGB/RGBA/gray) into RGB rows."""
    if not data.startswith(b"\x89PNG"):
        raise ValueError("not a PNG")
    pos, width, height, bit_depth, colour, interlace, idat = 8, 0, 0, 0, 0, 0, b""
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        tag = data[pos + 4:pos + 8]
        payload = data[pos + 8:pos + 8 + length]
        if tag == b"IHDR":
            width, height, bit_depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", payload)
        elif tag == b"IDAT":
            idat += payload
        elif tag == b"IEND":
            break
        pos += 12 + length
    if bit_depth != 8 or interlace != 0 or colour not in (0, 2, 4, 6):
        raise ValueError("unsupported PNG variant (bit_depth=%d colour=%d interlace=%d)"
                         % (bit_depth, colour, interlace))
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[colour]
    raw = zlib.decompress(idat)
    stride = width * channels
    rows, prev = [], bytearray(stride)
    offset = 0
    for _ in range(height):
        filter_type = raw[offset]
        offset += 1
        line = bytearray(raw[offset:offset + stride])
        offset += stride
        if filter_type == 0:                          # fast path: no per-byte work
            rows.append([(line[i], line[i + 1] if channels > 2 else line[i],
                          line[i + 2] if channels > 2 else line[i])
                         for i in range(0, stride, channels)])
            prev = line
            continue
        for i in range(stride):
            left = line[i - channels] if i >= channels else 0
            up = prev[i]
            up_left = prev[i - channels] if i >= channels else 0
            if filter_type == 1:
                line[i] = (line[i] + left) & 0xFF
            elif filter_type == 2:
                line[i] = (line[i] + up) & 0xFF
            elif filter_type == 3:
                line[i] = (line[i] + ((left + up) >> 1)) & 0xFF
            elif filter_type == 4:
                p = left + up - up_left
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - up_left)
                pred = left if (pa <= pb and pa <= pc) else (up if pb <= pc else up_left)
                line[i] = (line[i] + pred) & 0xFF
        rows.append([(line[i], line[i + 1] if channels > 2 else line[i],
                      line[i + 2] if channels > 2 else line[i])
                     for i in range(0, stride, channels)])
        prev = line
    return {"width": width, "height": height, "rows": rows, "channels": channels}


def png_info(data: bytes) -> dict:
    """Header-only PNG inspection (no full decode)."""
    if not data.startswith(b"\x89PNG"):
        return {"is_png": False}
    width, height, bit_depth, colour = struct.unpack(">IIBB", data[16:26])
    return {"is_png": True, "width": width, "height": height,
            "bit_depth": bit_depth, "colour_type": colour,
            "has_alpha": colour in (4, 6)}


def jpeg_info(data: bytes) -> dict:
    """SOF marker scan for JPEG dimensions."""
    if not data.startswith(b"\xff\xd8"):
        return {"is_jpeg": False}
    pos = 2
    while pos < len(data) - 1:
        if data[pos] != 0xFF:
            pos += 1
            continue
        marker = data[pos + 1]
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        length = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                      0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            height, width = struct.unpack(">HH", data[pos + 5:pos + 9])
            return {"is_jpeg": True, "width": width, "height": height, "progressive": marker == 0xC2}
        pos += 2 + length
    return {"is_jpeg": True, "width": 0, "height": 0}


# ----------------------------------------------------------------------------
# text metrics (one model, shared by the overflow estimator and the PDF writer)
# ----------------------------------------------------------------------------

HELV_AFM = {
    " ": 278, "!": 278, '"': 355, "#": 556, "$": 556, "%": 889, "&": 667, "'": 191,
    "(": 333, ")": 333, "*": 389, "+": 584, ",": 278, "-": 333, ".": 278, "/": 278,
    "0": 556, "1": 556, "2": 556, "3": 556, "4": 556, "5": 556, "6": 556, "7": 556,
    "8": 556, "9": 556, ":": 278, ";": 278, "<": 584, "=": 584, ">": 584, "?": 556,
    "@": 1015, "A": 667, "B": 667, "C": 722, "D": 722, "E": 667, "F": 611, "G": 778,
    "H": 722, "I": 278, "J": 500, "K": 667, "L": 556, "M": 833, "N": 722, "O": 778,
    "P": 667, "Q": 778, "R": 722, "S": 667, "T": 611, "U": 722, "V": 667, "W": 944,
    "X": 667, "Y": 667, "Z": 611, "[": 278, "\\": 278, "]": 278, "^": 469, "_": 556,
    "`": 333, "a": 556, "b": 556, "c": 500, "d": 556, "e": 556, "f": 278, "g": 556,
    "h": 556, "i": 222, "j": 222, "k": 500, "l": 222, "m": 833, "n": 556, "o": 556,
    "p": 556, "q": 556, "r": 333, "s": 500, "t": 278, "u": 556, "v": 500, "w": 722,
    "x": 500, "y": 500, "z": 500, "{": 334, "|": 260, "}": 334, "~": 584,
}


def is_cjk(ch: str) -> bool:
    code = ord(ch)
    return (0x3000 <= code <= 0x9FFF or 0xFF00 <= code <= 0xFFEF
            or 0x20000 <= code <= 0x2FFFF)


def char_width_em(ch: str, policy: dict) -> float:
    if is_cjk(ch):
        return float(policy.get("cjk_char_width_factor", 1.04))
    return HELV_AFM.get(ch, 556) / 1000.0


def text_width_pt(text: str, size_pt: float, policy: dict) -> float:
    return sum(char_width_em(ch, policy) for ch in text) * size_pt


def wrap_lines(text: str, width_pt: float, size_pt: float, policy: dict,
               max_lines: int = 200) -> list[str]:
    """Greedy wrap that keeps CJK breakable per character and Latin per word."""
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        if not paragraph:
            lines.append("")
            continue
        current = ""
        token = ""
        tokens: list[str] = []
        for ch in paragraph:
            if is_cjk(ch) or ch in " \t-":
                if token:
                    tokens.append(token)
                    token = ""
                tokens.append(ch)
            else:
                token += ch
        if token:
            tokens.append(token)
        for token_item in tokens:
            if token_item in (" ", "\t"):
                candidate = current + " "
                if text_width_pt(candidate, size_pt, policy) <= width_pt or not current:
                    current = candidate
                else:
                    lines.append(current.rstrip())
                    current = ""
                continue
            candidate = current + token_item
            if text_width_pt(candidate, size_pt, policy) <= width_pt or not current:
                current = candidate
            else:
                lines.append(current.rstrip())
                current = token_item.lstrip() if token_item in (" ", "\t") else token_item
        lines.append(current.rstrip())
        if len(lines) >= max_lines:
            break
    return lines or [""]


def estimate_text_block(paragraphs: list[dict], box_w_pt: float, box_h_pt: float,
                        policy: dict, default_size: float = 18.0) -> dict:
    """Machine-checkable overflow estimate with an attributed basis."""
    total_h = 0.0
    per_para = []
    line_factor = float(policy.get("line_height_factor", 1.25))
    for para in paragraphs:
        text = str(para.get("text", ""))
        size = float(para.get("size_pt") or default_size)
        indent = (228600 / 12700.0) * float(para.get("level", 0) or 0)
        available = max(1.0, box_w_pt - indent)
        lines = wrap_lines(text, available, size, policy)
        height = len(lines) * size * line_factor
        total_h += height
        per_para.append({"chars": len(text), "size_pt": size, "lines": len(lines),
                         "height_pt": round(height, 2), "level": para.get("level", 0)})
    ratio = (total_h / box_h_pt) if box_h_pt else 0.0
    warn = float(policy.get("overflow_ratio_warn", 0.95))
    critical = float(policy.get("overflow_ratio_critical", 1.10))
    level = "ok"
    if ratio > critical:
        level = "critical"
    elif ratio > warn:
        level = "warn"
    return {"estimated_height_pt": round(total_h, 2), "box_height_pt": round(box_h_pt, 2),
            "overflow_ratio": round(ratio, 4), "level": level,
            "lines_total": sum(p["lines"] for p in per_para), "per_paragraph": per_para,
            "limits": {"overflow_ratio_warn": warn, "overflow_ratio_critical": critical,
                       "line_height_factor": line_factor}}


# ----------------------------------------------------------------------------
# PDF writer (a real export artifact, honest about font substitution)
# ----------------------------------------------------------------------------

_GB_RANGES = ((0x3000, 0x303F), (0x3040, 0x30FF), (0x3100, 0x312F), (0x4E00, 0x9FFF),
              (0xF900, 0xFAFF), (0xFE30, 0xFE4F), (0xFF00, 0xFFEF))


def _is_gb(ch: str) -> bool:
    code = ord(ch)
    return any(low <= code <= high for low, high in _GB_RANGES)


class PdfWriter:
    """Minimal but valid PDF: text (Helvetica + predefined CJK CID), rects, images."""

    def __init__(self, page_size_pt: tuple[float, float], title: str = "deck export"):
        self.page_w, self.page_h = page_size_pt
        self.title = title
        self.pages: list[bytes] = []
        self.images: list[dict] = []                  # {name, data, kind, w, h}
        self.page_contents: list[list[str]] = []

    def begin_page(self) -> None:
        self.page_contents.append([])

    # -- drawing primitives -------------------------------------------------
    def rect(self, x: float, y_top: float, w: float, h: float,
             line_w: float = 0.5, fill_gray: float | None = None) -> None:
        if not self.page_contents:
            self.begin_page()
        ops = self.page_contents[-1]
        y = self.page_h - y_top - h
        if fill_gray is not None:
            value = max(0.0, min(1.0, fill_gray))
            ops.append("q %.3f g %.3f %.3f %.3f %.3f re f Q" % (value, x, y, w, h))
        if line_w and line_w > 0:
            ops.append("q %.3f w 0.55 G %.3f %.3f %.3f %.3f re S Q" % (line_w, x, y, w, h))

    def fill_rect_rgb(self, x: float, y_top: float, w: float, h: float,
                      rgb: tuple[float, float, float]) -> None:
        ops = self.page_contents[-1]
        y = self.page_h - y_top - h
        ops.append("q %.4f %.4f %.4f rg %.3f %.3f %.3f %.3f re f Q"
                   % (rgb[0], rgb[1], rgb[2], x, y, w, h))

    def text(self, x: float, y_top: float, runs: list[dict], max_em: float | None = None) -> float:
        """Draw runs [(text, size_pt, gray)] left to right; returns advance width."""
        ops = self.page_contents[-1]
        cursor = x
        for run in runs:
            content = str(run.get("text", ""))
            if not content:
                continue
            size = float(run.get("size_pt", 18.0))
            gray = float(run.get("gray", 0.0))
            cursor += self._emit(ops, cursor, y_top, content, size, gray)
        return cursor - x

    def _emit(self, ops: list[str], x: float, y_top: float, content: str,
              size: float, gray: float) -> float:
        advance = 0.0
        baseline = self.page_h - y_top - size * 0.8
        for segment, font in _segment_by_font(content):
            if not segment:
                continue
            width = text_width_pt(segment, size, {"cjk_char_width_factor": 1.0})
            ops.append("BT /%s %.3f Tf %.3f g %.3f %.3f Td %s Tj ET"
                       % (font, size, gray, x + advance, baseline,
                          _pdf_string(segment, font)))
            advance += width
        return advance

    def image(self, name: str, x: float, y_top: float, w: float, h: float) -> None:
        ops = self.page_contents[-1]
        y = self.page_h - y_top - h
        ops.append("q %.3f 0 0 %.3f %.3f %.3f cm /%s Do Q" % (w, h, x, y, name))

    def add_image(self, data: bytes, kind: str, width: int, height: int) -> str:
        name = "Im%d" % (len(self.images) + 1)
        self.images.append({"name": name, "data": data, "kind": kind,
                            "width": width, "height": height})
        return name

    # -- serialisation ------------------------------------------------------
    def build(self) -> bytes:
        objects: list[bytes] = []
        page_count = len(self.page_contents)

        def add(payload: bytes) -> int:
            objects.append(payload)
            return len(objects)

        font_helv = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
                        b"/Encoding /WinAnsiEncoding >>")
        cid = add(b"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light "
                  b"/CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 4 >> "
                  b"/DW 1000 >>")
        gb_enc = add(b"<< /Type /Encoding /BaseEncoding /UniGB-UCS2-H >>")
        font_cjk = add(("<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light "
                        "/Encoding /UniGB-UCS2-H /DescendantFonts [%d 0 R] >>"
                        % cid).encode())
        # image objects
        image_ids = {}
        for image in self.images:
            if image["kind"] == "jpeg":
                body = ((("<< /Type /XObject /Subtype /Image /Width %d /Height %d "
                          "/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode "
                          "/Length %d >>\nstream\n") % (image["width"], image["height"],
                                                        len(image["data"]))).encode()
                        + image["data"] + b"\nendstream")
            else:
                body = ((("<< /Type /XObject /Subtype /Image /Width %d /Height %d "
                          "/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "
                          "/Length %d >>\nstream\n") % (image["width"], image["height"],
                                                        len(image["data"]))).encode()
                        + image["data"] + b"\nendstream")
            image_ids[image["name"]] = add(body)
        resources = ("<< /Font << /F1 %d 0 R /F2 %d 0 R /F3 %d 0 R >> /XObject << %s >> "
                     "/ProcSet [/PDF /Text /ImageC] >>"
                     % (font_helv, font_cjk, gb_enc,
                        " ".join("/%s %d 0 R" % (n, i) for n, i in image_ids.items())))
        content_ids = []
        for ops in self.page_contents:
            stream = (" ".join(ops) + "\n").encode()
            content_ids.append(add(("<< /Length %d >>\nstream\n" % len(stream)).encode()
                                   + stream + b"\nendstream"))
        page_ids = []
        for index, cid_id in enumerate(content_ids):
            page_ids.append(add(("<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.3f %.3f] "
                                 "/Resources %s /Contents %d 0 R >>"
                                 % (0, self.page_w, self.page_h, resources, cid_id)).encode()))
        pages_id = add(("<< /Type /Pages /Count %d /Kids [%s] >>"
                        % (page_count, " ".join("%d 0 R" % p for p in page_ids))).encode())
        for i, page_id in enumerate(page_ids):
            # patch parent now that pages_id is known
            objects[page_id - 1] = objects[page_id - 1].replace(b"/Parent 0 0 R",
                                                                b"/Parent %d 0 R" % pages_id)
        info_id = add(("<< /Title (%s) /Producer (editable-academic-deck-compiler "
                       "bundled PDF writer) /CreationDate (D:19800101000000Z) >>"
                       % self.title.replace("(", "\\(").replace(")", "\\)")).encode())
        catalog_id = add(("<< /Type /Catalog /Pages %d 0 R /PageMode /UseNone >>"
                          % pages_id).encode())
        # assemble with xref
        out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        offsets = [0]
        for index, payload in enumerate(objects, start=1):
            offsets.append(len(out))
            out += ("%d 0 obj\n" % index).encode() + payload + b"\nendobj\n"
        xref = len(out)
        out += ("xref\n0 %d\n" % (len(objects) + 1)).encode()
        out += b"0000000000 65535 f \n"
        for offset in offsets[1:]:
            out += ("%010d 00000 n \n" % offset).encode()
        out += ("trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
                % (len(objects) + 1, catalog_id, info_id, xref)).encode()
        assert page_count == len(page_ids)
        return bytes(out)


def _segment_by_font(content: str) -> list[tuple[str, str]]:
    segments: list[tuple[str, str]] = []
    current, font = "", None
    for ch in content:
        want = "F2" if _is_gb(ch) else "F1"
        if font is None:
            font, current = want, ch
        elif want == font:
            current += ch
        else:
            segments.append((current, font))
            font, current = want, ch
    if current:
        segments.append((current, font))
    return segments


def _pdf_string(content: str, font: str) -> str:
    if font == "F2":
        units = "".join("%04X" % (ord(ch) if ord(ch) <= 0xFFFF else 0x003F) for ch in content)
        return "<%s>" % units if units else "()"
    escaped = (content.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)"))
    return "(%s)" % escaped


# ----------------------------------------------------------------------------
# rasterisation chain
# ----------------------------------------------------------------------------


def rasterise_pdf(pdf_bytes: bytes, out_dir: str, prefix: str = "slide", dpi: int = 120,
                  timeout: int = 120) -> dict:
    """PDF -> PNG per page. Chain: pdftoppm -> macOS CoreGraphics. Records the backend."""
    os.makedirs(out_dir, exist_ok=True)
    attempts: list[dict] = []
    # -- poppler ------------------------------------------------------------
    if shutil.which("pdftoppm"):
        pdf_path = os.path.join(out_dir, "%s.pdf" % prefix)
        with open(pdf_path, "wb") as handle:
            handle.write(pdf_bytes)
        cmd = ["pdftoppm", "-r", str(dpi), "-png", pdf_path, os.path.join(out_dir, prefix)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            files = sorted(f for f in os.listdir(out_dir)
                           if f.startswith(prefix) and f.endswith(".png"))
            attempts.append({"backend": "poppler_pdftoppm", "command": " ".join(cmd),
                             "exit_code": proc.returncode, "pages": len(files)})
            if files and proc.returncode == 0:
                return {"ok": True, "backend": "poppler_pdftoppm", "attempts": attempts,
                        "images": sorted(os.path.join(out_dir, f) for f in files)}
        except Exception as exc:                      # noqa: BLE001
            attempts.append({"backend": "poppler_pdftoppm", "command": " ".join(cmd),
                             "error": "%s: %s" % (type(exc).__name__, exc)})
    else:
        attempts.append({"backend": "poppler_pdftoppm", "status": "not_installed",
                         "reason": "pdftoppm not on PATH"})
    # -- macOS CoreGraphics -------------------------------------------------
    try:
        import Quartz                                  # noqa: F401  (PyObjC on macOS)
    except Exception as exc:                          # noqa: BLE001
        attempts.append({"backend": "macos_coregraphics", "status": "not_available",
                         "reason": "%s: %s" % (type(exc).__name__, exc)})
        return {"ok": False, "attempts": attempts, "images": []}
    try:
        import Quartz
        from Foundation import NSURL
        pdf_path = os.path.join(out_dir, "%s.pdf" % prefix)
        with open(pdf_path, "wb") as handle:
            handle.write(pdf_bytes)
        url = NSURL.fileURLWithPath_(pdf_path)
        doc = Quartz.CGPDFDocumentCreateWithURL(url)
        if doc is None:
            raise RuntimeError("CGPDFDocumentCreateWithURL returned None")
        count = int(Quartz.CGPDFDocumentGetNumberOfPages(doc))
        written = []
        for index in range(1, count + 1):
            page = Quartz.CGPDFDocumentGetPage(doc, index)
            rect = Quartz.CGPDFPageGetBoxRect(page, Quartz.kCGPDFMediaBox)
            scale = dpi / 72.0
            width = int(rect.size.width * scale)
            height = int(rect.size.height * scale)
            space = Quartz.CGColorSpaceCreateDeviceRGB()
            ctx = Quartz.CGBitmapContextCreate(None, width, height, 8, 0, space,
                                               Quartz.kCGImageAlphaNoneSkipFirst
                                               | Quartz.kCGBitmapByteOrder32Little)
            Quartz.CGContextSetRGBFillColor(ctx, 1.0, 1.0, 1.0, 1.0)
            Quartz.CGContextFillRect(ctx, Quartz.CGRectMake(0, 0, width, height))
            Quartz.CGContextScaleCTM(ctx, scale, scale)
            Quartz.CGContextDrawPDFPage(ctx, page)
            image = Quartz.CGBitmapContextCreateImage(ctx)
            out_path = os.path.join(out_dir, "%s-%02d.png" % (prefix, index))
            out_url = NSURL.fileURLWithPath_(out_path)
            dest = Quartz.CGImageDestinationCreateWithURL(out_url, "public.png", 1, None)
            Quartz.CGImageDestinationAddImage(dest, image, None)
            if not Quartz.CGImageDestinationFinalize(dest):
                raise RuntimeError("CGImageDestinationFinalize failed for page %d" % index)
            with open(out_path, "rb") as handle:
                if png_info(handle.read()).get("is_png"):
                    written.append(out_path)
        attempts.append({"backend": "macos_coregraphics", "command": "CGPDFDocument -> "
                         "CGBitmapContext -> CGImageDestination", "exit_code": 0,
                         "pages": len(written), "dpi": dpi})
        return {"ok": bool(written), "backend": "macos_coregraphics", "attempts": attempts,
                "images": written, "dpi": dpi}
    except Exception as exc:                          # noqa: BLE001
        attempts.append({"backend": "macos_coregraphics",
                         "error": "%s: %s" % (type(exc).__name__, exc)})
        return {"ok": False, "attempts": attempts, "images": []}


def geometry_preview_pages(pages: list[dict], out_dir: str, policy: dict,
                           width_px: int = 1600, prefix: str = "geometry") -> dict:
    """Real PNG previews from the deck geometry (fallback, explicitly labelled).

    Draws shape frames, fills, table grids, chart bars (from cached data) and
    text as per-character cells. Purpose: inspect layout, overflow and clipping.
    """
    os.makedirs(out_dir, exist_ok=True)
    written = []
    page_w_pt = float(pages[0]["size_pt"][0]) if pages else 960.0
    page_h_pt = float(pages[0]["size_pt"][1]) if pages else 540.0
    scale = width_px / page_w_pt
    height_px = int(page_h_pt * scale)
    for index, page in enumerate(pages, start=1):
        rows = [[(255, 255, 255) for _ in range(width_px)] for _ in range(height_px)]

        def px(x_pt: float, y_pt: float) -> tuple[int, int]:
            return int(round(x_pt * scale)), int(round(y_pt * scale))

        def frame(x: float, y: float, w: float, h: float, gray: int = 150) -> None:
            xs, ys = px(x, y)
            xe, ye = px(x + w, y + h)
            xs, xe = max(0, min(width_px - 1, xs)), max(0, min(width_px - 1, xe))
            ys, ye = max(0, min(height_px - 1, ys)), max(0, min(height_px - 1, ye))
            for xx in range(xs, xe + 1):
                rows[ys][xx] = (gray, gray, gray)
                rows[ye][xx] = (gray, gray, gray)
            for yy in range(ys, ye + 1):
                rows[yy][xs] = (gray, gray, gray)
                rows[yy][xe] = (gray, gray, gray)

        def fill(x: float, y: float, w: float, h: float, rgb: tuple[int, int, int]) -> None:
            xs, ys = px(x, y)
            xe, ye = px(x + w, y + h)
            for yy in range(max(0, ys), min(height_px, ye)):
                for xx in range(max(0, xs), min(width_px, xe)):
                    rows[yy][xx] = rgb

        for shape in page["shapes"]:
            geom = shape.get("xfrm_pt")
            if not geom:
                continue
            x, y, w, h = geom
            if shape["kind"] in ("picture", "chart"):
                fill(x, y, w, h, (235, 240, 250))
            if shape["kind"] == "table" and shape.get("table"):
                fill(x, y, w, h, (250, 250, 245))
                table_rows = shape["table"]["rows"]
                cols = max(1, len(table_rows[0]["cells"]) if table_rows else 1)
                rh = h / max(1, len(table_rows))
                cw = w / cols
                for r_index in range(len(table_rows) + 1):
                    frame(x, y + rh * r_index, w, 0.2, 170)
                for c_index in range(cols + 1):
                    frame(x + cw * c_index, y, 0.2, h, 170)
            frame(x, y, w, h)
            for line_index, line in enumerate(shape.get("render_lines", [])):
                size = float(line.get("size_pt", 16.0))
                line_y = y + float(line.get("y_offset_pt", 0.0))
                cursor = x + float(line.get("x_offset_pt", 0.0))
                for ch in line["text"][:400]:
                    adv = char_width_em(ch, policy) * size * scale
                    cell_top, cell_bottom = px(0, line_y)[1], px(0, line_y + size)[1]
                    cell_left, cell_right = px(cursor, 0)[0], px(cursor + adv, 0)[0]
                    weight = 1 if ch.strip() else 0
                    for yy in range(max(0, cell_bottom), min(height_px, cell_top)):
                        for xx in range(max(0, cell_left), min(width_px, cell_right)):
                            if weight:
                                rows[yy][xx] = (40, 40, 40) if yy in (cell_top, cell_bottom) else \
                                    (120, 120, 120)
                    cursor += adv
        out = os.path.join(out_dir, "%s-%02d.png" % (prefix, index))
        with open(out, "wb") as handle:
            handle.write(png_encode(width_px, height_px, rows))
        written.append(out)
    return {"ok": bool(written), "backend": "internal_geometry_renderer",
            "glyph_fidelity": "box_glyph", "purpose": "layout / overflow / clipping inspection",
            "images": written, "width_px": width_px, "height_px": height_px}


def contact_sheet(image_paths: list[str], out_path: str,
                  thumb_width: int = 480) -> dict:
    """Grayscale contact sheet built from the real preview PNGs (stdlib only)."""
    if not image_paths:
        return {"ok": False, "reason": "no previews"}
    thumbs = []
    for path in image_paths:
        with open(path, "rb") as handle:
            data = handle.read()
        try:
            info = png_info(data)
            if info["is_png"] and info["bit_depth"] == 8:
                decoded = png_decode(data)
                thumbs.append(_downscale(decoded, thumb_width))
            else:
                thumbs.append(_downscale_jpeg_fallback(data, thumb_width))
        except Exception:                             # noqa: BLE001
            thumbs.append(_blank_thumb(thumb_width, int(thumb_width * 9 / 16)))
    if not thumbs:
        return {"ok": False, "reason": "no decodable preview"}
    columns = 3 if len(thumbs) > 2 else max(1, len(thumbs))
    rows_count = (len(thumbs) + columns - 1) // columns
    each_w = max(t["width"] for t in thumbs)
    each_h = max(t["height"] for t in thumbs)
    gap = 12
    width = columns * each_w + (columns + 1) * gap
    height = rows_count * each_h + (rows_count + 1) * gap
    canvas = [[(245, 245, 245) for _ in range(width)] for _ in range(height)]
    for index, thumb in enumerate(thumbs):
        col, row = index % columns, index // columns
        x = gap + col * (each_w + gap)
        y = gap + row * (each_h + gap)
        for yy in range(min(thumb["height"], height - y)):
            for xx in range(min(thumb["width"], width - x)):
                canvas[y + yy][x + xx] = thumb["rows"][yy][xx]
    with open(out_path, "wb") as handle:
        handle.write(png_encode(width, height, canvas))
    return {"ok": True, "path": out_path, "pages": len(thumbs),
            "columns": columns, "width_px": width, "height_px": height}


def _downscale(decoded: dict, thumb_width: int) -> dict:
    src_w, src_h = decoded["width"], decoded["height"]
    width = min(thumb_width, src_w)
    height = max(1, int(src_h * width / src_w))
    rows = []
    step_x = src_w / width
    step_y = src_h / height
    for y in range(height):
        sy = min(src_h - 1, int(y * step_y))
        row = []
        for x in range(width):
            sx = min(src_w - 1, int(x * step_x))
            pixel = decoded["rows"][sy][sx]
            gray = (pixel[0] * 299 + pixel[1] * 587 + pixel[2] * 114) // 1000
            row.append((gray, gray, gray))
        rows.append(row)
    return {"width": width, "height": height, "rows": rows}


def _downscale_jpeg_fallback(data: bytes, thumb_width: int) -> dict:
    info = jpeg_info(data)
    if not info.get("width"):
        return _blank_thumb(thumb_width, int(thumb_width * 9 / 16))
    return _blank_thumb(min(thumb_width, info["width"]),
                        int(min(thumb_width, info["width"]) * info["height"] / info["width"]))


def _blank_thumb(width: int, height: int) -> dict:
    width = max(8, width)
    height = max(8, height)
    return {"width": width, "height": height,
            "rows": [[(225, 225, 225) for _ in range(width)] for _ in range(height)]}


def pdf_image_bytes(image: dict) -> dict:
    """Normalise an embedded media image for the PDF writer (JPEG pass-through)."""
    data = image["data"]
    kind = image.get("media_type") or ""
    if kind.endswith("jpeg") or data.startswith(b"\xff\xd8"):
        info = jpeg_info(data)
        return {"kind": "jpeg", "data": data, "width": info.get("width") or 1,
                "height": info.get("height") or 1}
    if kind.endswith("png") or data.startswith(b"\x89PNG"):
        decoded = png_decode(data)
        rows = decoded["rows"]
        payload = bytearray()
        for row in rows:
            for pixel in row:
                payload.extend((pixel[0] & 0xFF, pixel[1] & 0xFF, pixel[2] & 0xFF))
        return {"kind": "flate", "data": zlib.compress(bytes(payload), 6),
                "width": decoded["width"], "height": decoded["height"]}
    return {"kind": "flate", "data": zlib.compress(b"", 6), "width": 1, "height": 1}


def media_geometry(data: bytes) -> dict:
    """Dimensions of a media blob, with the available backend recorded."""
    if data.startswith(b"\x89PNG"):
        return {"format": "png", "backend": "builtin_png_header", **png_info(data)}
    if data.startswith(b"\xff\xd8"):
        return {"format": "jpeg", "backend": "builtin_jpeg_sof_scan", **jpeg_info(data)}
    if data[:4] == b"\x01\x00\x00\x00":
        width, height = struct.unpack("<HH", data[4:8]) if len(data) < 12 else (0, 0)
        if not width and len(data) > 16:
            width, height = 256, 256
        return {"format": "emf", "backend": "builtin_emf_header", "width": width, "height": height}
    return {"format": "unknown", "backend": "none", "width": 0, "height": 0}


PDF_MAGIC = re.compile(rb"%PDF-")
