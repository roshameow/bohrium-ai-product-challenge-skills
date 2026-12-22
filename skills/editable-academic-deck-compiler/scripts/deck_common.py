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


def quote_check(quote: str, scope_text: str, full_text: str, policy: dict,
                structured_texts: list[str] | None = None) -> dict:
    """Three-state evidence semantics, with the tier ceiling applied (rule A04/A05).

    verified     -- quote is a verbatim slice inside the cited scope
    misplaced    -- quote exists in the material but outside the cited scope
    not_found    -- quote is nowhere in the material (fabricated or paraphrased)
    unverifiable -- too short to check, or the scope has no text

    `structured_texts` are the complete structured material units (table rows/headers,
    figure/table captions, headings) of this material. A quote that IS one of those
    complete units is a verbatim slice even when it is shorter than quote_min_chars,
    which is a prose-oriented threshold: a compact data row such as `linear,7,20,35.0`
    is a whole record of the material, not a truncated fragment (rule A17). Only exact,
    whitespace-normalised equality to a real unit qualifies, so the check stays strict.
    """
    limits = policy.get("thresholds", {})
    minimum = int(limits.get("quote_min_chars", 24))
    structured_min = int(limits.get("quote_min_chars_structured", 8))
    maximum = int(limits.get("quote_max_chars", 320))
    quote_norm = normalise_ws(quote)
    if len(quote_norm) < minimum:
        if len(quote_norm) >= structured_min and structured_texts:
            for unit_text in structured_texts:
                if normalise_ws(unit_text) != quote_norm:
                    continue
                if normalise_ws(scope_text) and quote_norm in normalise_ws(scope_text):
                    return {"state": "verified", "in_scope": True, "structured_exact": True,
                            "reason": ("quote is a complete structured material unit "
                                       "(table row / caption / heading), verified verbatim"),
                            "basis": {"field": "quote", "value": len(quote_norm),
                                      "limit": minimum,
                                      "limit_key": "quote_min_chars_structured",
                                      "structured_limit": structured_min}}
                if full_text and quote_norm in normalise_ws(full_text):
                    return {"state": "misplaced", "in_scope": False, "structured_exact": True,
                            "reason": "the structured unit exists in the material but not in the cited scope",
                            "note_zh": "片段真实存在于材料中，但不在被引位置；该判定封顶为待复核（规则 A05）"}
                return {"state": "not_found", "in_scope": False, "structured_exact": True,
                        "reason": "structured unit match is not present in the material scope"}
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


def slice_at(text: str, index: int, policy: dict) -> str:
    """Verbatim slice around a hit: whole sentences, quote_min_chars..quote_max_chars."""
    limits = policy.get("thresholds", {})
    minimum = int(limits.get("quote_min_chars", 24))
    maximum = int(limits.get("quote_max_chars", 320))
    index = max(0, min(index, len(text)))
    left = index
    while left > 0 and text[left - 1] not in "。！？\n.;!? ":
        left -= 1
    right = index
    while right < len(text) and text[right] not in "。！？\n":
        right += 1
    if right < len(text):
        right += 1
    piece = text[left:right].strip()
    if len(piece) < minimum:
        piece = text[left:left + maximum].strip()
    return piece[:maximum]


MATERIAL_MANIFEST_LIST_KEYS = ("materials", "files", "entries", "items", "manifest",
                               "sources", "assets", "resources", "documents")
MATERIAL_MANIFEST_SKIP_KEYS = ("schema", "version", "_illustrative_notice", "note", "note_zh",
                               "notes", "description", "case_id", "title", "title_zh",
                               "synthetic_notice", "output_contract")
MATERIAL_PATH_SUFFIXES = (".md", ".txt", ".pdf", ".csv", ".tsv", ".json", ".docx",
                          ".xlsx", ".png", ".jpg", ".jpeg", ".gif", ".bmp")


def material_manifest_shape(payload) -> str:
    """Name the shape an organizer manifest took, so the record stays inspectable."""
    if isinstance(payload, list):
        if payload and all(isinstance(x, str) for x in payload):
            return "path_list"
        if all(isinstance(x, dict) for x in payload):
            return "object_list"
        return "mixed_list"
    if isinstance(payload, dict):
        for key in MATERIAL_MANIFEST_LIST_KEYS:
            if isinstance(payload.get(key), list):
                return "%s_list" % key
        values = [v for k, v in payload.items() if k not in MATERIAL_MANIFEST_SKIP_KEYS]
        if values and all(isinstance(v, str) for v in values):
            return "role_to_path"
        if values and all(isinstance(v, dict) for v in values):
            return "role_to_object"
        return "object"
    return "unknown"


def normalise_material_manifest(payload) -> list[dict]:
    """Accept the plausible shapes an organizer material.json can take.

    Never guesses content: an entry contributes only {id, role, path, caption}. A shape
    this function does not understand yields [] (the extension walk then stands in),
    which is recorded -- not silently treated as "no material".
    """
    entries: list[dict] = []

    def push(role, path, caption="", ident=None) -> None:
        if not isinstance(path, str) or not path.strip():
            return
        entries.append({"id": str(ident or ""), "role": str(role or ""),
                        "path": path.strip(), "caption": str(caption or "")})

    def from_item(index: int, item) -> None:
        if isinstance(item, str):
            push("", item, "", "M%d" % (index + 1))
            return
        if not isinstance(item, dict):
            return
        push(item.get("role") or item.get("kind") or item.get("type") or "",
             item.get("path") or item.get("file") or item.get("filename") or
             item.get("name") or item.get("locator") or "",
             item.get("caption") or item.get("title") or item.get("label") or "",
             item.get("id") or item.get("material_id") or item.get("key") or ("M%d" % (index + 1)))

    if isinstance(payload, list):
        for index, item in enumerate(payload):
            from_item(index, item)
        return entries
    if isinstance(payload, dict):
        for key in MATERIAL_MANIFEST_LIST_KEYS:
            if isinstance(payload.get(key), list):
                return normalise_material_manifest(payload[key])
        for key, value in payload.items():
            if key in MATERIAL_MANIFEST_SKIP_KEYS:
                continue
            if isinstance(value, str):
                if value.lower().endswith(MATERIAL_PATH_SUFFIXES):
                    push(key, value)
                else:
                    push("", value, "", key)
            elif isinstance(value, dict):
                path = (value.get("path") or value.get("file") or value.get("filename")
                        or value.get("name") or value.get("locator"))
                if isinstance(path, str):
                    push(value.get("role") or value.get("kind") or key, path,
                         value.get("caption") or value.get("title") or value.get("label") or "",
                         value.get("id") or key)
                else:
                    for sub_key, sub_path in value.items():
                        if isinstance(sub_path, str):
                            push(sub_key, sub_path)
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    from_item(index, item)
    return entries


def resolve_material_manifest(input_dir: pathlib.Path, case: dict,
                              policy: dict | None = None) -> dict:
    """Find and read the declared material manifest (rule A17), without guessing.

    Order: the name published in the policy (`material.json`) -> any manifest name the
    case itself declares -> the case's own `materials` list. The returned record always
    says whether a manifest was found and which shape it had.
    """
    policy = policy or {}
    manifest_spec = policy.get("material_manifest") or {}
    names = [str(manifest_spec.get("file_name") or "material.json")] + \
            [str(n) for n in (manifest_spec.get("file_names") or [])]
    case_declared = case.get("material_manifest") if isinstance(case, dict) else None
    if isinstance(case_declared, str) and case_declared:
        names.insert(0, case_declared)
    case_materials = case.get("materials") if isinstance(case, dict) else None
    if isinstance(case_materials, str) and case_materials.endswith(".json"):
        names.insert(0, case_materials)
    for name in names:
        candidate = pathlib.Path(name)
        path = candidate if candidate.is_absolute() else (input_dir / candidate)
        if not path.is_file():
            continue
        payload = read_json(path, None)
        if payload is None:
            continue
        entries = normalise_material_manifest(payload)
        return {"source": str(path), "exists": True, "shape": material_manifest_shape(payload),
                "entries": entries, "unparsed": bool(not entries)}
    if isinstance(case_materials, list) and case_materials:
        entries = normalise_material_manifest(case_materials)
        return {"source": "case.json:materials", "exists": True,
                "shape": material_manifest_shape(case_materials), "entries": entries,
                "unparsed": bool(not entries)}
    return {"source": "", "exists": False, "shape": "none", "entries": [], "unparsed": False}


def resolve_declared_path(input_dir: pathlib.Path, declared_path: str,
                         all_paths: list[str] | None = None) -> str:
    """Resolve a manifest-declared path against the real input tree; "" when absent."""
    text = str(declared_path or "").strip()
    if not text:
        return ""
    candidate = pathlib.Path(text)
    if candidate.is_absolute():
        return str(candidate) if candidate.is_file() else ""
    direct = pathlib.Path(input_dir) / candidate
    if direct.is_file():
        return str(direct)
    name = candidate.name
    for discovered in sorted(all_paths or []):
        if pathlib.Path(discovered).name == name:
            return str(discovered)
    for discovered in sorted(all_paths or []):
        if str(candidate) in str(discovered).replace("\\", "/"):
            return str(discovered)
    return ""


def declared_material_class(entry: dict, resolved_path: str,
                            policy: dict | None = None) -> str:
    """Class of a declared material: the REAL suffix first, the manifest role as fallback.

    The statement's ground rule is that actual files are the evidence and labels are
    navigation aids (实际输入文件和原论文是事实依据；不依据错误的领域标签补造数据), so a wrong or
    generic declared role (e.g. `data_table` for a JSON file) must never override the
    file's actual format. The role is used only when the suffix has no extractor.
    """
    spec = (policy or {}).get("material_manifest") or {}
    role_map = spec.get("role_classes") or {}
    ext_map = spec.get("extension_classes") or {}
    suffix = pathlib.Path(resolved_path or entry.get("path") or "").suffix.lower()
    klass = ext_map.get(suffix, "")
    if not klass:
        klass = role_map.get(normalise_ws(entry.get("role")).lower(), "")
    return str(klass or "")


def structured_quote_texts(material: dict, policy: dict | None = None) -> list[str]:
    """Complete structured units of the material that may verify short exact quotes."""
    spec = (policy or {}).get("material_manifest") or {}
    kinds = set(spec.get("structured_unit_kinds") or
                ["table_row", "table_header", "section_heading", "figure_caption",
                 "table_caption", "data_row"])
    return [str(unit.get("text") or "") for unit in (material.get("units") or [])
            if unit.get("kind") in kinds]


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
