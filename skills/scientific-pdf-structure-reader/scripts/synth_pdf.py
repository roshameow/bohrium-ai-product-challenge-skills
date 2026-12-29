#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""synth_pdf.py -- deterministic synthetic PDF builder (used by self-test and examples).

This module writes REAL PDF files (valid xref, valid content streams) from a JSON
*spec*, so tests, examples and the illustrative A/B run against an actual PDF byte
stream instead of a mock. It is a test/example utility: it never extracts anything.

Spec (examples/example-case/EX01/input/paper_spec.json) is a JSON object:

    {
      "doc_id": "EX01",
      "title": "...",
      "pages": [
        {"width": 612, "height": 792,
         "elements": [
            {"kind": "text", "x": 56, "y": 60, "size": 18, "font": "title",
             "text": "A Title", "block": "T1", "align": "center"},
            {"kind": "paragraph", "x": 56, "y": 120, "width": 220, "size": 10,
             "leading": 12, "font": "body", "text": "...", "block": "P1",
             "hyphenate": true},
            {"kind": "table", "x": 56, "y": 500, "col_x": [56, 180, 300], "size": 9,
             "rows": [["a", "b", "c"], ["1", "2", "3"]], "block": "TB1"},
            {"kind": "image", "x": 320, "y": 500, "w": 200, "h": 120, "block": "F1"},
            {"kind": "rule", "x0": 56, "y0": 480, "x1": 556, "y1": 480}
         ]}
      ],
      "logical": [{"block": "T1", "kind": "title", "text": "..."}, ...],
      "options": {"compress": true, "objstm": true, "encrypt": "aes-128"}
    }

CLI:
  python3 scripts/synth_pdf.py build --spec <spec.json> --out <paper.pdf> [--truth <truth.json>]
  python3 scripts/synth_pdf.py selftest
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import struct
import sys
import zlib

sys.dont_write_bytecode = True

try:
    from . import pdfcore
except ImportError:  # direct script import
    import pdfcore

# --------------------------------------------------------------------------- metrics
# Deterministic Helvetica-like advance widths (1/1000 em) used BOTH to lay out the
# synthetic text and to fill the /Widths array, so geometry is exact in the fixture.
_NARROW = set("iljtfr.,;:!|'`()[]-\u00ad")


def char_width(ch: str) -> int:
    if ch == " ":
        return 278
    if ch in _NARROW:
        return 278 if ch not in "()[]" else 333
    if ch in "mw":
        return 833
    if ch in "MW":
        return 944
    if ch.isupper():
        return 722
    if ch.isdigit():
        return 556
    if ord(ch) > 0x2E7F:  # CJK / full-width
        return 1000
    return 556


def text_width(text: str, size: float) -> float:
    return sum(char_width(c) for c in text) * size / 1000.0


# --------------------------------------------------------------------------- pdf writer
class PDFWriter(object):
    def __init__(self, doc_id="SYNTH", options=None):
        self.doc_id = doc_id
        self.options = options or {}
        self.objects = {}      # num -> (value, stream_bytes or None)
        self.next_num = 1

    def alloc(self):
        n = self.next_num
        self.next_num += 1
        return n

    def set(self, num, value, stream=None):
        self.objects[num] = (value, stream)

    # -- serialisation -------------------------------------------------------
    def _name(self, s):
        return b"/" + str(s).encode("latin-1")

    def _ser(self, v):
        if isinstance(v, pdfcore.Name):
            return self._name(v)
        if isinstance(v, str):
            return self._name(v)
        if isinstance(v, bool):
            return b"true" if v else b"false"
        if isinstance(v, int):
            return str(v).encode()
        if isinstance(v, float):
            return ("%.4f" % v).rstrip("0").rstrip(".").encode() or b"0"
        if isinstance(v, pdfcore.Ref):
            return b"%d %d R" % (v.num, v.gen)
        if isinstance(v, dict):
            parts = [b"<<"]
            for k, val in v.items():
                parts.append(self._name(k) + b" " + self._ser(val))
            parts.append(b">>")
            return b" ".join(parts)
        if isinstance(v, (list, tuple)):
            return b"[" + b" ".join(self._ser(x) for x in v) + b"]"
        if isinstance(v, bytes):
            return b"(" + v.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"
        raise TypeError("cannot serialise %r" % (v,))

    def _encrypt_strings(self, v, crypto, num, gen):
        if isinstance(v, bytes):
            return crypto.encrypt(num, gen, v)
        if isinstance(v, list):
            return [self._encrypt_strings(x, crypto, num, gen) for x in v]
        if isinstance(v, dict):
            return {k: self._encrypt_strings(x, crypto, num, gen) for k, x in v.items()}
        return v

    def build(self):
        opts = self.options
        compress = bool(opts.get("compress"))
        use_objstm = bool(opts.get("objstm"))
        encrypt = opts.get("encrypt")
        doc_id_bytes = hashlib.md5(("synth-" + str(self.doc_id)).encode()).digest()
        file_id = doc_id_bytes.hex().upper().encode()

        crypto = None
        if encrypt:
            crypto = SynthCrypto(encrypt, file_id, self)
            enc_ref = pdfcore.Ref(crypto.encrypt_obj_num, 0)

        # streams first (they may need encrypting), then body
        bodies = {}
        for num in sorted(self.objects):
            val, stream = self.objects[num]
            if stream is not None:
                if compress and str(val.get("Filter", "")) != "":
                    pass
                elif compress:
                    stream = zlib.compress(stream)
                    val = dict(val)
                    val["Filter"] = "FlateDecode"
                if crypto is not None and num != crypto.encrypt_obj_num:
                    stream = crypto.encrypt(num, 0, stream, is_stream=True)
                val = dict(val)
                if crypto is not None and num != crypto.encrypt_obj_num:
                    val = self._encrypt_strings(val, crypto, num, 0)
                val["Length"] = len(stream)
                bodies[num] = self._ser(val) + b"\nstream\n" + stream + b"\nendstream"
            else:
                if crypto is not None and num != crypto.encrypt_obj_num:
                    val = self._encrypt_strings(val, crypto, num, 0)
                bodies[num] = self._ser(val)

        out = bytearray(b"%PDF-" + (b"1.5" if use_objstm else b"1.4") + b"\n%\xe2\xe3\xcf\xd3\n")
        offsets = {}
        if use_objstm:
            # pack non-stream objects into one object stream, keep streams as top-level
            packed = [n for n in sorted(self.objects) if self.objects[n][1] is None
                      and (crypto is None or n != crypto.encrypt_obj_num)]
            in_objstm = set(packed)
            for num in sorted(self.objects):
                if num in in_objstm:
                    continue
                offsets[num] = len(out)
                out += b"%d 0 obj\n" % num + bodies[num] + b"\nendobj\n"
            # object stream holding the packed objects
            os_num = self.alloc()
            header = []
            data = bytearray()
            for n in packed:
                header.append(b"%d %d" % (n, len(data)))
                data += bodies[n] + b"\n"
            payload = b" ".join(header) + b"\n" + bytes(data)
            first = len(b" ".join(header)) + 1
            payload_c = zlib.compress(payload)
            os_dict = {"Type": "ObjStm", "N": len(packed), "First": first,
                       "Filter": "FlateDecode", "Length": len(payload_c)}
            offsets[os_num] = len(out)
            out += b"%d 0 obj\n" % os_num + self._ser(os_dict) + b"\nstream\n" + payload_c + b"\nendstream\nendobj\n"
            # xref stream
            xref_num = self.alloc()
            offsets[xref_num] = len(out)
            size = xref_num + 1
            index = [0, size]
            rows = bytearray()
            rows += bytes([0, 0, 0, 0, 255])          # object 0, free, gen 65535
            rows += bytes([0]) * 0                      # placeholder fixed below
            rows = bytearray()
            # W = [1, 4, 2] ; type 0 free / 1 offset / 2 in objstm
            rows += struct.pack(">B", 0) + struct.pack(">I", 0) + struct.pack(">H", 65535)
            for n in range(1, size):
                if n in offsets:
                    rows += struct.pack(">B", 1) + struct.pack(">I", offsets[n]) + struct.pack(">H", 0)
                elif n in in_objstm:
                    idx = packed.index(n)
                    rows += struct.pack(">B", 2) + struct.pack(">I", os_num) + struct.pack(">H", idx)
                else:
                    rows += struct.pack(">B", 0) + struct.pack(">I", 0) + struct.pack(">H", 0)
            rows_c = zlib.compress(bytes(rows))
            xdict = {"Type": "XRef", "Size": size, "W": [1, 4, 2], "Index": index,
                     "Root": pdfcore.Ref(self.root_num, 0), "ID": [file_id, file_id],
                     "Filter": "FlateDecode", "Length": len(rows_c)}
            if crypto is not None:
                xdict["Encrypt"] = pdfcore.Ref(crypto.encrypt_obj_num, 0)
            out += b"%d 0 obj\n" % xref_num + self._ser(xdict) + b"\nstream\n" + rows_c + b"\nendstream\nendobj\n"
            out += b"startxref\n%d\n%%%%EOF\n" % offsets[xref_num]
            return bytes(out)

        for num in sorted(self.objects):
            offsets[num] = len(out)
            out += b"%d 0 obj\n" % num + bodies[num] + b"\nendobj\n"
        xref_pos = len(out)
        size = self.next_num
        out += b"xref\n0 %d\n" % size
        out += b"0000000000 65535 f \n"
        for n in range(1, size):
            if n in offsets:
                out += b"%010d 00000 n \n" % offsets[n]
            else:
                out += b"0000000000 65535 f \n"
        trailer = {"Size": size, "Root": pdfcore.Ref(self.root_num, 0), "ID": [file_id, file_id]}
        if crypto is not None:
            trailer["Encrypt"] = pdfcore.Ref(crypto.encrypt_obj_num, 0)
        out += b"trailer\n" + self._ser(trailer) + b"\nstartxref\n%d\n%%%%EOF\n" % xref_pos
        return bytes(out)


class SynthCrypto(object):
    """Standard security handler ENCRYPTION for fixtures (empty user password)."""

    PADDING = bytes([
        0x28, 0xBF, 0x4E, 0x5E, 0x4E, 0x75, 0x8A, 0x41, 0x64, 0x00, 0x4E, 0x56, 0xFF, 0xFA, 0x01, 0x08,
        0x2E, 0x2E, 0x00, 0xB6, 0xD0, 0x68, 0x3E, 0x80, 0x2F, 0x0C, 0xA9, 0xFE, 0x64, 0x53, 0x69, 0x7A,
    ])

    def __init__(self, method, doc_id, writer):
        self.method = method
        self.doc_id = doc_id
        self.writer = writer
        self.encrypt_obj_num = writer.alloc()
        self.P = -3904
        if method in ("rc4-40", "rc4-128", "aes-128"):
            n = 5 if method == "rc4-40" else 16
            self.n = n
            self.r = 2 if method == "rc4-40" else (3 if method == "rc4-128" else 4)
            self.v = 1 if method == "rc4-40" else (2 if method == "rc4-128" else 4)
            # O -- ISO 32000 Algorithm 3 with an EMPTY owner password
            okey = hashlib.md5(self.PADDING).digest()
            if self.r >= 3:
                for _ in range(50):
                    okey = hashlib.md5(okey[:n]).digest()
            okey = okey[:n]
            self.O = pdfcore.rc4(okey, self.PADDING)
            if self.r >= 3:
                for i in range(1, 20):
                    self.O = pdfcore.rc4(bytes(b ^ i for b in okey), self.O)
            # file key -- Algorithm 2 (empty user password is the padding)
            h = hashlib.md5()
            h.update(self.PADDING)
            h.update(self.O)
            h.update(struct.pack("<i", self.P))
            h.update(doc_id)
            key = h.digest()
            if self.r >= 3:
                for _ in range(50):
                    key = hashlib.md5(key[:n]).digest()
            key = key[:n]
            self.key = key
            # U -- Algorithm 4/5
            if self.r == 2:
                self.U = pdfcore.rc4(self.key, self.PADDING)
            else:
                hh = hashlib.md5(self.PADDING + doc_id).digest()
                val = pdfcore.rc4(self.key, hh)
                for i in range(1, 20):
                    val = pdfcore.rc4(bytes(b ^ i for b in self.key), val)
                self.U = val + b"\x00" * 16
            enc = {"Filter": "Standard", "V": self.v, "R": self.r, "Length": n * 8,
                   "P": self.P, "O": self.O, "U": self.U}
            if self.v == 4:
                enc["CF"] = {"StdCF": {"CFM": "AESV2", "AuthEvent": "DocOpen", "Length": 16}}
                enc["StmF"] = "StdCF"
                enc["StrF"] = "StdCF"
        elif method in ("aes-256-r5", "aes-256-r6"):
            self.r = 5 if method == "aes-256-r5" else 6
            self.v = 5
            self.n = 32
            key = hashlib.sha256(doc_id + b"synth-256").digest()
            self.key = key
            vsalt = b"VALSALT1"
            ksalt = b"KEYSALT1"
            if self.r == 5:
                uh = hashlib.sha256(b"" + vsalt).digest()
                kh = hashlib.sha256(b"" + ksalt).digest()
            else:
                uh = pdfcore._hash_r6(b"", vsalt, b"")
                kh = pdfcore._hash_r6(b"", ksalt, b"")
            self.U = uh + vsalt + ksalt
            self.UE = pdfcore.aes_cbc_encrypt(kh, b"\x00" * 16, key)
            self.O = uh + vsalt + ksalt
            self.OE = self.UE
            enc = {"Filter": "Standard", "V": 5, "R": self.r, "Length": 256, "P": self.P,
                   "O": self.O, "U": self.U, "OE": self.OE, "UE": self.UE,
                   "CF": {"StdCF": {"CFM": "AESV3", "AuthEvent": "DocOpen", "Length": 32}},
                   "StmF": "StdCF", "StrF": "StdCF"}
        else:
            raise ValueError("unknown fixture encryption %r" % method)
        self.enc = enc
        writer.set(self.encrypt_obj_num, enc, None)

    def _object_key(self, num, gen):
        if self.r >= 5:
            return self.key
        h = hashlib.md5(self.key + struct.pack("<I", num)[:3] + struct.pack("<I", gen)[:2]
                        + (b"sAlT" if self.method == "aes-128" else b""))
        return h.digest()[:min(self.n + 5, 16)]

    def encrypt(self, num, gen, data, is_stream=False):
        if not data:
            return data
        key = self._object_key(num, gen)
        if self.method in ("rc4-40", "rc4-128"):
            return pdfcore.rc4(key, data)
        # AES: deterministic IV derived from object id
        iv = hashlib.md5(b"iv" + struct.pack("<I", num)).digest()
        pad = 16 - (len(data) % 16)
        body = data + bytes([pad]) * pad
        return iv + pdfcore.aes_cbc_encrypt(key, iv, body)


# --------------------------------------------------------------------------- layout helpers
def wrap_text(text, width, size, hyphenate=False, lang="latin"):
    """Greedy wrap using the deterministic width table. Returns list of lines."""
    if lang == "cjk":
        lines = []
        cur = ""
        for ch in text:
            if text_width(cur + ch, size) > width and cur:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            lines.append(cur)
        return lines
    words = text.split(" ")
    lines = []
    cur = ""
    for w in words:
        cand = (cur + " " + w) if cur else w
        if text_width(cand, size) <= width or not cur:
            if not cur and text_width(w, size) > width and hyphenate and len(w) > 6:
                # split a long word with a hyphen
                head = ""
                for ch in w:
                    if text_width(head + ch + "-", size) > width and head:
                        break
                    head += ch
                lines.append(head + "-")
                cur = w[len(head):]
            else:
                cur = cand
        else:
            if hyphenate and len(w) > 6 and text_width(cur + " " + w[:3], size) > width - size * 2:
                pass
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


# --------------------------------------------------------------------------- builder
def _spec_chars(spec):
    chars = set()
    for page in spec.get("pages") or []:
        for el in page.get("elements") or []:
            for key in ("text",):
                if isinstance(el.get(key), str):
                    chars.update(el[key])
            if isinstance(el.get("rows"), list):
                for row in el["rows"]:
                    for cell in row:
                        chars.update(str(cell))
    return "".join(sorted(chars))


def build_pdf(spec: dict) -> bytes:
    options = spec.get("options") or {}
    doc_id = spec.get("doc_id", "SYNTH")
    spec_chars = _spec_chars(spec)
    w = PDFWriter(doc_id=doc_id, options=options)

    # reserve the catalog and page-tree numbers FIRST: font/page objects are
    # allocated afterwards, so no object number can ever be reused.
    catalog_n = w.alloc()
    pages_n = w.alloc()
    w.root_num = catalog_n
    font_nums = {}
    font_defs = spec.get("fonts") or {
        "body": {"base": "Helvetica"},
        "bold": {"base": "Helvetica-Bold"},
        "title": {"base": "Helvetica-Bold", "width_scale": 1.0},
        "mono": {"base": "Courier"},
        "cjk": {"type0": True},
    }
    font_dict = {}
    for key, fdef in font_defs.items():
        n = w.alloc()
        font_nums[key] = n
        if fdef.get("type0"):
            enc = {"Type": "Font", "Subtype": "Type0", "BaseFont": pdfcore.Name("SynthCJK"),
                   "Encoding": pdfcore.Name("Identity-H"), "DescendantFonts": [pdfcore.Ref(n + 1000, 0)]}
            cid_n = n + 1000
            w.set(cid_n, {"Type": "Font", "Subtype": "CIDFontType2", "BaseFont": pdfcore.Name("SynthCJK"),
                          "CIDSystemInfo": {"Registry": b"Synth", "Ordering": b"UCS", "Supplement": 0},
                          "DW": 1000, "W": [32, [500]]})
            cmap_n = n + 2000
            cmap = _make_tounicode_cmap(spec_chars)
            w.set(cmap_n, {"Filter": "FlateDecode"}, zlib.compress(cmap))
            enc["ToUnicode"] = pdfcore.Ref(cmap_n, 0)
            w.set(n, enc)
        else:
            widths = [char_width(chr(c)) if 32 <= c < 127 else 556 for c in range(32, 256)]
            fd = {"Type": "Font", "Subtype": "Type1", "BaseFont": pdfcore.Name(fdef.get("base", "Helvetica")),
                  "Encoding": pdfcore.Name("WinAnsiEncoding"), "FirstChar": 32, "Widths": widths}
            w.set(n, fd)
        font_dict[key] = pdfcore.Ref(n, 0)

    page_refs = []
    page_num_next = 3
    res_fonts = dict(font_dict)

    for page_i, page in enumerate(spec.get("pages") or []):
        pw = float(page.get("width", 612))
        ph = float(page.get("height", 792))
        rotate = int(page.get("rotate", 0) or 0)
        content = []
        xobjects = {}
        img_counter = [0]

        def emit_text(x, y, size, fontkey, text, align="left"):
            enc = "cjk" if font_defs.get(fontkey, {}).get("type0") else "win"
            if enc == "cjk":
                payload = "<" + text.encode("utf-16-be", "replace").hex().upper() + ">"
                font_res = fontkey
            else:
                raw = text.encode("cp1252", "replace").replace(b"\\", b"\\\\")
                raw = raw.replace(b"(", b"\\(").replace(b")", b"\\)")
                payload = b"(" + raw + b")"
                font_res = fontkey
            if align != "left":
                tw = text_width(text, size)
                x = x - tw if align == "right" else x - tw / 2.0
            yy = ph - y  # top-down -> PDF user space
            content.append(b"BT /%s %.3f Tf 1 0 0 1 %.3f %.3f Tm " % (font_res.encode(), size, x, yy)
                           + (payload if isinstance(payload, bytes) else payload.encode())
                           + b" Tj ET\n")

        for el in page.get("elements") or []:
            kind = el.get("kind", "text")
            if kind == "text":
                emit_text(float(el["x"]), float(el["y"]), float(el.get("size", 10)),
                          el.get("font", "body"), el.get("text", ""), el.get("align", "left"))
            elif kind == "paragraph":
                size = float(el.get("size", 10))
                x = float(el["x"])
                y = float(el["y"])
                width = float(el.get("width", 200))
                leading = float(el.get("leading", size * 1.2))
                lang = "cjk" if font_defs.get(el.get("font", "body"), {}).get("type0") else "latin"
                lines = wrap_text(el.get("text", ""), width, size, bool(el.get("hyphenate")), lang) \
                    if el.get("wrap", True) else el.get("text", "").split("\n")
                for i, line in enumerate(lines):
                    emit_text(x, y + i * leading, size, el.get("font", "body"), line)
            elif kind == "table":
                size = float(el.get("size", 9))
                y0 = float(el["y"])
                leading = float(el.get("leading", size * 1.35))
                col_x = [float(v) for v in el["col_x"]]
                for r, row in enumerate(el.get("rows") or []):
                    for c, cell in enumerate(row):
                        if c < len(col_x) and str(cell) != "":
                            emit_text(col_x[c], y0 + r * leading, size, el.get("font", "body"), str(cell))
            elif kind == "image":
                img_counter[0] += 1
                name = "Im%d" % img_counter[0]
                iw = int(el.get("px_w", 64))
                ih = int(el.get("px_h", 48))
                data = bytes([(0x40 + (i * 7) % 0x80) for i in range(iw * ih)])
                img_n = w.alloc()
                w.set(img_n, {"Type": "XObject", "Subtype": "Image", "Width": iw, "Height": ih,
                              "ColorSpace": "DeviceGray", "BitsPerComponent": 8}, data)
                xobjects[name] = pdfcore.Ref(img_n, 0)
                x = float(el["x"])
                y_top = float(el["y"])
                ew = float(el.get("w", 200))
                eh = float(el.get("h", 120))
                y_bottom = ph - (y_top + eh)
                content.append(b"q %.3f 0 0 %.3f %.3f %.3f cm /%s Do Q\n"
                               % (ew, eh, x, y_bottom, name.encode()))
            elif kind == "raw":
                # Escape hatch for regression fixtures (e.g. an inline image):
                # literal content-stream bytes, no interpretation.
                content.append(bytes(el.get("bytes", b"")).decode("latin-1").encode("latin-1"))
            elif kind == "rule":
                x0, y0, x1, y1 = (float(el["x0"]), ph - float(el["y0"]),
                                  float(el["x1"]), ph - float(el["y1"]))
                content.append(b"q 0.5 w %.3f %.3f m %.3f %.3f l S Q\n" % (x0, y0, x1, y1))
            elif kind == "rect":
                x, y, ew, eh = float(el["x"]), float(el["y"]), float(el["w"]), float(el["h"])
                content.append(b"q %.3f %.3f %.3f %.3f re f Q\n" % (x, ph - y - eh, ew, eh))

        page_obj_n = w.alloc()
        content_n = w.alloc()
        stream = b"".join(content)
        w.set(content_n, {}, stream)
        page_dict = {"Type": "Page", "Parent": pdfcore.Ref(pages_n, 0),
                     "MediaBox": [0, 0, pw, ph],
                     "Resources": {"Font": res_fonts,
                                   "XObject": xobjects or {}},
                     "Contents": pdfcore.Ref(content_n, 0)}
        if rotate:
            page_dict["Rotate"] = rotate
        w.set(page_obj_n, page_dict)
        page_refs.append(pdfcore.Ref(page_obj_n, 0))

    w.set(pages_n, {"Type": "Pages", "Kids": page_refs, "Count": len(page_refs)})
    w.set(catalog_n, {"Type": "Catalog", "Pages": pdfcore.Ref(pages_n, 0)})
    info_n = w.alloc()
    w.set(info_n, {"Producer": b"synth_pdf.py (fixture builder)", "Title": spec.get("title", ""),
                   "Creator": b"pdf-reading Skill self-test"})
    # attach /Info only when not encrypted (encrypted strings would need the key)
    data = w.build()
    return data


def _make_tounicode_cmap(extra=""):
    entries = []
    seen = set()
    for code in range(0x20, 0x7F):
        entries.append("<%04X> <%04X>" % (code, code))
        seen.add(code)
    greek = "\u03b1\u03b2\u03b3\u03b4\u03b5\u03b8\u03bb\u03bc\u03c0\u03c3\u03c4\u03c9\u0394\u03a9\u2211\u221a\u221e\u2264\u2265\u2260\u00d7\u00b1\u2192"
    ligs = "\ufb01\ufb02\ufb00\ufb03\ufb04"
    for ch in greek + ligs + "\u2013\u2014\u2018\u2019\u201c\u201d\u2026\u00b7\u00b0\u00b5" + extra:
        if ord(ch) in seen:
            continue
        seen.add(ord(ch))
        entries.append("<%04X> <%04X>" % (ord(ch), ord(ch)))
    body = "\n".join(entries)
    return ("/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
            "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
            "%d beginbfchar\n%s\nendbfchar\nendcmap\nend end\n" % (len(entries), body)).encode("latin-1")


# --------------------------------------------------------------------------- CLI
def cmd_build(args):
    spec = json.loads(pathlib.Path(args.spec).read_text(encoding="utf-8"))
    data = build_pdf(spec)
    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    info = {
        "spec": str(args.spec),
        "pdf": str(out),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "pages": len(spec.get("pages") or []),
        "logical_blocks": len(spec.get("logical") or []),
        "options": spec.get("options") or {},
    }
    if args.truth:
        pathlib.Path(args.truth).write_text(
            json.dumps({"truth": spec.get("logical") or [], "doc_id": spec.get("doc_id"),
                        "options": spec.get("options") or {}}, ensure_ascii=False, indent=2),
            encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_selftest(args):
    spec = minimal_spec()
    data = build_pdf(spec)
    ok = data.startswith(b"%PDF-") and b"%%EOF" in data and b"Hello" in data
    # round-trip through pdfcore
    doc = pdfcore.open_pdf(data)
    ok = ok and len(doc.pages) == 1
    print(json.dumps({"selftest": "pass" if ok else "fail", "bytes": len(data),
                      "pages": len(doc.pages)}, ensure_ascii=False))
    return 0 if ok else 1


def minimal_spec():
    return {
        "doc_id": "MIN",
        "pages": [{"width": 612, "height": 792, "elements": [
            {"kind": "text", "x": 72, "y": 100, "size": 12, "font": "body", "text": "Hello World"}
        ]}],
        "logical": [{"block": "B1", "kind": "paragraph", "text": "Hello World"}],
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="synth_pdf: deterministic synthetic PDF builder")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("build")
    p.add_argument("--spec", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--truth", default=None)
    sub.add_parser("selftest")
    args = ap.parse_args(argv)
    if args.cmd == "build":
        return cmd_build(args)
    return cmd_selftest(args)


if __name__ == "__main__":
    raise SystemExit(main())
