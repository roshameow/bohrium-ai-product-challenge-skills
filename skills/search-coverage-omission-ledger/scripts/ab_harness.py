#!/usr/bin/env python3
"""Same-input A/B scorer for the coverage/omission ledger (advisory, exit 0).

Compares two arms produced from the **same case input** — one without the Skill
(the baseline behaviour) and one with it — over 24 machine-checkable metrics, and
aggregates them with the statement's published sub-weights (40/25/15/10/10 and
15/15/5/5, 15/5/5, 5/5/5, 3/4/3, 3/4/3).  Every metric is a pure predicate over
the delivered JSON, so a reviewer can recompute the score.

    python3 scripts/ab_harness.py --case examples/example-case/EX01/input.json \
      --skill-result examples/example-case/EX01/illustrative/result-skill.json \
      --baseline-result examples/example-case/EX01/illustrative/result-baseline.json \
      --out ab-EX01.json

The numbers are **illustrative** comparisons of two stored outputs, never a
platform score.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

SCHEMA = "search-coverage-ab/v1"

METRICS = {
    "M01": "分母来自冻结参考集（denominator_source=frozen_reference_set）",
    "M02": "参考集有版本、归并规则与 eligible 计数",
    "M03": "每条合格记录都有逐条命中状态与匹配层级",
    "M04": "遗漏台账行数等于 omitted 数（未命中没有离开清单）",
    "M05": "每条遗漏都带完整归因四元组 {query_id, field, source, window}",
    "M06": "每条遗漏的证据都带 {field, offending_value, limit}",
    "M07": "遗漏按类汇总且类别有标签",
    "M08": "补检迭代带 net_new_hits / net_new_matches / marginal_yield",
    "M09": "补检的遗漏下降等于实际新增命中（可核实）",
    "M10": "零新增命中的补检被标为 no_new_hits（补检空转）",
    "M11": "给出补检停止规则与依据",
    "M12": "残余遗漏有规模与原因说明",
    "M13": "闭环复核记录抽检数与一致性",
    "M14": "搜索日志完整性检查被记录（integrity_issues）",
    "M15": "未执行的查询没有被当作结果",
    "M16": "空结果/权限/接口异常写进 run_status",
    "M17": "命中利用率与参考集外命中被单列",
    "M18": "给出补检前后的覆盖率对照",
    "M19": "给出可执行的定向补检建议",
    "M20": "每条查询记录都有 provenance（source/syntax/fields/window/executed）",
    "M21": "给出逐来源覆盖矩阵",
    "M22": "给出窗口连续性与缺口",
    "M23": "交付契约字段齐全（case_id/status/uncertainties/changes）",
    "M24": "候选/命中带来源定位（identifiers 或 locator）",
}

MAPPING = {
    "effectiveness": {"weight": 40, "subitems": {
        "task_completion": {"weight": 15, "metrics": ["M04", "M08", "M11", "M12"]},
        "correctness": {"weight": 15, "metrics": ["M01", "M02", "M03", "M09", "M15"]},
        "completeness": {"weight": 5, "metrics": ["M07", "M18", "M22"]},
        "verifiability": {"weight": 5, "metrics": ["M06", "M20", "M21"]},
    }},
    "usage_gain": {"weight": 25, "subitems": {
        "quality_gain": {"weight": 15, "metrics": ["M05", "M10", "M13", "M17"]},
        "efficiency_gain": {"weight": 5, "metrics": ["M03", "M19"]},
        "gain_verifiability": {"weight": 5, "metrics": ["M09", "M23"]},
    }},
    "innovation": {"weight": 15, "subitems": {
        "new_capability": {"weight": 5, "metrics": ["M01", "M14"]},
        "method_improvement": {"weight": 5, "metrics": ["M05", "M11"]},
        "innovation_evidence": {"weight": 5, "metrics": ["M16", "M24"]},
    }},
    "reliability": {"weight": 10, "subitems": {
        "usability": {"weight": 3, "metrics": ["M19", "M23"]},
        "stability": {"weight": 4, "metrics": ["M09", "M12"]},
        "exception_handling": {"weight": 3, "metrics": ["M14", "M16"]},
    }},
    "ecosystem": {"weight": 10, "subitems": {
        "documentation": {"weight": 3, "metrics": ["M23"]},
        "reusability": {"weight": 4, "metrics": ["M20", "M21", "M22"]},
        "sharing": {"weight": 3, "metrics": ["M07", "M24"]},
    }},
}


def load(path):
    try:
        payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:                                    # noqa: BLE001
        return {}
    return payload if isinstance(payload, dict) else {}


def rows_of(payload, key):
    result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
    if isinstance(result.get(key), list):
        return result[key]
    if isinstance(result.get(key), dict):
        return [result[key]]
    if key in payload and isinstance(payload[key], list):
        return payload[key]
    if key in payload and isinstance(payload[key], dict):
        return [payload[key]]
    return []


def deep(payload, *path, default=None):
    node = payload
    for part in path:
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return default
    return node


def evaluate(payload) -> dict:
    cov = deep(payload, "result", "coverage_report", default={}) or {}
    om = deep(payload, "result", "omission_analysis", default={}) or {}
    sup = deep(payload, "result", "supplementary_search", default={}) or {}
    run = deep(payload, "result", "run_status", default={}) or {}
    ref = deep(payload, "result", "search_results", "reference_set", default={}) or {}
    freeze = ref.get("freeze") if isinstance(ref.get("freeze"), dict) else {}
    candidates = deep(payload, "result", "search_results", "candidates", default=[]) or []
    hits = deep(payload, "result", "search_results", "hits_ranked", default=[]) or []
    query_records = deep(payload, "result", "evidence_records", "query_records", default=[]) or []
    closed = deep(payload, "result", "evidence_records", "closed_loop", default={}) or {}
    omission_rows = om.get("rows", []) if isinstance(om, dict) else []
    iterations = sup.get("iterations", []) if isinstance(sup, dict) else []
    omitted = cov.get("omitted")
    floor = payload.get("_test_expectations") if isinstance(payload.get("_test_expectations"), dict) else {}

    def all_omissions_attributed():
        return bool(omission_rows) and all(
            isinstance(r.get("attribution"), dict)
            and all(str(r["attribution"].get(key, "")).strip() not in ("", "unknown", "none")
                    for key in ("query_id", "field", "source", "window"))
            for r in omission_rows)

    def all_omissions_evidenced():
        return bool(omission_rows) and all(
            isinstance(r.get("evidence"), dict)
            and all(str(r["evidence"].get(key, "")).strip() for key in ("field", "offending_value", "limit"))
            for r in omission_rows)

    executed_iterations = [it for it in iterations if it.get("executed") is not False
                           and it.get("verified_reduction") is not None]
    metrics = {
        "M01": cov.get("denominator_source") == "frozen_reference_set",
        "M02": bool(freeze) and all(k in freeze for k in ("eligible", "duplicates_collapsed", "merge_rule"))
               and bool(ref.get("refset_version")),
        "M03": bool(candidates) and all(c.get("hit_status") and c.get("match_level") is not None
                                        for c in candidates),
        "M04": omitted is not None and len(omission_rows) == int(omitted or 0),
        "M05": all_omissions_attributed(),
        "M06": all_omissions_evidenced(),
        "M07": bool(om.get("by_class")) and all(
            isinstance(om["by_class"].get(r.get("class")), dict)
            and om["by_class"][r["class"]].get("label_zh") for r in omission_rows),
        "M08": bool(iterations) and all(all(k in it for k in ("net_new_hits", "net_new_matches",
                                                             "marginal_yield")) for it in iterations),
        "M09": bool(executed_iterations) and all(it.get("verified_reduction") is True
                                                and it.get("omission_delta") == it.get("net_new_matches")
                                                for it in executed_iterations),
        "M10": all(not (it.get("net_new_hits") == 0 and it.get("status") != "no_new_hits")
                   for it in iterations),
        "M11": bool(sup.get("stopping_rule")) and bool(sup.get("stopping_basis")),
        "M12": ("residual_omissions" in payload or "residual_omissions" in sup)
               and bool(deep(payload, "result", "evidence_records", "closed_loop", "residual_scale",
                             default={})),
        "M13": bool(closed) and "agreement_rate" in closed and "sampled_rows" in closed,
        "M14": "integrity_issues" in payload or "integrity_issues" in run,
        "M15": all(q.get("hit_count", 0) == 0 and not q.get("hits_pointer")
                   for q in query_records if q.get("executed") is False),
        "M16": bool(run.get("flags")) and any(flag in run["flags"] for flag in
                                             ("empty_results", "permission_denied", "interface_error",
                                              "material_missing", "unexecuted_queries")),
        "M17": "hits_outside_reference_set" in cov or "hits_outside_reference_set" in
               deep(payload, "result", "search_results", default={}),
        "M18": "before_supplementary" in cov or not iterations,
        "M19": bool(sup.get("recommend_search_more")) or bool(sup.get("stopping_rule")),
        "M20": bool(query_records) and all(
            all(key in q for key in ("source", "syntax", "fields", "date_window", "executed"))
            for q in query_records),
        "M21": bool(cov.get("per_source_matrix")),
        "M22": bool(cov.get("window_continuity")),
        "M23": all(key in payload for key in ("case_id", "status", "uncertainties", "changes")),
        "M24": bool(candidates or hits) and all(
            (c.get("locator") or c.get("identifiers")) for c in (candidates or hits)),
    }
    return metrics


def score(metrics: dict) -> dict:
    dimensions, total = {}, 0.0
    for name, spec in MAPPING.items():
        subitems = {}
        for sub_name, sub in spec["subitems"].items():
            ids = sub["metrics"]
            satisfied = [mid for mid in ids if metrics.get(mid)]
            sub_score = round(len(satisfied) / len(ids), 4)
            subitems[sub_name] = {"weight": sub["weight"], "metrics": ids,
                                  "satisfied": satisfied, "sub_score": sub_score,
                                  "points": round(sub["weight"] * sub_score, 4)}
        dim_score = round(sum(sub["points"] for sub in subitems.values()), 4)
        dimensions[name] = {"weight": spec["weight"], "score": dim_score,
                            "max": spec["weight"], "subitems": subitems}
        total += dim_score
    return {"dimensions": dimensions, "total": round(total, 4), "max": 100.0,
            "weight_source": "statement: 40/25/15/10/10 with 15/15/5/5, 15/5/5, 5/5/5, 3/4/3, 3/4/3",
            "metric_source": "24 machine-checkable predicates over the two stored outputs"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Score two stored arms (advisory, exit 0).")
    parser.add_argument("--case", required=True)
    parser.add_argument("--skill-result", required=True)
    parser.add_argument("--baseline-result", required=True)
    parser.add_argument("--out")
    parser.add_argument("--markdown")
    parser.add_argument("--json-only", action="store_true")
    args = parser.parse_args(argv)
    baseline = load(args.baseline_result)
    skill = load(args.skill_result)
    case = load(args.case)
    metrics = {"baseline": evaluate(baseline), "skill": evaluate(skill)}
    scores = {arm: score(metrics[arm]) for arm in metrics}
    payload = {
        "schema": SCHEMA,
        "case_id": case.get("case_id") or pathlib.Path(args.case).stem,
        "illustrative_notice": ("示例对照：两臂输出都由作者生成并stored；skill 臂是真实运行，"
                                "baseline 臂是按题面四种失效方式模拟的对照。不是平台评分。"),
        "metrics": metrics,
        "metric_labels": METRICS,
        "scores": scores,
        "delta": {dim: round(scores["skill"]["dimensions"][dim]["score"]
                             - scores["baseline"]["dimensions"][dim]["score"], 4)
                  for dim in scores["skill"]["dimensions"]},
        "inputs": {"case": args.case, "baseline_result": args.baseline_result,
                   "skill_result": args.skill_result},
    }
    payload["delta"]["total"] = round(scores["skill"]["total"] - scores["baseline"]["total"], 4)
    if args.out:
        target = pathlib.Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.markdown:
        lines = [f"# A/B（同输入两臂对照）— {payload['case_id']}", "",
                 payload["illustrative_notice"], "",
                 "| 维度 | 权重 | baseline | skill | Δ |", "|---|---|---|---|---|"]
        for dim, row in scores["skill"]["dimensions"].items():
            lines.append(f"| {dim} | {row['weight']} | {scores['baseline']['dimensions'][dim]['score']} "
                         f"| {row['score']} | {payload['delta'][dim]} |")
        lines += ["", f"**总分**: baseline {scores['baseline']['total']} / skill "
                  f"{scores['skill']['total']}（Δ {payload['delta']['total']}）", "",
                  "| 指标 | 说明 | baseline | skill |", "|---|---|---|---|"]
        for mid, label in METRICS.items():
            lines.append(f"| {mid} | {label} | {'✓' if metrics['baseline'][mid] else '✗'} "
                         f"| {'✓' if metrics['skill'][mid] else '✗'} |")
        pathlib.Path(args.markdown).write_text("\n".join(lines) + "\n", encoding="utf-8")
    if not args.json_only:
        print(f"{payload['case_id']}: baseline {scores['baseline']['total']} → "
              f"skill {scores['skill']['total']} (Δ {payload['delta']['total']})")
        for dim, row in scores["skill"]["dimensions"].items():
            print(f"  {dim}: {scores['baseline']['dimensions'][dim]['score']} → {row['score']} / {row['weight']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
