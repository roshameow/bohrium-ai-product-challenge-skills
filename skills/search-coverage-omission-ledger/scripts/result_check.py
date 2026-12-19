#!/usr/bin/env python3
"""Read-back of a delivered result against the published rules C01–C16 (advisory).

    python3 /skills/weekly-skill/scripts/result_check.py \
        --result /app/output/result.json --ledger /app/work/coverage-ledger.json \
        --case /input/case.json --report /app/work/readback.json

`verdict` is only `clean` or `review`; **`review` is a prompt for a human to
re-check, never a refusal**.  Numbers are recomputed from the ledger, so a
disagreement is reported as a counting rule violation rather than trusted.
The script always exits 0.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

SCHEMA = "search-coverage-result-check/v1"
ROUNDING_DIGITS = 4

RULES = {
    "denominator_from_hits": "C01 分母取自本次命中集合而非冻结参考集",
    "merge_rule_absent": "C02 没有公开归并规则或 eligible 计数",
    "conflict_silently_merged": "C02 冲突记录被静默合并（两条 ref_id 不同时存在）",
    "omission_attribution_incomplete": "C03 遗漏行缺少归因四元组",
    "omission_evidence_thin": "C04 遗漏行缺少具体证据 {field, offending_value, limit}",
    "omitted_not_in_ledger": "C05 未命中记录离开清单（台账行数 ≠ omitted 数）",
    "eligible_partition_broken": "C05 eligible ≠ matched + pending + omitted",
    "unverified_reduction": "C06 补检声称的遗漏下降与实际新增命中不一致",
    "null_yield_not_flagged": "C07 零新增命中的补检未标为 no_new_hits",
    "unexecuted_as_result": "C08 未执行的查询被当作结果",
    "pending_in_numerator": "C09 弱匹配（M3）被计入覆盖率分子",
    "rounding_mismatch": "C12 覆盖率/遗漏率未按公开位数四舍五入",
    "abstention_invisible": "C13 存在的弃权项（未分类/待复核）没有出现在结果里",
    "anomaly_not_in_status": "C14 空结果/权限/接口异常未写进 run_status",
    "result_disagrees_with_ledger": "结果里的覆盖率与账本复算不一致",
    "policy_hash_absent": "C11 账本没有记录政策文件的 SHA-256",
    "contract_fields_missing": "输出契约必需字段缺失",
    "reference_set_absent": "C01/C02 没有冻结参考集（没有版本/归并规则/eligible）",
    "per_record_status_absent": "C05 候选没有逐条命中状态（hit_status/match_level）",
    "supplementary_yield_absent": "C06 补检没有新增命中/新增命中参考集/边际收益字段",
    "stopping_rule_absent": "C07 没有补检停止规则或残余遗漏说明",
    "integrity_check_absent": "C14 没有搜索日志完整性检查记录",
}


def deep_result(payload, key):
    result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
    node = result.get(key) if isinstance(result.get(key), dict) else {}
    return node


def load(path):
    payload = _load(path)
    return payload if isinstance(payload, dict) else {}


def _load(path):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:                                    # noqa: BLE001
        return {}


def evidence_records(payload, ledger):
    if isinstance(ledger.get("omission_ledger"), dict):
        rows = ledger["omission_ledger"].get("rows", [])
        if rows:
            return rows, "ledger"
    result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
    om = result.get("omission_analysis") if isinstance(result.get("omission_analysis"), dict) else {}
    return om.get("rows", []) or [], "result"


def recompute(ledger: dict) -> dict:
    refset = ledger.get("reference_set") if isinstance(ledger.get("reference_set"), dict) else {}
    adj = ledger.get("adjudication") if isinstance(ledger.get("adjudication"), list) else []
    eligible = [r for r in refset.get("records", []) if r.get("eligible")]
    matched = [r for r in adj if r.get("status") == "matched"]
    pending = [r for r in adj if r.get("status") == "pending_recheck"]
    omitted = [r for r in adj if r.get("status") == "omitted"]
    den = len(eligible)
    return {
        "denominator": den, "matched": len(matched), "pending": len(pending), "omitted": len(omitted),
        "coverage": round(len(matched) / den, ROUNDING_DIGITS) if den else 0.0,
        "omission_rate": round(len(omitted) / den, ROUNDING_DIGITS) if den else 0.0,
        "hits_total": len(ledger.get("hits_index", {}) or {}),
    }


def check(result: dict, ledger: dict, case: dict) -> dict:
    counts: dict = {}
    details: list = []

    def flag(rule: str, detail: str) -> None:
        counts[rule] = counts.get(rule, 0) + 1
        details.append({"rule": rule, "message": RULES.get(rule, rule), "detail": detail})

    cov = ((result.get("result") or {}).get("coverage_report") or {}) if isinstance(result, dict) else {}
    recalc = recompute(ledger) if ledger else {}
    freeze = ((ledger.get("reference_set") or {}).get("freeze") or {})

    # C01
    source = str(cov.get("denominator_source") or "")
    if source and source != "frozen_reference_set":
        flag("denominator_from_hits", f"denominator_source={source}")
    if not source and not freeze:
        flag("denominator_from_hits", "没有声明分母来源")
    if ledger and cov.get("denominator") is not None and recalc and \
            int(cov.get("denominator") or 0) == recalc["hits_total"] and recalc["hits_total"] != recalc["denominator"]:
        flag("denominator_from_hits", f"分母 == 命中总数 ({recalc['hits_total']})")
    # C02
    if ledger and not freeze.get("merge_rule"):
        flag("merge_rule_absent", "freeze.merge_rule 为空")
    if ledger and freeze.get("eligible") is not None and \
            int(freeze.get("eligible", 0)) != recalc.get("denominator"):
        flag("eligible_partition_broken", f"freeze.eligible={freeze.get('eligible')} vs {recalc.get('denominator')}")
    for cluster in (ledger.get("reference_set") or {}).get("conflict_clusters", []) or []:
        recs = {r.get("ref_id") for r in (ledger.get("reference_set") or {}).get("records", [])}
        if not set(cluster.get("ref_ids", [])) <= recs:
            flag("conflict_silently_merged", f"簇 {cluster.get('cluster_id')} 成员不在记录清单里")
    # C05 partition
    if recalc:
        if recalc["matched"] + recalc["pending"] + recalc["omitted"] != recalc["denominator"]:
            flag("eligible_partition_broken",
                 f"{recalc['matched']}+{recalc['pending']}+{recalc['omitted']} != {recalc['denominator']}")
    # C03/C04 omission rows
    rows, origin = evidence_records(result, ledger)
    required = ("query_id", "field", "source", "window")
    for row in rows:
        attribution = row.get("attribution") or {}
        missing = [key for key in required if str(attribution.get(key, "")).strip() in ("", "unknown")]
        if missing:
            flag("omission_attribution_incomplete", f"{row.get('ref_id')}: 缺 {missing}")
        ev = row.get("evidence") or {}
        if not all(str(ev.get(key, "")).strip() for key in ("field", "offending_value", "limit")):
            flag("omission_evidence_thin", f"{row.get('ref_id')}: evidence={ev}")
    if recalc and origin == "ledger" and len(rows) != recalc["omitted"]:
        flag("omitted_not_in_ledger", f"台账 {len(rows)} 行 vs omitted {recalc['omitted']}")
    # C06/C07/C08 supplementary
    sup = ledger.get("supplementary") if isinstance(ledger.get("supplementary"), dict) else {}
    for it in sup.get("iterations", []) or []:
        if it.get("verified_reduction") is False:
            flag("unverified_reduction",
                 f"{it.get('query_id')}: delta={it.get('omission_delta')} vs 新增命中 {it.get('net_new_matches')}")
        if it.get("claim_verified") is False:
            flag("unverified_reduction", f"{it.get('query_id')}: 声明的下降 {it.get('declared_claimed_reduction')} 未核实")
        if it.get("net_new_hits") == 0 and it.get("status") not in ("no_new_hits", "blocked", "not_executed"):
            flag("null_yield_not_flagged", f"{it.get('query_id')}: status={it.get('status')}")
    for query in ledger.get("queries", []) or []:
        if query.get("executed") is False and (query.get("hits") or query.get("hits_pointer")):
            flag("unexecuted_as_result", f"{query.get('query_id')} 有命中/命中指针")
    # C09/C12 recomputation agreement
    if recalc and cov:
        if int(cov.get("matched") or 0) != recalc["matched"] or \
                int(cov.get("omitted") or 0) != recalc["omitted"]:
            flag("result_disagrees_with_ledger",
                 f"result matched/omitted={cov.get('matched')}/{cov.get('omitted')} vs "
                 f"台账 {recalc['matched']}/{recalc['omitted']}")
        expected = recalc["coverage"]
        upper = (round((recalc["matched"] + recalc["pending"]) / recalc["denominator"], ROUNDING_DIGITS)
                 if recalc["denominator"] else 0.0)
        got = round(float(cov.get("coverage") or 0), ROUNDING_DIGITS)
        if got not in (expected, upper):
            flag("rounding_mismatch", f"coverage={got} 应为 {expected}（或上界 {upper}）")
        got_rate = round(float(cov.get("omission_rate") or 0), ROUNDING_DIGITS)
        if abs(got_rate - recalc["omission_rate"]) > 0.0001:
            flag("rounding_mismatch", f"omission_rate={got_rate} 应为 {recalc['omission_rate']}")
    # C11
    if ledger and not ledger.get("policy_sha256"):
        flag("policy_hash_absent", "ledger.policy_sha256 为空")
    # C13 abstention visible
    if ledger:
        om = ledger.get("omission_ledger") or {}
        pending = om.get("pending_adjudication_rows", []) or []
        unclassified = (om.get("by_class", {}).get("unclassified_residual", {}) or {}).get("ref_ids", [])
        packet = json.dumps(result.get("uncertainties", []), ensure_ascii=False) + \
            json.dumps(result.get("manual_review", []), ensure_ascii=False) + \
            json.dumps((result.get("result") or {}).get("run_status", {}), ensure_ascii=False)
        for ref_id in list(pending) + list(unclassified):
            if ref_id not in packet:
                flag("abstention_invisible", f"{ref_id} 的弃权没有出现在 uncertainties/manual_review/run_status")
    # C14
    if ledger:
        run = (ledger.get("run_status") or {})
        flags = set(run.get("flags", []) or [])
        if run.get("empty_result_queries") and "empty_results" not in flags:
            flag("anomaly_not_in_status", "有空结果查询但没有 empty_results 标记")
        if any(q.get("permission_denied") for q in ledger.get("queries", []) or []) and \
                "permission_denied" not in flags:
            flag("anomaly_not_in_status", "有权限被拒但没有 permission_denied 标记")
    # absence checks: an incomplete delivery must be visible, not silently pass
    search = deep_result(result, "search_results")
    refset = search.get("reference_set") if isinstance(search.get("reference_set"), dict) else {}
    freeze = refset.get("freeze") if isinstance(refset.get("freeze"), dict) else {}
    if not refset or not freeze.get("eligible"):
        flag("reference_set_absent", "结果里没有冻结参考集（denominator 无法核对）")
    candidates = search.get("candidates") if isinstance(search.get("candidates"), list) else []
    if candidates and not all(c.get("hit_status") for c in candidates if isinstance(c, dict)):
        flag("per_record_status_absent", f"{len(candidates)} 条候选缺少 hit_status")
    if not candidates and (case.get("reference_sources") or ledger.get("reference_set", {}).get("records")):
        flag("per_record_status_absent", "有参考集来源但结果里没有候选清单")
    iterations = (ledger.get("supplementary") or {}).get("iterations", []) if ledger else \
        ((result.get("result") or {}).get("supplementary_search") or {}).get("iterations", []) or []
    if iterations and not all(all(k in it for k in ("net_new_hits", "net_new_matches", "marginal_yield"))
                             for it in iterations):
        flag("supplementary_yield_absent", "补检迭代缺少新增命中/边际收益字段")
    stopping = ((result.get("result") or {}).get("supplementary_search") or {}).get("stopping_rule")
    if iterations and not (stopping or (ledger.get("supplementary") or {}).get("stopping_rule")):
        flag("stopping_rule_absent", "有补检但没有停止规则")
    if ledger and "integrity_issues" not in ledger and "integrity_issues" not in result:
        flag("integrity_check_absent", "既没有 ledger.integrity_issues 也没有 result.integrity_issues")
    # contract
    contract = (case.get("output_contract") or {}) if isinstance(case, dict) else {}
    required = [str(x) for x in (contract.get("required") or [])]
    missing = [name for name in required if name not in result]
    if missing:
        flag("contract_fields_missing", f"缺 {missing}")

    verdict = "clean" if not details else "review"
    return {
        "schema": SCHEMA,
        "case_id": (result.get("case_id") or ledger.get("case_id") or ""),
        "verdict": verdict,
        "verdict_zh": "clean=按公开规则未发现不一致；review=需要人工复核（不是拒答）",
        "counts": counts,
        "total_violations": len(details),
        "recomputed": recalc,
        "evidence_origin": origin,
        "details": details[:40],
        "rules_published": sorted(RULES),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Read back a result (advisory, exit 0).")
    parser.add_argument("--result", required=True)
    parser.add_argument("--ledger")
    parser.add_argument("--case")
    parser.add_argument("--report")
    parser.add_argument("--json-only", action="store_true")
    args = parser.parse_args(argv)
    result = load(args.result)
    ledger = load(args.ledger) if args.ledger else {}
    case = load(args.case) if args.case else {}
    payload = check(result, ledger, case)
    if args.report:
        target = pathlib.Path(args.report)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not args.json_only:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
