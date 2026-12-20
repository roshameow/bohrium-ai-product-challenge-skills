#!/usr/bin/env python3
"""Read the comparison result back **by the published rules** and report what a second
reviewer would check.  This is the self-check the statement asks for ("查得回: 每个取值和
每条差异结论能否回到原文的具体位置，他人能否按记录复算").

It re-derives, from the produced result plus the real input files:

1. the required contract fields exist and ``case_id`` matches the workorder;
2. every *reported* cell carries ``source_document_id`` + ``paragraph_id`` + a verbatim
   slice, and that slice is re-verified against the real file independently of the
   ledger's own verdict;
3. a deterministic sample of ``sample_recheck_cells`` cells is re-verified end to end;
4. every synthesis target has a published pooling decision from the closed vocabulary;
5. every comparison question has an agreement verdict from the closed vocabulary;
6. every agreement/conflict row that is not ``consistent`` names where the difference
   comes from (or says ``unattributed`` - it may not stay silent);
7. every severity equals ``severity_matrix[finding_type][criticality]``;
8. every synthesis statement's ``derived_from`` resolves to an object that exists.

Nothing here refuses input: problems are listed and the verdict is ``clean`` or
``review``.  ``main()`` always returns 0.

Usage:
  python3 scripts/result_check.py --result /app/output/result.json \
      --ledger /app/work/comparison.json --workorder /input/comparison-workorder.json \
      --base-dir /input --report /app/work/readback.json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import comparison_ledger as cl  # noqa: E402
import evidence_check as ev  # noqa: E402
import severity_grade as sg  # noqa: E402

POLICY_PATH = HERE.parent / "resources" / "comparison-policy.json"


def _load(path: str) -> dict:
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:                                          # noqa: BLE001
        return {}


def readback(result: dict, ledger: dict, workorder: dict, policy: dict,
             base_dir: pathlib.Path) -> dict:
    checks: list[str] = []
    problems: list[str] = []
    thresholds = policy["thresholds"]

    required = (workorder.get("output_contract") or {}).get("required") or \
        result.get("required_contract_fields") or ["case_id", "status", "result",
                                                   "evidence", "uncertainties", "changes"]
    missing = [f for f in required if f not in result]
    if missing:
        problems.append(f"result.json 缺少契约字段：{missing}")
    else:
        checks.append(f"contract fields present ({len(required)})")

    case_id = workorder.get("case_id") or (workorder.get("_case_envelope") or {}).get("case_id")
    if case_id and result.get("case_id") != case_id:
        problems.append(f"case_id 不一致：result={result.get('case_id')!r} workorder={case_id!r}")
    else:
        checks.append("case_id matches the workorder")

    cells = ((result.get("result") or {}).get("comparison_matrix") or {}).get("rows") \
        or ledger.get("cells") or []
    if not cells:
        problems.append("comparison_matrix.rows 为空：多文档比较没有矩阵。")
    else:
        checks.append(f"comparison matrix has {len(cells)} cells")

    reported = [c for c in cells if c.get("value_status") in ("reported", "derived")]
    missing_locator = [c["cell_id"] for c in reported
                       if not (c.get("source_document_id") and c.get("paragraph_id")
                               and c.get("quote"))]
    if missing_locator:
        problems.append(f"以下报告值缺 文档id/段落id/片段：{missing_locator[:6]}")
    else:
        checks.append(f"{len(reported)} reported cells all carry document id + paragraph id + slice")

    # independent quote re-verification against the real files
    specs = cl.document_specs(workorder, base_dir)
    indexes = ev.load_indexes(specs, base_dir) if specs else {}
    if indexes:
        unsound = []
        for cell in reported:
            index = indexes.get(cell.get("source_document_id"))
            if not index:
                unsound.append((cell.get("cell_id"), "unknown_document"))
                continue
            others = {k: v for k, v in indexes.items()
                      if k != cell.get("source_document_id")}
            verdict = ev.check_quote(cell.get("quote", ""), index, cell.get("paragraph_id", ""),
                                     others, thresholds["quote_min_chars"])
            if verdict.get("status") != "verified":
                unsound.append((cell.get("cell_id"), verdict.get("status")))
        if unsound:
            problems.append(f"独立复检未能确认的单元格：{unsound[:6]}")
        else:
            checks.append(f"independent re-verification: all {len(reported)} slices verified")

        sample_size = int(thresholds["sample_recheck_cells"])
        sample = sorted(reported, key=lambda c: c.get("cell_id", ""))[:sample_size]
        rechecked = []
        for cell in sample:
            verdict = ev.check_quote(cell.get("quote", ""),
                                     indexes.get(cell.get("source_document_id"), {}),
                                     cell.get("paragraph_id", ""),
                                     {k: v for k, v in indexes.items()
                                      if k != cell.get("source_document_id")},
                                     thresholds["quote_min_chars"])
            rechecked.append({"cell_id": cell.get("cell_id"), "status": verdict.get("status")})
        checks.append(f"sample recheck of {len(rechecked)} cells: "
                      f"{[r['status'] for r in rechecked]}")
    else:
        checks.append("no readable material supplied, quote re-verification skipped")

    # pooling decisions
    targets = workorder.get("synthesis_targets") or []
    decisions = (result.get("result") or {}).get("pooling") or ledger.get("pooling") or []
    decided = {d.get("target_id") for d in decisions}
    missing_targets = [t.get("target_id") for t in targets if t.get("target_id") not in decided]
    if missing_targets:
        problems.append(f"以下合并目标没有公开决定：{missing_targets}")
    else:
        checks.append(f"pooling decisions published for {len(targets)} targets")
    bad_decisions = [d.get("target_id") for d in decisions
                     if d.get("decision") not in policy["pooling_verdict"]]
    if bad_decisions:
        problems.append(f"合并决定不在公开词表内：{bad_decisions}")
    else:
        checks.append("pooling decisions use the published vocabulary")

    # agreement
    questions = workorder.get("comparison_questions") or []
    agreements = (result.get("result") or {}).get("agreement") or ledger.get("agreement") or []
    answered = {q.get("question_id") for q in agreements}
    missing_q = [q.get("question_id") for q in questions if q.get("question_id") not in answered]
    if missing_q:
        problems.append(f"以下比较问题没有一致性判定：{missing_q}")
    else:
        checks.append(f"agreement verdicts published for {len(questions)} questions")
    silent = []
    for row in agreements:
        if row.get("verdict") not in policy["agreement_verdict"]:
            silent.append((row.get("question_id"), "unknown_verdict"))
            continue
        if row.get("verdict") in ("conflicting", "partially_consistent"):
            if not row.get("attributions") and not row.get("attribution_ids"):
                silent.append((row.get("question_id"), "no_attribution"))
    if silent:
        problems.append(f"不一致判定没有说明差异来源（或未记 unattributed）：{silent}")
    else:
        checks.append("every non-consistent verdict names its difference source")

    # severity matrix conformance
    rows = list((result.get("result") or {}).get("checkpoints") or ledger.get("checkpoints") or [])
    bad_severity = []
    for row in rows:
        judgement = row.get("judgement")
        if not judgement:
            bad_severity.append((row.get("row_id"), "no_judgement"))
            continue
        expected = sg.derive_severity(policy, judgement, row.get("criticality", "standard"),
                                     confirmed=row.get("severity_confirmed", True))
        if row.get("severity") not in (None, expected["severity"]):
            bad_severity.append((row.get("row_id"), row.get("severity"), expected["severity"]))
    if bad_severity:
        problems.append(f"严重度与公开矩阵不一致：{bad_severity[:6]}")
    else:
        checks.append(f"severity matches severity_matrix for {len(rows)} checkpoint rows")

    # synthesis derivability
    statements = (result.get("result") or {}).get("synthesis") or ledger.get("synthesis") or []
    known = {c.get("cell_id") for c in cells}
    known |= {f"diff:{q.get('question_id')}" for q in agreements}
    known |= {f"target:{d.get('target_id')}" for d in decisions}
    unresolved = []
    for statement in statements:
        for ref in statement.get("derived_from", []):
            if ref not in known:
                unresolved.append((statement.get("statement_id"), ref))
    if unresolved:
        problems.append(f"综合陈述引用无法解析：{unresolved[:6]}")
    else:
        checks.append(f"all {len(statements)} synthesis statements are derivable")

    boundaries = (result.get("result") or {}).get("evidence_and_boundaries") or {}
    if not boundaries:
        problems.append("缺少证据与边界记录。")
    else:
        checks.append("evidence/boundaries recorded "
                      f"(not_reported="
                      f"{len(boundaries.get('not_reported') or [])}, "
                      f"pending_recheck="
                      f"{len(boundaries.get('pending_recheck') or [])})")

    if result.get("status") not in ("success", "partial", "unable_to_determine", "failed"):
        problems.append(f"status 不在公开词表内：{result.get('status')!r}")
    else:
        checks.append("run status uses the published vocabulary")

    return {
        "readback": "clean" if not problems else "review",
        "checks": len(checks),
        "check_names": checks,
        "problems": problems,
        "sample_recheck_cells": int(thresholds["sample_recheck_cells"]),
        "note_zh": ("readback 只按公开规则核对结果本身，不重新判断科学内容。"
                    "review 是复查提示，绝不是拒答：脚本恒 exit 0。"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Read the result back by the published rules (advisory).")
    ap.add_argument("--result", required=False, default="")
    ap.add_argument("--ledger", default="")
    ap.add_argument("--workorder", default="")
    ap.add_argument("--case", default="")
    ap.add_argument("--base-dir", default="")
    ap.add_argument("--policy", default=str(POLICY_PATH))
    ap.add_argument("--report", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = _load(args.policy) or json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    result = _load(args.result) if args.result else {}
    ledger = _load(args.ledger) if args.ledger else {}
    if not result and not ledger:
        print(json.dumps({"readback": "review",
                          "note_zh": "没有可读的 result.json / comparison.json；"
                                     "请用 --result 指定真实产物。",
                          "problems": ["no result supplied"]}))
        return 0
    path = cl.locate_workorder(args.workorder or args.case)
    workorder = cl.resolve_workorder(path) if path else {}
    base_dir = pathlib.Path(args.base_dir) if args.base_dir else (path.parent if path else pathlib.Path("."))
    payload = readback(result, ledger, workorder, policy, base_dir)
    if args.report:
        out = pathlib.Path(args.report)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"readback: {payload['readback']}  {payload['checks']} checks, "
              f"{len(payload['problems'])} problems")
        for name in payload["check_names"]:
            print(f"  ok  {name}")
        for problem in payload["problems"]:
            print(f"  !!  {problem}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
