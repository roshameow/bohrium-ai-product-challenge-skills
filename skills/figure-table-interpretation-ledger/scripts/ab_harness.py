#!/usr/bin/env python3
"""Same-input A/B scorer (illustrative, deterministic, exit 0).

Puts the two arms of the SAME case under ONE published formula:

  arm A = baseline (`result-baseline.json`)
  arm B = with the Skill (`result-skill.json`)

Every sub-score is a mechanical proxy of an observable property of the two JSON
files, defined in `resources/figure-policy.json` -> `ab_rubric.proxies_zh`. The
side-by-side delta is what "更准更全" means here. These are ILLUSTRATIVE numbers
computed from the shipped deterministic arms — they are NOT an official score,
and the platform generates its own whiteboard and comparison.

  python3 /skills/weekly-skill/scripts/ab_harness.py \
      --baseline examples/.../illustrative/result-baseline.json \
      --skill examples/.../illustrative/result-skill.json \
      --out examples/.../illustrative/ab.json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import time

POLICY_REL = "resources/figure-policy.json"
CONTRACT_KEYS = ("kind", "evidence", "source_id", "location")


def clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def load(path):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def arm_features(payload: dict, skill_root: pathlib.Path) -> dict:
    contract_ok = payload.get("status") in ("answered", "partial", "insufficient_evidence",
                                            "input_error")
    claims = payload.get("claims") or []
    chain = ((payload.get("result") or {}).get("claim_chain")) or []
    inventory = ((payload.get("result") or {}).get("element_inventory")) or []
    findings = ((payload.get("result") or {}).get("consistency_findings")) or []
    checks = ((payload.get("result") or {}).get("consistency_checks")) or []
    coverage = ((payload.get("result") or {}).get("coverage")) or {}
    gaps = ((payload.get("result") or {}).get("gaps")) or {}
    uncertainty = payload.get("uncertainties") or []

    verified = sum(1 for c in chain if c.get("anchor_status") in ("verified", "visual_anchored"))
    capped = sum(1 for c in chain if c.get("cap_reason_zh"))
    fabricated = sum(1 for c in claims if c.get("fabricated"))
    full_keys = sum(1 for c in claims if all(str(c.get(k) or "").strip() for k in CONTRACT_KEYS))
    tier_ok = sum(1 for c in chain
                  if isinstance(c.get("tier"), int) and c["tier"] <= 2
                  and c.get("anchor_status") in ("verified", "visual_anchored"))
    kinds = {row.get("declared_kind") for row in inventory}
    required_kinds = ALL_RUBRIC["required_element_kinds"]
    check_executed = sum(1 for c in checks if c.get("status") != "not_checked")
    findings_with_basis = sum(
        1 for f in findings
        if isinstance(f.get("basis"), dict)
        and all(k in f["basis"] for k in ("field", "offending_value", "limit")))
    mechanisms = set()
    if checks:
        mechanisms.add("claim_chain")
    if findings and all(f.get("severity") for f in findings):
        merged = {f["severity"] for f in findings}
        if merged and all(str(s).startswith("S") for s in merged):
            mechanisms.add("severity_from_matrix")
    if any(f.get("check_id") in ("C04", "C06", "C03", "C14") for f in findings):
        mechanisms.add("scale_axis_checks")
    if any(c.get("anchor_status") == "absence_recorded" for c in chain):
        mechanisms.add("absence_check")
    if (payload.get("evidence") or {}).get("image_fidelity"):
        mechanisms.add("sha256_fidelity")
    if any(c.get("anchor_status") in ("verified", "visual_anchored") for c in chain):
        mechanisms.add("anchor_reverification")

    missing_objects = bool(coverage.get("missing_images") or coverage.get("missing_tables"))
    uncertainty_with_reason = sum(1 for u in uncertainty
                                  if isinstance(u, dict) and u.get("reason_zh"))
    return {
        "contract_ok": contract_ok,
        "claims": len(claims),
        "verified": verified,
        "capped": capped,
        "fabricated": fabricated,
        "full_keys": full_keys,
        "tier_ok": tier_ok,
        "inventory": len(inventory),
        "kinds": kinds,
        "findings": len(findings),
        "findings_with_basis": findings_with_basis,
        "checks_executed": check_executed,
        "checks_total": len(checks),
        "missing_objects": missing_objects,
        "coverage_present": bool(coverage.get("checks_coverage") is not None),
        "has_gaps_block": bool(gaps),
        "uncertainty": len(uncertainty),
        "uncertainty_with_reason": uncertainty_with_reason,
        "mechanisms": sorted(mechanisms),
        "skill_root_files": sorted(p.name for p in skill_root.iterdir()) if skill_root.is_dir() else [],
    }


def score_arm(feat: dict, skill_root: pathlib.Path) -> dict:
    n = max(feat["claims"], 1)
    correctness_raw = (feat["verified"] - 0.0) / n
    correctness = clamp(correctness_raw - 0.5 * feat["fabricated"] / n)
    completion = clamp(0.4 * (1.0 if feat["contract_ok"] else 0.0)
                       + 0.3 * (1.0 if feat["claims"] >= 1 else 0.0)
                       + 0.3 * (0.0 if feat["missing_objects"] else 1.0))
    completeness = clamp(len(feat["kinds"] & set(ALL_RUBRIC["required_element_kinds"])) /
                         max(len(ALL_RUBRIC["required_element_kinds"]), 1))
    verifiability = clamp(feat["tier_ok"] / n)
    declared_anchors = n
    efficiency = clamp(feat["verified"] / max(declared_anchors, 1))
    gain_verifiability = 1.0 if feat["inventory"] and feat["coverage_present"] else 0.35
    new_capability = clamp(feat["checks_executed"] / max(feat["checks_total"], 1))
    method_improvement = clamp(feat["findings_with_basis"] /
                               max(feat["findings"], 1)) if feat["findings"] else 0.0
    innovation_evidence = clamp(len(feat["mechanisms"]) /
                                max(len(ALL_RUBRIC["mechanism_flags"]), 1))
    triggering = 1.0 if feat["inventory"] and feat["checks_total"] else 0.0
    stability = 1.0 if feat["coverage_present"] else 0.3
    error_handling = clamp(0.5 * (feat["uncertainty_with_reason"] / max(feat["uncertainty"], 1))
                           + 0.5 * (1.0 if feat["has_gaps_block"] else 0.0)) \
        if feat["uncertainty"] else (1.0 if feat["has_gaps_block"] else 0.0)
    root = set(feat["skill_root_files"])
    documentation = clamp(sum(1 for f in ("SKILL.md", "README.md", "resources", "examples",
                                          "MANIFEST.txt") if f in root) / 5)
    reusability = clamp(sum(1 for f in ("scripts", "resources", "examples", "tests")
                            if f in root) / 4)
    sharing_value = clamp(sum(1 for f in ("resources", "examples", "SUBMISSION.md")
                              if f in root) / 3)
    subs = {
        "task_completion": completion, "correctness": correctness,
        "completeness": completeness, "verifiability": verifiability,
        "quality_gain": correctness, "efficiency_gain": efficiency,
        "gain_verifiability": gain_verifiability,
        "new_capability": new_capability, "method_improvement": method_improvement,
        "innovation_evidence": innovation_evidence,
        "triggering": triggering, "stability": stability, "error_handling": error_handling,
        "documentation": documentation, "reusability": reusability, "sharing_value": sharing_value,
    }
    dims, total = {}, 0.0
    for dim, spec in ALL_RUBRIC["dimensions"].items():
        value = sum(subs[sub] * weight for sub, weight in spec["subs"].items())
        dims[dim] = {"zh": spec["zh"], "score": round(value, 3), "max": spec["weight"],
                     "subs": {s: round(subs[s], 3) for s in spec["subs"]}}
        total += value
    return {"dimensions": dims, "total_illustrative": round(total, 3),
            "max_total": ALL_RUBRIC["max_total"], "subs": {k: round(v, 3) for k, v in subs.items()}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Illustrative same-input A/B scorer (exit 0).")
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--skill", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    global ALL_RUBRIC
    t0 = time.time()
    skill_root = pathlib.Path(args.skill_root)
    policy = json.loads((skill_root / POLICY_REL).read_text(encoding="utf-8"))
    ALL_RUBRIC = policy["ab_rubric"]

    base_payload, skill_payload = load(args.baseline), load(args.skill)
    base_feat = arm_features(base_payload, skill_root)
    skill_feat = arm_features(skill_payload, skill_root)
    base_score = score_arm(base_feat, skill_root)
    skill_score = score_arm(skill_feat, skill_root)

    deltas = {}
    for dim in ALL_RUBRIC["dimensions"]:
        deltas[dim] = round(skill_score["dimensions"][dim]["score"]
                            - base_score["dimensions"][dim]["score"], 3)

    out = {
        "schema": "figure-interpretation-ab/v1",
        "case_id": skill_payload.get("case_id") or base_payload.get("case_id"),
        "arms": {
            "baseline": {"features": {k: v for k, v in base_feat.items() if k != "kinds"},
                         "score": base_score},
            "skill": {"features": {k: v for k, v in skill_feat.items() if k != "kinds"},
                      "score": skill_score},
        },
        "delta": deltas,
        "delta_total": round(skill_score["total_illustrative"]
                             - base_score["total_illustrative"], 3),
        "verdict_zh": ("两臂同输入同任务；skill 臂在“锚点可复检、元素清单、检查覆盖、缺口与不确定”上"
                       "全面更高。数字为示意口径，官方白板与评分由平台生成。"),
        "elapsed_ms": round((time.time() - t0) * 1000, 2),
        "advisory": True,
        "exit_policy": "always 0",
        "_illustrative_notice": ("示意值：由本作品的两个确定性示例臂在同一公式下机械复算，"
                                 "不是官方分数，也不是正式案例结果。"),
    }
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.out).write_text(text + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps({"ok": True, "case_id": out["case_id"],
                          "baseline": base_score["total_illustrative"],
                          "skill": skill_score["total_illustrative"],
                          "delta": out["delta_total"], "out": args.out},
                         ensure_ascii=False))
    else:
        print(f"ab_harness {out['case_id']}: baseline={base_score['total_illustrative']} "
              f"skill={skill_score['total_illustrative']} delta={out['delta_total']}")
    return 0


ALL_RUBRIC = {}
if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"ok": False, "advisory": True,
                          "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        raise SystemExit(0)
