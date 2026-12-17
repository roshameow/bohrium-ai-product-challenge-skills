#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""render.py -- REPORT.md for humans, plus the citation index.

The report is a rendering of ``result.json``; it adds no number that is not in
the JSON and cites every finding with file/sheet/rows/column so the two documents
can be checked against each other.
"""

from __future__ import annotations

import metrics as M


def _loc(pointer):
    if not pointer:
        return "(no pointer)"
    parts = [str(pointer.get("file", "?"))]
    if pointer.get("sheet"):
        parts.append("sheet %s" % pointer["sheet"])
    rows = pointer.get("rows")
    if rows:
        parts.append("rows %s-%s" % (rows[0], rows[1]) if rows[0] != rows[1] else "row %s" % rows[0])
    if pointer.get("column"):
        parts.append("col %r" % pointer["column"])
    return " ".join(parts)


OBSERVE_KEYS = ["feature", "value", "cohort_median", "cohort_robust_sigma", "unit",
                "repeat_count", "fraction_of_points", "maximum", "declared_max",
                "feature", "best", "worst", "spread", "mean_within_level_sd",
                "factor", "value_a", "value_b", "missing_rows", "total_rows",
                "duplicate_rows", "violations", "replicates_per_cell", "declared_bounds",
                "value_before", "value_after", "ratio"]


def _observed_text(item, digits=4):
    """A short, readable statement of what was measured, never a truncated dict."""
    obs = item.get("observed") or {}
    unit = (item.get("deviation") or {}).get("unit") or obs.get("unit")
    parts = []
    for key in ("feature", "value", "cohort_median", "cohort_robust_sigma"):
        if key in obs and obs[key] is not None:
            v = obs[key]
            if isinstance(v, (int, float)) and key != "feature":
                parts.append("%s=%s" % (key, _v(v, unit, digits)))
            elif key == "feature":
                parts.append(str(v))
    for key in ("repeat_count", "fraction_of_points", "maximum", "declared_max",
                "missing_rows", "total_rows", "duplicate_rows", "violations",
                "replicates_per_cell", "value_before", "value_after", "ratio",
                "factor", "spread", "mean_within_level_sd"):
        if key in obs and obs[key] is not None:
            v = obs[key]
            parts.append("%s=%s" % (key, _v(v, unit, digits) if isinstance(v, (int, float))
                                    else str(v)))
    if "best" in obs and isinstance(obs["best"], dict):
        parts.append("best=%s@%s" % (_v(obs["best"].get("mean"), unit, digits),
                                     obs["best"].get("level")))
    if "worst" in obs and isinstance(obs["worst"], dict):
        parts.append("worst=%s@%s" % (_v(obs["worst"].get("mean"), unit, digits),
                                      obs["worst"].get("level")))
    if "declared_bounds" in obs:
        parts.append("bounds=%s" % (obs["declared_bounds"],))
    if not parts:
        text = str(obs)
        return text[:90] + ("..." if len(text) > 90 else "")
    return "; ".join(parts)


def _v(value, unit=None, digits=4):
    if value is None:
        return "n/a"
    return M.fmt_value(value, digits, unit)


def render_report(result, cfg):
    d = cfg["digits"]
    sig = d["significant_figures"]
    md = []
    A = md.append
    five = result["_five"]
    A("# Experimental-result interpretation")
    A("")
    A("| | |")
    A("|---|---|")
    A("| case | `%s` |" % result.get("case_id"))
    A("| status | **%s** |" % result["status"]["state"])
    for r in result["status"]["reasons"]:
        A("| reason | %s |" % r.replace("|", "/"))
    A("| inputs | %d table(s) from %d file(s) |"
      % (len(result["input_identity"]["tables"]), len(result["input_identity"]["files"])))
    A("| thresholds | `config/thresholds.json` (schema %s) |" % cfg["schema_version"])
    A("")

    A("## 1. Quantitative summary")
    A("")
    q = result["quantitative_summary"]
    if q["items"]:
        A("| response | unit | n | where | value | sd | change vs first | what it is | evidence |")
        A("|---|---|---|---|---|---|---|---|---|")
        for it in q["items"]:
            value = it.get("endpoint") if it.get("endpoint") is not None else it.get("mean")
            where = it.get("cell") or it.get("level") or ("cohort of %s" % it.get("n"))
            change = (M.fmt_num(100 * it["relative_change"], d["relative_change_digits"]) + "%"
                      if it.get("relative_change") is not None else "n/a")
            A("| %s | %s | %d | %s | %s | %s | %s | %s | %s |"
              % (it["response"], it.get("unit") or "not declared", it["n"], where,
                 _v(value, it.get("unit"), sig), _v(it.get("sd"), it.get("unit"), sig),
                 change, it.get("aggregation", it.get("fit_label", "-")),
                 _loc(it.get("pointer"))))
        A("")
        A("Significant figures: %d; measured resolutions: %s"
          % (sig, ", ".join("%s -> %s decimal(s)" % (k, v)
                            for k, v in sorted(q["measured_resolution"].items())) or "not measurable"))
    else:
        A("No response column was identified: %s." % "; ".join(q.get("reasons") or []))
    A("")

    A("## 2. Trend statements")
    A("")
    t = five["trend"]
    if t["items"]:
        for tr in t["items"]:
            A("- **%s** (%s): %s, %s over %s; interval %s; %s. Fit: %s. Evidence: %s"
              % (tr["response"], tr["scope"], tr["direction"], tr["change_text"],
                 tr["interval_text"], tr["interval"], tr["shape_text"],
                 tr.get("fit_method", "-"), _loc(tr.get("pointer"))))
            for extra in tr.get("notes", []):
                A("  - %s" % extra)
    else:
        A("No trend could be established: %s." % "; ".join(t.get("reasons") or []))
    A("")

    A("## 3. Anomalies")
    A("")
    a = five["anomalies"]
    if a["items"]:
        A("| id | rule | severity | finding | observed | deviation | threshold | object | verdict |")
        A("|---|---|---|---|---|---|---|---|---|")
        for it in a["items"]:
            dev = it.get("deviation") or {}
            dev_text = []
            if dev.get("robust_z") is not None:
                dev_text.append("z=%.2f" % dev["robust_z"])
            if dev.get("absolute_delta") is not None:
                dev_text.append("Δ=%s" % _v(dev["absolute_delta"], dev.get("unit"), sig))
            if dev.get("percent_of_median") is not None:
                dev_text.append("%.1f%% of median" % dev["percent_of_median"])
            if dev.get("relative_difference") is not None:
                dev_text.append("Δrel=%.3f" % dev["relative_difference"])
            A("| %s | %s %s | %s | %s | %s | %s | %s %s | %s | %s |"
              % (it["id"], it["rule_id"], it["rule"], it["severity"], it["title"],
                 _observed_text(it, sig).replace("|", "/"),
                 ", ".join(dev_text) or "-",
                 it["threshold"]["comparator"], it["threshold"]["value"],
                 _loc((it.get("object") or {}).get("pointer")), it["verdict"]))
        A("")
        A("Rule evaluation log (what was checked, not only what fired):")
        A("")
        A("| rule | checked | flagged | scope |")
        A("|---|---|---|---|")
        for r in result["rule_evaluation_log"]:
            A("| %s %s | %d | %d | %s |" % (r["rule_id"], r["rule"], r["checked"], r["flagged"], r["scope"]))
    else:
        A("No published rule fired. Rules evaluated and the counts checked are in the log "
          "below; the absence of a detected anomaly is not evidence of normality.")
    A("")

    A("## 4. Ranked plausible causes")
    A("")
    c = five["causes"]
    if c["items"]:
        A("| rank | id | plausibility | cause | status | discriminating measurement |")
        A("|---|---|---|---|---|---|")
        for it in c["items"]:
            A("| %d | %s | %.2f | %s | %s | %s |"
              % (it["rank"], it["id"], it["plausibility"], it["statement"],
                 it["status"], it["discriminating_measurement"]["action"][:220]))
        A("")
        for it in c["items"]:
            A("### %s %s (plausibility %.2f, %s)" % (it["id"], it["family"], it["plausibility"], it["status"]))
            A("")
            A("- Cause: %s" % it["statement"])
            A("- Supported by: %s" % (", ".join(it["supporting_anomalies"]) or "no detected anomaly"))
            for ev in it.get("supporting_evidence", []):
                A("  - %s %s -> %s" % (ev["anomaly_id"], ev["rule_id"], _loc(ev.get("pointer"))))
            if it.get("contradicting_evidence"):
                A("- Weakened by: %s" % "; ".join(
                    (x.get("anomaly_id") or "-") + ": " + x["why"]
                    for x in it["contradicting_evidence"]))
            if it.get("missing_requirements"):
                A("- Missing required evidence: %s" % ", ".join(it["missing_requirements"]))
            sb = it.get("score_breakdown") or {}
            if sb.get("support_weight") is not None:
                A("- Score: %.3f = %s x %.2f (support) - %s x %.2f (contradiction) "
                  "- %s x %s (missing requirements) + %s x %.2f (specificity)"
                  % (it["plausibility_raw"],
                     sb.get("weight_support"), sb.get("support_term_capped"),
                     sb.get("weight_contradiction"), sb.get("contradiction_weight"),
                     sb.get("weight_missing_requirement"), sb.get("missing_requirements"),
                     sb.get("weight_specificity"), sb.get("specificity")))
            else:
                A("- Score: %.3f" % it["plausibility_raw"])
            A("- Next measurement: %s" % it["discriminating_measurement"]["action"])
            A("  - supported if: %s" % it["discriminating_measurement"]["expected_if_supported"])
            A("  - refuted if: %s" % it["discriminating_measurement"]["expected_if_refuted"])
            A("  - confound: %s" % it["discriminating_measurement"]["confound_and_residual_ambiguity"])
            A("")
    else:
        A("No candidate cause is supported by the detected evidence; see cannot-determine.")
    A("")

    A("## 5. Re-check steps (executable)")
    A("")
    r = five["recheck"]
    if r["items"]:
        for it in r["items"]:
            A("**%s %s** (~%d min)  " % (it["id"], it["template"], it["est_minutes"]))
            A("%s  " % it["action"])
            A("- target: %s" % "; ".join(_loc(p) for p in it["target"]["pointers"]) or "n/a")
            A("- accept: %s" % it["accept_criterion"])
            A("- if it fails: %s" % it["on_fail"])
        if r.get("skipped_templates"):
            A("")
            A("Not emitted (and why):")
            for s in r["skipped_templates"]:
                A("- %s for %s: %s" % (s["template"], s.get("anomaly_id", "-"), s["reason"]))
    else:
        A("No executable re-check step could be built: %s." % "; ".join(r.get("reasons") or []))
    A("")

    A("## 6. Next experiments")
    A("")
    n = five["next_experiments"]
    if n["items"]:
        for it in n["items"]:
            A("**%s** %s (~%d min)" % (it["id"], it["change"], it["cost"]["minutes"]))
            A("- rationale: %s" % it["rationale"])
            A("- variables: %s" % it["variables"])
            A("- controls: %s" % ", ".join(it["controls"]))
            A("- n: %s" % it["n"])
            A("- discriminates: %s" % it["expected_outcome_discriminates"])
            A("- accept: %s" % it["accept_criterion"])
            A("- risk: %s" % it["risk"])
            A("")
    else:
        A("No follow-up experiment was generated: %s." % "; ".join(n.get("reasons") or []))
    A("")

    A("## 7. Experimental plan, basis and risk, confirmations")
    A("")
    plan = result["experimental_plan"]
    A("- research question: %s" % plan["research_question"])
    A("- testable hypotheses: %s" % ", ".join(h["id"] for h in plan["testable_hypotheses"]) or "none")
    A("- independent variables: %s" % ", ".join(plan["variables"]["independent"]) or "none identified")
    A("- dependent variables: %s" % ", ".join(plan["variables"]["dependent"]) or "none identified")
    A("- controls: %s" % "; ".join(plan["controls"]))
    A("- acceptance criteria: %s" % "; ".join(plan["acceptance_criteria"]))
    A("")
    A("Risks and their mitigation:")
    for rk in result["evidence_and_risks"]["risks"]:
        A("- **%s** -- %s -> %s" % (rk["risk"], rk["why"], rk["mitigation"]))
    A("")
    A("Items requiring confirmation before any action (not asserted as executable):")
    for cf in result["confirmations"]:
        A("- [%s] %s" % (cf["type"], cf["item"]))
    A("")

    A("## 8. Cannot determine (honest unknowns)")
    A("")
    for it in result["cannot_determine"]:
        A("- **%s**" % it["question"])
        A("  - why not: %s" % it["why_not_determinable"])
        A("  - missing: %s" % it["missing_evidence"])
        A("  - would be resolved by: %s (~%d min)" % (it["resolution_measurement"],
                                                     it["minimal_cost_minutes"]))
    A("")

    A("## Inputs and sources")
    A("")
    A("| table | file | sheet | rows | columns | unit conflicts |")
    A("|---|---|---|---|---|---|")
    for t in result["input_identity"]["tables"]:
        A("| %s | %s | %s | %d | %d | %s |"
          % (t["name"], t["file"], t.get("sheet") or "-", t["rows"], t["columns"],
             ", ".join(t.get("unit_conflicts") or []) or "-"))
    A("")
    A("## Environment")
    A("")
    A("```")
    A(result["environment"]["runtime"])
    A(result["environment"]["entry"])
    A("```")
    A("")
    return "\n".join(md) + "\n"
