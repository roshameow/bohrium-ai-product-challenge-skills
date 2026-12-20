#!/usr/bin/env python3
"""Second-reviewer workbench for a comparison ledger.

Three jobs, all advisory:

1. **Diff two ledgers** produced from the same workorder (a second reviewer's run, a
   re-run after a rule change, or a later version of the corpus): which cells changed
   value, which agreement verdicts changed, which pooling decisions changed.  A diff is
   how a disagreement becomes visible instead of being overwritten (policy rule A16).
2. **Recheck queue**: every cell capped at ``pending_recheck``/``unreadable``, every
   question that came out ``insufficient_evidence`` and every target that is not
   ``poolable`` - i.e. exactly the places where a human should look at the real PDF.
3. **Rule-revision suggestions**: group the findings by judgement and field so a
   reviewer can see which probe, identity alias or field dictionary entry keeps
   misfiring.  Nothing is changed automatically.

Advisory: ``main()`` always returns 0.

Usage:
  python3 scripts/comparison_workbench.py --ledger /app/work/comparison.json
  python3 scripts/comparison_workbench.py --ledger a.json --other b.json --json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
POLICY_PATH = HERE.parent / "resources" / "comparison-policy.json"


def load(path: str) -> dict:
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:                                        # noqa: BLE001
        return {}


def _cells(ledger: dict) -> dict:
    return {c.get("cell_id") or f"{c.get('field_id')}@{c.get('source_document_id')}": c
            for c in ledger.get("cells", [])}


def diff_ledgers(current: dict, other: dict) -> dict:
    here, there = _cells(current), _cells(other)
    changed, added, removed = [], [], []
    for key, cell in here.items():
        if key not in there:
            added.append(key)
            continue
        for field in ("value", "unit", "value_status", "paragraph_id"):
            if cell.get(field) != there[key].get(field):
                changed.append({"cell_id": key, "field": field,
                                "other": there[key].get(field),
                                "current": cell.get(field),
                                "basis_zh": "同一 workorder 的两次运行在该格不一致，"
                                            "需要第二位复核者按原文裁决（A16）。"})
    for key in there:
        if key not in here:
            removed.append(key)
    verdicts = []
    other_questions = {q.get("question_id"): q for q in other.get("agreement", [])}
    for question in current.get("agreement", []):
        previous = other_questions.get(question.get("question_id"))
        if previous and previous.get("verdict") != question.get("verdict"):
            verdicts.append({"question_id": question.get("question_id"),
                             "other": previous.get("verdict"),
                             "current": question.get("verdict")})
    decisions = []
    other_targets = {t.get("target_id"): t for t in other.get("pooling", [])}
    for target in current.get("pooling", []):
        previous = other_targets.get(target.get("target_id"))
        if previous and previous.get("decision") != target.get("decision"):
            decisions.append({"target_id": target.get("target_id"),
                              "other": previous.get("decision"),
                              "current": target.get("decision")})
    return {
        "cells_added": added[:40], "cells_removed": removed[:40],
        "cells_changed": changed[:80],
        "agreement_changes": verdicts, "pooling_changes": decisions,
        "identical": not (added or removed or changed or verdicts or decisions),
        "note_zh": ("diff 只列事实与两侧取值，不自动裁决；裁决由复核者写回规则或 identity 表。"),
    }


def recheck_queue(ledger: dict) -> dict:
    cells = ledger.get("cells", [])
    queue = []
    for cell in cells:
        status = cell.get("value_status")
        quote_status = (cell.get("quote_check") or {}).get("status")
        if status == "unreadable" or quote_status in ("misplaced", "not_found", "misattributed",
                                                     "unverifiable"):
            queue.append({"kind": "cell", "cell_id": cell.get("cell_id"),
                          "value_status": status, "anchor_status": quote_status,
                          "locator": cell.get("locator", ""),
                          "to_do_zh": "回原文核对该格；若片段位置有误，改 locator 或换段落。"})
    for question in ledger.get("agreement", []):
        if question.get("verdict") in ("insufficient_evidence", "conflicting",
                                       "partially_consistent"):
            queue.append({"kind": "question", "question_id": question.get("question_id"),
                          "verdict": question.get("verdict"),
                          "comparable_document_ids": question.get("comparable_document_ids"),
                          "attribution_ids": question.get("attribution_ids"),
                          "to_do_zh": "核对可比成员与归因字段；不一致时确认差异来源是哪一轴。"})
    for decision in ledger.get("pooling", []):
        if decision.get("decision") != "poolable":
            queue.append({"kind": "target", "target_id": decision.get("target_id"),
                          "decision": decision.get("decision"),
                          "blocking_axes": decision.get("blocking_axes"),
                          "to_do_zh": "确认阻断轴上的取值；若可在子集内合并，写明子集与条件。"})
    return {"queue": queue, "size": len(queue),
            "note_zh": "待复核队列就是弃权项本身：它们是输出，不是失败。"}


def rule_suggestions(ledger: dict, policy: dict) -> list[dict]:
    buckets: dict[tuple, int] = {}
    for row in ledger.get("checkpoints", []):
        if row.get("judgement") in ("checked_pass", "not_applicable"):
            continue
        buckets[(row.get("judgement"), row.get("row_id"))] = \
            buckets.get((row.get("judgement"), row.get("row_id")), 0) + 1
    suggestions = []
    per_judgement: dict[str, list[str]] = {}
    for (judgement, row_id), _count in sorted(buckets.items()):
        per_judgement.setdefault(judgement, []).append(row_id)
    field_hits: dict[str, int] = {}
    for cell in ledger.get("cells", []):
        if cell.get("value_status") == "unreadable":
            field_hits[cell.get("field_id", "?")] = field_hits.get(cell.get("field_id", "?"), 0) + 1
    for judgement, rows in sorted(per_judgement.items()):
        suggestions.append({
            "target": f"judgement:{judgement}",
            "checkpoints": rows,
            "suggestion_zh": ("这些检查点在同一批材料上反复出现同一判断；"
                              "若确认是探针/词表问题，改 resources/comparison-policy.json 中的"
                              "探针或 identity aliases，并同步 SKILL.md。"
                              if judgement in ("pending_recheck", "advisory", "missing_field")
                              else "这些是确定性发现的缺陷，先按 locator 复核原文再决定是否修规则。"),
        })
    for field_id, count in sorted(field_hits.items(), key=lambda item: -item[1]):
        suggestions.append({
            "target": f"field:{field_id}",
            "unreadable_cells": count,
            "suggestion_zh": (f"该字段有 {count} 格因为证据层级或可解析性封顶；"
                              f"若真实材料里常见，考虑补充 probe 或调整该字段的 met_tier_max（需公开变更）。"),
        })
    suggestion_templates = policy.get("misjudgement_guard", [])
    return suggestions + [{"target": "guards", "available_guards": suggestion_templates,
                           "suggestion_zh": "误判防护表也可作为规则修订的候选来源。"}]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Second-reviewer workbench (advisory).")
    ap.add_argument("--ledger", required=False, default="")
    ap.add_argument("--other", default="", help="a second ledger to diff against")
    ap.add_argument("--policy", default=str(POLICY_PATH))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = load(args.policy)
    ledger = load(args.ledger) if args.ledger else {}
    if not ledger:
        print(json.dumps({"status": "no_input",
                          "note_zh": "用 --ledger 指定 comparison.json；本脚本不猜产物路径。"}))
        return 0
    payload = {
        "case_id": ledger.get("case_id"),
        "recheck": recheck_queue(ledger),
        "rule_suggestions": rule_suggestions(ledger, policy),
    }
    if args.other:
        payload["diff"] = diff_ledgers(ledger, load(args.other))
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"case {payload['case_id']}: recheck queue {payload['recheck']['size']}")
        for item in payload["recheck"]["queue"][:20]:
            print(f"  {item['kind']:9s} "
                  f"{item.get('cell_id') or item.get('question_id') or item.get('target_id')}")
        for suggestion in payload["rule_suggestions"]:
            print(f"  rule: {suggestion['target']}")
        if "diff" in payload:
            print(f"  diff identical={payload['diff']['identical']} "
                  f"changed={len(payload['diff']['cells_changed'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
