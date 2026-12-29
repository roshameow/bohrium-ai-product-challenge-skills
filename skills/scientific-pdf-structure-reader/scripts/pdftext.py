#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pdftext.py -- fonts, CMaps and the content-stream interpreter (pure stdlib).

Produces, per page:
  * glyphs   -- one record per shown character: text, device bbox (top-left origin,
                y grows downward), baseline, effective font size, font name;
  * images   -- bbox + pixel size for every image XObject placement (figure regions);
  * paths    -- bbox of every stroked/filled vector path (candidate figure regions).

Honest limits (recorded, never guessed):
  * no OCR: pages without a text layer yield zero glyphs (caller records an abstention);
  * fonts without ToUnicode / a known encoding yield U+FFFD and are counted as unmapped;
  * /ActualText, tagged-PDF MCIDs and XFA are not interpreted;
  * glyph bboxes use the font's /Widths (or /W, /DW) when present, otherwise an
    estimate (flagged `width_estimated=True`).
"""
from __future__ import annotations

import re
import unicodedata

try:
    from . import pdfcore
except ImportError:  # direct script import
    import pdfcore

Name = pdfcore.Name
Ref = pdfcore.Ref
Stream = pdfcore.Stream
PDFError = pdfcore.PDFError

# PDF whitespace bytes (ISO 32000-1 §7.2.2): used when scanning inline-image data.
WS = b" \t\r\n\x0c\x00"

UNMAPPED = "\ufffd"

# --------------------------------------------------------------------------- encodings
# WinAnsi = cp1252 with a handful of undefined slots; Python's cp1252 is a good match.
_WINANSI = []
for _c in range(256):
    try:
        _WINANSI.append(bytes([_c]).decode("cp1252"))
    except UnicodeDecodeError:
        _WINANSI.append(chr(_c))
_MACROMAN = [bytes([c]).decode("mac_roman") for c in range(256)]

# StandardEncoding: ASCII printable + a few high slots (quoteright, quoteleft, ...).
_STANDARD = list(_WINANSI)
_STANDARD[0x27] = "\u2019"
_STANDARD[0x60] = "\u2018"
for _c in range(0x80, 0xA0):
    _STANDARD[_c] = chr(_c)
_STANDARD[0xA1] = "\u00A1"
_STANDARD[0xA2] = "\u00A2"
_STANDARD[0xA3] = "\u00A3"
_STANDARD[0xA4] = "\u2044"
_STANDARD[0xA5] = "\u00A5"
_STANDARD[0xA6] = "\u0192"
_STANDARD[0xA7] = "\u00A7"
_STANDARD[0xA8] = "\u00A4"
_STANDARD[0xA9] = "'"
_STANDARD[0xAA] = "\u201C"
_STANDARD[0xAB] = "\u00AB"
_STANDARD[0xAC] = "\u2039"
_STANDARD[0xAD] = "\u203A"
_STANDARD[0xAE] = "\uFB01"
_STANDARD[0xAF] = "\uFB02"
_STANDARD[0xB1] = "\u2013"
_STANDARD[0xB2] = "\u2020"
_STANDARD[0xB3] = "\u2021"
_STANDARD[0xB4] = "\u00B7"
_STANDARD[0xB6] = "\u00B6"
_STANDARD[0xB7] = "\u2022"
_STANDARD[0xB8] = "\u201A"
_STANDARD[0xB9] = "\u201E"
_STANDARD[0xBA] = "\u201D"
_STANDARD[0xBB] = "\u00BB"
_STANDARD[0xBC] = "\u2026"
_STANDARD[0xBD] = "\u2030"
_STANDARD[0xBF] = "\u00BF"
_STANDARD[0xC1] = "`"
_STANDARD[0xC2] = "\u00B4"
_STANDARD[0xC3] = "\u02C6"
_STANDARD[0xC4] = "\u02DC"
_STANDARD[0xC5] = "\u00AF"
_STANDARD[0xC6] = "\u02D8"
_STANDARD[0xC7] = "\u02D9"
_STANDARD[0xC8] = "\u00A8"
_STANDARD[0xCA] = "\u02DA"
_STANDARD[0xCB] = "\u00B8"
_STANDARD[0xCD] = "\u02DD"
_STANDARD[0xCE] = "\u02DB"
_STANDARD[0xCF] = "\u02C7"
_STANDARD[0xD0] = "\u2014"
_STANDARD[0xE1] = "\u00C6"
_STANDARD[0xE3] = "\u00AA"
_STANDARD[0xE8] = "\u0141"
_STANDARD[0xE9] = "\u00D8"
_STANDARD[0xEA] = "\u0152"
_STANDARD[0xEB] = "\u00BA"
_STANDARD[0xF1] = "\u00E6"
_STANDARD[0xF5] = "\u0131"
_STANDARD[0xF8] = "\u0142"
_STANDARD[0xF9] = "\u00F8"
_STANDARD[0xFA] = "\u0153"
_STANDARD[0xFB] = "\u00DF"

# Adobe Symbol encoding (Greek + math), the slots that matter for scientific formulas.
_SYMBOL = {
    0x20: " ", 0x21: "!", 0x22: "\u2200", 0x23: "#", 0x24: "\u2203", 0x25: "%", 0x26: "&",
    0x27: "\u220B", 0x28: "(", 0x29: ")", 0x2A: "\u2217", 0x2B: "+", 0x2C: ",", 0x2D: "\u2212",
    0x2E: ".", 0x2F: "/", 0x3A: ":", 0x3B: ";", 0x3C: "<", 0x3D: "=", 0x3E: ">", 0x3F: "?",
    0x40: "\u2245", 0x41: "\u0391", 0x42: "\u0392", 0x43: "\u03A7", 0x44: "\u0394", 0x45: "\u0395",
    0x46: "\u03A6", 0x47: "\u0393", 0x48: "\u0397", 0x49: "\u0399", 0x4A: "\u03D1", 0x4B: "\u039A",
    0x4C: "\u039B", 0x4D: "\u039C", 0x4E: "\u039D", 0x4F: "\u039F", 0x50: "\u03A0", 0x51: "\u0398",
    0x52: "\u03A1", 0x53: "\u03A3", 0x54: "\u03A4", 0x55: "\u03A5", 0x56: "\u03C2", 0x57: "\u03A9",
    0x58: "\u039E", 0x59: "\u03A8", 0x5A: "\u0396", 0x5B: "[", 0x5C: "\u2234", 0x5D: "]", 0x5E: "\u22A5",
    0x5F: "_", 0x60: "\u203E", 0x61: "\u03B1", 0x62: "\u03B2", 0x63: "\u03C7", 0x64: "\u03B4",
    0x65: "\u03B5", 0x66: "\u03C6", 0x67: "\u03B3", 0x68: "\u03B7", 0x69: "\u03B9", 0x6A: "\u03D5",
    0x6B: "\u03BA", 0x6C: "\u03BB", 0x6D: "\u03BC", 0x6E: "\u03BD", 0x6F: "\u03BF", 0x70: "\u03C0",
    0x71: "\u03B8", 0x72: "\u03C1", 0x73: "\u03C3", 0x74: "\u03C4", 0x75: "\u03C5", 0x76: "\u03D6",
    0x77: "\u03C9", 0x78: "\u03BE", 0x79: "\u03C8", 0x7A: "\u03B6", 0x7B: "{", 0x7C: "|", 0x7D: "}",
    0x7E: "\u223C", 0xA0: "\u20AC", 0xA1: "\u03D2", 0xA2: "\u2032", 0xA3: "\u2264", 0xA4: "\u2044",
    0xA5: "\u221E", 0xA6: "\u0192", 0xA7: "\u2663", 0xA8: "\u2666", 0xA9: "\u2665", 0xAA: "\u2660",
    0xAB: "\u2194", 0xAC: "\u2190", 0xAD: "\u2191", 0xAE: "\u2192", 0xAF: "\u2193", 0xB0: "\u00B0",
    0xB1: "\u00B1", 0xB2: "\u2033", 0xB3: "\u2265", 0xB4: "\u00D7", 0xB5: "\u221D", 0xB6: "\u2202",
    0xB7: "\u2022", 0xB8: "\u00F7", 0xB9: "\u2260", 0xBA: "\u2261", 0xBB: "\u2248", 0xBC: "\u2026",
    0xC0: "\u2135", 0xC4: "\u2044", 0xC6: "\u2297", 0xC7: "\u2295", 0xC8: "\u2205", 0xC9: "\u2229",
    0xCA: "\u222A", 0xCB: "\u2283", 0xCC: "\u2287", 0xCD: "\u2284", 0xCE: "\u2282", 0xCF: "\u2286",
    0xD0: "\u2208", 0xD1: "\u2209", 0xD2: "\u2220", 0xD3: "\u2207", 0xD5: "\u00A9", 0xD6: "\u2122",
    0xD7: "\u220F", 0xD8: "\u221A", 0xD9: "\u22C5", 0xDA: "\u00AC", 0xDB: "\u2227", 0xDC: "\u2228",
    0xDD: "\u21D4", 0xDE: "\u21D0", 0xDF: "\u21D1", 0xE0: "\u21D2", 0xE1: "\u21D3", 0xE2: "\u25CA",
    0xE3: "\u2329", 0xE5: "\u00A9", 0xE6: "\u2122", 0xE7: "\u2211", 0xF6: "\u222B",
}

# Glyph names (subset of the Adobe Glyph List that matters for scientific PDFs).
_GLYPHS = {
    "space": " ", "exclam": "!", "quotedbl": '"', "numbersign": "#", "dollar": "$", "percent": "%",
    "ampersand": "&", "quotesingle": "'", "parenleft": "(", "parenright": ")", "asterisk": "*",
    "plus": "+", "comma": ",", "hyphen": "-", "period": ".", "slash": "/", "zero": "0", "one": "1",
    "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
    "nine": "9", "colon": ":", "semicolon": ";", "less": "<", "equal": "=", "greater": ">",
    "question": "?", "at": "@", "bracketleft": "[", "backslash": "\\", "bracketright": "]",
    "asciicircum": "^", "underscore": "_", "grave": "`", "braceleft": "{", "bar": "|",
    "braceright": "}", "asciitilde": "~", "quoteright": "\u2019", "quoteleft": "\u2018",
    "quotedblleft": "\u201C", "quotedblright": "\u201D", "quotedblbase": "\u201E",
    "quotesinglbase": "\u201A", "endash": "\u2013", "emdash": "\u2014", "bullet": "\u2022",
    "ellipsis": "\u2026", "dagger": "\u2020", "daggerdbl": "\u2021", "perthousand": "\u2030",
    "guilsinglleft": "\u2039", "guilsinglright": "\u203A", "guillemotleft": "\u00AB",
    "guillemotright": "\u00BB", "minus": "\u2212", "multiply": "\u00D7", "divide": "\u00F7",
    "plusminus": "\u00B1", "degree": "\u00B0", "periodcentered": "\u00B7", "section": "\u00A7",
    "paragraph": "\u00B6", "copyright": "\u00A9", "registered": "\u00AE", "trademark": "\u2122",
    "Euro": "\u20AC", "nbspace": "\u00A0", "sfthyphen": "\u00AD", "dotlessi": "\u0131",
    "fi": "\uFB01", "fl": "\uFB02", "ff": "\uFB00", "ffi": "\uFB03", "ffl": "\uFB04",
    "alpha": "\u03B1", "beta": "\u03B2", "gamma": "\u03B3", "delta": "\u03B4", "epsilon": "\u03B5",
    "zeta": "\u03B6", "eta": "\u03B7", "theta": "\u03B8", "iota": "\u03B9", "kappa": "\u03BA",
    "lambda": "\u03BB", "mu": "\u03BC", "nu": "\u03BD", "xi": "\u03BE", "omicron": "\u03BF",
    "pi": "\u03C0", "rho": "\u03C1", "sigma": "\u03C3", "tau": "\u03C4", "upsilon": "\u03C5",
    "phi": "\u03C6", "chi": "\u03C7", "psi": "\u03C8", "omega": "\u03C9",
    "Alpha": "\u0391", "Beta": "\u0392", "Gamma": "\u0393", "Delta": "\u0394", "Epsilon": "\u0395",
    "Zeta": "\u0396", "Eta": "\u0397", "Theta": "\u0398", "Iota": "\u0399", "Kappa": "\u039A",
    "Lambda": "\u039B", "Mu": "\u039C", "Nu": "\u039D", "Xi": "\u039E", "Omicron": "\u039F",
    "Pi": "\u03A0", "Rho": "\u03A1", "Sigma": "\u03A3", "Tau": "\u03A4", "Upsilon": "\u03A5",
    "Phi": "\u03A6", "Chi": "\u03A7", "Psi": "\u03A8", "Omega": "\u03A9", "mu1": "\u00B5",
    "sigma1": "\u03C2", "phi1": "\u03D5", "theta1": "\u03D1", "omega1": "\u03D6",
    "infinity": "\u221E", "summation": "\u2211", "integral": "\u222B", "product": "\u220F",
    "radical": "\u221A", "partialdiff": "\u2202", "gradient": "\u2207", "approxequal": "\u2248",
    "notequal": "\u2260", "lessequal": "\u2264", "greaterequal": "\u2265", "arrowright": "\u2192",
    "arrowleft": "\u2190", "arrowboth": "\u2194", "arrowup": "\u2191", "arrowdown": "\u2193",
    "element": "\u2208", "propersubset": "\u2282", "propersuperset": "\u2283", "intersection": "\u2229",
    "union": "\u222A", "dotmath": "\u22C5", "similar": "\u223C", "proportional": "\u221D",
    "angle": "\u2220", "perpendicular": "\u22A5", "therefore": "\u2234", "logicaland": "\u2227",
    "logicalor": "\u2228", "logicalnot": "\u00AC", "emptyset": "\u2205", "prime": "\u2032",
    "second": "\u2033", "fraction": "\u2044", "caron": "\u02C7", "breve": "\u02D8",
    "dotaccent": "\u02D9", "ring": "\u02DA", "ogonek": "\u02DB", "tilde": "\u02DC",
    "hungarumlaut": "\u02DD", "circumflex": "\u02C6", "macron": "\u00AF", "acute": "\u00B4",
    "dieresis": "\u00A8", "cedilla": "\u00B8", "germandbls": "\u00DF", "ae": "\u00E6",
    "AE": "\u00C6", "oe": "\u0153", "OE": "\u0152", "oslash": "\u00F8", "Oslash": "\u00D8",
    "aring": "\u00E5", "Aring": "\u00C5", "lslash": "\u0142", "Lslash": "\u0141",
    "Eth": "\u00D0", "eth": "\u00F0", "Thorn": "\u00DE", "thorn": "\u00FE",
}
_ACCENTS = {
    "acute": "ACUTE", "grave": "GRAVE", "dieresis": "DIAERESIS", "tilde": "TILDE",
    "cedilla": "CEDILLA", "circumflex": "CIRCUMFLEX", "ring": "RING ABOVE", "caron": "CARON",
    "macron": "MACRON", "breve": "BREVE", "ogonek": "OGONEK", "dotaccent": "DOT ABOVE",
    "hungarumlaut": "DOUBLE ACUTE",
}


def glyph_name_to_unicode(name: str) -> str:
    if not name:
        return UNMAPPED
    if name in _GLYPHS:
        return _GLYPHS[name]
    base = name.split(".")[0]
    if base in _GLYPHS:
        return _GLYPHS[base]
    m = re.match(r"^([A-Za-z])(acute|grave|dieresis|tilde|cedilla|circumflex|ring|caron|macron|breve|ogonek|dotaccent|hungarumlaut)$", base)
    if m:
        letter, acc = m.groups()
        case = "CAPITAL" if letter.isupper() else "SMALL"
        try:
            return unicodedata.lookup("LATIN %s LETTER %s WITH %s" % (case, letter.upper(), _ACCENTS[acc]))
        except KeyError:
            pass
    if len(base) == 1:
        return base
    m = re.match(r"^uni([0-9A-Fa-f]{4})$", base)
    if m:
        try:
            return chr(int(m.group(1), 16))
        except ValueError:
            pass
    m = re.match(r"^u([0-9A-Fa-f]{4,6})$", base)
    if m:
        try:
            return chr(int(m.group(1), 16))
        except ValueError:
            pass
    return UNMAPPED


# --------------------------------------------------------------------------- matrices
IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mat_mul(a, b):
    """Compose: result(p) = a(b(p)).  Matrices are (a,b,c,d,e,f) for
    x' = a*x + c*y + e ;  y' = b*x + d*y + f."""
    a0, a1, a2, a3, a4, a5 = a
    b0, b1, b2, b3, b4, b5 = b
    return (
        a0 * b0 + a2 * b1,
        a1 * b0 + a3 * b1,
        a0 * b2 + a2 * b3,
        a1 * b2 + a3 * b3,
        a0 * b4 + a2 * b5 + a4,
        a1 * b4 + a3 * b5 + a5,
    )


def mat_apply(m, x, y):
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


def mat_scale(m):
    det = abs(m[0] * m[3] - m[1] * m[2])
    return det ** 0.5


# --------------------------------------------------------------------------- CMap parsing
_HEX = re.compile(rb"<([0-9A-Fa-f\s]*)>")


def _hex_to_int(b: bytes) -> int:
    return int(b.decode("latin-1").strip() or "0", 16)


def _hex_to_unicode(b: bytes) -> str:
    raw = bytes.fromhex(b.decode("latin-1").strip() or "")
    if not raw:
        return ""
    if len(raw) % 2:
        raw = b"\x00" + raw
    try:
        return raw.decode("utf-16-be")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def parse_tounicode(data: bytes) -> dict:
    """Parse a ToUnicode CMap stream -> {code:int -> str}."""
    out = {}
    if not data:
        return out
    # bfchar
    for block in re.findall(rb"beginbfchar(.*?)endbfchar", data, flags=re.S):
        toks = _HEX.findall(block)
        for i in range(0, len(toks) - 1, 2):
            try:
                code = _hex_to_int(toks[i])
                out[code] = _hex_to_unicode(toks[i + 1])
            except ValueError:
                continue
    # bfrange
    for block in re.findall(rb"beginbfrange(.*?)endbfrange", data, flags=re.S):
        # split entries by scanning tokens, arrays keep their own group
        i = 0
        text = block
        toks = []
        for m in re.finditer(rb"<([0-9A-Fa-f\s]*)>|\[|\]", text):
            toks.append(m.group(0))
        while i < len(toks) - 2:
            if toks[i].startswith(b"<") and toks[i + 1].startswith(b"<"):
                try:
                    lo = _hex_to_int(toks[i][1:-1])
                    hi = _hex_to_int(toks[i + 1][1:-1])
                except ValueError:
                    i += 1
                    continue
                if toks[i + 2] == b"[":
                    j = i + 3
                    code = lo
                    while j < len(toks) and toks[j] != b"]":
                        if toks[j].startswith(b"<") and code <= hi:
                            out[code] = _hex_to_unicode(toks[j][1:-1])
                            code += 1
                        j += 1
                    i = j + 1
                else:
                    try:
                        start = _hex_to_unicode(toks[i + 2][1:-1])
                    except Exception:  # noqa: BLE001
                        i += 3
                        continue
                    if start:
                        for off in range(0, min(hi - lo + 1, 65536)):
                            base = start
                            if len(base) == 1:
                                ch = ord(base) + off
                                out[lo + off] = chr(ch) if ch <= 0x10FFFF else base
                            else:
                                out[lo + off] = base
                    i += 3
            else:
                i += 1
    return out


def _parse_encoding_differences(arr) -> dict:
    """[/Differences ...] -> {code: unicode}."""
    out = {}
    code = 0
    if not isinstance(arr, list):
        return out
    for item in arr:
        if isinstance(item, int):
            code = item
        elif isinstance(item, str):
            out[code] = glyph_name_to_unicode(str(item))
            code += 1
    return out


# --------------------------------------------------------------------------- fonts
class FontDecoder:
    """Decode show-string bytes of ONE font into (text, width_em) pairs."""

    def __init__(self, doc, font, name):
        self.doc = doc
        self.name = name
        self.font = font if isinstance(font, dict) else {}
        f = self.font
        self.subtype = str(f.get("Subtype", "")) or "Type1"
        self.base_font = str(f.get("BaseFont", "")) or name
        self.is_type0 = self.subtype == "Type0"
        self.code_len = 2 if self.is_type0 else 1
        self.tounicode = {}
        self.widths = {}
        self.default_width = 1000.0 if self.is_type0 else 556.0
        self.encoding_table = list(_WINANSI)
        self.encoding_name = "WinAnsiEncoding"
        self.width_estimated = False
        self.undecodable = False
        self._load()

    def _load(self):
        doc, f = self.doc, self.font
        tu = doc.get(f, "ToUnicode")
        if isinstance(tu, Stream):
            try:
                self.tounicode = parse_tounicode(doc.decode(tu))
            except Exception:  # noqa: BLE001
                self.tounicode = {}
        if self.is_type0:
            self._load_type0()
        else:
            self._load_simple()

    # -- simple fonts ----------------------------------------------------------
    def _load_simple(self):
        doc, f = self.doc, self.font
        enc = doc.get(f, "Encoding")
        base = None
        diffs = {}
        if isinstance(enc, str):
            base = str(enc)
        elif isinstance(enc, dict):
            base = str(doc.get(enc, "BaseEncoding") or "")
            diffs = _parse_encoding_differences(doc.resolve(enc.get("Differences")))
        if "Symbol" in self.base_font:
            self.encoding_name = "Symbol"
            self.encoding_table = [chr(c) for c in range(256)]
            for k, v in _SYMBOL.items():
                self.encoding_table[k] = v
        elif base == "MacRomanEncoding":
            self.encoding_name = "MacRomanEncoding"
            self.encoding_table = list(_MACROMAN)
        elif base == "StandardEncoding":
            self.encoding_name = "StandardEncoding"
            self.encoding_table = list(_STANDARD)
        else:
            self.encoding_name = base or "WinAnsiEncoding"
            self.encoding_table = list(_WINANSI)
        self.differences = diffs
        first = doc.get(f, "FirstChar")
        widths = doc.get(f, "Widths")
        if isinstance(widths, list) and isinstance(first, int):
            for i, w in enumerate(widths):
                if isinstance(w, (int, float)):
                    self.widths[first + i] = float(w)
        fd = doc.get(f, "FontDescriptor")
        if isinstance(fd, dict):
            mw = doc.get(fd, "MissingWidth")
            if isinstance(mw, (int, float)) and mw > 0:
                self.default_width = float(mw)
            elif isinstance(doc.get(fd, "AvgWidth"), (int, float)):
                self.default_width = float(doc.get(fd, "AvgWidth"))
        if not self.widths:
            self.width_estimated = True
        if not self.tounicode and not self.differences and self.encoding_name == "WinAnsiEncoding":
            # WinAnsi is a complete map: nothing undecodable here
            pass

    # -- Type0 / CID fonts -----------------------------------------------------
    def _load_type0(self):
        doc, f = self.doc, self.font
        enc = doc.get(f, "Encoding")
        self.cmap_name = str(enc) if isinstance(enc, str) else "embedded-CMap"
        self.ucs2 = isinstance(enc, str) and ("UCS2" in self.cmap_name or "UTF16" in self.cmap_name)
        self.identity = (not isinstance(enc, str)) or self.cmap_name.startswith("Identity")
        if isinstance(enc, Stream):
            try:
                self.cmap_stream = doc.decode(enc)
            except Exception:  # noqa: BLE001
                self.cmap_stream = b""
        desc = doc.get(f, "DescendantFonts")
        cid = None
        if isinstance(desc, list) and desc:
            cid = doc.resolve(desc[0])
        elif isinstance(desc, dict):
            cid = desc
        self.cid = cid if isinstance(cid, dict) else {}
        dw = doc.get(self.cid, "DW")
        self.default_width = float(dw) if isinstance(dw, (int, float)) and dw > 0 else 1000.0
        warr = doc.get(self.cid, "W")
        if isinstance(warr, list):
            i = 0
            while i < len(warr):
                c = warr[i]
                if not isinstance(c, (int, float)):
                    i += 1
                    continue
                nxt = warr[i + 1] if i + 1 < len(warr) else None
                if isinstance(nxt, list):
                    for k, w in enumerate(nxt):
                        if isinstance(w, (int, float)):
                            self.widths[int(c) + k] = float(w)
                    i += 2
                elif isinstance(nxt, (int, float)) and i + 2 < len(warr) and isinstance(warr[i + 2], (int, float)):
                    lo, hi, w = int(c), int(nxt), float(warr[i + 2])
                    for cc in range(lo, min(hi, lo + 65535) + 1):
                        self.widths[cc] = w
                    i += 3
                else:
                    i += 1
        else:
            self.width_estimated = True
        if not self.tounicode:
            self.undecodable = True

    # -- decode a show-string ---------------------------------------------------
    def decode(self, data: bytes):
        """-> list of (code:int, text:str, width_em:float, is_space:bool)"""
        out = []
        step = 2 if self.is_type0 else 1
        n = len(data)
        for i in range(0, n - step + 1, step):
            if step == 2:
                code = (data[i] << 8) | data[i + 1]
            else:
                code = data[i]
            text = None
            if self.tounicode:
                text = self.tounicode.get(code)
            if text is None and self.is_type0:
                if self.ucs2:
                    text = chr(code)
                else:
                    text = None
            if text is None and not self.is_type0:
                if code in self.differences:
                    text = self.differences[code]
                elif 0 <= code < len(self.encoding_table):
                    text = self.encoding_table[code]
            if text is None:
                text = UNMAPPED
            w = self.widths.get(code, self.default_width)
            out.append((code, text, w / 1000.0, code == 32 and not self.is_type0))
        return out


# --------------------------------------------------------------------------- glyph record
class Glyph(object):
    __slots__ = ("t", "x0", "y0", "x1", "y1", "base", "size", "font", "page", "seq")

    def __init__(self, t, x0, y0, x1, y1, base, size, font, page=0, seq=0):
        self.t = t
        self.x0 = x0
        self.y0 = y0
        self.x1 = x1
        self.y1 = y1
        self.base = base
        self.size = size
        self.font = font
        self.page = page
        self.seq = seq


# --------------------------------------------------------------------------- interpreter
class PageInterpreter(object):
    """Interpret one page's content stream(s) into glyphs / images / paths."""

    MAX_FORM_DEPTH = 8
    MAX_GLYPHS = 60000
    MAX_OPS = 4000000

    def __init__(self, doc, page, page_no, limits=None):
        self.doc = doc
        self.page = page
        self.page_no = page_no
        self.limits = limits or {}
        self.glyphs = []
        self.images = []
        self.paths = []
        self.unmapped = 0
        self.glyph_overflow = False
        self.fonts_used = {}
        self.undecodable_fonts = []
        self.notes = []
        self._font_cache = {}
        self._xobj_stack = []
        self._ops = 0
        self.widths_estimated = False
        self.h_adv = 0
        self.v_adv = 0
        self._glyph_cap = int(self.limits.get("max_glyphs_per_page", self.MAX_GLYPHS))

    # -- entry ---------------------------------------------------------------
    def run(self):
        box = self.page.get("cropbox") or self.page.get("mediabox") or [0, 0, 612, 792]
        try:
            x0, y0, x1, y1 = [float(v) for v in box[:4]]
        except Exception:  # noqa: BLE001
            x0, y0, x1, y1 = 0.0, 0.0, 612.0, 792.0
        self.box = [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
        self.rotate = int(self.page.get("rotate") or 0) % 360
        w = self.box[2] - self.box[0]
        h = self.box[3] - self.box[1]
        if self.rotate in (90, 270):
            self.width, self.height = h, w
        else:
            self.width, self.height = w, h
        res = self.page.get("resources") or {}
        contents = self.doc.resolve(self.page["dict"].get("Contents"))
        streams = []
        if isinstance(contents, Stream):
            streams = [contents]
        elif isinstance(contents, list):
            for c in contents:
                c = self.doc.resolve(c)
                if isinstance(c, Stream):
                    streams.append(c)
        state = {
            "ctm": IDENT, "font": None, "font_size": 0.0, "char_space": 0.0,
            "word_space": 0.0, "h_scale": 1.0, "leading": 0.0, "rise": 0.0,
        }
        for st in streams:
            data = self.doc.decode(st)
            if data:
                self._interpret(data, res, state, depth=0)
        return self

    # -- coordinates -----------------------------------------------------------
    def _to_device(self, x, y):
        """PDF user space (y up) -> top-left device space (y down), rotation applied."""
        bx0, by0, bx1, by1 = self.box
        w = bx1 - bx0
        h = by1 - by0
        X = x - bx0
        Y = (by1 - y)  # y down, relative to the box top
        r = self.rotate
        if r == 90:
            X, Y = h - Y, X
        elif r == 180:
            X, Y = w - X, h - Y
        elif r == 270:
            X, Y = Y, w - X
        return (X, Y)

    def _glyph_box(self, trm, w_em):
        # glyph box in TEXT space: x in [0, w_em], y in [-0.20, 0.78] em.  Trm already
        # carries the font size (Tr = [Tfs*Th 0 0 Tfs 0 rise]), so nothing is scaled here.
        pts = [(0.0, -0.20), (w_em, -0.20), (0.0, 0.78), (w_em, 0.78)]
        xs = []
        ys = []
        for (px, py) in pts:
            dx, dy = mat_apply(trm, px, py)
            X, Y = self._to_device(dx, dy)
            xs.append(X)
            ys.append(Y)
        return min(xs), min(ys), max(xs), max(ys)

    # -- content stream --------------------------------------------------------
    def _interpret(self, data, resources, state, depth):
        if depth > self.MAX_FORM_DEPTH:
            self.notes.append("form xobject depth limit reached")
            return
        doc = self.doc
        lex = pdfcore.Lexer(data)
        operands = []
        fonts = doc.get(resources, "Font") if isinstance(resources, dict) else None
        xobjects = doc.get(resources, "XObject") if isinstance(resources, dict) else None
        tm = IDENT
        tlm = IDENT
        stack = []
        cur_path = None  # [xmin, ymin, xmax, ymax] in user space
        while True:
            self._ops += 1
            if self._ops > self.MAX_OPS:
                self.notes.append("operator budget exceeded; page truncated")
                break
            tok = lex.next()
            if tok[0] == "eof":
                break
            if tok[0] == "kw":
                op = tok[1]
                if op == "BI":
                    self._skip_inline_image(lex)
                    operands = []
                    continue
                try:
                    tm, tlm, cur_path = self._apply_op(
                        op, operands, state, stack, tm, tlm, cur_path,
                        fonts, xobjects, resources, depth)
                except PDFError as exc:
                    self.notes.append("op %s failed: %s" % (op, exc))
                except (IndexError, TypeError, ValueError, ZeroDivisionError) as exc:
                    self.notes.append("op %s malformed: %s" % (op, exc))
                operands = []
                continue
            try:
                operands.append(pdfcore.parse_value(lex, tok))
            except PDFError:
                operands = []

    def _num(self, operands, i, default=0.0):
        try:
            v = operands[i]
            if isinstance(v, bool):
                return float(v)
            return float(v)
        except (IndexError, TypeError, ValueError):
            return default

    def _apply_op(self, op, a, state, stack, tm, tlm, cur_path, fonts, xobjects, resources, depth):
        doc = self.doc
        if op == "q":
            stack.append(dict(state))
        elif op == "Q":
            if stack:
                state.clear()
                state.update(stack.pop())
        elif op == "cm":
            if len(a) >= 6 and all(isinstance(v, (int, float)) for v in a[:6]):
                m = tuple(float(v) for v in a[:6])
                state["ctm"] = mat_mul(state["ctm"], m)
        elif op == "BT":
            tm = IDENT
            tlm = IDENT
        elif op == "ET":
            pass
        elif op == "Tf":
            if len(a) >= 2:
                state["font"] = str(a[0])
                state["font_size"] = self._num(a, 1, 0.0)
        elif op == "Tc":
            state["char_space"] = self._num(a, 0)
        elif op == "Tw":
            state["word_space"] = self._num(a, 0)
        elif op == "Tz":
            state["h_scale"] = self._num(a, 0, 100.0) / 100.0
        elif op == "TL":
            state["leading"] = self._num(a, 0)
        elif op == "Ts":
            state["rise"] = self._num(a, 0)
        elif op == "Td":
            tlm = mat_mul(tlm, (1.0, 0.0, 0.0, 1.0, self._num(a, 0), self._num(a, 1)))
            tm = tlm
        elif op == "TD":
            ty = self._num(a, 1)
            state["leading"] = -ty
            tlm = mat_mul(tlm, (1.0, 0.0, 0.0, 1.0, self._num(a, 0), ty))
            tm = tlm
        elif op == "Tm":
            if len(a) >= 6 and all(isinstance(v, (int, float)) for v in a[:6]):
                tm = tlm = tuple(float(v) for v in a[:6])
        elif op == "T*":
            tlm = mat_mul(tlm, (1.0, 0.0, 0.0, 1.0, 0.0, -state["leading"]))
            tm = tlm
        elif op in ("Tj", "'", '"'):
            if op == "'":
                tlm = mat_mul(tlm, (1.0, 0.0, 0.0, 1.0, 0.0, -state["leading"]))
                tm = tlm
            elif op == '"':
                if len(a) >= 3:
                    state["word_space"] = self._num(a, 0)
                    state["char_space"] = self._num(a, 1)
                tlm = mat_mul(tlm, (1.0, 0.0, 0.0, 1.0, 0.0, -state["leading"]))
                tm = tlm
            s = a[-1] if a else None
            if isinstance(s, (bytes, bytearray)):
                tm = self._show(bytes(s), state, tm, fonts)
        elif op == "TJ":
            if a and isinstance(a[0], list):
                for item in a[0]:
                    if isinstance(item, (bytes, bytearray)):
                        tm = self._show(bytes(item), state, tm, fonts)
                    elif isinstance(item, (int, float)):
                        tx = -float(item) / 1000.0 * state["font_size"] * state["h_scale"]
                        tm = mat_mul(tm, (1.0, 0.0, 0.0, 1.0, tx, 0.0))
        elif op == "Do":
            if a and isinstance(xobjects, dict):
                self._do_xobject(str(a[0]), xobjects, state, tm, tlm, depth, resources)
        elif op == "BI":
            self._skip_inline_image(state)
        elif op in ("m", "l"):
            if len(a) >= 2:
                x, y = self._num(a, 0), self._num(a, 1)
                px, py = self._xform(state["ctm"], x, y)
                cur_path = _extend(cur_path, px, py)
        elif op == "c":
            if len(a) >= 6:
                for i in (0, 2, 4):
                    px, py = self._xform(state["ctm"], self._num(a, i), self._num(a, i + 1))
                    cur_path = _extend(cur_path, px, py)
        elif op in ("v", "y"):
            if len(a) >= 4:
                for i in (0, 2):
                    px, py = self._xform(state["ctm"], self._num(a, i), self._num(a, i + 1))
                    cur_path = _extend(cur_path, px, py)
        elif op == "re":
            if len(a) >= 4:
                x, y, w, h = (self._num(a, 0), self._num(a, 1), self._num(a, 2), self._num(a, 3))
                for (px, py) in ((x, y), (x + w, y), (x, y + h), (x + w, y + h)):
                    dx, dy = self._xform(state["ctm"], px, py)
                    cur_path = _extend(cur_path, dx, dy)
        elif op == "h":
            pass
        elif op in ("S", "s", "f", "F", "f*", "B", "B*", "b", "b*"):
            if cur_path is not None:
                self._record_path(cur_path)
            cur_path = None
        elif op == "n":
            cur_path = None
        elif op in ("W", "W*", "gs", "d", "J", "j", "M", "i", "ri", "sh", "cs", "CS", "sc", "SC",
                    "scn", "SCN", "G", "g", "RG", "rg", "K", "k", "BDC", "BMC", "EMC", "MP", "DP",
                    "BX", "EX", "EI"):
            pass
        return tm, tlm, cur_path

    # -- helpers ---------------------------------------------------------------
    def _xform(self, ctm, x, y):
        return mat_apply(ctm, x, y)

    def _record_path(self, bbox):
        x0, y0, x1, y1 = bbox
        DX0, DY0 = self._to_device(x0, y0)
        DX1, DY1 = self._to_device(x1, y1)
        self.paths.append([min(DX0, DX1), min(DY0, DY1), max(DX0, DX1), max(DY0, DY1)])

    def _skip_inline_image(self, lex):
        """Consume an inline image: tokens up to ID, then raw bytes up to 'EI'.

        Inline images carry no text, so the only correct action is to skip them
        (recorded as a note); nothing is guessed from their pixels.
        """
        while True:
            t = lex.next()
            if t[0] == "eof":
                return
            if t[0] == "kw" and t[1] == "ID":
                break
        data = lex.d
        pos = lex.p
        n = len(data)
        while pos < n:
            idx = data.find(b"EI", pos)
            if idx < 0:
                lex.p = n
                self.notes.append("inline image without EI")
                return
            if idx > 0 and data[idx - 1] in WS:
                lex.p = idx + 2
                self.images.append({"name": "inline-image", "bbox": None, "px": [0, 0]})
                return
            pos = idx + 2
        lex.p = n

    def _font_decoder(self, name, fonts):
        if fonts is None:
            return None
        key = name
        if key in self._font_cache:
            return self._font_cache[key]
        ref = fonts.get(name) if isinstance(fonts, dict) else None
        fdict = self.doc.resolve(ref)
        dec = None
        if isinstance(fdict, dict):
            dec = FontDecoder(self.doc, fdict, name)
        self._font_cache[key] = dec
        return dec

    def _show(self, data, state, tm, fonts):
        dec = self._font_decoder(state.get("font") or "", fonts)
        fs = state["font_size"]
        ctm = state["ctm"]
        if dec is None:
            return tm
        if dec.width_estimated:
            self.widths_estimated = True
        self.fonts_used[dec.base_font] = self.fonts_used.get(dec.base_font, 0) + 1
        if dec.undecodable and dec.base_font not in self.undecodable_fonts:
            self.undecodable_fonts.append(dec.base_font)
        th = state["h_scale"]
        tc = state["char_space"]
        tw = state["word_space"]
        rise = state["rise"]
        for (code, text, w_em, is_space) in dec.decode(data):
            tr = (fs * th, 0.0, 0.0, fs, 0.0, rise)
            trm = mat_mul(ctm, mat_mul(tm, tr))
            size_dev = mat_scale(trm)
            if text == UNMAPPED:
                self.unmapped += 1
            ox, oy = mat_apply(trm, 0.0, 0.0)
            ax, ay = mat_apply(trm, 1.0, 0.0)
            dox, doy = self._to_device(ox, oy)
            dax, day = self._to_device(ax, ay)
            ddx, ddy = dax - dox, day - doy
            if abs(ddx) >= abs(ddy):
                self.h_adv += 1
            else:
                self.v_adv += 1
            gx0, gy0, gx1, gy1 = self._glyph_box(trm, w_em)
            bx, by = mat_apply(trm, 0.0, 0.0)
            BX, BY = self._to_device(bx, by)
            if len(self.glyphs) < self._glyph_cap:
                self.glyphs.append(Glyph(text, gx0, gy0, gx1, gy1, BY, size_dev,
                                         dec.base_font, self.page_no, len(self.glyphs)))
            else:
                self.glyph_overflow = True
            tx = (w_em * fs + tc + (tw if (code == 32) else 0.0)) * th
            tm = mat_mul(tm, (1.0, 0.0, 0.0, 1.0, tx, 0.0))
        return tm

    def _do_xobject(self, name, xobjects, state, tm, tlm, depth, resources):
        doc = self.doc
        ref = xobjects.get(name)
        obj = doc.resolve(ref)
        if not isinstance(obj, Stream):
            return
        subtype = str(obj.dict.get("Subtype", ""))
        key = ref.num if isinstance(ref, Ref) else name
        if subtype == "Image":
            w = doc.get(obj.dict, "Width") or 0
            h = doc.get(obj.dict, "Height") or 0
            ctm = state["ctm"]
            corners = [(0, 0), (1, 0), (0, 1), (1, 1)]
            xs, ys = [], []
            for (u, v) in corners:
                px, py = mat_apply(ctm, u, v)
                X, Y = self._to_device(px, py)
                xs.append(X)
                ys.append(Y)
            bbox = [min(xs), min(ys), max(xs), max(ys)]
            self.images.append({"name": name, "bbox": [round(v, 2) for v in bbox],
                                "px": [int(w) if isinstance(w, (int, float)) else 0,
                                       int(h) if isinstance(h, (int, float)) else 0]})
            return
        if subtype != "Form":
            return
        if key in self._xobj_stack:
            self.notes.append("recursive form xobject skipped: %s" % name)
            return
        self._xobj_stack.append(key)
        try:
            m = doc.get(obj.dict, "Matrix")
            fm = tuple(float(v) for v in m[:6]) if isinstance(m, list) and len(m) >= 6 else IDENT
            form_res = doc.get(obj.dict, "Resources") or resources or {}
            sub_state = dict(state)
            sub_state["ctm"] = mat_mul(state["ctm"], fm)
            data = doc.decode(obj)
            if data:
                self._interpret(data, form_res, sub_state, depth + 1)
        finally:
            self._xobj_stack.pop()


def _extend(bbox, x, y):
    if bbox is None:
        return [x, y, x, y]
    if x < bbox[0]:
        bbox[0] = x
    if y < bbox[1]:
        bbox[1] = y
    if x > bbox[2]:
        bbox[2] = x
    if y > bbox[3]:
        bbox[3] = y
    return bbox


def extract_page(doc, page_index, limits=None):
    """Interpret page `page_index` (0-based). Returns a plain dict (JSON-able)."""
    page = doc.pages[page_index]
    interp = PageInterpreter(doc, page, page_index + 1, limits=limits)
    interp.run()
    return {
        "page": page_index + 1,
        "width": round(interp.width, 2),
        "height": round(interp.height, 2),
        "rotate": interp.rotate,
        "glyphs": interp.glyphs,
        "images": interp.images,
        "paths": interp.paths,
        "unmapped": interp.unmapped,
        "glyph_overflow": interp.glyph_overflow,
        "fonts_used": interp.fonts_used,
        "undecodable_fonts": interp.undecodable_fonts,
        "widths_estimated": interp.widths_estimated,
        "notes": interp.notes,
    }
