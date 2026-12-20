#!/usr/bin/env python3
"""Derived severity and aggregation for a cross-document comparison ledger.

Severity is **never assigned freely**: it is read out of the published matrix

    severity = severity_matrix[finding_type][criticality]

with ``criticality ∈ {critical, standard}`` taken from the *subject* of the row (the
field for a cell row, the checkpoint for a checkpoint row, ``critical`` for a
pooling claim).  ``pending_recheck`` keeps the level it *would* have if confirmed and
is flagged ``severity_confirmed=false`` so it never drives the verdict.

Two questions are graded separately and never mixed (policy ``grades``):

* **A. comparison_completeness** - how complete *this comparison* is:
  ``coverage = judged / (judged + pending_recheck + not_checked)``;
  ``not_applicable`` leaves the denominator.
* **B. comparison_verdict** - how sound the *comparison result* is:
  ``coverage < overall_coverage_min -> insufficient_evidence``; else any S1 ->
  ``not_reliable``; any S2 -> ``needs_revision``; only S3/S4 -> ``minor_gaps``;
  nothing -> ``clean``.

"how many findings did you report" is deliberately **not** a quality signal.

Advisory: ``main()`` always returns 0.

Usage:
  python3 scripts/severity_grade.py --rows rows.json --json
  python3 scripts/severity_grade.py --show-matrix
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
POLICY_PATH = HERE.parent / "resources" / "comparison-policy.json"


def load_policy(path: pathlib.Path | str | None = None) -> dict:
    return json.loads(pathlib.Path(path or POLICY_PATH).read_text(encoding="utf-8"))


def derive_severity(policy: dict, finding_type: str, criticality: str,
                    confirmed: bool = True) -> dict:
    """Return {severity, confirmed, source} straight from the published matrix."""
    key = finding_type or "checked_pass"
    matrix = policy["severity_matrix"]
    if key not in matrix:
        key = "advisory"
    level = matrix[key].get(criticality if criticality in ("critical", "standard")
                            else "standard", "none")
    return {
        "severity": level,
        "severity_confirmed": bool(confirmed) and level != "none",
        "severity_source": "severity_matrix[finding_type][criticality]",
        "finding_type": key,
        "criticality": criticality,
        "weight": policy["severity_levels"].get(level, {}).get("weight", 0),
    }


def row_status(policy: dict, judgement: str) -> str:
    return policy["judgement_status"].get(judgement, "problems")


def is_finding(judgement: str) -> bool:
    return judgement not in ("checked_pass", "pending_recheck", "not_checked", "not_applicable")


def aggregate(policy: dict, rows: list[dict]) -> dict:
    thresholds = policy["thresholds"]
    severity_counts: dict[str, int] = {level: 0 for level in policy["severity_levels"]}
    unconfirmed: dict[str, int] = {level: 0 for level in policy["severity_levels"]}
    status_counts: dict[str, int] = {}
    dimension_stats: dict[str, dict] = {}
    confirmed_items: dict[str, list] = {level: [] for level in policy["severity_levels"]}
    unconfirmed_items: dict[str, list] = {level: [] for level in policy["severity_levels"]}
    finding_index = 0

    for row in rows:
        judgement = row.get("judgement", "checked_pass")
        status = row.get("status") or row_status(policy, judgement)
        status_counts[status] = status_counts.get(status, 0) + 1
        dimension = row.get("dimension") or "D?"
        stats = dimension_stats.setdefault(dimension, {
            "items_total": 0, "items_judged": 0, "items_pending_recheck": 0,
            "items_not_checked": 0, "items_not_applicable": 0, "severity_counts": {},
        })
        stats["items_total"] += 1
        if status == "not_applicable":
            stats["items_not_applicable"] += 1
        elif status == "pending_recheck":
            stats["items_pending_recheck"] += 1
        elif status == "not_checked":
            stats["items_not_checked"] += 1
        else:
            stats["items_judged"] += 1
        level = row.get("severity") or "none"
        if status == "problems" and level != "none":
            stats["severity_counts"][level] = stats["severity_counts"].get(level, 0) + 1
            if row.get("severity_confirmed", True):
                severity_counts[level] = severity_counts.get(level, 0) + 1
                finding_index += int(row.get("weight", policy["severity_levels"][level]["weight"]))
                confirmed_items[level].append(row.get("row_id"))
            else:
                unconfirmed[level] = unconfirmed.get(level, 0) + 1
                unconfirmed_items[level].append(row.get("row_id"))

    judged = sum(1 for r in rows if (r.get("status") or row_status(policy, r.get("judgement", "")))
                 in ("passed", "problems"))
    pending = sum(1 for r in rows if (r.get("status") or row_status(policy, r.get("judgement", "")))
                  == "pending_recheck")
    not_checked = sum(1 for r in rows if (r.get("status") or row_status(policy, r.get("judgement", "")))
                      == "not_checked")
    not_applicable = sum(1 for r in rows if (r.get("status") or row_status(policy, r.get("judgement", "")))
                         == "not_applicable")
    denominator = judged + pending + not_checked
    coverage = round(judged / denominator, 4) if denominator else 0.0

    low_coverage: list[str] = []
    for dimension, stats in sorted(dimension_stats.items()):
        local_denominator = (stats["items_judged"] + stats["items_pending_recheck"]
                             + stats["items_not_checked"])
        stats["coverage"] = (round(stats["items_judged"] / local_denominator, 4)
                             if local_denominator else 0.0)
        stats["grade"] = ("sufficient" if stats["coverage"] >= thresholds["dimension_coverage_floor"]
                          else "insufficient_evidence")
        if stats["grade"] == "insufficient_evidence" and local_denominator:
            low_coverage.append(dimension)

    if coverage < thresholds["overall_coverage_min"]:
        verdict = "insufficient_evidence"
    elif severity_counts.get("S1"):
        verdict = "not_reliable"
    elif severity_counts.get("S2"):
        verdict = "needs_revision"
    elif severity_counts.get("S3") or severity_counts.get("S4"):
        verdict = "minor_gaps"
    else:
        verdict = "clean"

    return {
        "coverage": coverage,
        "judged": judged,
        "pending_recheck": pending,
        "not_checked": not_checked,
        "not_applicable": not_applicable,
        "total_rows": len(rows),
        "grade": ("sufficient" if coverage >= thresholds["overall_coverage_min"]
                  else "insufficient_evidence"),
        "per_dimension": dimension_stats,
        "low_coverage_dimensions": low_coverage,
        "derivation_zh": ("coverage = 可判定行 /（可判定 + 待复核 + 未检查）；"
                          f"dimension_coverage_floor={thresholds['dimension_coverage_floor']}；"
                          f"overall_coverage_min={thresholds['overall_coverage_min']}。"),
        "comparison_verdict": verdict,
        "severity_counts": severity_counts,
        "unconfirmed_severity_counts": unconfirmed,
        "finding_index": finding_index,
        "weights_source": "severity_levels[level].weight (S1=8, S2=4, S3=2, S4=1)",
        "confirmed_items": {k: [x for x in v if x] for k, v in confirmed_items.items()},
        "unconfirmed_items": {k: [x for x in v if x] for k, v in unconfirmed_items.items()},
        "status_counts": status_counts,
        "verdict_derivation_zh": policy["grades"]["comparison_verdict"]["derivation_zh"],
        "confirmed_rule_zh": ("comparison_verdict 只用 severity_confirmed=true 的行；"
                              "待复核行保留'若确认后'的等级但不参与判定。"),
    }


def show_matrix(policy: dict) -> str:
    lines = ["severity = severity_matrix[finding_type][criticality]", "",
             "| finding_type | critical 主体 | standard 主体 |", "|---|---|---|"]
    for finding_type, mapping in policy["severity_matrix"].items():
        lines.append(f"| `{finding_type}` | {mapping.get('critical', '-')} "
                     f"| {mapping.get('standard', '-')} |")
    lines += ["", "| level | weight | meaning |", "|---|---|---|"]
    for level, spec in policy["severity_levels"].items():
        lines.append(f"| {level} {spec['name_zh']} | {spec['weight']} | {spec['meaning_zh']} |")
    lines += ["", "| judgement | status |", "|---|---|"]
    for judgement, status in policy["judgement_status"].items():
        lines.append(f"| `{judgement}` | `{status}` |")
    return "\n".join(lines)


def demo_rows(policy: dict) -> list[dict]:
    """A tiny self-consistent fixture used by `--demo` and by the self-test."""
    out = []
    for index, (finding, criticality) in enumerate([
        ("wrong_cell_value", "critical"), ("metric_mismatch", "critical"),
        ("direction_error", "standard"), ("advisory", "standard"),
        ("checked_pass", "critical"), ("pending_recheck", "critical"),
        ("not_checked", "standard"), ("not_applicable", "critical"),
    ]):
        derived = derive_severity(policy, finding, criticality)
        out.append({
            "row_id": f"DEMO{index:02d}",
            "dimension": "D1" if index % 2 else "D2",
            "judgement": finding,
            "criticality": criticality,
            **derived,
            "status": row_status(policy, finding),
        })
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Derived severity + aggregation (advisory).")
    ap.add_argument("--rows", default="")
    ap.add_argument("--policy", default=str(POLICY_PATH))
    ap.add_argument("--show-matrix", action="store_true")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = load_policy(args.policy)
    if args.show_matrix:
        print(show_matrix(policy))
        return 0
    if args.rows:
        rows = json.loads(pathlib.Path(args.rows).read_text(encoding="utf-8"))
    else:
        rows = demo_rows(policy)
    payload = {"rows": len(rows), "aggregate": aggregate(policy, rows)}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        agg = payload["aggregate"]
        print(f"rows={len(rows)} coverage={agg['coverage']} grade={agg['grade']} "
              f"verdict={agg['comparison_verdict']} index={agg['finding_index']} "
              f"severity={agg['severity_counts']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
