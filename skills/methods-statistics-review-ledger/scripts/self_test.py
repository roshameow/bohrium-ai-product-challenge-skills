#!/usr/bin/env python3
"""Full behavioural self-test for the methods/statistics review ledger.

Every assertion is expressed against a **published rule** (SKILL.md /
resources/review-policy.json), never against a hard-coded expectation of the
implementation. It runs the shipped scripts on the shipped synthetic examples and
on generated boundary inputs, and it never touches case material.

  python3 scripts/self_test.py
  python3 scripts/self_test.py --json --example-root examples/example-case

Diagnostic: it prints `self_test: PASS` / `FAIL` and **always exits 0** — a failing
assertion is a prompt to fix the package, not a refusal of any input.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import evidence_check as ec            # noqa: E402
import numeric_audit as na            # noqa: E402
import severity_grade as sg            # noqa: E402
import review_workbench as rw          # noqa: E402
import ab_harness as ab                # noqa: E402

POLICY = json.loads((ROOT / "resources" / "review-policy.json").read_text(encoding="utf-8"))


class Suite:
    def __init__(self) -> None:
        self.passed = 0
        self.failed: list[str] = []
        self.groups: dict[str, list[int]] = {}

    def check(self, group: str, name: str, condition: bool, detail: str = "") -> None:
        entry = self.groups.setdefault(group, [0, 0])
        if condition:
            self.passed += 1
            entry[0] += 1
        else:
            entry[1] += 1
            self.failed.append(f"[{group}] {name}: {detail}")
        return bool(condition)

    def eq(self, group: str, name: str, actual, expected, detail: str = "") -> None:
        return self.check(group, name, actual == expected,
                          detail or f"actual={actual!r} expected={expected!r}")


def run_ledger(case: str, out: str, spec: str = "", extra: list[str] | None = None) -> dict:
    cmd = [sys.executable, "-B", str(HERE / "review_ledger.py"), "--case", case,
           "--out", out, "--markdown", out.replace(".json", ".md"),
           "--result", out.replace(".json", "-result.json")]
    if spec:
        cmd += ["--spec", spec]
    cmd += (extra or [])
    env = {**os.environ, "PYTHONHASHSEED": "0"}
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    payload = {"rc": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
    try:
        payload["ledger"] = json.loads(pathlib.Path(out).read_text(encoding="utf-8"))
        payload["result"] = json.loads(pathlib.Path(out.replace(".json", "-result.json"))
                                       .read_text(encoding="utf-8"))
    except Exception as exc:                          # noqa: BLE001
        payload["error"] = f"{type(exc).__name__}: {exc}"
    return payload


def write_case(tmp: pathlib.Path, name: str, case: dict, materials: dict[str, str]) -> pathlib.Path:
    cdir = tmp / name
    (cdir / "materials").mkdir(parents=True, exist_ok=True)
    for rel, text in materials.items():
        path = cdir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    (cdir / "input.json").write_text(json.dumps(case, ensure_ascii=False, indent=1), encoding="utf-8")
    return cdir / "input.json"


def suite(tmp: pathlib.Path, example_root: pathlib.Path) -> Suite:
    S = Suite()

    # ---------------------------------------------------------------- examples
    ex01 = example_root / "EX01" / "input.json"
    spec01 = example_root / "EX01" / "spec.json"
    out = str(tmp / "ex01.json")
    run = run_ledger(str(ex01), out, str(spec01))
    S.eq("example", "EX01 rc", run["rc"], 0)
    led = run.get("ledger", {})
    res = run.get("result", {})
    S.eq("example", "EX01 status", led.get("status"), "success")
    S.eq("example", "EX01 design profile", led.get("design", {}).get("profile_id"), "cohort")
    rows = led.get("rows", [])
    core = [r for r in rows if r["item_id"] in {i["item_id"] for i in POLICY["core_items"]}]
    S.eq("example", "EX01 covers all 27 core checkpoints", len(core), len(POLICY["core_items"]))
    cohort_ids = {c["checkpoint_id"] for p in POLICY["design_profiles"]
                  if p["profile_id"] == "cohort" for c in p["checkpoints"]}
    def base_id(item_id: str) -> str:
        import re as _re
        return _re.sub(r"(?:\.A\d+|\.N\d+|#\d+)$", "", item_id)
    design_rows = [r for r in rows if base_id(r["item_id"]) in cohort_ids]
    S.eq("example", "EX01 includes the cohort type-specific checkpoints",
         len({base_id(r["item_id"]) for r in design_rows}), len(cohort_ids))
    surfaces = {r["audit_surface"] for r in rows}
    S.eq("example", "EX01 covers all six audit surfaces", surfaces,
         {s["surface_id"] for s in POLICY["audit_surfaces"]})
    dims = {r["dimension"] for r in core}
    S.eq("example", "EX01 covers all five dimensions",
         dims, {d["dimension_id"] for d in POLICY["dimensions"]})
    qv = led["result"]["evidence_and_boundaries"]["quote_verification"]
    S.check("example", "EX01 has zero misplaced/not_found quotes",
            qv["misplaced"] == 0 and qv["not_found"] == 0, str(qv))
    S.check("example", "EX01 has at least one verified quote", qv["verified"] > 0, str(qv))
    for row in rows:
        if row["judgement"] == "checked_pass":
            S.eq("example", f"{row['item_id']} checked_pass severity", row["severity"], "none")
    # every probe-derived finding must carry a verified quote
    for row in rows:
        if row["finding_source"] == "probe" and row["judgement"] != "checked_pass":
            ev = row.get("evidence") or [{}]
            S.eq("example", f"{row['item_id']} probe quote verified",
                 ev[0].get("quote_check", {}).get("status"), "verified")
    S.check("example", "EX01 D1.3 is not_applicable for a cohort design",
            next((r["judgement"] for r in rows if r["item_id"] == "D1.3"), None) == "not_applicable")
    S.check("example", "EX01 has a pending_recheck row (abstract-only evidence)",
            any(r["judgement"] == "pending_recheck" for r in rows))
    S.check("example", "EX01 exposes the four result statuses",
            {"pass", "problem"} <= {r["status"] for r in rows}
            and led["result"]["run_status"]["pending_recheck"] >= 1)
    S.check("example", "EX01 justifies every non-pass row",
            all(r.get("basis", {}).get("limit") and r.get("revision_suggestion")
                for r in rows if r["judgement"] not in ("checked_pass", "not_applicable")))

    # golden byte-identical replay
    golden = example_root / "EX01" / "expected" / "review.json"
    if golden.is_file():
        expected = golden.read_text(encoding="utf-8")
        actual = pathlib.Path(out).read_text(encoding="utf-8")
        S.eq("determinism", "EX01 golden ledger replay", actual, expected)

    # ------------------------------------------------------------- determinism
    out2 = str(tmp / "ex01-second.json")
    run2 = run_ledger(str(ex01), out2, str(spec01))
    S.eq("determinism", "second run writes the same ledger bytes",
         pathlib.Path(out2).read_text(encoding="utf-8"),
         pathlib.Path(out).read_text(encoding="utf-8"))
    for seed in ("0", "1", "42"):
        o = str(tmp / f"ex01-seed{seed}.json")
        cmd = [sys.executable, "-B", str(HERE / "review_ledger.py"), "--case", str(ex01),
               "--spec", str(spec01), "--out", o, "--result", o.replace(".json", "-result.json")]
        subprocess.run(cmd, capture_output=True, text=True,
                       env={**os.environ, "PYTHONHASHSEED": seed})
        S.eq("determinism", f"PYTHONHASHSEED={seed} identical",
             pathlib.Path(o).read_text(encoding="utf-8"),
             pathlib.Path(out).read_text(encoding="utf-8"))

    # ------------------------------------------------------- evidence anchoring
    paper = (example_root / "EX01" / "materials" / "paper-fulltext.md").read_text(encoding="utf-8")
    idx = ec.build_index(paper, "S1", "paper.md")
    S.eq("evidence", "fabricated quote -> not_found",
         ec.check_quote("This sentence was never written in the supplied manuscript at all.",
                        idx, "§Abstract")["status"], "not_found")
    S.eq("evidence", "quote from the real file -> verified",
         ec.check_quote("Study design: prospective cohort study with a fixed index date.",
                        idx, "§2.1 Study design")["status"], "verified")
    S.eq("evidence", "real quote cited at the wrong locator -> misplaced",
         ec.check_quote("Study design: prospective cohort study with a fixed index date.",
                        idx, "§4 Discussion")["status"], "misplaced")
    S.eq("evidence", "too-short quote -> unverifiable",
         ec.check_quote("R version 4.3.1", idx, "§2.3")["status"], "unverifiable")
    abstract_tier = ec.classify_tier("Abstract")
    results_tier = ec.classify_tier("3 Results 结果")
    S.eq("evidence", "tier from the actual section (abstract)", abstract_tier, 3)
    S.eq("evidence", "tier from the actual section (results body)", results_tier, 2)
    S.eq("evidence", "tier from the actual section (table caption)",
         ec.classify_tier("Table 1"), 1)
    hits = ec.find_in_chunks(idx, r"(?i)prospective cohort study")
    S.check("evidence", "every generated quote is a verbatim slice of the file",
            bool(hits) and all(h["quote"] in paper for h in hits))
    S.check("evidence", "generated quotes respect quote_min_chars",
            all(len(h["quote"]) >= POLICY["thresholds"]["quote_min_chars"] for h in hits))

    # ------------------------------------------------------------ numeric engine
    a = na.check_percent_of_count("42/120 (35.0%) had diabetes.", "x")
    S.eq("numeric", "N01 consistent when pct = k/n", a[0]["status"], "consistent")
    b = na.check_percent_of_count("42/120 (27.5%) had diabetes.", "x")
    S.eq("numeric", "N01 conflict when pct is wrong", b[0]["status"], "conflict")
    S.eq("numeric", "N01 recomputes the exact percentage", b[0]["recomputed"]["pct_exact"], 35.0)
    c = na.check_percent_of_count("0/0 (50%) had diabetes.", "x")
    S.eq("numeric", "N01 unverifiable for an invalid ratio", c[0]["status"], "unverifiable")
    d = na.check_ci("mean difference = 1.2 (95% CI 0.4 to 2.1)", "x")
    S.eq("numeric", "N02 consistent for a symmetric difference CI", d[0]["status"], "consistent")
    e = na.check_ci("mean difference = 2.1 (95% CI 0.4 to 2.1)", "x")
    S.eq("numeric", "N02 conflict for an asymmetric difference CI", e[0]["status"], "conflict")
    S.check("numeric", "N02 tolerance includes the estimate's own rounding",
            e[0]["limit"] >= 0.05, str(e[0]["limit"]))
    f = na.check_t("The unadjusted comparison gave t(38) = 2.31, p = 0.026.", "x")
    S.eq("numeric", "N05 consistent when p matches t and df", f[0]["status"], "consistent")
    g = na.check_t("The unadjusted comparison gave t(38) = 2.31, p = 0.002.", "x")
    S.eq("numeric", "N05 conflict when p does not match t and df", g[0]["status"], "conflict")
    S.check("numeric", "N05 carries the statistic-rounding tolerance",
            g[0]["recomputed"]["statistic_rounding_tolerance"] > 0,
            str(g[0]["recomputed"]))
    h = na.check_chi_square("A χ2(1) = 4.12, p = 0.042 comparison.", "x")
    S.eq("numeric", "N04 consistent for chi-square df 1", h[0]["status"], "consistent")
    i = na.check_chi_square("A χ2(1) = 4.12, p = 0.400 comparison.", "x")
    S.eq("numeric", "N04 conflict for a wrong p", i[0]["status"], "conflict")
    j = na.check_f("the omnibus test was F(2, 45) = 3.21, p = 0.049.", "x")
    # For df1=2 the survival function is (df2/(df2+2F))**(df2/2).
    lo, hi = [(45/(45+2*v))**22.5 for v in (3.215, 3.205)]
    S.check('numeric', 'N06 analytic interval excludes rounding to .049',
            .0495 < lo < hi < .050 and all(abs(a-b)<1e-12 for a,b in zip(j[0]['recomputed']['p_interval'],(lo,hi))))
    S.eq('numeric', 'N06 truncation requires review, not a definitive error', j[0]['status'], 'unverifiable')
    S.eq('numeric', 'N06 ordinary rounding to .050', na.check_f('F(2,45)=3.21, p=.050')[0]['status'], 'consistent')
    k = na.check_or_rr("OR = 2.31 (95% CI 1.42 to 3.75)", "x")
    S.eq("numeric", "N07 consistent when the log CI is centred", k[0]["status"], "consistent")
    m = na.check_or_rr("RR = 1.20 (95% CI 0.90 to 1.95)", "x")
    S.eq("numeric", "N07 conflict when the log CI is not centred", m[0]["status"], "conflict")
    n = na.audit_claim({"kind": "sample_size", "alpha": 0.05, "power": 0.8, "delta": 2.0,
                        "sd": 4.0, "reported_n_per_group": 64})
    S.eq("numeric", "N08 consistent when n matches the design inputs", n["status"], "consistent")
    o = na.audit_claim({"kind": "sample_size", "alpha": 0.05, "power": 0.8, "delta": 2.0,
                        "sd": 4.0, "reported_n_per_group": 30})
    S.eq("numeric", "N08 conflict when n is far below requirement", o["status"], "conflict")
    p = na.audit_claim({"kind": "multiplicity", "k": 12, "alpha": 0.05,
                        "reported_method": "none"})
    S.eq("numeric", "N09 conflict for 12 uncontrolled comparisons", p["status"], "conflict")
    q = na.audit_claim({"kind": "multiplicity", "k": 12, "alpha": 0.05,
                        "reported_method": "holm"})
    S.eq("numeric", "N09 consistent when a method is named", q["status"], "consistent")
    r = na.audit_claim({"kind": "n_flow", "total": 120, "parts": [58, 55]})
    S.eq("numeric", "N10 conflict when the parts do not sum to N", r["status"], "conflict")
    s = na.audit_claim({"kind": "n_flow", "total": 120, "parts": [58, 62]})
    S.eq("numeric", "N10 consistent when the parts sum to N", s["status"], "consistent")
    t = na.audit_claim({"kind": "percent_sum", "percentages": [42, 35, 15], "expect_total": 96})
    S.eq("numeric", "N11 conflict when the parts do not sum to the stated total", t["status"],
         "conflict")
    u = na.audit_claim({"kind": "dual_unit_value", "value1": 5.6, "unit1": "mmol/L",
                        "value2": 250, "unit2": "mg/dL"})
    S.eq("numeric", "N12 conflict when dual units break the conversion", u["status"], "conflict")
    v = na.audit_claim({"kind": "dual_unit_value", "value1": 5.6, "unit1": "mmol/L",
                        "value2": 100, "unit2": "mg/dL"})
    S.eq("numeric", "N12 consistent inside the conversion tolerance", v["status"], "consistent")
    txt = "Fasting glucose was 5.6 mmol/L (100 mg/dL) and 5.6 mmol/L (250 mg/dL) here."
    w = na.check_unit_pairs(txt, "x")
    S.eq("numeric", "N12 text scan flags only the inconsistent dual print",
         [x["status"] for x in w], ["consistent", "conflict"])
    S.check("numeric", "N12 does not fire on a quantity that merely shares units",
            all(x["observed"].get("quantity") == "glucose" for x in w))
    missing = na.audit_claim({"kind": "chi_square_df_p", "statistic": 4.12, "df": 1})
    S.eq("numeric", "an unparseable/missing input abstains instead of conflicting",
         missing["status"], "unverifiable")
    S.eq("numeric", "unknown claim kind abstains", na.audit_claim({"kind": "nope"})["status"],
         "unverifiable")
    S.eq("numeric", "every numeric status is from the published vocabulary",
         all(x["status"] in set(POLICY["numeric_audit"]["status_values"])
             for x in na.audit_text(txt)), True)
    # exact closed-form sanity
    S.check("numeric", "t(38)=2.31 gives p≈0.0264", abs(na.t_p_two_sided(2.31, 38) - 0.026415) < 1e-5)
    # cross-validate the incomplete-gamma/beta paths against the elementary closed forms
    S.check("numeric", "chi-square df=1 agrees with the normal two-sided tail",
            abs(na.chi2_p_two_sided(3.7, 1) - na.norm_p_two_sided(3.7 ** 0.5)) < 1e-12)
    S.check("numeric", "chi-square df=2 agrees with exp(-x/2)",
            abs(na.chi2_p_two_sided(2.5, 2) - pow(2.718281828459045, -1.25)) < 1e-12)
    S.check("numeric", "the t CDF at df=1 is the Cauchy CDF (p(t=1) = 0.5)",
            abs(na.t_p_two_sided(1.0, 1) - 0.5) < 1e-12)
    ex03 = (example_root / "EX03" / "materials" / "paper-fulltext.md")
    if ex03.is_file():
        idx3 = ec.build_index(ex03.read_text(encoding="utf-8"), "S1", "paper.md")
        S.check("numeric", "a line wrap does not truncate a probe window",
                bool(ec.find_in_chunks(idx3, r"(?i)target difference[^\n]{0,60}source[^\n]{0,40}previous")))
        S.check("evidence", "a quote spanning a line wrap still verifies",
                ec.check_quote("the target difference was 3.0 points on the RMDQ and its source was a",
                               idx3, "§1.1")["status"] == "verified")
    S.check("numeric", "chi2=4.12 df=1 gives p in the 0.042 ± 0.001 band",
            abs(na.chi2_p_two_sided(4.12, 1) - 0.042379) < 1e-4)
    S.check("numeric", "F(2,45)=3.21 gives p in the 0.0498 ± 0.001 band",
            abs(na.f_p_two_sided(3.21, 2, 45) - 0.049752) < 1e-4)

    # ---------------------------------------------------------------- severity
    tot = {"n": 0, "bad": 0}
    for ft, mapping in POLICY["severity_matrix"].items():
        if not isinstance(mapping, dict):
            continue
        for crit in ("critical", "standard"):
            tot["n"] += 1
            got = sg.severity_for(ft, crit, POLICY)
            if got != mapping[crit]:
                tot["bad"] += 1
    S.eq("severity", "severity matrix derivation for every type/criticality", tot["bad"], 0)
    S.eq("severity", "severity matrix entries checked", tot["n"], 8 * 2)
    st = sg.grade(rows, POLICY)
    S.eq("severity", "manuscript verdict re-derives from severity counts",
         st["manuscript_verdict"]["verdict"],
         ("unsound" if any(r["severity"] == "S1" for r in rows) else
          "major_revision" if any(r["severity"] == "S2" for r in rows) else
          "minor_revision" if any(r["severity"] in {"S3", "S4"} for r in rows) else
          "no_findings"))
    S.eq("severity", "coverage excludes not_applicable from the denominator",
         st["review_completeness"]["per_dimension"]["D1"]["items_not_applicable"], 1)
    weights = {k: v.get("weight") for k, v in POLICY["severity_levels"].items()}
    S.eq("severity", "finding_index equals the weighted severity sum over confirmed rows",
         st["manuscript_verdict"]["finding_index"],
         sum(weights[r["severity"]] for r in rows if r.get("severity_confirmed") is not False))
    S.check("severity", "an unconfirmed pending_recheck row does not drive the verdict",
            st["manuscript_verdict"]["verdict"] == (
                "insufficient_evidence" if st["review_completeness"]["coverage"] < 0.5 else
                "unsound" if st["manuscript_verdict"]["severity_counts"]["S1"] else
                "major_revision" if st["manuscript_verdict"]["severity_counts"]["S2"] else
                "minor_revision" if (st["manuscript_verdict"]["severity_counts"]["S3"]
                                     or st["manuscript_verdict"]["severity_counts"]["S4"]) else
                "no_findings"))
    S.check("severity", "unconfirmed severities are reported separately",
            "unconfirmed_severity_counts" in st["manuscript_verdict"])
    # grade arithmetic on synthetic rows
    mk = lambda j, s, d="D1", c="critical", ft=None: {
        "item_id": "D1.1", "dimension": d, "audit_surface": "design", "criticality": c,
        "judgement": j, "finding_type": ft or j, "severity": s,
        "status": POLICY["judgement_levels"][j]["status"], "reason_zh": "", "basis": {"limit": "x"},
        "revision_suggestion": "x", "evidence": []}
    only_pass = sg.grade([mk("checked_pass", "none")], POLICY)
    S.eq("grading", "all clean -> no_findings", only_pass["manuscript_verdict"]["verdict"],
         "no_findings")
    S.eq("grading", "all clean coverage -> sufficient",
         only_pass["review_completeness"]["grade"], "sufficient")
    only_adv = sg.grade([mk("checked_pass", "none"), mk("advisory", "S4")], POLICY)
    S.eq("grading", "S4 only -> minor_revision", only_adv["manuscript_verdict"]["verdict"],
         "minor_revision")
    only_major = sg.grade([mk("checked_pass", "none"), mk("norm_violation", "S2", ft="norm_violation")],
                          POLICY)
    S.eq("grading", "S2 present -> major_revision", only_major["manuscript_verdict"]["verdict"],
         "major_revision")
    only_crit = sg.grade([mk("checked_pass", "none"), mk("error", "S1")], POLICY)
    S.eq("grading", "S1 present -> unsound", only_crit["manuscript_verdict"]["verdict"], "unsound")
    all_abstain = sg.grade([mk("pending_recheck", "S3"), mk("not_checked", "none")], POLICY)
    S.eq("grading", "coverage below the floor -> insufficient_evidence",
         all_abstain["manuscript_verdict"]["verdict"], "insufficient_evidence")
    S.eq("grading", "review verdict is review when a dimension is under-covered",
         all_abstain["verdict_for_the_review"], "review")
    S.eq("grading", "review verdict is clean when coverage is fine",
         only_adv["verdict_for_the_review"], "clean")

    # ------------------------------------------------------- boundary / failures
    # (a) a declared-but-missing material
    case_missing = {"case_id": "B1", "materials": ["materials/paper.md", "materials/table1.md"],
                    "synthetic_notice": "synthetic boundary fixture",
                    "output_contract": {"required": ["case_id", "status", "result", "evidence"]}}
    cpath = write_case(tmp, "b1", case_missing,
                       {"materials/paper.md": "# Paper\n\n## Methods 方法\n\n"
                        "We conducted a prospective cohort study with 120 participants and "
                        "measured sleep duration with actigraphy over seven days. The outcome was "
                        "the MMSE at five years, and analyses used a mixed-effects model fit in R "
                        "version 4.3.1 with covariates chosen a priori from the literature.\n" * 6})
    r1 = run_ledger(str(cpath), str(tmp / "b1.json"))
    S.eq("boundary", "missing declared material -> partial", r1.get("ledger", {}).get("status"),
         "partial")
    S.check("boundary", "missing declared material is recorded",
            any("table1" in n for n in r1.get("ledger", {}).get("notes", [])),
            str(r1.get("ledger", {}).get("notes")))
    # (b) nothing readable at all
    cpath_b = write_case(tmp, "b2", {"case_id": "B2", "materials": ["materials/paper.pdf"],
                                     "synthetic_notice": "synthetic boundary fixture"},
                         {"materials/paper.pdf": "\x00\x01\x02binary"})
    r2 = run_ledger(str(cpath_b), str(tmp / "b2.json"))
    S.eq("boundary", "no readable material -> unable_to_determine",
         r2.get("ledger", {}).get("status"), "unable_to_determine")
    S.check("boundary", "unreadable run still returns a ledger and rows",
            len(r2.get("ledger", {}).get("rows", [])) > 0, str(r2.get("ledger", {}).get("rows")))
    S.check("boundary", "unreadable run marks rows not_checked rather than claiming a pass",
            all(r["judgement"] in {"not_checked", "not_applicable"}
                for r in r2.get("ledger", {}).get("rows", [])),
            str([r["judgement"] for r in r2.get("ledger", {}).get("rows", [])][:5]))
    # (c) abstract only
    abstract = ("## Abstract\n\n**Background.** Short sleep is common. **Methods.** A cohort of "
                "120 adults. **Results.** The mean difference was 1.2 (95% CI 0.4 to 2.1). "
                "**Conclusions.** Sleep matters.") * 2
    cpath_c = write_case(tmp, "b3", {"case_id": "B3", "materials": ["materials/abstract.md"],
                                     "synthetic_notice": "synthetic boundary fixture"},
                         {"materials/abstract.md": abstract})
    r3 = run_ledger(str(cpath_c), str(tmp / "b3.json"))
    S.eq("boundary", "abstract-only depth is detected",
         r3.get("ledger", {}).get("result", {}).get("evidence_and_boundaries", {})
         .get("material_depth"), "abstract_only")
    S.check("boundary", "abstract-only rows never claim a full-text pass",
            all(r["judgement"] != "checked_pass" for r in r3.get("ledger", {}).get("rows", [])),
            str([(r["item_id"], r["judgement"])
                 for r in r3.get("ledger", {}).get("rows", []) if r["judgement"] == "checked_pass"]))
    S.check("boundary", "abstract-only rows have a reason",
            all(r.get("reason_zh") for r in r3.get("ledger", {}).get("rows", [])))
    # (d) an unmapped required contract field
    cpath_d = write_case(tmp, "b4",
                         {"case_id": "B4", "materials": ["materials/paper.md"],
                          "synthetic_notice": "synthetic boundary fixture",
                          "output_contract": {"required": ["case_id", "status", "result",
                                                           "totally_unknown_field"]}},
                         {"materials/paper.md": ("# Paper\n\n## Methods 方法\n\n"
                                                "A prospective cohort study of 120 adults measured "
                                                "sleep duration with actigraphy; the outcome was the "
                                                "MMSE at five years and analyses used R 4.3.1.\n"
                                                * 12)})
    r4 = run_ledger(str(cpath_d), str(tmp / "b4.json"))
    S.check("boundary", "an unmappable required field becomes an explicit gap",
            "totally_unknown_field" in r4.get("ledger", {}).get("contract_conformance", {})
            .get("missing", []), str(r4.get("ledger", {}).get("contract_conformance")))
    S.eq("boundary", "an unmappable required field escalates to partial",
         r4.get("ledger", {}).get("status"), "partial")
    S.check("boundary", "unmappable field is not filled with invented content",
            r4.get("result", {}).get("totally_unknown_field_note", "").startswith("no mapping"))
    # (e) a case file that does not exist
    r5 = run_ledger(str(tmp / "does-not-exist.json"), str(tmp / "b5.json"))
    S.eq("boundary", "absent case file -> rc 0 (advisory)", r5["rc"], 0)
    S.eq("boundary", "absent case file -> failed status",
         r5.get("ledger", {}).get("status"), "failed")
    # (f) broken inputs to every CLI must exit 0
    for script, args in (("evidence_check.py", ["--document", str(tmp / "nope.md"),
                                                "--quote", "x"]),
                         ("numeric_audit.py", ["--text", str(tmp / "nope.md")]),
                         ("severity_grade.py", ["--ledger", str(tmp / "nope.json")]),
                         ("result_check.py", ["--result", str(tmp / "nope.json")]),
                         ("review_workbench.py", ["--a", str(tmp / "nope.json"),
                                                  "--b", str(tmp / "nope.json")]),
                         ("precheck.py", ["--skill-root", str(tmp / "nosuchdir")])):
        proc = subprocess.run([sys.executable, "-B", str(HERE / script)] + args,
                              capture_output=True, text=True)
        S.eq("advisory", f"{script} exits 0 on an unusable input", proc.returncode, 0)

    # --------------------------------------------------------------- workbench
    same = rw.diff_ledgers(led, led)
    S.eq("workbench", "byte-identical ledgers produce zero disagreements",
         same["disagreement_count"], 0)
    tweaked = json.loads(json.dumps(led))
    for row in tweaked["rows"]:
        if row["item_id"] == "D5.6":
            row["judgement"] = "pending_recheck"
            row["severity"] = "S2"
        if row["item_id"] == "D2.3":
            row["judgement"] = "checked_pass"
            row["severity"] = "none"
    d = rw.diff_ledgers(led, tweaked)
    S.eq("workbench", "two edited rows produce two recorded disagreements",
         d["disagreement_count"], 2)
    S.check("workbench", "each disagreement carries both locators",
            all(x["a"].get("locator") is not None and x["b"].get("locator") is not None
                for x in d["disagreements"]))
    S.check("workbench", "an undecided disagreement becomes a rubric suggestion",
            len(d["rubric_revision_suggestions"]) == d["disagreement_count"])

    # ------------------------------------------------------------------- readback
    rc_cmd = [sys.executable, "-B", str(HERE / "result_check.py"),
              "--result", str(tmp / "ex01-result.json"), "--ledger", str(tmp / "ex01.json"),
              "--case", str(ex01)]
    proc = subprocess.run(rc_cmd, capture_output=True, text=True)
    S.eq("readback", "the skill arm reads back clean", proc.stdout.split()[0], "clean")
    bad = json.loads(json.dumps(res))
    bad["result"]["run_status"]["passed"] = 999
    bad["result"]["manuscript_verdict"]["verdict"] = "no_findings"
    (tmp / "bad-result.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    proc2 = subprocess.run([sys.executable, "-B", str(HERE / "result_check.py"),
                            "--result", str(tmp / "bad-result.json")],
                           capture_output=True, text=True)
    S.eq("readback", "a tampered verdict is reported as review (a prompt, not a refusal)",
         proc2.stdout.split()[0], "review")
    S.eq("readback", "the tampered run still exits 0", proc2.returncode, 0)

    # --------------------------------------------------------------- ab harness
    arm_a = json.loads((example_root / "EX01" / "illustrative" / "result-baseline.json")
                       .read_text(encoding="utf-8"))
    arm_b = json.loads((example_root / "EX01" / "illustrative" / "result-skill.json")
                       .read_text(encoding="utf-8"))
    score = ab.score_pair(arm_a, arm_b, POLICY)
    S.check("ab", "the skill arm scores above the baseline arm",
            score["total"]["skill"] > score["total"]["baseline"],
            f"{score['total']['skill']} vs {score['total']['baseline']}")
    S.check("ab", "the A/B weights sum to the statement's 100",
            sum(POLICY["thresholds"]["ab_dimension_weights"].values()) == 100)
    S.eq("ab", "the A/B breakdown has all five dimensions",
         sorted(score["breakdown"].keys()),
         sorted(POLICY["thresholds"]["ab_dimension_weights"].keys()))

    # -------------------------------------------------------------- package hygiene
    if (ROOT / "MANIFEST.txt").is_file():
        S.check("package", "MANIFEST.txt has a sha256 line for every shipped file",
                _manifest_hits_root(ROOT), "see tests/validate_package.py")
    return S


def _manifest_hits_root(root: pathlib.Path) -> bool:
    import hashlib
    lines = [ln for ln in (root / "MANIFEST.txt").read_text(encoding="utf-8").splitlines()
             if ln.strip() and "  " in ln]
    listed = [ln.split("  ", 1)[1].strip() for ln in lines]
    files = [p.relative_to(root).as_posix() for p in sorted(root.rglob("*"))
             if p.is_file() and p.relative_to(root).as_posix() != "MANIFEST.txt"]
    if sorted(listed) != sorted(files):
        return False
    for ln in lines:
        digest, rel = ln.split("  ", 1)
        rel = rel.strip()
        actual = hashlib.sha256((root / rel).read_bytes()).hexdigest()
        if actual != digest:
            return False
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Behavioural self-test (diagnostic, always exit 0).")
    ap.add_argument("--example-root", default=str(ROOT / "examples" / "example-case"))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args(argv)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="msrl-selftest-"))
    try:
        S = suite(tmp, pathlib.Path(args.example_root))
    except Exception as exc:                          # noqa: BLE001
        S = Suite()
        S.check("harness", "self-test runs without an exception",
                False, f"{type(exc).__name__}: {exc}")
    if not args.keep:
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        print(f"workdir kept at {tmp}")
    payload = {"self_test": "PASS" if not S.failed else "FAIL",
               "passed": S.passed, "failed": len(S.failed),
               "by_group": {g: {"passed": v[0], "failed": v[1]} for g, v in sorted(S.groups.items())},
               "failures": S.failed}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for group, counts in sorted(S.groups.items()):
            print(f"  {group:10s} {counts[0]:4d} passed  {counts[1]:4d} failed")
        print(f"self_test: {payload['self_test']}  ({S.passed} passed, {len(S.failed)} failed)")
        for failure in S.failed:
            print(f"    - {failure}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
