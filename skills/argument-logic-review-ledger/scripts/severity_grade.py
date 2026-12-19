#!/usr/bin/env python3
"""Derived severity + published aggregation for the argument/logic review.

Two separate questions are answered, and they are never mixed:

* `review_completeness` — how complete **this review** is: per dimension and per
  audit surface, `coverage = judged / (judged + pending_recheck + not_checked)`,
  with `not_applicable` leaving the denominator.
* `manuscript_verdict` — what the **manuscript** earns: driven by the derived
  severity counts, never by the number of comments.

Severity is *derived*, never assigned freely (rule A03):
`severity = severity_matrix[finding_type][criticality]`, both published in
`resources/argument-review-policy.json`. `pending_recheck` rows keep the severity they
would carry if confirmed and are marked `confirmed=false`.

Advisory: `main()` always returns 0 and never refuses an input.

Usage:
  python3 scripts/severity_grade.py --ledger /app/work/review.json --json
  python3 scripts/severity_grade.py --rows rows.json --json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

POLICY_PATH = pathlib.Path(__file__).resolve().parent.parent / "resources" / "review-policy.json"

JUDGED = {"checked_pass", "error", "insufficient_evidence", "norm_violation", "advisory"}
PENDING = {"pending_recheck"}
NOT_CHECKED = {"not_checked"}
EXCLUDED = {"not_applicable"}


def load_policy(path: pathlib.Path | str = POLICY_PATH) -> dict:
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def severity_for(finding_type: str, criticality: str, policy: dict) -> str:
    matrix = policy["severity_matrix"]
    row = matrix.get(finding_type)
    if not isinstance(row, dict):
        return "none"
    return row.get(criticality) or row.get("critical") or "none"


def severity_weight(severity: str, policy: dict) -> int:
    return policy["severity_levels"].get(severity, {}).get("weight", 0)


def dimension_coverage(rows: list[dict]) -> dict:
    judged = [r for r in rows if r.get("judgement") in JUDGED]
    pending = [r for r in rows if r.get("judgement") in PENDING]
    unchecked = [r for r in rows if r.get("judgement") in NOT_CHECKED]
    excluded = [r for r in rows if r.get("judgement") in EXCLUDED]
    denominator = len(judged) + len(pending) + len(unchecked)
    coverage = round(len(judged) / denominator, 4) if denominator else 0.0
    return {"items_total": len(rows), "items_judged": len(judged), "items_pending_recheck": len(pending),
            "items_not_checked": len(unchecked), "items_not_applicable": len(excluded),
            "judged": len(judged), "pending_recheck": len(pending),
            "not_checked": len(unchecked), "not_applicable": len(excluded),
            "coverage": coverage,
            "passed": sum(1 for r in judged if r.get("judgement") == "checked_pass"),
            "pass_rate": round(sum(1 for r in judged if r.get("judgement") == "checked_pass")
                               / len(judged), 4) if judged else None,
            "severity_counts": _sev_counts(rows),
            "unconfirmed_severity_counts": _sev_counts([r for r in rows if not _confirmed(r)])}


def _sev_counts(rows: list[dict]) -> dict:
    return {s: sum(1 for r in rows if r.get("severity") == s) for s in ("S1", "S2", "S3", "S4", "none")}


def review_completeness(rows: list[dict], policy: dict) -> dict:
    thresholds = policy["thresholds"]
    grades = policy["grades"]["review_completeness"]
    per_dim = {d["dimension_id"]: dimension_coverage([r for r in rows if r.get("dimension") == d["dimension_id"]])
               for d in policy["dimensions"]}
    per_surface = {s["surface_id"]: dimension_coverage([r for r in rows if r.get("audit_surface") == s["surface_id"]])
                   for s in policy["audit_surfaces"]}
    judged = [r for r in rows if r.get("judgement") in JUDGED]
    pending = [r for r in rows if r.get("judgement") in PENDING]
    unchecked = [r for r in rows if r.get("judgement") in NOT_CHECKED]
    denominator = len(judged) + len(pending) + len(unchecked)
    coverage = round(len(judged) / denominator, 4) if denominator else 0.0
    low = sorted(d for d, v in per_dim.items()
                 if v["coverage"] < grades["dimension_coverage_floor"] and v["items_total"])
    low_surfaces = sorted(s for s, v in per_surface.items()
                          if v["coverage"] < grades["dimension_coverage_floor"] and v["items_total"])
    return {
        "coverage": coverage, "judged": len(judged), "pending_recheck": len(pending),
        "not_checked": len(unchecked),
        "grade": grades["insufficient_coverage_grade"] if coverage < grades["overall_coverage_min"] else "sufficient",
        "per_dimension": per_dim, "per_audit_surface": per_surface,
        "low_coverage_dimensions": low, "low_coverage_surfaces": low_surfaces,
        "derivation": grades["definition"] +
                      f" | dimension_coverage_floor={grades['dimension_coverage_floor']}"
                      f" | overall_coverage_min={grades['overall_coverage_min']}",
        "note_zh": "coverage 评价本次审查自身的完备度，与稿件好坏无关。",
    }


def _confirmed(row: dict) -> bool:
    """A `pending_recheck` row carries the severity it WOULD have if confirmed; it
    must never drive the manuscript verdict (that is what `severity_confirmed`
    is for)."""
    return row.get("severity_confirmed") is not False


def manuscript_verdict(rows: list[dict], policy: dict, coverage: float) -> dict:
    grades = policy["grades"]["manuscript_verdict"]
    conf = [r for r in rows if _confirmed(r)]
    s1 = [r.get("item_id") for r in conf if r.get("severity") == "S1"]
    s2 = [r.get("item_id") for r in conf if r.get("severity") == "S2"]
    s3 = [r.get("item_id") for r in conf if r.get("severity") == "S3"]
    s4 = [r.get("item_id") for r in conf if r.get("severity") == "S4"]
    threshold = policy["grades"]["review_completeness"]["overall_coverage_min"]
    if coverage < threshold:
        verdict = "insufficient_evidence"
    elif s1:
        verdict = "unsound"
    elif s2:
        verdict = "major_revision"
    elif s3 or s4:
        verdict = "minor_revision"
    else:
        verdict = "no_findings"
    weights = policy["severity_levels"]
    index = sum(weights.get(r.get("severity"), {}).get("weight", 0) for r in conf)
    unconfirmed = [r for r in rows if not _confirmed(r)]
    u_counts = {s: sum(1 for r in unconfirmed if r.get("severity") == s) for s in ("S1", "S2", "S3", "S4")}
    return {
        "verdict": verdict,
        "severity_counts": {"S1": len(s1), "S2": len(s2), "S3": len(s3), "S4": len(s4)},
        "finding_index": index,
        "unconfirmed_severity_counts": u_counts,
        "unconfirmed_items": sorted(r.get("item_id") for r in unconfirmed
                                    if r.get("severity") in {"S1", "S2"}),
        "confirmed_rule_zh": ("manuscript_verdict 只用 severity_confirmed=true 的行；"
                              "待复核行保留'若确认后'的等级但不参与判定。"),
        "S1_items": sorted(s1), "S2_items": sorted(s2), "S3_items": sorted(s3), "S4_items": sorted(s4),
        "causal_findings": sorted(r.get("item_id") for r in conf
                                  if r.get("severity") in {"S1", "S2"}),
        "derivation": grades["rule"],
        "note_zh": grades["note"],
    }


def hidden_by_pending(rows: list[dict]) -> list[dict]:
    """S1/S2-weight judgements still parked in `pending_recheck`: they are the
    gaps a second reviewer must close before the verdict is final."""
    out = []
    for r in rows:
        if r.get("judgement") in PENDING and r.get("severity") in {"S1", "S2"}:
            out.append({"item_id": r.get("item_id"), "severity_if_confirmed": r.get("severity"),
                        "finding_type_if_confirmed": r.get("finding_type"),
                        "recheck_reason": r.get("recheck_reason") or r.get("abstain_reason") or "",
                        "locator": r.get("locator", "")})
    return out


def grade(rows: list[dict], policy: dict) -> dict:
    comp = review_completeness(rows, policy)
    verdict = manuscript_verdict(rows, policy, comp["coverage"])
    return {
        "review_completeness": comp,
        "manuscript_verdict": verdict,
        "severity_derivation": {
            "source": policy["severity_matrix"]["rule"],
            "matrix": {k: v for k, v in policy["severity_matrix"].items() if isinstance(v, dict)},
            "weights": {k: v.get("weight") for k, v in policy["severity_levels"].items()},
            "checked_against_active_levels": policy["thresholds"]["active_severity_levels"],
        },
        "pending_high_weight": hidden_by_pending(rows),
        "verdict_for_the_review": "clean" if not comp["low_coverage_dimensions"] else "review",
        "verdict_note": (policy["grades"].get("review_completeness") or {}).get("verdict_note") or policy["grades"].get("verdict_note", ""),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Derive severity and aggregate the review (advisory).")
    ap.add_argument("--ledger", default="")
    ap.add_argument("--rows", default="", help="JSON list of ledger rows")
    ap.add_argument("--policy", default=str(POLICY_PATH))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        policy = load_policy(args.policy)
    except Exception as exc:                          # noqa: BLE001
        print(f"policy unreadable ({type(exc).__name__}); nothing to aggregate (advisory layer, no refusal).")
        return 0
    rows: list[dict] = []
    if args.rows:
        try:
            rows = json.loads(pathlib.Path(args.rows).read_text(encoding="utf-8"))
        except Exception as exc:                      # noqa: BLE001
            print(f"rows unreadable ({type(exc).__name__}); nothing to aggregate (advisory layer).")
            return 0
    elif args.ledger:
        try:
            ledger = json.loads(pathlib.Path(args.ledger).read_text(encoding="utf-8"))
        except Exception as exc:                      # noqa: BLE001
            print(f"ledger unreadable ({type(exc).__name__}); nothing to aggregate (advisory layer).")
            return 0
        rows = ledger.get("rows") or (ledger.get("review") or {}).get("rows") or []
    else:
        print("no --ledger or --rows given; nothing to aggregate (advisory layer).")
        return 0
    if not isinstance(rows, list):
        print("rows payload is not a list; nothing to aggregate (advisory layer).")
        return 0
    payload = grade(rows, policy)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"manuscript_verdict={payload['manuscript_verdict']['verdict']} "
              f"review_completeness={payload['review_completeness']['coverage']} "
              f"({payload['review_completeness']['grade']})")
        for dim, value in payload["review_completeness"]["per_dimension"].items():
            print(f"  {dim}: coverage={value['coverage']} passed={value['passed']}/{value['judged']} "
                  f"pending={value['pending_recheck']} uncheched={value['not_checked']} "
                  f"severity={value['severity_counts']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
