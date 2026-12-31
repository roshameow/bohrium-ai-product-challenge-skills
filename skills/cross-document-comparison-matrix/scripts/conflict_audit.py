#!/usr/bin/env python3
"""Direction normalisation, agreement classification and conflict attribution.

The statement's third requirement is 说得清: when documents agree or conflict, say
whether the difference comes from **sample / method / condition / metric / data
source** - and give a checkable explanation.  This module does exactly that and
nothing else:

* every reported value is first normalised by its ``metric_direction``
  (higher-is-better vs lower-is-better) *before* any comparison (rule A11), so two
  documents are never called "conflicting" because one reported a half-life and the
  other a rate constant;
* an agreement verdict is one of ``consistent`` / ``partially_consistent`` /
  ``conflicting`` / ``insufficient_evidence``, derived from the published spread
  thresholds - not from how the prose sounds;
* members that are not comparable on the six axes give ``insufficient_evidence``
  with the blocking axis named, instead of a fake agreement;
* a non-consistent verdict **must** carry at least one attributed difference; if no
  differing field exists the attribution is explicitly ``unattributed`` (rule A13 and
  guard G2) rather than a guess;
* every synthesis statement is generated *from* the matrix and carries
  ``derived_from`` references, so no conclusion floats free of its cells.

Advisory: ``main()`` always returns 0.

Usage:
  python3 scripts/conflict_audit.py --workorder input.json --base-dir . --cells cells.json --json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import comparability_audit as ca  # noqa: E402
import numeric_compare as nc  # noqa: E402

POLICY_PATH = HERE.parent / "resources" / "comparison-policy.json"
OPPOSITE = {"increase": "decrease", "decrease": "increase"}


def normalized_direction(policy: dict, metric_direction: str) -> int:
    if metric_direction == "higher_is_better":
        return 1
    if metric_direction == "lower_is_better":
        return -1
    return 0


def _attribution_for_field(policy: dict, field_id: str) -> dict:
    for item in policy["attributions"]:
        if field_id in item.get("fields", []):
            return item
    return next(a for a in policy["attributions"] if a["attribution_id"] == "unattributed")


def differing_fields(policy: dict, vectors: dict, members: list[str]) -> list[dict]:
    """Every field whose value differs inside the member set, whether it blocked
    comparability (decisive) or is only a moderator."""
    found: list[dict] = []
    seen: set[tuple] = set()
    for index, left in enumerate(members):
        for right in members[index + 1:]:
            comparison = ca.compare_pair(policy, vectors, left, right)
            for axis_id, axis in comparison["axes"].items():
                for item in axis["basis"]:
                    if item.get("axis") != axis_id and not item.get("moderator"):
                        continue
                    field_id = item.get("field_id")
                    if not field_id:
                        continue
                    key = (axis_id, field_id,
                           json.dumps(item.get("values"), sort_keys=True, ensure_ascii=False))
                    if key in seen:
                        continue
                    seen.add(key)
                    attribution = _attribution_for_field(policy, field_id)
                    found.append({
                        "axis": axis_id,
                        "field_id": field_id,
                        "values": item.get("values"),
                        "limit": item.get("limit"),
                        "moderator": bool(item.get("moderator")),
                        "attribution_id": attribution["attribution_id"],
                        "attribution_zh": attribution["name_zh"],
                        "against": [left, right],
                        "note_zh": item.get("note_zh", ""),
                    })
    return found


def _question_kind(question: dict) -> str:
    return "direction" if "claim_direction" in question.get("subject_field_ids", []) else "magnitude"


def classify_agreement(policy: dict, kind: str, members: list[dict]) -> dict:
    thresholds = policy["thresholds"]
    if len(members) < int(thresholds["min_members_for_agreement"]):
        return {"verdict": "insufficient_evidence", "spread": None,
                "basis_zh": (f"可比成员只有 {len(members)} 个，少于 "
                             f"min_members_for_agreement="
                             f"{thresholds['min_members_for_agreement']}，无法判断一致或冲突。")}
    if kind == "direction":
        reported_directions = [m for m in members
                               if m.get("claim_direction") in ("increase", "decrease", "no_change")]
        directions = [m["claim_direction"] for m in reported_directions]
        excluded = [m["source_document_id"] for m in members
                    if m.get("claim_direction") == "effect_present"]
        if len(directions) < int(thresholds["min_members_for_agreement"]):
            return {"verdict": "insufficient_evidence", "spread": None,
                    "direction_excluded_document_ids": excluded,
                    "basis_zh": ("只有 " + str(len(directions)) + " 个成员给出了可比较的方向"
                                 "（increase/decrease/no_change）；其余成员只陈述效果、"
                                 "没有方向，因此记 insufficient_evidence。")}
        distinct = set(directions)
        if len(distinct) == 1:
            result = {"verdict": "consistent", "spread": 0.0,
                      "basis_zh": f"全部给出方向的成员报告同一方向 {sorted(distinct)}。"}
        elif any(OPPOSITE.get(item) in distinct for item in distinct):
            result = {"verdict": "conflicting", "spread": None,
                      "basis_zh": f"方向互相相反：{sorted(distinct)}。"}
        else:
            result = {"verdict": "partially_consistent", "spread": None,
                      "basis_zh": f"方向不完全相同：{sorted(distinct)}。"}
        result["direction_excluded_document_ids"] = excluded
        return result
    values = [abs(m["normalized"]) for m in members if m.get("normalized") is not None]
    if len(values) < int(thresholds["min_members_for_agreement"]):
        return {"verdict": "insufficient_evidence", "spread": None,
                "basis_zh": "可比成员里报告的指标取值不足两个。"}
    low, high = min(values), max(values)
    spread = (high - low) / high if high else 0.0
    if spread <= thresholds["consistent_rel_spread"]:
        verdict = "consistent"
    elif spread <= thresholds["partially_consistent_rel_spread"]:
        verdict = "partially_consistent"
    else:
        verdict = "conflicting"
    return {"verdict": verdict, "spread": round(spread, 6),
            "range": [round(low, 6), round(high, 6)],
            "basis_zh": (f"可比成员取值极差比 {round(spread, 6)}；"
                         f"consistent_rel_spread={thresholds['consistent_rel_spread']}，"
                         f"partially_consistent_rel_spread="
                         f"{thresholds['partially_consistent_rel_spread']}。")}


def question_rows(policy: dict, workorder: dict, cells: list[dict],
                  vectors: dict) -> list[dict]:
    by_key = {c.get("cell_id"): c for c in cells}
    rows: list[dict] = []
    for question in workorder.get("comparison_questions", []):
        subjects = question.get("subject_field_ids", [])
        kind = _question_kind(question)
        considered: list[str] = []
        for document in workorder.get("documents", []):
            document_id = document.get("source_document_id")
            if any((by_key.get(f"cell:{f}@{document_id}") or {}).get("value") is not None
                   for f in subjects):
                considered.append(document_id)
        if not considered:
            considered = sorted({c.get("source_document_id") for c in cells
                                 if c.get("field_id") == "metric_value"
                                 and c.get("value") is not None})
        set_verdict = ca.comparability_for_set(policy, vectors, considered) if considered else None
        if set_verdict and set_verdict["verdict"] == "comparable":
            comparable = list(considered)
        else:
            comparable = ca.largest_comparable_subset(policy, vectors, considered)
        canonical_unit = next(((by_key.get(f"cell:metric_value@{d}") or {}).get("unit", "")
                               for d in comparable
                               if (by_key.get(f"cell:metric_value@{d}") or {}).get("value") is not None
                               and (by_key.get(f"cell:metric_value@{d}") or {}).get("unit")), "")
        members: list[dict] = []
        for document_id in comparable:
            cell = by_key.get(f"cell:metric_value@{document_id}") or {}
            direction_cell = by_key.get(f"cell:metric_direction@{document_id}") or {}
            claim_cell = by_key.get(f"cell:claim_direction@{document_id}") or {}
            direction = direction_cell.get("value") or ""
            sign = normalized_direction(policy, direction)
            value = cell.get("value")
            converted = nc.metric_value_in(value, cell.get("unit", ""), canonical_unit, policy)
            members.append({
                "source_document_id": document_id,
                "value": value,
                "unit": cell.get("unit", ""),
                "canonical_value": converted,
                "canonical_unit": canonical_unit,
                "metric_identity": cell.get("metric_identity", ""),
                "metric_direction": direction,
                "normalized": (float(converted) * sign) if (converted is not None and sign) else None,
                "claim_direction": claim_cell.get("value"),
                "cell_id": cell.get("cell_id"),
                "locator": cell.get("locator", ""),
                "paragraph_id": cell.get("paragraph_id", ""),
            })
        verdict = classify_agreement(policy, kind, members)
        attributions = differing_fields(policy, vectors, comparable) if comparable else []
        attributed = sorted({item["attribution_id"] for item in attributions}) or ["unattributed"]
        finding_type = ""
        if verdict["verdict"] in ("conflicting", "partially_consistent"):
            if attributions:
                # data-source / metric / condition / method / sample differences are
                # explanations, not defects; only a verdict with NO differing field is
                # a defect we can name.
                finding_type = ""
            else:
                finding_type = "unattributed_conflict"
        retained = [d for d in considered if d not in comparable]
        rows.append({
            "question_id": question["question_id"],
            "question": question.get("question", ""),
            "kind": kind,
            "direction_reference": question.get("direction_reference", ""),
            "considered_document_ids": considered,
            "comparable_document_ids": comparable,
            "retained_noncomparable_document_ids": retained,
            "members": members,
            "verdict": verdict["verdict"],
            "spread": verdict.get("spread"),
            "direction_excluded_document_ids": verdict.get("direction_excluded_document_ids", []),
            "basis_zh": verdict["basis_zh"],
            "attributions": attributions,
            "attribution_ids": attributed,
            "blocking_axes": (set_verdict or {}).get("blocking_axes", []),
            "derived_from": [f"cell:metric_value@{d}" for d in comparable] + [f"diff:{question['question_id']}"],
            "finding_type": finding_type,
            "note_zh": ("可比成员不足或指标不可比时记 insufficient_evidence：这是诚实输出，不是拒答。"
                        if verdict["verdict"] == "insufficient_evidence" else
                        ("一致/冲突的判断必须带上可归因的差异字段。" if attributions else
                         "没有找到任何差异字段，归因显式记为 unattributed。")),
        })
    return rows


def synthesis_statements(policy: dict, question_rows_: list[dict],
                         decisions: list[dict]) -> list[dict]:
    """Every synthesis sentence is generated from matrix objects and cites them."""
    statements: list[dict] = []
    for row in question_rows_:
        members = ", ".join(row["comparable_document_ids"]) or "—"
        statements.append({
            "statement_id": f"S-{row['question_id']}",
            "kind": "question",
            "subject_id": row["question_id"],
            "statement_zh": (f"关于「{row['question']}」：在可比成员 [{members}] 上判定为 "
                             f"{row['verdict']}；被排除成员 "
                             f"{row['retained_noncomparable_document_ids']} 保留在矩阵中。"),
            "verdict": row["verdict"],
            "attribution_ids": row["attribution_ids"],
            "derived_from": row["derived_from"],
            "limits_zh": ("结论只覆盖可比成员；不可比成员的条件差异已在 matrices 与 comparability 中列出。"
                          if row["retained_noncomparable_document_ids"] else
                          "结论覆盖全部被考虑成员。"),
        })
    for decision in decisions:
        pooled = decision["pooled_document_ids"]
        statements.append({
            "statement_id": f"S-{decision['target_id']}",
            "kind": "target",
            "subject_id": decision["target_id"],
            "statement_zh": (f"关于「{decision['question']}」：合并决定为 {decision['decision']}"
                             + (f"，只合并 {pooled}" if pooled else "，不做任何合并")
                             + (f"；合并值 {decision['pooled_value']} {decision['pooled_unit']}"
                                if decision["pooled_value"] is not None and pooled else "")
                             + f"；依据：{decision['basis_zh']}"),
            "verdict": decision["decision"],
            "attribution_ids": sorted({item["attribution_id"]
                                       for reason in decision["exclusion_reasons"]
                                       for item in reason["blocking"]}) or [],
            "derived_from": [f"target:{decision['target_id']}"]
                            + [f"cell:metric_value@{d}" for d in pooled],
            "limits_zh": ("合并值只适用于列出的成员在列出的条件下；成员以外的条件保留在矩阵中，"
                          "不得外推到整个文献集合。" if pooled else
                          "无合并值，因此没有任何跨文献数字被汇总。"),
        })
    return statements


def run_conflict_audit(policy: dict, workorder: dict, cells: list[dict],
                       decisions: list[dict]) -> tuple[list[dict], list[dict]]:
    document_ids = [d.get("source_document_id") for d in workorder.get("documents", [])]
    vectors = ca.axis_vectors(policy, cells, [d for d in document_ids if d])
    rows = question_rows(policy, workorder, cells, vectors)
    statements = synthesis_statements(policy, rows, decisions)
    return rows, statements


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Agreement + attribution audit (advisory).")
    ap.add_argument("--workorder", default="")
    ap.add_argument("--base-dir", default=".")
    ap.add_argument("--cells", default="")
    ap.add_argument("--targets", default="")
    ap.add_argument("--policy", default=str(POLICY_PATH))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = nc.load_policy(args.policy)
    if not args.workorder:
        print(json.dumps({"status": "no_input", "note": "pass --workorder"}))
        return 0
    workorder_path = pathlib.Path(args.workorder)
    workorder = json.loads(workorder_path.read_text(encoding="utf-8"))
    cells = json.loads(pathlib.Path(args.cells).read_text(encoding="utf-8")) if args.cells else []
    targets = json.loads(pathlib.Path(args.targets).read_text(encoding="utf-8")) if args.targets else []
    document_ids = [d.get("source_document_id") for d in workorder.get("documents", [])]
    _vectors, decisions, _rows = ca.run_group_checks(policy, cells, targets, document_ids)
    rows, statements = run_conflict_audit(policy, workorder, cells, decisions)
    payload = {"questions": rows, "synthesis": statements}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            print(f"{row['question_id']:4s} {row['verdict']:22s} "
                  f"comparable={row['comparable_document_ids']} "
                  f"attribution={row['attribution_ids']}")
        for statement in statements:
            print(f"  {statement['statement_id']:8s} {statement['statement_zh'][:110]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
