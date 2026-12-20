#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Storage-layer repair and bounded file reading (rule R02).

Only characters that are *storage artifacts* are changed: BOM, mojibake,
full-width punctuation, non-breaking spaces and stray delimiters.  Every repair
is validated by a round-trip check that compares the numeric tokens before and
after; a repair that would move a digit is refused and reported instead
(``encoding_repair_failed``).

The module is standard-library only and never mutates the input files.
"""

from __future__ import annotations

import codecs
import csv
import io
import json
import os
import re
import unicodedata

BOM = "\ufeff"

_MOJIBAKE_MARKERS = ("\u00c3", "\u00c2", "\u00e2\u0080", "\u00c5", "\u00ef\u00bf\u00bd")

# explicit, conservative substitutions for the most common transcription faults
_MOJIBAKE_MAP = [
    ("\u00c2\u00b5", "\u00b5"), ("\u00c2\u00b0", "\u00b0"),
    ("\u00c2\u00bb", "\u2192"), ("\u00c2\u00b7", "\u00b7"),
    ("\u00c2\u00a0", " "), ("\u00c2\u00a3", "\u00a3"),
    ("\u00c3\u00a9", "\u00e9"), ("\u00c3\u00a8", "\u00e8"),
    ("\u00c3\u00bc", "\u00fc"), ("\u00c3\u00b6", "\u00f6"),
    ("\u00c3\u00a4", "\u00e4"), ("\u00cb\u0086", "\u02c6"),
    ("\u00e2\u0080\u0099", "\u2019"), ("\u00e2\u0080\u009c", "\u201c"),
    ("\u00e2\u0080\u009d", "\u201d"), ("\u00e2\u0080\u0093", "\u2013"),
    ("\u00e2\u0080\u0094", "\u2014"), ("\u00ef\u00bf\u00bd", "\ufffd"),
]

_WS_MAP = {"\u00a0": " ", "\u2009": " ", "\u202f": " ", "\u3000": " ",
           "\u200b": "", "\ufeff": "", "\r\n": "\n", "\r": "\n"}

_NUM_RUN = re.compile(r"[+-]?\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?")


def numeric_tokens(text):
    """All numeric runs in ``text`` after stripping Unicode number noise."""
    if text is None:
        return []
    s = str(text)
    for a, b in (("\u2212", "-"), ("\u2013", "-"), ("\u2014", "-")):
        s = s.replace(a, b)
    return [m.group(0) for m in _NUM_RUN.finditer(s)]


def repair_text(text, policy=None):
    """Repair storage-layer characters. Returns ``(text, notes, ok)``.

    ``ok=False`` means a candidate repair failed the round-trip check and the
    original text is returned unchanged.
    """
    notes = []
    if text is None:
        return None, notes, True
    if not isinstance(text, str):
        return text, notes, True
    original = text
    if text.startswith(BOM):
        text = text[1:]
        notes.append("bom_stripped")
    newline_count = text.count("\r")
    for a, b in _WS_MAP.items():
        if a in text:
            text = text.replace(a, b)
            if a in ("\u00a0", "\u2009", "\u202f", "\u3000"):
                notes.append("nbsp_normalised")
            if a == "\r\n" or a == "\r":
                notes.append("newline_normalised")
            if a in ("\u200b", "\ufeff"):
                notes.append("zero_width_removed")
    if newline_count and "newline_normalised" not in notes:
        notes.append("newline_normalised")

    def marker_count(s):
        return sum(s.count(m) for m in _MOJIBAKE_MARKERS)

    if marker_count(text):
        candidate = text
        for a, b in _MOJIBAKE_MAP:
            candidate = candidate.replace(a, b)
        if marker_count(candidate):
            try:
                rt = candidate.encode("latin-1", "strict").decode("utf-8", "strict")
            except (UnicodeEncodeError, UnicodeDecodeError):
                rt = candidate
            if marker_count(rt) < marker_count(candidate):
                candidate = rt
        if marker_count(candidate) < marker_count(text):
            text = candidate
            notes.append("mojibake_repaired")

    # full-width -> half-width for ASCII punctuation/digits only
    if any(0xFF01 <= ord(ch) <= 0xFF5E for ch in text):
        text = unicodedata.normalize("NFKC", text)
        notes.append("fullwidth_folded")
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = text.strip()

    if numeric_tokens(original) != numeric_tokens(text):
        return original, notes + ["encoding_repair_failed"], False
    return text, notes, True


def clean_cell(token, policy=None):
    """Repair one cell value; returns ``(text, notes)``."""
    if token is None:
        return None, []
    if isinstance(token, (int, float, bool)):
        return token, []
    return repair_text(str(token), policy)[:2]


# ---------------------------------------------------------------------------
# file reading
# ---------------------------------------------------------------------------

def read_text_file(path):
    """Read a text file with encoding fallback; returns ``(text, notes)``."""
    notes = []
    try:
        raw = open(path, "rb").read()
    except OSError as exc:
        return None, [f"read_error:{exc.__class__.__name__}"]
    if raw.startswith(codecs.BOM_UTF8):
        raw = raw[len(codecs.BOM_UTF8):]
        notes.append("utf8_bom")
    for enc in ("utf-8", "utf-16", "latin-1"):
        try:
            text = raw.decode(enc, "strict")
            if enc != "utf-8":
                notes.append(f"decoded_as_{enc}")
            repaired, rnotes, ok = repair_text(text)
            notes.extend(rnotes)
            if not ok:
                notes.append("returned_original_text")
            return repaired, notes
        except (UnicodeDecodeError, UnicodeError):
            continue
    text = raw.decode("utf-8", "replace")
    notes.append("decoded_with_replacement")
    return text, notes


def sniff_delimiter(sample):
    counts = {d: sample.count(d) for d in (",", ";", "\t", "|")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] > 0 else ","


def read_table_text(text, source, notes):
    """Parse CSV/TSV-ish text into ``{columns, rows, faults}``."""
    faults = []
    lines = [ln for ln in text.split("\n") if ln.strip() != ""]
    if not lines:
        return {"source": source, "name": os.path.basename(source),
                "columns": [], "rows": [], "faults": ["empty_file"], "notes": notes}
    delim = sniff_delimiter(lines[0])
    delim_notes = [f"delimiter={delim!r}"] if delim != "," else []
    if ";" in lines[0] and delim != ";":
        delim_notes.append("semicolon_present")
    try:
        reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=delim)
        raw_rows = [row for row in reader]
    except (csv.Error, ValueError) as exc:
        return {"source": source, "name": os.path.basename(source), "columns": [],
                "rows": [], "faults": [f"csv_error:{exc.__class__.__name__}"] +
                delim_notes, "notes": notes}
    header = [repair_text(c)[0].strip() for c in raw_rows[0]]
    body = raw_rows[1:]
    width = len(header)
    out_rows = []
    for i, row in enumerate(body):
        if len(row) != width:
            if len(row) < width:
                faults.append(f"short_row:{i + 1}({len(row)}<{width})")
                row = row + [""] * (width - len(row))
            else:
                faults.append(f"long_row:{i + 1}({len(row)}>{width})")
                row = row[:width]
        out_rows.append([repair_text(c)[0] for c in row])
    return {"source": source, "name": os.path.basename(source),
            "format": "csv" if delim == "," else f"dsv({delim})",
            "columns": header, "rows": out_rows,
            "faults": faults, "notes": notes + delim_notes}


def json_tables(obj, source, notes):
    """Turn an embedded list-of-objects into one table (returns list)."""
    out = []
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except ValueError:
            return out
    if isinstance(obj, list) and obj and all(isinstance(r, dict) for r in obj):
        cols = []
        for r in obj:
            for k in r:
                if k not in cols:
                    cols.append(k)
        if cols:
            out.append({"source": source, "name": os.path.basename(source),
                        "format": "json_records", "columns": cols,
                        "rows": [[r.get(c, "") for c in cols] for r in obj],
                        "faults": [], "notes": notes})
    return out
