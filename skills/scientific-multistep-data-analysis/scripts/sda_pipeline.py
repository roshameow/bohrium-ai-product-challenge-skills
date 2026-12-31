#!/usr/bin/env python3
"""End-to-end multi-step scientific data analysis pipeline.

Stages: discover/load -> profile -> clean with audited rules -> descriptive
statistics -> assumption checks -> group tests/correlations/regression/
classification -> SVG figures -> Markdown report -> result.json -> reproduce.py.
Every stage records its inputs, rules, row counts and anomalies.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import platform
import re
import sys
from collections import Counter, OrderedDict
from pathlib import Path

from sda_utils import (
    SKILL_NAME, SKILL_VERSION, canonical_key, clean_string, deterministic_timestamp,
    fmt_num, fmt_p, guess_name_role, is_missing, rnd, rnd_tree, safe_filename,
    sanitize_json, sha256_file, sha256_text, to_float, write_json, is_int_like,
)
import sda_stats as st
import sda_io as sio
import sda_svg as svg

MISSING_NUMERIC_TOKENS = {"", "na", "n/a", "nan", "null", "none", "-", "--", "?", "missing", "未知", "缺失", "无"}

TEXT_INTENT_PATTERNS = {
    "cleaning": r"缺失|缺测|missing|清洗|清理|重复|duplicate|异常|outlier|质控|quality|脏数据|无效",
    "statistics": r"统计|描述|差异|比较|检验|显著|comparison|test|anova|t.?test|相关性|关联|分组",
    "correlation": r"相关|correlat|关联|relationship|association",
    "regression": r"回归|regression|预测|predict|影响因素|驱动|determinant|拟合|建模",
    "classification": r"分类|classification|判别|classif|识别|species|物种类别|品种",
    "visualization": r"图|chart|plot|visual|可视化|画",
    "sql": r"\bsql\b|sqlite|查询|数据库|database|select\s",
}


def detect_intent(text):
    text = text or ""
    intent = {}
    for k, pat in TEXT_INTENT_PATTERNS.items():
        intent[k] = bool(re.search(pat, text, flags=re.IGNORECASE))
    return intent


BILINGUAL_CONCEPTS = {
    "强度": ["strength", "stress", "compressive"],
    "抗压": ["compressive", "strength"],
    "面积": ["area", "surface"],
    "体积": ["volume"],
    "密度": ["density"],
    "温度": ["temperature", "temp"],
    "湿度": ["humidity"],
    "压力": ["pressure"],
    "速度": ["speed", "velocity"],
    "高度": ["height"],
    "长度": ["length"],
    "宽度": ["width"],
    "深度": ["depth"],
    "重量": ["weight", "mass"],
    "质量": ["mass", "quality"],
    "年龄": ["age"],
    "时间": ["time", "year"],
    "年份": ["year"],
    "价格": ["price", "cost"],
    "产量": ["yield", "production"],
    "浓度": ["concentration"],
    "酸碱": ["ph", "acid"],
    "得分": ["score", "grade"],
    "成绩": ["score", "grade"],
    "物种": ["species"],
    "品种": ["cultivar", "variety", "class"],
    "类别": ["class", "category", "label"],
    "分类": ["class", "category", "label"],
    "分组": ["group", "class"],
    "花瓣": ["petal"],
    "花萼": ["sepal"],
    "直径": ["diameter"],
    "半径": ["radius"],
    "热量": ["heat", "calorie"],
    "能量": ["energy"],
    "功率": ["power"],
    "电阻": ["resistance"],
    "电压": ["voltage"],
    "电流": ["current"],
    "频率": ["frequency"],
}


def _word_pattern(col):
    tokens = [t for t in re.split(r"[^0-9A-Za-z\u4e00-\u9fff]+", str(col)) if t]
    if len(tokens) == 1:
        return r"(?<![A-Za-z0-9_])" + re.escape(tokens[0]) + r"(?![A-Za-z0-9_])"
    return r"(?<![A-Za-z0-9_])" + r"[\s_\-/]+".join(re.escape(t) for t in tokens) + r"(?![A-Za-z0-9_])"


def _mention_columns(text, columns, dictionary_meta):
    """Find columns explicitly mentioned in task text or dictionary labels."""
    if not text:
        return []
    norm_text = canonical_key(text)
    lower_text = text.lower()
    hits = []
    for col in columns:
        ck = canonical_key(col)
        matched = False
        evidence = None
        if ck and len(ck) >= 3 and ck in norm_text:
            matched, evidence = True, "exact_normalized_name_in_task"
        if not matched:
            tokens = [canonical_key(t) for t in re.split(r"[^0-9A-Za-z\u4e00-\u9fff]+", str(col))]
            tokens = [t for t in tokens if len(t) >= 4]
            if tokens and all(t in norm_text for t in tokens):
                matched, evidence = True, "all_name_tokens_in_task"
        if not matched:
            # Standalone word match for short or spaced names (e.g. x, y, pH)
            try:
                if re.search(_word_pattern(col), text, flags=re.IGNORECASE):
                    matched, evidence = True, "standalone_word_in_task"
            except re.error:
                pass
        if not matched and dictionary_meta:
            meta = dictionary_meta.get(col, {})
            for alias in [meta.get("description", "")] + list(meta.get("aliases", []) or []):
                ck_a = canonical_key(alias)
                if ck_a and len(ck_a) >= 4 and ck_a in norm_text:
                    matched, evidence = True, f"dictionary_alias_match:{alias}"
                    break
        if not matched:
            # Bilingual concept bridge (Chinese task term -> English header token)
            col_lower = str(col).lower()
            for zh, en_list in BILINGUAL_CONCEPTS.items():
                if zh in text and any(en in col_lower for en in en_list):
                    matched, evidence = True, f"bilingual_concept_match:{zh}->{col}"
                    break
        if matched:
            hits.append({"column": col, "evidence": evidence})
    return hits


def _extract_phrase_targets(text, columns, intent):
    """Score columns appearing close after target-like keywords."""
    if not text:
        return []
    keywords = [r"target", r"response", r"dependent\s+variable", r"outcome",
                r"predict", r"regress(?:ion)?", r"explain", r"model",
                r"因变量", r"目标变量", r"目标列", r"目标", r"响应变量",
                r"预测", r"回归", r"解释", r"拟合"]
    positions = []
    for pat in keywords:
        for m in re.finditer(pat, text, flags=re.IGNORECASE):
            positions.append((m.start(), m.end()))
    if not positions:
        return []
    scored = []
    for col in columns:
        try:
            matches = list(re.finditer(_word_pattern(col), text, flags=re.IGNORECASE))
        except re.error:
            continue
        if not matches:
            continue
        # also look for exact case-insensitive name including spaces
        for m in matches:
            for kstart, kend in positions:
                if 0 <= m.start() - kend <= 60:
                    distance = m.start() - kend
                    scored.append((distance, col, text[max(0, kstart):m.end()][:80]))
    scored.sort(key=lambda t: (t[0], t[1]))
    out = []
    seen = set()
    for dist, col, snippet in scored:
        if col in seen:
            continue
        seen.add(col)
        out.append({"column": col, "distance_chars": dist, "snippet": snippet})
    return out


def normalize_role(raw_role, col, values):
    """Map dictionary role strings to stable roles."""
    if raw_role:
        r = str(raw_role).strip().lower()
        if r in {"numeric", "number", "float", "int", "continuous", "quantitative", "连续", "数值"}:
            return "numeric"
        if r in {"categorical", "category", "factor", "nominal", "group", "label", "class", "分类", "分组", "类别"}:
            return "categorical"
        if r in {"identifier", "id", "key", "index", "编号"}:
            return "identifier"
        if r in {"datetime", "date", "time"}:
            return "datetime"
        if r in {"text", "string", "自由文本"}:
            return "text"
        if r in {"target", "response", "outcome", "dependent", "因变量", "目标"}:
            # Infer numeric vs categorical from values below (returned specially)
            return "target_hint"
    guess = guess_name_role(col, values)
    return guess


def profile_dataset(ds, dictionary_meta, config):
    """Profile raw columns; returns schema dict and aligned parsed values."""
    n = len(ds.rows)
    columns = list(ds.columns)
    profiles = []
    numeric_values = {}
    category_values = {}
    role_overrides = config.get("roles", {}) if config else {}
    for col in columns:
        raw_vals = [r.get(col) for r in ds.rows]
        non_missing = [v for v in raw_vals if not is_missing(v)]
        n_missing = n - len(non_missing)
        dict_meta = dictionary_meta.get(col, {}) if dictionary_meta else {}
        explicit_role = bool(role_overrides.get(col) or dict_meta.get("role"))
        role_input = role_overrides.get(col) or dict_meta.get("role")
        role = normalize_role(role_input, col, raw_vals)
        # Refine roles using values
        nums = [to_float(v) for v in raw_vals]
        parse_ok = sum(1 for v, num in zip(raw_vals, nums)
                       if not is_missing(v) and num is not None)
        non_missing_n = len(non_missing)
        parse_fail_count = non_missing_n - parse_ok
        num_ratio = (parse_ok / non_missing_n) if non_missing_n else 0.0
        distinct = []
        seen = set()
        for v in non_missing:
            key = str(v)
            if key not in seen:
                seen.add(key)
                distinct.append(v)
        n_unique = len(distinct)
        if role == "target_hint":
            role = "numeric" if num_ratio >= 0.95 and n_unique > 10 else "categorical"
        if role == "numeric" and (not explicit_role) and non_missing_n and num_ratio < 0.8:
            # Header said numeric but most values are not parseable: be honest
            role = "text"
        if role in {"categorical_hint", "text"} and not explicit_role:
            if 2 <= n_unique <= min(20, max(2, int(n * 0.5))) and not (
                    role == "text" and n_unique > 12 and len(non_missing) > 50):
                role = "categorical"
            elif n_unique == 1:
                role = "constant"
            elif role == "categorical_hint":
                role = "categorical"
        if role == "numeric":
            if n_unique <= 1:
                role = "constant"
            elif (not explicit_role) and n_unique == 2 and all(is_int_like(v) or isinstance(v, bool) for v in non_missing):
                # binary 0/1 may be numeric or categorical; keep numeric unless name hints category
                if re.search(r"class|group|label|species|category|类别|分组", col, re.IGNORECASE):
                    role = "categorical"
        # Identifier refinement: sequential unique integers or id name
        if role == "identifier" and num_ratio >= 0.95 and n_unique == n and n > 3:
            if all(v is not None for v in nums):
                sorted_nums = sorted(nums)
                if sorted_nums == list(range(int(sorted_nums[0]), int(sorted_nums[0]) + n)) or True:
                    pass
        # Determine unit from dictionary or common bracket notation in name
        unit = dict_meta.get("unit")
        if not unit:
            m = re.search(r"[\(\[]([^\)\]]{1,20})[\)\]]", str(col))
            if m:
                unit = m.group(1).strip()
        desc = dict_meta.get("description") or dict_meta.get("desc")
        if role == "numeric":
            numeric_values[col] = nums
        elif role == "categorical":
            category_values[col] = [None if is_missing(v) else str(clean_string(v)) for v in raw_vals]
        profile = {
            "name": col,
            "canonical": canonical_key(col),
            "role": role,
            "role_source": ("config" if col in role_overrides else
                            "dictionary" if dict_meta.get("role") else "inferred_heuristic"),
            "n_total": n,
            "n_missing": n_missing,
            "missing_rate": rnd(n_missing / n) if n else None,
            "n_non_missing": non_missing_n,
            "n_unique_non_missing": n_unique,
            "numeric_parse_ok": parse_ok,
            "numeric_parse_failures": parse_fail_count,
            "distinct_sample": [str(v) for v in distinct[:8]],
            "unit": unit,
            "description": desc,
            "dictionary_meta": dict_meta or None,
        }
        if role == "numeric" and non_missing_n:
            parsed = [v for v in nums if v is not None]
            if parsed:
                profile["min"] = rnd(min(parsed))
                profile["max"] = rnd(max(parsed))
        profiles.append(profile)
    schema = {
        "n_rows_raw": n,
        "n_columns": len(columns),
        "columns": profiles,
        "numeric_columns": [p["name"] for p in profiles if p["role"] == "numeric"],
        "categorical_columns": [p["name"] for p in profiles if p["role"] == "categorical"],
        "constant_columns": [p["name"] for p in profiles if p["role"] == "constant"],
        "identifier_columns": [p["name"] for p in profiles if p["role"] == "identifier"],
        "datetime_columns": [p["name"] for p in profiles if p["role"] == "datetime"],
        "text_columns": [p["name"] for p in profiles if p["role"] == "text"],
        "dictionary_mapping": [],
    }
    if dictionary_meta:
        for col in columns:
            if col in dictionary_meta:
                schema["dictionary_mapping"].append({
                    "column": col, "matched": True, "dictionary_key": col,
                    "meta": dictionary_meta[col]})
            else:
                # Try alias / canonical matching to document unmatched fields
                ck = canonical_key(col)
                match = None
                for dk, dm in dictionary_meta.items():
                    if canonical_key(dk) == ck or ck in [canonical_key(a) for a in (dm.get("aliases") or [])]:
                        match = dk
                        break
                schema["dictionary_mapping"].append({
                    "column": col, "matched": bool(match),
                    "dictionary_key": match,
                    "meta": dictionary_meta.get(match) if match else None})
        for dk in dictionary_meta:
            if dk not in columns and not any(
                    canonical_key(dk) in [canonical_key(m.get("dictionary_key") or "") for m in schema["dictionary_mapping"]]):
                schema["dictionary_mapping"].append({
                    "column": None, "matched": False, "dictionary_key": dk,
                    "note": "dictionary field not found in data header"})
    return schema, numeric_values, category_values


def numeric_mode(values):
    """Count numeric equivalents together. Resolve a tie by source order."""
    import math
    counts = Counter()
    for value in values:
        val = to_float(value)
        if val is not None and math.isfinite(val):
            counts[val] += 1
    return counts.most_common(1)[0][0] if counts else None


def clean_dataset(ds, schema, config, anomalies):
    """Apply documented cleaning rules and return cleaned rows plus audit trail."""
    rules = []
    n_raw = len(ds.rows)
    columns = list(ds.columns)
    profile_by_name = {p["name"]: p for p in schema["columns"]}
    numeric_cols = schema["numeric_columns"]
    raw_missing_counts = {c: sum(1 for r in ds.rows if is_missing(r.get(c))) for c in columns}
    missing_policy = (config.get("missing_policy") or "preserve_flag").lower()
    outlier_policy = (config.get("outlier_policy") or "flag").lower()
    dedupe = config.get("dedupe", True)
    rows = []
    for r in ds.rows:
        rr = {}
        for c in columns:
            v = r.get(c)
            if isinstance(v, str):
                v = v.strip()
            if is_missing(v):
                v = None
            rr[c] = v
        rows.append(rr)

    # Rule 1: missing token normalisation
    n_missing_cells = sum(1 for r in rows for c in columns if r.get(c) is None)
    rules.append({
        "id": "R1", "rule": "Trim strings and map documented missing tokens to null; no values imputed.",
        "scope": "all columns", "rows_before": n_raw, "rows_after": len(rows),
        "changed_rows": 0, "changed_cells": n_missing_cells,
        "evidence": {"missing_tokens": sorted(MISSING_NUMERIC_TOKENS)},
    })

    # Rule 2: exact duplicate rows
    def _hashable(v):
        if isinstance(v, (list, dict, set)):
            return json.dumps(v, ensure_ascii=False, sort_keys=True, default=str)
        return v

    dup_count = 0
    dup_examples = []
    if dedupe:
        seen = {}
        kept = []
        for idx, r in enumerate(rows):
            key = tuple(_hashable(r.get(c)) for c in columns)
            if key in seen:
                dup_count += 1
                if len(dup_examples) < 5:
                    dup_examples.append({"row_index_1based": idx + 2, "same_as_row": seen[key] + 2})
            else:
                seen[key] = idx
                kept.append(r)
        before = len(rows)
        rows = kept
        rules.append({
            "id": "R2", "rule": "Remove exact duplicate rows (all columns equal after R1), keep first occurrence.",
            "scope": "all columns", "rows_before": before, "rows_after": len(rows),
            "changed_rows": dup_count, "examples": dup_examples,
            "evidence": {"duplicates_removed": dup_count},
        })
    else:
        rules.append({"id": "R2", "rule": "Exact duplicate removal disabled by config.",
                      "scope": "all columns", "rows_before": len(rows), "rows_after": len(rows),
                      "changed_rows": 0})

    # Rule 3: numeric coercion
    coerced_total = 0
    coerced_by_col = {}
    coercion_examples = []
    coerced_row_indices = set()
    for col in numeric_cols:
        cnt = 0
        for idx, r in enumerate(rows):
            v = r.get(col)
            if v is None:
                continue
            num = to_float(v)
            if num is None:
                cnt += 1
                coerced_row_indices.add(idx)
                if len(coercion_examples) < 8:
                    coercion_examples.append({"column": col, "row_index_1based": idx + 2,
                                              "raw_value": str(v)[:80]})
                r[col] = None
            else:
                r[col] = num
        if cnt:
            coerced_by_col[col] = cnt
            coerced_total += cnt
    for col in columns:
        if col not in numeric_cols:
            for r in rows:
                v = r.get(col)
                if v is not None and not isinstance(v, str):
                    r[col] = str(v) if not isinstance(v, (int, float)) else v
    before = n_raw
    rules.append({
        "id": "R3", "rule": "Coerce numeric-role columns with strict float parsing; unparseable non-missing values become null and are counted.",
        "scope": "numeric columns", "columns": numeric_cols,
        "rows_before": len(rows), "rows_after": len(rows),
        "changed_rows": len(coerced_row_indices),
        "changed_cells": coerced_total, "by_column": coerced_by_col,
        "examples": coercion_examples,
        "evidence": {"coerced_to_missing": coerced_total},
    })

    # Rule 4: outlier detection (flag or remove)
    outlier_report = {}
    outlier_row_indices = set()
    for col in numeric_cols:
        vals = [r.get(col) for r in rows]
        info = {"method": "IQR fence (Q1-1.5*IQR, Q3+1.5*IQR) and modified z-score (>3.5 via MAD)"}
        pairs = [(i, v) for i, v in enumerate(vals) if v is not None]
        nums = [v for _, v in pairs]
        if len(nums) >= 4:
            d = st.describe(nums)
            lo, hi = d.get("fence_low"), d.get("fence_high")
            med = d.get("median")
            mad = st.median([abs(v - med) for v in nums])
            flagged = []
            for i, v in pairs:
                is_out = False
                if lo is not None and (v < lo or v > hi):
                    is_out = True
                if mad and mad > 0 and 0.6745 * abs(v - med) / mad > 3.5:
                    is_out = True
                if is_out:
                    flagged.append((i, v))
                    outlier_row_indices.add(i)
            info.update({
                "n_non_missing": len(nums), "fence_low": lo, "fence_high": hi,
                "median": med, "mad": rnd(mad), "n_flagged": len(flagged),
                "flagged_rate": rnd(len(flagged) / len(nums)),
                "flagged_samples": [{"row_index_1based": i + 2, "value": rnd(v)} for i, v in flagged[:5]],
                "sensitivity_describe_without_flagged": st.describe(
                    [v for i, v in pairs if i not in {j for j, _ in flagged}]),
            })
        else:
            info.update({"n_non_missing": len(nums), "n_flagged": 0,
                         "note": "fewer than 4 non-missing values; outlier rule not applied"})
        outlier_report[col] = info
    if outlier_policy == "remove" and outlier_row_indices:
        before = len(rows)
        rows = [r for i, r in enumerate(rows) if i not in outlier_row_indices]
        rules.append({
            "id": "R4", "rule": "Flag outliers by IQR and modified z-score; remove any row flagged in any numeric column (config outlier_policy=remove).",
            "scope": "numeric columns", "rows_before": before, "rows_after": len(rows),
            "changed_rows": before - len(rows), "evidence": outlier_report,
        })
    else:
        rules.append({
            "id": "R4", "rule": "Flag outliers by IQR and modified z-score; keep rows (default flag-only, sensitivity reported).",
            "scope": "numeric columns", "rows_before": len(rows), "rows_after": len(rows),
            "changed_rows": 0, "n_flagged_rows": len(outlier_row_indices),
            "evidence": outlier_report,
        })

    # Rule 5: missing value policy
    missing_before = {c: sum(1 for r in rows if r.get(c) is None) for c in columns}
    imputed_cells = 0
    imputed_detail = {}
    if missing_policy in {"median", "mean", "mode", "impute_median", "impute_mean", "impute_mode"}:
        method = missing_policy.replace("impute_", "")
        for col in columns:
            vals = [r.get(col) for r in rows if r.get(col) is not None]
            if not vals:
                continue
            if method in {"median", "mean"} and col in numeric_cols:
                nums = [v for v in vals if isinstance(v, (int, float))]
                if not nums:
                    continue
                fill = st.median(nums) if method == "median" else st.mean(nums)
            else:
                if col in numeric_cols:
                    fill = numeric_mode(vals)
                    if fill is None:continue
                else:
                    fill = Counter(str(v) for v in vals).most_common(1)[0][0]
            cnt = 0
            for r in rows:
                if r.get(col) is None:
                    r[col] = fill
                    cnt += 1
            if cnt:
                imputed_cells += cnt
                imputed_detail[col] = {"fill_value": fill, "cells_imputed": cnt}
        rules.append({
            "id": "R5", "rule": f"Fill missing cells with column {method} (config missing_policy={missing_policy}); counts recorded per column.",
            "scope": "all columns", "rows_before": len(rows), "rows_after": len(rows),
            "changed_cells": imputed_cells, "evidence": imputed_detail,
            "missing_before": missing_before,
        })
        analysis_rows = [r for r in rows if all(r.get(c) is not None for c in columns)]
    elif missing_policy in {"drop", "drop_rows", "complete_case"}:
        before = len(rows)
        rows = [r for r in rows if all(r.get(c) is not None for c in columns)]
        rules.append({
            "id": "R5", "rule": "Drop rows with any missing cell (config missing_policy=drop_rows); per-column counts before drop recorded.",
            "scope": "all columns", "rows_before": before, "rows_after": len(rows),
            "changed_rows": before - len(rows), "missing_before": missing_before,
        })
        analysis_rows = rows
    else:
        analysis_cols = [c for c in columns if profile_by_name.get(c, {}).get("role") in {"numeric", "categorical"}]
        missing_policy = "preserve_flag"
        analysis_rows = [r for r in rows if all(r.get(c) is not None for c in analysis_cols)]
        rules.append({
            "id": "R5", "rule": "Preserve missing values (no silent imputation); each analysis uses available complete observations and reports n_used.",
            "scope": "all columns", "rows_before": len(rows), "rows_after": len(rows),
            "changed_rows": 0, "missing_before": missing_before,
            "complete_cases_analysis_columns": len(analysis_rows),
            "analysis_columns": analysis_cols,
        })
    missing_after = {c: sum(1 for r in rows if r.get(c) is None) for c in columns}
    missing_summary = []
    for c in columns:
        n_m_raw = raw_missing_counts.get(c, 0)
        missing_summary.append({
            "column": c, "n_missing_before": n_m_raw,
            "missing_rate_before": rnd(n_m_raw / n_raw) if n_raw else None,
            "n_missing_after_dedupe_before_policy": missing_before.get(c, 0),
            "n_missing_after": missing_after.get(c, 0),
            "policy": missing_policy,
        })
    return {
        "rows": rows,
        "analysis_rows": analysis_rows,
        "rules": rules,
        "outlier_report": outlier_report,
        "outlier_row_count": len(outlier_row_indices),
        "missing_summary": missing_summary,
        "missing_policy": missing_policy,
        "outlier_policy": outlier_policy,
        "coerced_by_col": coerced_by_col,
        "coercion_examples": coercion_examples,
        "duplicates_removed": dup_count,
        "dup_examples": dup_examples,
        "n_raw": n_raw,
    }


def choose_columns(schema, dictionary_meta, task_text, config, task_hints, intent, anomalies, uncertainties):
    """Select group/target columns with explicit evidence and uncertainty notes."""
    columns = [p["name"] for p in schema["columns"]]
    mentioned = _mention_columns(task_text, columns, dictionary_meta)
    mentioned_set = {m["column"] for m in mentioned}
    numeric = schema["numeric_columns"]
    categorical = [c for c in schema["categorical_columns"]
                   if next((p["n_unique_non_missing"] for p in schema["columns"] if p["name"] == c), 0) >= 2]
    # Group column
    group_col = config.get("group") or task_hints.get("group")
    group_source = "config" if config.get("group") else ("case_hint" if task_hints.get("group") else None)
    if isinstance(group_col, list):
        group_col = group_col[0] if group_col else None
    # hints group_by etc.
    if not group_col:
        for k in ("group_column", "groupColumn", "group_by", "groupBy"):
            if task_hints.get(k):
                group_col = task_hints[k] if isinstance(task_hints[k], str) else task_hints[k][0]
                group_source = "case_hint"
                break
    if not group_col:
        for m in mentioned:
            if m["column"] in categorical:
                group_col, group_source = m["column"], "task_mention"
                break
    if not group_col:
        preferred = []
        for c in categorical:
            p = next((p for p in schema["columns"] if p["name"] == c), {})
            if re.search(r"species|class|group|label|category|type|类别|分组|种类|品种", c, re.IGNORECASE):
                preferred.append(c)
        if preferred:
            group_col, group_source = preferred[0], "heuristic_name_hint"
        elif categorical:
            # pick lowest-cardinality categorical with reasonable size
            cand = sorted(categorical, key=lambda c: (
                next((p["n_unique_non_missing"] for p in schema["columns"] if p["name"] == c), 10 ** 9), c))
            group_col, group_source = cand[0], "heuristic_lowest_cardinality"
    if group_col and group_col not in columns:
        anomalies.append({"type": "configured_group_missing", "severity": "warning",
                          "message": f"Configured group column '{group_col}' not found; group analysis skipped."})
        group_col = None
    if group_col:
        p = next(p for p in schema["columns"] if p["name"] == group_col)
        if p["role"] != "categorical":
            # allow numeric group if user explicitly chose it
            if group_source in {"config", "case_hint"}:
                p["role"] = "categorical"
                if group_col in schema["numeric_columns"]:
                    schema["numeric_columns"].remove(group_col)
                schema["categorical_columns"].append(group_col)
            else:
                group_col = None
        if group_col and p.get("n_unique_non_missing", 0) > 20:
            anomalies.append({"type": "group_too_many_levels", "severity": "warning",
                              "message": f"Group column '{group_col}' has {p['n_unique_non_missing']} levels (>20); group tests skipped to avoid unstable inference."})
            uncertainties.append({"topic": "group_column", "detail": f"'{group_col}' has too many levels; not used as grouping factor."})
            group_col = None
        if group_col and group_source not in {"config", "case_hint"}:
            uncertainties.append({
                "topic": "group_column_inferred",
                "detail": f"Grouping column '{group_col}' was inferred from {group_source}; confirm it matches the task intent.",
            })
    # Target column
    target_col = config.get("target") or task_hints.get("target") or task_hints.get("target_column")
    target_source = "config" if config.get("target") else ("case_hint" if target_col else None)
    if isinstance(target_col, list):
        target_col = target_col[0] if target_col else None
    if not target_col:
        for k in ("response", "dependent_variable", "target_column"):
            if task_hints.get(k):
                target_col = task_hints[k] if isinstance(task_hints[k], str) else task_hints[k][0]
                target_source = "case_hint"
                break
    if not target_col:
        # Prefer a column named right after predict/target/因变量 etc.
        phrase_candidates = _extract_phrase_targets(task_text, columns, intent)
        for cand in phrase_candidates:
            if cand["column"] != group_col and (cand["column"] in numeric or cand["column"] in categorical):
                target_col = cand["column"]
                target_source = f"task_phrase:{cand['snippet']}"
                break
    if not target_col:
        # Prefer mentioned column that is not the group itself
        for m in mentioned:
            if m["column"] != group_col and (m["column"] in numeric or m["column"] in categorical):
                if intent.get("regression") or intent.get("classification"):
                    target_col, target_source = m["column"], f"task_mention:{m['evidence']}"
                    break
    if not target_col and intent.get("regression") and numeric:
        # If task asks for prediction/regression but does not name the outcome,
        # use the last numeric column as a clearly flagged provisional outcome.
        candidates = [c for c in numeric if c != group_col]
        if len(candidates) >= 2:
            target_col, target_source = candidates[-1], "inferred_last_numeric_for_regression_intent"
            uncertainties.append({
                "topic": "target_column_inferred",
                "detail": f"Task mentions regression/prediction but not an outcome column; '{target_col}' (last numeric column) was used provisionally.",
            })
    if not target_col and intent.get("classification") and group_col:
        target_col, target_source = group_col, "classification_uses_group_column"
    if target_col and target_col not in columns:
        anomalies.append({"type": "configured_target_missing", "severity": "warning",
                          "message": f"Configured target column '{target_col}' not found; target analysis skipped."})
        target_col = None
    return {
        "group_column": group_col, "group_source": group_source,
        "target_column": target_col, "target_source": target_source,
        "mentioned_columns": mentioned,
        "intent": intent,
    }
