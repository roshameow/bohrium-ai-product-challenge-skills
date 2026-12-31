#!/usr/bin/env python3
"""Deterministic structural validator for source-bound audit result.json.

Uses only Python's standard library. It validates structure and traceability; it
cannot certify that scientific judgments or quotations are correct.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

OUTER = {"case_id", "result", "evidence", "status", "uncertainties"}
CATEGORIES = {
    "factual_claims",
    "citation_support",
    "method_design",
    "statistical_reporting",
    "argument_chain",
    "academic_norms",
}
DISPOSITIONS = {
    "confirmed_problem",
    "probable_problem",
    "reporting_omission",
    "needs_verification",
    "advisory",
}
SEVERITIES = {"critical", "major", "moderate", "minor", "advisory"}
CONFIDENCE = {"high", "medium", "low"}
VERIFY = {"verified", "partially_verified", "unverified"}
SUPPORT = {
    "fully_supported",
    "partially_supported",
    "not_supported",
    "contradicted",
    "not_verifiable",
}
COVERAGE = {"complete", "partial", "not_assessed"}
STATUS = {"success", "partial", "unable_to_determine", "failed"}
ID_RE = re.compile(r"^F\d{3,}$")
CLAIM_RE = re.compile(r"^C\d{3,}$")


class Validation:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def err(self, path: str, msg: str) -> None:
        self.errors.append(f"{path}: {msg}")

    def warn(self, path: str, msg: str) -> None:
        self.warnings.append(f"{path}: {msg}")


def nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def require_keys(v: Validation, obj: Any, keys: set[str], path: str) -> bool:
    if not isinstance(obj, dict):
        v.err(path, "must be an object")
        return False
    for key in sorted(keys - set(obj)):
        v.err(path, f"missing required key {key!r}")
    return keys.issubset(obj)


def validate_evidence(v: Validation, item: Any, path: str, manuscript: bool = False) -> None:
    keys = {"source_id", "locator", "quote"}
    if manuscript:
        keys.add("extraction_quality")
    if not require_keys(v, item, keys, path):
        return
    for key in ("source_id", "locator", "quote"):
        if not nonempty_string(item.get(key)):
            v.err(f"{path}.{key}", "must be a nonempty string")
    quote = item.get("quote")
    if isinstance(quote, str) and len(quote.strip()) < 2:
        v.err(f"{path}.quote", "quote is too short to be reviewable")
    locator = item.get("locator")
    if isinstance(locator, str) and locator.strip().lower() in {"unknown", "n/a", "none"}:
        v.err(f"{path}.locator", "must be a reproducible locator, not a placeholder")


def validate_finding(v: Validation, f: Any, idx: int, seen: set[str]) -> None:
    p = f"result.findings[{idx}]"
    required = {
        "finding_id",
        "primary_category",
        "secondary_categories",
        "finding_type",
        "disposition",
        "severity",
        "title",
        "claim_ids",
        "manuscript_evidence",
        "comparison_evidence",
        "reasoning",
        "revision",
        "confidence",
        "verification_state",
    }
    if not require_keys(v, f, required, p):
        return

    fid = f.get("finding_id")
    if not nonempty_string(fid) or not ID_RE.match(fid):
        v.err(f"{p}.finding_id", "must match F###")
    elif fid in seen:
        v.err(f"{p}.finding_id", "duplicate finding ID")
    else:
        seen.add(fid)

    if f.get("primary_category") not in CATEGORIES:
        v.err(f"{p}.primary_category", f"must be one of {sorted(CATEGORIES)}")
    if not isinstance(f.get("secondary_categories"), list):
        v.err(f"{p}.secondary_categories", "must be an array")
    elif any(x not in CATEGORIES for x in f["secondary_categories"]):
        v.err(f"{p}.secondary_categories", "contains an unknown category")
    if f.get("disposition") not in DISPOSITIONS:
        v.err(f"{p}.disposition", f"must be one of {sorted(DISPOSITIONS)}")
    if f.get("severity") not in SEVERITIES:
        v.err(f"{p}.severity", f"must be one of {sorted(SEVERITIES)}")
    if f.get("confidence") not in CONFIDENCE:
        v.err(f"{p}.confidence", f"must be one of {sorted(CONFIDENCE)}")
    if f.get("verification_state") not in VERIFY:
        v.err(f"{p}.verification_state", f"must be one of {sorted(VERIFY)}")

    if not nonempty_string(f.get("finding_type")):
        v.err(f"{p}.finding_type", "must be nonempty")
    if not nonempty_string(f.get("title")):
        v.err(f"{p}.title", "must be nonempty")
    if not nonempty_string(f.get("reasoning")):
        v.err(f"{p}.reasoning", "must be nonempty")

    claims = f.get("claim_ids")
    if not isinstance(claims, list) or not claims:
        v.err(f"{p}.claim_ids", "must be a nonempty array")
    elif any(not isinstance(x, str) or not CLAIM_RE.match(x) for x in claims):
        v.err(f"{p}.claim_ids", "each ID must match C###")

    manuscript = f.get("manuscript_evidence")
    if not isinstance(manuscript, list) or not manuscript:
        v.err(f"{p}.manuscript_evidence", "must be a nonempty array")
    else:
        for j, item in enumerate(manuscript):
            validate_evidence(v, item, f"{p}.manuscript_evidence[{j}]", True)

    comparison = f.get("comparison_evidence")
    if not isinstance(comparison, list):
        v.err(f"{p}.comparison_evidence", "must be an array")
    else:
        for j, item in enumerate(comparison):
            validate_evidence(v, item, f"{p}.comparison_evidence[{j}]")
        if not comparison and f.get("disposition") not in {"reporting_omission", "needs_verification", "advisory"}:
            v.err(f"{p}.comparison_evidence", "confirmed/probable problem needs comparison evidence")

    revision = f.get("revision")
    if require_keys(v, revision, {"action", "minimal_change", "replacement_text", "evidence_needed"}, f"{p}.revision"):
        if not nonempty_string(revision.get("action")):
            v.err(f"{p}.revision.action", "must be nonempty")
        if not nonempty_string(revision.get("minimal_change")):
            v.err(f"{p}.revision.minimal_change", "must be nonempty")
        if not isinstance(revision.get("evidence_needed"), list):
            v.err(f"{p}.revision.evidence_needed", "must be an array")

    if f.get('verification_state') == 'verified' and isinstance(manuscript,list):
        if any(isinstance(e,dict) and e.get('extraction_quality')=='ocr_uncertain' for e in manuscript):
            v.warn(p, 'Uncertain OCR in a verified finding: compare with the original page before release')

    if f.get("primary_category") == "citation_support":
        cs = f.get("citation_support")
        if not require_keys(v, cs, {"label", "matched_components", "unmatched_components"}, f"{p}.citation_support"):
            pass
        else:
            if cs.get("label") not in SUPPORT:
                v.err(f"{p}.citation_support.label", f"must be one of {sorted(SUPPORT)}")
            for key in ("matched_components", "unmatched_components"):
                if not isinstance(cs.get(key), list):
                    v.err(f"{p}.citation_support.{key}", "must be an array")
            if cs.get("label") == "not_verifiable":
                if f.get("disposition") != "needs_verification":
                    v.err(p, "not_verifiable citation must use disposition=needs_verification")
                if f.get("verification_state") != "unverified":
                    v.err(p, "not_verifiable citation must have verification_state=unverified")

    if f.get("verification_state") == "unverified" and f.get("disposition") not in {"needs_verification", "advisory"}:
        v.err(p, "unverified item must be needs_verification or advisory")
    if f.get("disposition") == "needs_verification" and f.get("verification_state") == "verified":
        v.err(p, "needs_verification cannot have verification_state=verified")
    if f.get("severity") == "advisory" and f.get("disposition") != "advisory":
        v.warn(p, "advisory severity normally pairs with advisory disposition")


def validate_document(doc: Any, result_path: Path, check_artifacts: bool) -> Validation:
    v = Validation()
    if not require_keys(v, doc, OUTER, "root"):
        return v

    if not nonempty_string(doc.get("case_id")):
        v.err("case_id", "must be a nonempty string")

    result = doc.get("result")
    if require_keys(v, result, {"summary", "coverage", "findings", "checks_passed", "not_assessed", "priorities"}, "result"):
        if not nonempty_string(result.get("summary")):
            v.err("result.summary", "must be nonempty")
        coverage = result.get("coverage")
        if not isinstance(coverage, dict):
            v.err("result.coverage", "must be an object")
        else:
            for facet in sorted(CATEGORIES):
                if facet not in coverage:
                    v.err("result.coverage", f"missing facet {facet!r}")
                    continue
                entry = coverage[facet]
                if not isinstance(entry, dict):
                    v.err(f"result.coverage.{facet}", "must be an object")
                    continue
                if entry.get("state") not in COVERAGE:
                    v.err(f"result.coverage.{facet}.state", f"must be one of {sorted(COVERAGE)}")
                if not isinstance(entry.get("checked"), int) or entry.get("checked", -1) < 0:
                    v.err(f"result.coverage.{facet}.checked", "must be a nonnegative integer")
        findings = result.get("findings")
        if not isinstance(findings, list):
            v.err("result.findings", "must be an array")
        else:
            seen: set[str] = set()
            for i, finding in enumerate(findings):
                validate_finding(v, finding, i, seen)
        for key in ("checks_passed", "not_assessed", "priorities"):
            if not isinstance(result.get(key), list):
                v.err(f"result.{key}", "must be an array")

    evidence = doc.get("evidence")
    if require_keys(v, evidence, {"source_register", "claim_ledger", "audit_log", "locator_map", "artifacts", "method", "generated_at"}, "evidence"):
        for key in ("source_register", "claim_ledger", "audit_log", "locator_map", "method", "generated_at"):
            if not nonempty_string(evidence.get(key)):
                v.err(f"evidence.{key}", "must be a nonempty string")
        if not isinstance(evidence.get("artifacts"), list):
            v.err("evidence.artifacts", "must be an array")

    status = doc.get("status")
    if isinstance(status, str):
        if status not in STATUS:
            v.err("status", f"must be one of {sorted(STATUS)}")
        status_state = status
    elif isinstance(status, dict):
        require_keys(v, status, {"state", "message"}, "status")
        status_state = status.get("state")
        if status_state not in STATUS:
            v.err("status.state", f"must be one of {sorted(STATUS)}")
        if not nonempty_string(status.get("message")):
            v.err("status.message", "must be nonempty")
    else:
        v.err("status", "must be a string or object")
        status_state = None

    if not isinstance(doc.get("uncertainties"), list):
        v.err("uncertainties", "must be an array")

    if status_state == "success" and isinstance(result, dict):
        coverage = result.get("coverage", {})
        if isinstance(coverage, dict):
            partial = [k for k, x in coverage.items() if isinstance(x, dict) and x.get("state") != "complete"]
            if partial:
                v.warn("status", f"success with non-complete facets: {', '.join(sorted(partial))}")

    if check_artifacts and isinstance(evidence, dict):
        base = result_path.parent
        refs: list[str] = []
        for key in ("source_register", "claim_ledger", "audit_log", "locator_map"):
            x = evidence.get(key)
            if isinstance(x, str):
                refs.append(x)
        arts = evidence.get("artifacts")
        if isinstance(arts, list):
            refs.extend(x for x in arts if isinstance(x, str))
        for rel in refs:
            p = Path(rel)
            if p.is_absolute():
                candidate = p
            else:
                candidate = base / p
            if not candidate.exists():
                v.err("evidence", f"referenced artifact does not exist: {candidate}")

    return v


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("result", type=Path, help="path to result.json")
    ap.add_argument("--no-artifact-check", action="store_true", help="skip referenced-file existence checks")
    args = ap.parse_args()

    try:
        with args.result.open("r", encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"FAIL: cannot read JSON: {exc}", file=sys.stderr)
        return 2

    v = validate_document(doc, args.result, not args.no_artifact_check)
    report = {
        "valid": not v.errors,
        "error_count": len(v.errors),
        "warning_count": len(v.warnings),
        "errors": v.errors,
        "warnings": v.warnings,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not v.errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
