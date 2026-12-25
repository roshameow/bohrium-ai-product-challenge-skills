#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mechanical completeness checklist for a delivered review directory.

Advisory, offline, standard library only. It does NOT assign an official score
and does not claim to replace the organizer's rubric or a model comparison. It
answers one narrow question a reviewer (or a base-vs-Skill comparison) can
recheck: how many structural, evidence and traceability properties does this
delivered output directory satisfy?

    python3 -X utf8 scripts/evaluate_result.py --result /app/output --input /input
    python3 -X utf8 scripts/evaluate_result.py --result base-out --compare skill-out

Exit code 0 always for a readable result; 2 when the result cannot be read.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import slr_core as core  # noqa: E402


def _load(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _basis_ok(value):
    return isinstance(value, dict) and all(
        key in value for key in ("field", "offending_value", "limit"))


def _locators(obj):
    """Collect evidence-like locator dicts from a JSON structure."""
    found = []
    if isinstance(obj, dict):
        if ("excerpt" in obj and ("pointer" in obj or "path" in obj)):
            found.append(obj)
        for value in obj.values():
            found.extend(_locators(value))
    elif isinstance(obj, list):
        for value in obj:
            found.extend(_locators(value))
    return found


def evaluate(result_dir, input_dir=None):
    if os.path.isdir(result_dir):
        result_path = os.path.join(result_dir, "result.json")
    else:
        result_path = result_dir
        result_dir = os.path.dirname(result_dir) or "."
    result = _load(result_path)
    if not isinstance(result, dict):
        return {"ok": False, "error": "result.json unreadable: %s" % result_path,
                "checks": []}
    substantive = _load(os.path.join(result_dir, "substantive_result.json")) or {}
    protocol = _load(os.path.join(result_dir, "protocol.json")) or \
        substantive.get("protocol") or {}
    screening = _load(os.path.join(result_dir, "screening_log.json")) or \
        substantive.get("screening_log") or {}
    change_log = _load(os.path.join(result_dir, "change_log.json")) or \
        substantive.get("change_log") or {}
    synthesis = _load(os.path.join(result_dir, "synthesis.json")) or {}
    review_path = os.path.join(result_dir, "review.md")
    review_text = ""
    if os.path.isfile(review_path):
        try:
            review_text = open(review_path, "r", encoding="utf-8").read()
        except OSError:
            review_text = ""

    checks = []

    def check(check_id, passed, measured, expectation):
        checks.append({"id": check_id, "pass": bool(passed),
                       "measured": measured, "expectation": expectation})

    check("result_keys", bool(result.get("case_id")) and bool(result.get("status")),
          {"case_id": result.get("case_id"), "status": result.get("status")},
          "result.json carries case_id and status")

    prisma = substantive.get("prisma") or result.get("prisma") or {}
    if isinstance(prisma, dict) and "reconciles" in prisma:
        reconciles = bool(prisma.get("reconciles"))
        computed = None
    else:
        computes = prisma.get("full_text_assessed")
        included = prisma.get("included")
        reconciles = (isinstance(prisma.get("identified"), int) and
                      prisma.get("identified") == prisma.get("duplicates_removed", 0)
                      + prisma.get("screened", -1) and
                      isinstance(computes, int) and isinstance(included, int) and
                      computes == prisma.get("full_text_not_retrieved", 0)
                      + prisma.get("excluded_full_text", 0) + included
                      + prisma.get("pending", 0))
        computed = dict(prisma) if prisma else None
    check("prisma_reconciles", reconciles, computed or prisma,
          "identified = duplicates + screened and assessed = not-retrieved + excluded + included + pending")

    records = (screening.get("records") or {}) if isinstance(screening, dict) else {}
    identified = prisma.get("identified") if isinstance(prisma, dict) else None
    coverage_ok = (isinstance(identified, int) and len(records) == identified)
    reasons_ok = bool(records) and all(
        entry.get("final_reason") or entry.get("reason") for entry in records.values())
    codes_ok = all(
        entry.get("exclusion_code") for entry in records.values()
        if (entry.get("final_decision") or entry.get("decision")) == "exclude")
    basis_ok = bool(records) and all(_basis_ok(entry.get("basis"))
                                     for entry in records.values())
    locators_ok = bool(records) and all(
        bool(entry.get("evidence") or (entry.get("title_abstract") or {}).get("evidence"))
        for entry in records.values())
    check("screening_rows_cover_all_records", coverage_ok,
          {"rows": len(records), "identified": identified},
          "one screening row per identified record")
    check("screening_every_row_has_reason", reasons_ok,
          {"rows_with_reason": sum(1 for e in records.values()
                                   if e.get("final_reason") or e.get("reason")),
           "rows": len(records)}, "every row has a reason")
    check("screening_exclusions_have_codes", codes_ok,
          {"excluded_without_code": [rid for rid, e in records.items()
                                     if (e.get("final_decision") or e.get("decision")) == "exclude"
                                     and not e.get("exclusion_code")]},
          "every exclude decision carries an exclusion_code")
    check("screening_decisions_have_basis", basis_ok,
          {"rows_with_basis": sum(1 for e in records.values() if _basis_ok(e.get("basis")))},
          "every decision carries basis={field, offending_value, limit}")
    check("screening_rows_have_locators", locators_ok,
          {"rows_with_locator": sum(1 for e in records.values()
                                    if e.get("evidence") or
                                    (e.get("title_abstract") or {}).get("evidence"))},
          "every screening row carries at least one evidence locator")

    eligibility = protocol.get("eligibility") or {}
    criteria = eligibility.get("criteria") or []
    version = eligibility.get("criteria_version")
    check("criteria_versioned_before_screening",
          bool(criteria) and isinstance(version, str) and version.startswith("criteria-v1-"),
          {"criteria": len(criteria), "criteria_version": version},
          "compiled criteria version recorded before screening")

    search = protocol.get("search") or {}
    query_ok = bool(search.get("query_string"))
    metadata_ok = all(key in search for key in
                      ("databases_requested", "execution_date", "limits"))
    check("executable_search_query", query_ok and metadata_ok,
          {"query_string": search.get("query_string"),
           "databases": search.get("databases_requested"),
           "execution_date": search.get("execution_date"),
           "limits": search.get("limits")},
          "executable query, databases, execution date and limits recorded")

    claims = substantive.get("claims") or []
    if not claims and isinstance(synthesis, dict):
        claims = synthesis.get("claims") or []
    claim_evidence_ok = bool(claims) and all(
        claim.get("evidence") or claim.get("support") for claim in claims)
    claim_basis_ok = bool(claims) and all(_basis_ok(claim.get("basis"))
                                          for claim in claims)
    check("claims_have_evidence_or_support", claim_evidence_ok,
          {"claims": len(claims),
           "with_evidence": sum(1 for c in claims if c.get("evidence")),
           "with_support": sum(1 for c in claims if c.get("support"))},
          "every synthesis claim carries evidence locators or record support")
    check("claims_have_attributed_basis", claim_basis_ok,
          {"claims_with_basis": sum(1 for c in claims if _basis_ok(c.get("basis")))},
          "every claim carries basis={field, offending_value, limit}")

    uncertainty = substantive.get("uncertainty") or result.get("uncertainty") or {}
    limitations = uncertainty.get("limitations") if isinstance(uncertainty, dict) else None
    check("uncertainty_and_boundaries",
          bool(limitations) and isinstance(uncertainty, dict),
          {"limitations": len(limitations or []),
           "conflicts": len(substantive.get("conflicts") or []),
           "gaps": len(substantive.get("research_gaps") or [])},
          "uncertainty limitations, conflicts and gaps are present")

    proposal = substantive.get("proposal") or {}
    proposals = proposal.get("bounded_proposals") or []
    if not proposals and isinstance(result.get("proposal"), list):
        proposals = result.get("proposal") or []
    proposal_ok = bool(proposals) and all(
        isinstance(item, dict) and item.get("constraints") and
        (item.get("status") in ("not_tested", "proposed", "untested")) for item in proposals)
    check("bounded_proposals_with_constraints", proposal_ok,
          {"proposals": len(proposals),
           "with_constraints": sum(1 for p in proposals
                                   if isinstance(p, dict) and p.get("constraints"))},
          "proposals exist, carry explicit constraints and are marked not tested")

    matrix = substantive.get("conflict_matrix") or synthesis.get("conflict_matrix") or \
        result.get("conflict_matrix")
    check("conflict_matrix_present", isinstance(matrix, list),
          {"groups": len(matrix) if isinstance(matrix, list) else 0},
          "conflict evidence matrix present (may be empty when no outcome group has conflict)")

    headings = ["Search strategy", "Eligibility criteria", "Screening", "Synthesis",
                "Uncertainty", "proposal"]
    lower = review_text.lower()
    missing_headings = [h for h in headings if h.lower() not in lower]
    check("review_report_sections",
          bool(review_text) and not missing_headings,
          {"review_chars": len(review_text), "missing_headings": missing_headings},
          "review.md contains search, criteria, screening, synthesis, uncertainty and proposal sections")

    check("change_log_present",
          isinstance(change_log, dict) and bool(change_log.get("criteria_version")),
          {"keys": sorted(change_log.keys())[:12] if isinstance(change_log, dict) else []},
          "change_log.json records criteria version and applied changes")

    locator_total, locator_resolved, unresolved = 0, 0, []
    if input_dir:
        case, _meta = core.load_case(input_dir)
        sources = [substantive, result, screening]
        seen = set()
        for obj in sources:
            for ev in _locators(obj):
                key = json.dumps(ev, sort_keys=True, ensure_ascii=False)
                if key in seen:
                    continue
                seen.add(key)
                locator_total += 1
                ok, detail = core.resolve_evidence(input_dir, case, ev)
                if ok:
                    locator_resolved += 1
                else:
                    unresolved.append({"locator": ev, "detail": detail})
        check("evidence_locators_resolve_against_input",
              locator_total > 0 and locator_resolved == locator_total,
              {"total": locator_total, "resolved": locator_resolved,
               "unresolved_sample": unresolved[:5]},
              "every evidence locator re-resolves against case.json/material files")
    else:
        check("evidence_locators_resolve_against_input", None,
              {"skipped": "pass --input to re-resolve locators"},
              "run with --input to verify locators")

    measured = [c for c in checks if c["pass"] is not None]
    passed = sum(1 for c in measured if c["pass"])
    return {"result_dir": result_dir, "checks": checks,
            "passed": passed, "total": len(measured),
            "failed_checks": [c["id"] for c in measured if not c["pass"]],
            "note": ("mechanical completeness checklist only; not an official score, "
                     "not a model run, and not a substitute for the organizer's rubric")}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", required=True,
                        help="output directory or result.json path")
    parser.add_argument("--input", help="input case directory used to re-resolve locators")
    parser.add_argument("--compare", help="second output directory/result.json to compare")
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    payload = evaluate(args.result, args.input)
    if args.compare:
        other = evaluate(args.compare, args.input)
        payload["comparison"] = {
            "a": {"result_dir": payload["result_dir"], "passed": payload.get("passed"),
                  "total": payload.get("total"),
                  "failed_checks": payload.get("failed_checks")},
            "b": {"result_dir": other.get("result_dir"), "passed": other.get("passed"),
                  "total": other.get("total"),
                  "failed_checks": other.get("failed_checks")},
            "delta_passed": (other.get("passed") or 0) - (payload.get("passed") or 0),
            "note": ("counts of the same mechanical checklist applied to both delivered "
                     "output directories; not an official judge score"),
        }
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
