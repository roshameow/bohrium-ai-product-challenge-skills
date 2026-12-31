#!/usr/bin/env python3
"""Shared helpers for the claim-source-binding-drafting Skill.

Pure standard library. This module **never** exits non-zero on its own and never
gates: callers print diagnostics and return 0.

It is the only place that knows how to load `resources/binding-policy.json` and
`resources/section-templates.json`, so every executed constant has one source.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re

POLICY_REL = "resources/binding-policy.json"
TEMPLATES_REL = "resources/section-templates.json"


def skill_root() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parent.parent


def load_json(path: pathlib.Path) -> dict:
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:                                     # noqa: BLE001
        return {}


def load_policy(root: pathlib.Path | None = None) -> dict:
    root = pathlib.Path(root) if root else skill_root()
    return load_json(root / POLICY_REL)


def load_templates(root: pathlib.Path | None = None) -> dict:
    root = pathlib.Path(root) if root else skill_root()
    return load_json(root / TEMPLATES_REL)


def sha256_file(path: pathlib.Path) -> str:
    try:
        return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()
    except Exception:                                     # noqa: BLE001
        return ""


def read_text(path: pathlib.Path) -> str:
    try:
        return pathlib.Path(path).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return pathlib.Path(path).read_text(encoding="utf-8", errors="replace")
    except Exception:                                     # noqa: BLE001
        return ""


SEVERITY_ORDER = ["S1", "S2", "S3", "S4"]


def severity_for(finding_type: str, criticality: str, policy: dict) -> str | None:
    matrix = policy.get("severity_matrix", {})
    row = matrix.get(finding_type)
    if not row:
        return None
    return row.get(criticality) or row.get("standard")


def severity_weight(level: str | None, policy: dict) -> int:
    if not level:
        return 0
    return int(policy.get("severity_levels", {}).get(level, {}).get("weight", 0))


def criticality_for(claim_role: str | None, policy: dict) -> str:
    roles = policy.get("critical_claim_roles", [])
    return "critical" if (claim_role or "") in roles else "standard"


# ---------------------------------------------------------------- text helpers

_SENT_SPLIT = re.compile(r"(?<=[。！？!?])|\n|(?<=[.;:])\s+")


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENT_SPLIT.split(text or "")]
    out: list[str] = []
    for p in parts:
        if not p:
            continue
        # keep very long fragments readable
        out.append(re.sub(r"\s+", " ", p).strip())
    return out


def paragraphs(text: str) -> list[str]:
    return [re.sub(r"\s+", " ", p).strip()
            for p in re.split(r"\n\s*\n", text or "") if p.strip()]


UNIT_SYMBOLS = (
    "%", "‰", "g/kg", "mg/kg", "ug/kg", "µg/kg", "g/L", "mg/L", "mg/mL", "mmol/L", "umol/L",
    "µmol/L", "mg/dL", "g/dL", "kPa", "mmHg", "kg", "lb", "cm", "mm", "um", "µm", "m", "mL",
    "uL", "µL", "L", "s", "min", "h", "d", "y", "K", "°C", "Pa", "Hz", "kg/ha", "t/ha",
    "cells/mL", "copies/mL",
)

_NUM_RE = re.compile(r"[-+\u2212]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
_UNIT_RE = re.compile(r"(?:[%‰]|(?:[a-zA-Zµμ°][a-zA-Zµμ°/^·\-]*(?:[+\-]?\d+)?))")
_UNIT_PUNCT = ("/", "^", "·", "°", "%", "‰", "µ", "μ")


def _looks_like_unit(candidate: str) -> bool:
    """Only accept a real unit symbol, not an arbitrary short English word.

    Scientific prose often has a licensed number followed by a connector such as
    "at", "in", "over" or "plots"; treating those as units breaks N04 licensing
    when the material and draft use different filler words.
    """
    return (candidate in UNIT_SYMBOLS
            or re.fullmatch(r'[kKMGTmnuµμ]?(?:Hz|Pa|W|V|A|J|N|F|s|m|g|L|T|Ω)',candidate) is not None
            or any(ch in candidate for ch in _UNIT_PUNCT)
            or candidate[-1:].isdigit())


def extract_numbers(text: str) -> list[dict]:
    out: list[dict] = []
    consumed = 0
    for m in _NUM_RE.finditer(text or ""):
        if m.start()<consumed:continue
        raw = m.group(0).replace("\u2212", "-")
        try:
            value = float(raw)
        except ValueError:
            continue
        tail = (text or "")[m.end():m.end() + 12]
        um = _UNIT_RE.match(tail.lstrip()) if tail else None
        unit = ""
        if um:
            candidate = um.group(0)
            if _looks_like_unit(candidate):
                unit = candidate
                consumed = m.end() + len(tail)-len(tail.lstrip()) + len(candidate)
        ctx = re.sub(r"\s+", " ", (text or "")[max(0, m.start() - 30):m.end() + 30])
        out.append({"raw": raw, "value": value, "unit": unit, "context": ctx,
                    "start": m.start(), "end": m.end()})
    return out


def number_key(value: float, unit: str = "") -> str:
    txt = ("%.10g" % value)
    return f"{txt}{(' ' + unit) if unit else ''}".strip()


def citation_markers(text: str, policy: dict) -> list[dict]:
    pats = policy.get("patterns", {})
    out: list[dict] = []
    for key in ("citation_bracket", "citation_numeric_bracket_full", "citation_author_year"):
        pat = pats.get(key)
        if not pat:
            continue
        try:
            rx = re.compile(pat, re.IGNORECASE)
        except re.error:
            continue
        for m in rx.finditer(text or ""):
            out.append({"kind": key, "marker": m.group(0), "start": m.start(),
                        "context": re.sub(r"\s+", " ", (text or "")[max(0, m.start() - 50):m.end() + 50])})
    return out


def has_any(text: str, needles: list[str]) -> bool:
    low = (text or "").lower()
    return any(n.lower() in low for n in needles)


CJK = re.compile(r"[\u4e00-\u9fff]")


def tokens_for_overlap(text: str) -> set[str]:
    """Language-agnostic overlap units: CJK bigrams + latin words."""
    low = (text or "").lower()
    out: set[str] = set()
    for w in re.findall(r"[a-z][a-z0-9]{2,}", low):
        out.add(w)
    cjk = "".join(CJK.findall(low))
    for i in range(len(cjk) - 1):
        out.add(cjk[i:i + 2])
    return out


def locator_of(text: str, needle: str, path: str = "", line: int | None = None) -> dict:
    return {"path": path, "line": line, "snippet": re.sub(r"\s+", " ", (needle or "")[:160])}


def quote_in(needle: str, haystack: str) -> bool:
    a = re.sub(r"\s+", " ", (needle or "").strip())
    b = re.sub(r"\s+", " ", haystack or "")
    if not a:
        return False
    if a in b:
        return True
    core = re.sub(r"[，。；、,.;:()（）\[\]「」\"']", "", a)
    if len(core) >= 6 and core in re.sub(r"[，。；、,.;:()（）\[\]\"']", "", b):
        return True
    return False


def norm(text: str) -> str:
    return re.sub(r"\s+", "", (text or "").lower())


def norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def claim_role_of(text: str, ledger: dict) -> str | None:
    """Derive the claim_role that licenses the numbers in this sentence.

    Used for severity criticality: a sentence whose numbers come from a
    main_conclusion / primary_result / negative_primary item is `critical`,
    everything else is `standard`. Deterministic and published.
    """
    nums = extract_numbers(text)
    found: list[str] = []
    for item in (ledger or {}).get("items", []):
        role = item.get("claim_role")
        if not role:
            continue
        for n in nums:
            for ln in item.get("numbers", []):
                if ln.get("raw") == n["raw"]:
                    found.append(role)
                    break
                try:
                    if ((ln.get("unit") or "") == (n["unit"] or "")
                            and abs(float(ln.get("value")) - n["value"]) <= 1e-9):
                        found.append(role)
                        break
                except (TypeError, ValueError):
                    continue
    for role in ("main_conclusion", "primary_result", "negative_primary"):
        if role in found:
            return role
    return None


def severity_of(finding_type: str, claim_role: str | None, policy: dict) -> str | None:
    return severity_for(finding_type, criticality_for(claim_role, policy), policy)


def matched_items(text: str, ledger: dict) -> list[dict]:
    """Ledger items whose numbers or token signature match this sentence."""
    nums = extract_numbers(text)
    out: list[dict] = []
    for item in (ledger or {}).get("items", []):
        hit = False
        for n in nums:
            for ln in item.get("numbers", []):
                if ln.get("raw") == n["raw"]:
                    hit = True
                    break
                try:
                    if ((ln.get("unit") or "") == (n["unit"] or "")
                            and abs(float(ln.get("value")) - n["value"]) <= 1e-9):
                        hit = True
                        break
                except (TypeError, ValueError):
                    continue
            if hit:
                break
        if not hit and len(tokens_for_overlap(text)
                           & tokens_for_overlap(item.get("text", ""))) >= 3:
            hit = True
        if hit:
            out.append(item)
    return out
