#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cell parsing: number / interval / censored / missing / text (rules R06–R10).

Every cell yields exactly one *kind* so that distinct scientific meanings are
never collapsed into one another:

===============  =========================================================
kind             meaning
===============  =========================================================
number           a genuine numeric observation, including a true 0
range            an interval ``a–b`` (both ends coerced; never a point value)
pm               ``v ± u`` written as ``[v-u, v+u]`` with ``v`` preserved
datetime         a calendar date/time, canonicalised to ISO-8601
boolean          a genuine boolean
text             a categorical/label value
missing          blank or an explicit NA marker (not measured / not entered)
not_detected     the instrument reported nothing (ND)
below_lod        a censored value ``< LOD`` / BDL (bound kept as ``< value``)
over_range       ``> UL`` (above the quantifiable range)
invalid_sentinel a declared missing sentinel such as ``-999``
unparseable      a token no declared rule can interpret
===============  =========================================================

The module never imputes and never guesses a decimal separator: an ambiguous
token is reported as such (R10) and the caller decides the disclosure.
"""

from __future__ import annotations

import math
import re
from datetime import datetime

import lit_codec
import lit_units

MISSING_TOKENS = {
    "", "na", "n/a", "n.a.", "nan", "null", "none", "nil", "#n/a", "#na",
    "--", "---", "?", ".", "..", "missing", "not measured", "not_measured",
    "\u672a\u6d4b", "\u672a\u6d4b\u91cf", "\u7f3a", "\u65e0", "\u672a\u8bb0\u5f55",
    "\u7a7a", "\u65e0\u6570\u636e",
}
NOT_DETECTED_TOKENS = {
    "nd", "n.d.", "not detected", "notdetected", "\u672a\u68c0\u51fa",
    "\u672a\u68c0\u6d4b\u5230", "undetected", "non-detect", "nondetect",
    "below detection",
}
BELOW_WORDS = {"bdl", "below lod", "below loq", "below detection limit",
               "below reporting limit", "\u4f4e\u4e8e\u68c0\u51fa\u9650",
               "\u4f4e\u4e8e\u5b9a\u91cf\u9650"}
OVER_WORDS = {"above ul", "above loq", "over range", "above range",
              "\u9ad8\u4e8e\u5b9a\u91cf\u4e0a\u9650", "\u8d85\u91cf\u7a0b"}

BELOW_PREFIX = ("<", "\u2264", "<=", "\u226a")
OVER_PREFIX = (">", "\u2265", ">=", "\u226b")

TRUE_TOKENS = {"true", "t", "yes", "y", "\u662f", "1", "detected", "positive"}
FALSE_TOKENS = {"false", "f", "no", "n", "\u5426", "0", "not_detected", "negative"}

DEFAULT_SENTINELS = (-999.0, -9999.0, -99999.0, -8888.0, -888.0, -1e9)
RANGE_SEPARATORS = ("-", "~", "\u2013", "\u2014", "to", "\u81f3", "\u5230")
_PM_SPLIT = re.compile(r"\u00b1|\+/-|\+-|\u00b1")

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
_AMBIGUOUS_DATE = ("slash_dmy", "slash_mdy", "dash_dmy", "dash_mdy")


# ---------------------------------------------------------------------------
# number parsing
# ---------------------------------------------------------------------------

_NOISE = {"\u2212": "-", "\u2013": "-", "\u2014": "-", "\u00a0": " ",
          "\u2009": "", "\u202f": "", "'": "", "_": "", " ": " "}
_SCI = re.compile(r"([+-]?\d+(?:[.,]\d+)?)\s*(?:[xX\u00d7*]\s*10\s*\^?\s*([+-]?\d+))")
_SCI_E = re.compile(r"([+-]?\d+(?:[.,]\d+)?)[eE]([+-]?\d+)")
_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(?:[ ,]\d{3})+(?:[.,]\d+)?$")


def _strip_noise(s):
    out = str(s)
    for a, b in _NOISE.items():
        out = out.replace(a, b)
    return out


def decimals_of(text, base=10):
    """Decimal places printed in a numeric token (scientific notation included)."""
    s = _strip_noise(str(text)).strip()
    m = _SCI_E.fullmatch(s) or _SCI.fullmatch(s)
    if m:
        mant, exp = m.group(1), int(m.group(2))
        frac = len(mant.split(".")[1]) if "." in mant else (
            len(mant.split(",")[1]) if "," in mant else 0)
        return max(0, frac - exp)
    s = s.split(".")[1] if "." in s else (s.split(",")[1] if "," in s else "")
    return len(s) if s.isdigit() else 0


def parse_number(text, decimal_separator=None, thousands_separator=None):
    """Return ``(value, meta)`` or ``(None, meta)``; never raises."""
    meta = {"flags": [], "decimal_separator": decimal_separator,
            "thousands_separator": thousands_separator}
    if text is None:
        return None, meta
    s = _strip_noise(str(text)).strip()
    if s == "":
        return None, meta
    m = _SCI_E.fullmatch(s)
    if m:
        return _finish(_mant_exp(m.group(1), m.group(2), meta), meta)
    m = _SCI.fullmatch(s)
    if m:
        meta["flags"].append("scientific_notation_x10")
        return _finish(_mant_exp(m.group(1), m.group(2), meta), meta)
    if re.fullmatch(r"[+-]?\d{1,3}(?: \d{3})+(?:[.,]\d+)?", s):
        s = s.replace(" ", "")
        meta["flags"].append("space_thousands")
    has_comma, has_dot = "," in s, "." in s
    if thousands_separator:
        s = s.replace(thousands_separator, "")
    elif has_comma and has_dot:
        if s.rfind(",") < s.rfind("."):
            s = s.replace(",", "")
        else:
            s = s.replace(".", "").replace(",", ".")
            meta["flags"].append("comma_thousands_eu")
    elif has_comma:
        parts = s.split(",")
        if len(parts) > 1 and all(len(p) == 3 for p in parts[1:]) \
                and re.fullmatch(r"[+-]?\d{1,3}", parts[0]):
            if decimal_separator == ",":
                s = s.replace(",", ".")
            elif decimal_separator == ".":
                s = s.replace(",", "")
            else:
                meta["flags"].append("decimal_separator_ambiguous")
                meta["candidates"] = [parts[0] + "".join(parts[1:]),
                                      parts[0] + "." + parts[1]]
                meta["reading_if_thousands"] = float(parts[0] + "".join(parts[1:]))
                meta["reading_if_decimal"] = float(parts[0] + "." + parts[1])
                return None, meta
        else:
            if decimal_separator == ".":
                meta["flags"].append("decimal_separator_conflict")
                s = s.replace(",", "")
            else:
                s = s.replace(",", ".")
                if decimal_separator is None:
                    meta["flags"].append("comma_decimal")
    return _finish(s, meta)


def _mant_exp(mant, exp, meta):
    try:
        return float(mant.replace(",", ".")) * (10.0 ** int(exp))
    except ValueError:
        return None


def _finish(s, meta):
    try:
        value = float(s)
    except (TypeError, ValueError):
        return None, meta
    if math.isnan(value) or math.isinf(value):
        return None, meta
    if value.is_integer() and abs(value) < 1e15:
        meta["integral"] = True
    return value, meta


def parse_datetime(text, declared_format=None):
    """``(iso_string, meta)``; day/month ambiguity is flagged, never guessed."""
    meta = {"flags": []}
    if text is None:
        return None, meta
    s = str(text).strip()
    if not s:
        return None, meta
    if declared_format:
        try:
            return _iso(datetime.strptime(s, declared_format), declared_format), \
                {"flags": ["declared_format_used"], "format": declared_format}
        except ValueError:
            meta["flags"].append("declared_date_format_failed")
    for fmt, label in _DATE_FORMATS:
        try:
            dt = datetime.strptime(s.replace("Z", "+0000") if label == "iso8601_z"
                                   else s, fmt)
        except ValueError:
            continue
        if label in _AMBIGUOUS_DATE:
            sep = "/" if "/" in s else "-"
            a = s.split(sep)
            if len(a) >= 2 and a[0].isdigit() and a[1].isdigit():
                d, mo = int(a[0]), int(a[1])
                if 1 <= d <= 12 and 1 <= mo <= 12 and d != mo:
                    meta["flags"].append("day_month_order_ambiguous")
        meta["flags"].append("date_parsed")
        meta["format"] = label
        return _iso(dt, label), meta
    return None, meta


def _iso(dt, label):
    if label in ("iso_month", "mon_y", "month_y"):
        return dt.strftime("%Y-%m")
    if label == "iso_year":
        return dt.strftime("%Y")
    if label == "iso8601":
        return dt.strftime("%Y-%m-%dT%H:%M:%S%z")
    if dt.tzinfo is not None:
        return dt.isoformat()
    if label in ("iso8601_naive", "iso8601_space"):
        return dt.strftime("%Y-%m-%dT%H:%M:%S")
    return dt.strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# value / unit separation
# ---------------------------------------------------------------------------

_VALUE_ISH = re.compile(
    r"[+-]?\d|^\s*[<>\u2264\u2265]\s*\d|\u00b1|\+/-|"
    r"\d\s*[-~\u2013\u2014]\s*\d|\d\s*to\s*\d|"
    r"^\s*(nd|n\.d\.?|na|n/a|n\.a\.|nan|null|none|nil|bdl|blank|missing|"
    r"not\s+detected|not\s+measured|undetected|below\s+(?:lod|loq)|"
    r"above\s+(?:ul|loq|range)|over\s+range|"
    r"\u672a\u68c0\u51fa|\u672a\u6d4b|\u7f3a)\s*$", re.I)


_WORDISH = re.compile(
    r"^\s*(nd|n\.d\.?|na|n/a|n\.a\.|nan|null|none|nil|bdl|blank|missing|"
    r"not\s+detected|not\s+measured|undetected|below\s+(?:lod|loq|detection\s+limit)|"
    r"above\s+(?:ul|loq|range)|over\s+range|\u672a\u68c0\u51fa|\u672a\u6d4b|\u7f3a|\u65e0)\s*$",
    re.I)
_UNIT_TOKEN_START = re.compile(r"^[A-Za-z%\u00b0\u00b5\u03bc\u00c5]")
_BARE_NUMBER = re.compile(r"^[<>\u2264\u2265+\-]?\d")


def _value_ish(text):
    return bool(_VALUE_ISH.search(str(text)))


def _value_parses(text):
    """Can this head text be read as a value (number, interval, ± or a word)?"""
    t = str(text).strip()
    if t == "":
        return False
    if _value_ish(t) or _WORDISH.match(t):
        return True
    if lit_units.looks_numeric(t):
        return True
    rng = _range_split(t)
    if rng:
        lv, _ = parse_number(rng[0])
        hv, _ = parse_number(rng[1])
        return lv is not None or hv is not None
    return False


def _unit_tail_ok(tail):
    """A plausible unit tail: <=3 whitespace tokens, none starting with a digit."""
    tokens = str(tail).split()
    if not tokens or len(tokens) > 3:
        return False
    for tok in tokens:
        if _BARE_NUMBER.match(tok) or not _UNIT_TOKEN_START.match(tok):
            return False
    return True


def extract_unit(token, policy, declared_unit=None):
    """Split a cell into ``(value_text, unit_text, unit_source)``."""
    s = str(token).strip() if token is not None else ""
    if s == "":
        return s, declared_unit, "declared" if declared_unit else None
    if lit_units.looks_numeric(s):
        return s, declared_unit, "declared" if declared_unit else None
    m = re.match(r"^(.*?)\s*[\(\[]\s*([^()\[\]]+?)\s*[\)\]]$", s)
    if m and _value_ish(m.group(1)) and \
            lit_units.parse_unit(m.group(2), policy).display() and \
            not lit_units.has_stop_word(m.group(2), policy):
        return m.group(1).strip(), m.group(2).strip(), "cell_bracketed"
    pm = _pm_with_units_on_both_sides(s, policy)
    if pm:
        return pm[0], pm[1], "cell_pm_suffix"
    # leftmost split whose head parses as a value and whose tail looks like a
    # unit (a unit the parser cannot resolve is kept as an *unknown* unit so
    # R14 can flag it instead of the whole cell being unparseable)
    parts = re.split(r"\s+", s)
    for k in range(1, len(parts)):
        head = " ".join(parts[:k])
        tail = " ".join(parts[k:])
        if not _value_parses(head) or not _unit_tail_ok(tail):
            continue
        if lit_units.has_stop_word(tail, policy) or \
                not lit_units.unit_tail_charset_ok(tail):
            continue
        if re.search(r"[A-Za-z%\u00b5\u03bc\u00c5]", tail):
            return head, tail, "cell_suffix"
    tail = _compact_unit_tail(s, policy)
    if tail:
        return tail[0], tail[1], "cell_compact"
    if declared_unit:
        return s, declared_unit, "declared"
    return s, None, None


def _strip_numeric_unit_suffix(text, policy):
    """Return ``(head, unit)`` when ``text`` ends in a unit after a number."""
    s = str(text).strip()
    parts = re.split(r"\s+", s)
    for k in range(1, len(parts)):
        head = " ".join(parts[:k])
        tail = " ".join(parts[k:])
        if not _value_parses(head) or not _unit_tail_ok(tail):
            continue
        if lit_units.has_stop_word(tail, policy) or \
                not lit_units.unit_tail_charset_ok(tail):
            continue
        if re.search(r"[A-Za-z%\u00b5\u03bc\u00c5\u00b0]", tail) and \
                lit_units.parse_unit(tail, policy).display():
            return head, tail
    tail = _compact_unit_tail(s, policy)
    if tail:
        return tail[0], tail[1]
    return s, None


def _pm_with_units_on_both_sides(s, policy):
    """`20 °C ± 1 °C` / `10 mg/L +/- 2 mg/L` -> (`20 ± 1`, `°C`)."""
    m = _PM_SPLIT.search(s)
    if not m:
        return None
    left, right = s[:m.start()].strip(), s[m.end():].strip()
    lh, lu = _strip_numeric_unit_suffix(left, policy)
    rh, ru = _strip_numeric_unit_suffix(right, policy)
    if not lu or not ru:
        return None
    pu_l = lit_units.parse_unit(lu, policy)
    pu_r = lit_units.parse_unit(ru, policy)
    if not pu_l.ok or not pu_r.ok or pu_l.key != pu_r.key:
        return None
    if not _value_parses(lh) or not _value_parses(rh):
        return None
    return "%s %s %s" % (lh, m.group(0), rh), lu


def _compact_unit_tail(s, policy):
    """`12.5mgL` / `10.2ugmL` / `25°C` / `10µg/m³` — value followed by a unit."""
    unit_start = "[A-Za-z\u00b5\u03bc%\u00c5\u00b0" + lit_units._SUP + "]"
    unit_body = r"[A-Za-z0-9\u00b5\u03bc/^.\-.%\u00b7\u00b0" + lit_units._SUP + "]*"
    m = re.match(r"^(.+?)(%s%s)" % (unit_start, unit_body)
                 + r"$", s)
    if not m:
        return None
    head, tail = m.group(1).strip(), m.group(2).strip()
    if not _value_ish(head) or not re.search(r"[A-Za-z%\u00b5\u03bc]", tail):
        return None
    expanded = lit_units.unit_from_compact_token(tail, policy)
    if expanded is None:
        return None
    return head, expanded


# ---------------------------------------------------------------------------
# cell classification
# ---------------------------------------------------------------------------

def _range_split(text):
    """Return ``(left, right, separator)`` when ``text`` is an interval."""
    s = str(text).strip()
    # '-' between two signed numbers, not inside a scientific exponent
    for sep in ("\u2013", "\u2014", "~", "\u81f3", "\u5230"):
        if sep in s:
            i = s.index(sep)
            return s[:i].strip(), s[i + len(sep):].strip(), sep
    m = re.match(r"^(.*?)\s+to\s+(.*)$", s, re.I)
    if m:
        return m.group(1).strip(), m.group(2).strip(), "to"
    idx = _hyphen_separator_index(s)
    if idx is not None:
        return s[:idx].strip(), s[idx + 1:].strip(), "-"
    return None


def _hyphen_separator_index(s):
    """Index of a '-' that separates two numbers (never an exponent sign)."""
    for i, ch in enumerate(s):
        if ch != "-" or i == 0:
            continue
        before = s[:i].rstrip()
        after = s[i + 1:].lstrip()
        if not before or not after:
            continue
        if before[-1] in "eE" and before[:-1] and before[:-1][-1].isdigit():
            continue  # scientific exponent
        if after[:1] in "+-":
            continue
        if before[-1].isdigit() and after[:1].isdigit():
            # '2023-01-05' style: only treat as a range when the left side is a
            # plain number (digits + optional single decimal part)
            if re.fullmatch(r"[+-]?\d{1,3}(?:[ ,\u00a0]\d{3})*(?:[.,]\d+)?", before):
                return i
    return None


def cell_kind(fspec, policy):
    fspec = fspec or {}
    return str(fspec.get("type", "")).lower()


def sentinel_set(fspec):
    s = set(DEFAULT_SENTINELS)
    for item in (fspec.get("invalid_sentinels") or fspec.get("sentinels") or []):
        try:
            s.add(float(item))
        except (TypeError, ValueError):
            continue
    return s


def parse_cell(token, fspec=None, policy=None, default_unit=None):
    """Classify one cell. Returns a dict; never raises."""
    fspec = fspec or {}
    policy = policy or {}
    out = {
        "raw": token, "kind": "text", "value": None, "bounds": None, "unit": None,
        "unit_source": None, "flags": [], "notes": [], "precision": None,
        "components": None,
    }
    text, notes = lit_codec.clean_cell(token, policy)
    out["notes"].extend(notes)
    if token is None:
        out.update(kind="missing", flags=["missing_null"])
        return out
    if isinstance(token, (int, float)) and not isinstance(token, bool):
        out.update(kind="number", value=float(token), precision=0,
                   flags=["native_number"])
        if default_unit:
            out["unit"], out["unit_source"] = default_unit, "declared"
        return out
    if text is None or str(text).strip() == "":
        out.update(kind="missing", flags=["missing_blank"])
        return out
    s = str(text).strip()
    ftype = cell_kind(fspec, policy)
    type_is_text = ftype in ("text", "string", "str", "category", "categorical",
                             "label", "enum")
    core, unit_ready, unit_src = extract_unit(
        s, policy, fspec.get("unit") or default_unit)
    low = str(core).strip().lower()
    if low in MISSING_TOKENS:
        out.update(kind="missing", flags=["missing_marker"])
        return out
    if not type_is_text:
        if low in NOT_DETECTED_TOKENS:
            out.update(kind="not_detected", flags=["not_detected_token"])
            return out
        if low in BELOW_WORDS:
            out.update(kind="below_lod", flags=["below_lod_word"])
            return out
        if low in OVER_WORDS:
            out.update(kind="over_range", flags=["over_range_word"])
            return out

    if ftype in ("datetime", "date", "time", "timestamp"):
        val, meta = parse_datetime(s, fspec.get("date_format"))
        out["flags"].extend(meta["flags"])
        if val is not None:
            out.update(kind="datetime", value=val)
        else:
            out.update(kind="unparseable",
                       flags=out["flags"] + ["declared_datetime_unparseable"])
        return out

    if ftype in ("boolean", "bool"):
        if low in TRUE_TOKENS:
            out.update(kind="boolean", value=True)
            return out
        if low in FALSE_TOKENS:
            out.update(kind="boolean", value=False)
            return out

    if type_is_text:
        val, meta = parse_number(s, fspec.get("decimal_separator"),
                                 fspec.get("thousands_separator"))
        if val is not None:
            out.update(kind="number", value=val, precision=decimals_of(s),
                       flags=list(meta["flags"]))
            if fspec.get("unit") or default_unit:
                out["unit"] = fspec.get("unit") or default_unit
                out["unit_source"] = "declared"
            return out
        out.update(kind="text", value=s)
        return out

    value_text, unit_text, unit_source = core, unit_ready, unit_src
    out["unit"], out["unit_source"] = unit_text, unit_source
    if unit_text is None:
        out["unit"] = fspec.get("unit") or default_unit
        out["unit_source"] = "declared" if out["unit"] else None

    verdict = _parse_value_part(value_text, fspec, policy)
    out.update(verdict)
    if out.get("unit") is None and out.get("unit_from_value"):
        out["unit"] = out.pop("unit_from_value")
        out["unit_source"] = "cell"

    if out["kind"] == "unparseable" and not type_is_text:
        # last chance: a range in a non-numeric field is still an interval (R09)
        rng = _range_split(s)
        if rng:
            out["kind"] = "range"
            out["flags"].append("range_text_field")
            out["components"] = [rng[0], rng[1]]
    if out["kind"] in ("unparseable", "text") and ftype in (
            "number", "integer", "int", "float", "numeric") \
            and out["kind"] == "unparseable":
        out["flags"].append("declared_numeric_but_unparseable")
    if out["kind"] == "unparseable" and ftype in ("", "text", "string", "str"):
        out.update(kind="text", value=s, unit=None, unit_source=None)
    if out["kind"] == "text" and low in TRUE_TOKENS | FALSE_TOKENS:
        out["kind"] = "boolean"
        out["value"] = low in TRUE_TOKENS
    return out


def _parse_value_part(value_text, fspec, policy):
    """Classify the value part (unit already removed)."""
    res = {"kind": "text", "value": str(value_text), "bounds": None,
           "precision": None, "components": None, "unit_from_value": None}
    s = str(value_text).strip()
    if s == "":
        res["kind"] = "missing"
        return res
    low = s.lower()
    if low in MISSING_TOKENS:
        res["kind"] = "missing"
        return res
    # censoring qualifier
    for pref in BELOW_PREFIX:
        if s.startswith(pref):
            inner = s[len(pref):].strip()
            val, meta = parse_number(inner, fspec.get("decimal_separator"),
                                     fspec.get("thousands_separator"))
            res["kind"] = "below_lod"
            res["value"] = val
            res["bounds"] = {"operator": "<", "value": val}
            res["precision"] = decimals_of(inner) if val is not None else None
            res["flags"] = list(meta["flags"]) + ["below_lod_qualified"]
            return res
    for pref in OVER_PREFIX:
        if s.startswith(pref):
            inner = s[len(pref):].strip()
            val, meta = parse_number(inner, fspec.get("decimal_separator"),
                                     fspec.get("thousands_separator"))
            res["kind"] = "over_range"
            res["value"] = val
            res["bounds"] = {"operator": ">", "value": val}
            res["precision"] = decimals_of(inner) if val is not None else None
            res["flags"] = list(meta["flags"]) + ["over_range_qualified"]
            return res
    # value ± uncertainty
    if _PM_SPLIT.search(s):
        left, right = _PM_SPLIT.split(s, 1)
        v, m1 = parse_number(left, fspec.get("decimal_separator"),
                             fspec.get("thousands_separator"))
        u, m2 = parse_number(right, fspec.get("decimal_separator"),
                             fspec.get("thousands_separator"))
        if v is not None:
            lo = (v - u) if u is not None else None
            hi = (v + u) if u is not None else None
            res.update(kind="pm", value=v, uncertainty=u, bounds=[lo, hi],
                       precision=decimals_of(left),
                       components=[left.strip(), right.strip()],
                       flags=list(m1["flags"]) + list(m2["flags"]) +
                       ["value_with_uncertainty"])
            return res
    # whole-token number first (so '-12.5' and '1.2E-3' are not split)
    val, meta = parse_number(s, fspec.get("decimal_separator"),
                             fspec.get("thousands_separator"))
    if val is None and meta.get("candidates"):
        res.update(kind="unclear_number", value=None,
                   candidates=meta["candidates"], precision=decimals_of(s),
                   flags=list(meta["flags"]))
        return res
    if val is not None:
        sentinels = sentinel_set(fspec)
        res["precision"] = decimals_of(s)
        res["flags"] = list(meta["flags"])
        if not meta.get("integral", True) or abs(val) >= 0:
            pass
        if val in sentinels:
            res.update(kind="invalid_sentinel", value=val,
                       flags=res["flags"] + ["dictionary_sentinel"])
            return res
        res.update(kind="number", value=val)
        lo, hi = fspec.get("min_allowed"), fspec.get("max_allowed")
        if lo is not None and val < lo:
            res["flags"].append("below_declared_min")
        if hi is not None and val > hi:
            res["flags"].append("above_declared_max")
        return res
    # interval
    rng = _range_split(s)
    if rng:
        left, right, sep = rng
        lv, m1 = parse_number(left, fspec.get("decimal_separator"),
                              fspec.get("thousands_separator"))
        hv, m2 = parse_number(right, fspec.get("decimal_separator"),
                              fspec.get("thousands_separator"))
        if lv is not None and hv is not None:
            res.update(kind="range", value=[lv, hv], bounds=[lv, hv],
                       precision=max(decimals_of(left), decimals_of(right)),
                       components=[left, right], separator=sep,
                       flags=list(m1["flags"]) + list(m2["flags"]) +
                       ["interval_value"])
            return res
        if lv is not None or hv is not None:
            res.update(kind="range", value=[lv, hv], bounds=[lv, hv],
                       precision=None, components=[left, right], separator=sep,
                       flags=["partial_range"] + list(m1["flags"]) + list(m2["flags"]))
            return res
    res["kind"] = "unparseable"
    return res
