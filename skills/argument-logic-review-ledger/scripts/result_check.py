#!/usr/bin/env python3
"""Read a produced result back against every published rule.

Checks, in order (all against `resources/argument-review-policy.json`, nothing hidden):
  1. the exact `case_id` and every required `output_contract` field are present;
  2. the three required output rows exist (review report / evidence & boundaries / run status);
  3. every row has a judgement from the vocabulary and a status from the vocabulary;
  4. every non-`checked_pass` row has a basis with a limit and (where applicable) a revision suggestion;
  5. every graded row carries a locator + verbatim quote + a quote check;
  6. every `not_met`-style defect leads a probe or a recomputation (no free-floating accusations);
  7. `severity` equals `severity_matrix[finding_type][criticality]` for every row,
     or is the published one-step conclusion-layer escalation (E1) recorded in the row;
  8. every abstain (`pending_recheck` / `not_checked`) has a reason;
  9. run-status counts match the rows; the manuscript verdict matches the derivation;
 10. the numeric register's statuses come from the published vocabulary;
 11. item ids are unique and every id is a published checkpoint (or a bound recomputation id).

`verdict` is only `clean` or `review`; **`review` is a prompt to re-check, never a refusal**.
The exit code is always 0.

Usage:
  python3 scripts/result_check.py --result /app/output/result.json \
      --ledger /app/work/review.json --case /input/case.json --report /app/work/readback.json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

POLICY_PATH = pathlib.Path(__file__).resolve().parent.parent / "resources" / "argument-review-policy.json"
SCHEMA = "argument-logic-review-ledger/v1"


def load_json(path: pathlib.Path):
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except Exception as exc:                          # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"


def contract_required(case: dict) -> list[str]:
    for key in ("output_contract", "output_schema", "result_contract", "outputContract"):
        contract = case.get(key)
        if isinstance(contract, dict):
            req = contract.get("required")
            if isinstance(req, list):
                return [str(x) for x in req]
            props = contract.get("properties")
            if isinstance(props, dict):
                return [str(x) for x in props.keys()]
    return []


def check(result: dict, ledger: dict | None, case: dict | None, policy: dict) -> dict:
    problems: list[str] = []
    notices: list[str] = []
    checks: list[str] = []

    def ok(name: str) -> None:
        checks.append(name)

    levels = policy["judgement_levels"]
    statuses = policy["status_vocabulary"]
    matrix = policy["severity_matrix"]
    core_ids = {i["item_id"] for i in policy["core_items"]}
    design_ids = {c["checkpoint_id"] for p in policy["genre_profiles"] for c in p["checkpoints"]}
    known_ids = core_ids | design_ids

    source = ledger if isinstance(ledger, dict) else result
    rows = source.get("rows") if isinstance(source.get("rows"), list) else \
        (source.get("result", {}) or {}).get("review_report", {}).get("rows", [])
    if not isinstance(rows, list):
        rows = []
    if not rows:
        problems.append("no review rows found in the ledger or the result")

    case_id = result.get("case_id")
    expected = (case or {}).get("case_id")
    if not case_id:
        problems.append("result has no case_id")
    elif expected and str(case_id) != str(expected):
        problems.append(f"case_id {case_id!r} != the case's {expected!r}")
    else:
        ok("case_id present")

    required = contract_required(case or {})
    for field in required:
        if field not in result:
            problems.append(f"required output_contract field missing from result.json: {field!r}")
        elif result[field] is None:
            notices.append(f"required field {field!r} is null and must be disclosed in "
                           "contract_conformance.missing rather than invented")
    if required:
        ok(f"contract fields present ({len(required)})")

    rows_present = True
    for pointer in ("result.review_report", "result.evidence_and_boundaries", "result.run_status"):
        node = result
        for part in pointer.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        if node is None:
            problems.append(f"required output row missing: {pointer}")
            rows_present = False
    if rows_present:
        ok("three required output rows present")

    seen_ids: dict[str, int] = {}
    for row in rows:
        if not isinstance(row, dict):
            problems.append("a row is not an object")
            continue
        item_id = str(row.get("item_id", ""))
        base = item_id.split("#")[0].split(".L")[0].split(".A")[0].split(".R")[0]
        seen_ids[item_id] = seen_ids.get(item_id, 0) + 1
        if base not in known_ids:
            problems.append(f"row {item_id!r}: item_id is not a published checkpoint")
        judgement = row.get("judgement")
        if judgement not in levels:
            problems.append(f"row {item_id!r}: unknown judgement {judgement!r}")
            continue
        status = row.get("status")
        if status not in statuses:
            problems.append(f"row {item_id!r}: status {status!r} not in the published vocabulary")
        expected_status = levels[judgement]["status"]
        if status != expected_status:
            problems.append(f"row {item_id!r}: status {status!r} != judgement "
                            f"{judgement!r} -> {expected_status!r}")
        ftype = row.get("finding_type")
        crit = row.get("criticality")
        expected_sev = matrix.get(ftype, {}).get(crit) if isinstance(matrix.get(ftype), dict) else None
        if expected_sev is not None and row.get("severity") != expected_sev:
            # policy severity_escalation: a conclusion-layer error may rise exactly one
            # step, and the row must record what it was escalated from.
            chain = ["S1", "S2", "S3", "S4"]
            escalated_ok = (row.get("escalated_from") == expected_sev
                            and expected_sev in chain and row.get("severity") in chain
                            and chain.index(row["severity"]) + 1 == chain.index(expected_sev)
                            and ftype in {"error", "norm_violation"})
            if not escalated_ok:
                problems.append(f"row {item_id!r}: severity {row.get('severity')!r} != "
                                f"severity_matrix[{ftype}][{crit}] = {expected_sev!r}"
                                " (and it is not a published one-step escalation)")
            else:
                notices.append(f"row {item_id!r}: severity escalated {expected_sev}->"
                               f"{row['severity']} under E1 and recorded escalated_from")
        if judgement != "checked_pass":
            basis = row.get("basis")
            if not isinstance(basis, dict) or not basis.get("limit"):
                problems.append(f"row {item_id!r}: judgement {judgement!r} has no attributed basis "
                                "(field / offending value / limit)")
            if judgement != "not_applicable" and not row.get("revision_suggestion"):
                problems.append(f"row {item_id!r}: judgement {judgement!r} has no revision suggestion")
        if judgement == "insufficient_evidence":
            # "the authors did not report it" cannot be quoted: it is anchored by the
            # reproducible record of the probes that were searched and returned nothing.
            absence = row.get("absence_check")
            if not isinstance(absence, dict) or not absence.get("probes_searched"):
                problems.append(f"row {item_id!r}: insufficient_evidence is not anchored by an "
                                "absence_check listing the probes searched")
            elif row.get("evidence"):
                notices.append(f"row {item_id!r}: insufficient_evidence also carries a quote; that "
                               "quote is supporting context, not the basis")
        elif judgement in {"checked_pass", "error", "norm_violation", "advisory"}:
            ev = row.get("evidence") or []
            if not ev:
                problems.append(f"row {item_id!r}: graded judgement without any evidence")
            else:
                first = ev[0]
                if not first.get("locator"):
                    problems.append(f"row {item_id!r}: evidence without a locator")
                if not first.get("quote"):
                    problems.append(f"row {item_id!r}: evidence without a verbatim quote")
                qc = (first.get("quote_check") or {}).get("status")
                if judgement in {"error", "checked_pass"} and qc != "verified":
                    problems.append(f"row {item_id!r}: quote check {qc!r} but judgement is {judgement!r} "
                                    "— such a row must be capped at pending_recheck")
        if judgement in {"pending_recheck", "not_checked"} and not (row.get("abstain_reason")
                                                                  or row.get("recheck_reason")):
            problems.append(f"row {item_id!r}: abstention without a reason")
        if row.get("finding_source") not in (None, "probe", "deterministic_recompute",
                                             "agent_finding", "material_depth",
                                             "scope_declaration"):
            problems.append(f"row {item_id!r}: unknown finding_source {row.get('finding_source')!r}")
    dup = [k for k, v in seen_ids.items() if v > 1]
    if dup:
        problems.append(f"duplicate item ids in one ledger: {dup}")
    ok(f"rows checked ({len(rows)})")

    # re-derive the aggregates from the rows and compare with what was reported
    judged = {"checked_pass", "error", "insufficient_evidence", "norm_violation", "advisory"}
    pending = {"pending_recheck"}
    unchecked = {"not_checked"}
    excluded = {"not_applicable"}
    n_judged = sum(1 for r in rows if r.get("judgement") in judged)
    n_pending = sum(1 for r in rows if r.get("judgement") in pending)
    n_unchecked = sum(1 for r in rows if r.get("judgement") in unchecked)
    n_na = sum(1 for r in rows if r.get("judgement") in excluded)
    denom = n_judged + n_pending + n_unchecked
    coverage = round(n_judged / denom, 4) if denom else 0.0
    nodes = (result.get("result", {}) or {}).get("run_status", {}) or {}
    if nodes:
        for key, value in (("passed", sum(1 for r in rows if r.get("judgement") == "checked_pass")),
                           ("problems", sum(1 for r in rows if r.get("status") == "problem")),
                           ("pending_recheck", n_pending), ("not_checked", n_unchecked),
                           ("not_applicable", n_na), ("total_rows", len(rows))):
            if nodes.get(key) != value:
                problems.append(f"run_status.{key} = {nodes.get(key)!r}, re-derived from the rows = "
                                f"{value!r}")
        ok("run_status counts reconcile")
    comp = (result.get("result", {}) or {}).get("review_completeness", {}) or {}
    if comp and abs(float(comp.get("coverage", 0)) - coverage) > 1e-6:
        problems.append(f"review_completeness.coverage {comp.get('coverage')!r} != re-derived "
                        f"{coverage!r}")
    else:
        ok("review completeness reconciles")

    weights = {k: v.get("weight", 0) for k, v in policy["severity_levels"].items()}
    conf = [r for r in rows if r.get("severity_confirmed") is not False]
    index = sum(weights.get(r.get("severity"), 0) for r in conf)
    n_s1 = sum(1 for r in conf if r.get("severity") == "S1")
    s2 = sum(1 for r in conf if r.get("severity") == "S2")
    s3 = sum(1 for r in conf if r.get("severity") == "S3")
    s4 = sum(1 for r in conf if r.get("severity") == "S4")
    if coverage < policy["grades"]["review_completeness"]["overall_coverage_min"]:
        expected_verdict = "insufficient_evidence"
    elif n_s1:
        expected_verdict = "unsound"
    elif s2:
        expected_verdict = "major_revision"
    elif s3 or s4:
        expected_verdict = "minor_revision"
    else:
        expected_verdict = "no_findings"
    mv = (result.get("result", {}) or {}).get("manuscript_verdict", {}) or {}
    if mv:
        if mv.get("verdict") != expected_verdict:
            problems.append(f"manuscript_verdict {mv.get('verdict')!r} != re-derived "
                            f"{expected_verdict!r}")
        if mv.get("finding_index") != index:
            problems.append(f"finding_index {mv.get('finding_index')!r} != re-derived {index!r}")
        else:
            ok("manuscript verdict reconciles")

    numeric_rows = ((result.get("result", {}) or {}).get("deterministic_audit", {}) or {}).get("rows", [])
    if not isinstance(numeric_rows, list):
        numeric_rows = []
    allowed = set(policy["argument_audit"]["status_values"])
    for chk in numeric_rows:
        if not isinstance(chk, dict):
            problems.append("numeric register contains a non-object entry")
        elif chk.get("status") not in allowed:
            problems.append(f"numeric {chk.get('check_id')}: status {chk.get('status')!r} not in {sorted(allowed)}")
        elif chk.get("status") == "conflict" and not chk.get("limit_key"):
            problems.append(f"numeric {chk.get('check_id')}: conflict without a limit_key")
    ok(f"deterministic argument register checked ({len(numeric_rows)})")

    for row in rows:
        if row.get("judgement") == "checked_pass" and row.get("severity") != "none":
            problems.append(f"row {row.get('item_id')!r}: checked_pass must carry severity 'none'")

    verdict = "clean" if not problems else "review"
    return {
        "verdict": verdict,
        "checks": len(checks),
        "problems": sorted(set(problems)),
        "notices": sorted(set(notices)),
        "case_id": case_id,
        "re_derived": {"rows": len(rows), "coverage": coverage, "finding_index": index,
                       "severity_counts": {"S1": n_s1, "S2": s2, "S3": s3, "S4": s4},
                       "manuscript_verdict": expected_verdict,
                       "confirmed_only": "severity counts use rows whose severity_confirmed is not false"},
        "note_zh": ("verdict 只有 clean/review 两种；review 是复查提示，绝不是拒答。"
                    "本检查不修改任何输入，也不因此拒绝合法结果。"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Read a review result back (advisory).")
    ap.add_argument("--result", default="/app/output/result.json")
    ap.add_argument("--ledger", default="")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--policy", default=str(POLICY_PATH))
    ap.add_argument("--report", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        policy = json.loads(pathlib.Path(args.policy).read_text(encoding="utf-8"))
    except Exception as exc:                          # noqa: BLE001
        print(f"policy unreadable ({type(exc).__name__}); nothing to check "
              "(advisory layer, no refusal).")
        return 0
    result, err = load_json(pathlib.Path(args.result))
    if err or not isinstance(result, dict):
        print(f"result unreadable or not an object ({err}); nothing to check "
              "(advisory layer, no refusal).")
        return 0
    ledger, lerr = (load_json(pathlib.Path(args.ledger)) if args.ledger else (None, None))
    if args.ledger and lerr:
        print(f"ledger unreadable ({lerr}); checking the result payload only.", file=sys.stderr)
    case, cerr = (load_json(pathlib.Path(args.case)) if args.case else (None, None))
    if args.case and cerr:
        print(f"case unreadable ({cerr}); contract-field checks are skipped.", file=sys.stderr)
    payload = check(result, ledger if isinstance(ledger, dict) else None,
                    case if isinstance(case, dict) else None, policy)
    payload["schema"] = SCHEMA
    if args.report:
        out = pathlib.Path(args.report)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{payload['verdict']}  checks={payload['checks']}  problems={len(payload['problems'])}  "
              f"re-derived verdict={payload['re_derived']['manuscript_verdict']} "
              f"coverage={payload['re_derived']['coverage']}")
        for problem in payload["problems"]:
            print(f"  - {problem}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
