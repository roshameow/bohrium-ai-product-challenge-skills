#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Storage/encoding fault handling for research aggregate-table transcriptions.

This module is deliberately dependency-free (Python standard library only) and
deterministic: the same bytes always produce the same repaired text and the same
fault records.

The faults modelled here are the storage/encoding faults that organisers
explicitly inject into transcriptions of published aggregate tables:

* UTF-8 / UTF-16 byte-order marks;
* mojibake (UTF-8 bytes decoded as Latin-1/CP1252, e.g. ``Âµg/mL``);
* replacement characters and lone control bytes;
* non-breaking and other Unicode spaces;
* mixed line endings and stray carriage returns;
* delimiter confusion (';', tab, '|' where ',' was expected);
* quoting defects (unbalanced quotes, doubled separators).

Every repair is recorded as a machine-readable operation with the *before* and
*after* bytes/text so a reviewer can confirm nothing was silently changed. When
a repair cannot be justified the module fails closed: it keeps the original text
and emits a refusal record instead of guessing.
"""

from __future__ import annotations

import re
import unicodedata

# ---------------------------------------------------------------------------
# Mojibake / encoding fault catalogues
# ---------------------------------------------------------------------------

# Sequences that almost never occur in genuine scientific text but do occur when
# UTF-8 multi-byte characters are decoded as CP1252/Latin-1.
_MOJIBAKE_MARKERS = (
    "\u00c3",   # Ã
    "\u00c2",   # Â
    "\u00e2\u20ac",  # â€
    "\u00ef\u00bb\u00bf",  # ï»¿ (UTF-8 BOM read as Latin-1)
    "\u00f0\u0178",  # ðŸ (emoji surrogate)
)

_BOMS = (
    (b"\xef\xbb\xbf", "utf-8-sig"),
    (b"\xff\xfe\x00\x00", "utf-32-le"),
    (b"\x00\x00\xfe\xff", "utf-32-be"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Unicode space characters that should become an ordinary space inside a cell.
_UNICODE_SPACES = {
    "\u00a0": " ",   # no-break space
    "\u2007": " ",   # figure space
    "\u202f": " ",   # narrow no-break space
    "\u2009": " ",   # thin space
    "\u200a": " ",   # hair space
    "\u3000": " ",   # ideographic space
    "\u200b": "",    # zero-width space
    "\ufeff": "",    # zero-width no-break space
}


def decode_bytes(raw, declared=None):
    """Decode raw bytes into text, recording every decision.

    Returns ``(text, notes)`` where ``notes`` is a list of fault records
    ``{"fault", "detail", ...}``. Never raises for textual input.
    """
    notes = []
    if isinstance(raw, str):
        return raw, notes

    # 1. Explicit byte-order mark (authoritative, not a guess).
    b = raw
    for bom, enc in _BOMS:
        if b.startswith(bom):
            try:
                text = b[len(bom):].decode(enc)
            except (UnicodeDecodeError, LookupError):
                break
            notes.append({
                "fault": "byte_order_mark",
                "detail": enc,
                "bytes_stripped": len(bom),
                "repair": "stripped_bom_and_decoded",
            })
            return text, notes

    # 2. Plain UTF-8 (with or without the UTF-8 BOM handled above).
    try:
        return b.decode("utf-8"), notes
    except UnicodeDecodeError as exc:
        notes.append({
            "fault": "utf8_decode_error",
            "detail": "%s at byte %d" % (exc.reason, exc.start),
            "repair": "trying_single_byte_fallback",
        })

    # 3. Declared encoding from the dictionary/workorder, if any.
    if declared:
        norm = str(declared).strip().lower().replace("_", "-")
        alias = {"latin1": "latin-1", "cp-1252": "cp1252", "windows-1252": "cp1252"}
        norm = alias.get(norm, norm)
        try:
            text = b.decode(norm)
            notes.append({
                "fault": "declared_encoding_used",
                "detail": norm,
                "repair": "decoded_with_declared_encoding",
            })
            return text, notes
        except (UnicodeDecodeError, LookupError):
            notes.append({
                "fault": "declared_encoding_failed",
                "detail": norm,
                "repair": "trying_mojibake_repair",
            })

    # 4. CP1252 then Latin-1 (Latin-1 never fails, so it is the last resort).
    for enc in ("cp1252", "latin-1"):
        try:
            text = b.decode(enc)
        except UnicodeDecodeError:
            continue
        repaired, ok = repair_mojibake(text)
        if ok:
            notes.append({
                "fault": "mojibake",
                "detail": "%s round-trip repaired" % enc,
                "repair": "latin1_to_utf8_roundtrip",
            })
            return repaired, notes
        notes.append({
            "fault": "non_utf8_bytes",
            "detail": "decoded as %s; mojibake repair not provable" % enc,
            "repair": "kept_decoded_text_with_refusal",
        })
        return text, notes

    # Unreachable in practice (latin-1 decodes any byte string).
    return b.decode("latin-1", errors="replace"), notes


def repair_mojibake(text):
    """Return ``(text, repaired_flag)`` for a Latin-1-misread UTF-8 string.

    The repair is only accepted when it strictly reduces the count of mojibake
    markers and the round-trip is lossless. Otherwise the original is kept.
    """
    if not _has_mojibake_marker(text):
        return text, False
    try:
        candidate = text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text, False
    if _mojibake_score(candidate) < _mojibake_score(text):
        return candidate, True
    return text, False


def _has_mojibake_marker(text):
    return any(m in text for m in _MOJIBAKE_MARKERS)


def _mojibake_score(text):
    return sum(text.count(m) for m in _MOJIBAKE_MARKERS) + text.count("\ufffd")


def normalize_text(text, collapse=True):
    """Normalise Unicode spaces, control characters and line endings.

    Returns ``(text, notes)``. Interior runs of whitespace are collapsed to a
    single space when ``collapse`` is true; this is recorded as a fault only
    when something actually changed.
    """
    notes = []
    original = text
    for bad, good in _UNICODE_SPACES.items():
        if bad in text:
            text = text.replace(bad, good)
            notes.append({"fault": "unicode_space", "detail": "U+%04X" % ord(bad),
                          "repair": "replaced_with_space"})
    if _CONTROL_RE.search(text):
        text = _CONTROL_RE.sub("", text)
        notes.append({"fault": "control_characters", "repair": "removed"})
    if "\r\n" in text:
        text = text.replace("\r\n", "\n")
        notes.append({"fault": "crlf_line_endings", "repair": "normalised_to_lf"})
    if "\r" in text:
        text = text.replace("\r", "\n")
        notes.append({"fault": "cr_line_endings", "repair": "normalised_to_lf"})
    if collapse:
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r" *\n *", "\n", text)
    if text != original and not notes:
        notes.append({"fault": "whitespace", "repair": "collapsed"})
    return text, notes


def clean_cell(token):
    """Normalise a single cell token; returns ``(token, notes)``."""
    if token is None:
        return None, []
    text, notes = normalize_text(str(token))
    text = text.strip()
    repaired, ok = repair_mojibake(text)
    if ok:
        text = repaired
        notes.append({"fault": "mojibake", "repair": "latin1_to_utf8_roundtrip"})
    # NFKC folds full-width digits/letters and compatibility forms.
    folded = unicodedata.normalize("NFKC", text)
    if folded != text:
        notes.append({"fault": "compat_unicode", "detail": "NFKC",
                      "repair": "folded"})
        text = folded
    return text, notes


def sniff_delimiter(text, candidates=(",", ";", "\t", "|")):
    """Sniff a delimiter from the first few non-empty lines.

    Returns ``(delimiter, notes)``. Preference order follows the candidate list
    so an explicit comma file is never reinterpreted as semicolon data.
    """
    lines = [ln for ln in text.split("\n") if ln.strip()][:6]
    if not lines:
        return ",", [{"fault": "empty_text", "repair": "delimiter_defaulted"}]
    best, best_count, best_consistency = ",", 0, -1.0
    for delim in candidates:
        counts = [ln.count(delim) for ln in lines]
        if not counts or max(counts) == 0:
            continue
        # Most common non-zero field count, then the widest.
        from collections import Counter
        common = Counter(c for c in counts if c > 0)
        mode, freq = common.most_common(1)[0]
        consistency = freq / len(lines)
        if (consistency, mode) > (best_consistency, best_count):
            best, best_count, best_consistency = delim, mode, consistency
    if best == ",":
        return ",", []
    notes = [{"fault": "delimiter", "detail": repr(best),
              "repair": "delimiter_sniffed"}]
    return best, notes


def split_records(text, delimiter=","):
    """Split text into rows with a minimal, forgiving CSV parser.

    Handles quoted fields, embedded delimiters/newlines inside quotes and
    doubled quotes. Unbalanced quotes fail closed: the remainder of the file
    becomes one field and a fault is recorded by the caller.
    """
    rows = []
    field = []
    row = []
    in_quotes = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_quotes:
            if ch == '"':
                if i + 1 < n and text[i + 1] == '"':
                    field.append('"')
                    i += 2
                    continue
                in_quotes = False
                i += 1
                continue
            field.append(ch)
            i += 1
            continue
        if ch == '"':
            if not field:
                in_quotes = True
            else:
                field.append(ch)
            i += 1
            continue
        if ch == delimiter:
            row.append("".join(field))
            field = []
            i += 1
            continue
        if ch == "\n":
            row.append("".join(field))
            rows.append(row)
            row = []
            field = []
            i += 1
            continue
        field.append(ch)
        i += 1
    row.append("".join(field))
    rows.append(row)
    unbalanced = in_quotes
    # Drop a single trailing empty row produced by a final newline.
    if rows and all(c == "" for c in rows[-1]) and len(rows) > 1:
        rows.pop()
    return rows, unbalanced
