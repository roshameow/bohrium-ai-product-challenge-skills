#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Typed coercion of dirty aggregate-table cells.

Every cell is classified into exactly one *kind* so that downstream policy can
treat distinct scientific meanings distinctly:

==================  =====================================================
kind                scientific meaning
==================  =====================================================
``number``          a genuine numeric observation, including a true 0
``text``            a categorical/label value that is not numeric
``datetime``        a calendar date/time, canonicalised to ISO-8601
``boolean``         a genuine boolean
``missing``         blank or an explicit NA marker (not measured / not entered)
``not_detected``    the instrument reported nothing (ND)
``below_lod``       a censored value reported as ``< LOD`` / BDL
``over_range``      a value reported as ``> UL`` (above the quantifiable range)
``invalid_sentinel`` a dictionary-declared missing sentinel such as ``-999``
``unparseable``     a token that no declared rule can interpret
==================  =====================================================

The module never imputes. A missing or censored cell keeps its raw token and
its kind; the decision of what to do is made by the policy layer, which records
the rationale.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, date

from sc_codec import clean_cell

# ---------------------------------------------------------------------------
# Token vocabularies (case-insensitive, whitespace-stripped)
# ---------------------------------------------------------------------------

MISSING_TOKENS = {
    "", "na", "n/a", "n.a.", "nan", "null", "none", "nil", "#n/a", "#na",
    "--", "---", "?", ".", "..", "missing", "not measured", "not measured.",
    "未测", "未测量", "缺", "无", "未记录", "空",
}
NOT_DETECTED_TOKENS = {
    "nd", "n.d.", "not detected", "notdetected", "未检出", "未检测到",
    "undetected", "non-detect", "nondetect",
}
BELOW_LOD_PREFIX = ("<=", "≤", "<", "≪")
OVER_RANGE_PREFIX = (">=", "≥", ">", "≫")
BELOW_WORDS = {"bdl", "below lod", "below loq", "below detection limit",
               "below reporting limit", "低于检出限", "低于定量限"}
OVER_WORDS = {"above ul", "above loq", "over range", "above range",
              "高于定量上限", "超量程"}

TRUE_TOKENS = {"true", "t", "yes", "y", "是", "1"}
FALSE_TOKENS = {"false", "f", "no", "n", "否", "0"}

# Sentinel defaults; the dictionary's ``invalid_sentinels`` extends this.
DEFAULT_SENTINELS = {-999.0, -9999.0, -99999.0, -8888.0, -1e9}

_NUM_RE = re.compile(
    r"^[+-]?(?:\d{1,3}(?:[ ,'_]\d{3})+|\d+)(?:[.,]\d+)?(?:[eE][+-]?\d+)?$")
_SCIENTIFIC_RE = re.compile(
    r"^[+-]?(\d+(?:[.,]\d+)?)\s*(?:[x×*]\s*10\s*\^?\s*([+-]?\d+)|[eE]([+-]?\d+))$")
_RANGE_RE = re.compile(r"^(.+?)\s*(?:-|~|–|—|to)\s*(.+)$")
_PM_RE = re.compile(r"^(.*?)\s*(?:±|\+/-|\+-)\s*(.*)$")
_UNIT_TAIL_RE = re.compile(r"^(.*?)[ ]*([A-Za-z%µμ][A-Za-z0-9%µμ/^*·.\- ]*)$")

_DATE_FORMATS = [
    ("%Y-%m-%dT%H:%M:%S%z", "iso8601"),
    ("%Y-%m-%dT%H:%M:%SZ", "iso8601_z"),
    ("%Y-%m-%dT%H:%M:%S", "iso8601_naive"),
    ("%Y-%m-%d %H:%M:%S", "iso8601_space"),
    ("%Y-%m-%d", "iso_date"),
    ("%Y/%m/%d", "slash_ymd"),
    ("%Y.%m.%d", "dot_ymd"),
    ("%d/%m/%Y", "slash_dmy"),
    ("%m/%d/%Y", "slash_mdy"),
    ("%d-%m-%Y", "dash_dmy"),
    ("%m-%d-%Y", "dash_mdy"),
    ("%d %b %Y", "d_mon_y"),
    ("%d %B %Y", "d_month_y"),
    ("%b %d, %Y", "mon_d_y"),
    ("%B %d, %Y", "month_d_y"),
    ("%Y-%m", "iso_month"),
    ("%b %Y", "mon_y"),
    ("%B %Y", "month_y"),
    ("%Y", "iso_year"),
]


def _strip_number_noise(s):
    """Remove Unicode minus/plus, thin spaces and apostrophe thousands."""
    return (s.replace("\u2212", "-").replace("\u2013", "-")
             .replace("\u2014", "-").replace("\u00a0", " ")
             .replace("\u2009", "").replace("\u202f", "")
             .replace("'", "").replace("_", ""))


def parse_number(text, decimal_separator=None, thousands_separator=None):
    """Return ``(value, meta)`` or ``(None, meta)`` when not numeric.

    ``meta`` records thousands/decimal decisions and a ``flags`` list. Decimal
    ambiguity (``1,234`` could be 1234 or 1.234) is *never* guessed silently:
    with no declared separator(s) the token is reported as ambiguous.
    """
    meta = {"flags": [], "decimal_separator": decimal_separator,
            "thousands_separator": thousands_separator}
    if text is None:
        return None, meta
    s = _strip_number_noise(str(text)).strip()
    if s == "":
        return None, meta

    # Space-grouped thousands, e.g. '1 234' or '1 234.5'.
    if re.fullmatch(r"[+-]?\d{1,3}(?: \d{3})+(?:[.,]\d+)?", s):
        s = s.replace(" ", "")
        meta["flags"].append("space_thousands")

    sci = _SCIENTIFIC_RE.match(s.replace(" ", ""))
    if sci:
        try:
            mant = float(sci.group(1).replace(",", "."))
            exp = int(sci.group(2) or sci.group(3))
        except ValueError:
            return None, meta
        meta["flags"].append("scientific_notation")
        meta["notation"] = "x10^"
        return mant * (10.0 ** exp), meta

    has_comma = "," in s
    has_dot = "." in s
    if thousands_separator:
        s = s.replace(thousands_separator, "")
    elif has_comma and has_dot:
        # '1,234.5' (comma thousands) or '1.234,5' (comma decimal).
        if s.rfind(",") < s.rfind("."):
            s = s.replace(",", "")
        else:
            s = s.replace(".", "").replace(",", ".")
    elif has_comma:
        parts = s.split(",")
        tail = parts[-1]
        # 3-digit groups after the first comma -> thousands; else decimal.
        if len(parts) > 1 and all(len(p) == 3 for p in parts[1:]) and \
                re.fullmatch(r"\d{1,3}", parts[0]):
            if decimal_separator == ",":
                s = s.replace(",", ".")
            elif decimal_separator == ".":
                s = s.replace(",", "")
            else:
                meta["flags"].append("decimal_separator_ambiguous")
                s = s.replace(",", "")
                meta["assumed"] = "comma_as_thousands"
        else:
            if decimal_separator == ".":
                meta["flags"].append("decimal_separator_conflict")
                s = s.replace(",", "")
            else:
                s = s.replace(",", ".")
                if decimal_separator is None:
                    meta["flags"].append("comma_decimal")

    s = s.strip()
    try:
        value = float(s)
    except ValueError:
        return None, meta
    if math.isnan(value) or math.isinf(value):
        return None, meta
    if value.is_integer() and abs(value) < 1e15:
        meta["integral"] = True
    return value, meta


def parse_datetime(text, declared_format=None):
    """Return ``(iso_string, meta)`` or ``(None, meta)``.

    Ambiguous day/month order is flagged, never silently resolved, unless the
    dictionary declares a format.
    """
    meta = {"flags": []}
    if text is None:
        return None, meta
    s = str(text).strip()
    if not s:
        return None, meta
    s2 = s.replace("Z", "Z")
    if declared_format:
        try:
            dt = datetime.strptime(s2, declared_format)
            return _iso(dt, declared_format), meta
        except ValueError:
            meta["flags"].append("declared_date_format_failed")
    for fmt, label in _DATE_FORMATS:
        try:
            dt = datetime.strptime(s2.replace("Z", "+0000") if label == "iso8601_z"
                                   else s2, fmt)
        except ValueError:
            continue
        # Ambiguity: DD/MM vs MM/DD both parse sometimes.
        if label in ("slash_dmy", "slash_mdy", "dash_dmy", "dash_mdy"):
            a = s.split("/") if "/" in s else s.split("-")
            if len(a) >= 2 and a[0].isdigit() and a[1].isdigit():
                d, m = int(a[0]), int(a[1])
                if 1 <= d <= 12 and 1 <= m <= 12 and d != m:
                    meta["flags"].append("day_month_order_ambiguous")
        meta["format"] = label
        meta["flags"].append("date_parsed")
        return _iso(dt, label), meta
    return None, meta


def _iso(dt, label):
    if label in ("iso_date", "slash_ymd", "dot_ymd", "slash_dmy", "slash_mdy",
                 "dash_dmy", "dash_mdy", "d_mon_y", "d_month_y", "mon_d_y",
                 "month_d_y"):
        return dt.strftime("%Y-%m-%d")
    if label in ("iso_month", "mon_y", "month_y"):
        return dt.strftime("%Y-%m")
    if label == "iso_year":
        return dt.strftime("%Y")
    if dt.tzinfo is not None:
        return dt.isoformat()
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def _numeric_head(text):
    """True when ``text`` is a number, value +/- uncertainty, or censored."""
    s = str(text).strip()
    if parse_number(s)[0] is not None:
        return True
    for pref in BELOW_LOD_PREFIX + OVER_RANGE_PREFIX:
        if s.startswith(pref) and parse_number(s[len(pref):])[0] is not None:
            return True
    pm = _PM_RE.match(s)
    return bool(pm and parse_number(pm.group(1).strip())[0] is not None)


def _unit_and_number(text):
    """Split '12.5 mg/L' -> ('12.5', 'mg/L'). Returns (num_text, unit)."""
    s = str(text).strip()
    # Keep the censoring prefix attached to the numeric head while splitting
    # the unit, so '<0.02 mg/L' retains its detection limit.
    for pref in BELOW_LOD_PREFIX + OVER_RANGE_PREFIX:
        if s.startswith(pref):
            tail = s[len(pref):].strip()
            if tail.startswith(BELOW_LOD_PREFIX + OVER_RANGE_PREFIX):return s,None
            sub, unit = _unit_and_number(tail)
            return pref + sub, unit
    # Bracketed unit: '12.5 (mg/L)' or '12.5 [mg/L]'.
    m_par = re.match(r"^(.*?)\s*[\(\[]\s*([^()\[\]]+?)\s*[\)\]]$", s)
    if m_par and _numeric_head(m_par.group(1).strip()):
        return m_par.group(1).strip(), m_par.group(2).strip()
    # A token that already parses as a number has no unit (this keeps
    # scientific notation such as '1.2E2' from being read as value 1.2, unit E2).
    if parse_number(s)[0] is not None:
        return s, None
    # Isolate a complete exponent before interpreting E/e as a unit letter.
    scientific = re.fullmatch(r'(.+?[eE][+-]?\d+)\s*([A-Za-z%µμ][A-Za-z0-9%µμ/^*·.\- ]*)', s)
    if scientific and _numeric_head(scientific.group(1)):
        return scientific.group(1), scientific.group(2).strip()
    m = _UNIT_TAIL_RE.match(s)
    if not m:
        return s, None
    head, tail = m.group(1).strip(), m.group(2).strip()
    if head == "":
        return s, None
    # Only treat as a unit when the head is numeric-ish.
    if not _numeric_head(head):
        return s, None
    return head, tail


def parse_cell(token, field=None):
    """Classify one cell token against an optional field spec.

    ``field`` (a dict) may declare ``type`` (number/integer/text/datetime/
    boolean), ``decimal_separator``, ``thousands_separator``,
    ``date_format``, ``invalid_sentinels``, ``unit``, ``allowed_units``.

    Returns a dict:

    ``{"raw", "kind", "value", "unit", "sentinels", "flags", "notes"}``
    """
    field = field or {}
    out = {"raw": token, "kind": "text", "value": None, "unit": None,
           "flags": [], "notes": [], "sentinels": []}
    text, notes = clean_cell(token)
    out["notes"].extend(notes)
    if token is None:
        out["kind"] = "missing"
        out["flags"].append("missing_null")
        return out
    if text is None or text == "":
        out["kind"] = "missing"
        out["flags"].append("missing_blank")
        return out

    low = text.lower()
    ftype = str(field.get("type", "")).lower()
    type_is_text = ftype in ("text", "string", "str", "category",
                             "categorical", "label", "enum")
    if low in MISSING_TOKENS:
        out["kind"] = "missing"
        out["flags"].append("missing_marker")
        return out
    # Censoring / not-detected words are numeric-field concepts: in a declared
    # text column 'not detected' is a legitimate category, not a censored value.
    if not type_is_text:
        if low in NOT_DETECTED_TOKENS:
            out["kind"] = "not_detected"
            out["flags"].append("not_detected")
            return out
        if low in BELOW_WORDS:
            out["kind"] = "below_lod"
            out["flags"].append("below_lod_word")
            return out
        if low in OVER_WORDS:
            out["kind"] = "over_range"
            out["flags"].append("over_range_word")
            return out

    if ftype in ("datetime", "date", "time", "timestamp"):
        val, meta = parse_datetime(text, field.get("date_format"))
        out["flags"].extend(meta["flags"])
        if val is not None:
            out["kind"] = "datetime"
            out["value"] = val
            return out

    if ftype in ("boolean", "bool"):
        if low in TRUE_TOKENS:
            out.update(kind="boolean", value=True)
            return out
        if low in FALSE_TOKENS:
            out.update(kind="boolean", value=False)
            return out

    # Numeric path (also the default for untyped columns that look numeric).
    num_text, unit = _unit_and_number(text)
    decl_unit = field.get("unit")
    if unit is not None:
        out["unit"] = unit

    # Censoring qualifiers.
    for pref in BELOW_LOD_PREFIX:
        if num_text.startswith(pref):
            inner, _ = parse_number(num_text[len(pref):],
                                    field.get("decimal_separator"),
                                    field.get("thousands_separator"))
            out["kind"] = "below_lod"
            out["qualifier"] = pref
            out["value"] = inner
            out["flags"].append("below_lod_qualified")
            return out
    for pref in OVER_RANGE_PREFIX:
        if num_text.startswith(pref):
            inner, _ = parse_number(num_text[len(pref):],
                                    field.get("decimal_separator"),
                                    field.get("thousands_separator"))
            out["kind"] = "over_range"
            out["qualifier"] = pref
            out["value"] = inner
            out["flags"].append("over_range_qualified")
            return out

    # value ± uncertainty
    pm = _PM_RE.match(num_text)
    if pm:
        val, meta = parse_number(pm.group(1), field.get("decimal_separator"),
                                 field.get("thousands_separator"))
        if val is not None:
            unc, _ = parse_number(pm.group(2), field.get("decimal_separator"),
                                  field.get("thousands_separator"))
            out["kind"] = "number"
            out["value"] = val
            if unc is None or unc < 0:
                out.update(kind='unparseable',value=None)
                out['flags'].append('invalid_uncertainty')
                return out
            out["uncertainty"] = unc
            out["flags"].append("value_with_uncertainty")
            out["flags"].extend(meta["flags"])
            return out

    val, meta = parse_number(num_text, field.get("decimal_separator"),
                             field.get("thousands_separator"))
    sentinels = _sentinel_set(field)
    if val is not None:
        if val in sentinels:
            out["kind"] = "invalid_sentinel"
            out["value"] = val
            out["sentinels"].append(val)
            out["flags"].append("dictionary_sentinel")
            return out
        # Declared allowed numeric range.
        lo = field.get("min_allowed")
        hi = field.get("max_allowed")
        out["kind"] = "number"
        out["value"] = val
        out["flags"].extend(meta["flags"])
        if meta.get("integral") and ftype not in ("number", "float", ""):
            out["integral"] = True
        if lo is not None and val < lo:
            out["flags"].append("below_declared_min")
        if hi is not None and val > hi:
            out["flags"].append("above_declared_max")
        return out

    if ftype in ("number", "integer", "int", "float", "numeric"):
        out["kind"] = "unparseable"
        out["flags"].append("declared_numeric_but_unparseable")
        return out

    # Text fallback. A range like '10-20' stays text but is flagged; in a
    # declared numeric field it is an unparseable value, not a string.
    rng = _RANGE_RE.match(text)
    if rng and parse_number(rng.group(1))[0] is not None \
            and parse_number(rng.group(2))[0] is not None:
        if ftype in ("number", "integer", "int", "float", "numeric"):
            out["kind"] = "unparseable"
            out["flags"].append("range_in_numeric_field")
            return out
        out["kind"] = "text"
        out["flags"].append("range_value")
        return out

    out["kind"] = "text"
    out["value"] = text
    if low in TRUE_TOKENS or low in FALSE_TOKENS:
        out["kind"] = "boolean"
        out["value"] = low in TRUE_TOKENS
    return out


def _sentinel_set(field):
    s = set(DEFAULT_SENTINELS)
    declared = field.get("invalid_sentinels") or field.get("sentinels")
    if declared:
        for item in declared:
            try:
                s.add(float(item))
            except (TypeError, ValueError):
                continue
    return s
