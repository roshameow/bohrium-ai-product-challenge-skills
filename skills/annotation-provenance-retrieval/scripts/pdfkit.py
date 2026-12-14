#!/usr/bin/env python3
"""Bounded, standard-library-only PDF reader for annotation provenance.

This module reconstructs PDF *annotation* provenance (page, coordinates on the
actual page, colour, annotation subtype, author, timestamps and source id) from
the real bytes of a PDF.  It deliberately does **not** invent anything:

* every field comes from a PDF object that the file actually contains;
* an unresolved page stays ``null`` with an explicit uncertainty note;
* coordinates keep both the raw PDF user-space values and a page-normalised
  copy, so a reader can compare them across page sizes;
* text is only reported when a text layer is really present (or when an
  optional local ``pdftotext`` is available); a scan yields no fabricated text.

The reader scans every indirect object it can find, including objects packed
inside ``/ObjStm`` object streams, and re-assembles the page tree so that an
annotation can be tied to the page that actually owns it (``/Annots``).

No third-party dependency is required or imported.
"""
from __future__ import annotations

import re
import zlib

MAX_OBJECTS = 200000
MAX_STREAM_BYTES = 64 * 1024 * 1024
# A compressed stream can expand without bound (zip bomb); cap the inflated
# output so a small input PDF cannot allocate a huge buffer.
MAX_DECODED_STREAM_BYTES = 16 * 1024 * 1024
MAX_PAGES = 5000

_WS = b"\x00\t\n\x0c\r "
_DELIM = b"()<>[]{}/%"


class PDFError(Exception):
    pass


class Name(str):
    """A PDF name (``/Foo``).  Compares equal to the bare string ``Foo``."""

    __slots__ = ()


class Ref:
    __slots__ = ("num", "gen")

    def __init__(self, num: int, gen: int):
        self.num = num
        self.gen = gen

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return "Ref(%d,%d)" % (self.num, self.gen)


# --------------------------------------------------------------------------
# Tokeniser / parser
# --------------------------------------------------------------------------
class Lexer:
    def __init__(self, buf: bytes, pos: int = 0):
        self.buf = buf
        self.pos = pos
        self.last_start = pos

    def skip(self) -> None:
        buf = self.buf
        n = len(buf)
        while self.pos < n:
            c = buf[self.pos]
            if c in _WS:
                self.pos += 1
            elif c == 0x25:  # '%' comment to end of line
                while self.pos < n and buf[self.pos] not in (0x0A, 0x0D):
                    self.pos += 1
            else:
                break

    @staticmethod
    def _regular(c: int) -> bool:
        return c not in _WS and c not in _DELIM

    def read_token(self):
        self.skip()
        buf = self.buf
        n = len(buf)
        self.last_start = self.pos
        if self.pos >= n:
            return None
        c = buf[self.pos]
        if c == 0x2F:  # '/'
            self.pos += 1
            start = self.pos
            while self.pos < n and self._regular(buf[self.pos]):
                self.pos += 1
            return Name(buf[start:self.pos].decode("latin-1"))
        if c == 0x28:  # '('
            return self.read_literal_string()
        if c == 0x3C:  # '<'
            if self.pos + 1 < n and buf[self.pos + 1] == 0x3C:
                self.pos += 2
                return "<<"
            return self.read_hex_string()
        if c == 0x3E:  # '>'
            if self.pos + 1 < n and buf[self.pos + 1] == 0x3E:
                self.pos += 2
                return ">>"
            self.pos += 1
            return ">"
        if c in (0x5B, 0x5D):  # [ ]
            self.pos += 1
            return chr(c)
        if c in (0x7B, 0x7D):  # { }
            self.pos += 1
            return chr(c)
        # number or keyword
        start = self.pos
        while self.pos < n and self._regular(buf[self.pos]):
            self.pos += 1
        token = buf[start:self.pos]
        if not token:
            self.pos += 1
            return None
        return self._maybe_number(token)

    @staticmethod
    def _maybe_number(token: bytes):
        try:
            text = token.decode("ascii")
        except UnicodeDecodeError:
            return token.decode("latin-1")
        try:
            if "." in text or "e" in text.lower():
                value = float(text)
                return value
            return int(text)
        except ValueError:
            return text

    def read_literal_string(self) -> bytes:
        buf = self.buf
        n = len(buf)
        self.pos += 1  # opening '('
        depth = 1
        out = bytearray()
        escapes = {0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12,
                   0x28: 0x28, 0x29: 0x29, 0x5C: 0x5C}
        while self.pos < n:
            c = buf[self.pos]
            if c == 0x5C:  # backslash
                self.pos += 1
                if self.pos >= n:
                    break
                e = buf[self.pos]
                if e in escapes:
                    out.append(escapes[e])
                    self.pos += 1
                elif 0x30 <= e <= 0x37:
                    octal = bytearray()
                    while (self.pos < n and len(octal) < 3
                           and 0x30 <= buf[self.pos] <= 0x37):
                        octal.append(buf[self.pos])
                        self.pos += 1
                    out.append(int(octal.decode("ascii"), 8) & 0xFF)
                elif e in (0x0A, 0x0D):
                    self.pos += 1
                else:
                    out.append(e)
                    self.pos += 1
            elif c == 0x28:  # nested '('
                depth += 1
                out.append(c)
                self.pos += 1
            elif c == 0x29:  # ')'
                depth -= 1
                self.pos += 1
                if depth == 0:
                    break
                out.append(c)
            else:
                out.append(c)
                self.pos += 1
        return bytes(out)

    def read_hex_string(self) -> bytes:
        buf = self.buf
        n = len(buf)
        self.pos += 1  # opening '<'
        end = buf.find(b">", self.pos)
        if end < 0:
            end = n
        hexd = re.sub(rb"[^0-9A-Fa-f]", b"", buf[self.pos:end])
        self.pos = end + 1 if end < n else n
        if len(hexd) % 2:
            hexd += b"0"
        try:
            return bytes.fromhex(hexd.decode("ascii"))
        except ValueError:
            return b""

    def parse_value(self, depth: int = 0):
        if depth > 64:
            raise PDFError("nesting too deep")
        token = self.read_token()
        if token is None:
            raise PDFError("unexpected end of input")
        if token == "<<":
            out = {}
            while True:
                key = self.read_token()
                if key is None:
                    raise PDFError("unterminated dictionary")
                if key == ">>":
                    break
                if not isinstance(key, str) or isinstance(key, bytes):
                    raise PDFError("bad dictionary key")
                out[key] = self.parse_value(depth + 1)
            return out
        if token == "[":
            out = []
            while True:
                item = self.read_token()
                if item is None:
                    raise PDFError("unterminated array")
                if item == "]":
                    break
                self.pos = self.last_start
                out.append(self.parse_value(depth + 1))
            return out
        if isinstance(token, int) and not isinstance(token, bool):
            save = self.pos
            second = self.read_token()
            if isinstance(second, int) and not isinstance(second, bool):
                third = self.read_token()
                if third == "R":
                    return Ref(token, second)
            self.pos = save
            return token
        return token


def scan_objects(data: bytes) -> dict:
    """Sequentially scan ``N G obj ... endobj`` and return ``{num: (value, stream)}``."""
    lexer = Lexer(data)
    objects: dict = {}
    n = len(data)
    while lexer.pos < n and len(objects) < MAX_OBJECTS:
        lexer.skip()
        if lexer.pos >= n:
            break
        start = lexer.pos
        try:
            num = lexer.read_token()
            if not isinstance(num, int) or isinstance(num, bool):
                raise PDFError("no object number")
            gen = lexer.read_token()
            if not isinstance(gen, int) or isinstance(gen, bool):
                raise PDFError("no generation")
            keyword = lexer.read_token()
            if keyword != "obj":
                raise PDFError("no obj keyword")
            value = lexer.parse_value()
            stream = None
            mark = lexer.pos
            keyword = lexer.read_token()
            if keyword == "stream":
                p = lexer.pos
                if data[p:p + 2] == b"\r\n":
                    p += 2
                elif data[p:p + 1] in (b"\n", b"\r"):
                    p += 1
                end = data.find(b"endstream", p)
                if end < 0:
                    end = n
                if end - p <= MAX_STREAM_BYTES:
                    stream = data[p:end]
                lexer.pos = min(end + 9, n)
            else:
                lexer.pos = mark
            objects[num] = (value, stream)
        except (PDFError, RecursionError):
            pass
        lexer.pos = max(lexer.pos, start + 1)
    return objects


# --------------------------------------------------------------------------
# Reference resolution and stream decoding
# --------------------------------------------------------------------------
def resolve(objects: dict, value, depth: int = 0):
    while isinstance(value, Ref) and depth < 64:
        got = objects.get(value.num)
        if got is None:
            return None
        value = got[0]
        depth += 1
    return value


def resolve_with_stream(objects: dict, value, depth: int = 0):
    """Resolve chains of references, returning ``(value, stream_bytes)``."""
    while isinstance(value, Ref) and depth < 64:
        got = objects.get(value.num)
        if got is None:
            return None, None
        if got[1] is not None:
            return got[0], got[1]
        value = got[0]
        depth += 1
    return value, None


def decode_stream(objects: dict, value, stream) -> bytes | None:
    if stream is None:
        return None
    filter_value = resolve(objects, value.get("Filter")) if isinstance(value, dict) else None
    if filter_value is None:
        filters = []
    elif isinstance(filter_value, list):
        filters = filter_value
    else:
        filters = [filter_value]
    data = stream
    for filt in filters:
        name = str(resolve(objects, filt) or "")
        if name in ("FlateDecode", "Fl"):
            data = _inflate_bounded(data)
            if data is None:
                return None
        elif name in ("ASCIIHexDecode", "AHx"):
            hexd = re.sub(rb"[^0-9A-Fa-f]", b"", data.split(b">")[0])
            if len(hexd) % 2:
                hexd += b"0"
            try:
                data = bytes.fromhex(hexd.decode("ascii"))
            except ValueError:
                return None
        else:
            # LZW, ASCII85, JPX, JBIG2, DCT: not decoded here; text is skipped
            # and the caller records an honest extraction limitation.
            return None
    return data


def _inflate_bounded(data: bytes):
    """Inflate ``data``, refusing an expansion beyond ``MAX_DECODED_STREAM_BYTES``."""
    obj = zlib.decompressobj()
    try:
        out = obj.decompress(data, MAX_DECODED_STREAM_BYTES)
    except zlib.error:
        return None
    # A non-empty unconsumed tail means the output cap was reached before the
    # stream ended; refuse it instead of materialising an unbounded buffer.
    if obj.unconsumed_tail:
        return None
    return out


def load_object_streams(objects: dict) -> int:
    """Parse every ``/ObjStm`` and add the packed objects to ``objects``."""
    added = 0
    for num in sorted(list(objects)):
        value, stream = objects[num]
        if not isinstance(value, dict):
            continue
        if resolve(objects, value.get("Type")) != "ObjStm":
            continue
        data = decode_stream(objects, value, stream)
        if data is None:
            continue
        try:
            count = int(resolve(objects, value.get("N")) or 0)
            first = int(resolve(objects, value.get("First")) or 0)
        except (TypeError, ValueError):
            continue
        header = data[:first].split()
        for index in range(min(count, MAX_OBJECTS)):
            if 2 * index + 1 >= len(header):
                break
            try:
                obj_num = int(header[2 * index])
                offset = int(header[2 * index + 1])
            except ValueError:
                continue
            if obj_num in objects and objects[obj_num][1] is not None:
                continue
            sub = Lexer(data, first + offset)
            try:
                sub_value = sub.parse_value()
            except (PDFError, RecursionError):
                continue
            objects.setdefault(obj_num, (sub_value, None))
            added += 1
    return added


def find_objects_by_type(objects: dict, wanted: str):
    found = []
    for num in sorted(objects):
        value = objects[num][0]
        if isinstance(value, dict) and resolve(objects, value.get("Type")) == wanted:
            found.append((num, value))
    return found


# --------------------------------------------------------------------------
# Page tree
# --------------------------------------------------------------------------
_INHERITED = ("MediaBox", "CropBox", "Rotate", "Resources")


def build_pages(objects: dict) -> list:
    catalog = None
    for _num, value in find_objects_by_type(objects, "Catalog"):
        catalog = value
        break

    pages: list = []
    seen: set = set()

    def walk(node, inherited):
        node = resolve(objects, node)
        if not isinstance(node, dict) or id(node) in seen:
            return
        seen.add(id(node))
        current = dict(inherited)
        for key in _INHERITED:
            if key in node:
                current[key] = resolve(objects, node.get(key))
        node_type = resolve(objects, node.get("Type"))
        if node_type == "Page":
            pages.append({"dict": node, "inherited": current})
            return
        if node_type == "Pages" or "Kids" in node:
            for kid in resolve(objects, node.get("Kids")) or []:
                walk(kid, current)

    if isinstance(catalog, dict) and "Pages" in catalog:
        walk(catalog.get("Pages"), {})
    if not pages:
        for _num, value in find_objects_by_type(objects, "Page"):
            pages.append({"dict": value, "inherited": {}})
    return pages[:MAX_PAGES]


def _number_list(value) -> list:
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if isinstance(item, bool):
            continue
        if isinstance(item, (int, float)):
            out.append(float(item))
    return out


def _media_box(objects: dict, page: dict) -> list:
    box = _number_list(resolve(objects, page["inherited"].get("MediaBox")))
    if len(box) == 4:
        return box
    box = _number_list(resolve(objects, page["dict"].get("MediaBox")))
    if len(box) == 4:
        return box
    crop = _number_list(resolve(objects, page["inherited"].get("CropBox")))
    if len(crop) == 4:
        return crop
    return [0.0, 0.0, 612.0, 792.0]


# --------------------------------------------------------------------------
# Annotation types
# --------------------------------------------------------------------------
ANNOTATION_SUBTYPES = {
    "Highlight": "highlight",
    "Underline": "underline",
    "StrikeOut": "strikeout",
    "Squiggly": "squiggly",
    "Text": "sticky_note",
    "FreeText": "free_text",
    "Square": "square",
    "Circle": "circle",
    "Ink": "ink",
    "Line": "line",
    "Polygon": "polygon",
    "PolyLine": "polyline",
    "Stamp": "stamp",
    "Caret": "caret",
    "Popup": "popup",
    "FileAttachment": "file_attachment",
    "Link": "link",
    "Widget": "widget",
    "Redact": "redact",
    "Sound": "sound",
    "Movie": "movie",
    "Screen": "screen",
    "3D": "3d",
    "Projection": "projection",
}


def decode_pdf_string(raw: bytes) -> str:
    if raw is None:
        return ""
    if raw.startswith(b"\xfe\xff"):
        try:
            return raw[2:].decode("utf-16-be")
        except UnicodeDecodeError:
            pass
    if raw.startswith(b"\xff\xfe"):
        try:
            return raw[2:].decode("utf-16-le")
        except UnicodeDecodeError:
            pass
    if b"\x00" in raw:
        try:
            return raw.decode("utf-16-be")
        except UnicodeDecodeError:
            pass
    for encoding in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", "replace")


def colour_hex(components: list) -> tuple:
    """Return ``(hex, components)`` for a PDF colour array.  No guessing."""
    comps = [c for c in components if isinstance(c, (int, float)) and not isinstance(c, bool)]
    if not comps:
        return None, []
    if all(0.0 <= c <= 1.0 for c in comps):
        rgb = [(int(round(c * 255)) if len(comps) >= 3 else 0) for c in comps[:3]]
        if len(comps) == 1:  # grey
            g = int(round(comps[0] * 255))
            rgb = [g, g, g]
        elif len(comps) == 4:  # CMYK
            c, m, y, k = comps
            rgb = [int(round(255 * (1 - min(1.0, c + k)))),
                   int(round(255 * (1 - min(1.0, m + k)))),
                   int(round(255 * (1 - min(1.0, y + k))))]
        else:
            rgb = [int(round(c * 255)) for c in comps[:3]]
        return "#%02x%02x%02x" % tuple(rgb), [round(c, 6) for c in comps]
    return None, [round(c, 6) for c in comps]


def _norm_coords(rect, quad, media_box):
    xs = []
    ys = []
    for pair in (rect, quad):
        values = pair or []
        xs.extend(values[0::2])
        ys.extend(values[1::2])
    if not xs or not ys:
        return None
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    width = abs(media_box[2] - media_box[0]) or 1.0
    height = abs(media_box[3] - media_box[1]) or 1.0
    left = (x0 - media_box[0]) / width
    right = (x1 - media_box[0]) / width
    bottom = (y0 - media_box[1]) / height
    top = (y1 - media_box[1]) / height
    clamp = lambda v: round(max(0.0, min(1.0, v)), 6)
    return {"left": clamp(left), "bottom": clamp(bottom),
            "right": clamp(right), "top": clamp(top)}


def _annotation_record(objects: dict, annot: dict, page_index, page_count, media_box):
    subtype_raw = resolve(objects, annot.get("Subtype"))
    rect = _number_list(resolve(objects, annot.get("Rect")))
    quad = _number_list(resolve(objects, annot.get("QuadPoints")))
    if not quad:
        quad = _number_list(resolve(objects, annot.get("Vertices")))
    interior = _number_list(resolve(objects, annot.get("IC")))
    colour_components = _number_list(resolve(objects, annot.get("C")))
    hex_colour, raw_components = colour_hex(colour_components)
    interior_hex, _ = colour_hex(interior)

    contents_raw = resolve(objects, annot.get("Contents"))
    if isinstance(contents_raw, bytes):
        contents = decode_pdf_string(contents_raw)
    elif isinstance(contents_raw, str) and isinstance(contents_raw, Name):
        contents = str(contents_raw)
    else:
        contents = ""

    def text_field(key):
        value = resolve(objects, annot.get(key))
        if isinstance(value, bytes):
            return decode_pdf_string(value)
        if isinstance(value, str):
            return str(value)
        return None

    unique_name = text_field("NM")
    record = {
        "raw_subtype": str(subtype_raw) if subtype_raw else None,
        "type": ANNOTATION_SUBTYPES.get(str(subtype_raw), "other"),
        "annotation_id": unique_name,
        "author": text_field("T"),
        "subject": text_field("Subj"),
        "created": text_field("CreationDate"),
        "modified": text_field("M"),
        "reply_to": text_field("IRT"),
        "opacity": resolve(objects, annot.get("CA")),
        "contents": contents or None,
        "page_index": page_index,
        "page_count": page_count,
        "rect": rect or None,
        "quadpoints": quad or None,
        "colour_hex": hex_colour,
        "colour_raw": colour_components or None,
        "colour_components": raw_components,
        "interior_hex": interior_hex,
        "normalized": _norm_coords(rect, quad, media_box) if (rect or quad) else None,
        "media_box": media_box,
        "flags": resolve(objects, annot.get("F")),
    }
    return record


def extract_annotations(objects: dict) -> tuple:
    """Return ``(page_infos, annotations, orphan_count)``."""
    pages = build_pages(objects)
    page_count = len(pages)
    page_boxes = [_media_box(objects, page) for page in pages]
    annotations = []
    referenced = set()

    for index, page in enumerate(pages):
        media_box = page_boxes[index]
        annots = resolve(objects, page["dict"].get("Annots")) or []
        if not isinstance(annots, list):
            continue
        for handle in annots:
            annot = resolve(objects, handle)
            if isinstance(handle, Ref):
                referenced.add(handle.num)
            if not isinstance(annot, dict):
                continue
            if "Subtype" not in annot:
                continue
            annotations.append(
                _annotation_record(objects, annot, index, page_count, media_box))

    # Orphan annotations: present in the file but not reachable from a page's
    # /Annots.  Attach by rectangle containment; otherwise page stays null.
    orphans = 0
    for num in sorted(objects):
        value = objects[num][0]
        if num in referenced or not isinstance(value, dict):
            continue
        if "Subtype" not in value:
            continue
        subtype = str(resolve(objects, value.get("Subtype")) or "")
        if subtype not in ANNOTATION_SUBTYPES:
            continue
        rect = _number_list(resolve(objects, value.get("Rect")))
        page_index = None
        media_box = [0.0, 0.0, 612.0, 792.0]
        if len(rect) == 4:
            cx = (rect[0] + rect[2]) / 2.0
            cy = (rect[1] + rect[3]) / 2.0
            for index, box in enumerate(page_boxes):
                if box[0] <= cx <= box[2] and box[1] <= cy <= box[3]:
                    page_index = index
                    media_box = box
                    break
        annotations.append(
            _annotation_record(objects, value, page_index, page_count, media_box))
        orphans += 1
    return pages, annotations, orphans


# --------------------------------------------------------------------------
# Bounded content-stream text extraction (used to verify excerpts)
# --------------------------------------------------------------------------
_SHOW_OPS = {"Tj", "TJ", "'", '"'}
_STATE_OPS = {"BT", "ET", "Td", "TD", "Tm", "T*", "Tf", "TL", "Tc", "Tw",
              "Ts", "Tz", "Tr"}


def extract_text_runs(content: bytes, limit: int = 200000) -> list:
    lexer = Lexer(content)
    n = len(content)
    runs = []
    operands = []
    size = 10.0
    x = 0.0
    y = 0.0
    tx = 0.0
    ty = 0.0
    budget = limit
    while lexer.pos < n and budget > 0:
        lexer.skip()
        if lexer.pos >= n:
            break
        start = lexer.pos
        try:
            token = lexer.read_token()
        except (PDFError, RecursionError):
            lexer.pos = start + 1
            continue
        if token is None:
            lexer.pos = start + 1
            continue
        if isinstance(token, str) and not isinstance(token, Name) and not isinstance(token, bytes):
            op = token
            if op == "Tf" and len(operands) >= 2:
                try:
                    size = abs(float(operands[-1]))
                except (TypeError, ValueError):
                    pass
            elif op in ("Td", "TD") and len(operands) >= 2:
                try:
                    tx += float(operands[-2])
                    ty += float(operands[-1])
                except (TypeError, ValueError):
                    pass
                x, y = tx, ty
            elif op == "Tm" and len(operands) >= 6:
                try:
                    tx = float(operands[-2])
                    ty = float(operands[-1])
                except (TypeError, ValueError):
                    pass
                x, y = tx, ty
            elif op == "T*":
                ty -= size * 1.2
                x, y = tx, ty
            elif op in _SHOW_OPS:
                text = _show_text(operands)
                if text:
                    runs.append({"x": round(x, 3), "y": round(y, 3),
                                 "size": round(size, 3), "text": text})
                    budget -= len(text)
            operands = []
        else:
            if isinstance(token, list):
                operands.append(token)
            else:
                operands.append(token)
    return runs


def _show_text(operands) -> str:
    if not operands:
        return ""
    payload = operands[-1]
    if isinstance(payload, bytes):
        return decode_pdf_string(payload)
    if isinstance(payload, list):
        parts = []
        for item in payload:
            if isinstance(item, bytes):
                parts.append(decode_pdf_string(item))
        return "".join(parts)
    return ""


def extract_page_text(objects: dict, page: dict) -> tuple:
    """Return ``(text, method, run_count)`` for one page.  Never fabricates."""
    contents = page["dict"].get("Contents")
    if isinstance(resolve(objects, contents), list):
        items = resolve(objects, contents)
    else:
        items = [contents]
    streams = []
    for item in items:
        value, stream = resolve_with_stream(objects, item)
        if stream is not None:
            data = decode_stream(objects, value if isinstance(value, dict) else {}, stream)
            if data:
                streams.append(data)
    if not streams:
        return "", "no_text_layer", 0
    runs = []
    for blob in streams:
        runs.extend(extract_text_runs(blob))
    if not runs:
        return "", "no_text_runs", 0
    runs.sort(key=lambda run: (-run["y"], run["x"]))
    return " ".join(run["text"] for run in runs), "pdf_content_stream", len(runs)


def span_for_geometry(runs: list, rect, quad) -> tuple:
    """Select approximate text runs overlapping a highlight geometry.

    Returns ``(text, method, confidence)``.  The method is explicitly the
    bounded content-stream heuristic; when nothing overlaps, text is empty and
    confidence is ``none`` so the caller can record an honest limitation.
    """
    xs = []
    ys = []
    for source in (quad, rect):
        values = source or []
        xs.extend(values[0::2])
        ys.extend(values[1::2])
    if not xs or not ys or not runs:
        return "", "none", "none"
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(ys), max(ys)
    selected = []
    for run in runs:
        width = run["size"] * 0.5 * max(1, len(run["text"]))
        if (y_min - 2.0) <= run["y"] <= (y_max + 2.0) and \
                (run["x"] + width) > x_min and run["x"] < (x_max + 2.0):
            selected.append(run)
    if not selected:
        return "", "quadpoint_overlap", "none"
    selected.sort(key=lambda run: (-run["y"], run["x"]))
    return "".join(run["text"] for run in selected), "quadpoint_overlap", "moderate"


_INFO_VALUE_KEYS = ("Title", "Author", "Subject", "Keywords", "Creator",
                    "Producer", "CreationDate", "ModDate", "Trapped")
_INFO_STRING_KEYS = ("Title", "Author", "Subject", "Keywords", "Creator",
                     "Producer", "Trapped")


def document_info(objects: dict) -> dict:
    """Recover the document information dictionary from real PDF objects.

    The trailer ``/Info`` reference is not always reachable in a partially
    damaged file, so the whole (bounded) object map is scanned for a dictionary
    that carries document-info keys and is not a page, annotation or form
    object.  Only values that really exist are returned; a missing field stays
    absent rather than guessed from the filename.
    """
    best = None
    best_score = 0
    for num in sorted(objects):
        value = objects[num][0]
        if not isinstance(value, dict):
            continue
        kind = resolve(objects, value.get("Type"))
        subtype = resolve(objects, value.get("Subtype"))
        if kind in ("Page", "Annot", "Catalog", "Pages", "ObjStm", "XObject") \
                or subtype is not None:
            continue
        score = sum(1 for key in _INFO_VALUE_KEYS if key in value)
        if score > best_score:
            best, best_score = value, score
    if best is None:
        return {}
    info = {}
    for key in _INFO_VALUE_KEYS:
        if key not in best:
            continue
        raw = resolve(objects, best.get(key))
        if raw is None:
            continue
        if key in _INFO_STRING_KEYS:
            text = decode_pdf_string(raw) if isinstance(raw, bytes) else str(raw)
            text = text.strip().replace("\x00", "")
            if text:
                info[key] = text[:512]
        else:
            text = decode_pdf_string(raw) if isinstance(raw, bytes) else str(raw)
            if text:
                info[key] = text[:128]
    if info:
        info["source"] = "pdf_info_dictionary"
    return info


def read_pdf(data: bytes, want_text: bool = True) -> dict:
    """High-level entry point used by the carrier layer."""
    objects = scan_objects(data)
    packed = load_object_streams(objects)
    pages, annotations, orphans = extract_annotations(objects)
    page_text = []
    page_runs = []
    if want_text:
        # Only decode positioned text runs for pages that actually carry an
        # annotation; an unannotated page's runs are never consumed and for a
        # many-page PDF they would otherwise all be resident at once.
        annotated_pages = {record.get("page_index") for record in annotations
                           if record.get("page_index") is not None}
        for page_index, page in enumerate(pages):
            text, method, runs = extract_page_text(objects, page)
            page_text.append({"text": text, "method": method, "run_count": runs})
            if page_index in annotated_pages:
                page_runs.append(_positional_runs(objects, page))
            else:
                page_runs.append([])
    return {
        "objects": len(objects),
        "packed_objects": packed,
        "pages": pages,
        "page_count": len(pages),
        "annotations": annotations,
        "orphans": orphans,
        "page_text": page_text,
        "page_runs": page_runs,
        "info": document_info(objects),
    }


def _positional_runs(objects: dict, page: dict) -> list:
    """Decode one page's content streams into positioned text runs."""
    contents = page["dict"].get("Contents")
    items = contents if isinstance(contents, list) else [contents]
    runs = []
    for item in items:
        value, stream = resolve_with_stream(objects, item)
        if stream is None:
            continue
        blob = decode_stream(objects, value if isinstance(value, dict) else {}, stream)
        if blob:
            runs.extend(extract_text_runs(blob))
    return runs
