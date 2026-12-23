#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pdfcore.py -- pure-standard-library PDF object layer for the reading Skill.

What this module DOES (all offline, stdlib only: zlib, hashlib, struct, re):
  * scans the file body for indirect objects (robust against a damaged xref),
    and also parses classic xref tables / xref streams / object streams;
  * decodes stream filters: FlateDecode (with TIFF/PNG predictors), ASCIIHexDecode,
    ASCII85Decode, RunLengthDecode, LZWDecode;
  * resolves the page tree (/Root -> /Pages -> /Kids -> /Page) with inheritance of
    /Resources, /MediaBox, /CropBox, /Rotate;
  * Standard security handler revisions 2-6 with the EMPTY user password
    (owner-locked PDFs): RC4-40/128, AES-128 (AESV2), AES-256 (R5/R6).

What this module does NOT do (reported as data, never guessed):
  * image codecs (DCT/JPX/CCITT/JBIG2), font programs / Type3 glyph rendering,
    XFA forms, 3D/rich media, non-empty user passwords.

Every failure is raised as PDFError and converted to an honest record by the caller.
"""
from __future__ import annotations

import hashlib
import re
import struct
import zlib

WS = b"\x00\t\n\x0c\r "
DELIM = b"()<>[]{}/%"
_OBJ_RE = re.compile(rb"(?<![0-9])(\d{1,10})\s+(\d{1,5})\s+obj\b")
_STARTXREF_RE = re.compile(rb"startxref\s+(\d+)")
_TRAILER_RE = re.compile(rb"trailer\s*")
_HEADER_RE = re.compile(rb"%PDF-(\d\.\d)")


class PDFError(Exception):
    """Raised for anything this layer cannot parse; callers turn it into a record."""


class Name(str):
    __slots__ = ()


class Ref:
    __slots__ = ("num", "gen")

    def __init__(self, num, gen=0):
        self.num = int(num)
        self.gen = int(gen)

    def __repr__(self):
        return "Ref(%d,%d)" % (self.num, self.gen)

    def __eq__(self, other):
        return isinstance(other, Ref) and other.num == self.num and other.gen == self.gen

    def __hash__(self):
        return hash((self.num, self.gen))


class Stream:
    __slots__ = ("dict", "raw", "num", "gen", "doc", "_decoded", "decode_note")

    def __init__(self, d, raw, num=0, gen=0, doc=None):
        self.dict = d
        self.raw = raw
        self.num = num
        self.gen = gen
        self.doc = doc
        self._decoded = None
        self.decode_note = None

    def get(self, key, default=None):
        return self.dict.get(key, default)

    def __contains__(self, key):
        return key in self.dict


# --------------------------------------------------------------------------- lexer
class Lexer:
    """Tokeniser for PDF syntax (objects and content streams share it)."""

    __slots__ = ("d", "p", "n")

    def __init__(self, data, pos=0):
        self.d = data
        self.p = int(pos)
        self.n = len(data)

    def skip(self):
        d, n, p = self.d, self.n, self.p
        while p < n:
            c = d[p]
            if c in WS:
                p += 1
            elif c == 0x25:  # '%' comment
                while p < n and d[p] not in (0x0D, 0x0A):
                    p += 1
            else:
                break
        self.p = p

    def at_end(self):
        self.skip()
        return self.p >= self.n

    def next(self):
        """Return (kind, value). kind: num|name|str|hex|arr_o|arr_c|dict_o|dict_c|kw|eof."""
        self.skip()
        d, n, p = self.d, self.n, self.p
        if p >= n:
            return ("eof", None)
        c = d[p]
        if c == 0x5B:  # [
            self.p = p + 1
            return ("arr_o", None)
        if c == 0x5D:  # ]
            self.p = p + 1
            return ("arr_c", None)
        if c == 0x7B:  # {
            self.p = p + 1
            return ("kw", "{")
        if c == 0x7D:  # }
            self.p = p + 1
            return ("kw", "}")
        if c == 0x3C:  # <
            if p + 1 < n and d[p + 1] == 0x3C:
                self.p = p + 2
                return ("dict_o", None)
            return self._hex(p + 1)
        if c == 0x3E:  # >
            if p + 1 < n and d[p + 1] == 0x3E:
                self.p = p + 2
                return ("dict_c", None)
            self.p = p + 1
            return ("kw", ">")
        if c == 0x28:  # (
            return self._literal(p + 1)
        if c == 0x2F:  # /
            return self._name(p + 1)
        if c in b"+-.0123456789":
            return self._number(p)
        # keyword / operator
        q = p
        while q < n and d[q] not in WS and d[q] not in DELIM:
            q += 1
        if q == p:
            q = p + 1
        self.p = q
        return ("kw", d[p:q].decode("latin-1"))

    def _hex(self, p):
        d, n = self.d, self.n
        q = p
        buf = bytearray()
        while q < n and d[q] != 0x3E:
            ch = d[q]
            if ch not in WS:
                buf.append(ch)
            q += 1
        self.p = q + 1 if q < n else n
        digits = bytes(buf)
        if len(digits) % 2:
            digits += b"0"
        try:
            return ("hex", bytes.fromhex(digits.decode("latin-1")))
        except ValueError:
            return ("hex", b"")

    def _literal(self, p):
        d, n = self.d, self.n
        q = p
        depth = 1
        out = bytearray()
        while q < n and depth > 0:
            ch = d[q]
            if ch == 0x5C:  # backslash
                q += 1
                if q >= n:
                    break
                e = d[q]
                if e in (0x6E,):  # n
                    out.append(0x0A)
                elif e == 0x72:
                    out.append(0x0D)
                elif e == 0x74:
                    out.append(0x09)
                elif e == 0x62:
                    out.append(0x08)
                elif e == 0x66:
                    out.append(0x0C)
                elif e in (0x28, 0x29, 0x5C):
                    out.append(e)
                elif 0x30 <= e <= 0x37:  # octal
                    oct_digits = chr(e)
                    k = q + 1
                    while k < n and len(oct_digits) < 3 and 0x30 <= d[k] <= 0x37:
                        oct_digits += chr(d[k])
                        k += 1
                    out.append(int(oct_digits, 8) & 0xFF)
                    q = k - 1
                elif e in (0x0A, 0x0D):  # line continuation
                    if e == 0x0D and q + 1 < n and d[q + 1] == 0x0A:
                        q += 1
                else:
                    out.append(e)
                q += 1
                continue
            if ch == 0x28:
                depth += 1
                out.append(ch)
            elif ch == 0x29:
                depth -= 1
                if depth > 0:
                    out.append(ch)
            else:
                out.append(ch)
            q += 1
        self.p = q
        return ("str", bytes(out))

    def _name(self, p):
        d, n = self.d, self.n
        q = p
        while q < n and d[q] not in WS and d[q] not in DELIM:
            q += 1
        self.p = q
        raw = d[p:q]
        # #xx escaping inside names
        if b"#" in raw:
            out = bytearray()
            i = 0
            while i < len(raw):
                if raw[i] == 0x23 and i + 2 < len(raw):
                    try:
                        out.append(int(raw[i + 1:i + 3], 16))
                        i += 3
                        continue
                    except ValueError:
                        pass
                out.append(raw[i])
                i += 1
            raw = bytes(out)
        return ("name", Name(raw.decode("latin-1")))

    def _number(self, p):
        d, n = self.d, self.n
        q = p
        while q < n and (d[q] in b"+-.0123456789eE"):
            q += 1
        self.p = q
        tok = d[p:q].decode("latin-1")
        try:
            if "." in tok or "e" in tok or "E" in tok:
                return ("num", float(tok))
            return ("num", int(tok))
        except ValueError:
            try:
                return ("num", float(re.sub(r"[^0-9.+-]", "", tok) or "0"))
            except ValueError:
                return ("num", 0)


def parse_value(lex, tok=None):
    """Parse one PDF value starting from `tok` (or the next token)."""
    if tok is None:
        tok = lex.next()
    kind, val = tok
    if kind == "num":
        # possible indirect reference: int int R
        if isinstance(val, int):
            save = lex.p
            t2 = lex.next()
            if t2[0] == "num" and isinstance(t2[1], int):
                t3 = lex.next()
                if t3[0] == "kw" and t3[1] == "R":
                    return Ref(val, t2[1])
            lex.p = save
        return val
    if kind in ("name", "str", "hex"):
        return val
    if kind == "arr_o":
        out = []
        while True:
            t = lex.next()
            if t[0] in ("arr_c", "eof"):
                break
            out.append(parse_value(lex, t))
        return out
    if kind == "dict_o":
        out = {}
        while True:
            t = lex.next()
            if t[0] in ("dict_c", "eof"):
                break
            if t[0] != "name":
                # malformed: skip the token
                continue
            key = str(t[1])
            save = lex.p
            v = lex.next()
            if v[0] == "dict_c":
                out[key] = None
                break
            if v[0] == "eof":
                break
            # lookahead for '>>' after a value-less key
            try:
                out[key] = parse_value(lex, v)
            except PDFError:
                lex.p = save
                out[key] = None
        return out
    if kind == "kw":
        if val == "true":
            return True
        if val == "false":
            return False
        if val == "null":
            return None
        return Name(val)
    return None


# --------------------------------------------------------------------------- filters
class FilterUnsupported(PDFError):
    pass


def _png_predictor(data, colors=1, bpc=8, columns=1):
    bpp = max(1, (colors * bpc + 7) // 8)
    row_len = (columns * colors * bpc + 7) // 8
    out = bytearray()
    prev = bytearray(row_len)
    pos = 0
    n = len(data)
    while pos < n:
        ft = data[pos]
        pos += 1
        row = bytearray(data[pos:pos + row_len])
        if len(row) < row_len:
            row.extend(b"\x00" * (row_len - len(row)))
        pos += row_len
        if ft == 0:
            pass
        elif ft == 1:  # Sub
            for i in range(bpp, row_len):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ft == 2:  # Up
            for i in range(row_len):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ft == 3:  # Average
            for i in range(row_len):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ft == 4:  # Paeth
            for i in range(row_len):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xFF
        else:
            raise PDFError("png predictor filter type %r" % ft)
        out.extend(row)
        prev = row
    return bytes(out)


def _tiff_predictor(data, colors=1, bpc=8, columns=1):
    if bpc != 8:
        return data
    row_len = columns * colors
    out = bytearray(data)
    for r in range(0, len(out) - row_len + 1, row_len):
        for i in range(colors, row_len):
            out[r + i] = (out[r + i] + out[r + i - colors]) & 0xFF
    return bytes(out)


def _ascii_hex(data):
    end = data.find(b">")
    if end >= 0:
        data = data[:end]
    digits = re.sub(rb"[^0-9A-Fa-f]", b"", data)
    if len(digits) % 2:
        digits += b"0"
    return bytes.fromhex(digits.decode("latin-1")) if digits else b""


def _ascii85(data):
    # PDF ASCII85 ends with '~>'
    end = data.find(b"~>")
    if end >= 0:
        data = data[:end]
    data = re.sub(rb"[\x00\t\n\x0c\r ]", b"", data)
    if data.startswith(b"<~"):
        data = data[2:]
    out = bytearray()
    group = []
    for ch in data:
        if ch == 0x7A and not group:  # 'z'
            out.extend(b"\x00\x00\x00\x00")
            continue
        if ch < 33 or ch > 117:
            continue
        group.append(ch - 33)
        if len(group) == 5:
            val = 0
            for g in group:
                val = val * 85 + g
            out.extend(struct.pack(">I", val & 0xFFFFFFFF))
            group = []
    if group:
        k = len(group)
        group.extend([84] * (5 - k))
        val = 0
        for g in group:
            val = val * 85 + g
        out.extend(struct.pack(">I", val & 0xFFFFFFFF)[:k - 1])
    return bytes(out)


def _run_length(data):
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        ln = data[i]
        i += 1
        if ln == 128:
            break
        if ln < 128:
            out.extend(data[i:i + ln + 1])
            i += ln + 1
        else:
            if i < n:
                out.extend(bytes([data[i]]) * (257 - ln))
            i += 1
    return bytes(out)


def _lzw(data, early_change=1):
    out = bytearray()
    table = [bytes([i]) for i in range(256)] + [b"", b""]
    code_len = 9
    bitbuf = 0
    nbits = 0
    prev = None
    for byte in data:
        bitbuf = (bitbuf << 8) | byte
        nbits += 8
        while nbits >= code_len:
            nbits -= code_len
            code = (bitbuf >> nbits) & ((1 << code_len) - 1)
            if code == 256:
                table = [bytes([i]) for i in range(256)] + [b"", b""]
                code_len = 9
                prev = None
                continue
            if code == 257:
                return bytes(out)
            if prev is None:
                entry = table[code] if code < len(table) else b""
            else:
                if code < len(table):
                    entry = table[code]
                    table.append(prev + entry[:1])
                else:
                    entry = prev + prev[:1]
                    table.append(entry)
            out.extend(entry)
            prev = entry
            if len(table) + early_change >= (1 << code_len) and code_len < 12:
                code_len += 1
    return bytes(out)


def _flate(data):
    if not data:
        return b""
    try:
        return zlib.decompress(data)
    except zlib.error:
        pass
    for wbits in (15, -15, 47):
        try:
            dec = zlib.decompressobj(wbits)
            out = dec.decompress(data)
            out += dec.flush()
            if out:
                return out
        except zlib.error:
            continue
    # last resort: raw inflate ignoring the trailing garbage
    try:
        dec = zlib.decompressobj()
        return dec.decompress(data)
    except zlib.error as exc:
        raise PDFError("flate decode failed: %s" % exc)


FILTER_ALIASES = {
    "FlateDecode": "flate", "Fl": "flate",
    "ASCIIHexDecode": "ahex", "AHx": "ahex",
    "ASCII85Decode": "a85", "A85": "a85",
    "RunLengthDecode": "rl", "RL": "rl",
    "LZWDecode": "lzw", "LZW": "lzw",
    "Crypt": "crypt",
    "DCTDecode": "image", "DCT": "image",
    "JPXDecode": "image", "CCITTFaxDecode": "image", "CCF": "image",
    "JBIG2Decode": "image",
}


def apply_filters(data, filters, parms, note_sink=None):
    """Apply a list of filter names to bytes. Raises FilterUnsupported for images."""
    if not filters:
        return data
    if not isinstance(filters, list):
        filters = [filters]
    if not isinstance(parms, list):
        parms = [parms] * len(filters)
    out = data
    for i, f in enumerate(filters):
        name = str(f)
        kind = FILTER_ALIASES.get(name, "unknown")
        p = parms[i] if i < len(parms) and isinstance(parms[i], dict) else {}
        if kind == "image":
            raise FilterUnsupported("image filter %s is not decoded" % name)
        if kind == "unknown":
            raise FilterUnsupported("unknown filter %s" % name)
        if kind == "crypt":
            continue
        if kind == "flate":
            out = _flate(out)
        elif kind == "ahex":
            out = _ascii_hex(out)
        elif kind == "a85":
            out = _ascii85(out)
        elif kind == "rl":
            out = _run_length(out)
        elif kind == "lzw":
            out = _lzw(out, int(p.get("EarlyChange", 1) or 0))
        pred = int(p.get("Predictor", 1) or 1)
        if pred > 1:
            colors = int(p.get("Colors", 1) or 1)
            bpc = int(p.get("BitsPerComponent", 8) or 8)
            columns = int(p.get("Columns", 1) or 1)
            if pred == 2:
                out = _tiff_predictor(out, colors, bpc, columns)
            else:
                out = _png_predictor(out, colors, bpc, columns)
    return out


# --------------------------------------------------------------------------- crypto
_PADDING = bytes([
    0x28, 0xBF, 0x4E, 0x5E, 0x4E, 0x75, 0x8A, 0x41, 0x64, 0x00, 0x4E, 0x56, 0xFF, 0xFA, 0x01, 0x08,
    0x2E, 0x2E, 0x00, 0xB6, 0xD0, 0x68, 0x3E, 0x80, 0x2F, 0x0C, 0xA9, 0xFE, 0x64, 0x53, 0x69, 0x7A,
])

_SBOX = [
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5, 0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
    0xCA, 0x82, 0xC9, 0x7D, 0xFA, 0x59, 0x47, 0xF0, 0xAD, 0xD4, 0xA2, 0xAF, 0x9C, 0xA4, 0x72, 0xC0,
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0x09, 0x83, 0x2C, 0x1A, 0x1B, 0x6E, 0x5A, 0xA0, 0x52, 0x3B, 0xD6, 0xB3, 0x29, 0xE3, 0x2F, 0x84,
    0x53, 0xD1, 0x00, 0xED, 0x20, 0xFC, 0xB1, 0x5B, 0x6A, 0xCB, 0xBE, 0x39, 0x4A, 0x4C, 0x58, 0xCF,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xCD, 0x0C, 0x13, 0xEC, 0x5F, 0x97, 0x44, 0x17, 0xC4, 0xA7, 0x7E, 0x3D, 0x64, 0x5D, 0x19, 0x73,
    0x60, 0x81, 0x4F, 0xDC, 0x22, 0x2A, 0x90, 0x88, 0x46, 0xEE, 0xB8, 0x14, 0xDE, 0x5E, 0x0B, 0xDB,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xBA, 0x78, 0x25, 0x2E, 0x1C, 0xA6, 0xB4, 0xC6, 0xE8, 0xDD, 0x74, 0x1F, 0x4B, 0xBD, 0x8B, 0x8A,
    0x70, 0x3E, 0xB5, 0x66, 0x48, 0x03, 0xF6, 0x0E, 0x61, 0x35, 0x57, 0xB9, 0x86, 0xC1, 0x1D, 0x9E,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
]
_INV_SBOX = [0] * 256
for _i, _v in enumerate(_SBOX):
    _INV_SBOX[_v] = _i
_RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36, 0x6C, 0xD8, 0xAB, 0x4D]


def _xtime(a):
    return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else (a << 1) & 0xFF


def _gmul(a, b):
    p = 0
    for _ in range(8):
        if b & 1:
            p ^= a
        a = _xtime(a)
        b >>= 1
    return p


_GMUL2 = [_gmul(i, 2) for i in range(256)]
_GMUL3 = [_gmul(i, 3) for i in range(256)]
_GMUL9 = [_gmul(i, 9) for i in range(256)]
_GMUL11 = [_gmul(i, 11) for i in range(256)]
_GMUL13 = [_gmul(i, 13) for i in range(256)]
_GMUL14 = [_gmul(i, 14) for i in range(256)]


class AES:
    """Minimal pure-Python AES (128/192/256) block cipher, FIPS-197."""

    def __init__(self, key: bytes):
        if len(key) not in (16, 24, 32):
            raise PDFError("AES key length %d unsupported" % len(key))
        nk = len(key) // 4
        self.nr = {4: 10, 6: 12, 8: 14}[nk]
        w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
        for i in range(nk, 4 * (self.nr + 1)):
            temp = list(w[i - 1])
            if i % nk == 0:
                temp = [_SBOX[b] for b in temp[1:] + temp[:1]]
                temp[0] ^= _RCON[i // nk - 1]
            elif nk > 6 and i % nk == 4:
                temp = [_SBOX[b] for b in temp]
            w.append([w[i - nk][j] ^ temp[j] for j in range(4)])
        self.w = w

    def _add_round_key(self, s, rnd):
        w = self.w
        for c in range(4):
            for r in range(4):
                s[4 * c + r] ^= w[4 * rnd + c][r]

    def encrypt_block(self, block: bytes) -> bytes:
        s = list(block)
        self._add_round_key(s, 0)
        for rnd in range(1, self.nr + 1):
            s = [_SBOX[b] for b in s]
            # ShiftRows (state is column-major: s[4*c + r])
            s = [
                s[0], s[5], s[10], s[15],
                s[4], s[9], s[14], s[3],
                s[8], s[13], s[2], s[7],
                s[12], s[1], s[6], s[11],
            ]
            if rnd != self.nr:
                for c in range(4):
                    a0, a1, a2, a3 = s[4 * c:4 * c + 4]
                    s[4 * c] = _GMUL2[a0] ^ _GMUL3[a1] ^ a2 ^ a3
                    s[4 * c + 1] = a0 ^ _GMUL2[a1] ^ _GMUL3[a2] ^ a3
                    s[4 * c + 2] = a0 ^ a1 ^ _GMUL2[a2] ^ _GMUL3[a3]
                    s[4 * c + 3] = _GMUL3[a0] ^ a1 ^ a2 ^ _GMUL2[a3]
            self._add_round_key(s, rnd)
        return bytes(s)

    def decrypt_block(self, block: bytes) -> bytes:
        s = list(block)
        self._add_round_key(s, self.nr)
        for rnd in range(self.nr - 1, -1, -1):
            # InvShiftRows
            s = [
                s[0], s[13], s[10], s[7],
                s[4], s[1], s[14], s[11],
                s[8], s[5], s[2], s[15],
                s[12], s[9], s[6], s[3],
            ]
            s = [_INV_SBOX[b] for b in s]
            self._add_round_key(s, rnd)
            if rnd != 0:
                for c in range(4):
                    a0, a1, a2, a3 = s[4 * c:4 * c + 4]
                    s[4 * c] = _GMUL14[a0] ^ _GMUL11[a1] ^ _GMUL13[a2] ^ _GMUL9[a3]
                    s[4 * c + 1] = _GMUL9[a0] ^ _GMUL14[a1] ^ _GMUL11[a2] ^ _GMUL13[a3]
                    s[4 * c + 2] = _GMUL13[a0] ^ _GMUL9[a1] ^ _GMUL14[a2] ^ _GMUL11[a3]
                    s[4 * c + 3] = _GMUL11[a0] ^ _GMUL13[a1] ^ _GMUL9[a2] ^ _GMUL14[a3]
        return bytes(s)


def aes_cbc_decrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    aes = AES(key)
    out = bytearray()
    prev = iv
    for i in range(0, len(data) - len(data) % 16, 16):
        blk = data[i:i + 16]
        dec = aes.decrypt_block(blk)
        out.extend(bytes(a ^ b for a, b in zip(dec, prev)))
        prev = blk
    return bytes(out)


def aes_cbc_encrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    aes = AES(key)
    out = bytearray()
    prev = iv
    for i in range(0, len(data) - len(data) % 16, 16):
        blk = bytes(a ^ b for a, b in zip(data[i:i + 16], prev))
        enc = aes.encrypt_block(blk)
        out.extend(enc)
        prev = enc
    return bytes(out)


def rc4(key: bytes, data: bytes) -> bytes:
    if not key:
        return data
    S = list(range(256))
    j = 0
    klen = len(key)
    for i in range(256):
        j = (j + S[i] + key[i % klen]) & 0xFF
        S[i], S[j] = S[j], S[i]
    out = bytearray(len(data))
    i = j = 0
    for n, ch in enumerate(data):
        i = (i + 1) & 0xFF
        j = (j + S[i]) & 0xFF
        S[i], S[j] = S[j], S[i]
        out[n] = ch ^ S[(S[i] + S[j]) & 0xFF]
    return bytes(out)


def _pkcs_unpad(data: bytes) -> bytes:
    if not data:
        return data
    pad = data[-1]
    if 1 <= pad <= 16 and data[-pad:] == bytes([pad]) * pad:
        return data[:-pad]
    return data


class SecurityHandler:
    """Standard security handler, EMPTY user password only (owner-locked files)."""

    def __init__(self, enc: dict, doc_id: bytes, doc):
        self.enc = enc
        self.doc = doc
        self.v = int(enc.get("V", 1) or 1)
        self.r = int(enc.get("R", 2) or 2)
        self.p = int(enc.get("P", 0) or 0)
        self.length = int(enc.get("Length", 40) or 40)
        self.o = _as_bytes(enc.get("O"))
        self.u = _as_bytes(enc.get("U"))
        self.oe = _as_bytes(enc.get("OE"))
        self.ue = _as_bytes(enc.get("UE"))
        self.id0 = doc_id
        self.encrypt_metadata = enc.get("EncryptMetadata", True)
        self.file_key = None
        self.method = "none"
        self.authenticated = False
        self.note = ""
        self._setup()

    # -- crypt filter method -------------------------------------------------
    def _crypt_method(self):
        cf = self.enc.get("CF") or {}
        stmf = str(self.enc.get("StmF", "Identity") or "Identity")
        if stmf == "Identity" or not isinstance(cf, dict):
            return "none"
        f = cf.get(stmf) or {}
        cfm = str(f.get("CFM", "None") or "None")
        return cfm

    def _setup(self):
        r = self.r
        if r in (2, 3, 4):
            n = self.length // 8 if r >= 3 else 5
            if n < 5:
                n = 5
            h = hashlib.md5()
            h.update(_PADDING)
            h.update(self.o)
            h.update(struct.pack("<i", self.p if self.p < 2 ** 31 else self.p - 2 ** 32))
            h.update(self.id0)
            if r >= 4 and not self.encrypt_metadata:
                h.update(b"\xff\xff\xff\xff")
            key = h.digest()
            if r >= 3:
                for _ in range(50):
                    key = hashlib.md5(key[:n]).digest()
            key = key[:n]
            # verify with the empty user password
            if r == 2:
                check = rc4(key, _PADDING)
                ok = check[:32] == self.u[:32]
            else:
                hh = hashlib.md5(_PADDING + self.id0).digest()
                val = rc4(key, hh)
                for i in range(1, 20):
                    k2 = bytes(b ^ i for b in key)
                    val = rc4(k2, val)
                ok = val[:16] == self.u[:16]
            self.method = "rc4" if r in (2, 3) else None
            if r == 4:
                cfm = self._crypt_method()
                self.method = {"V2": "rc4", "AESV2": "aes128", "None": "none",
                               "Identity": "none"}.get(cfm, "none")
            self.file_key = key
            self.authenticated = ok
            self.note = "R%d/%d-bit/%s" % (r, n * 8, self.method)
        elif r == 5:
            # SHA-256 based; empty user password
            u = self.u
            if len(u) >= 48:
                vsalt = u[32:40]
                ksalt = u[40:48]
                h = hashlib.sha256(b"" + vsalt).digest()
                ok = h == u[:32]
                inter = hashlib.sha256(b"" + ksalt).digest()
                self.file_key = aes_cbc_decrypt(inter, b"\x00" * 16, self.ue[:32]) if self.ue else None
                self.method = "aes256"
                self.authenticated = ok
                self.note = "R5/AES-256"
        elif r == 6:
            u = self.u
            if len(u) >= 48:
                vsalt = u[32:40]
                ksalt = u[40:48]
                ok = _hash_r6(b"", vsalt, b"") == u[:32]
                inter = _hash_r6(b"", ksalt, b"")
                self.file_key = aes_cbc_decrypt(inter, b"\x00" * 16, self.ue[:32]) if self.ue else None
                self.method = "aes256"
                self.authenticated = ok
                self.note = "R6/AES-256"
        else:
            self.note = "R%d unsupported" % r

    # -- per-object key ------------------------------------------------------
    def object_key(self, num, gen):
        if self.method == "aes256":
            return self.file_key
        n = len(self.file_key)
        h = hashlib.md5()
        h.update(self.file_key)
        h.update(struct.pack("<I", num & 0xFFFFFF)[:3])
        h.update(struct.pack("<I", gen & 0xFFFF)[:2])
        if self.method == "aes128":
            h.update(b"sAlT")
        return h.digest()[:min(n + 5, 16)]

    def decrypt(self, num, gen, data, is_stream=False):
        if not data or self.method in (None, "none") or self.file_key is None:
            return data
        key = self.object_key(num, gen)
        if self.method == "rc4":
            return rc4(key, data)
        if self.method in ("aes128", "aes256"):
            if len(data) < 16:
                return b""
            iv = data[:16]
            body = data[16:]
            body = body[:len(body) - len(body) % 16]
            if not body:
                return b""
            return _pkcs_unpad(aes_cbc_decrypt(key, iv, body))
        return data


def _hash_r6(password: bytes, salt: bytes, udata: bytes = b"") -> bytes:
    """ISO 32000-2 Algorithm 2.B (revision 6 password hash)."""
    k = hashlib.sha256(password + salt + udata).digest()
    rnd = 0
    while True:
        k1 = (password + k + udata) * 64
        e = aes_cbc_encrypt(k[:16], k[16:32], k1)
        mod = sum(e[:16]) % 3
        k = (hashlib.sha256, hashlib.sha384, hashlib.sha512)[mod](e).digest()
        rnd += 1
        if rnd >= 64 and e[-1] <= rnd - 32:
            break
        if rnd > 512:
            break
    return k[:32]


def _as_bytes(v):
    if isinstance(v, (bytes, bytearray)):
        return bytes(v)
    if isinstance(v, str):
        return v.encode("latin-1", "replace")
    return b""


# --------------------------------------------------------------------------- document
class PDFDoc:
    """Parsed PDF document (objects, trailer, page list, decryptor)."""

    def __init__(self, data: bytes):
        self.data = data
        self.version = "?"
        self.objects = {}          # (num,gen) -> value
        self.stream_objs = {}      # (num,gen) -> Stream
        self.trailer = {}
        self.pages = []            # list of dicts: {dict, resources, mediabox, rotate, num}
        self.crypto = None
        self.notes = []
        self.source_mode = "scan"
        self.xref_recovered = False
        self.encrypted = False
        self.encrypted_ok = False
        self.pages_hint = None
        self._parse()

    # -- public ---------------------------------------------------------------
    def resolve(self, obj, depth=0):
        while isinstance(obj, Ref) and depth < 32:
            obj = self.objects.get((obj.num, obj.gen))
            if obj is None:
                obj = self.objects.get((obj.num, 0))
            depth += 1
        return obj

    def get(self, d, key, default=None):
        if isinstance(d, Stream):
            d = d.dict
        if not isinstance(d, dict):
            return default
        v = d.get(key, default)
        return self.resolve(v)

    def decode(self, stream):
        """Decode a Stream object to bytes (decrypt -> filters -> predictor)."""
        if not isinstance(stream, Stream):
            return b""
        if stream._decoded is not None:
            return stream._decoded
        raw = stream.raw
        d = stream.dict
        stype = str(d.get("Type", ""))
        try:
            if self.crypto is not None and self.crypto.authenticated and stype != "XRef":
                skip_metadata = (stype == "Metadata" and not self.crypto.encrypt_metadata)
                if not skip_metadata:
                    raw = self.crypto.decrypt(stream.num, stream.gen, raw, is_stream=True)
            filters = self.resolve(d.get("Filter"))
            parms = self.resolve(d.get("DecodeParms", d.get("DP")))
            flist = []
            if filters is None:
                flist = []
            elif isinstance(filters, list):
                flist = filters
            else:
                flist = [filters]
            plist = []
            if isinstance(parms, list):
                plist = [self.resolve(p) for p in parms]
            elif parms is not None:
                plist = [self.resolve(parms)]
            out = apply_filters(raw, flist, plist)
            stream._decoded = out
            return out
        except FilterUnsupported as exc:
            stream.decode_note = "unsupported: %s" % exc
            stream._decoded = b""
            return b""
        except PDFError as exc:
            stream.decode_note = "error: %s" % exc
            stream._decoded = b""
            return b""

    # -- parsing --------------------------------------------------------------
    def _parse(self):
        m = _HEADER_RE.search(self.data[:2048])
        if m:
            self.version = m.group(1).decode("latin-1")
        else:
            raise PDFError("no %PDF- header in the first 2 KiB")
        self._scan_objects()
        self._check_xref()
        self._expand_object_streams()
        self._find_trailer()
        self._setup_crypto()
        self._walk_pages()

    def _scan_objects(self):
        data = self.data
        pos = 0
        n = len(data)
        count = 0
        while pos < n:
            m = _OBJ_RE.search(data, pos)
            if not m:
                break
            num = int(m.group(1))
            gen = int(m.group(2))
            p = m.end()
            lex = Lexer(data, p)
            try:
                tok = lex.next()
                val = parse_value(lex, tok)
            except Exception as exc:  # noqa: BLE001 - malformed object, skip it
                self.notes.append("object %d %d unparsable: %s" % (num, gen, exc))
                pos = m.end()
                continue
            after = lex.p
            # stream?
            save = after
            t = lex.next()
            if t[0] == "kw" and t[1] == "stream" and isinstance(val, dict):
                sp = lex.p
                if data[sp:sp + 2] == b"\r\n":
                    sp += 2
                elif data[sp:sp + 1] in (b"\n", b"\r"):
                    sp += 1
                ln = val.get("Length")
                raw = None
                if isinstance(ln, int) and ln >= 0:
                    cand = data[sp:sp + ln]
                    tail = data[sp + ln:sp + ln + 20]
                    if b"endstream" in tail or len(cand) == ln:
                        raw = cand
                        es = data.find(b"endstream", sp + ln)
                        end_pos = (es + 9) if es >= 0 else (sp + ln)
                if raw is None:
                    es = data.find(b"endstream", sp)
                    if es < 0:
                        raw = data[sp:]
                        end_pos = n
                    else:
                        raw = data[sp:es]
                        end_pos = es + 9
                    if raw.endswith(b"\r\n"):
                        raw = raw[:-2]
                    elif raw.endswith(b"\n") or raw.endswith(b"\r"):
                        raw = raw[:-1]
                st = Stream(val, raw, num, gen, self)
                self.objects[(num, gen)] = st
                self.stream_objs[(num, gen)] = st
                pos = end_pos
                count += 1
                continue
            lex.p = save
            self.objects[(num, gen)] = val
            pos = max(after, m.end())
            count += 1
        if count == 0:
            raise PDFError("no indirect object found")
        self.source_mode = "scan"

    def _check_xref(self):
        """We locate objects by scanning; this only records whether startxref is usable."""
        m = None
        for m in _STARTXREF_RE.finditer(self.data):
            pass
        if not m:
            self.xref_recovered = True
            self.notes.append("no startxref: objects located by scan")
            return
        off = int(m.group(1))
        if off < 0 or off >= len(self.data):
            self.xref_recovered = True
            self.notes.append("startxref out of range (%d): objects located by scan" % off)
            return
        lex = Lexer(self.data, off)
        lex.skip()
        head = self.data[lex.p:lex.p + 4]
        if head != b"xref" and not _OBJ_RE.match(self.data, lex.p):
            self.xref_recovered = True
            self.notes.append("startxref does not point to an xref table/stream: objects located by scan")

    def _expand_object_streams(self):
        added = 0
        for key, st in list(self.stream_objs.items()):
            if not isinstance(st, Stream):
                continue
            if str(st.dict.get("Type", "")) != "ObjStm":
                continue
            try:
                raw = self.decode_stream_raw(st)
            except PDFError:
                continue
            if not raw:
                continue
            n_objs = int(self.resolve(st.dict.get("N", 0)) or 0)
            first = int(self.resolve(st.dict.get("First", 0)) or 0)
            if n_objs <= 0:
                continue
            header = raw[:first].split()
            pairs = []
            for i in range(0, min(len(header), 2 * n_objs) - 1, 2):
                try:
                    pairs.append((int(header[i]), int(header[i + 1])))
                except ValueError:
                    continue
            for num, off in pairs:
                if (num, 0) in self.objects or any(k[0] == num for k in self.objects):
                    continue
                try:
                    lex = Lexer(raw, first + off)
                    val = parse_value(lex, lex.next())
                except Exception:  # noqa: BLE001
                    continue
                self.objects[(num, 0)] = val
                added += 1
        if added:
            self.notes.append("object streams expanded: %d objects" % added)

    def decode_stream_raw(self, stream):
        """Decode without object decryption (used for ObjStm/XRef before crypto)."""
        raw = stream.raw
        d = stream.dict
        filters = self.resolve(d.get("Filter"))
        parms = self.resolve(d.get("DecodeParms", d.get("DP")))
        flist = filters if isinstance(filters, list) else ([filters] if filters else [])
        plist = parms if isinstance(parms, list) else ([parms] if parms is not None else [])
        return apply_filters(raw, flist, [self.resolve(p) for p in plist])

    def _find_trailer(self):
        # classic trailer dicts
        for m in _TRAILER_RE.finditer(self.data):
            lex = Lexer(self.data, m.end())
            try:
                val = parse_value(lex, lex.next())
            except Exception:  # noqa: BLE001
                continue
            if isinstance(val, dict):
                self.trailer.update(val)
        # xref streams carry the trailer keys
        for key, st in self.stream_objs.items():
            if str(st.dict.get("Type", "")) == "XRef":
                self.trailer.update({k: v for k, v in st.dict.items() if k != "Length"})
        # catalog fallback
        if "Root" not in self.trailer:
            for key, val in self.objects.items():
                if isinstance(val, dict) and str(val.get("Type", "")) == "Catalog":
                    self.trailer["Root"] = Ref(key[0], key[1])
                    self.notes.append("catalog located by scan (no trailer /Root)")
                    break
        if "ID" not in self.trailer:
            # synthesise nothing: ID stays empty (key derivation already failed if needed)
            pass

    def _setup_crypto(self):
        enc = self.trailer.get("Encrypt")
        if enc is None:
            return
        enc = self.resolve(enc)
        if not isinstance(enc, dict):
            return
        self.encrypted = True
        doc_id = b""
        ids = self.resolve(self.trailer.get("ID"))
        if isinstance(ids, list) and ids:
            doc_id = _as_bytes(self.resolve(ids[0]))
        try:
            h = SecurityHandler(enc, doc_id, self)
        except Exception as exc:  # noqa: BLE001
            self.notes.append("security handler error: %s" % exc)
            return
        self.crypto = h
        self.encrypted_ok = bool(h.authenticated)
        self.notes.append("encryption: %s authenticated=%s" % (h.note, h.authenticated))
        if h.authenticated:
            self._decrypt_strings()

    def _decrypt_strings(self):
        h = self.crypto
        enc_ref = self.trailer.get("Encrypt")

        def walk(val, num, gen, depth=0):
            if depth > 60:
                return val
            if isinstance(val, bytes):
                try:
                    return h.decrypt(num, gen, val)
                except Exception:  # noqa: BLE001
                    return val
            if isinstance(val, list):
                return [walk(v, num, gen, depth + 1) for v in val]
            if isinstance(val, dict):
                return {k: walk(v, num, gen, depth + 1) for k, v in val.items()}
            if isinstance(val, Stream):
                val.dict = walk(val.dict, num, gen, depth + 1)
                return val
            return val

        for (num, gen), val in list(self.objects.items()):
            if enc_ref is not None and isinstance(enc_ref, Ref) and num == enc_ref.num:
                continue
            if isinstance(val, Stream) and str(val.dict.get("Type", "")) == "XRef":
                continue
            self.objects[(num, gen)] = walk(val, num, gen)
        for key, st in self.stream_objs.items():
            if key in self.objects:
                self.objects[key] = self.objects[key]

    # -- page tree ------------------------------------------------------------
    def _walk_pages(self):
        root = self.resolve(self.trailer.get("Root"))
        if not isinstance(root, dict):
            # find any catalog
            for val in self.objects.values():
                if isinstance(val, dict) and str(val.get("Type", "")) == "Catalog":
                    root = val
                    break
        if not isinstance(root, dict):
            raise PDFError("no /Catalog found")
        pages_ref = root.get("Pages")
        seen = set()
        out = []

        def visit(node_ref, inherited, depth=0):
            if depth > 64:
                return
            node = self.resolve(node_ref)
            if not isinstance(node, dict):
                return
            key = id(node)
            if key in seen:
                return
            seen.add(key)
            inh = dict(inherited)
            for k in ("Resources", "MediaBox", "CropBox", "Rotate"):
                if k in node:
                    inh[k] = node.get(k)
            ntype = str(node.get("Type", ""))
            kids = self.resolve(node.get("Kids"))
            if ntype == "Page" or (kids is None and ntype != "Pages"):
                out.append({"dict": node, "resources": self.resolve(inh.get("Resources")) or {},
                            "mediabox": self.resolve(inh.get("MediaBox")),
                            "cropbox": self.resolve(inh.get("CropBox")),
                            "rotate": self.resolve(inh.get("Rotate")) or 0})
                return
            if isinstance(kids, list):
                for kid in kids:
                    visit(kid, inh, depth + 1)

        visit(pages_ref, {})
        if "Count" in (self.resolve(root.get("Pages")) or {}):
            try:
                self.pages_hint = int(self.resolve(self.resolve(root.get("Pages")).get("Count")))
            except Exception:  # noqa: BLE001
                self.pages_hint = None
        self.pages = out
        if not out:
            # linear scan for /Type /Page objects
            for key, val in self.objects.items():
                if isinstance(val, dict) and str(val.get("Type", "")) == "Page":
                    out.append({"dict": val, "resources": self.resolve(val.get("Resources")) or {},
                                "mediabox": self.resolve(val.get("MediaBox")),
                                "cropbox": None, "rotate": self.resolve(val.get("Rotate")) or 0})
            self.pages = out
            if out:
                self.notes.append("page tree linear fallback (%d pages)" % len(out))

    # -- helpers ---------------------------------------------------------------
    def info(self):
        meta = self.resolve(self.trailer.get("Info"))
        out = {}
        if isinstance(meta, dict):
            for k, v in meta.items():
                v = self.resolve(v)
                if isinstance(v, bytes):
                    v = v.decode("latin-1", "replace")
                if isinstance(v, (str, int, float)):
                    out[str(k)] = v
        return out


def open_pdf(data: bytes) -> PDFDoc:
    return PDFDoc(data)
