#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Structured unit parsing and lossless conversion (rules R11–R14).

A unit string becomes an *exponent vector* over physical families
(``length^1 volume^-1``) plus an accumulated linear factor and an optional
affine shift.  Two values are convertible when their vectors are equal and
neither needs a non-multiplicative offset, or when an explicit rule covers the
pair (temperature is affine; mg/L→ppm assumes a dilute aqueous matrix).

Published conventions (also listed in ``resources/unit-table.md`` and in the
policy key ``compact_unit_convention``) — nothing here is hidden:

* SI prefixes are folded into the factor and reported in the formula (R12).
* Micro variants (U+00B5 ``µ``, U+03BC ``μ``) are both read as ``u``.
* Unicode superscripts (``L⁻¹``), ``*``, ``.`` and ``·`` are separators.
* ``X Y-1`` / ``X.Y-1`` mean ``X/Y``.
* A **compact** letter run with no separator (``mgL``, ``ugmL``, ``mgkg``,
  ``uScm``) — the field-name/truncated-table convention — is read as a ratio:
  the first component is the numerator and the remaining components form the
  denominator.  A single known symbol is *not* touched, so ``mL`` stays
  milli-litre and ``mmHg`` stays one symbol.
* An unknown symbol is never guessed: the caller gets ``ok=False`` and keeps the
  original value (R14).
"""

from __future__ import annotations

import re
import unicodedata

MICRO = "\u00b5\u03bc"

_UNICODE_SUP = {
    "\u2070": "^0", "\u00b9": "^1", "\u00b2": "^2", "\u00b3": "^3",
    "\u2074": "^4", "\u2075": "^5", "\u2076": "^6", "\u2077": "^7",
    "\u2078": "^8", "\u2079": "^9", "\u207a": "^+", "\u207b": "^-",
}

_SPACE = "\u00a0\u2009\u202f\u3000\u2007\u2008\u200a\u2006\u2005\u2004\u2003\u2002"
_DASHES = "\u2013\u2014\u2212\u2012"
_MULT = "\u00b7\u2022\u2217\u00d7\u2024"

CENSOR_PREFIX = ("<", "\u2264", "<=", "\u226a", ">", "\u2265", ">=", "\u226b",
                 "\u2264", "\u2265")

# Words that appear in a *description* such as 'Nitrate (as N)' and would
# otherwise decompose into a legal-looking SI prefix + symbol ('as' -> atto +
# second).  A token in this list is accepted only when it is itself a published
# unit symbol (so '(in kg)' still reads as inch... no: only when the symbol
# table really lists it).
ENGLISH_STOP_WORDS = {"as", "of", "in", "to", "by", "for", "and", "or", "the",
                      "at", "on", "with", "from", "not", "measured", "detected",
                      "basis", "value", "unit", "units", "与", "为", "按", "以", "和"}


_SUP = "\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207a\u207b"
_UNIT_CHARSET = re.compile(r"^[A-Za-z0-9%\u00b5\u03bc\u00c5\u00b0/*^.!\-\u00b7 " + _SUP + r"]+$")


def unit_tail_charset_ok(tail):
    """A unit tail may only contain unit-ish characters (no punctuation)."""
    return bool(_UNIT_CHARSET.match(str(tail))) if tail else False


def has_stop_word(tail, policy):
    """True when a whitespace token is an English word that is not a unit."""
    symbols = policy.get("unit_symbols", {}) if policy else {}
    affines = policy.get("affine_units", {}) if policy else {}
    for tok in str(tail).split():
        low = tok.strip().lower()
        if low in ENGLISH_STOP_WORDS and tok not in symbols and tok not in affines:
            return True
    return False


# ---------------------------------------------------------------------------
# text normalisation
# ---------------------------------------------------------------------------

def _pre(s: str) -> str:
    out = []
    for ch in s:
        if ch in MICRO:
            out.append("u")
        elif ch == "\u00b0":
            out.append("\u00b0")
        elif ch in _UNICODE_SUP:
            out.append(_UNICODE_SUP[ch])
        elif ch in _DASHES:
            out.append("-")
        elif ch in _SPACE:
            out.append(" ")
        elif ch in _MULT:
            out.append(".")
        else:
            out.append(ch)
    return "".join(out)


def normalize_unit_text(raw) -> str:
    """Canonical *key* for a unit string (internal form, not a display value)."""
    if raw is None:
        return ""
    s = str(raw).strip()
    if not s:
        return ""
    s = _pre(s)
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("\u2030", "permille")
    s = re.sub(r"(?i)\bper\b", "/", s)
    s = s.replace("\u00b0C", "degC").replace("\u00b0F", "degF")
    s = s.replace("\u00b0", "")
    s = re.sub(r"(?:x|X|\*)\s*10\s*\^?\s*([+-]?\d+)", r"10^\1", s)
    s = re.sub(r"[eE]([+-]?\d+)\b", r"10^\1", s)
    s = s.replace(" ", "").replace("\u2215", "/")
    s = re.sub(r"\^(-|\+)\^", r"^\1", s)
    s = re.sub(r"\.{2,}", ".", s)
    return s.strip(".")


# ---------------------------------------------------------------------------
# tokenising
# ---------------------------------------------------------------------------

_NUM_ATOM = re.compile(r"(\d+)(?:\^?([+-]?\d+))?")
_SYM_ATOM = re.compile(r"([A-Za-z\u00c5%\u2030]+)(?:\^?([+-]?\d+)?)")


def _tokenize(expr: str):
    """Yield ``(symbol, exponent[int|None])`` atoms; digits stay with exponents."""
    out = []
    i, n = 0, len(expr)
    while i < n:
        ch = expr[i]
        if ch in "/.":
            i += 1
            continue
        if ch.isdigit():
            m = _NUM_ATOM.match(expr, i)
            num, exp = m.group(1), m.group(2)
            if num == "10" and exp is not None:
                out.append(("10", int(exp)))
            elif num == "1" and exp is None:
                out.append(("1", None))
            else:
                out.append(("__factor__" + num, None))
            i = m.end()
            continue
        m = _SYM_ATOM.match(expr, i)
        if not m:
            i += 1
            continue
        sym, exp = m.group(1), m.group(2)
        out.append((sym, int(exp) if exp not in (None, "", "+", "-") else None))
        i = m.end()
    return out


def _lookup(sym, symbols, affines, prefixes):
    """Return (family, factor, affine_or_None, prefix_or_None, extra_or_None)."""
    if sym in affines:
        a = affines[sym]
        return a["family"], 1.0, a, None, None
    if sym in symbols:
        s = symbols[sym]
        return (s["family"], float(s["factor"]), None, None,
                dict(s.get("extra") or {}) or None)
    if sym == "10":
        return "factor10", 1.0, None, None, None
    if sym.startswith("__factor__"):
        try:
            return "numeric_factor", float(sym[len("__factor__"):]), None, None, None
        except ValueError:
            return None
    for pfx in sorted(prefixes, key=len, reverse=True):
        if sym.startswith(pfx) and len(sym) > len(pfx):
            rest = sym[len(pfx):]
            if rest in affines:
                continue
            if rest in symbols:
                s = symbols[rest]
                return (s["family"], float(s["factor"]) * float(prefixes[pfx]),
                        None, pfx, dict(s.get("extra") or {}) or None)
    return None


def _segment(atom, symbols, affines, prefixes):
    """Greedy longest-match split of a concatenated run; ``None`` if impossible."""
    parts, i, n = [], 0, len(atom)
    while i < n:
        hit = None
        for j in range(n, i, -1):
            cand = atom[i:j]
            if _lookup(cand, symbols, affines, prefixes) is not None:
                hit = cand
                break
        if hit is None:
            return None
        parts.append(hit)
        i += len(hit)
    return parts if len(parts) > 1 else None


class ParsedUnit:
    """Structured parse of one unit string."""

    __slots__ = ("raw", "key", "ok", "num", "den", "factor", "affine",
                 "vector", "unknown", "prefix_used", "note", "compact")

    def __init__(self, raw):
        self.raw = raw
        self.key = normalize_unit_text(raw)
        self.ok = True
        self.num = []
        self.den = []
        self.factor = 1.0
        self.affine = None
        self.vector = {}
        self.unknown = []
        self.prefix_used = []
        self.note = None
        self.compact = False

    def signature(self):
        return ".".join(f"{f}^{e}" for f, e in sorted(self.vector.items()))

    def display(self):
        if not self.num and not self.den:
            return ""
        top = ".".join(s if e == 1 else f"{s}{e}" for s, e in self.num) or "1"
        if self.den:
            bot = ".".join(s if e == 1 else f"{s}{e}" for s, e in self.den)
            return f"{top}/{bot}"
        return top

    def to_dict(self):
        return {
            "raw": self.raw, "normalized": self.key, "canonical": self.display(),
            "ok": self.ok,
            "numerator": [{"symbol": s, "exponent": e} for s, e in self.num],
            "denominator": [{"symbol": s, "exponent": e} for s, e in self.den],
            "factor_to_base_kg_mol_s": self.factor,
            "signature": self.signature(),
            "unknown_symbols": list(self.unknown),
            "prefixes_folded": list(self.prefix_used),
            "affine": self.affine,
            "compact_ratio_convention": self.compact,
            "note": self.note,
        }


def parse_unit(raw, policy):
    """Parse a unit string. Never raises; unknown symbols set ``ok=False``."""
    pu = ParsedUnit(raw)
    if pu.key == "":
        pu.note = "dimensionless_blank"
        pu.vector = {"dimensionless": 1}
        return pu
    symbols = policy.get("unit_symbols", {})
    affines = policy.get("affine_units", {})
    prefixes = policy.get("si_prefixes", {})

    def add(sym, exp, exp_sign):
        found = _lookup(sym, symbols, affines, prefixes)
        if found is None:
            pu.ok = False
            pu.unknown.append(sym)
            return
        fam, factor, affine, pfx, extra = found
        total = exp * exp_sign
        pu.factor *= factor ** total
        if affine is not None:
            if pu.affine is not None and pu.affine is not affine:
                pu.ok = False
                pu.note = "multiple_affine_units"
            pu.affine = affine
        pu.vector[fam] = pu.vector.get(fam, 0) + total
        for xf, xe in (extra or {}).items():
            pu.vector[xf] = pu.vector.get(xf, 0) + xe * total
        if pfx:
            pu.prefix_used.append({"prefix": pfx, "symbol": sym,
                                   "exponent": total, "factor": prefixes[pfx]})
        if total >= 0:
            pu.num.append((sym, total))
        else:
            pu.den.append((sym, -total))

    for idx, part in enumerate(pu.key.split("/")):
        exp_sign = 1 if idx == 0 else -1
        for sub in part.split("."):
            if not sub:
                continue
            for sym, exp in _tokenize(sub):
                e = 1 if exp is None else exp
                if _lookup(sym, symbols, affines, prefixes) is not None:
                    add(sym, e, exp_sign)
                    continue
                seg = _segment(sym, symbols, affines, prefixes)
                if seg is None:
                    pu.ok = False
                    pu.unknown.append(sym)
                    continue
                # compact ratio convention: first component numerator,
                # remaining components denominator (exponent -1 by default,
                # -abs(exp) when the run carried an explicit exponent).
                pu.compact = True
                mag = abs(e)
                add(seg[0], 1, exp_sign)
                for extra in seg[1:]:
                    add(extra, mag, -exp_sign)
    pu.vector = {f: e for f, e in pu.vector.items() if e != 0}
    if not pu.vector:
        pu.vector = {"dimensionless": 1}
    return pu


# ---------------------------------------------------------------------------
# number / unit splitting inside a cell
# ---------------------------------------------------------------------------

_BRACKET_RE = re.compile(r"^(.*?)\s*[\(\[]\s*([^()\[\]]+?)\s*[\)\]]$")
_LATIN_TAIL_RE = re.compile(
    r"^(.*?)\s*([A-Za-z\u00c5\u00b0%\u2030\u00b5\u03bc]"
    r"[A-Za-z0-9\u00b5\u03bc/%^*.·\-\s]*)$")
_SCI_RE = re.compile(
    r"[+-]?\d+(?:[.,]\d+)?\s*[xX\u00d7*]\s*10\s*\^?\s*[+-]?\d+")


def looks_numeric(s) -> bool:
    s = str(s).strip()
    if not s:
        return False
    body = s
    for p in CENSOR_PREFIX:
        if body.startswith(p):
            body = body[len(p):].strip()
            break
    body = _pre(body)
    body = unicodedata.normalize("NFKC", body)
    if _SCI_RE.fullmatch(body):
        return True
    return bool(re.fullmatch(
        r"[+-]?(?:\d{1,3}(?:[ ,_']\d{3})+|\d+)(?:[.,]\d+)?(?:[eE][+-]?\d+)?",
        body.strip()))


def unit_from_compact_token(tok, policy):
    """Expand a concatenated field-name unit token ('mgL' -> 'mg/L')."""
    if tok is None:
        return None
    t = str(tok).strip()
    if not t:
        return None
    t = normalize_unit_text(t)
    if not t:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", t):
        return None          # a bare number is not a unit
    pu = parse_unit(t, policy)
    if pu.ok and not pu.compact:
        return t
    if "/" in t and pu.ok:
        return t
    if not pu.compact:
        return None
    return pu.display() or None


def _unitish(tail, policy):
    t = normalize_unit_text(tail)
    if not t:
        return False
    return parse_unit(t, policy).display() != "" and bool(re.search(r"[A-Za-z%]", t))


def split_value_unit(token, policy):
    """Split '12.5 mg/L' / '12.5 (mg/L)' / '1.2E2' into ``(value, unit|None)``."""
    if token is None:
        return None, None
    s = str(token).strip()
    if s == "":
        return s, None
    m = _BRACKET_RE.match(s)
    if m and looks_numeric(m.group(1)):
        return m.group(1).strip(), m.group(2).strip()
    if looks_numeric(s):
        return s, None
    m = _LATIN_TAIL_RE.match(s)
    if not m:
        return s, None
    head, tail = m.group(1).strip(), m.group(2).strip()
    if head == "" or not looks_numeric(head):
        return s, None
    if not _unitish(tail, policy):
        return s, None
    return head, tail


# ---------------------------------------------------------------------------
# conversion
# ---------------------------------------------------------------------------

def _canonical_dimension(pu):
    """Dimension key with area/volume expressed in powers of length.

    ``L`` is published as family ``volume`` (factor in m^3) while ``m3`` parses
    to ``length^3``; the two are the same physical dimension, so a plain
    signature comparison must not refuse ``mg/L -> mg/m3`` or ``M -> mol/m3``.
    """
    vec = {}
    for fam, exp in pu.vector.items():
        if fam == "volume":
            fam, exp = "length", exp * 3
        elif fam == "area":
            fam, exp = "length", exp * 2
        vec[fam] = vec.get(fam, 0) + exp
    return {f: e for f, e in vec.items() if e}


def _same_dimension(fp, tp):
    return (fp.signature() == tp.signature()
            or _canonical_dimension(fp) == _canonical_dimension(tp))


def _explicit(policy, from_key, to_key):
    norm = normalize_unit_text
    for rule in list(policy.get("_case_unit_rules") or []) + \
            list(policy.get("explicit_unit_conversions", [])):
        if norm(rule.get("from")) == norm(from_key) and \
                norm(rule.get("to")) == norm(to_key):
            return rule
    return None


def _n(x):
    if x is None:
        return "null"
    if isinstance(x, float):
        r = round(x, 15)
        return repr(int(r)) if r == int(r) and abs(r) < 1e15 else repr(r)
    return str(x)


def convert(value, from_unit, to_unit, policy, is_delta=False):
    """Convert one numeric value; returns a decision dict, never raises."""
    fp = from_unit if isinstance(from_unit, ParsedUnit) else parse_unit(from_unit, policy)
    tp = to_unit if isinstance(to_unit, ParsedUnit) else parse_unit(to_unit, policy)
    out = {"ok": False, "value": None, "factor": None, "offset": None,
           "formula": None, "exact": None, "signature_match": False,
           "verdict": "unsupported", "note": None,
           "from": fp.to_dict(), "to": tp.to_dict()}
    fk, tk = fp.key, tp.key
    if value is None:
        out["note"] = "no_value"
        return out
    if fk == tk and fp.ok:
        out.update(ok=True, value=value, factor=1.0, offset=0.0, exact=True,
                   verdict="converted", signature_match=True,
                   formula=f"{_n(value)} × 1 (same unit)")
        out["note"] = "identity"
        return out
    if not fp.ok:
        out["note"] = "from_unit_unparsed:" + ",".join(fp.unknown)
        return out
    if not tp.ok:
        out["note"] = "to_unit_unparsed:" + ",".join(tp.unknown)
        return out
    same = _same_dimension(fp, tp)
    out["signature_match"] = same
    # a case-declared or published explicit rule wins over the generic path:
    # the case may know a conventional printed factor (e.g. blood glucose 18)
    rule = _explicit(policy, fk, tk)
    if rule is not None:
        factor = float(rule["factor"])
        out.update(ok=True, value=value * factor, factor=factor, offset=0.0,
                   exact=bool(rule.get("exact", False)), verdict="converted")
        out["formula"] = f"{_n(value)} \u00d7 {_n(factor)}"
        out["note"] = "explicit_rule" + (f" (assumes: {rule['assumes']})"
                                         if rule.get("assumes") else "")
        return out
    if same and fp.affine is None and tp.affine is None:
        factor = fp.factor / tp.factor
        out.update(ok=True, value=value * factor, factor=factor, offset=0.0,
                   exact=True, verdict="converted")
        out["formula"] = f"{_n(value)} × ({_n(fp.factor)} / {_n(tp.factor)}) = {_n(value)} × {_n(factor)}"
        out["note"] = "same_dimension_linear"
        return out
    if fp.affine is not None or tp.affine is not None:
        if fp.affine is None or tp.affine is None:
            out["note"] = "affine_mismatch_unsupported"
            return out
        if is_delta:
            factor = fp.affine["scale"] / tp.affine["scale"]
            out.update(ok=True, value=value * factor, factor=factor, offset=0.0,
                       exact=True, verdict="converted")
            out["formula"] = f"{_n(value)} × {_n(factor)} (temperature difference)"
            out["note"] = "affine_delta"
            return out
        base = value * fp.affine["scale"] + fp.affine["shift"]
        val = (base - tp.affine["shift"]) / tp.affine["scale"]
        factor = fp.affine["scale"] / tp.affine["scale"]
        off = (fp.affine["shift"] - tp.affine["shift"]) / tp.affine["scale"]
        out.update(ok=True, value=val, factor=factor, offset=off, exact=True,
                   verdict="converted")
        out["formula"] = (f"({_n(value)} × {_n(fp.affine['scale'])} + "
                          f"{_n(fp.affine['shift'])}) → K → "
                          f"({tp.affine['to_base']})")
        out["note"] = "affine_absolute"
        return out
    rule = _explicit(policy, fk, tk)
    if rule is not None:
        factor = float(rule["factor"])
        out.update(ok=True, value=value * factor, factor=factor, offset=0.0,
                   exact=bool(rule.get("exact", False)), verdict="converted")
        out["formula"] = f"{_n(value)} × {_n(factor)}"
        out["note"] = "explicit_rule" + (f" (assumes: {rule['assumes']})"
                                         if rule.get("assumes") else "")
        return out
    rule = _explicit(policy, tk, fk)
    if rule is not None:
        factor = 1.0 / float(rule["factor"])
        out.update(ok=True, value=value * factor, factor=factor, offset=0.0,
                   exact=bool(rule.get("exact", False)), verdict="converted")
        out["formula"] = f"{_n(value)} × (1 / {_n(rule['factor'])})"
        out["note"] = "explicit_rule_reverse" + (f" (assumes: {rule['assumes']})"
                                                 if rule.get("assumes") else "")
        return out
    out["note"] = (f"dimension_mismatch({fp.signature()} vs {tp.signature()}): "
                   "a literal conversion cannot stand in for a scientific ruling")
    return out


def dimension_of(unit, policy):
    return parse_unit(unit, policy).signature()
