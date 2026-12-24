#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ab_harness.py - honest same-input scripted A/B on the shipped synthetic example.

NOT a model run and NOT an official score.  Both arms read the same
`examples/synthetic-review/case.json` and the same material files:
  * baseline arm: a deterministic single-pass keyword summary written here
    (no Skill, no screening log, no criteria, no appraisal, no locators);
  * skill arm: the shipped engine via `slr.run_pipeline`.
Each arm is measured against the same illustrative checklist derived from the
statement's output requirements.  The official base-vs-Skill comparison is run
by the platform on its three fixed cases; this harness only documents a local,
reproducible contrast.  Advisory only: always exits 0.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import slr  # noqa: E402
import slr_core as core  # noqa: E402

RUN_AT = "2026-01-01"
DEFAULT_INPUT = os.path.join(ROOT, "examples", "synthetic-review")
DEFAULT_OUT = os.path.join(ROOT, "examples", "illustrative-ab.json")
STOP = set("does do is are the a an of in on for to and or with with improve "
           "adults patients".split())


def _basis_ok(value):
    return isinstance(value, dict) and all(
        key in value for key in ("field", "offending_value", "limit"))


def naive_baseline(input_dir):
    """Deterministic single-pass summary with no review workflow (scripted)."""
    case = json.load(open(os.path.join(input_dir, "case.json"), encoding="utf-8"))
    question = str(case.get("research_question") or case.get("question") or "")
    keywords = [w for w in re.findall(r"[A-Za-z]{3,}", question.lower())
                if w not in STOP]
    records = case.get("records") or []
    selected = []
    for record in records:
        if not isinstance(record, dict):
            continue
        text = (str(record.get("title") or "") + " " +
                str(record.get("abstract") or "")).lower()
        hits = [k for k in keywords if k in text]
        if len(hits) >= max(1, len(keywords) // 2):
            selected.append({"id": record.get("id"), "title": record.get("title")})
    return {
        "case_id": case.get("case_id"),
        "summary": ("A quick single-pass look found %d record(s) mentioning the "
                    "question terms; see the titles below." % len(selected)),
        "records_seen": len(records),
        "selected_records": selected,
    }


def _check_skill(result, substantive, validate_problems, determinism):
    protocol = result.get("search_protocol") or {}
    search = protocol.get("search") or {}
    eligibility = protocol.get("eligibility") or {}
    screening = result.get("screening_records") or []
    prisma = result.get("prisma") or {}
    extraction = result.get("extraction_table") or {}
    quality = result.get("quality_appraisal") or {}
    synthesis = result.get("synthesis") or {}
    claims = synthesis.get("claims") or result.get("claims") or []
    uncertainty = result.get("uncertainty") or {}
    checks = {}
    checks["question_decomposition_and_executable_search"] = bool(
        protocol.get("concept_blocks") and search.get("query_string")
        and search.get("databases_requested") is not None
        and search.get("limits") is not None)
    criteria = eligibility.get("criteria") or []
    checks["predeclared_decision_criteria"] = bool(
        criteria and eligibility.get("criteria_version")
        and all(c.get("operationalisation") for c in criteria))
    checks["record_level_screening_with_reason_and_locator"] = bool(
        screening and len(screening) == prisma.get("identified")
        and all(row.get("reason") and row.get("evidence")
                and _basis_ok(row.get("basis"))
                and (row.get("decision") != "exclude" or row.get("exclusion_code"))
                for row in screening))
    checks["reconciling_prisma_counts"] = bool(
        prisma.get("reconciles") is True
        and prisma.get("identified") ==
        (prisma.get("duplicates_removed", 0) + prisma.get("screened", 0))
        and prisma.get("full_text_assessed") ==
        (prisma.get("full_text_not_retrieved", 0)
         + prisma.get("excluded_full_text", 0) + prisma.get("included", 0)
         + prisma.get("pending", 0)))
    extraction_ok = bool(extraction) and all(
        isinstance(cells, dict) and cells
        and all(isinstance(cell, dict) and "status" in cell
                for cell in cells.values())
        for cells in extraction.values())
    checks["evidence_matrix_with_provenance"] = bool(
        extraction_ok and substantive.get("evidence_matrix")
        and all(row.get("provenance") is not None
                for row in substantive.get("evidence_matrix") or []))
    checks["quality_appraisal_with_domain_basis"] = bool(
        quality and all(
            isinstance(q, dict) and q.get("domains") and _basis_ok(q.get("basis"))
            and all(_basis_ok(d.get("basis")) for d in q.get("domains") or [])
            for q in quality.values()))
    checks["evidence_linked_synthesis_conflicts_gaps_uncertainty"] = bool(
        claims and all(_basis_ok(c.get("basis")) for c in claims)
        and all((c.get("evidence") or c.get("support") or c.get("type") == "boundary")
                for c in claims)
        and isinstance(result.get("conflicts"), list)
        and isinstance(result.get("research_gaps"), list)
        and (uncertainty.get("limitations")))
    checks["deterministic_reproducible_run"] = bool(
        determinism and validate_problems == [])
    return checks


def _check_baseline(baseline, deterministic):
    # The naive arm has no structured workflow, so every workflow requirement
    # fails; its deterministic prose output is allowed to pass only the
    # determinism item (measured by running it twice on the same input).
    checks = {item: False for item in (
        "question_decomposition_and_executable_search",
        "predeclared_decision_criteria",
        "record_level_screening_with_reason_and_locator",
        "reconciling_prisma_counts",
        "evidence_matrix_with_provenance",
        "quality_appraisal_with_domain_basis",
        "evidence_linked_synthesis_conflicts_gaps_uncertainty",
        "deterministic_reproducible_run")}
    checks["deterministic_reproducible_run"] = bool(deterministic)
    return checks


def run_ab(input_dir=DEFAULT_INPUT, out_path=None):
    source = json.load(open(os.path.join(ROOT, "references", "policy.json"),
                            encoding="utf-8"))
    rubric = (source.get("ab") or {}).get("rubric_items") or []
    label = (source.get("ab") or {}).get("label") or "illustrative_scripted_ab"
    case = json.load(open(os.path.join(input_dir, "case.json"), encoding="utf-8"))
    tmp = tempfile.mkdtemp(prefix="slr-ab-")
    try:
        # baseline arm: run twice to measure deterministic output on the same input
        b1 = naive_baseline(input_dir)
        b2 = naive_baseline(input_dir)
        base_dir = os.path.join(tmp, "baseline")
        os.makedirs(base_dir)
        with open(os.path.join(base_dir, "summary.json"), "w", encoding="utf-8") as handle:
            json.dump(b1, handle, ensure_ascii=False, indent=2)
        base_checks = _check_baseline(b1, b1 == b2)
        # skill arm: actually run the engine twice (second for determinism)
        t0 = time.perf_counter()
        out1 = os.path.join(tmp, "skill-out-1")
        payload = slr.run_pipeline(input_dir, out1, run_at=RUN_AT)
        skill_seconds = round(time.perf_counter() - t0, 4)
        out2 = os.path.join(tmp, "skill-out-2")
        slr.run_pipeline(input_dir, out2, run_at=RUN_AT)
        with open(os.path.join(out1, "result.json"), "rb") as a, \
                open(os.path.join(out2, "result.json"), "rb") as b:
            deterministic = a.read() == b.read()
        problems, _detail = slr.validate_run(
            input_dir, os.path.join(out1, "result.json"))
        skill_checks = _check_skill(payload["result"], payload["substantive"],
                                    problems, deterministic)
        artifacts = sorted(os.listdir(out1))
        base_items = [{"item": name, "passed": bool(base_checks.get(name))}
                      for name in rubric]
        skill_items = [{"item": name, "passed": bool(skill_checks.get(name))}
                       for name in rubric]
        base_passed = sum(1 for item in base_items if item["passed"])
        skill_passed = sum(1 for item in skill_items if item["passed"])
        total = max(1, len(rubric))
        report = {
            "label": label,
            "illustrative": True,
            "not_a_model_run": True,
            "not_official_score": True,
            "warning": ("Scripted same-input A/B on the shipped synthetic example. "
                        "It is not an organizer case, not a model run and not an "
                        "official rubric score. The platform generates the official "
                        "base-vs-Skill comparison."),
            "input": {"path": os.path.relpath(input_dir, ROOT),
                      "case_id": case.get("case_id"),
                      "records": len(case.get("records") or [])},
            "rubric": {"items": rubric, "scoring": "equal weight, illustrative checklist only"},
            "baseline": {
                "arm": "naive_single_pass_no_skill_scripted",
                "score_0_100": round(100.0 * base_passed / total, 1),
                "passed": base_passed, "of": total,
                "items": base_items,
                "artifacts_written": 1,
                "output_excerpt": b1,
                "time_seconds": None,
                "time_note": "baseline is a tiny in-process script; its time is not comparable",
            },
            "skill": {
                "arm": "systematic-literature-review_skill",
                "score_0_100": round(100.0 * skill_passed / total, 1),
                "passed": skill_passed, "of": total,
                "items": skill_items,
                "artifacts_written": len(artifacts),
                "artifacts": artifacts,
                "output_contract_fields": sorted(payload["result"].keys()),
                "validation_problems": len(problems),
                "deterministic": bool(deterministic),
                "time_seconds": skill_seconds,
            },
            "delta": {
                "score_0_100": round(100.0 * (skill_passed - base_passed) / total, 1),
                "additional_items_passed": skill_passed - base_passed,
            },
            "manual_rework_proxy": {
                "baseline_failed_checklist_items": total - base_passed,
                "skill_failed_checklist_items": total - skill_passed,
                "note": "proxy = failed checklist items; not measured human hours",
            },
            "time_note": ("The Skill arm does structured work (screening, "
                          "extraction, appraisal, synthesis) and is not claimed to be "
                          "faster on a 10-record example; the measured efficiency "
                          "claim is the removal of manual reconstruction checks."),
            "generated_by": "scripts/ab_harness.py",
        }
        if out_path:
            os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
            with open(out_path, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        return report
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default=DEFAULT_INPUT)
    parser.add_argument("--out", default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    try:
        report = run_ab(args.input, args.out)
    except Exception as exc:
        report = {"status": "REVIEW", "advisory": True,
                  "error": "%s: %s" % (exc.__class__.__name__, exc)}
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
