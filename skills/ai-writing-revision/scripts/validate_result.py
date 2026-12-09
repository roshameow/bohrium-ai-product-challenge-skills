#!/usr/bin/env python3
"""Validate structure, source mapping, and high-risk anchors in rewrite results."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Set

OUTER = {"case_id", "result", "evidence", "status", "uncertainties"}
EXPECTED_IDS = [f"E{i:02d}" for i in range(1, 9)]
CHECKS = {
    "facts", "numbers_units", "terminology", "direction_comparison",
    "conditions_exceptions", "research_status", "citations_attribution",
    "evidence_relation", "claim_strength_scope", "edit_scope", "new_content",
}
STATUS = {"success", "partial", "unable_to_determine", "failure"}
DISPOSITION = {"rewritten", "retained", "unresolved"}
CHECK_STATUS = {"pass", "not_applicable", "needs_review"}

NUM_RE = re.compile(r"(?<![\w.])(?:[<>≤≥~≈]\s*)?[+-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:\s*(?:%|‰|±\s*\d+(?:\.\d+)?))?(?![\w.])")
CITATION_RES = [
    re.compile(r"\[[0-9][0-9,;\-–—\s]*\]"),
    re.compile(r"\((?:[^()]|\([^()]*\)){0,120}?\b(?:18|19|20)\d{2}[a-z]?(?:[^()]*)\)"),
    re.compile(r"（[^（）]{0,120}(?:18|19|20)\d{2}[a-z]?[^（）]{0,120}）"),
]
LABEL_RE = re.compile(r"\b(?:Fig(?:ure)?|Table|Eq(?:uation)?|Appendix|图|表|公式)\s*[A-Za-z0-9.\-]+", re.I)
NEG = re.compile(r"\b(?:no|not|neither|without|absent|unchanged|failed to|did not|does not|cannot)\b|不|未|无|并非|不能|没有|尚未", re.I)
PLAN = re.compile(r"\b(?:plan(?:ned)?|propos(?:e|ed)|will|would|to be (?:tested|validated)|pending|prospective|hypothetical|constructed)\b|计划|拟|将|待(?:验证|确认|冻结)|尚未|预期|假设|构造", re.I)
CAUSAL = re.compile(r"\b(?:cause[ds]?|lead[s]? to|result[s]? in|drive[s]?|determin(?:e|es|ed))\b|导致|引起|决定|驱动", re.I)
ASSOC = re.compile(r"\b(?:associat(?:e|ed|ion)|correlat(?:e|ed|ion)|link(?:ed)?|suggest(?:s|ed)?)\b|相关|关联|提示", re.I)
DIRECTION = {
    "up": re.compile(r"\b(?:higher|increase[ds]?|greater|positive(?:ly)?)\b|升高|增加|更高|正相关", re.I),
    "down": re.compile(r"\b(?:lower|decrease[ds]?|reduc(?:e|ed)|negative(?:ly)?)\b|降低|减少|更低|负相关", re.I),
    "null": re.compile(r"\b(?:no (?:difference|effect|association)|unchanged|null model|random(?:ized)? model)\b|无显著差异|无影响|未改变|零模型|随机模型", re.I),
}


def norm(s: str) -> str:
    return re.sub(r"\s+", "", str(s)).casefold()


def citations(s: str) -> Set[str]:
    out: Set[str] = set()
    for rx in CITATION_RES:
        out.update(m.group(0) for m in rx.finditer(s))
    out.update(m.group(0) for m in LABEL_RE.finditer(s))
    return out


def nums(s: str) -> Set[str]:
    return {re.sub(r"\s+", "", m.group(0)) for m in NUM_RE.finditer(s)}


def add(problems: List[dict], level: str, code: str, message: str, target: str = "") -> None:
    problems.append({"level": level, "code": code, "target_id": target or None, "message": message})


def validate_target(t: dict, source: Dict[str, dict], problems: List[dict]) -> None:
    tid = t.get("target_id", "")
    for field in ("target_id", "source_locator", "original_text", "replacement_text", "disposition", "issue_addressed", "change_summary", "fidelity_check"):
        if field not in t:
            add(problems, "error", "missing_target_field", f"missing field {field}", tid)
    if not re.fullmatch(r"E\d{2}", str(tid)):
        add(problems, "error", "bad_target_id", f"invalid target_id {tid!r}", tid)
    if t.get("disposition") not in DISPOSITION:
        add(problems, "error", "bad_disposition", f"invalid disposition {t.get('disposition')!r}", tid)
    original = str(t.get("original_text", ""))
    replacement = str(t.get("replacement_text", ""))
    if not original.strip() or not replacement.strip():
        add(problems, "error", "empty_text", "original_text and replacement_text must be nonempty", tid)

    fc = t.get("fidelity_check")
    if not isinstance(fc, dict):
        add(problems, "error", "bad_fidelity_check", "fidelity_check must be an object", tid)
    else:
        missing = CHECKS - set(fc)
        if missing:
            add(problems, "error", "missing_checks", "missing checks: " + ", ".join(sorted(missing)), tid)
        for key, row in fc.items():
            if not isinstance(row, dict) or row.get("status") not in CHECK_STATUS or not str(row.get("note", "")).strip():
                add(problems, "error", "bad_check_row", f"check {key} needs valid status and nonempty note", tid)

    locator = str(t.get("source_locator", ""))
    if source:
        if locator not in source:
            add(problems, "error", "unknown_locator", f"source locator not found in extraction: {locator}", tid)
        elif norm(original) not in norm(source[locator].get("text", "")):
            add(problems, "error", "original_mismatch", "original_text is not contained in the located source paragraph", tid)

    approved = {str(x) for x in t.get("approved_anchor_changes", [])}
    for value in sorted(nums(original) - nums(replacement)):
        if value not in approved:
            add(problems, "warning", "number_removed", f"number/quantity missing from replacement: {value}", tid)
    for value in sorted(citations(original) - citations(replacement)):
        if value not in approved:
            add(problems, "warning", "citation_removed", f"citation/label missing from replacement: {value}", tid)

    if bool(NEG.search(original)) != bool(NEG.search(replacement)):
        add(problems, "warning", "polarity_shift", "negation/absence signal differs between source and replacement", tid)
    if PLAN.search(original) and not PLAN.search(replacement):
        add(problems, "warning", "status_signal_removed", "planning/pending/constructed-status signal may have been removed", tid)
    if ASSOC.search(original) and CAUSAL.search(replacement) and not CAUSAL.search(original):
        add(problems, "warning", "causal_upgrade", "replacement may strengthen association into causation", tid)
    for name, rx in DIRECTION.items():
        if rx.search(original) and not rx.search(replacement):
            add(problems, "warning", "direction_signal_removed", f"{name} direction/baseline signal may have been removed", tid)

    if t.get("disposition") == "retained" and norm(original) != norm(replacement):
        add(problems, "error", "retained_changed", "disposition is retained but text differs", tid)
    if t.get("disposition") == "rewritten" and norm(original) == norm(replacement):
        add(problems, "warning", "rewrite_unchanged", "disposition is rewritten but normalized text is unchanged", tid)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("result", type=Path)
    ap.add_argument("--extraction", type=Path)
    ap.add_argument("--report", type=Path)
    ap.add_argument("--strict", action="store_true", help="treat warnings as failure")
    args = ap.parse_args()

    problems: List[dict] = []
    try:
        data = json.loads(args.result.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"error: cannot read result JSON: {exc}", file=sys.stderr)
        return 2

    if not isinstance(data, dict):
        print("error: top-level JSON must be an object", file=sys.stderr)
        return 2
    if set(data) != OUTER:
        missing, extra = OUTER - set(data), set(data) - OUTER
        if missing:
            add(problems, "error", "missing_outer_fields", "missing: " + ", ".join(sorted(missing)))
        if extra:
            add(problems, "error", "extra_outer_fields", "extra: " + ", ".join(sorted(extra)))
    if data.get("status") not in STATUS:
        add(problems, "error", "bad_status", f"invalid status {data.get('status')!r}")
    if not isinstance(data.get("uncertainties"), list):
        add(problems, "error", "bad_uncertainties", "uncertainties must be an array")
    if not isinstance(data.get("evidence"), list):
        add(problems, "error", "bad_evidence", "evidence must be an array")

    extraction: Dict[str, dict] = {}
    if args.extraction:
        try:
            ext = json.loads(args.extraction.read_text(encoding="utf-8"))
            extraction = {p["locator"]: p for p in ext.get("paragraphs", [])}
        except Exception as exc:
            add(problems, "error", "bad_extraction", f"cannot read extraction: {exc}")

    result = data.get("result")
    targets: List[dict] = []
    if not isinstance(result, dict):
        add(problems, "error", "bad_result", "result must be an object")
    else:
        if result.get("task") != "faithful_scientific_rewrite":
            add(problems, "error", "bad_task", "result.task must equal faithful_scientific_rewrite")
        targets = result.get("targets", [])
        if not isinstance(targets, list):
            add(problems, "error", "bad_targets", "result.targets must be an array")
            targets = []

    ids = [str(t.get("target_id", "")) for t in targets if isinstance(t, dict)]
    if len(ids) != len(set(ids)):
        add(problems, "error", "duplicate_targets", "target IDs must be unique")
    if data.get("status") == "success" and ids != EXPECTED_IDS:
        add(problems, "error", "target_coverage", f"success requires targets in order: {EXPECTED_IDS}; got {ids}")
    if data.get("status") == "success" and any(t.get("disposition") == "unresolved" for t in targets if isinstance(t, dict)):
        add(problems, "error", "success_with_unresolved", "success cannot contain unresolved targets")

    for t in targets:
        if not isinstance(t, dict):
            add(problems, "error", "bad_target", "each target must be an object")
        else:
            validate_target(t, extraction, problems)

    evidence = data.get("evidence") if isinstance(data.get("evidence"), list) else []
    evidence_ids = {str(x.get("target_id", "")) for x in evidence if isinstance(x, dict)}
    for tid in ids:
        if tid not in evidence_ids:
            add(problems, "error", "missing_evidence", "no evidence row for target", tid)
    for row in evidence:
        if not isinstance(row, dict):
            add(problems, "error", "bad_evidence_row", "evidence rows must be objects")
            continue
        for field in ("target_id", "source_locator", "source_excerpt", "basis"):
            if not str(row.get(field, "")).strip():
                add(problems, "error", "bad_evidence_row", f"evidence row missing {field}", str(row.get("target_id", "")))

    errors = sum(p["level"] == "error" for p in problems)
    warnings = sum(p["level"] == "warning" for p in problems)
    report = {
        "schema_version": "faithful-rewrite-validation/v1",
        "result_file": str(args.result),
        "valid": errors == 0,
        "strict_valid": errors == 0 and warnings == 0,
        "errors": errors,
        "warnings": warnings,
        "problems": problems,
    }
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if errors or (args.strict and warnings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
