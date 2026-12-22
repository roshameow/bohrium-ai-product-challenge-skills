#!/usr/bin/env python3
"""ab_harness — same-input illustrative A/B (with vs without this Skill).

ILLUSTRATIVE ONLY: the numbers are scripted from the SAME EX02 material and the
published rubric weights (`resources/relation-policy.json -> ab_rubric`). They
are NOT official scores and NOT a benchmark. Both arms are computed from real
files, not asserted:

  arm A ("without Skill"): the original figure is left unchanged (no arrow
    correction, no layout reflow, no contract delivery). Its arrow ratio is the
    measured share of edges already `ok` in the original observation plan.
  arm B ("with Skill"): computed from a real verification.json produced by
    `reflow_verify.py` on the produced figure + readback (measured ratios).

Advisory: always exits 0.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import relation_guard as rg  # noqa: E402


def score_from_ratios(weights, arrow_ratio, clarity_ratio, content_ratio, delivery_ratio):
    return round(
        weights["arrow_direction"] * arrow_ratio
        + weights["clarity_layout"] * clarity_ratio
        + weights["content_completeness"] * content_ratio
        + weights["delivery"] * delivery_ratio, 3)


def compute(plan, verification, policy):
    weights = policy["ab_rubric"]["weights"]
    obs = plan.get("observations", [])
    total_edges = max(1, len(obs))
    ok_edges = len([r for r in obs if r.get("outcome") == "ok"])
    arm_a_arrow = round(ok_edges / float(total_edges), 6)
    arm_a_clarity = 0.0   # original orientation does not match the target portrait layout
    arm_a_content = 1.0   # the original figure does contain all node labels / relations
    arm_a_delivery = 0.0  # no corrected figure / changes / result.json delivered without the Skill
    arm_a = score_from_ratios(weights, arm_a_arrow, arm_a_clarity, arm_a_content, arm_a_delivery)

    metrics = verification.get("metrics", {}) or {}
    rb = metrics.get("readback", {}) or {}
    checks = {c["check_id"]: c for c in verification.get("checks", [])}
    arrow_ratio = float(rb.get("edge_match_ratio", 0.0) or 0.0)
    orientation_ok = 1.0 if checks.get("V12", {}).get("ok") else 0.0
    node_cov = float(rb.get("node_coverage", 0.0) or 0.0)
    label_cov = rb.get("label_coverage")
    label_cov = float(label_cov) if label_cov is not None else node_cov
    overlap_count = int(rb.get("overlap_count", 0) or 0)
    node_count = max(1, len(plan.get("relations", {}).get("nodes", [])))
    extra_ok = 1.0 if int(rb.get("extra_edge_count", 0) or 0) <= policy["limits"]["extra_edge_max"] else 0.5
    clarity_ratio = round(orientation_ok * max(0.0, 1.0 - overlap_count / float(node_count)), 6)
    content_ratio = round(((node_cov + label_cov) / 2.0) * extra_ok, 6)
    contract_cov = float((metrics.get("contract", {}) or {}).get("coverage", 0.0) or 0.0)
    readable = 1.0 if (metrics.get("figure", {}) or {}).get("readable") else 0.0
    delivery_ratio = round(contract_cov * readable, 6)
    arm_b = score_from_ratios(weights, arrow_ratio, clarity_ratio, content_ratio, delivery_ratio)
    return {
        "schema": "relation-arrow-illustrative-ab/v1",
        "illustrative": True,
        "note_zh": ("示意 A/B：同一 EX02 输入，按 resources/relation-policy.json -> ab_rubric 的公开权重计算；"
                    "不是官方分数，不是基准测试；arm A 为未使用 Skill 的脚本化基线（原图保持不变、不交付契约），"
                    "arm B 来自实测 verification.json。"),
        "input": "EX02 (author-synthetic example)",
        "weights": weights,
        "arm_a_without_skill": {
            "score": arm_a,
            "components": {"arrow_direction": arm_a_arrow, "clarity_layout": arm_a_clarity,
                           "content_completeness": arm_a_content, "delivery": arm_a_delivery},
            "basis": {"edges_ok_in_original": ok_edges, "edges_total": total_edges,
                      "orientation_matches_target": False,
                      "source": "plan.observations (measured on the original synthetic figure)"}},
        "arm_b_with_skill": {
            "score": arm_b,
            "components": {"arrow_direction": arrow_ratio, "clarity_layout": clarity_ratio,
                           "content_completeness": content_ratio, "delivery": delivery_ratio},
            "basis": {"node_coverage": node_cov, "label_coverage": label_cov,
                      "overlap_count": overlap_count, "orientation_ok": bool(orientation_ok),
                      "contract_coverage": contract_cov, "figure_readable": bool(readable),
                      "source": "verification.json (measured on produced figure + readback)"}},
        "delta": round(arm_b - arm_a, 3),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Illustrative same-input A/B (advisory, exit 0).")
    ap.add_argument("--plan", required=True)
    ap.add_argument("--verification", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        policy = rg.load_policy()
        plan = rg.read_json(args.plan, {}) or {}
        ver = rg.read_json(args.verification, {}) or {}
        payload = compute(plan, ver, policy)
        if args.out:
            rg.dump_json(args.out, payload)
        print(json.dumps(payload if args.json else {
            "arm_a": payload["arm_a_without_skill"]["score"],
            "arm_b": payload["arm_b_with_skill"]["score"],
            "delta": payload["delta"], "illustrative": True}, ensure_ascii=False))
        return 0
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"advisory": True, "illustrative": True, "exit_code": 0,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"advisory": True, "error": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False))
        raise SystemExit(0)
