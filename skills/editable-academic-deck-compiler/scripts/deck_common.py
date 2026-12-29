#!/usr/bin/env python3
"""deck_common.py -- shared, deterministic helpers (policy, evidence, severity, grading).

Every threshold used here is read from resources/deck-policy.json; nothing is
hard-coded. Nothing in this module refuses an input: the functions return
diagnostics, and the CLI scripts always exit 0 (rule A06).
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
POLICY_PATH = ROOT / "resources" / "deck-policy.json"

DEFAULT_POLICY: dict = {}


def load_policy(path: str | pathlib.Path | None = None) -> dict:
    """Read the single constant source; never fails hard (falls back to {})."""
    target = pathlib.Path(path) if path else POLICY_PATH
    try:
        policy = json.loads(target.read_text(encoding="utf-8"))
    except Exception:                                    # noqa: BLE001
        return {"thresholds": {}, "schema": "unreadable", "note_zh": str(target)}
    policy.setdefault("thresholds", {})
    return policy


def policy_sha256(path: str | pathlib.Path | None = None) -> str:
    target = pathlib.Path(path) if path else POLICY_PATH
    try:
        return hashlib.sha256(target.read_bytes()).hexdigest()
    except Exception:                                    # noqa: BLE001
        return "unavailable"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | pathlib.Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: str | pathlib.Path, payload) -> None:
    """Deterministic JSON: sorted keys, no timestamps, 1-space indent, trailing \\n."""
    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True)
    target.write_text(text + "\n", encoding="utf-8")


def read_json(path: str | pathlib.Path, default=None):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:                                    # noqa: BLE001
        return default


def normalise_ws(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip()


def locate_quote(text: str, quote: str) -> dict:
    """Whitespace-normalised containment check -- the independent re-verification."""
    haystack = normalise_ws(text)
    needle = normalise_ws(quote)
    if not needle:
        return {"state": "unverifiable", "index": -1, "reason": "empty quote"}
    index = haystack.find(needle)
    if index < 0:
        return {"state": "not_found", "index": -1, "reason": "quote not present in cited scope"}
    return {"state": "verified", "index": index,
            "reason": "verbatim slice found at the cited scope"}


def quote_check(quote: str, scope_text: str, full_text: str, policy: dict) -> dict:
    """Three-state evidence semantics, with the tier ceiling applied (rule A04/A05).

    verified     -- quote is a verbatim slice inside the cited scope
    misplaced    -- quote exists in the material but outside the cited scope
    not_found    -- quote is nowhere in the material (fabricated or paraphrased)
    unverifiable -- too short to check, or the scope has no text
    """
    limits = policy.get("thresholds", {})
    minimum = int(limits.get("quote_min_chars", 24))
    maximum = int(limits.get("quote_max_chars", 320))
    quote_norm = normalise_ws(quote)
    if len(quote_norm) < minimum:
        return {"state": "unverifiable", "reason": "quote shorter than quote_min_chars",
                "basis": {"field": "quote", "value": len(quote_norm), "limit": minimum}}
    if len(quote_norm) > maximum:
        quote_norm = quote_norm[:maximum]
    if not normalise_ws(scope_text):
        return {"state": "unverifiable", "reason": "cited scope carries no text"}
    in_scope = locate_quote(scope_text, quote_norm)
    if in_scope["state"] == "verified":
        return {"state": "verified", "in_scope": True, "reason": in_scope["reason"]}
    in_material = locate_quote(full_text, quote_norm) if full_text else {"state": "not_found"}
    if in_material["state"] == "verified":
        return {"state": "misplaced", "in_scope": False, "reason": in_material["reason"],
                "note_zh": "片段真实存在于材料中，但不在被引位置；该判定封顶为待复核（规则 A05）"}
    return {"state": "not_found", "in_scope": False,
            "reason": "quote is not a verbatim slice of the material"}


def _sentence_boundary_after(text: str, pos: int) -> bool:
    """True if a sentence ends at text[pos-1], keeping decimal points intact."""
    if pos <= 0:
        return False
    char = text[pos - 1]
    if char in "。！？\n;!?":
        return True
    if char == ".":
        nxt = text[pos] if pos < len(text) else ""
        return not nxt.isdigit()      # 5.4% is not a sentence boundary
    if char == " ":
        return True
    return False


_QUANTITY = re.compile(r'(?:[<>≤≥]=?\s*)?[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
                       r'(?:[eE][+−-]?\d+|\s*×\s*10(?:\^[+−-]?\d+|[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+))?'
                       r'(?:\s*(?:[%％‰]|°[CF]|[A-Za-zµμ]+(?:/[A-Za-z]+)?))?')


def clip_text(text: str, maximum: int) -> str:
    """Trim without presenting a different measurement or part of a number."""
    if maximum<=0:return ''
    if len(text)<=maximum:return text
    cut=maximum
    for m in re.finditer(r'[。！？\n;；]',text[:maximum]):
        if m.end()>=maximum//2:cut=m.end()
    for m in _QUANTITY.finditer(text):
        if m.start()>=cut:break
        if m.start()<cut<m.end():
            cut=m.start();break
    if 0<cut<len(text) and re.fullmatch('[A-Za-z]',text[cut-1]) and re.fullmatch('[A-Za-z]',text[cut]):
        while cut and re.fullmatch('[A-Za-z]',text[cut-1]):cut-=1
    return text[:cut].rstrip() or '…'


# A narrow contradiction check, never a source rewrite. Only compare adjacent
# percentages with an explicit pass/fail statement, not unrelated quantities.
_LIMIT=re.compile(r'(?<![.\d,，+−-])(?P<x>\d+(?:\.\d+)?)\s*[%％]\s*[,，]\s*'
                  r'(?P<negative>未能|不|未)?满足\s*'
                  r'(?P<before>低于|高于|不低于|不超过|小于|大于|至少|至多)?\s*'
                  r'(?P<limit>\d+(?:\.\d+)?)\s*[%％]\s*(?P<after>以下|以上)?')


def threshold_conflicts(text):
    from decimal import Decimal
    issues=[]
    for m in _LIMIT.finditer(text):
        if bool(m['before'])==bool(m['after']):continue
        x=Decimal(m['x']);bound=Decimal(m['limit']);op=m['before'] or m['after']
        if op in ('以下','以上') and x==bound:continue  # convention ambiguous
        expected={'低于':x<bound,'小于':x<bound,'以下':x<bound,'高于':x>bound,'大于':x>bound,
                  '以上':x>bound,'不超过':x<=bound,'至多':x<=bound,'不低于':x>=bound,'至少':x>=bound}[op]
        if expected==bool(m['negative']):issues.append(m.group(0))
    return issues


def slice_at(text: str, index: int, policy: dict) -> str:
    """Verbatim slice around a hit: whole sentences, quote_min_chars..quote_max_chars."""
    limits = policy.get("thresholds", {})
    minimum = int(limits.get("quote_min_chars", 24))
    maximum = int(limits.get("quote_max_chars", 320))
    index = max(0, min(index, len(text)))
    left = index
    while left > 0 and not _sentence_boundary_after(text, left):
        left -= 1
    right = index
    while right < len(text) and text[right] not in "。！？\n":
        if text[right] == ".":
            nxt = text[right + 1] if right + 1 < len(text) else ""
            prev = text[right - 1] if right > 0 else ""
            if not nxt.isdigit() and not prev.isdigit() and (not nxt or nxt.isspace()):
                break
        right += 1
    if right < len(text) and text[right] in "。！？\n":
        right += 1
    piece = text[left:right].strip()
    if len(piece) < minimum:
        piece = text[left:left + maximum].strip()
    if len(piece)>maximum and index-left>=maximum:
        left=max(left,index-maximum//2)
        for match in _QUANTITY.finditer(text):
            if match.start()<left<match.end():left=match.start();break
        piece=text[left:].strip()
    return clip_text(piece,maximum)


def derive_severity(policy: dict, finding_type: str, criticality: str,
                    confirmed: bool = True) -> dict:
    """severity = severity_matrix[finding_type][criticality] (derived, never free)."""
    matrix = policy.get("severity_matrix", {})
    row = matrix.get(finding_type)
    if isinstance(row, dict):
        value = row.get(criticality) or row.get("standard") or "none"
    else:
        value = "none"
    if not confirmed and value != "none":
        value = row.get("critical") if isinstance(row, dict) else value
    weight = policy.get("severity_levels", {}).get(value, {}).get("weight", 0)
    return {"severity": value, "severity_weight": weight, "severity_confirmed": confirmed,
            "derivation": "severity_matrix[%s][%s]" % (finding_type, criticality)}


def judgement_to_status(policy: dict, judgement: str) -> str:
    spec = policy.get("judgement_levels", {}).get(judgement)
    return spec.get("status") if isinstance(spec, dict) else "not_checked"


def grade_deck(policy: dict, rows: list[dict]) -> dict:
    """Two separate questions: how complete the review is, and what the deck verdict is."""
    statuses = policy.get("status_vocabulary", {})
    active = [r for r in rows if r.get("status") != "not_applicable"]
    decided = [r for r in active if r.get("status") in
               [s for s, spec in statuses.items() if spec.get("counted_in_coverage")]]
    per_surface: dict[str, dict] = {}
    for row in active:
        surface = row.get("surface") or "S7"
        bucket = per_surface.setdefault(surface, {"decided": 0, "counted": 0})
        bucket["counted"] += 1
        if row.get("status") in [s for s, spec in statuses.items()
                                 if spec.get("counted_in_coverage")]:
            bucket["decided"] += 1
    floors = policy.get("grades", {}).get("deck_completeness", {})
    dimension_floor = float(floors.get("dimension_coverage_floor", 0.5))
    overall_min = float(floors.get("overall_coverage_min", 0.5))
    for surface, bucket in per_surface.items():
        bucket["coverage"] = round(bucket["decided"] / bucket["counted"], 4) if bucket["counted"] else 0.0
        bucket["insufficient_evidence"] = bucket["coverage"] < dimension_floor
    coverage = round(len(decided) / len(active), 4) if active else 0.0
    weights = {"S1": 0, "S2": 0, "S3": 0, "S4": 0}
    for row in rows:
        severity = row.get("severity")
        if severity in weights and row.get("severity_confirmed", True):
            weights[severity] += 1
    if coverage < overall_min:
        verdict = "insufficient_evidence"
    elif weights["S1"]:
        verdict = "unsound"
    elif weights["S2"]:
        verdict = "major_revision"
    elif weights["S3"] or weights["S4"]:
        verdict = "minor_revision"
    else:
        verdict = "no_findings"
    finding_index = sum(policy.get("severity_levels", {}).get(s, {}).get("weight", 0) * n
                        for s, n in weights.items())
    return {"coverage": coverage, "decided": len(decided), "judgeable_rows": len(active),
            "not_applicable": len(rows) - len(active),
            "per_surface": per_surface, "severity_counts": weights, "finding_index": finding_index,
            "verdict": verdict, "verdict_for_the_review": "clean" if verdict == "no_findings" else "review",
            "note_zh": "review 是复查提示，绝不是拒答；弃权只降 coverage。"}


def contract_fields(case: dict, policy: dict) -> dict:
    """Required/extra root fields of result.json, taken from the case's own contract."""
    contract = case.get("output_contract") if isinstance(case, dict) else None
    required: list[str] = []
    strict = False
    extra: list[str] = []
    if isinstance(contract, list):
        required = [str(x) for x in contract]
    elif isinstance(contract, dict):
        if isinstance(contract.get("required"), list):
            required = [str(x) for x in contract["required"]]
        elif isinstance(contract.get("fields"), list):
            required = [str(x) for x in contract["fields"]]
        else:
            required = [k for k in contract.keys() if isinstance(contract.get(k), (str, bool, list, dict))]
        strict = bool(contract.get("strict"))
        extra = [str(x) for x in contract.get("extra") or []]
    if not required:
        required = list(policy.get("result_contract_default", []))
        extra = ["contract_conformance", "notes"]
    return {"required": required, "extra": extra, "strict": strict,
            "declared": contract,
            "missing": [], "unsatisfied": []}


def file_inventory(paths: list[str], roles: dict[str, str] | None = None) -> list[dict]:
    roles = roles or {}
    out = []
    for path in paths:
        if not path or not os.path.exists(path):
            out.append({"path": path, "role": roles.get(path, "unknown"), "exists": False,
                        "bytes": 0, "sha256": "", "extraction_quality": "missing"})
            continue
        size = os.path.getsize(path)
        out.append({"path": path, "role": roles.get(path, "unknown"), "exists": True,
                    "bytes": size, "sha256": sha256_file(path),
                    "extraction_quality": "native"})
    return out


def normalise_locator(locator: str) -> str:
    return normalise_ws(str(locator))


def page_of_locator(locator: str) -> int | None:
    match = re.search(r"(?:p\.|page|页)\s*(\d+)", str(locator))
    return int(match.group(1)) if match else None
