#!/usr/bin/env python3
"""Shared helpers for the paper-to-academic-deck ledger.

Pure standard library. Advisory only: nothing here raises to reject a valid input,
and no wall-clock timestamp ever enters a deterministic output.

Determinism: every JSON written by this module is sorted-key, UTF-8, no timestamp.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Iterable

sys_dont_write_bytecode = True  # documented flag, kept for clarity

PKG_ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = PKG_ROOT / "resources" / "deck-policy.json"

CJK_RE = re.compile(
    r"[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]"
)
WS_RE = re.compile(r"\s+")
NUM_RE = re.compile(r"[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?")
UNIT_RE = re.compile(
    r"(?:%|‰|±|mm|cm|m|km|nm|µm|um|kg|g|mg|µg|ug|ng|L|mL|µL|dL|mol|mmol|nmol|M|mM|µM|uM|"
    r"°C|K|Pa|kPa|MPa|bar|Hz|kHz|MHz|GHz|eV|keV|MeV|GeV|V|mV|A|mA|W|kW|mW|J|kJ|s|ms|µs|us|ns|"
    r"min|h|d|yr|years|GB|MB|kB|B|bit|bits|g/L|mg/dL|mmol/L|mAU|AU|a\.u\.|rpm|r\.p\.m\.|"
    r"mmHg|cmH2O|ppm|ppb|dB|dBm|Da|kDa|bp|kb|Mb|GB|FPS|fps|TFLOPS|GFLOPS|flops|%RH)",
    re.UNICODE,
)


# ---------------------------------------------------------------- policy / io

def load_policy(path: Path | None = None) -> dict[str, Any]:
    return json.loads((path or POLICY_PATH).read_text(encoding="utf-8"))


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, value: Any, sort_keys: bool = True) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, indent=2, ensure_ascii=False, sort_keys=sort_keys, default=str)
    p.write_text(text + "\n", encoding="utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def input_signature(items: Iterable[tuple[str, bytes]]) -> str:
    """Deterministic run id: sha256 over 'name\\0bytes' pairs. No wall clock."""
    h = hashlib.sha256()
    for name, data in sorted(items):
        h.update(name.encode("utf-8", "replace"))
        h.update(b"\0")
        h.update(data)
        h.update(b"\0")
    return h.hexdigest()


# ---------------------------------------------------------------- text utils

def normalize_ws(text: str) -> str:
    return WS_RE.sub(" ", (text or "").replace("\u00a0", " ")).strip()


def flatten_text(text: str) -> str:
    """Map line breaks to spaces with a 1:1 offset mapping (same length)."""
    return (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\n", " ")


def has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text or ""))


def detect_language(*texts: str) -> str:
    joined = " ".join(t or "" for t in texts)
    cjk = len(CJK_RE.findall(joined))
    latin = sum(1 for c in joined if "a" <= c.lower() <= "z")
    if cjk and latin:
        if cjk >= 0.15 * max(latin, 1):
            return "mixed"
        return "en"
    if cjk:
        return "zh"
    if latin:
        return "en"
    return "unknown"


def char_len(text: str) -> int:
    return len(text or "")


def word_overlap_ratio(a: str, b: str) -> float:
    """|intersection| / |a| of 3-gram character shingles (CJK-safe)."""
    ta = set(_shingles(a, 3))
    tb = set(_shingles(b, 3))
    if not ta:
        return 0.0
    return round(len(ta & tb) / len(ta), 4)


def _shingles(text: str, n: int) -> list[str]:
    t = normalize_ws(text).casefold()
    if len(t) <= n:
        return [t] if t else []
    return [t[i : i + n] for i in range(len(t) - n + 1)]


def content_tokens(text: str) -> list[str]:
    """Rough content tokens: CJK bigrams + latin/digit runs."""
    t = normalize_ws(text)
    out: list[str] = []
    for run in re.findall(r"[A-Za-z0-9°.%+\-]{2,}", t):
        out.append(run.casefold())
    cjk_runs = CJK_RE.findall(t)
    # bigrams over contiguous CJK
    cur = ""
    for ch in t:
        if CJK_RE.match(ch):
            cur += ch
        else:
            if len(cur) >= 2:
                out += [cur[i : i + 2] for i in range(len(cur) - 1)]
            cur = ""
    if len(cur) >= 2:
        out += [cur[i : i + 2] for i in range(len(cur) - 1)]
    return out


def extract_numbers(text: str) -> list[dict[str, Any]]:
    """Numbers with trailing unit token and a short context window."""
    flat = flatten_text(text)
    rows: list[dict[str, Any]] = []
    for m in NUM_RE.finditer(flat):
        start, end = m.start(), m.end()
        window = flat[max(0, start - 40) : min(len(flat), end + 20)]
        num = m.group(0)
        tail = flat[end : min(len(flat), end + 6)]
        unit = ""
        um = re.match(r"\s*((?:m/s|km/h|" + UNIT_RE.pattern + r"))(?![A-Za-z/])", tail, re.UNICODE)
        if um:
            unit = um.group(1)
        rows.append({"value": num, "unit": unit, "context": window.strip()})
    return rows


def normalize_number(value: str) -> str:
    v = (value or "").strip()
    v = v.replace(",", "").replace("−", "-").replace("–", "-")
    try:
        f = float(v)
    except Exception:
        return v
    if abs(f - round(f)) < 1e-9 and abs(f) < 1e12:
        return str(int(round(f)))
    return ("%.6f" % f).rstrip("0").rstrip(".")


def fold_text(text: str) -> str:
    """Aggressive fold for quote relocation: NFKC, casefold, whitespace collapse."""
    t = unicodedata.normalize("NFKC", text or "").casefold()
    return normalize_ws(t)


def find_quote(pages: list[dict[str, Any]], quote: str, locator: str, policy: dict[str, Any]) -> dict[str, Any]:
    """Independently relocate a verbatim quote inside the source it cites.

    pages: [{"page": int, "text": str, "extraction": str}] with raw page text.
    Returns a verification record with state / found_page / offset / credit / basis.
    """
    ev = policy["evidence_rules"]
    th = policy["thresholds"]
    qmin = th["quote_min_chars"]
    q = normalize_ws(quote)
    rec: dict[str, Any] = {
        "quote": quote, "quote_norm_chars": len(q), "locator": locator,
        "state": "not_checked", "found_page": None, "match": "none",
        "basis": {}, "credit": 0.0,
    }
    if not pages or all((p.get("extraction") in {"missing", "requires_ocr"} and not p.get("text")) for p in pages):
        rec["state"] = "not_checked"
        rec["basis"] = {"field": "material", "offending_value": "no_text_layer", "limit": "text_extracted=true"}
        return rec
    if len(q) < qmin:
        rec["state"] = "unverifiable"
        rec["basis"] = {"field": "quote_min_chars", "offending_value": len(q), "limit": qmin, "limit_key": "quote_min_chars"}
        return rec

    q_fold = fold_text(q)
    cited = _cited_pages(locator, len(pages))
    hit_any = None
    hit_cited = None
    for p in pages:
        if not p.get("text"):
            continue
        doc = fold_text(p["text"])
        if q_fold and q_fold in doc:
            off = doc.find(q_fold)
            if hit_any is None:
                hit_any = (p["page"], off)
            if not cited or p["page"] in cited:
                hit_cited = (p["page"], off)
                break
    if hit_cited:
        rec.update({"state": "verified", "found_page": hit_cited[0], "match": "verbatim_in_cited_location",
                    "credit": ev["verification_credit"]["verified"],
                    "basis": {"field": "quote", "offending_value": "found", "limit": "verbatim slice of cited page"}})
    elif hit_any:
        rec.update({"state": "verified_moved", "found_page": hit_any[0], "match": "verbatim_but_other_page",
                    "credit": ev["verification_credit"]["verified_moved"],
                    "basis": {"field": "locator", "offending_value": f"quote found on page {hit_any[0]}, cited {locator}",
                              "limit": "quote must sit in the cited location"}})
    else:
        rec.update({"state": "not_found", "match": "not_in_any_page", "credit": 0.0,
                    "basis": {"field": "quote", "offending_value": "not_found_in_source",
                              "limit": "quote must be a real slice of the source"}})
    return rec


def _cited_pages(locator: str, n_pages: int) -> set[int]:
    """Best-effort page numbers named by a locator string (no range filter)."""
    out: set[int] = set()
    for m in re.finditer(r"(?:page|pages|p\.|pp\.|第)\s*([0-9]{1,3})", locator or "", re.IGNORECASE):
        try:
            out.add(int(m.group(1)))
        except Exception:
            pass
    for m in re.finditer(r"([0-9]{1,3})\s*(?:页)", locator or ""):
        try:
            out.add(int(m.group(1)))
        except Exception:
            pass
    return out


def make_basis(field: str, value: Any, limit: Any, limit_key: str | None = None) -> dict[str, Any]:
    """Every executed threshold carries an attributed basis (rule A18)."""
    b = {"field": field, "offending_value": value, "limit": limit}
    if limit_key:
        b["limit_key"] = limit_key
    return b


def worst_status(statuses: Iterable[str], order: tuple[str, ...] = ("missing", "partial", "not_applicable", "pass")) -> str:
    s = list(statuses)
    if not s:
        return "not_applicable"
    for candidate in order:
        if candidate in s:
            return candidate
    return "pass"


def safe_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._\-]+", "_", (name or "artifact").strip()) or "artifact"


def now_iso_placeholder(signature: str) -> str:
    """Deterministic stand-in for a timestamp: never a wall clock."""
    return "sig-" + signature[:16]
