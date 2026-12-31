#!/usr/bin/env python3
"""Validate candidate coverage, binary judgments, traceability, and no-rewrite scope."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Set

OUTER = {"case_id", "result", "evidence", "status", "uncertainties"}
RESULT_KEYS = {"task", "language", "scope_statement", "candidate_order", "candidates", "review_items"}
CANDIDATE_KEYS = {
    "candidate_id", "source_locators", "observed_feature", "formal_match", "decision",
    "verdict", "context_function", "rationale", "evidence_refs", "handling_direction",
    "confidence", "review_reason",
}
REVIEW_KEYS = {"candidate_id", "source_locators", "classification", "reason", "required_evidence"}
DIRECTION_KEYS = {"action", "edit_scope", "must_preserve", "do_not"}
STATUS = {"success", "partial", "unable_to_determine", "failure"}
DECISIONS = {"revise", "keep"}
VERDICT = {"revise": "应修改", "keep": "应保留"}
ACTIONS = {"revise": {"remove_or_reduce", "clarify_relation"}, "keep": {"retain"}}
CONFIDENCE = {"high", "medium", "low"}
FORMAL_MATCH = {"confirmed", "surface_only", "unclear"}
CANDIDATE_RE = re.compile(r"^(?:P|C)\d{2}-\d+$", re.I)
FORBIDDEN_KEYS = {
    "replacement", "replacement_text", "replacement_suggestion", "rewrite",
    "rewritten_text", "revised_text", "suggested_rewrite", "suggested_text",
    "new_text", "edited_text", "polished_text", "final_text", "改写稿", "替换文本",
}
EDIT_SCOPE_PREFIX = re.compile(r"^(?:only|仅限|仅处理)\s*[:：]", re.I)
KEEP_SCOPE_PREFIX = re.compile(r"^(?:none|无)\s*[:：]", re.I)
# A period ends a sentence only when it terminates prose, not a decimal or a
# citation/method abbreviation such as "et al.", "i.e.", "Fig." or "Eq.".
SENTENCE_END = re.compile(r"[。!！?？]|\.(?=\s+[A-Z\"'“‘(]|\s*$)")
QUOTED_SPAN = re.compile(r"\"[^\"]*\"|'[^']*'|“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|`[^`]*`")
DOTTED_ABBREV = re.compile(r"\b(?:et\s+al|e\.g|i\.e|cf|vs|Eqs?|Figs?|Refs?|Vols?|Nos?|pp|approx|ca)\.", re.I)
DECIMAL = re.compile(r"(?<=\d)\.(?=\d)")
REPLACEMENT_LIKE = re.compile(
    r"\b(?:is|are|was|were|shows?|suggests?|indicates?|demonstrates?|finds?|found|causes?|leads?)\b(?!-)"
    r"|(?:本研究|该研究|结果|数据显示).{0,30}(?:表明|显示|说明|发现|证明)"
    , re.I,
)
MIN_EVIDENCE_CHARS = 8


def add(problems: List[dict], level: str, code: str, message: str, cid: str = "") -> None:
    problems.append({"level": level, "code": code, "candidate_id": cid or None, "message": message})


def nonempty(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def norm(value: str) -> str:
    return re.sub(r"\s+", "", str(value)).casefold()


def mention_cleaned(text: str) -> str:
    """Drop quoted source mentions and non-terminal periods before prose checks.

    A short feature label legitimately names the flagged artifact, including
    quoted engineering citations, method phrases and data-report clauses
    ("... found", "... show"), citation abbreviations and measured decimals.
    """
    # Quoting a proposed replacement does not make it a feature label.
    def keep_replacement(match):
        left=text[:match.start()].strip()
        if (not left or re.fullmatch(r'(?i)(?:only|仅限|修改为|改为|替换为|replace with)[:：]?',left)
                or re.search(r'(?i)(?:replace with|rewrite as|change to|改成|改为|重写为|替换为)[:：]?$',left)):
            return match.group()[1:-1]
        return ' '
    return DECIMAL.sub(':',DOTTED_ABBREV.sub(' ',QUOTED_SPAN.sub(keep_replacement,text)))


def forbidden_keys(value, path: str = "$") -> List[str]:
    found: List[str] = []
    folded = {x.casefold() for x in FORBIDDEN_KEYS}
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).casefold() in folded:
                found.append(f"{path}.{key}")
            found.extend(forbidden_keys(child, f"{path}.{key}"))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            found.extend(forbidden_keys(child, f"{path}[{i}]"))
    return found


def check_exact_keys(row: dict, expected: Set[str], problems: List[dict], code: str, cid: str = "") -> None:
    missing, extra = expected - set(row), set(row) - expected
    if missing:
        add(problems, "error", code, "missing fields: " + ", ".join(sorted(missing)), cid)
    if extra:
        add(problems, "error", code, "extra fields: " + ", ".join(sorted(extra)), cid)


def source_excerpt_ok(ref: dict, source: Dict[str, dict]) -> bool:
    locator = ref.get("source_locator")
    excerpt = str(ref.get("source_excerpt", ""))
    normalized = norm(excerpt)
    return (
        len(normalized) >= MIN_EVIDENCE_CHARS
        and (not source or (locator in source and normalized in norm(source[locator].get("text", ""))))
    )


def validate_candidate(row: dict, source: Dict[str, dict], candidate_index: Dict[str, List[str]], problems: List[dict]) -> None:
    cid = str(row.get("candidate_id", "")).upper()
    check_exact_keys(row, CANDIDATE_KEYS, problems, "candidate_fields", cid)
    if not CANDIDATE_RE.fullmatch(cid):
        add(problems, "error", "bad_candidate_id", f"invalid candidate_id {cid!r}", cid)
    decision = row.get("decision")
    if decision not in DECISIONS:
        add(problems, "error", "bad_decision", "candidate decision must be revise or keep", cid)
    elif row.get("verdict") != VERDICT[decision]:
        add(problems, "error", "verdict_mismatch", f"{decision} requires {VERDICT[decision]}", cid)
    if row.get("formal_match") not in FORMAL_MATCH:
        add(problems, "error", "bad_formal_match", "formal_match must be confirmed, surface_only, or unclear", cid)
    if row.get("confidence") not in CONFIDENCE:
        add(problems, "error", "bad_confidence", "confidence must be high, medium, or low", cid)
    if row.get("review_reason") is not None:
        add(problems, "error", "binary_has_review_reason", "resolved binary judgment requires null review_reason", cid)
    for field in ("observed_feature", "context_function", "rationale"):
        if not nonempty(row.get(field)):
            add(problems, "error", "empty_candidate_field", f"{field} must be nonempty", cid)

    locators = row.get("source_locators")
    if not isinstance(locators, list) or not locators or not all(nonempty(x) for x in locators):
        add(problems, "error", "bad_locators", "source_locators must be a nonempty string array", cid)
        locators = []
    if locators and len(locators) != len(set(locators)):
        add(problems, "error", "duplicate_locators", "source_locators must be unique", cid)
    for locator in locators:
        if source and locator not in source:
            add(problems, "error", "unknown_locator", f"unknown source locator {locator}", cid)
    frozen = candidate_index.get(cid, [])
    if frozen and set(locators) != set(frozen):
        add(problems, "error", "candidate_locator_mismatch", f"candidate must use frozen locators {frozen}", cid)

    refs = row.get("evidence_refs")
    if not isinstance(refs, list) or not refs:
        add(problems, "error", "missing_evidence_refs", "evidence_refs must be nonempty", cid)
    else:
        refs_valid = True
        candidate_context_ref = False
        for ref in refs:
            if not isinstance(ref, dict) or set(ref) != {"source_locator", "source_excerpt", "supports"}:
                add(problems, "error", "bad_evidence_ref", "each evidence ref needs exactly locator, excerpt, supports", cid)
                refs_valid = False
                continue
            if not all(nonempty(ref.get(k)) for k in ref):
                add(problems, "error", "bad_evidence_ref", "evidence-ref values must be nonempty", cid)
                refs_valid = False
            elif not source_excerpt_ok(ref, source):
                add(problems, "error", "evidence_excerpt_mismatch", "source_excerpt is not contained at its locator", cid)
                refs_valid = False
            elif ref.get("source_locator") in locators:
                candidate_context_ref = True
        if refs_valid and not candidate_context_ref:
            add(problems, "error", "missing_candidate_context_ref", "evidence_refs need at least one ref at a candidate locator", cid)

    direction = row.get("handling_direction")
    if not isinstance(direction, dict):
        add(problems, "error", "bad_handling_direction", "handling_direction must be an object", cid)
    else:
        check_exact_keys(direction, DIRECTION_KEYS, problems, "handling_fields", cid)
        action = direction.get("action")
        if decision in ACTIONS and action not in ACTIONS[decision]:
            add(problems, "error", "action_mismatch", f"{decision} cannot use action {action!r}", cid)
        edit_scope = str(direction.get("edit_scope", ""))
        if not edit_scope.strip() or len(edit_scope) > 180 or "\n" in edit_scope or SENTENCE_END.search(mention_cleaned(edit_scope)):
            add(problems, "error", "bad_edit_scope", "edit_scope must be a short scope label, not sentence-like replacement prose", cid)
        elif decision == "revise" and not EDIT_SCOPE_PREFIX.search(edit_scope.strip()):
            add(problems, "error", "edit_scope_not_directive", "revise edit_scope must start with 'only:' or '仅限：'", cid)
        elif decision == "keep" and not KEEP_SCOPE_PREFIX.search(edit_scope.strip()):
            add(problems, "error", "keep_scope_not_retain", "keep edit_scope must start with 'none:' or '无：'", cid)
        elif REPLACEMENT_LIKE.search(mention_cleaned(edit_scope.split(":", 1)[-1].split("：", 1)[-1])):
            add(problems, "error", "replacement_prose_in_scope", "edit_scope looks like replacement prose rather than a feature label", cid)
        for field in ("must_preserve", "do_not"):
            values = direction.get(field)
            if not isinstance(values, list) or not values or not all(nonempty(x) for x in values):
                add(problems, "error", "bad_protection_list", f"{field} must be a nonempty string array", cid)


def validate_review_item(row: dict, source: Dict[str, dict], problems: List[dict]) -> None:
    cid = str(row.get("candidate_id", "")).upper()
    check_exact_keys(row, REVIEW_KEYS, problems, "review_fields", cid)
    if not CANDIDATE_RE.fullmatch(cid):
        add(problems, "error", "bad_candidate_id", f"invalid candidate_id {cid!r}", cid)
    if row.get("classification") != "needs_review":
        add(problems, "error", "bad_review_classification", "review item classification must be needs_review", cid)
    if not nonempty(row.get("reason")) or not nonempty(row.get("required_evidence")):
        add(problems, "error", "bad_review_item", "review item needs reason and required_evidence", cid)
    locators = row.get("source_locators")
    if not isinstance(locators, list) or not all(nonempty(x) for x in locators):
        add(problems, "error", "bad_review_locators", "review source_locators must be an array", cid)
    for locator in locators or []:
        if source and locator not in source:
            add(problems, "error", "unknown_locator", f"unknown review locator {locator}", cid)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("result", type=Path)
    ap.add_argument("--extraction", type=Path)
    ap.add_argument("--case-json", type=Path)
    ap.add_argument("--expected-ids", help="optional comma-separated cross-check; extraction remains authoritative")
    ap.add_argument("--report", type=Path)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--structural-only", action="store_true", help="allow validation without source files for a format example")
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
    check_exact_keys(data, OUTER, problems, "outer_fields")
    if data.get("status") not in STATUS:
        add(problems, "error", "bad_status", f"invalid status {data.get('status')!r}")
    if not isinstance(data.get("uncertainties"), list) or not all(nonempty(x) for x in data.get("uncertainties", [])):
        add(problems, "error", "bad_uncertainties", "uncertainties must be a string array")
    if not isinstance(data.get("evidence"), list):
        add(problems, "error", "bad_evidence", "evidence must be an array")

    extraction, source, candidate_index = {}, {}, {}
    if not args.structural_only and not args.extraction:
        add(problems, "error", "extraction_required", "source-grounded validation requires --extraction")
    if not args.structural_only and not args.case_json:
        add(problems, "error", "case_json_required", "source-grounded validation requires --case-json")
    if args.extraction:
        try:
            extraction = json.loads(args.extraction.read_text(encoding="utf-8"))
            source = {p["locator"]: p for p in extraction.get("paragraphs", [])}
            candidate_index = {str(k).upper(): v for k, v in extraction.get("candidate_index", {}).items()}
        except Exception as exc:
            add(problems, "error", "bad_extraction", f"cannot read extraction: {exc}")
    for group in extraction.get("candidate_groups", []) if isinstance(extraction, dict) else []:
        if group.get("mapping_status") != "mapped":
            add(problems, "warning", "candidate_group_unresolved", f"group {group.get('id')} is not fully mapped", str(group.get("id", "")))
    for item in extraction.get("unassigned_highlights", []) if isinstance(extraction, dict) else []:
        add(problems, "warning", "unassigned_highlight", f"yellow highlight is not mapped to a declared candidate at {item.get('source_locator')}")
    expected = list(candidate_index)
    supplied_expected = [x.strip().upper() for x in (args.expected_ids or "").split(",") if x.strip()]
    if supplied_expected and expected and supplied_expected != expected:
        add(problems, "error", "expected_ids_disagree", f"manual IDs {supplied_expected} disagree with extracted IDs {expected}")
    elif supplied_expected and not expected:
        expected = supplied_expected

    if args.case_json:
        try:
            case = json.loads(args.case_json.read_text(encoding="utf-8"))
            if str(data.get("case_id", "")) != str(case.get("case_id", "")):
                add(problems, "error", "case_id_mismatch", "result case_id does not match case JSON")
            hash_check = extraction.get("source", {}).get("declared_sha256_match")
            declared_hash = str((case.get("material") or {}).get("sha256") or "").strip()
            if hash_check is False:
                add(problems, "error", "source_hash_mismatch", "extracted manuscript hash differs from case JSON")
            elif declared_hash and hash_check is not True:
                add(problems, "error", "source_hash_unverified", "declared manuscript hash was not verified by extraction")
        except Exception as exc:
            add(problems, "error", "bad_case_json", f"cannot read case JSON: {exc}")

    result = data.get("result")
    candidates: List[dict] = []
    review_items: List[dict] = []
    order: List[str] = []
    if not isinstance(result, dict):
        add(problems, "error", "bad_result", "result must be an object")
    else:
        check_exact_keys(result, RESULT_KEYS, problems, "result_fields")
        if result.get("task") != "scientific_writing_context_judgment":
            add(problems, "error", "bad_task", "unexpected result.task")
        language = str(result.get("language") or "").strip()
        if len(language) < 2 or not nonempty(result.get("scope_statement")):
            add(problems, "error", "missing_result_metadata", "language (2+ chars) and scope_statement are required")
        candidates = result.get("candidates", [])
        review_items = result.get("review_items", [])
        raw_order = result.get("candidate_order", [])
        if isinstance(raw_order, list):
            order = [str(x).upper() for x in raw_order]
            if len(order) != len(set(order)):
                add(problems, "error", "candidate_order_duplicate", "candidate_order IDs must be unique")
            for oid in order:
                if not CANDIDATE_RE.fullmatch(oid):
                    add(problems, "error", "bad_candidate_order_id", f"invalid candidate_order ID {oid!r}")
        else:
            add(problems, "error", "bad_candidate_order", "candidate_order must be an array")
        if not isinstance(candidates, list) or not isinstance(review_items, list):
            add(problems, "error", "bad_result_arrays", "candidates and review_items must be arrays")
            candidates, review_items = [], []

    candidate_ids = [str(x.get("candidate_id", "")).upper() for x in candidates if isinstance(x, dict)]
    review_ids = [str(x.get("candidate_id", "")).upper() for x in review_items if isinstance(x, dict)]
    combined = candidate_ids + review_ids
    if len(combined) != len(set(combined)):
        add(problems, "error", "duplicate_candidates", "IDs across candidates/review_items must be unique")
    if args.extraction and not expected and candidate_ids:
        add(problems, "error", "no_candidate_inventory",
            "extraction has no declared candidate IDs; supply the declared list or fix extraction before claiming resolved rows")
    if order != expected and expected:
        add(problems, "error", "candidate_order", f"candidate_order must equal extracted source order {expected}")
    if expected and set(combined) != set(expected):
        add(problems, "error", "candidate_coverage", f"expected IDs {expected}; got {combined}")
    if expected and candidate_ids:
        resolved_expected = [x for x in expected if x in set(candidate_ids)]
        if candidate_ids != resolved_expected:
            add(problems, "error", "candidate_source_order", "resolved candidate rows must follow source order")
    if data.get("status") == "success" and (review_items or (expected and candidate_ids != expected)):
        add(problems, "error", "success_not_binary_complete", "success requires all candidates binary-resolved in source order")
    if data.get("status") == "partial" and expected and candidate_ids == expected and not review_items:
        add(problems, "error", "complete_requires_success", "a fully mapped, binary-resolved case must use outer status success")
    if review_items and data.get("status") != "partial":
        add(problems, "error", "review_requires_partial", "review_items require outer status partial")
    if data.get("status") == "unable_to_determine" and candidates:
        add(problems, "error", "unable_with_binary_rows", "unable_to_determine cannot contain resolved candidate judgments")

    for row in candidates:
        if not isinstance(row, dict):
            add(problems, "error", "bad_candidate", "candidate rows must be objects")
        else:
            validate_candidate(row, source, candidate_index, problems)
    for row in review_items:
        if not isinstance(row, dict):
            add(problems, "error", "bad_review_item", "review rows must be objects")
        else:
            validate_review_item(row, source, problems)

    outer_evidence = data.get("evidence") if isinstance(data.get("evidence"), list) else []
    candidate_locators = {
        str(row.get("candidate_id", "")).upper(): set(row.get("source_locators", []))
        for row in candidates if isinstance(row, dict)
    }
    evidence_ids: Set[str] = set()
    candidate_context_evidence: Set[str] = set()
    for row in outer_evidence:
        if not isinstance(row, dict) or set(row) - {"candidate_id", "source_locator", "source_excerpt", "basis", "comment_ids"}:
            add(problems, "error", "bad_outer_evidence", "outer evidence row has invalid shape")
            continue
        if not all(nonempty(row.get(k)) for k in ("candidate_id", "source_locator", "source_excerpt", "basis")):
            add(problems, "error", "bad_outer_evidence", "outer evidence row is incomplete")
            continue
        if "comment_ids" in row and (
            not isinstance(row["comment_ids"], list) or not all(nonempty(x) for x in row["comment_ids"])
        ):
            add(problems, "error", "bad_outer_evidence", "comment_ids must be a string array")
            continue
        cid = str(row["candidate_id"]).upper()
        if cid not in combined:
            add(problems, "error", "outer_evidence_unknown_candidate", "outer evidence must name a declared candidate or review item", cid)
            continue
        evidence_ids.add(cid)
        if not source_excerpt_ok(row, source):
            add(problems, "error", "outer_excerpt_mismatch", "outer evidence excerpt is too short or not at its locator", cid)
        elif row.get("source_locator") in candidate_locators.get(cid, set()):
            candidate_context_evidence.add(cid)
    for cid in candidate_ids:
        if cid not in evidence_ids:
            add(problems, "error", "missing_outer_evidence", "resolved candidate lacks outer evidence", cid)
        elif cid not in candidate_context_evidence:
            add(problems, "error", "outer_evidence_wrong_context", "outer evidence needs at least one row at this candidate's locator", cid)

    for path in forbidden_keys(data):
        add(problems, "error", "rewrite_field_forbidden", f"rewriting field is forbidden: {path}")

    errors = sum(x["level"] == "error" for x in problems)
    warnings = sum(x["level"] == "warning" for x in problems)
    report = {
        "schema_version": "context-judgment-validation/v2",
        "result_file": args.result.name,
        "valid": errors == 0,
        "strict_valid": errors == 0 and warnings == 0,
        "errors": errors,
        "warnings": warnings,
        "expected_ids": expected,
        "problems": problems,
    }
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if errors or (args.strict and warnings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
