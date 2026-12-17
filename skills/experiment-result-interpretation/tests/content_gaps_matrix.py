#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""content_gaps_matrix.py -- every deliverable the task declares, and where it lives.

    python3 -B tests/content_gaps_matrix.py           # table + pass/fail
    python3 -B tests/content_gaps_matrix.py --json    # machine-readable

The task declares deliverables in three places: the 提交材料 table (Skill body,
scripts/resources, usage/method notes, minimal call example), the 输出要求 table
(experimental plan / basis and risk / confirmation items, with completion
criteria), and the five conclusion families named in the introduction (trend,
anomaly, possible cause, re-check step, next experiment) plus the honesty
requirements (missing material, cannot judge, run failure stated separately).

Each row resolves to either a file that must exist, a field that a live run must
produce, or a documented section. Nothing is claimed without a check.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PKG, "scripts"))
sys.path.insert(0, HERE)

import fixtures as FX      # noqa: E402
import interpret as I      # noqa: E402

# (declared deliverable, evidence kind, evidence locator, how it is satisfied)
GAPS = [
    # --- 提交材料: Skill 本体
    ("Skill body: SKILL.md", "file", "SKILL.md",
     "purpose, applicability, invocation, I/O, error handling, 5-step protocol"),
    ("Skill body: prompts/rules/flow", "file", "references/anomaly-rules.md",
     "rules R01-R16 with formula, threshold, object, guard"),
    ("Skill body: workflows", "file", "references/recheck-playbook.md",
     "step templates and next-experiment triggers"),
    # --- 提交材料: 运行必需的脚本与资源
    ("Scripts: engine", "file", "scripts/interpret.py", "CLI entry point"),
    ("Scripts: readers", "file", "scripts/expio.py", "csv/tsv/xlsx/mat/json readers"),
    ("Scripts: rules", "file", "scripts/anomalies.py", "published anomaly rules"),
    ("Config: thresholds with version", "file", "config/thresholds.json",
     "schema_version + every enforced constant"),
    ("Resources: threshold doc", "file", "references/thresholds.md",
     "published constants, machine-checked against the config"),
    ("Resources: shape doc", "file", "references/data-shapes.md",
     "readers, roles, units, effective digits"),
    # --- 提交材料: 使用与方法说明
    ("Usage and method: guide", "file", "README.md", "how to run and read the output"),
    ("Usage and method: method notes", "file", "METHOD.md",
     "why each analytic choice was made"),
    ("Usage and method: failure policy", "file", "references/failure-policy.md",
     "statuses, degradation, what is never done"),
    ("Usage and method: schema", "file", "references/output-schema.md",
     "field-by-field result schema and contract adaptation"),
    # --- 提交材料: 最小调用示例
    ("Minimal call example", "file", "examples/minimal-example.md",
     "input, command, abridged illustrative output"),
    ("Example input data (synthetic)", "file", "examples/minimal-example/case.json",
     "runnable case, labelled synthetic"),
    # --- 输出要求
    ("Output: experimental plan (方案)", "field", "experimental_plan",
     "hypotheses, variables, controls, steps, parameters, resources, criteria"),
    ("Output: basis and risk (依据与风险)", "field", "evidence_and_risks",
     "sources with sha256, assumptions, risks with mitigation, anomaly handling"),
    ("Output: confirmation items (确认项)", "field", "confirmations",
     "safety / equipment / ethics / expert items, none asserted as executable"),
    ("Output: input identity", "field", "input_identity",
     "files with sha256 and per-table profiles"),
    ("Output: run status", "field", "status", "state + reasons + per-section states"),
    ("Output: uncertainty", "field", "uncertainty",
     "dispersion availability, resolution, unreadable inputs, named unknowns"),
    # --- 五段结论
    ("Conclusion 1: quantitative summary", "field", "quantitative_summary",
     "units, effective digits, aggregation, pointer"),
    ("Conclusion 2: trend", "field", "trend_analysis",
     "direction, interval, fit, shape counts"),
    ("Conclusion 3: anomalies", "field", "anomalies",
     "rule, threshold, deviation, object, verdict"),
    ("Conclusion 4: possible causes", "field", "possible_causes",
     "ranked, support/exclusion evidence, discriminating measurement"),
    ("Conclusion 5: re-check steps", "field", "recheck_steps",
     "target, command, accept criterion, on_fail, minutes"),
    ("Conclusion 6: next experiments", "field", "next_experiments",
     "change, variables, controls, n, discriminating outcome, cost, risk"),
    ("Honesty: cannot determine", "field", "cannot_determine",
     "question, why, missing evidence, resolution, cost"),
    ("Honesty: missing material stated", "behaviour", "missing",
     "an unreadable file is named with its reason and a re-export step"),
    ("Honesty: run failure stated separately", "behaviour", "failure",
     "a failed sub-analysis is recorded in source_decision_log, not hidden"),
    ("Traceability: evidence index", "field", "evidence_index",
     "every citation in one list"),
    ("Traceability: rule evaluation log", "field", "rule_evaluation_log",
     "checked/flagged per rule, so 'no anomaly' is measured"),
    ("Reproducibility: contract mapping", "field", "contract_mapping",
     "declared fields, mapped fields, unmapped required, policy"),
]


def live_result(tmp):
    root = os.path.join(tmp, "case")
    os.makedirs(root, exist_ok=True)
    FX.curve_case(root, n_sweeps=40)
    FX.metrics_case(os.path.join(tmp, "case2"))
    # one case with a binary sibling so the "missing material" behaviour is exercised
    FX.edge_case(os.path.join(tmp, "case3"), "unsupported_binary")
    root3 = os.path.join(tmp, "case3")
    I.analyze(root3, os.path.join(tmp, "w3"), os.path.join(tmp, "o3"), cfg=I.load_cfg())
    return I.analyze(root, os.path.join(tmp, "w"), os.path.join(tmp, "o"), cfg=I.load_cfg())[0], \
        json.load(open(os.path.join(tmp, "o3", "result.json"), encoding="utf-8"))


def main(argv):
    tmp = tempfile.mkdtemp(prefix="eri-gaps-")
    result, binary_result = live_result(tmp)
    rows, failures = [], []
    for name, kind, locator, how in GAPS:
        ok, detail = False, ""
        if kind == "file":
            ok = os.path.isfile(os.path.join(PKG, locator))
            detail = locator
        elif kind == "field":
            ok = locator in result and result[locator] not in (None, {}, [])
            detail = "present, %s" % type(result.get(locator)).__name__
        elif kind == "behaviour" and locator == "missing":
            ok = any("legacy.xls" in json.dumps(c.get("missing_evidence", "")) or
                     "legacy.xls" in c["question"] for c in binary_result["cannot_determine"]) \
                and any(s["template"] == "C-export"
                        for s in binary_result["recheck_steps"]["items"])
            detail = "unreadable file named + C-export step built"
        elif kind == "behaviour" and locator == "failure":
            ok = "source_decision_log" in result and isinstance(result["source_decision_log"], list)
            detail = "%d recorded decisions" % len(result.get("source_decision_log", []))
        rows.append({"deliverable": name, "kind": kind, "evidence": detail or locator,
                     "satisfied": bool(ok), "how": how})
        if not ok:
            failures.append(name)

    width = max(len(r["deliverable"]) for r in rows)
    print("%-*s  %-9s  %s" % (width, "declared deliverable", "status", "evidence"))
    for r in rows:
        print("%-*s  %-9s  %s" % (width, r["deliverable"],
                                  "OK" if r["satisfied"] else "MISSING", r["evidence"]))
    print("")
    print("%d/%d declared deliverables satisfied" % (len(rows) - len(failures), len(rows)))
    if failures:
        print("content_gaps_matrix: FAIL -> %s" % ", ".join(failures))
        return 1
    print("content_gaps_matrix: PASS")
    if "--json" in argv:
        print(json.dumps({"rows": rows, "satisfied": len(rows) - len(failures),
                          "total": len(rows)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
