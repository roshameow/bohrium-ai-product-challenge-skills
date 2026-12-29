#!/usr/bin/env python3
"""Statistical analysis and figure planning for one cleaned dataset."""
from __future__ import annotations

import math
import re
from collections import Counter

from sda_utils import canonical_key, fmt_num, rnd, safe_filename
import sda_stats as st
import sda_svg as svg


def _cat_label(v):
    if isinstance(v, float) and math.isfinite(v) and v.is_integer():
        return str(int(v))
    return str(v)


def _safe_group_labels(groups):
    return {str(k): [v for v in vals if v is not None] for k, vals in groups.items()}


def _assumptions(groups):
    per_group = {}
    for label, vals in groups.items():
        jb = st.jarque_bera(vals)
        per_group[str(label)] = {
            "n": len(vals),
            "jarque_bera_statistic": jb.get("statistic"),
            "jarque_bera_p": jb.get("p_value"),
            "normality_note": jb.get("note"),
            "skewness": jb.get("skewness"),
            "kurtosis_excess": jb.get("kurtosis_excess"),
            "mean": rnd(st.mean(vals)) if vals else None,
            "sd": rnd(st.std(vals)) if len(vals) >= 2 else None,
            "median": rnd(st.median(vals)) if vals else None,
        }
    lev = st.levene_brown_forsythe(list(groups.values()))
    jb_ps = [v["jarque_bera_p"] for v in per_group.values() if v["jarque_bera_p"] is not None]
    if jb_ps and any(p < 0.05 for p in jb_ps):
        normal_flag = False
        normal_note = "At least one group rejects Jarque-Bera normality at alpha=0.05."
    elif jb_ps and len(jb_ps) == len(per_group) and all(p >= 0.05 for p in jb_ps):
        normal_flag = True
        normal_note = "No group rejects Jarque-Bera normality at alpha=0.05."
    else:
        normal_flag = None
        normal_note = "Normality undetermined (small group or too few groups tested)."
    return {
        "per_group": per_group,
        "levene_statistic": lev.get("statistic"),
        "levene_p": lev.get("p_value"),
        "levene_method": lev.get("method"),
        "variance_homogeneous": (lev.get("p_value") >= 0.05) if lev.get("p_value") is not None else None,
        "normal_flag": normal_flag,
        "normality_note": normal_note,
        "min_group_n": min((len(v) for v in groups.values()), default=0),
    }


def _two_group_primary(groups, assumptions):
    labels = list(groups.keys())
    x, y = groups[labels[0]], groups[labels[1]]
    welch = st.welch_t(x, y)
    student = st.pooled_student_t(x, y)
    mw = st.mann_whitney_u(x, y)
    eff = st.effect_sizes(x, y)
    normal_flag = assumptions["normal_flag"]
    min_n = assumptions["min_group_n"]
    var_hom = assumptions["variance_homogeneous"]
    if normal_flag is False or min_n < 8:
        selected = "mann_whitney_u"
        selected_p = mw.get("p_value")
        rule = ("Nonparametric Mann-Whitney U selected because normality was rejected "
                "or a group has n<8; parametric t-tests reported as sensitivity analysis.")
    elif var_hom is False:
        selected = "welch_t"
        selected_p = welch.get("p_value")
        rule = "Welch t-test selected because Brown-Forsythe Levene test rejects equal variances."
    else:
        selected = "student_t"
        selected_p = student.get("p_value")
        rule = "Student pooled t-test selected because variances appear homogeneous and normality was not rejected."
    # Attach effect sizes to all parametric comparisons
    return {
        "method_selected": selected,
        "selection_rule": rule,
        "selected_p_value": selected_p,
        "group_order": labels,
        "welch_t": {**welch, **eff},
        "student_t": {**student, **eff},
        "mann_whitney_u": mw,
        "mean_difference": rnd(st.mean(x) - st.mean(y)) if x and y else None,
        "effect_sizes": eff,
    }


def analyze_group_comparisons(clean_rows, numeric_data, numeric_columns, group_col, categorical_data,
                              max_groups=15, anomalies=None, uncertainties=None):
    anomalies = anomalies if anomalies is not None else []
    uncertainties = uncertainties if uncertainties is not None else []
    if not group_col:
        return None
    labels_all = [_cat_label(v) for v in categorical_data.get(group_col, []) if v is not None]
    counts = Counter(labels_all)
    if len(counts) > max_groups:
        keep = [k for k, _ in sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0])))[:max_groups]]
        keep_set = set(keep)
        anomalies.append({"type": "groups_truncated", "severity": "warning",
                          "message": f"Group column '{group_col}' has {len(counts)} levels; only the {max_groups} largest groups were analysed."})
        uncertainties.append({"topic": "group_levels_truncated",
                              "detail": f"Groups beyond the top {max_groups} by count were excluded from tests."})
    else:
        keep_set = set(counts.keys())
    by_numeric = {}
    primary_ps = []
    primary_vars = []
    for col in numeric_columns:
        vals = numeric_data[col]
        groups = {}
        skipped_small = []
        for lab, v in zip(categorical_data[group_col], vals):
            if lab is None or _cat_label(lab) not in keep_set:
                continue
            groups.setdefault(_cat_label(lab), []).append(v)
        # If missing labels exist but values present, record
        for k in list(groups.keys()):
            groups[k] = [v for v in groups[k] if v is not None]
            if len(groups[k]) < 2:
                skipped_small.append(k)
        usable = {k: v for k, v in groups.items() if len(v) >= 2}
        skipped_small = sorted(set(k for k in groups if k not in usable) | set(skipped_small))
        entry = {
            "numeric_column": col,
            "group_column": group_col,
            "n_rows_used": sum(len(v) for v in usable.values()),
            "n_groups": len(usable),
            "groups_with_n_lt_2": skipped_small,
            "group_summary": {
                str(k): {
                    "n": len(v),
                    "mean": rnd(st.mean(v)),
                    "sd": rnd(st.std(v)) if len(v) >= 2 else None,
                    "median": rnd(st.median(v)),
                    "min": rnd(min(v)),
                    "max": rnd(max(v)),
                } for k, v in sorted(usable.items())
            },
        }
        if len(usable) < 2:
            entry["status"] = "skipped"
            entry["reason"] = "fewer than two groups with n>=2 after missing-value deletion"
            by_numeric[col] = entry
            uncertainties.append({"topic": f"group_test_skipped:{col}",
                                  "detail": entry["reason"]})
            continue
        if skipped_small:
            anomalies.append({"type": "group_n_lt_2", "severity": "warning",
                              "message": f"Column '{col}': groups {skipped_small} had n<2 and were excluded from tests."})
        labels = sorted(usable.keys())
        ordered_groups = {k: usable[k] for k in labels}
        assumptions = _assumptions(ordered_groups)
        entry["assumption_checks"] = assumptions
        k = len(ordered_groups)
        if k == 2:
            two = _two_group_primary(ordered_groups, assumptions)
            entry["tests"] = {"welch_t": two["welch_t"], "student_t": two["student_t"],
                              "mann_whitney_u": two["mann_whitney_u"]}
            entry["method_selected"] = two["method_selected"]
            entry["selection_rule"] = two["selection_rule"]
            entry["selected_p_value"] = two["selected_p_value"]
            entry['group_order']=labels
            entry['effect_sizes']=dict(two['effect_sizes'])
            if two['method_selected']=='mann_whitney_u':
                entry['effect_sizes']['rank_biserial']=two['mann_whitney_u'].get('rank_biserial')
            entry["mean_difference"] = two["mean_difference"]
            primary_p = two["selected_p_value"]
            primary_method = two["method_selected"]
        else:
            anova = st.one_way_anova(list(ordered_groups.values()))
            welch_a = st.welch_anova(list(ordered_groups.values()))
            kw = st.kruskal_wallis(list(ordered_groups.values()))
            normal_flag = assumptions["normal_flag"]
            min_n = assumptions["min_group_n"]
            if normal_flag is False or min_n < 8:
                selected = "kruskal_wallis"
                primary_p = kw.get("p_value")
                rule = ("Kruskal-Wallis selected because normality was rejected or a group has n<8; "
                        "ANOVA and Welch ANOVA reported as sensitivity analyses.")
            elif assumptions["variance_homogeneous"] is False:
                selected = "welch_anova"
                primary_p = welch_a.get("p_value")
                rule = "Welch ANOVA selected because Brown-Forsythe Levene test rejects equal variances."
            else:
                selected = "one_way_anova"
                primary_p = anova.get("p_value")
                rule = "One-way ANOVA selected because normality and variance homogeneity were not rejected."
            pairs = []
            for i in range(k):
                for j in range(i + 1, k):
                    la, lb = labels[i], labels[j]
                    xa, xb = ordered_groups[la], ordered_groups[lb]
                    w = st.welch_t(xa, xb)
                    mw = st.mann_whitney_u(xa, xb)
                    eff = st.effect_sizes(xa, xb)
                    pair_normal = assumptions["normal_flag"]
                    pair_method = "mann_whitney_u" if selected == "kruskal_wallis" else "welch_t"
                    pairs.append({
                        "group_a": la, "group_b": lb,
                        "n_a": len(xa), "n_b": len(xb),
                        "mean_a": rnd(st.mean(xa)), "mean_b": rnd(st.mean(xb)),
                        "mean_diff_a_minus_b": rnd(st.mean(xa) - st.mean(xb)),
                        "welch_t": w, "mann_whitney_u": mw,
                        "effect_sizes": eff,
                        "method_selected": pair_method,
                        "selected_p_value": w.get("p_value") if pair_method == "welch_t" else mw.get("p_value"),
                    })
            # Holm within the pairwise family for both tests
            w_adj = st.holm_bonferroni([p["welch_t"].get("p_value") for p in pairs])
            mw_adj = st.holm_bonferroni([p["mann_whitney_u"].get("p_value") for p in pairs])
            for p, wa, ma in zip(pairs, w_adj, mw_adj):
                p["welch_t_p_holm"] = wa
                p["mann_whitney_p_holm"] = ma
                p["selected_p_holm_within_family"] = wa if p["method_selected"] == "welch_t" else ma
            entry["tests"] = {"one_way_anova": anova, "welch_anova": welch_a,
                              "kruskal_wallis": kw}
            entry["method_selected"] = selected
            entry["selection_rule"] = rule
            entry["selected_p_value"] = primary_p
            entry["effect_sizes"] = {
                "eta_squared": anova.get("eta_squared"),
                "omega_squared": anova.get("omega_squared"),
                "epsilon_squared": kw.get("epsilon_squared"),
            }
            entry["pairwise"] = pairs
            entry["pairwise_multiple_testing"] = (
                "Holm-Bonferroni applied within each numeric variable's pairwise family; "
                "selected_p_holm_within_family reported.")
            primary_method = selected
        entry["selected_test"] = primary_method
        entry['status']='ok' if primary_p is not None else 'skipped'
        if primary_p is None:
            entry['reason']='Primary statistic undefined; check ties, sample sizes and group dispersion.'
            uncertainties.append({'topic':'group_test_skipped:'+col,'detail':entry['reason']})
        by_numeric[col] = entry
        if primary_p is not None:
            primary_ps.append((col, primary_p))
            primary_vars.append(col)
    # Cross-variable Holm correction for primary test p-values
    if primary_vars:
        adjusted = st.holm_bonferroni([p for _, p in primary_ps])
        for col, p_adj in zip(primary_vars, adjusted):
            by_numeric[col]["p_holm_across_variables"] = p_adj
    group_counts = [{"group": str(k), "n": int(v), "proportion": rnd(v / max(1, len(labels_all)))}
                    for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0])))]
    return {
        "group_column": group_col,
        "n_levels": len(counts),
        "group_counts": group_counts,
        "by_numeric": by_numeric,
        "multiple_testing": (
            "Primary p-values across numeric variables are Holm-adjusted in p_holm_across_variables. "
            "Pairwise tests within a variable are Holm-adjusted in selected_p_holm_within_family."
        ),
        "inference_caveat": "Group comparisons are observational associations, not causal effects.",
    }


def analyze_correlations(numeric_data, numeric_columns):
    usable = [c for c in numeric_columns if len(set(v for v in numeric_data.get(c, []) if v is not None)) > 1]
    skipped = [c for c in numeric_columns if c not in usable]
    if len(usable) < 2:
        return {"status": "skipped", "reason": "fewer than two non-constant numeric columns",
                "numeric_columns": usable, "excluded_constant_columns": skipped}
    corr = st.correlation_matrix(usable, numeric_data)
    # Sort pair lists for reproducibility and reporting
    pairs = corr["pairs"]
    ranked = sorted(
        [p for p in pairs if p["pearson_r"] is not None],
        key=lambda p: (-abs(p["pearson_r"]), p["x"], p["y"]))
    significant = [p for p in ranked if p.get("pearson_p_holm") is not None and p["pearson_p_holm"] < 0.05]
    return {
        "status": "ok",
        "method": "pairwise-complete Pearson r and Spearman rho; Holm-Bonferroni across all Pearson pairs",
        "numeric_columns": usable,
        "excluded_constant_columns": skipped,
        "n_pairs": len(pairs),
        "matrix_r": corr["matrix_r"],
        "pairs_ranked": ranked,
        "significant_pairs_holm_0.05": significant,
        "caveat": "Correlation is not causation; Pearson r is sensitive to outliers and non-linearity. Spearman rho is provided as a rank-based sensitivity check.",
    }


def analyze_regression(clean_rows, numeric_data, schema, target_col, group_col, anomalies, uncertainties):
    """OLS for a numeric target. Returns dict or None."""
    numeric_cols = [c for c in schema["numeric_columns"] if c != target_col and c != group_col]
    # exclude constant predictors
    predictors = [c for c in numeric_cols
                  if len(set(v for v in numeric_data.get(c, []) if v is not None)) > 1]
    excluded_const = [c for c in numeric_cols if c not in predictors]
    if not predictors:
        return {
            "status": "skipped", "target": target_col,
            "reason": "no non-constant numeric predictors remain after excluding target/group/identifier columns",
            "excluded_constant_predictors": excluded_const,
        }
    n_total = len(clean_rows)
    X, y = [], []
    for i in range(n_total):
        row = [numeric_data.get(c, [None] * n_total)[i] for c in predictors]
        tv = numeric_data.get(target_col, [None] * n_total)[i]
        if tv is None or any(v is None for v in row):
            continue
        X.append(row)
        y.append(tv)
    n_used = len(y)
    n_excluded = n_total - n_used
    if n_used < 4 or n_used <= len(predictors) + 1:
        reason = (f"only {n_used} complete cases for {len(predictors)} predictors; "
                  f"need n > predictors + 1 and n >= 4")
        uncertainties.append({"topic": "regression_skipped", "detail": reason})
        return {
            "status": "skipped", "target": target_col, "predictors": predictors,
            "n_total_rows": n_total, "n_complete_cases": n_used,
            "n_excluded_missing": n_excluded, "reason": reason,
            "excluded_constant_predictors": excluded_const,
        }
    res = st.ols_regression(predictors, X, y)
    res.update({
        "target": target_col,
        "n_total_rows": n_total,
        "n_complete_cases": n_used,
        "n_excluded_missing": n_excluded,
        "excluded_constant_predictors": excluded_const,
        "missing_handling": "listwise deletion across target and all predictors; n_excluded_missing is recorded",
    })
    if res.get("status") == "ok":
        vif = res.get("vif") or {}
        high_vif = {k: v for k, v in vif.items() if v is not None and v > 10}
        if high_vif:
            anomalies.append({"type": "multicollinearity_high_vif", "severity": "warning",
                              "message": f"VIF > 10 for predictors {sorted(high_vif)}; coefficient estimates may be unstable."})
            uncertainties.append({"topic": "multicollinearity",
                                  "detail": f"VIF > 10 for {sorted(high_vif)}; interpret individual coefficients cautiously."})
        if res.get("holdout"):
            uncertainties.append({"topic": "holdout_illustrative",
                                  "detail": "Holdout metrics come from a single deterministic 80/20 split; they are illustrative, not a validated generalization estimate."})
    return res


def analyze_classification(clean_rows, numeric_data, categorical_data, schema, target_col, config, intent, uncertainties):
    if not target_col:
        return None
    features = [c for c in schema["numeric_columns"] if c != target_col
                and len(set(v for v in numeric_data.get(c, []) if v is not None)) > 1]
    labels_all = categorical_data.get(target_col)
    if labels_all is None:
        return None
    n_total = len(clean_rows)
    X, y = [], []
    for i in range(n_total):
        lab = labels_all[i]
        row = [numeric_data.get(c, [None] * n_total)[i] for c in features]
        if lab is None or any(v is None for v in row):
            continue
        X.append(row)
        y.append(str(lab))
    n_used = len(y)
    if n_used < 10 or len(set(y)) < 2 or not features:
        reason = "classification needs >=10 complete rows, >=2 classes and >=1 non-constant numeric feature"
        return {"status": "skipped", "target": target_col, "reason": reason,
                "n_complete_cases": n_used, "features": features}
    k = int(config.get("knn_k", 5))
    res = st.knn_classify(features, X, y, k=k)
    res.update({
        "target": target_col, "n_total_rows": n_total, "n_complete_cases": n_used,
        "n_excluded_missing": n_total - n_used,
        "missing_handling": "listwise deletion across features and target",
    })
    uncertainties.append({
        "topic": "classification_baseline",
        "detail": "k-NN is a simple baseline on one deterministic split; accuracy is not a benchmark score and does not establish deployment readiness.",
    })
    return res


def build_figures(dataset_name, schema, clean, numeric_data, categorical_data, selected,
                  group_results, corr_results, regression, classification,
                  config, out_dir, figures_list, anomalies):
    """Create SVG figures with documented selection rationale. Returns list of metadata."""
    fig_dir = out_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    figures = []
    columns = [p["name"] for p in schema["columns"]]
    n_rows = len(clean["rows"])

    def save(fname, svg_text, meta):
        if not svg_text:
            return
        path = fig_dir / fname
        path.write_text(svg_text, encoding="utf-8")
        rel = f"figures/{fname}"
        meta = dict(meta)
        meta["path"] = rel
        meta["n"] = meta.get("n", n_rows)
        meta["bytes"] = len(svg_text.encode("utf-8"))
        figures.append(meta)

    # 1. Missingness bar chart
    missing_counts = {c: sum(1 for r in clean["rows"] if r.get(c) is None) for c in columns}
    total_missing = sum(missing_counts.values())
    if total_missing > 0:
        ordered = sorted(columns, key=lambda c: (-missing_counts[c], c))
        svg_text = svg.bar_chart(
            ordered, [missing_counts[c] for c in ordered],
            title="Missing cells by column (after duplicate removal)",
            x_label="column", y_label="missing cells",
            subtitle=f"Total missing cells={total_missing}; rows={n_rows}; no silent imputation.")
        save("missingness.svg", svg_text, {
            "id": "fig_missingness", "type": "bar_chart",
            "title": "Missing cells by column",
            "why": "Missingness is count data by category; a bar chart shows which fields are incomplete without hiding zeros.",
            "selection_rule": "Always emitted when at least one missing cell remains after cleaning.",
            "encoding": {"x": "column name", "y": "missing cell count", "values_labeled": True},
            "data_source": "cleaned table missing counts",
            "data_summary": {"missing_by_column": missing_counts, "total_missing": total_missing},
        })

    # 2. Numeric distributions histogram panel
    numeric_cols = [c for c in schema["numeric_columns"] if c in numeric_data]
    if numeric_cols:
        selected_cols = numeric_cols[:6]
        if len(numeric_cols) > 6:
            anomalies.append({"type": "figure_variables_truncated", "severity": "info",
                              "message": f"Distribution figure shows the first 6 of {len(numeric_cols)} numeric columns; full descriptives are in result.json."})
        series = []
        meta_cols = []
        for c in selected_cols:
            p = next((p for p in schema["columns"] if p["name"] == c), {})
            vals = [v for v in numeric_data[c] if v is not None]
            series.append((c, vals, p.get("unit")))
            d = st.describe(vals)
            meta_cols.append({"column": c, "n": len(vals), "mean": d["mean"], "median": d["median"],
                              "sd": d["sd"], "unit": p.get("unit")})
        svg_text = svg.histogram_panel(
            series, title="Numeric distributions (small multiples)",
            subtitle=f"Histograms with equal-width bins; n = non-missing observations per variable; dataset={dataset_name}")
        save("numeric_distributions.svg", svg_text, {
            "id": "fig_distributions", "type": "histogram_panel",
            "title": "Numeric distributions",
            "why": "Histograms reveal shape, skew and multi-modality before choosing parametric tests.",
            "selection_rule": f"First {len(selected_cols)} numeric columns in header order; capped at 6 panels for legibility.",
            "encoding": {"x": "value (bins equal width within panel)", "y": "count", "annotation": "mean and median per panel"},
            "data_source": "cleaned numeric columns (missing excluded per panel)",
            "data_summary": {"panels": meta_cols, "columns_shown": selected_cols,
                             "columns_omitted": numeric_cols[6:]},
        })

    # 3. Group category counts
    group_col = selected.get("group_column")
    if group_col:
        labels = [v for v in categorical_data.get(group_col, []) if v is not None]
        counts = Counter(labels)
        ordered = sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0])))
        svg_text = svg.bar_chart(
            [k for k, _ in ordered], [v for _, v in ordered],
            title=f"Group sizes: {group_col}",
            x_label=group_col, y_label="row count",
            subtitle=f"n={len(labels)} rows with non-missing group label; bars are raw counts.")
        save(f"group_counts_{safe_filename(group_col)}.svg", svg_text, {
            "id": "fig_group_counts", "type": "bar_chart",
            "title": f"Group sizes for {group_col}",
            "why": "Shows group balance directly; imbalanced groups affect inference and chart interpretation.",
            "selection_rule": "Emitted when a grouping column is analysed.",
            "encoding": {"x": "group label", "y": "row count", "values_labeled": True},
            "data_source": "cleaned group column",
            "data_summary": {"group_column": group_col, "counts": {str(k): int(v) for k, v in ordered},
                             "n_non_missing": len(labels)},
        })

    # 4. Group comparison boxplots for top numeric columns
    if group_col and group_results and group_results.get("by_numeric"):
        ranked = []
        for col, entry in group_results["by_numeric"].items():
            p = entry.get("selected_p_value")
            es = entry.get("effect_sizes") or {}
            effect = es.get("hedges_g") or es.get("eta_squared") or es.get("epsilon_squared") or 0.0
            ranked.append((p if p is not None else 2.0, -abs(float(effect or 0.0)), col))
        ranked.sort()
        chosen = [c for _, _, c in ranked[:3]]
        for col in chosen:
            entry = group_results["by_numeric"][col]
            if entry.get("status") != "ok":
                continue
            groups = {}
            for lab, v in zip(categorical_data.get(group_col, []), numeric_data.get(col, [])):
                if lab is None or v is None:
                    continue
                groups.setdefault(_cat_label(lab), []).append(v)
            groups = {k: v for k, v in sorted(groups.items()) if v}
            if len(groups) < 2:
                continue
            p = next((p for p in schema["columns"] if p["name"] == col), {})
            svg_text = svg.boxplot_comparison(
                groups, col, unit=p.get("unit"),
                title=f"{col} by {group_col}",
                subtitle=(f"n={sum(len(v) for v in groups.values())} observations; "
                          f"selected test={entry.get('selected_test')}, p={entry.get('selected_p_value')}; "
                          f"box=IQR, whiskers=1.5*IQR, all points shown."))
            save(f"group_box_{safe_filename(col)}.svg", svg_text, {
                "id": f"fig_group_box_{safe_filename(col)}",
                "type": "boxplot_comparison",
                "title": f"{col} by {group_col}",
                "why": "Box-plus-point plot shows group medians, spread, outliers and sample sizes without reducing groups to bars.",
                "selection_rule": "Up to the 3 numeric columns with the smallest primary group-test p-values; selected p drives display order, not truth.",
                "encoding": {"x": "group", "y": col, "marks": "box Q1-Q3, median line, 1.5*IQR whiskers, all observations"},
                "data_source": "cleaned table, non-missing pairs only",
                "data_summary": {"column": col, "group_column": group_col,
                                 "group_n": {k: len(v) for k, v in groups.items()},
                                 "selected_test": entry.get("selected_test"),
                                 "p_value": entry.get("selected_p_value"),
                                 "p_holm_across_variables": entry.get("p_holm_across_variables")},
            })

    # 5. Correlation heatmap
    if corr_results and corr_results.get("status") == "ok":
        names = corr_results["numeric_columns"]
        matrix = corr_results["matrix_r"]
        # Limit heatmap to <=12 variables chosen by strongest max |r|, keep target first
        if len(names) > 12:
            idx_map = {n: i for i, n in enumerate(names)}
            strength = {}
            for i, n in enumerate(names):
                vals = [abs(matrix[i][j]) for j in range(len(names)) if i != j and matrix[i][j] is not None]
                strength[n] = max(vals) if vals else 0.0
            chosen = sorted(names, key=lambda n: (-strength[n], n))[:12]
            if selected.get("target_column") in names and selected["target_column"] not in chosen:
                chosen = chosen[:11] + [selected["target_column"]]
            order = [n for n in names if n in chosen]
            sub_matrix = [[matrix[names.index(a)][names.index(b)] for b in order] for a in order]
            shown = order
            rule = "Top 12 variables by maximum |Pearson r| (target retained); full matrix is in result.json."
        else:
            shown = names
            sub_matrix = matrix
            rule = "All non-constant numeric variables (<=12)."
        svg_text = svg.correlation_heatmap(shown, sub_matrix)
        save("correlation_heatmap.svg", svg_text, {
            "id": "fig_correlation_heatmap", "type": "correlation_heatmap",
            "title": "Pearson correlation heatmap",
            "why": "A matrix heatmap is appropriate for pairwise numeric association across many variable pairs; colored cells show sign and magnitude.",
            "selection_rule": rule,
            "encoding": {"x": "variable", "y": "variable", "color": "blue positive / red negative, intensity=|r|", "label": "Pearson r"},
            "data_source": "cleaned numeric columns, pairwise-complete observations",
            "data_summary": {"variables": shown, "matrix_r": sub_matrix,
                             "n_pairwise_median": _median_n(corr_results.get("pairs_ranked", []))},
        })
        # 6. Top correlation scatter
        ranked = corr_results.get("pairs_ranked") or []
        if ranked:
            top = ranked[0]
            a, b = top["x"], top["y"]
            xs, ys = numeric_data.get(a, []), numeric_data.get(b, [])
            clean_pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
            if len(clean_pairs) >= 3:
                svg_text = svg.scatter_with_fit(
                    [p[0] for p in clean_pairs], [p[1] for p in clean_pairs],
                    a, b, r=top.get("pearson_r"), n=len(clean_pairs),
                    title=f"Strongest numeric association: {b} vs {a}")
                save("correlation_scatter.svg", svg_text, {
                    "id": "fig_correlation_scatter", "type": "scatter_with_fit",
                    "title": f"{b} vs {a}",
                    "why": "Scatter with fitted line checks whether a strong correlation is linear and whether outliers drive it.",
                    "selection_rule": "Pair with largest |Pearson r| among non-constant numeric columns (n>=3).",
                    "encoding": {"x": a, "y": b, "marks": "points and dashed OLS line"},
                    "data_source": "cleaned numeric pair, pairwise-complete observations",
                    "data_summary": {"x": a, "y": b, "n": len(clean_pairs),
                                     "pearson_r": top.get("pearson_r"),
                                     "pearson_p_holm": top.get("pearson_p_holm"),
                                     "spearman_rho": top.get("spearman_rho")},
                })

    # 7. Regression diagnostics
    if regression and regression.get("status") == "ok" and regression.get("predictions"):
        y_vals = _response_values(clean["rows"], numeric_data, regression)
        svg_text = svg.regression_diagnostics(
            y_vals, regression["predictions"], regression["residuals"], regression["target"],
            title=f"Regression diagnostics: {regression['target']}")
        save("regression_diagnostics.svg", svg_text, {
            "id": "fig_regression_diagnostics", "type": "regression_diagnostics",
            "title": f"Regression diagnostics for {regression['target']}",
            "why": "Observed-vs-predicted checks calibration and residual-vs-predicted checks systematic error; both are required to judge OLS adequacy.",
            "selection_rule": "Emitted only when OLS regression completed with status ok.",
            "encoding": {"left": "observed vs predicted with 1:1 line", "right": "residual vs predicted with zero line"},
            "data_source": "complete-case rows used by the OLS model",
            "data_summary": {"target": regression["target"], "n": regression["n"],
                             "r_squared": regression.get("r_squared"),
                             "rmse": regression.get("rmse"),
                             "n_predictors": regression.get("n_predictors")},
        })
    return figures


def _median_n(pairs):
    ns = sorted(p["n"] for p in pairs if p.get("n") is not None)
    if not ns:
        return None
    return ns[len(ns) // 2]


def _response_values(clean_rows, numeric_data, regression):
    """Reconstruct response vector in the same complete-case order as OLS."""
    predictors = regression.get("predictors") or []
    target = regression.get("target")
    vals = numeric_data.get(target) or []
    pred_data = [numeric_data.get(c, [None] * len(vals)) for c in predictors]
    out = []
    for i in range(len(clean_rows)):
        tv = vals[i] if i < len(vals) else None
        if tv is None:
            continue
        if any(j >= len(col) or col[j] is None for col in pred_data for j in [i]):
            continue
        out.append(tv)
    return out


def analyze_dataset(clean, schema, selected, config, anomalies, uncertainties):
    """Runs descriptive, group, correlation, regression, classification analyses."""
    rows = clean["rows"]
    columns = [p["name"] for p in schema["columns"]]
    profiles = {p["name"]: p for p in schema["columns"]}
    numeric_data = {}
    for p in schema["columns"]:
        if p["role"] == "numeric":
            numeric_data[p["name"]] = [
                (r.get(p["name"]) if isinstance(r.get(p["name"]), (int, float))
                 and not isinstance(r.get(p["name"]), bool) else None)
                for r in rows]
    categorical_data = {}
    for p in schema["columns"]:
        if p["role"] == "categorical":
            categorical_data[p["name"]] = [
                None if r.get(p["name"]) is None else _cat_label(r.get(p["name"])) for r in rows]

    # Descriptive statistics
    descriptive = {}
    for p in schema["columns"]:
        col = p["name"]
        entry = {"role": p["role"], "unit": p.get("unit"), "n_total": len(rows),
                 "n_missing": sum(1 for r in rows if r.get(col) is None),
                 "dictionary_description": p.get("description")}
        if p["role"] == "numeric":
            vals = [v for v in numeric_data.get(col, []) if v is not None]
            entry.update(st.describe(vals))
            entry["outliers"] = {
                k: v for k, v in (clean["outlier_report"].get(col) or {}).items()
                if k != "sensitivity_describe_without_flagged"
            }
            entry["without_flagged_outliers"] = (
                (clean["outlier_report"].get(col) or {}).get("sensitivity_describe_without_flagged") or {})
        elif p["role"] == "constant":
            vals = [str(v) for v in p.get("distinct_sample", [])]
            entry["constant_value"] = vals[0] if vals else None
            entry["n_informative"] = 0
            numeric_vals = [v for v in numeric_data.get(col, []) if v is not None]
            if numeric_vals:
                entry.update(st.describe(numeric_vals))
            else:
                entry["n"] = sum(1 for r in rows if r.get(col) is not None)
                entry["n_non_missing"] = entry["n"]
        elif p["role"] == "categorical":
            vals = [v for v in categorical_data.get(col, []) if v is not None]
            cnt = Counter(vals)
            ordered = sorted(cnt.items(), key=lambda kv: (-kv[1], str(kv[0])))
            entry["frequencies"] = [
                {"value": k, "count": v, "proportion": rnd(v / max(1, len(vals)))}
                for k, v in ordered]
            entry["n_categories"] = len(cnt)
            entry["mode"] = ordered[0][0] if ordered else None
        else:
            vals = [r.get(col) for r in rows if r.get(col) is not None]
            entry["n_non_missing"] = len(vals)
            entry["examples"] = [str(v)[:60] for v in vals[:3]]
        descriptive[col] = entry

    # Group comparisons
    group_results = analyze_group_comparisons(
        rows, numeric_data, schema["numeric_columns"], selected.get("group_column"),
        categorical_data, anomalies=anomalies, uncertainties=uncertainties)

    # Categorical associations (chi-square) among categorical columns
    cat_assoc = None
    cat_cols = schema["categorical_columns"]
    if len(cat_cols) >= 2:
        tests = []
        for i in range(len(cat_cols)):
            for j in range(i + 1, len(cat_cols)):
                a, b = cat_cols[i], cat_cols[j]
                pairs = [(x, y) for x, y in zip(categorical_data.get(a, []), categorical_data.get(b, []))
                         if x is not None and y is not None]
                if len(pairs) < 4:
                    continue
                row_labels = sorted(set(p[0] for p in pairs))
                col_labels = sorted(set(p[1] for p in pairs))
                if len(row_labels) > 20 or len(col_labels) > 20 or len(row_labels) < 2 or len(col_labels) < 2:
                    tests.append({"var_a": a, "var_b": b, "status": "skipped",
                                  "reason": "too many or too few categories (>20 or <2)"})
                    continue
                table = [[sum(1 for x, y in pairs if x == ra and y == cb) for cb in col_labels]
                         for ra in row_labels]
                res = st.chi_square_independence(table, row_labels, col_labels)
                tests.append({"var_a": a, "var_b": b, "n": len(pairs), **res})
        ps = [t.get("p_value") for t in tests if t.get("p_value") is not None]
        adj_iter = iter(st.holm_bonferroni(ps))
        for t in tests:
            if t.get("p_value") is not None:
                t["p_value_holm"] = next(adj_iter)
        cat_assoc = {"tests": tests, "multiple_testing": "Holm-Bonferroni across categorical pairs"}

    # Correlations
    corr_results = analyze_correlations(numeric_data, schema["numeric_columns"])

    # Regression
    regression = None
    target = selected.get("target_column")
    intent = selected.get("intent") or {}
    target_source = str(selected.get("target_source") or "")
    if target and target in numeric_data and (
            intent.get("regression") or config.get("regression") or config.get("target")
            or target_source in {"case_hint", "config"} or target_source.startswith("task_phrase")):
        regression = analyze_regression(rows, numeric_data, schema, target,
                                        selected.get("group_column"), anomalies, uncertainties)
    classification = None
    classify_target = None
    if target and target in categorical_data:
        classify_target = target
    elif selected.get("group_column") in categorical_data:
        classify_target = selected.get("group_column")
    if classify_target and (intent.get("classification") or config.get("classify")):
        classification = analyze_classification(rows, numeric_data, categorical_data, schema,
                                                classify_target, config, intent, uncertainties)

    return {
        "numeric_data": numeric_data,
        "categorical_data": categorical_data,
        "descriptive": descriptive,
        "group_comparisons": group_results,
        "categorical_associations": cat_assoc,
        "correlations": corr_results,
        "regression": regression,
        "classification": classification,
    }
