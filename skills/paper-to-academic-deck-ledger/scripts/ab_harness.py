#!/usr/bin/env python3
"""Same-input A/B scoring for the paper-to-deck ledger.

Both arms are **stored, labelled illustrative** files produced from the same synthetic
input under one input signature:

  arm A (baseline) = a general Agent's paper-to-slides output reproduced deterministically
                     (paragraph-to-bullet dumping, no locators, no notes discipline,
                     no figure migration record, no render record);
  arm B (skill)    = this Skill's own deterministic output on the same input.

Every sub-score is mechanical and recomputable from the two stored files; weights come
from the statement's own table (40/25/15/10/10 with the published subweights). The totals
measure coverage and re-locatability, NOT depth of science; they are not platform scores.

Advisory: exit 0.

Usage:
  python3 scripts/ab_harness.py --a examples/example-case/EX01/illustrative/result-baseline.json \
      --b examples/example-case/EX01/illustrative/result-skill.json --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import _common as C  # noqa: E402

ILLUSTRATIVE_NOTE = ("ILLUSTRATIVE ONLY — these totals measure how much of the required page "
                     "structure, how much evidence a third party can re-locate, and how many of the "
                     "six rubric elements each arm covers. They are NOT platform scores, not official "
                     "case results and not an official whiteboard.")


def _plan(arm: dict) -> dict:
    return arm.get("slide_plan") or {}


def _ev(arm: dict) -> dict:
    return arm.get("evidence_map") or {}


def _result(arm: dict) -> dict:
    return arm.get("result") or {}


def required_types(policy: dict) -> set[str]:
    return set(policy["slide_types"]["required_page_roles"])


def locator_ratio(plan: dict) -> float:
    slides = plan.get("slides") or []
    if not slides:
        return 0.0
    located = sum(1 for s in slides if any((x.get("locator") or "").strip() for x in s.get("sources") or []))
    return located / len(slides)


def verified_credit(ev: dict) -> float:
    rows = [x for sl in ev.get("slides", []) for x in sl.get("sources", [])]
    if not rows:
        return 0.0
    return sum((x.get("verification") or {}).get("credit", 0.0) for x in rows) / len(rows)


def manual_lookup_items(plan: dict, ev: dict) -> int:
    """Pages a human must fetch a source for: a claim with no re-located slice."""
    by_slide: dict[Any, bool] = {}
    for sl in ev.get("slides", []):
        by_slide[sl.get("slide")] = any(
            (x.get("verification") or {}).get("state") in ("verified", "verified_moved")
            for x in sl.get("sources", []))
    n = 0
    for s in plan.get("slides", []):
        if not s.get("claim"):
            continue
        if s.get("abstention_page"):
            continue
        if not by_slide.get(s.get("index"), False):
            n += 1
    return n


def six_element_coverage(arm: dict, policy: dict) -> float:
    validation = arm.get("validation") or {}
    cov = (validation.get("six_element_coverage") or {}).get("coverage")
    if isinstance(cov, (int, float)):
        return float(cov)
    present = 0
    keys = policy["six_elements"]["keys"]
    if _plan(arm).get("slides") and all(s.get("claim") for s in _plan(arm)["slides"]):
        present += 2  # main_line + page_structure
    if (_ev(arm).get("slides") or []) and any(s.get("sources") for s in _plan(arm).get("slides", [])):
        present += 1  # figure_reference
    notes = [s.get("speaker_notes") for s in _plan(arm).get("slides", [])]
    if notes and all(bool(n) for n in notes):
        present += 1  # narration_logic
    if (arm.get("build") or {}).get("preserved_parts_sha256_output"):
        present += 1  # template_constraint
    if (arm.get("render_manifest") or {}).get("parity"):
        present += 1  # export_render
    return present / len(keys)


def score_arm(arm: dict, policy: dict) -> dict[str, Any]:
    w = policy["rubric_weights"]
    plan = _plan(arm)
    ev = _ev(arm)
    build = arm.get("build") or {}
    man = arm.get("render_manifest") or {}
    result = _result(arm)
    package = arm.get("package") or {}
    slides = plan.get("slides") or []
    types = {s.get("slide_type") for s in slides}
    deck_declared = bool(result.get("presentation") or (result.get("result") or {}).get("editable_presentation"))

    tc = 0.7 * (len(types & required_types(policy)) / len(required_types(policy))) + 0.3 * (1.0 if deck_declared else 0.0)
    credit = verified_credit(ev)
    audit_findings = len((arm.get("fidelity_audit") or {}).get("numeric_findings", []))
    correctness = 0.6 * credit + 0.4 * (1.0 / (1.0 + audit_findings))
    completeness = six_element_coverage(arm, policy)
    gold = arm.get("page_gold_standard") or {}
    verifiability = (0.5 * (1.0 if gold.get("pages") else 0.0)
                     + 0.3 * locator_ratio(plan)
                     + 0.2 * (1.0 if ev.get("slides") else 0.0))
    manual = manual_lookup_items(plan, ev)
    new_capability = sum([
        1.0 if gold.get("pages") else 0.0,
        1.0 if (plan.get("figure_migration") or []) else 0.0,
        1.0 if all(isinstance(s.get("speaker_notes"), (dict, str)) for s in slides) and slides else 0.0,
        1.0 if (plan.get("abstention") or []) else 0.0,
    ]) / 4.0
    method_improvement = sum([
        1.0 if any((x.get("verification") or {}).get("state") for sl in ev.get("slides", [])
                   for x in sl.get("sources", [])) else 0.0,
        1.0 if (arm.get("fidelity_audit") or {}).get("figure_records") else 0.0,
        1.0 if (arm.get("figure_assets") or {}).get("assets") else 0.0,
        1.0 if build.get("preserved_parts_sha256_output") else 0.0,
    ]) / 4.0
    exception = len(result.get("exception_handling") or result.get("exceptions") or [])
    reliability_trigger = 1.0 if package.get("skill_md") else 0.0
    reliability_stability = 0.5 * (1.0 if build.get("slide_count") == len(slides) and slides else 0.0) \
        + 0.5 * (1.0 if man.get("parity", {}).get("png_previews") == len(slides) and slides else 0.0)
    reliability_exception = min(1.0, exception / 3.0)
    docs = min(1.0, (package.get("docs") or 0) / 3.0)
    reuse = min(1.0, ((package.get("scripts") or 0) + (package.get("resources") or 0) + (package.get("examples") or 0)) / 12.0)
    sharing = 0.5 * (1.0 if package.get("examples_labelled") else 0.0) + 0.5 * (1.0 if package.get("gap_table") else 0.0)

    subs = {
        "task_completion": round(tc, 4), "result_correctness": round(correctness, 4),
        "result_completeness": round(completeness, 4), "result_verifiability": round(verifiability, 4),
        "new_capability": round(new_capability, 4), "method_improvement": round(method_improvement, 4),
        "trigger_and_usability": round(reliability_trigger, 4), "run_stability": round(reliability_stability, 4),
        "exception_handling": round(reliability_exception, 4), "documentation": round(docs, 4),
        "resource_reusability": round(reuse, 4), "sharing_value": round(sharing, 4),
    }
    dims = {
        "actual_effect": (w["actual_effect_subweights"]["task_completion"] * subs["task_completion"]
                          + w["actual_effect_subweights"]["result_correctness"] * subs["result_correctness"]
                          + w["actual_effect_subweights"]["result_completeness"] * subs["result_completeness"]
                          + w["actual_effect_subweights"]["result_verifiability"] * subs["result_verifiability"]),
        "reliability": (w["reliability_subweights"]["trigger_and_usability"] * subs["trigger_and_usability"]
                        + w["reliability_subweights"]["run_stability"] * subs["run_stability"]
                        + w["reliability_subweights"]["exception_handling"] * subs["exception_handling"]),
        "ecosystem": (w["ecosystem_subweights"]["documentation"] * subs["documentation"]
                      + w["ecosystem_subweights"]["resource_reusability"] * subs["resource_reusability"]
                      + w["ecosystem_subweights"]["sharing_value"] * subs["sharing_value"]),
    }
    return {"subs": subs, "dims": {k: round(v, 3) for k, v in dims.items()},
            "manual_lookup_items": manual, "correctness": round(correctness, 4),
            "verified_credit": round(credit, 4), "locator_ratio": round(locator_ratio(plan), 4),
            "deck_declared": deck_declared, "slide_types": sorted(types)}


def score_pair(a: dict, b: dict, policy: dict) -> dict[str, Any]:
    w = policy["rubric_weights"]
    sa = score_arm(a, policy)
    sb = score_arm(b, policy)
    ug = w["usage_gain_subweights"]
    delta = sb["correctness"] - sa["correctness"]
    quality_gain = 1.0 if delta > 0.05 else (0.5 if delta > -0.05 else 0.0)
    base_manual = sa["manual_lookup_items"]
    skill_manual = sb["manual_lookup_items"]
    efficiency = 1.0 if base_manual == 0 else round(max(0.0, 1.0 - (skill_manual / base_manual)), 4)
    same_input = a.get("input_signature") == b.get("input_signature") and bool(a.get("input_signature"))
    labelled = ("_illustrative_notice" in a) and ("_illustrative_notice" in b)
    gain_verifiability = 1.0 if (same_input and labelled) else (0.5 if same_input else 0.0)
    innovation_evidence = sum([
        1.0 if same_input else 0.0,
        1.0 if (b.get("package") or {}).get("boundary_notes") else 0.0,
        1.0 if (b.get("figure_assets") or {}).get("assets") else 0.0,
    ]) / 3.0
    usage_gain = (ug["quality_gain"] * quality_gain + ug["efficiency_gain"] * efficiency
                  + ug["gain_verifiability"] * gain_verifiability)
    innovation = (w["innovation_gain_subweights"]["new_capability"] * sb["subs"]["new_capability"]
                  + w["innovation_gain_subweights"]["method_improvement"] * sb["subs"]["method_improvement"]
                  + w["innovation_gain_subweights"]["innovation_evidence"] * innovation_evidence)
    total_a = round(sa["dims"]["actual_effect"] + sa["dims"]["reliability"] + sa["dims"]["ecosystem"], 3)
    total_b = round(sb["dims"]["actual_effect"] + usage_gain + innovation
                    + sb["dims"]["reliability"] + sb["dims"]["ecosystem"], 3)
    return {
        "policy": {"weights": {k: w[k] for k in ("actual_effect", "usage_gain", "innovation_gain",
                                                 "reliability", "ecosystem")}},
        "input_signature": a.get("input_signature"),
        "arm_a_baseline": {**sa, "usage_gain": None, "innovation_gain": None, "total": total_a},
        "arm_b_skill": {**sb, "usage_gain": round(usage_gain, 3), "innovation_gain": round(innovation, 3),
                        "total": total_b},
        "usage_gain_subs": {"quality_gain": round(quality_gain, 4), "efficiency_gain": efficiency,
                            "gain_verifiability": gain_verifiability,
                            "correctness_delta": round(delta, 4),
                            "manual_lookup_items": {"baseline": base_manual, "skill": skill_manual}},
        "innovation_subs": {"new_capability": sb["subs"]["new_capability"],
                            "method_improvement": sb["subs"]["method_improvement"],
                            "innovation_evidence": round(innovation_evidence, 4)},
        "delta_total": round(total_b - total_a, 3),
        "_illustrative_notice": ILLUSTRATIVE_NOTE,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", required=True)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    policy = C.load_policy()
    a = C.read_json(Path(args.a), {}) or {}
    b = C.read_json(Path(args.b), {}) or {}
    out = score_pair(a, b, policy)
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"baseline total {out['arm_a_baseline']['total']} / 100")
        print(f"skill    total {out['arm_b_skill']['total']} / 100   (delta {out['delta_total']})")
        print(f"correctness delta {out['usage_gain_subs']['correctness_delta']}; "
              f"manual lookup {out['usage_gain_subs']['manual_lookup_items']}")
        print(out["_illustrative_notice"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
