#!/usr/bin/env python3
"""Read the written `result.json` back against the case contract and the ledger.

  python3 scripts/result_check.py --result /app/output/result.json \
      --ledger /app/work/ledger.json --case /input/case.json \
      --draft /app/work/draft.md --report /app/work/result-readback.json

Reports (never blocks):

* whether every key named by the case `output_contract` is present and non-null;
* whether the fixed outer fields are present, with an honest `status`;
* whether `case_id` was preserved verbatim;
* whether `evidence_map` / `change_log` are populated when findings exist;
* whether a fresh re-read of the draft reproduces the recorded finding counts
  (determinism / consistency between the artifact and the record).

Exit code is always 0; `verdict` is `clean` / `review` only.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _policy as P      # noqa: E402
import draft_check       # noqa: E402

OUTER_FIELDS = ["case_id", "status", "result", "evidence", "uncertainties", "changes"]
VALID_STATUS = ["success", "partial", "unable_to_determine", "failed"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Read result.json back against the case contract (advisory).")
    ap.add_argument("--result", required=True)
    ap.add_argument("--ledger", default=None)
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--draft", default=None)
    ap.add_argument("--report", default=None)
    ap.add_argument("--skill-root", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root) if args.skill_root else P.skill_root()
    policy = P.load_policy(root)
    templates = P.load_templates(root)
    ledger = P.load_json(pathlib.Path(args.ledger)) if args.ledger else {}
    case = P.load_json(pathlib.Path(args.case))

    problems: list[str] = []
    result = P.load_json(pathlib.Path(args.result))
    if not result:
        problems.append(f"result.json 不可读或为空：{args.result}")

    contract = case.get("output_contract") if isinstance(case.get("output_contract"), dict) else {}
    if not contract:
        contract = ledger.get("output_contract") if isinstance(ledger.get("output_contract"), dict) else {}

    for key in OUTER_FIELDS:
        if key not in result:
            problems.append(f"缺少外层字段：{key}")
    if result and result.get("status") not in VALID_STATUS:
        problems.append(f"status 取值非法：{result.get('status')!r}（允许 {VALID_STATUS}）")

    body = result.get("result") if isinstance(result.get("result"), dict) else {}
    for key in contract:
        if key == "case_id":
            continue
        if key not in body:
            problems.append(f"契约字段缺失：{key}")
        elif body.get(key) is None:
            problems.append(f"契约字段为空（未映射）：{key}")

    expect_case_id = ledger.get("case_id") or case.get("case_id")
    if expect_case_id and result.get("case_id") != expect_case_id:
        problems.append(f"case_id 未原样保留：{result.get('case_id')!r} != {expect_case_id!r}")

    conf = result.get("contract_conformance") if isinstance(result.get("contract_conformance"), dict) else {}
    if conf.get("unmapped_keys"):
        problems.append(f"契约字段未映射：{conf['unmapped_keys']}")

    has_findings = bool(body.get("evidence_map"))
    if body.get("evidence_map") == [] and ledger.get("items"):
        problems.append("evidence_map 为空，但账本有条目：论断到来源的映射缺失")

    determinism = None
    if args.draft and ledger:
        draft = P.read_text(pathlib.Path(args.draft))
        fresh = draft_check.audit(draft, ledger, policy, templates)
        recorded = result.get("evidence", {}).get("counts")
        determinism = {"fresh_counts": fresh["counts"], "recorded_counts": recorded,
                       "identical": recorded == fresh["counts"]}
        if recorded is not None and recorded != fresh["counts"]:
            problems.append(f"记录的 counts 与重读不一致：{recorded} != {fresh['counts']}")

    payload = {
        "schema": "result-readback/v1",
        "verdict": "review" if problems else "clean",
        "required_contract_keys": list(contract.keys()),
        "mapped_contract_keys": [k for k in contract if k in body and body.get(k) is not None],
        "unmapped_contract_keys": [k for k in contract if k not in body or body.get(k) is None],
        "outer_fields_present": [k for k in OUTER_FIELDS if k in result],
        "status": result.get("status"),
        "determinism": determinism,
        "problems": problems,
        "advisory_note_zh": "本报告是建议层，退出码恒 0；review 是复查提示，不是拒答。",
    }
    if args.report:
        pathlib.Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.report).write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"result_check: {payload['verdict']}  mapped {len(payload['mapped_contract_keys'])}/"
              f"{len(payload['required_contract_keys'])}  problems={len(problems)}")
    return 0


if __name__ == "__main__":
    main()
