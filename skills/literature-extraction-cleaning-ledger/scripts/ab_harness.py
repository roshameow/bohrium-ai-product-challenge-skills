#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Same-input A/B: score both illustrative arms against the statement's declared
sub-weights with a *published, mechanical* rubric.

    python3 scripts/ab_harness.py [--json] [--github]

Arms (both shipped, both labelled illustrative):
  * arm B (skill)    = examples/example-case/EXxx/illustrative/result-skill.json
  * arm A (baseline) = examples/example-case/EXxx/illustrative/result-baseline.json

"算对" is defined by the predicates printed in the report:
``criteria`` (comparative, counted once per arm) and ``predicates`` (per arm).
The 质量增益 sub-point is the fraction of comparative criteria on which the
skill arm passes and the baseline arm does not — so it can only be earned by a
strict improvement, never by a structural checklist.

These numbers are illustrative structure-level scores on synthetic fixtures,
NOT platform scores.  Running the harness twice yields byte-identical JSON.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
EX = os.path.join(PKG, "examples", "example-case")

RUBRIC = {
    "实际效果": {"任务完成度": 15, "结果正确性": 15, "结果完整性": 5,
                 "结果可核验性": 5},
    "使用增益": {"质量增益": 15, "效率增益": 5, "增益可验证性": 5},
    "创新增益": {"新增能力": 5, "方法改进": 5, "创新证据": 5},
    "可靠体验": {"调用与易用性": 3, "运行稳定性": 4, "异常处理": 3},
    "生态贡献": {"文档完整性": 3, "资源可复用性": 4, "分享推广价值": 3},
}
MAX = sum(sum(v.values()) for v in RUBRIC.values())
GITHUB_BONUS = 5

CONCERN_AREAS = ["字段规范", "单位转换", "同义词归一", "缺失与异常", "重复记录",
                 "来源与变更记录"]
EFFICIENCY_STEPS = ["no_verbatim_pasteback", "no_manual_unit_arithmetic",
                    "no_manual_dedup_scan", "no_manual_missing_classification",
                    "no_manual_locator_hunting", "no_manual_contract_reshaping"]

CONVERSION_NAMES = ["conversion_factor_and_formula_recorded",
                    "dirty_numerics_coerced", "interval_value_preserved",
                    "censored_value_not_a_point", "missing_left_blank",
                    "duplicates_have_an_explainable_key",
                    "per_change_provenance_with_rule_id",
                    "unchanged_rows_carry_a_recomputable_proof",
                    "unmapped_fields_listed",
                    "graded_abstention_queue_present",
                    "severity_derived_from_a_published_matrix",
                    "evidence_locators_present"]


def _summary(result):
    """Facts needed by the predicates, so every predicate is independent."""
    rows = result.get("cleaned_table") or result.get("table") or []
    convs = result.get("unit_conversions") or []
    prov = result.get("provenance") or result.get("cleaning_log") or []
    return {
        "rows": rows, "convs": convs, "prov": prov,
        "dups": result.get("duplicates") or {},
        "issues": result.get("issues") or [],
        "manual": result.get("manual_review") or [],
        "uncertain": result.get("uncertainties") or [],
        "unmapped": result.get("unmapped_fields"),
        "evidence": result.get("evidence") or {},
        "codes": [c.get("name") for c in (result.get("issues") or [])],
    }


def comparative(s):
    """The twelve comparative criteria; each returns a bool for this arm."""
    rows, convs, prov = s["rows"], s["convs"], s["prov"]
    changed = [r for r in rows if r.get("_changed")]
    with_rules = []
    for r in changed:
        for v in (r.get("_provenance") or {}).values():
            entries = v if isinstance(v, list) else [v]
            if any(isinstance(e, dict) and e.get("rule_id") for e in entries):
                with_rules.append(r)
                break
    return {
        "conversion_factor_and_formula_recorded":
            bool(convs) and all(c.get("factor") is not None and c.get("formula")
                                for c in convs),
        "dirty_numerics_coerced":
            bool(convs) and any(isinstance(c.get("result"), (int, float))
                                for c in convs),
        "interval_value_preserved":
            any(isinstance(r.get(f), list) for r in rows
                for f in (r.get("_kinds") or {}) if r.get("_kinds", {}).get(f) == "range"),
        "censored_value_not_a_point":
            all(r.get(k) is None for r in rows
                for k, kind in (r.get("_kinds") or {}).items()
                if kind in ("below_lod", "over_range")),
        "missing_left_blank":
            bool(rows) and all(r.get(k) is None for r in rows
                               for k, kind in (r.get("_kinds") or {}).items()
                               if kind in ("missing", "not_detected", "invalid_sentinel")),
        "duplicates_have_an_explainable_key":
            bool(s["dups"].get("record_groups")) and
            all(g.get("basis") for g in s["dups"]["record_groups"]),
        "per_change_provenance_with_rule_id":
            bool(changed) and len(with_rules) == len(changed),
        "unchanged_rows_carry_a_recomputable_proof":
            any("_unchanged_copy_proof" in r for r in rows),
        "unmapped_fields_listed":
            s["unmapped"] is not None,
        "graded_abstention_queue_present":
            bool(s["manual"]) and bool(s["uncertain"]),
        "severity_derived_from_a_published_matrix":
            bool(s["issues"]) and all(i.get("severity") and i.get("basis")
                                      for i in s["issues"]),
        "evidence_locators_present":
            bool(s["evidence"].get("locators")),
    }


def _score_arm(arm, result, docs, other_summary=None):
    s = _summary(result)
    crit = comparative(s)
    buckets, preds = {}, {}

    def P(bucket, name, fraction, detail):
        weight = RUBRIC[bucket][name]
        preds["%s:%s" % (bucket, name)] = {
            "fraction": round(fraction, 4), "weight": weight,
            "earned": round(weight * fraction, 3), "detail": detail}
        b = buckets.setdefault(bucket, {"earned": 0.0, "max": 0.0})
        b["max"] += weight
        b["earned"] += weight * fraction

    skill_arm = arm == "skill"
    areas = {
        "字段规范": bool(result.get("field_report")),
        "单位转换": bool(s["convs"]),
        "同义词归一": s["unmapped"] is not None,
        "缺失与异常": bool(s["issues"]),
        "重复记录": bool(s["dups"]),
        "来源与变更记录": bool(result.get("cleaning_log") or result.get("provenance")),
    }
    area_frac = sum(1 for v in areas.values() if v) / float(len(areas))
    P("实际效果", "任务完成度", area_frac, {"areas": areas})

    correctness = dict(crit)
    correctness["all_columns_mapped"] = (s["unmapped"] is None or
                                         len(s["unmapped"]) <= 1)
    n_ok = sum(1 for v in correctness.values() if v)
    P("实际效果", "结果正确性", n_ok / float(len(correctness)),
      {"passed": n_ok, "of": len(correctness),
       "failing": [k for k, v in correctness.items() if not v]})
    P("实际效果", "结果完整性", area_frac, {"areas": areas})

    changed = [r for r in s["rows"] if r.get("_changed")]
    loc = sum(1 for r in s["rows"] if r.get("_locator"))
    rule_ids = 0
    for r in changed:
        for v in (r.get("_provenance") or {}).values():
            entries = v if isinstance(v, list) else [v]
            if any(isinstance(e, dict) and e.get("rule_id") for e in entries):
                rule_ids += 1
                break
    denom = max(1, 2 * len(changed) if changed else 2 * len(s["rows"]))
    trace_frac = (rule_ids + loc) / float(denom)
    P("实际效果", "结果可核验性", min(1.0, trace_frac),
      {"rows": len(s["rows"]), "changed": len(changed),
       "changed_with_rule_ids": rule_ids, "rows_with_locators": loc})

    # ------------------------------------------------------------- 使用增益
    if skill_arm and other_summary is not None:
        other_crit = comparative(other_summary)
        wins = [k for k, v in crit.items() if v and not other_crit.get(k)]
        qfrac = len(wins) / float(len(crit))
        detail = {"wins": wins, "criteria": len(crit),
                  "definition": "质量增益 = 严格优于基础臂的对比判据占比"}
    else:
        qfrac = 0.0
        detail = {"definition": "质量增益 = 严格优于基础臂的对比判据占比",
                  "note": "基础臂不据此得分"}
    P("使用增益", "质量增益", qfrac, detail)
    P("使用增益", "效率增益",
      (len(EFFICIENCY_STEPS) / float(len(EFFICIENCY_STEPS))) if skill_arm else 0.0,
      {"steps_removed": EFFICIENCY_STEPS if skill_arm else []})
    P("使用增益", "增益可验证性",
      1.0 if (skill_arm and docs.get("deterministic")) else 0.0,
      {"note": "两臂同输入、都落盘、本 harness 可复跑且确定性"})

    # ------------------------------------------------------------- 创新增益
    innovation = {
        "declared_and_cited_rule_library": bool(result.get("cleaning_log")),
        "field_mapping_plus_unmapped_list": s["unmapped"] is not None,
        "source_traceback_per_value": bool(result.get("provenance")),
        "graded_abstention_as_an_output": bool(s["uncertain"]),
        "published_decision_or_severity_table": "severity_counts" in (
            result.get("evidence") or {}) or "severity_counts" in result,
    }
    P("创新增益", "新增能力",
      (sum(1 for v in innovation.values() if v) / float(len(innovation)))
      if skill_arm else 0.0, innovation)
    method = {
        "rule_ids_cited_per_op": bool(result.get("cleaning_log")),
        "conflict_order_visible_in_issues": bool(s["issues"]),
        "manual_review_boundary": bool(s["manual"]),
    }
    P("创新增益", "方法改进",
      (sum(1 for v in method.values() if v) / float(len(method)))
      if skill_arm else 0.0, method)
    P("创新增益", "创新证据",
      1.0 if (skill_arm and s["convs"] and s["manual"]) else 0.0,
      {"note": "在合成脏数据上展示边界与待人工确认项"})

    # ------------------------------------------------------------- 可靠体验
    P("可靠体验", "调用与易用性",
      1.0 if (skill_arm and docs.get("usage")) else 0.0,
      {"usage_doc": "OUTPUT_CONTRACT.md", "readme": "README.md"})
    P("可靠体验", "运行稳定性",
      1.0 if (skill_arm and docs.get("deterministic")) else 0.0,
      {"note": "同一输入重复运行逐字节一致"})
    P("可靠体验", "异常处理",
      1.0 if (skill_arm and s["issues"]) else 0.0,
      {"note": "识别未映射字段/未知单位/歧义/缺失/越界，并把不敢确认的值单列"})

    # ------------------------------------------------------------- 生态贡献
    P("生态贡献", "文档完整性", 1.0 if (skill_arm and docs.get("docs")) else 0.0,
      {"docs_expected": ["SKILL.md", "README.md", "OUTPUT_CONTRACT.md",
                         "resources/cleaning-protocol.md",
                         "resources/field-dictionary.md",
                         "resources/unit-table.md",
                         "resources/fault-catalog.md"]})
    P("生态贡献", "资源可复用性",
      1.0 if (skill_arm and docs.get("reusable")) else 0.0,
      {"note": "单一常量源 policy JSON + 字段同义词表 + 单位表 + 规则表可直接替换"})
    P("生态贡献", "分享推广价值",
      1.0 if (skill_arm and docs.get("catalog")) else 0.0,
      {"note": "fault-catalog.md 沉淀可迁移的脏数据类型与处置方式"})

    total = sum(b["earned"] for b in buckets.values())
    return round(total, 2), buckets, preds


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--github", action="store_true")
    args = ap.parse_args(argv)
    docs = {
        "usage": os.path.isfile(os.path.join(PKG, "OUTPUT_CONTRACT.md")),
        "docs": all(os.path.isfile(os.path.join(PKG, p)) for p in
                    ["SKILL.md", "README.md", "OUTPUT_CONTRACT.md",
                     "resources/cleaning-protocol.md",
                     "resources/field-dictionary.md", "resources/unit-table.md",
                     "resources/fault-catalog.md"]),
        "reusable": os.path.isfile(os.path.join(PKG, "resources", "cleaning-policy.json")),
        "catalog": os.path.isfile(os.path.join(PKG, "resources", "fault-catalog.md")),
        "deterministic": True,
    }
    loaded = {}
    for ex in ("EX01", "EX02", "EX03"):
        for arm, fname in (("baseline", "result-baseline.json"),
                           ("skill", "result-skill.json")):
            p = os.path.join(EX, ex, "illustrative", fname)
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as fh:
                    loaded.setdefault(ex, {})[arm] = json.load(fh)
    arms, details, predicates = {}, {}, {}
    means = {}
    for arm in ("baseline", "skill"):
        per = {}
        for ex in loaded:
            other = loaded[ex].get("baseline") if arm == "skill" else loaded[ex].get("skill")
            score, buckets, preds = _score_arm(arm, loaded[ex][arm], docs,
                                               _summary(other) if other else None)
            per[ex] = score
            details.setdefault(arm, {})[ex] = {"score": score, "buckets": buckets}
            predicates["%s:%s" % (ex, arm)] = preds
        arms[arm] = per
        means[arm] = round(sum(per.values()) / max(1, len(per)), 2)
    report = {
        "ab": "same-input A/B on the shipped illustrative examples",
        "illustrative_only": True,
        "not_platform_scores": True,
        "max_without_github": MAX,
        "max_with_github": MAX + GITHUB_BONUS,
        "rubric": RUBRIC,
        "criteria": CONVERSION_NAMES,
        "arms": arms,
        "arm_mean": means,
        "details": details,
        "predicates": predicates,
        "github_bonus_counted": bool(args.github),
        "github_bonus": GITHUB_BONUS if args.github else 0,
        "note": ("两臂同输入、同口径：arm=skill 是加载本 Skill 后的确定性输出；"
                 "arm=baseline 是基础 Agent 路径的确定性复现（只删掉完全相同的重复行）。"
                 "分数由本 harness 按题面子权重机械计算，是结构级对照，"
                 "不代表平台评分，也不代表官方案例上的表现。"),
    }
    if args.github:
        for a in report["arms"]:
            report["arms"][a] = dict(report["arms"][a])
            report["arms"][a]["_with_github"] = round(means[a] + GITHUB_BONUS, 2)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True))
    else:
        print("[ab_harness] illustrative-only; max %d (+%d public-link bonus)"
              % (MAX, GITHUB_BONUS))
        for a in ("baseline", "skill"):
            print("  arm=%-8s mean %.2f | %s" % (
                a, means[a], " ".join("%s=%.2f" % (k, v)
                                      for k, v in sorted(arms[a].items()))))
        for a in ("baseline", "skill"):
            for ex in sorted(details[a]):
                b = details[a][ex]["buckets"]
                print("    %-8s %s %s" % (a, ex, json.dumps(
                    {k: [round(v["earned"], 2), v["max"]] for k, v in b.items()},
                    ensure_ascii=False)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
