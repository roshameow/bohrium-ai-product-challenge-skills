#!/usr/bin/env python3
"""Deterministic structural validator for source-bound audit result.json.

Uses only Python's standard library. It validates structure and traceability; it
cannot certify that scientific judgments or quotations are correct.
"""

from __future__ import annotations

import argparse
import datetime as dt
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
COMPONENT_VERDICTS = {
    "match",
    "narrower",
    "broader",
    "different",
    "opposite",
    "missing_in_source",
    "unresolved",
}
NUMERIC_RESULTS = {"consistent", "rounding_only", "mismatch", "unresolved"}
SOURCE_VERSIONS = {"preprint", "accepted_manuscript", "version_of_record", "later_version", "unknown"}
SOURCE_STATUS = {"current", "corrected", "retracted", "expression_of_concern", "withdrawn", "unknown"}
CLAIM_IMPACT = {"unchanged", "narrowed", "superseded", "corrected_value", "unreliable", "disputed", "unresolved"}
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
    keys = {"source_id", "locator", "quote", "extraction_quality"}
    if not require_keys(v, item, keys, path):
        return
    for key in ("source_id", "locator", "quote"):
        if not nonempty_string(item.get(key)):
            v.err(f"{path}.{key}", "must be a nonempty string")
    quote = item.get("quote")
    if isinstance(quote, str) and len(quote.strip()) < 2:
        v.err(f"{path}.quote", "quote is too short to be reviewable")
    locator = item.get("locator")
    if isinstance(locator, str):
        low = locator.strip().lower()
        if low in {"unknown", "n/a", "none"}:
            v.err(f"{path}.locator", "must be a reproducible locator, not a placeholder")
        elif len(low) < 8 or ("/" not in low and not any(token in low for token in (
            " p.", "page", "line", "§", "section", "paragraph", "para", "table", "figure", "fig.", "row", "record", "notice", "abstract", "doi:"
        ))):
            v.warn(f"{path}.locator", "may be too generic; prefer page/section/line/table/figure/row/record precision")
    if not nonempty_string(item.get("extraction_quality")):
        v.err(f"{path}.extraction_quality", "must be a nonempty string")


def validate_component_checks(v: Validation, cs: dict[str, Any], path: str, comparison_count: int) -> None:
    checks = cs.get("component_checks")
    if not isinstance(checks, list) or not checks:
        v.err(f"{path}.component_checks", "must be a nonempty array for citation findings")
        return
    verdicts: list[str] = []
    for i, item in enumerate(checks):
        p = f"{path}.component_checks[{i}]"
        if not require_keys(v, item, {"component", "manuscript_value", "source_value", "verdict", "evidence_refs"}, p):
            continue
        if not nonempty_string(item.get("component")):
            v.err(f"{p}.component", "must be nonempty")
        if not nonempty_string(item.get("manuscript_value")):
            v.err(f"{p}.manuscript_value", "must be nonempty")
        if item.get("source_value") is not None and not nonempty_string(item.get("source_value")):
            v.err(f"{p}.source_value", "must be a nonempty string or null")
        verdict = item.get("verdict")
        if verdict not in COMPONENT_VERDICTS:
            v.err(f"{p}.verdict", f"must be one of {sorted(COMPONENT_VERDICTS)}")
        else:
            verdicts.append(verdict)
        refs = item.get("evidence_refs")
        if not isinstance(refs, list):
            v.err(f"{p}.evidence_refs", "must be an array")
        elif verdict != "unresolved" and not refs:
            v.err(f"{p}.evidence_refs", "must be nonempty for a resolved component verdict")
        else:
            for ref in refs:
                match = re.fullmatch(r"comparison_evidence\[(\d+)\]", ref) if isinstance(ref, str) else None
                if not match or int(match.group(1)) >= comparison_count:
                    v.err(f"{p}.evidence_refs", f"invalid or out-of-range comparison evidence reference {ref!r}")

    label = cs.get("label")
    has_match = "match" in verdicts
    has_scope_gap = any(x in {"narrower", "broader", "missing_in_source"} for x in verdicts)
    has_direct_conflict = any(x in {"opposite", "different"} for x in verdicts)
    has_unresolved = "unresolved" in verdicts
    if label == "not_verifiable" and not has_unresolved:
        v.err(path, "not_verifiable requires at least one unresolved material component")
    elif label == "contradicted" and not has_direct_conflict:
        v.err(path, "contradicted requires direct incompatible component evidence")
    elif label == "fully_supported" and any(x != "match" for x in verdicts):
        v.err(path, "fully_supported requires all component verdicts to match")
    elif label == "partially_supported" and not (has_match and has_scope_gap) or (
        label == "partially_supported" and (has_direct_conflict or has_unresolved)
    ):
        v.err(path, "partially_supported requires match plus scope/coverage gap, with no direct conflict or unresolved component")
    elif label == "not_supported" and (has_match or has_direct_conflict or has_unresolved):
        v.err(path, "not_supported requires no match, direct conflict, or unresolved component")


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
            validate_component_checks(v, cs, f"{p}.citation_support", len(comparison) if isinstance(comparison, list) else 0)
            if cs.get("label") == "not_verifiable":
                if f.get("verification_state") != "unverified" or f.get("disposition") != "needs_verification":
                    v.err(p, "not_verifiable citation must be needs_verification and unverified")
                replacement = f.get("revision", {}).get("replacement_text") if isinstance(f.get("revision"), dict) else None
                if isinstance(replacement, str) and replacement.strip():
                    v.err(f"{p}.revision.replacement_text", "must be empty when material citation evidence is unresolved")

    source_status = f.get("source_status")
    if f.get("finding_type") == "source_status_risk" and source_status is None:
        v.err(f"{p}.source_status", "is required for source_status_risk findings")
    if source_status is not None:
        sp = f"{p}.source_status"
        if require_keys(v, source_status, {"checked_as_of", "version", "status", "status_evidence_refs", "claim_impact"}, sp):
            checked_as_of = source_status.get("checked_as_of")
            if not nonempty_string(checked_as_of):
                v.err(f"{sp}.checked_as_of", "must be nonempty")
            else:
                try:
                    dt.datetime.fromisoformat(checked_as_of.replace("Z", "+00:00"))
                except ValueError:
                    try:
                        dt.date.fromisoformat(checked_as_of)
                    except ValueError:
                        v.err(f"{sp}.checked_as_of", "must be an ISO-8601 date or timestamp")
            if source_status.get("version") not in SOURCE_VERSIONS:
                v.err(f"{sp}.version", f"must be one of {sorted(SOURCE_VERSIONS)}")
            if source_status.get("status") not in SOURCE_STATUS:
                v.err(f"{sp}.status", f"must be one of {sorted(SOURCE_STATUS)}")
            status_refs = source_status.get("status_evidence_refs")
            if not isinstance(status_refs, list):
                v.err(f"{sp}.status_evidence_refs", "must be an array")
            elif source_status.get("status") != "unknown" and not status_refs:
                v.err(f"{sp}.status_evidence_refs", "must be nonempty for a resolved status")
            else:
                for ref in status_refs:
                    match = re.fullmatch(r"comparison_evidence\[(\d+)\]", ref) if isinstance(ref, str) else None
                    if not match or int(match.group(1)) >= (len(comparison) if isinstance(comparison, list) else 0):
                        v.err(f"{sp}.status_evidence_refs", f"invalid or out-of-range comparison evidence reference {ref!r}")
            if source_status.get("claim_impact") not in CLAIM_IMPACT:
                v.err(f"{sp}.claim_impact", f"must be one of {sorted(CLAIM_IMPACT)}")
            if source_status.get("status") == "unknown" and f.get("verification_state") == "verified":
                v.err(sp, "unknown source status cannot support verification_state=verified")

    numeric = f.get("numeric_check")
    if f.get("finding_type") in {"numerical_error", "statistical_inconsistency"} and numeric is None:
        v.err(f"{p}.numeric_check", "is required for numerical/statistical inconsistency findings")
    if numeric is not None:
        np = f"{p}.numeric_check"
        if require_keys(v, numeric, {"expression", "inputs", "reported", "expected", "basis", "tolerance", "difference", "result"}, np):
            if not nonempty_string(numeric.get("expression")):
                v.err(f"{np}.expression", "must be nonempty")
            inputs = numeric.get("inputs")
            if not isinstance(inputs, list) or not inputs:
                v.err(f"{np}.inputs", "must be a nonempty array")
            else:
                for i, item in enumerate(inputs):
                    if not isinstance(item, dict) or not nonempty_string(item.get("name")) or not isinstance(item.get("value"), (int, float)) or isinstance(item.get("value"), bool) or not nonempty_string(item.get("unit")):
                        v.err(f"{np}.inputs[{i}]", "must contain name, numeric value, and nonempty unit")
            for key in ("reported", "expected"):
                item = numeric.get(key)
                value_ok = isinstance(item, dict) and isinstance(item.get("value"), (int, float)) and not isinstance(item.get("value"), bool)
                if not value_ok or not nonempty_string(item.get("unit") if isinstance(item, dict) else None):
                    v.err(f"{np}.{key}", "must contain numeric value and nonempty unit")
            basis = numeric.get("basis")
            if not isinstance(basis, dict):
                v.err(f"{np}.basis", "must be an object")
            else:
                for key in ("population", "comparator", "denominator"):
                    if not nonempty_string(basis.get(key)):
                        v.err(f"{np}.basis.{key}", "must be explicit; use 'not applicable: <reason>' when appropriate")
            reported = numeric.get("reported") if isinstance(numeric.get("reported"), dict) else {}
            expected = numeric.get("expected") if isinstance(numeric.get("expected"), dict) else {}
            if reported.get("unit") != expected.get("unit") and not nonempty_string(numeric.get("conversion")):
                v.err(np, "different reported/expected units require an explicit conversion")
            if not nonempty_string(numeric.get("tolerance")):
                v.err(f"{np}.tolerance", "must be nonempty")
            if not nonempty_string(numeric.get("difference")):
                v.err(f"{np}.difference", "must be nonempty")
            if numeric.get("result") not in NUMERIC_RESULTS:
                v.err(f"{np}.result", f"must be one of {sorted(NUMERIC_RESULTS)}")

    if f.get("verification_state") == "unverified" and f.get("disposition") not in {"needs_verification", "advisory"}:
        v.err(p, "unverified item must be needs_verification or advisory")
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
                v.err("status", f"success is dishonest with non-complete facets: {', '.join(sorted(partial))}")
            for facet, entry in coverage.items():
                if isinstance(entry, dict) and entry.get("state") == "complete" and entry.get("checked") == 0:
                    notes = entry.get("notes")
                    if not isinstance(notes, str) or not notes.strip().lower().startswith("not applicable:"):
                        v.err(f"result.coverage.{facet}", "success with checked=0 requires notes beginning 'not applicable:'")
        if result.get("not_assessed"):
            v.err("status", "success is dishonest with nonempty not_assessed")
        if doc.get("uncertainties"):
            v.err("status", "success is dishonest with unresolved uncertainties; use partial")

    if check_artifacts and isinstance(evidence, dict):
        base = result_path.parent

        def resolve_ref(rel: str) -> Path:
            p = Path(rel)
            return p if p.is_absolute() else base / p

        refs: list[str] = []
        for key in ("source_register", "claim_ledger", "audit_log", "locator_map"):
            x = evidence.get(key)
            if isinstance(x, str):
                refs.append(x)
        arts = evidence.get("artifacts")
        if isinstance(arts, list):
            refs.extend(x for x in arts if isinstance(x, str))
        for rel in refs:
            candidate = resolve_ref(rel)
            if not candidate.exists():
                v.err("evidence", f"referenced artifact does not exist: {candidate}")

        source_ids: set[str] = set()
        source_ref = evidence.get("source_register")
        if isinstance(source_ref, str) and resolve_ref(source_ref).exists():
            try:
                source_doc = json.loads(resolve_ref(source_ref).read_text(encoding="utf-8"))
                sources = source_doc.get("sources") if isinstance(source_doc, dict) else None
                if not isinstance(sources, list):
                    v.err("evidence.source_register", "must contain a sources array")
                else:
                    for i, source in enumerate(sources):
                        sid = source.get("source_id") if isinstance(source, dict) else None
                        if not nonempty_string(sid):
                            v.err(f"evidence.source_register.sources[{i}].source_id", "must be nonempty")
                        elif sid in source_ids:
                            v.err(f"evidence.source_register.sources[{i}].source_id", "duplicate source ID")
                        else:
                            source_ids.add(sid)
            except (OSError, json.JSONDecodeError) as exc:
                v.err("evidence.source_register", f"cannot parse JSON: {exc}")

        claim_ids: set[str] = set()
        claim_ref = evidence.get("claim_ledger")
        if isinstance(claim_ref, str) and resolve_ref(claim_ref).exists():
            try:
                claim_doc = json.loads(resolve_ref(claim_ref).read_text(encoding="utf-8"))
                claims = claim_doc.get("claims") if isinstance(claim_doc, dict) else None
                if not isinstance(claims, list):
                    v.err("evidence.claim_ledger", "must contain a claims array")
                else:
                    for i, claim in enumerate(claims):
                        cp = f"evidence.claim_ledger.claims[{i}]"
                        cid = claim.get("claim_id") if isinstance(claim, dict) else None
                        if not isinstance(cid, str) or not CLAIM_RE.match(cid):
                            v.err(f"{cp}.claim_id", "must match C###")
                        elif cid in claim_ids:
                            v.err(f"{cp}.claim_id", "duplicate claim ID")
                        else:
                            claim_ids.add(cid)
                        if isinstance(claim, dict):
                            routes = 0
                            if isinstance(claim.get("finding_ids"), list) and claim.get("finding_ids"):
                                routes += 1
                            if nonempty_string(claim.get("pass_check_id")):
                                routes += 1
                            if nonempty_string(claim.get("not_assessed_id")):
                                routes += 1
                            if routes != 1:
                                v.err(cp, "must have exactly one populated outcome route: finding_ids, pass_check_id, or not_assessed_id")
            except (OSError, json.JSONDecodeError) as exc:
                v.err("evidence.claim_ledger", f"cannot parse JSON: {exc}")

        if isinstance(result, dict) and isinstance(result.get("findings"), list):
            result_finding_ids = {
                x.get("finding_id") for x in result["findings"]
                if isinstance(x, dict) and nonempty_string(x.get("finding_id"))
            }
            pass_ids = {
                x.get("check_id") for x in result.get("checks_passed", [])
                if isinstance(x, dict) and nonempty_string(x.get("check_id"))
            }
            not_assessed_ids = {
                x.get("not_assessed_id") for x in result.get("not_assessed", [])
                if isinstance(x, dict) and nonempty_string(x.get("not_assessed_id"))
            }
            if isinstance(claim_ref, str) and resolve_ref(claim_ref).exists():
                try:
                    claims_for_refs = json.loads(resolve_ref(claim_ref).read_text(encoding="utf-8")).get("claims", [])
                    for i, claim in enumerate(claims_for_refs):
                        if not isinstance(claim, dict):
                            continue
                        cp = f"evidence.claim_ledger.claims[{i}]"
                        for fid in claim.get("finding_ids", []) if isinstance(claim.get("finding_ids"), list) else []:
                            if fid not in result_finding_ids:
                                v.err(f"{cp}.finding_ids", f"unknown finding ID {fid!r}")
                        pid = claim.get("pass_check_id")
                        if nonempty_string(pid) and pid not in pass_ids:
                            v.err(f"{cp}.pass_check_id", f"unknown check ID {pid!r}")
                        nid = claim.get("not_assessed_id")
                        if nonempty_string(nid) and nid not in not_assessed_ids:
                            v.err(f"{cp}.not_assessed_id", f"unknown not-assessed ID {nid!r}")
                except (OSError, json.JSONDecodeError) as exc:
                    v.err("evidence.claim_ledger", f"cannot re-read JSON for outcome references: {exc}")

            for i, finding in enumerate(result["findings"]):
                if not isinstance(finding, dict):
                    continue
                for cid in finding.get("claim_ids", []):
                    if claim_ids and cid not in claim_ids:
                        v.err(f"result.findings[{i}].claim_ids", f"unknown claim ID {cid!r}")
                for group in ("manuscript_evidence", "comparison_evidence"):
                    for j, item in enumerate(finding.get(group, [])):
                        sid = item.get("source_id") if isinstance(item, dict) else None
                        if source_ids and sid not in source_ids:
                            v.err(f"result.findings[{i}].{group}[{j}].source_id", f"unknown source ID {sid!r}")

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
