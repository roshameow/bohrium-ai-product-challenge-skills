#!/usr/bin/env python3
"""Advisory consistency lint for a parameter-optimisation result.json.

This is a lint, not a gate. It never rewrites a result and it never refuses to
accept one: a case whose declared constraints admit no feasible point, or whose
sources simply do not state a required field, is a legitimate outcome. The lint
prints what is inconsistent or missing so the writer can fix it, and exits 0
whenever the file could be read.

Exit codes:
    0  file readable (issues, if any, are reported as advisory lines)
    2  file missing or not parseable JSON
    with --strict: 1 when any advisory issue was reported

Usage:
    python3 validate_result.py --result result.json [--case case.json]
        [--engine-constants constants.json] [--json out.json] [--strict]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable

OUTER_FIELDS = {"case_id", "result", "evidence", "status", "uncertainties"}
STATUSES = {"success", "partial", "cannot_determine", "failed"}
REQUIRED_AREAS = [
    "problem_formulation",
    "search_strategy",
    "candidate_evaluations",
    "sensitivity",
    "recommended_setting",
    "risks_and_exceptions",
    "confirmation_items",
]
CANDIDATE_STATUSES = {"feasible", "infeasible", "unknown"}
ATTRIBUTION_FIELDS = [
    "status",
    "failing_check",
    "field",
    "offending_value",
    "limit",
    "reason",
]
CONFIRMATION_FIELDS = [
    "question",
    "role",
    "artifact",
    "due_before_step",
    "consequence_if_unresolved",
    "state",
]
RISK_FIELDS = ["trigger", "detection", "containment", "fallback", "re_entry", "owner"]


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def find_output_contract(case: Any) -> Any:
    if not isinstance(case, dict):
        return None
    for key in ("output_contract", "outputContract", "expected_output", "output_schema"):
        if key in case:
            return case[key]
    for key in ("task", "metadata", "contract"):
        if key in case:
            found = find_output_contract(case[key])
            if found is not None:
                return found
    return None


def contract_required(contract: Any) -> list[str]:
    if not isinstance(contract, dict):
        return []
    required = contract.get("required")
    if isinstance(required, list) and all(isinstance(item, str) for item in required):
        return list(required)
    for key in ("schema", "json_schema", "result_schema"):
        found = contract_required(contract.get(key))
        if found:
            return found
    if isinstance(contract.get("properties"), dict):
        return list(contract["properties"])
    return []


def iter_evidence_refs(value: Any) -> Iterable[tuple[str, str]]:
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "evidence_id" and isinstance(child, str):
                yield key, child
            elif key.endswith("evidence_ids") and isinstance(child, list):
                for item in child:
                    if isinstance(item, str):
                        yield key, item
            else:
                yield from iter_evidence_refs(child)
    elif isinstance(value, list):
        for child in value:
            yield from iter_evidence_refs(child)


def trends(result: dict[str, Any]) -> dict[str, Any]:
    candidates = result.get("candidate_evaluations") or []
    feasible = [row for row in candidates if row.get("status") == "feasible"]
    infeasible = [row for row in candidates if row.get("status") == "infeasible"]
    unknown = [row for row in candidates if row.get("status") == "unknown"]
    return {
        "candidates": len(candidates),
        "feasible": len(feasible),
        "infeasible": len(infeasible),
        "unknown": len(unknown),
        "feasible_rows": feasible,
        "infeasible_rows": infeasible,
        "unknown_rows": unknown,
    }


def lint(result_path: Path, case_path: Path | None, constants_path: Path | None) -> dict[str, Any]:
    payload = load(result_path)
    issues: list[dict[str, str]] = []
    facts: dict[str, Any] = {}

    def issue(code: str, detail: str, severity: str = "warn") -> None:
        issues.append({"code": code, "severity": severity, "detail": detail})

    if not isinstance(payload, dict):
        return {"valid": False, "issues": [{"code": "E-ROOT", "severity": "error", "detail": "root is not an object"}], "facts": {}}

    missing_outer = sorted(OUTER_FIELDS - set(payload))
    for field in missing_outer:
        issue("E-OUTER", "outer field %r is missing" % field, "error")
    if payload.get("status") not in STATUSES:
        issue("E-STATUS", "status %r is outside %s" % (payload.get("status"), sorted(STATUSES)), "error")

    result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
    if not result:
        issue("E-RESULT", "result is missing or not an object", "error")

    for area in REQUIRED_AREAS:
        if area not in result:
            issue("W-AREA", "result.%s is missing" % area)

    evidence = payload.get("evidence") if isinstance(payload.get("evidence"), list) else []
    evidence_ids = {
        record.get("evidence_id")
        for record in evidence
        if isinstance(record, dict) and isinstance(record.get("evidence_id"), str)
    }
    facts["evidence_records"] = len(evidence)
    for record in evidence:
        if not isinstance(record, dict):
            continue
        if not record.get("locator"):
            issue("W-EVIDENCE-LOCATOR", "evidence %r has no locator" % record.get("evidence_id"))
        if record.get("located") is False:
            issue(
                "W-EVIDENCE-UNLOCATED",
                "evidence %r is cited but no source-register entry explains it" % record.get("evidence_id"),
            )
    cited = set()
    for key, evidence_id in iter_evidence_refs(result):
        cited.add(evidence_id)
        if evidence_id not in evidence_ids:
            issue("W-EVIDENCE-DANGLING", "evidence id %r is cited but absent from evidence[]" % evidence_id)
    facts["evidence_cited"] = len(cited)
    facts["evidence_dangling"] = sorted(cited - evidence_ids)

    summary = result.get("feasibility_summary") or {}
    counts = trends(result)
    facts.update({key: counts[key] for key in ("candidates", "feasible", "infeasible", "unknown")})
    if summary and counts["candidates"]:
        if summary.get("feasible") != counts["feasible"]:
            issue(
                "W-SUMMARY-MISMATCH",
                "feasibility_summary.feasible=%r but %d candidate rows are feasible"
                % (summary.get("feasible"), counts["feasible"]),
            )
        if summary.get("evaluated") is not None and summary["evaluated"] < counts["candidates"]:
            issue(
                "W-SUMMARY-MISMATCH",
                "feasibility_summary.evaluated=%r is smaller than the %d stored candidate rows"
                % (summary["evaluated"], counts["candidates"]),
            )

    for row in counts["unknown_rows"]:
        if not row.get("failing_checks") and not row.get("reason"):
            issue(
                "W-UNKNOWN-REASON",
                "candidate %r is unknown with no recorded reason" % row.get("candidate_id"),
            )
    for row in counts["infeasible_rows"]:
        attribution = row.get("attribution") or []
        if not attribution:
            issue(
                "W-ATTRIBUTION",
                "rejected candidate %r carries no attribution record" % row.get("candidate_id"),
            )
            continue
        for record in attribution:
            if not isinstance(record, dict):
                continue
            for field in ATTRIBUTION_FIELDS:
                if field not in record:
                    issue(
                        "W-ATTRIBUTION-FIELD",
                        "rejected candidate %r attribution lacks %r"
                        % (row.get("candidate_id"), field),
                    )
    if counts["infeasible"] and not (result.get("rejection_ledger") or []):
        issue("W-REJECTION-LEDGER", "infeasible candidates exist but rejection_ledger is empty")

    recommendation = result.get("recommended_setting") or {}
    rec_status = recommendation.get("status")
    if rec_status == "recommended":
        if not recommendation.get("candidate_id"):
            issue("W-REC-NO-ID", "recommended_setting.status=recommended without a candidate_id")
        if not recommendation.get("setting"):
            issue("W-REC-NO-SETTING", "recommended_setting has no setting values")
        if not recommendation.get("feasible_intervals"):
            issue("W-REC-NO-INTERVAL", "recommended_setting has no per-parameter feasible interval")
        if not recommendation.get("evidence_ids"):
            issue("W-REC-NO-EVIDENCE", "recommended_setting cites no evidence id")
        matched = [
            row for row in counts["feasible_rows"]
            if row.get("candidate_id") == recommendation.get("candidate_id")
        ]
        if not matched:
            issue(
                "W-REC-UNKNOWN-CANDIDATE",
                "recommended candidate %r is not a feasible row in candidate_evaluations"
                % recommendation.get("candidate_id"),
            )
        elif matched[0].get("setting") != recommendation.get("setting"):
            issue(
                "W-REC-SETTING-MISMATCH",
                "recommended setting differs from the same candidate row in candidate_evaluations",
            )
    elif rec_status == "none":
        if counts["feasible"]:
            issue(
                "W-REC-MISSING",
                "%d candidates are feasible but no recommendation is reported" % counts["feasible"],
            )
        if not (result.get("relaxation_analysis") or {}).get("scenarios") and not (
            result.get("relaxation_analysis") or {}
        ).get("scenarios_note"):
            issue("W-RELAXATION", "no feasible point and no relaxation analysis is reported")
    else:
        issue("W-REC-STATUS", "recommended_setting.status is %r" % (rec_status,))

    strategy = result.get("search_strategy") or {}
    if not strategy.get("chosen"):
        issue("W-SEARCH", "search_strategy.chosen is empty")
    stop = strategy.get("stop_decision") or {}
    if not stop.get("criterion"):
        issue("W-STOP", "search_strategy.stop_decision has no criterion")
    if not stop.get("evaluations_used"):
        issue("W-STOP", "search_strategy.stop_decision has no evaluations_used")
    rounds = strategy.get("rounds") or {}
    if not rounds.get("grid"):
        issue("W-ROUNDS", "search_strategy.rounds.grid is missing")
    if not rounds.get("coordinate_descent") and not rounds.get("bayes_lite"):
        issue("W-ROUNDS", "neither a coordinate-descent nor a bayes-lite round is recorded")
    bo = rounds.get("bayes_lite") or {}
    if bo and bo.get("rounds") and bo.get("seed") is None:
        issue("W-SEED", "a sequential phase is recorded without its seed")

    sensitivity = result.get("sensitivity") or {}
    if rec_status == "recommended":
        if not sensitivity.get("tornado"):
            issue("W-SENSITIVITY", "no tornado ranking reported")
        if not sensitivity.get("parameters"):
            issue("W-SENSITIVITY", "no one-at-a-time sweep reported")
        if not sensitivity.get("binding_constraints"):
            issue("W-SENSITIVITY", "no binding-constraint margin reported")
    for item in sensitivity.get("measurement_resolution") or []:
        if "distinguishable" not in item:
            issue("W-RESOLUTION", "a measurement-resolution row lacks the distinguishable flag")

    plans = result.get("plan_assessments") or []
    facts["plans"] = len(plans)
    for plan in plans:
        if not isinstance(plan, dict):
            continue
        if plan.get("status") not in CANDIDATE_STATUSES | {"indeterminate"}:
            issue("W-PLAN-STATUS", "plan %r has status %r" % (plan.get("plan_id"), plan.get("status")))
        if not plan.get("evidence_ids"):
            issue("W-PLAN-EVIDENCE", "plan %r cites no evidence id" % plan.get("plan_id"))
        if plan.get("status") == "infeasible" and not plan.get("attribution"):
            issue("W-PLAN-ATTRIBUTION", "infeasible plan %r has no attribution" % plan.get("plan_id"))
    if not plans:
        issue("W-PLANS", "no candidate plan was assessed")

    protocol = result.get("execution_ready_protocol") or {}
    if not protocol.get("steps"):
        issue("W-PROTOCOL", "execution_ready_protocol.steps is empty")

    for risk in result.get("risks_and_exceptions") or []:
        if not isinstance(risk, dict):
            continue
        for field in RISK_FIELDS:
            if not risk.get(field):
                issue("W-RISK-FIELD", "risk %r lacks %r" % (risk.get("id"), field))
    for item in result.get("confirmation_items") or []:
        if not isinstance(item, dict):
            continue
        for field in CONFIRMATION_FIELDS:
            if not item.get(field):
                issue("W-CONFIRM-FIELD", "confirmation %r lacks %r" % (item.get("id"), field))
        if item.get("state") in {"confirmed", "approved"} and not item.get("evidence_ids"):
            issue(
                "W-CONFIRM-CONFIRMED",
                "confirmation %r is marked %r without an evidence id"
                % (item.get("id"), item.get("state")),
            )
    facts["confirmation_items"] = len(result.get("confirmation_items") or [])

    contract_missing: list[str] = []
    if case_path is not None:
        try:
            case = load(case_path)
        except (OSError, json.JSONDecodeError) as exc:
            issue("W-CASE", "cannot read the case file: %s" % exc)
            case = None
        if case is not None:
            required = contract_required(find_output_contract(case))
            facts["contract_required"] = required
            for field in required:
                if field not in result:
                    contract_missing.append(field)
                    issue("W-CONTRACT", "case output_contract requires %r and result lacks it" % field)
                elif result.get(field) in (None, {}, [], ""):
                    contract_missing.append(field)
                    issue(
                        "W-CONTRACT-NULL",
                        "case output_contract requires %r and result carries it as null/empty; "
                        "the gap must be explained in uncertainties" % field,
                    )
            case_id = case.get("case_id") or case.get("id") if isinstance(case, dict) else None
            if case_id and payload.get("case_id") and case_id != payload["case_id"]:
                issue(
                    "W-CASE-ID",
                    "result case_id %r differs from the case file %r"
                    % (payload["case_id"], case_id),
                )

    scope = result.get("optimisation_scope") or {}
    if constants_path is not None:
        try:
            published = load(constants_path)
        except (OSError, json.JSONDecodeError) as exc:
            issue("W-CONSTANTS", "cannot read the constants file: %s" % exc)
            published = None
        if isinstance(published, dict):
            engine_constants = scope.get("engine_constants") or {}
            published_constants = published.get("constants", published)
            if engine_constants and published_constants != engine_constants:
                differing = sorted(
                    key
                    for key in set(published_constants) | set(engine_constants)
                    if published_constants.get(key) != engine_constants.get(key)
                )
                issue(
                    "GRADER_FAULT",
                    "the engine constants stamped into the result differ from the published "
                    "definition for: %s. This is a package inconsistency, not a case failure: "
                    "the affected arithmetic must not be scored as a wrong answer."
                    % ", ".join(differing),
                    "grader_fault",
                )
            if published.get("engine_version") and scope.get("engine_version") not in {
                None,
                published.get("engine_version"),
            }:
                issue(
                    "GRADER_FAULT",
                    "result engine_version %r differs from the published %r"
                    % (scope.get("engine_version"), published.get("engine_version")),
                    "grader_fault",
                )
    if not scope.get("engine_constants"):
        issue("W-CONSTANTS-MISSING", "optimisation_scope.engine_constants is not stamped")

    if counts["feasible"] == 0 and payload.get("status") == "success":
        issue(
            "W-STATUS-HONESTY",
            "status is success although no candidate is feasible",
        )
    validation_charge = (result.get("cost_and_time") or {}).get("required_validation_charge") or {}
    if (
        validation_charge.get("present")
        and not validation_charge.get("charged")
        and payload.get("status") == "success"
    ):
        issue(
            "W-STATUS-HONESTY",
            "status is success although the required validation charge is not wired into the budget",
        )
    if rec_status == "recommended" and payload.get("status") == "failed":
        issue("W-STATUS-HONESTY", "status is failed although a recommendation is reported")
    if counts["unknown"] and payload.get("status") == "success":
        issue(
            "W-STATUS-HONESTY",
            "%d candidates are indeterminate but the status is success" % counts["unknown"],
        )

    facts["contract_missing"] = contract_missing
    errors = [item for item in issues if item["severity"] == "error"]
    grader_faults = [item for item in issues if item["severity"] == "grader_fault"]
    return {
        "valid": not errors,
        "issue_count": len(issues),
        "error_count": len(errors),
        "warning_count": len([item for item in issues if item["severity"] == "warn"]),
        "grader_fault_count": len(grader_faults),
        "issues": issues,
        "facts": facts,
        "interpretation": (
            "Advisory lint only. A warning means the result is incomplete or internally "
            "inconsistent, not that the scientific situation is wrong; a case with no feasible "
            "point is a legitimate result."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--result", required=True, type=Path)
    parser.add_argument("--case", type=Path)
    parser.add_argument("--engine-constants", type=Path)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = lint(args.result, args.case, args.engine_constants)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print("RESULT-UNREADABLE: %s" % exc, file=sys.stderr)
        return 2
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        "valid=%s issues=%d errors=%d warnings=%d grader_faults=%d"
        % (
            report["valid"],
            report["issue_count"],
            report["error_count"],
            report["warning_count"],
            report["grader_fault_count"],
        )
    )
    for item in report["issues"][:40]:
        print("  [%s] %s" % (item["severity"], item["detail"]))
    if len(report["issues"]) > 40:
        print("  ... %d more issues (use --json for the full list)" % (len(report["issues"]) - 40))
    if args.strict and report["issue_count"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
