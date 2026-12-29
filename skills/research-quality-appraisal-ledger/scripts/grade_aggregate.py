#!/usr/bin/env python3
"""Deterministic grade aggregation for the appraisal ledger.

Every threshold comes from resources/appraisal-policy.json (`grades` block);
nothing is hidden in code. Advisory layer: the script always exits 0.

Usage:
  python3 scripts/grade_aggregate.py --ledger <appraisal.json> --json
  python3 scripts/grade_aggregate.py --rows <rows.json> --dimensions D1,D2,D3,D4
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

CREDIT = {"met": 1.0, "partially_met": 0.5, "not_met": 0.0}
ABSTAIN = {"unclear", "not_reported"}
EXCLUDED = {"not_applicable"}
GRADE_ORDER = ["insufficient_evidence", "D", "C", "B", "A"]


def grade_of(score: float, coverage: float, grades: dict) -> str:
    if coverage < grades["insufficient_evidence_coverage"]:
        return "insufficient_evidence"
    if score >= grades["dimension_grade_thresholds"]["A"] and coverage >= grades["dimension_coverage_floor_for_A"]:
        return "A"
    if score >= grades["dimension_grade_thresholds"]["B"]:
        return "B"
    if score >= grades["dimension_grade_thresholds"]["C"]:
        return "C"
    return "D"


def dimension_result(rows: list[dict], grades: dict) -> dict:
    graded = [r for r in rows if r.get("judgement") in CREDIT]
    abstained = [r for r in rows if r.get("judgement") in ABSTAIN]
    excluded = [r for r in rows if r.get("judgement") in EXCLUDED]
    denominator = len(graded) + len(abstained)
    score = round(sum(CREDIT[r["judgement"]] for r in graded) / len(graded), 4) if graded else 0.0
    coverage = round(len(graded) / denominator, 4) if denominator else 0.0
    grade = grade_of(score, coverage, grades)
    if denominator == 0 and excluded:
        grade = "not_applicable"
    return {
        "items_total": len(rows),
        "items_graded": len(graded),
        "items_abstained": len(abstained),
        "items_not_applicable": len(excluded),
        "score": score,
        "coverage": coverage,
        "grade": grade,
        "abstained_items": [r.get("item_id") for r in abstained],
        "derivation": "score = Σcredit / graded (abstain is score-neutral); coverage = graded / (graded + abstained); "
                      f"A>={grades['dimension_grade_thresholds']['A']} with coverage>="
                      f"{grades['dimension_coverage_floor_for_A']}, B>={grades['dimension_grade_thresholds']['B']}, "
                      f"C>={grades['dimension_grade_thresholds']['C']}, else D; coverage<"
                      f"{grades['insufficient_evidence_coverage']} -> insufficient_evidence",
    }


def overall(rows: list[dict], grades: dict, dimensions: list[str]) -> dict:
    per_dim = {}
    for dim in dimensions:
        per_dim[dim] = dimension_result([r for r in rows if r.get("dimension") == dim], grades)
    graded = [r for r in rows if r.get("judgement") in CREDIT]
    abstained = [r for r in rows if r.get("judgement") in ABSTAIN]
    denominator = len(graded) + len(abstained)
    coverage = round(len(graded) / denominator, 4) if denominator else 0.0
    provisional_from_abstain = sorted(d for d, v in per_dim.items() if v["grade"] == "insufficient_evidence")
    not_applicable_dimensions = sorted(d for d, v in per_dim.items() if v["grade"] == "not_applicable")
    ranks = [GRADE_ORDER.index("D" if v["grade"] == "insufficient_evidence" else v["grade"])
             for v in per_dim.values() if v["grade"] != "not_applicable"]
    worst_rank = max(1, min(ranks)) if ranks else 1
    worst = GRADE_ORDER[worst_rank]
    if coverage < grades["overall_coverage_min"] or not rows:
        overall_grade = "insufficient_evidence"
    else:
        overall_grade = worst
    critical_items = set(grades.get("critical_items", []))
    critical_hits = sorted({r.get("item_id") for r in rows
                            if r.get("item_id") in critical_items and r.get("judgement") == "not_met"})
    cap = grades.get("critical_item_cap", "A")
    cap_applied = False
    if critical_hits and overall_grade in {"A", "B", "C", "D"}:
        if GRADE_ORDER.index(overall_grade) > GRADE_ORDER.index(cap):
            overall_grade = cap
            cap_applied = True
    return {
        "overall_grade": overall_grade,
        "worst_dimension_grade": worst,
        "coverage": coverage,
        "items_graded": len(graded),
        "items_abstained": len(abstained),
        "provisional_from_abstain": provisional_from_abstain,
        "not_applicable_dimensions": not_applicable_dimensions,
        "critical_items_not_met": critical_hits,
        "critical_item_cap": cap,
        "critical_cap_applied": cap_applied,
        "per_dimension": per_dim,
        "derivation": grades["worst_of_dimensions_rule"] + " | " + grades["overall_insufficient_rule"]
                      + " | " + grades.get("critical_item_note", ""),
    }


def bias_domains(rows: list[dict], policy: dict) -> dict:
    mapping = policy["bias_domain_map"]
    levels = policy["bias_levels"]
    to_signal = {"met": "未见迹象", "partially_met": "可能存在", "not_met": "明确存在",
                 "unclear": "证据不足", "not_reported": "证据不足", "not_applicable": "证据不足"}
    out = {}
    for item_id, domain in mapping.items():
        row = next((r for r in rows if r.get("item_id") == item_id), None)
        judgement = row.get("judgement") if row else "not_reported"
        signal = to_signal.get(judgement, "证据不足")
        out[domain] = {
            "item_id": item_id,
            "signal": signal,
            "risk_level": levels[signal]["risk_level"],
            "judgement": judgement,
            "rule": levels[signal]["rule"],
        }
    return out


def grade_ledger(ledger: dict, policy: dict) -> dict:
    dims = [d['dimension_id'] for d in policy['dimensions']]
    docs = ledger.get('documents') or (ledger.get('result') or {}).get('documents') or (ledger.get('appraisal') or {}).get('documents')
    if not docs:
        rows = (ledger.get('appraisal') or {}).get('rows',ledger.get('rows',[]))
        result = overall(rows,policy['grades'],dims)
        result['bias_domains'] = bias_domains(rows,policy)
        return result
    # Do not use a stale flattened mirror when a reviewer edits one document.
    result = overall([row for doc in docs for row in doc['rows']],policy['grades'],dims)
    result['by_document'] = {}
    issues = []
    for doc in docs:
        did = doc.get('document_id') or doc.get('source_id')
        rows = doc['rows']
        ids = [row.get('item_id') for row in rows]
        if not did or did in result['by_document'] or not all(ids) or len(set(ids)) != len(ids):
            issues.append('missing or duplicate document/item identity')
            continue
        calc = overall(rows,policy['grades'],dims)
        calc['bias_domains'] = bias_domains(rows,policy)
        calc['reported_grade'] = (doc.get('grade') or {}).get('overall_grade')
        calc['grade_changed'] = calc['reported_grade'] is not None and calc['reported_grade'] != calc['overall_grade']
        result['by_document'][did] = calc
    result['document_grades'] = {k:v['overall_grade'] for k,v in result['by_document'].items()}
    result['identity_issues'] = issues
    result['corpus_grade'] = ('insufficient_evidence' if issues else min(result['document_grades'].values(),key=GRADE_ORDER.index))
    result['bias_domains'] = next(iter(result['by_document'].values()))['bias_domains'] if len(docs)==1 and not issues else {}
    result['scope_note'] = 'overall_grade 是扁平条目诊断；多文献结论取 corpus_grade，偏倚只逐篇解释。'
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Aggregate appraisal rows into explainable grades (advisory).")
    ap.add_argument("--ledger", default="")
    ap.add_argument("--policy", default=str(pathlib.Path(__file__).resolve().parent.parent /
                                            "resources" / "appraisal-policy.json"))
    ap.add_argument("--rows", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        policy = json.loads(pathlib.Path(args.policy).read_text(encoding="utf-8"))
    except Exception:                                      # noqa: BLE001
        print("policy unreadable; nothing to aggregate (advisory layer, no refusal).")
        return 0
    if args.rows:
        rows = json.loads(pathlib.Path(args.rows).read_text(encoding="utf-8"))
        dimensions = [d["dimension_id"] for d in policy["dimensions"]]
        payload = overall(rows, policy["grades"], dimensions)
    else:
        try:
            ledger = json.loads(pathlib.Path(args.ledger).read_text(encoding="utf-8"))
        except Exception as exc:                           # noqa: BLE001
            print(f"ledger unreadable ({type(exc).__name__}); nothing to aggregate "
                  "(advisory layer, no refusal).")
            return 0
        payload = grade_ledger(ledger, policy)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if 'corpus_grade' in payload:
            print('corpus_grade=',payload['corpus_grade'],'document_grades=',payload['document_grades'])
            print(payload['scope_note'],payload['identity_issues'])
        print(f"overall_grade={payload['overall_grade']} coverage={payload['coverage']} "
              f"provisional_from_abstain={payload['provisional_from_abstain']}")
        for dim, value in payload["per_dimension"].items():
            print(f"  {dim}: grade={value['grade']} score={value['score']} coverage={value['coverage']} "
                  f"abstained={len(value['abstained_items'])}")
        for domain, value in payload.get("bias_domains", {}).items():
            print(f"  bias {domain}: {value['signal']} -> risk={value['risk_level']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
