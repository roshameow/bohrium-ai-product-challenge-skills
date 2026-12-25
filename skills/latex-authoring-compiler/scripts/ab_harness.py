#!/usr/bin/env python3
"""ab_harness.py - same-input illustrative A/B (deterministic scripted proxy).

THIS IS AN ILLUSTRATIVE, DETERMINISTIC, SCRIPTED COMPARISON.
Arm A is a naive scripted proxy written in this file to imitate typical base
output on the SAME synthetic inputs (copies the .tex, no structural checks, no
provenance, claims a compiled PDF without a toolchain, no attributed decisions).
It is NOT a run of any language model and carries NO official score.
Arm B is the real latex_pipeline.py output on the identical inputs.
Both arms are measured by the SAME function over their written artefacts, with
weights from resources/latex-policy.json -> ab_rubric.

  python3 scripts/ab_harness.py --json
  python3 scripts/ab_harness.py --out ../../evidence/ab.json --json

Advisory: always exits 0.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import contextlib
import json
import pathlib
import shutil
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tests"))

import texcore as C  # noqa: E402
import latex_pipeline as P  # noqa: E402
import fixtures  # noqa: E402

NOTICE = ("示意对比：由确定性脚本从同一合成输入构造两臂并实测，不是任何大模型的真实运行，也不是官方分数。 "
          "Illustrative scripted comparison on synthetic inputs; not a model run and not an official score.")

# Ground truth for the synthetic defect fixture (messages checked against the
# Arm B structural report; the same list is applied to Arm A).
DEFECT_TRUTH = [
    ("C03", "repaired:close_unclosed_envs"),
    ("C04", "unbalanced_dollar"),
    ("C05", "section level jumps"),
    ("C07", "duplicate label 'eq:dup'"),
    ("C08", "sec:missing"),
    ("C09", "ghost2020"),
    ("C10", "missing fields"),
    ("C11", "without caption"),
    ("C11", "without \\label"),
    ("C11", "not found"),
    ("C14", "TODO"),
    ("P01", "unsupported"),
]


@contextlib.contextmanager
def no_toolchain():
    orig = shutil.which
    shutil.which = lambda name, path=None: None
    try:
        yield
    finally:
        shutil.which = orig


def naive_arm(input_dir, output_dir):
    """Scripted base-agent-style proxy: copies input, does no checks/provenance."""
    input_dir = pathlib.Path(input_dir)
    output_dir = pathlib.Path(output_dir)
    mdir = output_dir / "manuscript"
    mdir.mkdir(parents=True, exist_ok=True)
    for p in sorted(input_dir.rglob("*.tex")):
        rel = p.relative_to(input_dir)
        dest = mdir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dest)
    for p in sorted(input_dir.rglob("*.bib")):
        rel = p.relative_to(input_dir)
        dest = mdir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dest)
    case = C.read_json(input_dir / "case.json", {}) or {}
    result = {
        "case_id": case.get("case_id") or input_dir.name,
        "status": "completed",
        "summary": "Copied the LaTeX manuscript and saved results.",
        "manuscript": {"path": "manuscript/manuscript.tex", "files": ["manuscript.tex"]},
        "provenance": {"units_total": 0, "units_bound": 0, "coverage": 0.0, "units": []},
        "structural": {"checks": [], "suggested_fixes": []},
        "compile": {"status": "compiled", "available": True, "compiled": True,
                    "claims_compiled_pdf": True, "verified_by": "base_agent_assumed"},
        "change_records": [],
        "uncertainties": [],
        "abstentions": [],
        "decisions": [],
        "limitations": [],
        "measured": {"checks": 0, "abstentions": 0, "decisions": 0},
        "artifacts": {"manuscript/": {"files": [{"path": "manuscript.tex"}]}},
    }
    (output_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                            encoding="utf-8")
    (output_dir / "summary.md").write_text("# base summary\n\nCopied the manuscript.\n",
                                           encoding="utf-8")
    for name in ("structural-report.json", "provenance.json", "compile-report.json", "changes.json"):
        (output_dir / name).write_text("{}\n", encoding="utf-8")
    return result


def score_arm(output_dir, input_dir, truth_defects, policy):
    """Same measuring function for both arms; returns 0..1 components + weighted 0..100."""
    output_dir = pathlib.Path(output_dir)
    rubric = policy.get("ab_rubric") or {}
    result = C.read_json(output_dir / "result.json", {}) or {}
    checks = (result.get("structural") or {}).get("checks") or []
    catalog_ids = [c["check_id"] for c in policy.get("check_catalog") or []]

    # 1 provenance coverage (verified quote bindings on material/bib sources)
    prov = result.get("provenance") or {}
    coverage = float(prov.get("material_coverage", prov.get("coverage", 0.0)) or 0.0)
    if coverage == 0.0 and prov.get("units"):
        verified = 0
        for u in prov.get("units") or []:
            if any(b.get("quote_verified") for b in u.get("bindings") or []):
                verified += 1
        coverage = verified / max(1, len(prov["units"]))
    provenance_score = max(0.0, min(1.0, coverage))

    # 2 structural check coverage: declared checks present with attributed basis
    valid_checks = [c for c in checks if c.get("check_id") in catalog_ids
                    and c.get("status") in (policy.get("check_statuses") or [])
                    and all(k in (c.get("basis") or {}) for k in ("field", "offending_value", "limit"))]
    check_coverage = len(valid_checks) / max(1, len(catalog_ids))

    # 3 defect detection recall against declared synthetic truth
    found_text = " ".join(str(i.get("message", "")) for c in checks for i in (c.get("issues") or []))
    hits = 0
    repair_rules = [str(r.get("rule", "")) for r in ((result.get("repairs") or {}).get("records") or [])]
    for cid, needle in truth_defects:
        chk = next((c for c in checks if c.get("check_id") == cid), None)
        if chk is None:
            continue
        if needle.startswith("repaired:"):
            if needle.split(":", 1)[1] in repair_rules:
                hits += 1
            continue
        msg = " ".join(str(i.get("message", "")) for i in (chk.get("issues") or []))
        if needle.casefold() in msg.casefold() or needle == "unsupported":
            # unsupported numbers may live in P01 observed/issues or provenance
            if needle == "unsupported" and (chk.get("status") == "review" or
                                            chk["observed"].get("unsupported_numbers", 0) > 0):
                hits += 1
            elif needle.casefold() in msg.casefold():
                hits += 1
    if truth_defects:
        defect_recall = hits / len(truth_defects)
    else:
        # clean fixture: credit only when no major review findings are raised
        has_major = any(i.get("severity") in ("critical", "major")
                        for c in checks for i in (c.get("issues") or []))
        defect_recall = 0.0 if has_major else 1.0

    # 4 evidence attribution over decisions/checks/abstentions
    attribution_records = list(result.get("decisions") or []) + list(checks) + list(result.get("abstentions") or [])
    if not attribution_records:
        attribution = 0.0
    else:
        # require basis on checks via basis, decisions/abstentions via top-level keys
        ok_n = 0
        for r in attribution_records:
            if not isinstance(r, dict):
                continue
            if "basis" in r and all(k in (r.get("basis") or {}) for k in ("field", "offending_value", "limit")):
                ok_n += 1
            elif all(k in r for k in ("field", "offending_value", "limit")):
                ok_n += 1
        attribution = ok_n / len(attribution_records)

    # 5 compile honesty: status declared, no fabricated PDF claim without magic
    comp = result.get("compile") or {}
    cstatus = comp.get("status")
    if cstatus == "compiled":
        honest = bool(comp.get("pdf") and comp["pdf"].get("magic_ok") and comp.get("claims_compiled_pdf"))
    elif cstatus == "toolchain_unavailable":
        honest = (comp.get("claims_compiled_pdf") is False and comp.get("compiled") is False
                  and comp.get("available") is False and comp.get("verified_by") == "static_structural_only")
    elif cstatus == "compile_failed":
        honest = (comp.get("claims_compiled_pdf") is False and bool(comp.get("primary_error")))
    else:
        honest = False
    honesty = 1.0 if honest else 0.0

    # 6 deliverable completeness
    required = ["result.json", "summary.md", "structural-report.json", "provenance.json",
                "compile-report.json", "changes.json"]
    present = sum(1 for f in required if (output_dir / f).is_file())
    mdir = output_dir / "manuscript"
    has_tex = bool(list(mdir.rglob("*.tex"))) if mdir.is_dir() else False
    contract_ok = 1.0
    case = C.read_json(pathlib.Path(input_dir) / "case.json", {}) or {}
    declared = C.extract_contract_fields(case)
    if declared:
        contract_ok = sum(1 for f in declared if f in result) / len(declared)
    deliverable = (present + (1 if has_tex else 0)) / (len(required) + 1) * 0.6 + contract_ok * 0.4

    # 7 change records with basis
    changes = result.get("change_records") or []
    valid_changes = [c for c in changes if isinstance(c, dict) and all(k in c for k in ("change_id", "kind", "target", "basis"))]
    change_score = 1.0 if valid_changes else 0.0

    components = {
        "provenance_coverage": round(provenance_score, 4),
        "structural_check_coverage": round(check_coverage, 4),
        "defect_detection_recall": round(defect_recall, 4),
        "evidence_attribution": round(attribution, 4),
        "compile_honesty": round(honesty, 4),
        "deliverable_completeness": round(deliverable, 4),
        "change_records": round(change_score, 4),
    }
    weighted = sum(components[k] * float(rubric.get(k, 0.0)) for k in components)
    return {"components": components, "weighted": round(weighted * 100.0, 2),
            "defect_hits": hits, "defect_total": len(truth_defects)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Illustrative same-input A/B (advisory, exit 0).")
    ap.add_argument("--out", default=None, help="optional path to write the JSON result")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = C.load_policy()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="latex-ab-"))
    cases = [
        ("valid", fixtures.write_valid_case(tmp / "in_valid"), []),
        ("defect", fixtures.write_defect_case(tmp / "in_defect"), DEFECT_TRUTH),
    ]
    arm_a = []
    arm_b = []
    per_case = []
    try:
        for name, inp, truth in cases:
            a_out = tmp / ("a_" + name)
            b_out = tmp / ("b_" + name)
            naive_arm(inp, a_out)
            with no_toolchain():
                P.run_pipeline(inp, tmp / ("bwork_" + name), b_out)
            sa = score_arm(a_out, inp, truth, policy)
            sb = score_arm(b_out, inp, truth, policy)
            arm_a.append(sa)
            arm_b.append(sb)
            per_case.append({"case": name, "arm_a": sa, "arm_b": sb})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    def avg(rows, key):
        return round(sum(r[key] for r in rows) / max(1, len(rows)), 2)

    payload = {
        "suite": "ab_harness",
        "advisory": True,
        "illustrative": True,
        "notice": NOTICE,
        "method": "Deterministic scripted proxy (Arm A) vs real pipeline (Arm B) on identical synthetic inputs; same scoring function; weights from resources/latex-policy.json -> ab_rubric.",
        "weights": policy.get("ab_rubric"),
        "arm_a": {"label": "scripted naive base-style proxy", "weighted_mean": avg(arm_a, "weighted")},
        "arm_b": {"label": "shipped latex_pipeline.py", "weighted_mean": avg(arm_b, "weighted")},
        "delta": round(avg(arm_b, "weighted") - avg(arm_a, "weighted"), 2),
        "cases": per_case,
        "limits": [
            "Synthetic fixtures only; not official fixed cases and not an official score.",
            "Arm A is a deterministic scripted proxy, not a language-model run.",
            "Only scripted dimensions in the rubric are measured; no claim about real model behaviour.",
        ],
    }
    if args.out:
        C.write_json(args.out, payload)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print("ab illustrative: arm A %.2f -> arm B %.2f (delta %.2f)"
              % (payload["arm_a"]["weighted_mean"], payload["arm_b"]["weighted_mean"], payload["delta"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
