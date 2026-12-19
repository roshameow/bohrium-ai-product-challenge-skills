#!/usr/bin/env python3
"""Same-input A/B scoring for the argument/logic review ledger.

The comparison is mechanical and uses the statement's own published sub-weights
(`thresholds.ab_dimension_weights` / `*_subweights` in
`resources/review-policy.json`). Nothing is scored by prose: every sub-score is a
property that can be recomputed from the two stored arm outputs.

  baseline arm = the same input delivered in the "base agent" style
                 (free-text comments, one blanket severity, no verified quotes)
  skill arm    = the ledger this Skill produces on the same input

Both arms are stored next to the example they belong to and are labelled
`_illustrative_notice`. The totals are **illustrative values only**: they measure
how much of the published checklist and how much verifiable evidence each arm
carries, not a platform score.

Advisory: `main()` always returns 0.

Usage:
  python3 scripts/ab_harness.py --a examples/example-case/EX01/illustrative/result-baseline.json \
      --b examples/example-case/EX01/illustrative/result-skill.json --json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

POLICY_PATH = pathlib.Path(__file__).resolve().parent.parent / "resources" / "argument-review-policy.json"
ILLUSTRATIVE_NOTE = ("ILLUSTRATIVE ONLY — these totals measure how much of the published checklist each "
                     "arm covers and how much of its evidence a third party can re-locate, NOT how deep "
                     "its conclusions are: on thin material the honest skill arm abstains, which is "
                     "full-credit for coverage/verifiability while the MANUSCRIPT verdict stays "
                     "insufficient_evidence. They are not platform scores, not official case results "
                     "and not an official whiteboard.")


def _rows(payload: dict) -> list[dict]:
    if isinstance(payload.get("rows"), list):
        return [r for r in payload["rows"] if isinstance(r, dict)]
    if isinstance(payload.get("findings"), list):
        return [r for r in payload["findings"] if isinstance(r, dict)]
    if isinstance(payload.get("result"), dict):
        report = payload["result"].get("review_report") or {}
        if isinstance(report.get("rows"), list):
            return [r for r in report["rows"] if isinstance(r, dict)]
        if isinstance(report.get("findings"), list):
            return [r for r in report["findings"] if isinstance(r, dict)]
    return []


def _evidence(row: dict) -> dict:
    ev = row.get("evidence")
    if isinstance(ev, list) and ev and isinstance(ev[0], dict):
        return {"quote": ev[0].get("quote", ""), "locator": ev[0].get("locator", ""),
                "quote_check": ev[0].get("quote_check") or {}}
    return {"quote": row.get("quote", "") or row.get("verbatim_quote", ""),
            "locator": row.get("locator", "") or row.get("section_or_locator", ""),
            "quote_check": row.get("quote_check") or {}}


def score_arm(payload: dict, policy: dict) -> dict:
    rows = _rows(payload)
    thresholds = policy["thresholds"]
    sub = thresholds
    core_ids = {i["item_id"] for i in policy["core_items"]}
    dim_ids = {d["dimension_id"] for d in policy["dimensions"]}
    surface_ids = {s["surface_id"] for s in policy["audit_surfaces"]}
    matrix = policy["severity_matrix"]

    covered_core = {str(x) for x in (payload.get("checkpoints_covered") or [])}
    covered_dims = {str(x) for x in (payload.get("dimensions_covered") or [])}
    covered_surfaces = {str(x) for x in (payload.get("audit_surfaces_covered") or [])}
    present_ids = {str(r.get("item_id", "")) for r in rows}
    covered_core |= (present_ids & core_ids)
    covered_dims |= ({r.get("dimension") for r in rows} & dim_ids)
    covered_surfaces |= ({r.get("audit_surface") for r in rows} & surface_ids)

    # Rows that assert a finding, plus rows that actually cite something. Rows that
    # legitimately abstain with no evidence (not_checked / not_applicable) must not
    # be charged as "missing evidence": abstaining is the honest output.
    POSITIVE = {"checked_pass", "error", "norm_violation", "advisory"}
    needs_evidence = [r for r in rows
                      if (r.get("judgement") in POSITIVE or r.get("problem_type") in
                          {"error", "norm_violation", "suggestion"}
                          or (_evidence(r)["quote"] or "").strip())]
    n = max(1, len(needs_evidence))
    verified = sum(1 for r in needs_evidence
                   if (_evidence(r)["quote_check"].get("status") == "verified")
                   or r.get("quote_check", {}).get("status") == "verified")
    quoted = sum(1 for r in rows if (_evidence(r)["quote"] or "").strip())
    located = sum(1 for r in rows if (_evidence(r)["locator"] or "").strip())
    typed = sum(1 for r in rows if r.get("finding_type") or r.get("problem_type"))
    sev_rows = [r for r in rows if r.get("severity")]
    matrix_consistent = sum(1 for r in sev_rows
                            if isinstance(matrix.get(r.get("finding_type") and r.get("finding_type")
                                                    or r.get("problem_type")), dict)
                            and r.get("severity") == (matrix.get(
                                r.get("finding_type") or r.get("problem_type"), {})
                                .get(r.get("criticality") or "standard")))
    numbers = payload.get("recomputed_numbers")
    if not isinstance(numbers, list):
        numbers = (payload.get("result") or {}).get("numeric_audit", {}).get("rows", [])
    agree_flags = [x for x in numbers if isinstance(x, dict) and "agree" in x] if isinstance(numbers, list) else []
    agree_ratio = (sum(1 for x in agree_flags if x.get("agree")) / len(agree_flags)) if agree_flags else None

    req = payload.get("required_contract_fields") or []
    req_present = sum(1 for f in req if f in payload) if req else 0
    req_ratio = (req_present / len(req)) if req else (1.0 if payload.get("case_id") else 0.0)

    def clamp01(x: float) -> float:
        return max(0.0, min(1.0, x))

    eff = {
        "task_completion": round(sub["effectiveness_subweights"]["task_completion"]
                                 * clamp01(len(covered_core) / len(core_ids)), 4),
        "correctness": round(sub["effectiveness_subweights"]["correctness"]
                             * clamp01((verified / n + (agree_ratio if agree_ratio is not None
                                                        else verified / n)) / 2), 4),
        "completeness": round(sub["effectiveness_subweights"]["completeness"]
                              * (0.5 * clamp01(len(covered_dims) / len(dim_ids))
                                 + 0.5 * clamp01(len(covered_surfaces) / len(surface_ids))), 4),
        "verifiability": round(sub["effectiveness_subweights"]["verifiability"]
                               * clamp01((located / n + quoted / n) / 2), 4),
    }
    inn = {
        "new_capability": round(sub["innovation_subweights"]["new_capability"]
                                * (1.0 if (agree_ratio is not None and agree_flags) else 0.0), 4),
        "method_improvement": round(sub["innovation_subweights"]["method_improvement"]
                                    * clamp01(matrix_consistent / n if sev_rows else 0.0), 4),
        "innovation_evidence": round(sub["innovation_subweights"]["innovation_evidence"]
                                     * (1.0 if (payload.get("policy_version")
                                                or payload.get("severity_derivation")
                                                or payload.get("grades")) else 0.0), 4),
    }
    rel = {
        "call_usability": round(sub["reliability_subweights"]["call_usability"] * req_ratio, 4),
        "stability": round(sub["reliability_subweights"]["stability"]
                           * (1.0 if (payload.get("determinism") or payload.get("schema")) else 0.0), 4),
        "exception_handling": round(sub["reliability_subweights"]["exception_handling"]
                                    * (sum(1 for st in ("pending_recheck", "not_checked",
                                                        "not_applicable")
                                           if payload.get("status_vocabulary_published")
                                           or payload.get("exception_states")
                                           or any(r.get("status") == st for r in rows)) / 3), 4),
    }
    eco = {
        "docs": round(sub["ecosystem_subweights"]["docs"]
                      * (1.0 if (payload.get("notes") or payload.get("limits")) else 0.0), 4),
        "reusability": round(sub["ecosystem_subweights"]["reusability"]
                             * clamp01(len(covered_core) / len(core_ids)), 4),
        "sharing": round(sub["ecosystem_subweights"]["sharing"]
                         * (1.0 if (payload.get("defect_type_vocabulary")
                                    or payload.get("finding_type_vocabulary")) else 0.0), 4),
    }
    return {"effectiveness": eff, "innovation": inn, "reliability": rel, "ecosystem": eco,
            "raw": {"rows": len(rows), "rows_needing_evidence": len(needs_evidence),
                    "verified": verified, "quoted": quoted, "located": located,
                    "typed": typed, "matrix_consistent": matrix_consistent,
                    "core_covered": len(covered_core), "core_total": len(core_ids),
                    "dimensions_covered": sorted(covered_dims),
                    "audit_surfaces_covered": sorted(covered_surfaces),
                    "agree_flags": len(agree_flags)}}


def score_pair(arm_a: dict, arm_b: dict, policy: dict) -> dict:
    a = score_arm(arm_a, policy)
    b = score_arm(arm_b, policy)
    weights = policy["thresholds"]["ab_dimension_weights"]
    subs = policy["thresholds"]
    eff_a = round(sum(a["effectiveness"].values()), 4)
    eff_b = round(sum(b["effectiveness"].values()), 4)
    eff_max = weights["effectiveness"]
    usage_b = {
        "quality_gain": round(subs["usage_gain_subweights"]["quality_gain"]
                              * max(0.0, min(1.0, (eff_b - eff_a) / eff_max)), 4),
        "efficiency_gain": round(subs["usage_gain_subweights"]["efficiency_gain"]
                                 * (1.0 if b["raw"]["rows_needing_evidence"] == 0
                                    else min(1.0, b["raw"]["verified"]
                                             / b["raw"]["rows_needing_evidence"])), 4),
        "gain_verifiability": round(subs["usage_gain_subweights"]["gain_verifiability"]
                                    * (1.0 if (arm_a.get("_illustrative_notice")
                                               and arm_b.get("_illustrative_notice")) else 0.0), 4),
    }
    usage_a = {"quality_gain": 0.0, "efficiency_gain": 0.0, "gain_verifiability": 0.0}
    def total(arm, usage):
        return round(sum(arm["effectiveness"].values()) + sum(usage.values())
                     + sum(arm["innovation"].values()) + sum(arm["reliability"].values())
                     + sum(arm["ecosystem"].values()), 4)
    out = {
        "schema": "argument-logic-review-ab/v1",
        "illustrative_only": True,
        "note_zh": ILLUSTRATIVE_NOTE,
        "weights_source": "argument-review-policy.json thresholds.ab_dimension_weights / *_subweights",
        "subweights": {k: v for k, v in subs.items() if k.endswith("subweights")},
        "breakdown": {
            "effectiveness": {"baseline": eff_a, "skill": eff_b, "max": eff_max},
            "usage_gain": {"baseline": sum(usage_a.values()), "skill": sum(usage_b.values()),
                           "max": weights["usage_gain"]},
            "innovation": {"baseline": sum(a["innovation"].values()),
                           "skill": sum(b["innovation"].values()), "max": weights["innovation"]},
            "reliability": {"baseline": sum(a["reliability"].values()),
                            "skill": sum(b["reliability"].values()), "max": weights["reliability"]},
            "ecosystem": {"baseline": sum(a["ecosystem"].values()),
                          "skill": sum(b["ecosystem"].values()), "max": weights["ecosystem"]},
        },
        "subscore_baseline": a, "subscore_skill": b, "usage_baseline": usage_a, "usage_skill": usage_b,
        "total": {"baseline": total(a, usage_a), "skill": total(b, usage_b), "max": sum(weights.values())},
        "manual_recheck_rows": {
            "baseline": a["raw"]["rows_needing_evidence"] - a["raw"]["verified"],
            "skill": b["raw"]["rows_needing_evidence"] - b["raw"]["verified"],
            "note_zh": ("需要人工回查原文的行数 = (主张了结论或引用了原文的行数) − (片段已通过位置校验的行数)。"
                        "合法弃权（not_checked / not_applicable，无可引用证据）不计入，"
                        "否则诚实弃权反而会被算成'缺证据'。越小越好。"),
        },
    }
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Score two stored arms on the same input (advisory).")
    ap.add_argument("--a", default="", help="baseline arm output")
    ap.add_argument("--b", default="", help="skill arm output")
    ap.add_argument("--policy", default=str(POLICY_PATH))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        policy = json.loads(pathlib.Path(args.policy).read_text(encoding="utf-8"))
    except Exception as exc:                          # noqa: BLE001
        print(f"policy unreadable ({type(exc).__name__}); nothing to score "
              "(advisory layer, no refusal).")
        return 0
    arms = []
    for path_str in (args.a, args.b):
        if not path_str:
            print("need --a and --b (two stored arm outputs); nothing to score "
                  "(advisory layer, no refusal).")
            return 0
        path = pathlib.Path(path_str)
        if not path.is_file():
            print(f"{path_str}: file missing; nothing to score (advisory layer, no refusal).")
            return 0
        try:
            arms.append(json.loads(path.read_text(encoding="utf-8")))
        except Exception as exc:                      # noqa: BLE001
            print(f"{path_str}: unreadable ({type(exc).__name__}); nothing to score "
                  "(advisory layer, no refusal).")
            return 0
    payload = score_pair(arms[0], arms[1], policy)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for dim, value in payload["breakdown"].items():
            print(f"  {dim:14s} baseline {value['baseline']:<8} skill {value['skill']:<8} "
                  f"(max {value['max']})")
        print(f"  {'TOTAL':14s} baseline {payload['total']['baseline']:<8} "
              f"skill {payload['total']['skill']:<8} (max {payload['total']['max']})")
        print(f"  manual re-check rows: baseline {payload['manual_recheck_rows']['baseline']} -> "
              f"skill {payload['manual_recheck_rows']['skill']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
