#!/usr/bin/env python3
"""Orchestrator: discovery -> cleaning -> stats -> figures -> report -> result."""
from __future__ import annotations

import json
import math
import os
import platform
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, OrderedDict
from pathlib import Path

from sda_utils import (
    SKILL_NAME, SKILL_VERSION, deterministic_timestamp, wall_clock_timestamp,
    fmt_num, fmt_p, rnd, rnd_tree, safe_filename, sanitize_json, sha256_file,
    sha256_text, write_json,
)
import sda_io as sio
import sda_pipeline as pipe
import sda_analysis as ana
import sda_svg as svg


def _csv_value(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return repr(v)
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False, default=str)
    return str(v)


def write_cleaned_csv(path: Path, columns, rows):
    import csv
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(columns)
        for r in rows:
            w.writerow([_csv_value(r.get(c)) for c in columns])
    return path


def _contract_field_names(contract):
    if contract is None:
        return []
    if isinstance(contract, list):
        return [str(x) for x in contract if isinstance(x, (str, int))]
    if isinstance(contract, dict):
        for key in ("fields", "required", "required_fields", "properties"):
            val = contract.get(key)
            if isinstance(val, list):
                return [str(x) if isinstance(x, (str, int)) else str(x.get("name", x)) for x in val]
            if isinstance(val, dict):
                return [str(k) for k in val.keys()]
        # A dict mapping field names to descriptions/types
        names = []
        for k, v in contract.items():
            if isinstance(v, (str, dict)) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", str(k)):
                names.append(str(k))
        return names
    return []


def apply_output_contract(result, contract, anomalies):
    if contract is None:
        return
    result["output_contract"] = contract
    fields = _contract_field_names(contract)
    alias_map = {
        "case_id": "case_id", "status": "status", "input_id": "input_id",
        "input_identifier": "input_id",
        "analysis_result": "main_results", "analysis_results": "main_results",
        "results": "main_results", "main_results": "main_results",
        "quality_evidence": "evidence", "reproducibility": "evidence",
        "evidence": "evidence", "provenance": "evidence",
        "rules": "rules", "cleaning_rules": "rules",
        "figures": "figures", "charts": "figures",
        "anomalies": "anomalies", "exceptions": "anomalies", "exception_notes": "anomalies",
        "anomaly_notes": "anomalies", "uncertainty_notes": "uncertainties",
        "uncertainties": "uncertainties", "uncertainty": "uncertainties",
        "limitations": "limitations", "sources": "sources",
        "reproducibility_evidence": "evidence", "reproduction_evidence": "evidence",
        "checks": "checks", "quality_checks": "checks",
        "outputs": "outputs", "artifacts": "artifacts",
    }
    contract_fields = {}
    for f in fields:
        if f in result:
            contract_fields[f] = result[f]
            continue
        mapped = alias_map.get(f.lower())
        if mapped and mapped in result:
            contract_fields[f] = result[mapped]
            result[f] = result[mapped]
        elif mapped == "sources":
            result["sources"] = result["evidence"].get("sources", [])
            contract_fields[f] = result["sources"]
            result[f] = result["sources"]
        elif mapped == "artifacts":
            result["artifacts"] = result["evidence"].get("artifacts", [])
            contract_fields[f] = result["artifacts"]
            result[f] = result["artifacts"]
        else:
            contract_fields[f] = None
            if f not in result:
                result[f] = None
            anomalies.append({
                "type": "contract_field_not_mapped", "severity": "warning",
                "message": f"Output contract field '{f}' was not recognised; set to null and disclosed rather than fabricated.",
            })
    result["contract_fields"] = contract_fields


def _generate_reproduce_script(out_dir: Path, skill_dir: Path, input_args, task_path,
                               config_path, dictionary_path, cli_overrides):
    """Write an editable rerun/check script next to the outputs."""
    payload = {
        "input_args": [str(Path(p).resolve()) for p in input_args],
        "task_path": str(Path(task_path).resolve()) if task_path else None,
        "config_path": str(Path(config_path).resolve()) if config_path else None,
        "dictionary_path": str(Path(dictionary_path).resolve()) if dictionary_path else None,
        "cli_overrides": cli_overrides,
        "skill_script": str((skill_dir / "scripts" / "run_analysis.py").resolve()),
    }
    code = '''#!/usr/bin/env python3
"""Editable reproduction script for this analysis run.

Usage:
  python3 reproduce.py --check     # independent recomputation from cleaned_data.csv
  python3 reproduce.py --rerun     # re-run the pipeline into ./reproduced and compare
"""
from __future__ import annotations
import argparse, csv, json, math, os, shutil, subprocess, sys
from pathlib import Path

SPEC = __SPEC__

def fmt(x, nd=6):
    if x is None:
        return "NA"
    return f"{x:.{nd}g}"

def check_from_cleaned():
    base = Path(__file__).resolve().parent
    result = json.loads((base / "result.json").read_text(encoding="utf-8"))
    cleaned = base / "cleaned_data.csv"
    if not cleaned.exists():
        print("FAIL: cleaned_data.csv missing")
        return 1
    with open(cleaned, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    main = result.get("main_results") or {}
    desc = (main.get("descriptive") or {})
    failures = []
    checked = 0
    for col, entry in desc.items():
        if entry.get("role") != "numeric":
            continue
        vals = []
        for r in rows:
            v = r.get(col)
            if v is None or v == "":
                continue
            try:
                f = float(v)
            except ValueError:
                continue
            if math.isfinite(f):
                vals.append(f)
        if not vals:
            continue
        mean_rec = entry.get("mean")
        if mean_rec is None:
            continue
        mean_calc = sum(vals) / len(vals)
        tol = max(1e-6, abs(mean_rec) * 1e-6)
        checked += 1
        if abs(mean_calc - mean_rec) > tol:
            failures.append(f"{col}: mean recorded={mean_rec} recomputed={mean_calc}")
        med_rec = entry.get("median")
        if med_rec is not None:
            s = sorted(vals)
            mid = len(s) // 2
            med = s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2
            if abs(med - med_rec) > max(1e-6, abs(med_rec) * 1e-6):
                failures.append(f"{col}: median recorded={med_rec} recomputed={med}")
    # Row count and missing counts
    n_recorded = ((result.get("main_results") or {}).get("shape") or {}).get("cleaned_rows")
    if n_recorded is not None and len(rows) != n_recorded:
        failures.append(f"cleaned row count recorded={n_recorded} file={len(rows)}")
    # Group counts if present
    group = (main.get("group_comparisons") or {}).get("group_column") if main.get("group_comparisons") else None
    if group and group in (rows[0].keys() if rows else []):
        counts = {}
        for r in rows:
            lab = r.get(group)
            if lab is None or lab == "":
                continue
            counts[lab] = counts.get(lab, 0) + 1
        recorded = {str(g["group"]): g["n"] for g in main["group_comparisons"].get("group_counts", [])}
        if counts != recorded:
            failures.append(f"group counts recorded={recorded} recomputed={counts}")
    print(f"checked {checked} numeric columns and {len(rows)} cleaned rows")
    if failures:
        for f in failures:
            print("FAIL:", f)
        return 1
    print("PASS: cleaned_data.csv reproduces recorded descriptive statistics")
    return 0

def _strip_volatile(obj):
    obj = json.loads(json.dumps(obj, ensure_ascii=False))
    for key in ("evidence", "created_at", "outputs", "checks", "reproduce"):
        obj.pop(key, None)
    (obj.get("main_results") or {}).pop("cleaned_rows_hash", None)
    return obj

def rerun():
    base = Path(__file__).resolve().parent
    script = Path(SPEC["skill_script"])
    candidates = [script, Path(os.environ.get("SDAL_SCRIPT", "")), Path("/skills/weekly-skill/scripts/run_analysis.py")]
    script = next((c for c in candidates if str(c) and c.exists()), None)
    if script is None:
        print("FAIL: cannot locate run_analysis.py; set SDAL_SCRIPT")
        return 1
    out = base / "reproduced"
    if out.exists():
        shutil.rmtree(out)
    cmd = [sys.executable, str(script), "--out", str(out), "--timestamp", "1970-01-01T00:00:00Z"]
    for p in SPEC["input_args"]:
        cmd += ["--input", p]
    if SPEC.get("task_path"):
        cmd += ["--task", SPEC["task_path"]]
    if SPEC.get("config_path"):
        cmd += ["--config", SPEC["config_path"]]
    if SPEC.get("dictionary_path"):
        cmd += ["--dictionary", SPEC["dictionary_path"]]
    for k, v in (SPEC.get("cli_overrides") or {}).items():
        if v is None or v is False:
            continue
        if v is True:
            cmd += ["--" + k]
        elif isinstance(v, list):
            for item in v:
                cmd += ["--" + k, str(item)]
        else:
            cmd += ["--" + k, str(v)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        print("FAIL: rerun exited", proc.returncode)
        print(proc.stdout[-2000:])
        print(proc.stderr[-2000:])
        return 1
    a = json.loads((base / "result.json").read_text(encoding="utf-8"))
    b = json.loads((out / "result.json").read_text(encoding="utf-8"))
    sa, sb = _strip_volatile(a), _strip_volatile(b)
    if sa == sb:
        print("PASS: rerun reproduces canonical result.json fields")
        return 0
    print("FAIL: canonical result differs")
    # Show first differing top-level keys only
    for k in sorted(set(sa) | set(sb)):
        if sa.get(k) != sb.get(k):
            print("  differs:", k)
    return 1

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--rerun", action="store_true")
    args = ap.parse_args()
    if args.rerun:
        sys.exit(rerun())
    sys.exit(check_from_cleaned())
'''.replace("__SPEC__", repr(payload))
    path = out_dir / "reproduce.py"
    path.write_text(code, encoding="utf-8")
    return path


def build_report(result, bundle):
    """Render Markdown report strictly from the result/bundle numbers."""
    m = result["main_results"]
    schema = bundle["schema"]
    clean = bundle["clean"]
    selected = bundle["selected"]
    stats = bundle["stats"]
    lines = []
    L = lines.append
    L(f"# 科研多步骤数据分析报告：{result.get('case_id') or m.get('dataset')}")
    L("")
    L(f"- 运行状态 / status: **{result['status']}**")
    L(f"- 输入标识 / input_id: `{result.get('input_id')}`")
    L(f"- 主数据集 / dataset: `{m['dataset']}`")
    L(f"- 生成时间（UTC，可用 SOURCE_DATE_EPOCH 固定）: `{result.get('created_at')}`")
    L(f"- Skill 版本: {SKILL_NAME} {SKILL_VERSION}")
    L("")
    L("## 1. 摘要（Summary）")
    L("")
    shape = m["shape"]
    L(f"原始表格 {shape['raw_rows']} 行 × {shape['raw_columns']} 列；清洗后 {shape['cleaned_rows']} 行，"
      f"其中数值/类别分析列完整记录 {shape['complete_case_analysis_rows']} 行。"
      f"发现并移除完全重复行 {clean['duplicates_removed']} 行，"
      f"被标记的异常值行 {clean['outlier_row_count']} 行（默认仅标记保留，另给出剔除后的敏感性统计）。")
    if m.get("group_comparisons") and m["group_comparisons"].get("by_numeric"):
        gc = m["group_comparisons"]
        L("")
        L(f"分组列为 `{gc['group_column']}`（来源：{selected.get('group_source')}，共 {gc['n_levels']} 个水平）。")
        # Summarize significant primary tests after cross-variable Holm
        sig = []
        for col, e in gc["by_numeric"].items():
            if e.get("status") == "ok" and e.get("p_holm_across_variables") is not None:
                if e["p_holm_across_variables"] < 0.05:
                    sig.append((col, e))
        if sig:
            L("经跨变量 Holm 校正后 p<0.05 的指标：" + "；".join(
                f"`{c}`（{e['method_selected']}, p={fmt_p(e['selected_p_value'])}, p_Holm={fmt_p(e['p_holm_across_variables'])}）"
                for c, e in sig[:8]) + "。")
        elif not any(e.get('p_holm_across_variables') is not None for e in gc['by_numeric'].values()):
            L('本次没有可计算的组间主检验；不能据此判断是否存在组间差异。')
        else:
            L("没有指标在跨变量 Holm 校正后达到 p<0.05；见下方完整检验表与置信区间，不作“无差异”的绝对结论。")
    if m.get("correlations") and m["correlations"].get("status") == "ok":
        cr = m["correlations"]
        top = (cr.get("pairs_ranked") or [])[:3]
        L("")
        if top:
            L("最强数值相关对（Pearson，Holm 校正后）：" + "；".join(
                f"`{p['x']}`–`{p['y']}` r={fmt_num(p['pearson_r'],3)}, p_Holm={fmt_p(p.get('pearson_p_holm'))}, n={p['n']}"
                for p in top) + "。")
    if m.get("regression"):
        reg = m["regression"]
        if reg.get("status") == "ok":
            L("")
            L(f"OLS 回归（因变量 `{reg['target']}`，{reg['n_predictors']} 个预测变量，n={reg['n']}）："
              f"R²={fmt_num(reg['r_squared'],4)}，adj-R²={fmt_num(reg['adjusted_r_squared'],4)}，"
              f"RMSE={fmt_num(reg['rmse'],4)}，模型 F p={fmt_p(reg['f_p_value'])}。")
            if reg.get("holdout"):
                h = reg["holdout"]
                L(f"确定性 80/20 留出示例（仅示意，非基准分数）：test R²={fmt_num(h.get('test_r2'),4)}，test RMSE={fmt_num(h.get('test_rmse'),4)}。")
        else:
            L("")
            L(f"回归未执行：{reg.get('reason')}")
    if m.get("classification"):
        cl = m["classification"]
        if cl.get("status") == "ok":
            L("")
            L(f"k-NN 分类基线（目标 `{cl['target']}`，k={cl['k']}，训练/测试={cl['n_train']}/{cl['n_test']}）："
              f"测试准确率={fmt_num(cl['accuracy'],4)}，macro-F1={fmt_num(cl['macro_f1'],4)}（单次切分示意）。")
    L("")
    L("### 关键数字回算校验")
    L("")
    for c in result.get("checks", []):
        L(f"- [{'PASS' if c.get('status') == 'pass' else 'CHECK'}] {c.get('name')}: {c.get('detail')}")
    L("")
    L("## 2. 输入、数据字典与字段对齐")
    L("")
    for s in result["evidence"].get("sources", []):
        L(f"- `{s.get('file_name') or s.get('path')}`：格式 {s.get('format')}，"
          f"{s.get('size_bytes')} bytes，status={s.get('status')}，sha256=`{s.get('sha256')}`")
    if result["evidence"].get("task"):
        t = result["evidence"]["task"]
        L(f"- 任务说明来源：`{t.get('file_name')}`（sha256=`{t.get('sha256')}`）；解析到的意图标记："
          + ", ".join(f"{k}={'yes' if v else 'no'}" for k, v in (selected.get('intent') or {}).items()))
    L("")
    L("| 列名 | 角色 | 推断来源 | 单位 | 缺失 | 唯一值 | 字典描述 |")
    L("|---|---|---|---|---|---|---|")
    for p in schema["columns"]:
        L(f"| `{p['name']}` | {p['role']} | {p['role_source']} | {p.get('unit') or ''} | "
          f"{p['n_missing']}/{p['n_total']} | {p['n_unique_non_missing']} | {p.get('description') or ''} |")
    L("")
    if schema.get("dictionary_mapping"):
        L("**字典字段映射检查**：")
        unmatched = [x for x in schema["dictionary_mapping"] if not x.get("matched")]
        if unmatched:
            L(f"- 有 {len(unmatched)} 条字典字段未在数据表头中匹配："
              + ", ".join(str(x.get('dictionary_key') or x.get('column')) for x in unmatched[:10]))
        else:
            L(f"- {len(schema['dictionary_mapping'])} 条字典映射全部匹配。")
    else:
        L("- 未提供外部数据字典；字段角色与单位由表头/取值自动推断并标注为 heuristic，"
          "建议传入 `--dictionary` 或 `case.json` 中的 `data_dictionary` 以固定口径。")
    if selected.get("mentioned_columns"):
        L("- 任务文本中直接提到的列：" + ", ".join(
            f"`{x['column']}`（{x['evidence']}）" for x in selected["mentioned_columns"]))
    L("")
    L("## 3. 清洗规则、行数变化与缺失/异常处理")
    L("")
    L("| 规则 | 说明 | 行数前 | 行数后 | 变化 |")
    L("|---|---|---|---|---|")
    for rule in clean["rules"]:
        L(f"| {rule['id']} | {rule['rule']} | {rule.get('rows_before')} | {rule.get('rows_after')} | "
          f"rows={rule.get('changed_rows', 0)}, cells={rule.get('changed_cells', 0)} |")
    L("")
    L("**缺失值统计（原始/清洗后）**：")
    L("")
    L("| 列 | 原始缺失 | 清洗后缺失 | 处理策略 |")
    L("|---|---|---|---|")
    for ms in clean["missing_summary"]:
        L(f"| `{ms['column']}` | {ms['n_missing_before']} | {ms['n_missing_after']} | {ms['policy']} |")
    L("")
    L(f"- 清洗策略：缺失值 `{clean['missing_policy']}`；异常值 `{clean['outlier_policy']}`；"
      f"重复行处理 {'移除精确重复并保留首行' if clean['duplicates_removed'] >= 0 else '关闭'}。")
    if clean.get("outlier_report"):
        L("")
        L("**异常值（IQR 1.5×IQR 与 MAD 修正 z>3.5 的并集）**：")
        L("")
        L("| 列 | 非缺失 n | 标记 n | 标记比例 | 下界 | 上界 | 剔除后均值（敏感性） |")
        L("|---|---|---|---|---|---|---|")
        for col, info in clean["outlier_report"].items():
            sens = info.get("sensitivity_describe_without_flagged") or {}
            L(f"| `{col}` | {info.get('n_non_missing')} | {info.get('n_flagged')} | "
              f"{fmt_num(info.get('flagged_rate'),4)} | {fmt_num(info.get('fence_low'),4)} | "
              f"{fmt_num(info.get('fence_high'),4)} | {fmt_num(sens.get('mean'),4)} |")
    L("")
    L("## 4. 描述统计")
    L("")
    numeric_cols = [c for c in schema["numeric_columns"] if c in stats["descriptive"]]
    if numeric_cols:
        L("| 列 | n | 缺失 | 均值 | 标准差 | 中位数 | Q1 | Q3 | 最小值 | 最大值 | 均值95%CI | 异常值(IQR) |")
        L("|---|---|---|---|---|---|---|---|---|---|---|---|")
        for c in numeric_cols:
            d = stats["descriptive"][c]
            ci = f"[{fmt_num(d.get('ci95_low'),4)}, {fmt_num(d.get('ci95_high'),4)}]"
            L(f"| `{c}` | {d.get('n')} | {d.get('n_missing')} | {fmt_num(d.get('mean'),4)} | "
              f"{fmt_num(d.get('sd'),4)} | {fmt_num(d.get('median'),4)} | {fmt_num(d.get('q1'),4)} | "
              f"{fmt_num(d.get('q3'),4)} | {fmt_num(d.get('min'),4)} | {fmt_num(d.get('max'),4)} | {ci} | "
              f"{d.get('outliers', {}).get('n_flagged')} |")
    else:
        L("数据中没有数值列，未计算数值描述统计。")
    L("")
    cat_cols = schema["categorical_columns"]
    if cat_cols:
        L("**类别分布**（最多列前 10 个水平）：")
        L("")
        for c in cat_cols:
            d = stats["descriptive"].get(c, {})
            freqs = d.get("frequencies") or []
            L(f"- `{c}`（{d.get('n_categories')} 类）：" + "，".join(
                f"{x['value']}={x['count']} ({fmt_num(x['proportion'] * 100, 1)}%)" for x in freqs[:10]))
        L("")
    L("## 5. 统计检验与假设校验")
    L("")
    gc = m.get("group_comparisons")
    if gc and not gc.get("by_numeric"):
        L(f"已识别分组列 `{gc['group_column']}`，但数据中没有可检验的数值列，因此未执行分组差异检验。")
        L("")
    if gc and gc.get("by_numeric"):
        L(f"分组列 `{gc['group_column']}`；{gc['inference_caveat']}")
        L("")
        L("| 指标 | 可用组(n) | 正态性(JB) | Levene p | 选择检验 | 统计量 | p | 跨变量 p_Holm | 效应量 |")
        L("|---|---|---|---|---|---|---|---|---|")
        for col, e in gc["by_numeric"].items():
            if e.get("status") != "ok":
                L(f"| `{col}` | {e.get('n_groups')} | - | - | skipped | - | - | - | {e.get('reason')} |")
                continue
            ac = e.get("assumption_checks", {})
            sel = e.get("method_selected")
            tests = e.get("tests") or {}
            if sel in tests:
                stat = tests[sel].get("statistic")
                if stat is None:
                    stat = tests[sel].get("u1")
            elif sel in {"welch_t", "student_t"}:
                stat = tests.get(sel, {}).get("statistic")
            elif sel == "mann_whitney_u":
                stat = tests.get("mann_whitney_u", {}).get("statistic")
            elif sel in {"one_way_anova", "welch_anova"}:
                stat = tests.get(sel, {}).get("statistic")
            elif sel == "kruskal_wallis":
                stat = tests.get("kruskal_wallis", {}).get("statistic")
            else:
                stat = None
            es = e.get("effect_sizes") or {}
            effect_txt = "；".join(f"{k}={fmt_num(v,3)}" for k, v in es.items()
                                  if isinstance(v, (int, float)) and k in {
                                      "cohens_d", "hedges_g", "eta_squared", "omega_squared", "epsilon_squared"}) or "NA"
            if sel=='mann_whitney_u':
                effect_txt='rank_biserial='+fmt_num(es.get('rank_biserial'),3)
            L(f"| `{col}` | {e.get('n_groups')} ({e.get('n_rows_used')}) | "
              f"{'未拒绝' if ac.get('normal_flag') else ('reject' if ac.get('normal_flag') is False else 'NA')} | "
              f"{fmt_p(ac.get('levene_p'))} | {sel} | {fmt_num(stat,4)} | "
              f"{fmt_p(e.get('selected_p_value'))} | {fmt_p(e.get('p_holm_across_variables'))} | {effect_txt} |")
        L("")
        rank_items=[(col,e) for col,e in gc['by_numeric'].items() if e.get('status')=='ok' and e.get('method_selected')=='mann_whitney_u']
        if rank_items:
            L('**两组秩比较**：效应量为第一组数值大于第二组的样本对比例减去小于第二组的比例。同值对相抵；正值表示第一组更常取较大值。不能直接解释为均值差或因果效应。')
            L('')
            for col,e in rank_items:
                names=e['group_order'];stats=e['group_summary']
                detail='；'.join(f"{str(name).replace('|','｜')}：n={stats[name]['n']}，中位数={fmt_num(stats[name]['median'],4)}" for name in names)
                mw=e['tests']['mann_whitney_u']
                L(f"- `{col}`：{detail}。U₁={fmt_num(mw['u1'],3)}，U₂={fmt_num(mw['u2'],3)}；表内统计量取两者较小值。{mw['method']}。")
            L('')
        L('正态性筛查未拒绝不代表已证明正态，尤其是小样本；检验选择与多重比较结果属于探索性分析。')
        L('')
        # Pairwise for >2 groups (top variable only to keep report readable)
        for col, e in list(gc["by_numeric"].items())[:1]:
            if e.get("pairwise"):
                L(f"**`{col}` 两两比较（组内 Holm 校正，最多显示 12 对）**：")
                L("")
                L("| 组 A | 组 B | 均值差 | 方法 | p | p_Holm(组内) | Hedges g |")
                L("|---|---|---|---|---|---|---|")
                for p in e["pairwise"][:12]:
                    L(f"| {p['group_a']} | {p['group_b']} | {fmt_num(p['mean_diff_a_minus_b'],4)} | "
                      f"{p['method_selected']} | {fmt_p(p['selected_p_value'])} | "
                      f"{fmt_p(p.get('selected_p_holm_within_family'))} | "
                      f"{fmt_num((p.get('effect_sizes') or {}).get('hedges_g'),3)} |")
                L("")
    elif not gc:
        L("未识别到可用分组列，未执行分组差异检验（不静默猜测分组）。")
        L("")
    if m.get("categorical_associations") and any(
            t.get("p_value") is not None or t.get("reason") or t.get("status")
            for t in m["categorical_associations"].get("tests", [])):
        L("**类别变量列联表检验**：")
        L("")
        for t in m["categorical_associations"]["tests"]:
            if t.get("p_value") is not None:
                L(f"- `{t['var_a']}` × `{t['var_b']}`：χ²={fmt_num(t.get('statistic'),3)}, df={t.get('df')}, "
                  f"p={fmt_p(t.get('p_value'))}, p_Holm={fmt_p(t.get('p_value_holm'))}, Cramér V={fmt_num(t.get('cramers_v'),3)}, n={t.get('n')}"
                  + (f"；{t.get('warning')}" if t.get("warning") else ""))
            else:
                L(f"- `{t.get('var_a')}` × `{t.get('var_b')}`：{t.get('reason') or t.get('status')}")
        L("")
    cr = m.get("correlations")
    if cr and cr.get("status") == "ok":
        L("## 6. 相关分析（探索性，非因果）")
        L("")
        L(cr["caveat"])
        L("")
        L("| 变量 A | 变量 B | n | Pearson r | p | p_Holm | Spearman rho | Spearman p |")
        L("|---|---|---|---|---|---|---|---|")
        for p in cr["pairs_ranked"][:15]:
            L(f"| `{p['x']}` | `{p['y']}` | {p['n']} | {fmt_num(p['pearson_r'],3)} | "
              f"{fmt_p(p['pearson_p'])} | {fmt_p(p.get('pearson_p_holm'))} | "
              f"{fmt_num(p.get('spearman_rho'),3)} | {fmt_p(p.get('spearman_p'))} |")
        L("")
    reg = m.get("regression")
    if reg:
        L("## 7. 回归分析")
        L("")
        if reg.get("status") == "ok":
            L(f"- 方法：{reg['method']}；因变量 `{reg['target']}`；n={reg['n']}（总行 {reg.get('n_total_rows')}，缺失排除 {reg.get('n_excluded_missing')}）。")
            L(f"- R²={fmt_num(reg['r_squared'],4)}，调整 R²={fmt_num(reg['adjusted_r_squared'],4)}，"
              f"RMSE={fmt_num(reg['rmse'],4)}，MAE={fmt_num(reg['mae'],4)}，F={fmt_num(reg['f_statistic'],4)}，F p={fmt_p(reg['f_p_value'])}。")
            if reg.get("excluded_constant_predictors"):
                L(f"- 因常量被排除的预测变量：{reg['excluded_constant_predictors']}")
            L("")
            L("| 项 | 系数 | 标准误 | t | p | 95%CI | 标准化系数 | VIF |")
            L("|---|---|---|---|---|---|---|---|")
            ic = reg["intercept"]
            L(f"| (intercept) | {fmt_num(ic['coefficient'],4)} | {fmt_num(ic['std_error'],4)} | "
              f"{fmt_num(ic['t_statistic'],3)} | {fmt_p(ic['p_value'])} | - | - | - |")
            for c in reg["coefficients"]:
                L(f"| `{c['predictor']}` | {fmt_num(c['coefficient'],4)} | {fmt_num(c['std_error'],4)} | "
                  f"{fmt_num(c['t_statistic'],3)} | {fmt_p(c['p_value'])} | "
                  f"[{fmt_num(c['ci95_low'],4)}, {fmt_num(c['ci95_high'],4)}] | "
                  f"{fmt_num(c['standardized_coefficient'],3)} | {fmt_num(c.get('vif'),3)} |")
            rd = reg.get("residual_diagnostics") or {}
            L("")
            L(f"- 残差诊断：偏度={fmt_num(rd.get('skewness'),3)}，峰度={fmt_num(rd.get('kurtosis_excess'),3)}，"
              f"Jarque-Bera p={fmt_p((rd.get('jarque_bera') or {}).get('p_value'))}，IQR 残差离群={rd.get('iqr_outliers')}。")
            if reg.get("holdout"):
                h = reg["holdout"]
                L(f"- 留出评估（{h['split']}，n_train={h['n_train']}，n_test={h['n_test']}）："
                  f"test R²={fmt_num(h['test_r2'],4)}，RMSE={fmt_num(h['test_rmse'],4)}，MAE={fmt_num(h['test_mae'],4)}。"
                  f" {h.get('caveat')}")
            L("- 回归为线性关联模型；系数不能解释为因果效应，共线性/异常点/遗漏变量均可能改变估计。")
        else:
            L(f"- 回归未执行：{reg.get('reason')}（原因与数据缺口已保留，未编造结果）。")
        L("")
    cl = m.get("classification")
    if cl:
        L("## 8. 分类基线")
        L("")
        if cl.get("status") == "ok":
            L(f"- 方法：{cl['method']}；目标 `{cl['target']}`；k={cl['k']}；n_train={cl['n_train']}，n_test={cl['n_test']}。")
            L(f"- 测试准确率={fmt_num(cl['accuracy'],4)}，macro-F1={fmt_num(cl['macro_f1'],4)}。{cl.get('caveat')}")
            L("")
            L("| 类别 | precision | recall | F1 | support |")
            L("|---|---|---|---|---|")
            for k, v in cl["per_class"].items():
                L(f"| {k} | {fmt_num(v['precision'],3)} | {fmt_num(v['recall'],3)} | {fmt_num(v['f1'],3)} | {v['support']} |")
        else:
            L(f"- 分类未执行：{cl.get('reason')}")
        L("")
    L("## 9. 图表与选型依据")
    L("")
    if result.get("figures"):
        for f in result["figures"]:
            L(f"- **{f['title']}** (`{f['path']}`, {f['type']}, n={f.get('n')})：{f['why']} "
              f"选择规则：{f.get('selection_rule', '')} 编码：{json.dumps(f.get('encoding'), ensure_ascii=False)}")
    else:
        L("- 本数据集未产生图表（无数值/类别可绘或所有绘图输入不可用）；未用占位图冒充结果。")
    L("")
    L("## 10. 不确定性、异常与限制")
    L("")
    if result.get("uncertainties"):
        for u in result["uncertainties"]:
            L(f"- **{u.get('topic')}**：{u.get('detail')}")
    else:
        L("- 未记录额外不确定性条目；仍受下方通用限制约束。")
    L("")
    if result.get("anomalies"):
        L("**异常/缺口记录（不静默掩盖）**：")
        L("")
        for a in result["anomalies"]:
            L(f"- [{a.get('severity')}] {a.get('type')}：{a.get('message')}")
        L("")
    L("**通用限制**：")
    L("")
    for lim in result.get("limitations", []):
        L(f"- {lim}")
    L("")
    L("## 11. 复现与证据")
    L("")
    L(f"- 一键重跑脚本：`python3 reproduce.py --rerun`（在干净目录重跑并比较规范化结果）；"
      f"独立复算：`python3 reproduce.py --check`（从 `cleaned_data.csv` 复算均值/中位数/缺失与行数）。")
    L(f"- 规范化 JSON：`result.json`；清洗后数据：`cleaned_data.csv`；规则证据：见上表及 `result.json.rules`。")
    L(f"- 运行环境：Python {result['evidence']['environment'].get('python_version')}，"
      f"平台 {result['evidence']['environment'].get('platform')}；无网络依赖，纯标准库。")
    L(f"- 计算代码入口：`{result['evidence']['code'].get('entrypoint')}`；"
      f"entry sha256=`{result['evidence']['code'].get('sha256')}`。")
    if result["evidence"].get("artifacts"):
        L("")
        L("**产物哈希（sha256）**：")
        L("")
        for a in result["evidence"]["artifacts"]:
            if a["path"] == "report.md":
                L(f"- `report.md`：{a['bytes']} bytes — 本报告渲染完成后的最终 sha256 记录在 `result.json.evidence.artifacts`（避免自引用哈希过期）。")
            else:
                L(f"- `{a['path']}`：{a['bytes']} bytes，`{a['sha256']}` — {a.get('description','')}")
    L("")
    if result.get("other_datasets"):
        L("## 12. 其他数据源摘要")
        L("")
        for od in result["other_datasets"]:
            L(f"- `{od.get('dataset')}`：状态 {od.get('status')}，行×列={od.get('shape', {}).get('raw_rows')}×{od.get('shape', {}).get('raw_columns')}；详见 `result.json.datasets`。")
        L("")
    return "\n".join(lines) + "\n"


def _consistency_checks(result, bundle, out_dir):
    checks = []
    report_path = out_dir / "report.md"
    report_text = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
    m = result["main_results"]
    stats = bundle["stats"]
    schema = bundle["schema"]
    # 1. Cleaned CSV row count
    cleaned_path = out_dir / "cleaned_data.csv"
    import csv as _csv
    n_rows_file = 0
    if cleaned_path.exists():
        with open(cleaned_path, newline="", encoding="utf-8") as fh:
            reader = _csv.reader(fh)
            header = next(reader, [])
            n_rows_file = sum(1 for _ in reader)
    recorded = m["shape"]["cleaned_rows"]
    checks.append({
        "name": "cleaned_csv_row_count", "status": "pass" if n_rows_file == recorded else "fail",
        "detail": f"cleaned_data.csv rows={n_rows_file}; result.cleaned_rows={recorded}",
    })
    # 2. Numeric means appear in report
    missing_in_report = []
    checked = 0
    for col in schema["numeric_columns"]:
        entry = stats["descriptive"].get(col)
        if not entry or entry.get("mean") is None:
            continue
        txt = fmt_num(entry["mean"], 4)
        if txt != "NA":
            checked += 1
            if txt not in report_text:
                missing_in_report.append(f"{col}:{txt}")
    checks.append({
        "name": "report_numbers_match_results",
        "status": "pass" if not missing_in_report else "fail",
        "detail": (f"{checked} numeric means found verbatim in report.md" if not missing_in_report
                   else f"missing formatted means in report: {missing_in_report[:5]}"),
    })
    # 3. Group row counts sum consistency
    gc = m.get("group_comparisons")
    if gc and gc.get("group_counts"):
        total = sum(g["n"] for g in gc["group_counts"])
        n_nonmissing = sum(1 for r in bundle["clean"]["rows"]
                           if r.get(gc["group_column"]) is not None)
        checks.append({
            "name": "group_counts_sum", "status": "pass" if total == n_nonmissing else "fail",
            "detail": f"sum(group_counts)={total}; non-missing group rows={n_nonmissing}",
        })
    # 4. SVG parse validity
    bad_svg = []
    for f in result.get("figures", []):
        p = out_dir / f["path"]
        try:
            ET.parse(p)
        except Exception as exc:
            bad_svg.append(f"{f['path']}: {exc}")
    checks.append({
        "name": "svg_well_formed",
        "status": "pass" if not bad_svg else "fail",
        "detail": (f"{len(result.get('figures', []))} SVG figures parsed as XML" if not bad_svg
                   else f"invalid SVG: {bad_svg[:3]}"),
    })
    # 5. Report status mentions
    checks.append({
        "name": "report_status_header",
        "status": "pass" if f"**{result['status']}**" in report_text else "fail",
        "detail": f"report contains status={result['status']}",
    })
    # 6. Missing count accounting: raw - duplicates - (drop policy) = cleaned
    raw = bundle["clean"]["n_raw"]
    dup = bundle["clean"]["duplicates_removed"]
    after_expected = raw - dup
    if bundle["clean"]["outlier_policy"] == "remove":
        after_expected -= bundle["clean"]["outlier_row_count"]
    if bundle["clean"]["missing_policy"] in {"drop_rows", "drop"}:
        # rows dropped by missing are not reported separately in simple arithmetic; compare file only
        ok = recorded <= after_expected
        detail = f"raw={raw}, duplicates={dup}, cleaned={recorded} (<= {after_expected})"
    else:
        ok = recorded == after_expected
        detail = f"raw={raw} - duplicates={dup} = cleaned={recorded}"
    checks.append({
        "name": "row_accounting",
        "status": "pass" if ok else "fail",
        "detail": detail,
    })
    return checks


def _apply_cli_to_config(config, args):
    cfg = dict(config or {})
    for key in ("group", "target", "missing_policy", "outlier_policy", "seed", "knn_k"):
        val = getattr(args, key, None)
        if val is not None:
            cfg[key] = val
    if getattr(args, "dedupe", None) is not None:
        cfg["dedupe"] = args.dedupe
    if getattr(args, "regression", None):
        cfg["regression"] = True
    if getattr(args, "classify", None):
        cfg["classify"] = True
    if getattr(args, "roles", None):
        roles = dict(cfg.get("roles") or {})
        for item in args.roles:
            if "=" in item:
                k, v = item.split("=", 1)
                roles[k.strip()] = v.strip()
        cfg["roles"] = roles
    if getattr(args, "sql_queries", None):
        cfg["sql_queries"] = list(args.sql_queries)
    return cfg


def _load_dictionary_candidates(input_args, case_info, task_path, dictionary_path, config, anomalies):
    dict_obj = None
    source = None
    if dictionary_path:
        dict_obj = dictionary_path
        source = str(dictionary_path)
    if dict_obj is None and config.get("dictionary"):
        dict_obj = config["dictionary"]
        source = "config"
    if dict_obj is None and case_info.get("data_dictionary") is not None:
        val = case_info["data_dictionary"]
        if isinstance(val, str):
            p = Path(val)
            if not p.is_absolute():
                # relative to input directory or case file
                first = Path(input_args[0]) if input_args else Path.cwd()
                first_base = first if first.is_dir() else first.parent
                for base in [first_base, task_path.parent if task_path else Path.cwd()]:
                    if (base / val).exists():
                        p = base / val
                        break
            if p.exists():
                dict_obj = p
                source = str(p)
            else:
                anomalies.append({"type": "dictionary_path_missing", "severity": "warning",
                                  "message": f"Data dictionary path from case file not found: {val}"})
        else:
            dict_obj = val
            source = "case_inline"
    if dict_obj is None:
        # Auto-discover dictionary-like files near inputs or /input
        search_dirs = []
        for arg in input_args:
            p = Path(arg)
            if p.is_dir():
                search_dirs.append(p)
            elif p.parent.is_dir():
                search_dirs.append(p.parent)
        if Path("/input").is_dir():
            search_dirs.append(Path("/input"))
        seen = set()
        for d in search_dirs:
            if str(d) in seen:
                continue
            seen.add(str(d))
            for cand in sorted(d.iterdir()):
                if not cand.is_file():
                    continue
                if cand.name.lower() in {"case.json", "task.md"}:
                    continue
                if re.search(r"dict|codebook|data_?dictionary|fields?\.(json|csv)$", cand.name, re.IGNORECASE):
                    dict_obj = cand
                    source = str(cand)
                    break
            if dict_obj is not None:
                break
    if dict_obj is None:
        return None, None, []
    raw_meta, dict_anoms = sio.load_dictionary(dict_obj)
    if raw_meta is None:
        return None, source, dict_anoms
    return raw_meta.get("columns", {}), source, dict_anoms


def _dictionary_evidence(dict_source, dictionary_meta):
    ev = {"source": dict_source,
          "n_fields": len(dictionary_meta) if dictionary_meta else 0,
          "fields": dictionary_meta or {}}
    if dict_source and not str(dict_source).startswith(("inline", "case_inline")) and Path(dict_source).is_file():
        try:
            p = Path(dict_source)
            ev["sha256"] = sha256_file(p)
            ev["size_bytes"] = p.stat().st_size
        except Exception:
            pass
    return ev


def run_pipeline(args):
    """Main entry used by CLI and tests. args is an argparse.Namespace."""
    out_dir = Path(args.out) if args.out else (Path("/app/output") if Path("/app").is_dir() else Path("output"))
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    anomalies = []
    uncertainties = []
    decisions = []

    # Load config file
    config = {}
    if getattr(args, "config", None):
        try:
            config = json.loads(Path(args.config).read_text(encoding="utf-8"))
            if not isinstance(config, dict):
                anomalies.append({"type": "config_invalid", "severity": "warning",
                                  "message": "Config JSON is not an object; ignored."})
                config = {}
        except Exception as exc:
            anomalies.append({"type": "config_load_error", "severity": "warning",
                              "message": f"Could not load config {args.config}: {exc}; using defaults."})
    config = _apply_cli_to_config(config, args)

    # Discover case.json and task.md if not explicitly passed
    input_args = list(getattr(args, "input", None) or [])
    case_info = None
    # Check if any input is case.json; also default /input/case.json
    case_files = [Path(p) for p in input_args if Path(p).is_file() and Path(p).name.lower() == "case.json"]
    for p in input_args:
        pp = Path(p)
        if pp.is_dir() and (pp / "case.json").exists() and (pp / "case.json") not in case_files:
            case_files.append(pp / "case.json")
    default_case = Path("/input/case.json")
    if not case_files and default_case.exists() and (not input_args or any(Path(p) == Path("/input") for p in input_args)):
        case_files = [default_case]
    for cf in case_files:
        ci = sio.parse_case_file(cf)
        anomalies.extend(ci.get("anomalies", []))
        if case_info is None:
            case_info = ci
        else:
            # merge shallowly
            for k, v in ci.items():
                if k != "anomalies" and not case_info.get(k):
                    case_info[k] = v
    if case_info is None:
        case_info = {"case_id": None, "task_text": "", "output_contract": None,
                     "data_dictionary": None, "hints": {}, "referenced_paths": [],
                     "inline_datasets": [], "anomalies": []}

    task_path = None
    if getattr(args, "task", None):
        task_path = Path(args.task)
    elif Path("/input/task.md").exists():
        task_path = Path("/input/task.md")
    elif case_files and (case_files[0].parent / "task.md").exists():
        task_path = case_files[0].parent / "task.md"
    if task_path is not None:
        try:
            task_path = task_path.resolve()
        except Exception:
            pass
    task_text = ""
    task_meta = None
    if task_path:
        if not task_path.exists():
            anomalies.append({"type": "task_file_missing", "severity": "warning",
                              "message": f"Task file not found: {task_path}"})
        else:
            try:
                task_text = task_path.read_text(encoding="utf-8-sig")
                task_meta = {"path": str(task_path), "file_name": task_path.name,
                             "sha256": sha256_file(task_path),
                             "size_bytes": task_path.stat().st_size,
                             "excerpt": task_text[:300]}
            except Exception as exc:
                anomalies.append({"type": "task_read_error", "severity": "warning",
                                  "message": f"Could not read task file: {exc}"})
    if case_info.get("task_text"):
        task_text = (task_text + "\n\n" + case_info["task_text"]).strip()

    # Default input discovery if none supplied
    if not input_args:
        if Path("/input").is_dir():
            input_args = [str(Path("/input"))]
        elif case_files:
            input_args = [str(case_files[0])]
        else:
            anomalies.append({"type": "no_input_specified", "severity": "error",
                              "message": "No --input given and /input was not found."})

    # SQL queries from task text, case hints, config
    sql_queries = []
    sql_queries.extend(extract for extract in sio.extract_sql_blocks(task_text))
    if isinstance(case_info.get("hints", {}).get("sql_queries"), list):
        sql_queries.extend(case_info["hints"]["sql_queries"])
    if isinstance(config.get("sql_queries"), list):
        sql_queries.extend(config["sql_queries"])
    sql_queries = [q for q in sql_queries if q and q.strip()]

    dictionary_meta, dict_source, dict_anoms = _load_dictionary_candidates(
        input_args, case_info, task_path, getattr(args, "dictionary", None), config, anomalies)
    anomalies.extend(dict_anoms)
    if dictionary_meta:
        decisions.append({"decision": "data_dictionary_loaded",
                          "detail": f"{len(dictionary_meta)} fields from {dict_source}"})

    # Time stamp
    if getattr(args, "wall_clock", False):
        created_at = wall_clock_timestamp()
    else:
        created_at = deterministic_timestamp(getattr(args, "timestamp", None))

    # Resolve input arguments once so reruns record identical paths
    input_args = [str(Path(p).resolve()) if Path(p).exists() else str(p) for p in input_args]
    # Discover and load
    datasets, case_info, sources, load_anomalies, load_log = sio.discover_inputs(
        input_args, task_text=task_text, case_info=case_info, sql_queries=sql_queries,
        exclude_dirs=[str(out_dir)])
    anomalies.extend(load_anomalies)
    if sql_queries:
        decisions.append({"decision": "sql_queries_detected",
                          "detail": f"{len(sql_queries)} SQL block(s) supplied; read-only execution attempted only on SQLite inputs."})

    # Determine case_id / input_id
    case_id = (getattr(args, "case_id", None) or case_info.get("case_id") or
               (task_path.stem if task_path else None))
    if not case_id:
        if sources:
            case_id = Path(sources[0].get("path", "case")).parent.name or "case"
        else:
            case_id = "case_unknown"
    primary_source = datasets[0].source_meta if datasets else (sources[0] if sources else {})
    input_hash = primary_source.get("sha256") or "noinput"
    input_id = f"{case_id}:{input_hash[:12]}"

    # Base result skeleton
    result = {
        "schema_version": "1.0",
        "skill": {"name": SKILL_NAME, "version": SKILL_VERSION},
        "case_id": case_id,
        "input_id": input_id,
        "created_at": created_at,
        "status": "failed",
        "task": {"file_name": task_path.name if task_path else None,
                 "sha256": task_meta.get("sha256") if task_meta else None,
                 "intent_markers": pipe.detect_intent(task_text),
                 "excerpt": task_text[:500]},
        "main_results": {},
        "datasets": [],
        "rules": [],
        "evidence": {
            "sources": sources,
            "task": task_meta,
            "data_dictionary": _dictionary_evidence(dict_source, dictionary_meta),
            "raw_snapshot": None,
            "code": {
                "entrypoint": "scripts/run_analysis.py",
                "sha256": sha256_file(Path(__file__).with_name("run_analysis.py"))
                if (Path(__file__).with_name("run_analysis.py")).exists() else None,
                "python_version": platform.python_version(),
                "stdlib_only": True,
                "modules": ["run_analysis.py", "sda_pipeline.py", "sda_analysis.py",
                            "sda_stats.py", "sda_io.py", "sda_svg.py", "sda_utils.py"],
            },
            "environment": {
                "python_version": platform.python_version(),
                "platform": platform.platform(),
                "sqlite_version": __import__("sqlite3").sqlite_version,
                "network_used": False,
            },
            "artifacts": [],
        },
        "figures": [],
        "uncertainties": uncertainties,
        "anomalies": anomalies,
        "limitations": [
            "Automated pipeline covers descriptive statistics, assumption checks, group tests, correlations, OLS regression and an optional k-NN baseline; it is not a substitute for domain-specific study design.",
            "Cross-sectional observational associations are not causal effects; no causal identification, propensity weighting or survival analysis is implemented.",
            "Missing values are preserved and reported by default; no multiple imputation. Listwise deletion per analysis can bias estimates when data are not missing completely at random.",
            "Outliers are flagged by IQR and MAD rules by default, not silently deleted; sensitivity descriptives excluding flagged points are reported.",
            "Group inference assumes independent observations; repeated measures, clustering, survey weights and paired designs are not handled unless pre-averaged or explicitly reduced by the user.",
            "Normality is screened with Jarque-Bera; for small samples it has low power and nonparametric tests are used as primary when normality is rejected or n<8.",
            "Multiple comparisons use Holm-Bonferroni within declared families; other exploratory analyses remain exploratory.",
            "Pearson correlation is sensitive to outliers and non-linearity; Spearman rho is provided as a sensitivity check.",
            "OLS assumes linearity, independence, homoscedasticity and no severe multicollinearity; residual diagnostics and VIF are reported but not corrected.",
            "Optional k-NN classification and the 80/20 holdout are single-split illustrative baselines, not validated predictive models.",
            "Charts are static SVG generated offline; there is no interactive filtering and no guarantee of meeting specific journal figure house style.",
            "No network access, external APIs, database writes or file mutation of inputs are performed.",
        ],
        "change_records": [],
        "outputs": {"result_json": "result.json", "report_md": "report.md"},
    }

    if not datasets:
        anomalies.append({"type": "no_analyzable_dataset", "severity": "error",
                          "message": "No tabular dataset could be loaded from the provided inputs; see sources and anomalies."})
        result["anomalies"] = anomalies
        result["status"] = "failed"
        result["reproduce"] = {"command": None, "script": None}
        # Still apply contract / write report/results
        result["checks"] = []
        apply_output_contract(result, case_info.get("output_contract"), anomalies)
        result["anomalies"] = anomalies
        report_path = out_dir / "report.md"
        # Minimal report for failed run
        lines = [f"# 科研多步骤数据分析报告：{case_id}", "",
                 f"- 运行状态 / status: **failed**",
                 f"- 原因：{'; '.join(a['message'] for a in anomalies if a.get('severity') == 'error') or 'no input data'}", "",
                 "## 异常记录", ""]
        for a in anomalies:
            lines.append(f"- [{a.get('severity')}] {a.get('type')}: {a.get('message')}")
        lines += ["", "未生成数值结果或图表，避免以占位内容冒充分析结果。"]
        report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        write_json(out_dir / "result.json", rnd_tree(result, 10))
        return 0 if False else 2, result

    # Analyze datasets (primary by largest row count, deterministic tie-break)
    datasets_sorted = sorted(datasets, key=lambda d: (-len(d.rows), d.name))
    primary_ds = datasets_sorted[0]
    analyzed = []
    primary_bundle = None
    for idx, ds in enumerate(datasets_sorted):
        schema, _, _ = pipe.profile_dataset(ds, dictionary_meta or {}, config)
        selected = pipe.choose_columns(schema, dictionary_meta or {}, task_text, config,
                                       case_info.get("hints", {}), pipe.detect_intent(task_text),
                                       anomalies, uncertainties)
        clean = pipe.clean_dataset(ds, schema, config, anomalies)
        # Remove unused empty dataset-level anomaly entries if any
        stats = ana.analyze_dataset(clean, schema, selected, config, anomalies, uncertainties)
        bundle = {"dataset": ds, "schema": schema, "selected": selected, "clean": clean,
                  "stats": stats}
        analyzed.append(bundle)
        if idx == 0:
            primary_bundle = bundle
    # Also include references for any non-tabular source list
    # Figures only for primary dataset to keep output focused; additional datasets get separate summary
    primary_bundle = analyzed[0]
    ds = primary_bundle["dataset"]
    schema = primary_bundle["schema"]
    selected = primary_bundle["selected"]
    clean = primary_bundle["clean"]
    stats = primary_bundle["stats"]

    figures = ana.build_figures(
        ds.name, schema, clean, stats["numeric_data"], stats["categorical_data"],
        selected, stats["group_comparisons"], stats["correlations"],
        stats["regression"], stats["classification"], config, out_dir,
        result["figures"], anomalies)

    # Write cleaned CSV for primary dataset
    cleaned_path = write_cleaned_csv(out_dir / "cleaned_data.csv", schema["numeric_columns"] and
                                     [p["name"] for p in schema["columns"]] or
                                     [p["name"] for p in schema["columns"]], clean["rows"])

    # Primary main_results
    main_results = {
        "dataset": ds.name,
        "shape": {
            "raw_rows": clean["n_raw"],
            "raw_columns": len(ds.columns),
            "cleaned_rows": len(clean["rows"]),
            "complete_case_analysis_rows": len(clean["analysis_rows"]),
            "analysis_columns": [p["name"] for p in schema["columns"]
                                 if p["role"] in {"numeric", "categorical"}],
            "excluded_identifier_columns": schema["identifier_columns"],
        },
        "selected_columns": {
            "group_column": selected.get("group_column"),
            "group_source": selected.get("group_source"),
            "target_column": selected.get("target_column"),
            "target_source": selected.get("target_source"),
            "mentioned_columns": selected.get("mentioned_columns"),
            "intent_markers": selected.get("intent"),
        },
        "cleaning": {
            "missing_policy": clean["missing_policy"],
            "outlier_policy": clean["outlier_policy"],
            "duplicates_removed": clean["duplicates_removed"],
            "outlier_rows_flagged": clean["outlier_row_count"],
            "coerced_non_numeric_cells": clean["coerced_by_col"],
            "missing_by_column": {m["column"]: {"before": m["n_missing_before"], "after": m["n_missing_after"]}
                                  for m in clean["missing_summary"]},
            "cleaned_rows_hash": sha256_file(cleaned_path),
        },
        "descriptive": stats["descriptive"],
        "group_comparisons": stats["group_comparisons"],
        "categorical_associations": stats["categorical_associations"],
        "correlations": stats["correlations"],
        "regression": stats["regression"],
        "classification": stats["classification"],
    }
    result["main_results"] = main_results
    result["figures"] = figures
    result["rules"] = clean["rules"]

    # Datasets summaries + other datasets
    result["datasets"] = []
    for i, b in enumerate(analyzed):
        b_ds = b["dataset"]
        b_schema = b["schema"]
        b_clean = b["clean"]
        b_selected = b["selected"]
        entry = {
            "dataset": b_ds.name,
            "is_primary": i == 0,
            "source": b_ds.source_meta,
            "shape": {"raw_rows": b_clean["n_raw"], "raw_columns": len(b_ds.columns),
                      "cleaned_rows": len(b_clean["rows"]),
                      "complete_case_analysis_rows": len(b_clean["analysis_rows"])},
            "columns": [
                {"name": p["name"], "role": p["role"], "role_source": p["role_source"],
                 "unit": p.get("unit"), "n_missing": p["n_missing"],
                 "n_unique": p["n_unique_non_missing"],
                 "dictionary_description": p.get("description")}
                for p in b_schema["columns"]],
            "dictionary_mapping": b_schema.get("dictionary_mapping", []),
            "cleaning_steps": b_clean["rules"],
            "selected_columns": {
                "group_column": b_selected.get("group_column"),
                "group_source": b_selected.get("group_source"),
                "target_column": b_selected.get("target_column"),
                "target_source": b_selected.get("target_source"),
            },
            "descriptive": b["stats"]["descriptive"],
            "status": "ok" if b["stats"]["numeric_data"] or b["stats"]["descriptive"] else "partial",
        }
        if i > 0:
            # condensed stats for additional datasets
            entry["group_comparisons"] = b["stats"]["group_comparisons"]
            entry["correlations_summary"] = (
                {"status": b["stats"]["correlations"].get("status"),
                 "n_pairs": b["stats"]["correlations"].get("n_pairs"),
                 "top_pairs": (b["stats"]["correlations"].get("pairs_ranked") or [])[:5]}
                if b["stats"]["correlations"] else None)
            entry["regression"] = b["stats"]["regression"]
            entry["classification"] = b["stats"]["classification"]
        result["datasets"].append(entry)
    result["other_datasets"] = [
        {"dataset": x["dataset"], "status": x["status"], "shape": x["shape"]}
        for x in result["datasets"] if not x["is_primary"]
    ]

    # Raw snapshot (metadata + first 3 raw rows of primary input)
    raw_head = []
    for i, r in enumerate(primary_ds.rows[:3]):
        raw_head.append({k: (None if v is None else (str(v)[:120] if isinstance(v, str) else v))
                         for k, v in r.items()})
    result["evidence"]["raw_snapshot"] = {
        "dataset": ds.name,
        "source_path": primary_ds.source_meta.get("path"),
        "sha256": primary_ds.source_meta.get("sha256"),
        "n_rows": len(primary_ds.rows),
        "n_columns": len(primary_ds.columns),
        "columns": primary_ds.columns,
        "first_rows": raw_head,
        "note": "Raw values are shown only for provenance; cleaning effects are recorded in rules and change_records.",
    }
    result["evidence"]["data_dictionary"] = _dictionary_evidence(dict_source, dictionary_meta)

    # Decisions / change records (auditable)
    change_records = []
    for rule in clean["rules"]:
        change_records.append({
            "kind": "cleaning_rule", "id": rule["id"], "description": rule["rule"],
            "rows_before": rule.get("rows_before"), "rows_after": rule.get("rows_after"),
            "changed_rows": rule.get("changed_rows"), "changed_cells": rule.get("changed_cells"),
        })
    change_records.append({
        "kind": "column_selection", "group_column": selected.get("group_column"),
        "group_source": selected.get("group_source"),
        "target_column": selected.get("target_column"),
        "target_source": selected.get("target_source"),
        "evidence": selected.get("mentioned_columns"),
    })
    change_records.append({
        "kind": "figure_selection",
        "figures": [{"id": f["id"], "path": f["path"], "selection_rule": f.get("selection_rule")}
                    for f in figures],
    })
    if clean["coercion_examples"]:
        change_records.append({
            "kind": "type_coercion_examples",
            "examples": clean["coercion_examples"],
        })
    if clean["dup_examples"]:
        change_records.append({"kind": "duplicate_examples", "examples": clean["dup_examples"]})
    result["change_records"] = change_records
    result["rules"] = clean["rules"]

    # Status
    error_anoms = [a for a in anomalies if a.get("severity") == "error"]
    fallback_anoms = [a for a in anomalies if a.get("type") in {"sql_query_failed", "load_error", "input_missing", "empty_table", "empty_input"}]
    if not any(b["stats"]["descriptive"] for b in analyzed):
        result["status"] = "failed"
    elif error_anoms or fallback_anoms:
        result["status"] = "partial"
    else:
        result["status"] = "ok"
    if result["status"] == "partial":
        uncertainties.append({"topic": "partial_run",
                              "detail": "Some inputs or stages failed; see anomalies. Results below are limited to successfully processed data."})

    # Reproduce script
    cli_overrides = {}
    for key in ("group", "target", "missing_policy", "outlier_policy", "seed", "knn_k"):
        val = getattr(args, key, None)
        if val is not None:
            cli_overrides[key] = val
    if getattr(args, "dedupe", None) is not None:
        cli_overrides["dedupe"] = args.dedupe
    if getattr(args, "regression", None):
        cli_overrides["regression"] = True
    if getattr(args, "classify", None):
        cli_overrides["classify"] = True
    if getattr(args, "roles", None):
        cli_overrides["roles"] = list(args.roles)
    if getattr(args, "sql_queries", None):
        cli_overrides["sql_queries"] = list(args.sql_queries)
    skill_dir = Path(__file__).resolve().parent.parent
    repro_path = _generate_reproduce_script(
        out_dir, skill_dir,
        [str(Path(p).resolve()) for p in input_args],
        task_path, getattr(args, "config", None), getattr(args, "dictionary", None), cli_overrides)
    result["reproduce"] = {
        "script": "reproduce.py",
        "command": "python3 reproduce.py --rerun",
        "independent_check_command": "python3 reproduce.py --check",
        "rerun_note": "Re-runs the pipeline with the same input paths and CLI settings into ./reproduced and compares canonical result fields.",
    }

    # Write report first from provisional result (without artifact hashes)
    report_path = out_dir / "report.md"
    result["outputs"] = {
        "result_json": "result.json",
        "report_md": "report.md",
        "cleaned_data_csv": "cleaned_data.csv",
        "reproduce_py": "reproduce.py",
        "figures_dir": "figures/",
    }
    result["uncertainties"] = uncertainties
    result["limitations"] = result["limitations"]
    # Pre-write report so checks can inspect it
    report_text = build_report(result, primary_bundle)
    report_path.write_text(report_text, encoding="utf-8")

    # Artifacts + hashes
    artifacts = []
    for rel, desc in [
        ("report.md", "Human-readable report generated from result.json numbers"),
        ("cleaned_data.csv", "Cleaned analysis table (missing preserved by default; see rules)"),
        ("reproduce.py", "Editable rerun and independent check script"),
    ]:
        p = out_dir / rel
        if p.exists():
            artifacts.append({"path": rel, "bytes": p.stat().st_size,
                              "sha256": sha256_file(p), "description": desc})
    for f in figures:
        p = out_dir / f["path"]
        if p.exists():
            artifacts.append({"path": f["path"], "bytes": p.stat().st_size,
                              "sha256": sha256_file(p),
                              "description": f"{f['type']}: {f['title']}"})
    result["evidence"]["artifacts"] = artifacts

    # Consistency checks (run after report exists)
    checks = _consistency_checks(result, primary_bundle, out_dir)
    result["checks"] = checks
    apply_output_contract(result, case_info.get("output_contract"), anomalies)
    result["anomalies"] = anomalies
    # Re-render report with checks section filled and write again
    report_text = build_report(result, primary_bundle)
    report_path.write_text(report_text, encoding="utf-8")
    # Update report hash after re-render
    for a in result["evidence"]["artifacts"]:
        if a["path"] == "report.md":
            a["bytes"] = report_path.stat().st_size
            a["sha256"] = sha256_file(report_path)

    # Write result.json last
    write_json(out_dir / "result.json", rnd_tree(result, 10))

    exit_code = 0 if result["status"] in {"ok", "partial"} else 2
    if getattr(args, "strict", False) and result["status"] == "partial":
        exit_code = 2
    return exit_code, result
