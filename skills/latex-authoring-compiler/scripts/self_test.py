#!/usr/bin/env python3
"""self_test.py - deterministic, standard-library test suite for the skill.

  python3 scripts/self_test.py --json
  python3 scripts/self_test.py --skill-root /skills/weekly-skill --json

Covers: parsing helpers, valid/defective/missing/material-only pipelines,
provenance (auto, explicit marker, claims ledger, unsupported numbers), agent-edit
preservation and change records, template mismatch, compile honesty (unavailable,
simulated success, simulated failure with primary/cascade errors), read-back
tamper detection, contract fields, determinism. Always exits 0 (advisory result).
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import contextlib
import json
import os
import pathlib
import shutil
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import texcore as C  # noqa: E402
import tex_analyze as A  # noqa: E402
import tex_provenance as PR  # noqa: E402
import tex_build as B  # noqa: E402
import tex_compile as K  # noqa: E402
import latex_pipeline as P  # noqa: E402
import result_check as RC  # noqa: E402
import fixtures  # noqa: E402

CHECKS = []


def expect(name, cond, detail=""):
    CHECKS.append({"name": name, "ok": bool(cond), "detail": str(detail)[:240]})


@contextlib.contextmanager
def toolchain_env(mode="none", bindir=None):
    """Force toolchain discovery result deterministically (no real TeX needed)."""
    orig_which = shutil.which
    orig_path = os.environ.get("PATH", "")

    def fake_which(name, path=None):
        if mode == "none":
            return None
        if name in ("pdflatex", "xelatex", "lualatex", "bibtex", "biber") and bindir:
            p = pathlib.Path(bindir) / name
            return str(p) if p.exists() else None
        return orig_which(name, path)

    shutil.which = fake_which
    if mode == "none":
        os.environ["PATH"] = "/nonexistent-toolchain-dir"
    else:
        os.environ["PATH"] = "%s:/usr/bin:/bin" % bindir
    try:
        yield
    finally:
        shutil.which = orig_which
        os.environ["PATH"] = orig_path


def _checks_by_id(result):
    return {c["check_id"]: c for c in (result.get("structural") or {}).get("checks") or []}


def _run(tmp, name, input_dir, tool="none", bindir=None, claims=None, refresh=False):
    out = pathlib.Path(tmp) / name / "out"
    work = pathlib.Path(tmp) / name / "work"
    with toolchain_env(tool, bindir):
        res = P.run_pipeline(input_dir, work, out, claims=claims, refresh=refresh)
    result = C.read_json(out / "result.json", {})
    return res, result, out, work


def test_core():
    raw = "a % comment\nb \\% not comment\n% c\nc"
    stripped = C.strip_comments(raw)
    expect("strip_comments preserves line count", stripped.count("\n") == raw.count("\n"))
    expect("strip_comments keeps escaped percent", "\\%" in stripped and "not comment" in stripped)
    expect("strip_comments removes real comment", "comment\nb" not in stripped)
    braced_src = "x{outer {inner} end}y"
    val, after = C.extract_braced(braced_src, 1)
    expect("extract_braced handles nesting", val == "outer {inner} end" and braced_src[after] == "y")
    bib = C.parse_bib("@article{k1, title={A {Nested} Title}, year=2024, journal=\"J\"}\n"
                      "@misc{k2, title = {Second}, note = bare}")
    expect("parse_bib parses two entries", len(bib["entries"]) == 2)
    expect("parse_bib nested braces preserved", bib["entries"][0]["fields"]["title"] == "A {Nested} Title")
    expect("parse_bib quoted field", bib["entries"][0]["fields"]["journal"] == "J")
    expect("parse_bib bare field", bib["entries"][1]["fields"]["note"] == "bare")
    plain = C.strip_latex_to_text(r"\label{sec:1} Text \cite{key2020} and \ref{tab:2} 12.5 $x$.")
    expect("strip_latex_to_text drops label/cite/ref keys",
           "sec:1" not in plain and "key2020" not in plain and "tab:2" not in plain)
    expect("strip_latex_to_text keeps scientific text and number", "Text" in plain and "12.5" in plain)
    expect("extract_numbers finds decimal and int", C.extract_numbers("value 12.5 and 42") == ["12.5", "42"])
    cmds = C.find_commands(r"before \cite[p.~1][see]{a, b} after", ["cite"])
    expect("find_commands parses two optional args", len(cmds) == 1 and cmds[0]["arg"] == "a, b"
           and cmds[0]["opts"] == ["p.~1", "see"])
    env_issues = A._check_environments("f.tex", "\\begin{a}\n\\begin{b}\n\\end{a}\n")
    expect("env checker finds unclosed nested", any(i["kind"] == "unclosed_env" for i in env_issues))
    balance = A._check_balance("f.tex", "\\textbf{ok} $x+1\n")
    expect("balance checker finds odd dollar", any(i["kind"] == "unbalanced_dollar" for i in balance))


def test_valid(tmp):
    inp = fixtures.write_valid_case(pathlib.Path(tmp) / "in_valid")
    res, r, out, work = _run(tmp, "valid", inp)
    checks = _checks_by_id(r)
    expect("valid: pipeline ok", res.get("ok") is True)
    expect("valid: verified_static when toolchain unavailable", r.get("status") == "verified_static", r.get("status"))
    expect("valid: compile toolchain_unavailable", r["compile"]["status"] == "toolchain_unavailable")
    expect("valid: no PDF claimed", r["compile"]["claims_compiled_pdf"] is False
           and r["compile"]["verified_by"] == "static_structural_only")
    expect("valid: all 17 checks present and pass", len(checks) == 17
           and all(c["status"] == "pass" for c in checks.values()),
           [(k, v["status"]) for k, v in checks.items() if v["status"] != "pass"])
    expect("valid: counts measured", r["measured"]["sections"] == 4 and r["measured"]["labels"] == 5
           and r["measured"]["refs"] == 2 and r["measured"]["citations"] == 1
           and r["measured"]["bib_entries"] == 1 and r["measured"]["floats"] == 1,
           {k: r["measured"][k] for k in ("sections", "labels", "refs", "citations", "bib_entries", "floats")})
    expect("valid: provenance material coverage >= threshold",
           r["provenance"]["material_coverage"] >= 0.6, r["provenance"]["material_coverage"])
    expect("valid: zero abstentions and uncertainties", len(r["abstentions"]) == 0 and len(r["uncertainties"]) == 0)
    expect("valid: every decision has attributed basis",
           all(all(k in d for k in ("code", "field", "offending_value", "limit"))
               for d in r["decisions"]))
    expect("valid: all 8 contract fields present", len(r["contract_fields_declared"]) == 8
           and all(f in r for f in r["contract_fields_declared"]),
           [f for f in r["contract_fields_declared"] if f not in r])
    expect("valid: unknown contract field mapped with decision",
           any(d["code"] == "CONTRACT_FIELD_UNMAPPED" and d["field"] == "output_contract.reviewer_notes"
               for d in r["decisions"]))
    expect("valid: manuscript copied preserving text files", (out / "manuscript" / "manuscript.tex").is_file()
           and (out / "manuscript" / "references.bib").is_file())
    expect("valid: all output artifacts exist",
           all((out / f).is_file() for f in ("result.json", "summary.md", "structural-report.json",
                                             "provenance.json", "compile-report.json", "changes.json")))
    expect("valid: change records include copied files", len(r["change_records"]) >= 2
           and any(c["kind"] == "copied" for c in r["change_records"]))
    expect("valid: undefined \\keywords command gets a safe \\providecommand definition",
           r["repairs"]["rules"].get("define_keywords_command") == 1
           and "\\providecommand{\\keywords}" in (out / "manuscript" / "manuscript.tex").read_text(encoding="utf-8"),
           r["repairs"]["rules"])
    rb = RC.check_result(out, inp, work)
    expect("valid: read-back passes", rb["verdict"] == "pass" and not rb["failed"],
           rb["failed"][:3])
    expect("valid: provenance quotes re-verified count positive", rb.get("quote_bindings_reverified", 0) > 0)
    expect("valid: summary.md written with measured counts", "verified_static" in (out / "summary.md").read_text())
    expect("valid: result is deterministic across runs",
           _deterministic(tmp, inp), "byte mismatch")
    return inp, out, work


def _deterministic(tmp, inp):
    out1 = pathlib.Path(tmp) / "det1" / "out"
    out2 = pathlib.Path(tmp) / "det2" / "out"
    w1 = pathlib.Path(tmp) / "det1" / "work"
    w2 = pathlib.Path(tmp) / "det2" / "work"
    with toolchain_env("none"):
        P.run_pipeline(inp, w1, out1)
        P.run_pipeline(inp, w2, out2)
    a = (out1 / "result.json").read_bytes()
    b = (out2 / "result.json").read_bytes()
    return a == b


def test_defect(tmp):
    inp = fixtures.write_defect_case(pathlib.Path(tmp) / "in_defect")
    res, r, out, work = _run(tmp, "defect", inp)
    checks = _checks_by_id(r)
    expect("defect: status needs_review", r["status"] == "needs_review", r["status"])
    expect("defect: C01/C02/C12/C13/K01 pass",
           all(checks[c]["status"] == "pass" for c in ("C01", "C02", "C12", "C13", "K01")),
           {c: checks[c]["status"] for c in ("C01", "C02", "C12", "C13", "K01")})
    expect("defect: unclosed environment auto-repaired before the next section",
           checks["C03"]["status"] == "pass"
           and any(r["rule"] == "close_unclosed_envs" for r in (r.get("repairs") or {}).get("records") or []),
           (checks["C03"]["status"], (r.get("repairs") or {}).get("rules")))
    expect("defect: C04 unbalanced dollar",
           any("unbalanced_dollar" in i["message"] for i in checks["C04"]["issues"]))
    expect("defect: C05 skipped section level",
           any("section level jumps" in i["message"] for i in checks["C05"]["issues"]))
    expect("defect: C07 duplicate label",
           any("duplicate label 'eq:dup'" in i["message"] for i in checks["C07"]["issues"]))
    expect("defect: C08 undefined ref sec:missing",
           any("sec:missing" in i["message"] for i in checks["C08"]["issues"]))
    expect("defect: C09 undefined citation ghost2020",
           any("ghost2020" in i["message"] for i in checks["C09"]["issues"]))
    expect("defect: C10 missing bib fields",
           any("li2023" in i["message"] and "missing fields" in i["message"]
               for i in checks["C10"]["issues"]))
    expect("defect: C11 float caption/label/graphic issues",
           sum(1 for i in checks["C11"]["issues"] if i["severity"] == "major") >= 4,
           len(checks["C11"]["issues"]))
    expect("defect: C14 TODO placeholder", any("TODO" in i["message"] for i in checks["C14"]["issues"]))
    expect("defect: P01 review with unsupported numbers",
           checks["P01"]["status"] == "review"
           and any(x["number"] == "77.7" for x in r["provenance"]["unsupported_numbers"]),
           r["provenance"]["unsupported_numbers"])
    expect("defect: material coverage < 1", r["provenance"]["material_coverage"] < 1.0,
           r["provenance"]["material_coverage"])
    expect("defect: abstention for unsupported number with basis",
           any(a["reason"] == "unsupported_number" and all(k in a for k in ("field", "offending_value", "limit"))
               for a in r["abstentions"]))
    expect("defect: all checks carry attributed basis",
           all(all(k in c["basis"] for k in ("field", "offending_value", "limit")) for c in checks.values()))
    rb = RC.check_result(out, inp, work)
    expect("defect: read-back passes", rb["verdict"] == "pass", rb["failed"][:3])


def test_missing(tmp):
    inp = fixtures.write_missing_case(pathlib.Path(tmp) / "in_missing")
    res, r, out, work = _run(tmp, "missing", inp)
    checks = _checks_by_id(r)
    reasons = [a["reason"] for a in r["abstentions"]]
    expect("missing: status insufficient_evidence", r["status"] == "insufficient_evidence", r["status"])
    expect("missing: critical abstention abstract", "missing_required_field:abstract" in reasons, reasons)
    expect("missing: critical abstention conclusion", "missing_required_section:Conclusion" in reasons, reasons)
    expect("missing: C06 and C05 review", checks["C06"]["status"] == "review"
           and checks["C05"]["status"] == "review")
    expect("missing: critical abstentions have basis",
           all(all(k in a for k in ("field", "offending_value", "limit"))
               for a in r["abstentions"] if a["severity"] == "critical"))
    rb = RC.check_result(out, inp, work)
    expect("missing: read-back passes", rb["verdict"] == "pass", rb["failed"][:3])


def test_materials(tmp):
    inp = fixtures.write_materials_case(pathlib.Path(tmp) / "in_materials")
    res, r, out, work = _run(tmp, "materials", inp)
    checks = _checks_by_id(r)
    build = C.read_json(work / "manuscript-build.json", {})
    expect("materials: build action assembled_from_material",
           build.get("action") == "assembled_from_material", build.get("action"))
    expect("materials: output main.tex exists", (out / "manuscript" / "main.tex").is_file())
    expect("materials: status verified_static", r["status"] == "verified_static", r["status"])
    expect("materials: explicit markers bound", r["provenance"]["explicit_marker_bound"] > 0,
           r["provenance"]["explicit_marker_bound"])
    expect("materials: coverage 1.0", r["provenance"]["coverage"] == 1.0,
           r["provenance"]["coverage"])
    expect("materials: all checks pass", all(c["status"] == "pass" for c in checks.values()),
           [(k, v["status"]) for k, v in checks.items() if v["status"] != "pass"])
    expect("materials: change records contain assembled and created",
           any(c["kind"] == "assembled" for c in r["change_records"])
           and any(c["kind"] == "created" for c in r["change_records"]))
    rb = RC.check_result(out, inp, work)
    expect("materials: read-back passes", rb["verdict"] == "pass", rb["failed"][:3])
    text = (out / "manuscript" / "main.tex").read_text(encoding="utf-8")
    expect("materials: @source markers written into editable source", "% @source material.json#" in text)
    expect("materials: assembled manuscript keeps section headings", "\\section{Section 1}" in text
           and "\\section{Section 3}" in text)


def test_claims_and_markers(tmp):
    inp = fixtures.write_valid_case(pathlib.Path(tmp) / "in_claims")
    res, r, out, work = _run(tmp, "claims_base", inp)
    tex_path = out / "manuscript" / "manuscript.tex"
    original = tex_path.read_text(encoding="utf-8")
    # add a new unmapped sentence inside Methods before equation
    edited = original.replace(
        "We applied a deterministic checker to validate labels and citations~\\cite{ref2024}.",
        "We applied a deterministic checker to validate labels and citations~\\cite{ref2024}.\n\n"
        "An extra synthetic sentence without a material quote appears here.\n")
    tex_path.write_text(edited, encoding="utf-8")
    res2, r2, out2, work2 = _run(tmp, "claims_base", inp)  # preserve edited output
    expect("edit: edited manuscript preserved on rerun",
           "An extra synthetic sentence" in tex_path.read_text(encoding="utf-8"))
    expect("edit: change records include modified",
           any(c["kind"] == "modified" or c["kind"] == "added" for c in r2["change_records"]),
           [c["kind"] for c in r2["change_records"]])
    prov = C.read_json(out2 / "provenance.json", {})
    target = None
    for u in prov.get("units") or []:
        if "An extra synthetic sentence" in u.get("text", ""):
            target = u
            break
    expect("edit: new sentence unit found", target is not None)
    expect("edit: unmapped unit causes abstention",
           any(a["reason"] == "provenance_unmapped" for a in r2["abstentions"]))
    if target:
        claims_file = work2 / "latex-claims.json"
        C.write_json(claims_file, {"claims": [
            {"unit_id": target["unit_id"], "locator": "material.json#/sections/0/paragraphs/0",
             "quote": "The synthetic sample produced a measured value of 12.5 units in the valid fixture."},
            {"unit_id": target["unit_id"], "locator": "material.json#/sections/99",
             "quote": "This quote does not exist anywhere."},
        ]})
        res3, r3, out3, work3 = _run(tmp, "claims_base", inp)
        expect("claims: verified claim counted", r3["provenance"]["verified_claims"] == 1,
               r3["provenance"]["verified_claims"])
        expect("claims: rejected claim counted", r3["provenance"]["rejected_claims"] == 1)
        expect("claims: rejected claim abstention with basis",
               any(a["reason"].startswith("claim_rejected:") and "basis" in a
                   for a in r3["abstentions"]))
        expect("claims: CLAIM_REJECTED decision present",
               any(d["code"] == "CLAIM_REJECTED" and all(k in d for k in ("field", "offending_value", "limit"))
                   for d in r3["decisions"]))
        expect("claims: rejected claim makes P01 review",
               _checks_by_id(r3)["P01"]["status"] == "review")
        rb = RC.check_result(out3, inp, work3)
        expect("claims: read-back passes", rb["verdict"] == "pass", rb["failed"][:3])

    # explicit marker good and bad
    inp2 = fixtures.write_valid_case(pathlib.Path(tmp) / "in_marker")
    _, _, outm, workm = _run(tmp, "marker", inp2)
    tp = outm / "manuscript" / "manuscript.tex"
    body = tp.read_text(encoding="utf-8").replace(
        "\\section{Conclusion}",
        "% @source material.json#/sections/0/paragraphs/0 :: The synthetic sample produced a measured value of 12.5 units in the valid fixture.\n"
        "\\section{Conclusion}")
    tp.write_text(body, encoding="utf-8")
    _, rm, outm2, workm2 = _run(tmp, "marker", inp2)
    expect("marker: explicit marker verified", rm["provenance"]["explicit_marker_bound"] >= 1,
           rm["provenance"]["explicit_marker_bound"])
    body2 = tp.read_text(encoding="utf-8").replace(
        ":: The synthetic sample produced a measured value of 12.5 units in the valid fixture.",
        ":: a quote that is not in the declared locator")
    tp.write_text(body2, encoding="utf-8")
    _, rb2, _, _ = _run(tmp, "marker", inp2)
    expect("marker: bad marker rejected with abstention",
           any(a["reason"].startswith("marker_rejected:") for a in rb2["abstentions"]))
    expect("marker: MARKER_REJECTED decision present",
           any(d["code"] == "MARKER_REJECTED" and all(k in d for k in ("field", "offending_value", "limit"))
               for d in rb2["decisions"]))


def test_refresh(tmp):
    inp = fixtures.write_valid_case(pathlib.Path(tmp) / "in_refresh")
    res, r, out, work = _run(tmp, "refresh", inp)
    tp = out / "manuscript" / "manuscript.tex"
    tp.write_text(tp.read_text(encoding="utf-8").replace(
        "Synthetic Valid Manuscript", "Agent Edited Title"), encoding="utf-8")
    res2, r2, out2, work2 = _run(tmp, "refresh", inp)
    expect("refresh: edit preserved without refresh", "Agent Edited Title" in tp.read_text(encoding="utf-8"))
    expect("refresh: modified change record", any(c["kind"] == "modified" for c in r2["change_records"]))
    res3, r3, out3, work3 = _run(tmp, "refresh", inp, refresh=True)
    expect("refresh: --refresh-manuscript resets from input",
           "Agent Edited Title" not in tp.read_text(encoding="utf-8")
           and "Synthetic Valid Manuscript" in tp.read_text(encoding="utf-8"))


def test_toolchain(tmp):
    inp = fixtures.write_valid_case(pathlib.Path(tmp) / "in_compile")
    # simulated success
    bindir = fixtures.write_fake_toolchain(pathlib.Path(tmp) / "fake_ok", "success")
    res, r, out, work = _run(tmp, "compile_ok", inp, tool="success", bindir=bindir)
    comp = r["compile"]
    expect("compile ok: status compiled", comp["status"] == "compiled", comp["status"])
    expect("compile ok: result status verified_compiled", r["status"] == "verified_compiled", r["status"])
    expect("compile ok: claimed PDF with magic", comp["claims_compiled_pdf"] is True
           and comp["pdf"] and comp["pdf"]["magic_ok"] is True)
    expect("compile ok: >=2 passes and engine recorded", len(comp["passes"]) >= 2
           and comp["engine"] == "pdflatex", (len(comp["passes"]), comp["engine"]))
    expect("compile ok: reproducibility records command/packages",
           comp["reproducibility"]["engine"] == "pdflatex"
           and "latexmk" not in str(comp["reproducibility"].get("command"))
           and any(p["name"] == "amsmath" for p in comp["packages_from_log"]))
    expect("compile ok: K01 pass", _checks_by_id(r)["K01"]["status"] == "pass")
    rb = RC.check_result(out, inp, work)
    expect("compile ok: read-back passes", rb["verdict"] == "pass", rb["failed"][:3])

    # simulated failure
    bindir_fail = fixtures.write_fake_toolchain(pathlib.Path(tmp) / "fake_fail", "fail")
    res2, r2, out2, work2 = _run(tmp, "compile_fail", inp, tool="fail", bindir=bindir_fail)
    comp2 = r2["compile"]
    expect("compile fail: status compile_failed", comp2["status"] == "compile_failed", comp2["status"])
    expect("compile fail: not claims compiled", comp2["claims_compiled_pdf"] is False
           and comp2["compiled"] is False)
    expect("compile fail: primary error classified",
           comp2["primary_error"] and comp2["primary_error"]["class"] == "undefined_control_sequence"
           and comp2["primary_error"]["primary"] is True,
           comp2.get("primary_error"))
    expect("compile fail: status needs_review", r2["status"] == "needs_review", r2["status"])
    expect("compile fail: K01 review", _checks_by_id(r2)["K01"]["status"] == "review")
    rb2 = RC.check_result(out2, inp, work2)
    expect("compile fail: read-back passes", rb2["verdict"] == "pass", rb2["failed"][:3])

    # unavailable
    res3, r3, out3, work3 = _run(tmp, "compile_none", inp, tool="none")
    expect("compile none: toolchain_unavailable with no fabrication",
           r3["compile"]["status"] == "toolchain_unavailable"
           and r3["compile"]["verified_by"] == "static_structural_only"
           and r3["compile"]["claims_compiled_pdf"] is False
           and r3["compile"]["attempted"] is False)


def test_template(tmp):
    inp = pathlib.Path(tmp) / "in_tmpl"
    fixtures.write_valid_case(inp)
    (inp / "myclass.cls").write_text(
        "\\ProvidesClass{myclass}\n\\LoadClass{article}\n% synthetic template for tests\n",
        encoding="utf-8")
    res, r, out, work = _run(tmp, "tmpl_mismatch", inp)
    c13 = _checks_by_id(r)["C13"]
    expect("template: supplied class auto-selected and recorded",
           c13["status"] == "pass"
           and any(x["rule"] == "switch_documentclass" for x in r["repairs"]["records"])
           and "\\documentclass{myclass}" in (out / "manuscript" / "manuscript.tex").read_text(encoding="utf-8"),
           (c13["status"], r["repairs"]["rules"]))
    # explicit --no-repair leaves the mismatch reported -> C13 review
    inp_no = pathlib.Path(tmp) / "in_tmpl_norepair"
    fixtures.write_valid_case(inp_no)
    (inp_no / "myclass.cls").write_text("\\ProvidesClass{myclass}\n\\LoadClass{article}\n", encoding="utf-8")
    out_nr = pathlib.Path(tmp) / "tmpl_norepair" / "out"
    work_nr = pathlib.Path(tmp) / "tmpl_norepair" / "work"
    with toolchain_env("none"):
        P.run_pipeline(inp_no, work_nr, out_nr, repair=False)
    r_nr = C.read_json(out_nr / "result.json", {})
    expect("template: --no-repair still reports C13 review",
           _checks_by_id(r_nr)["C13"]["status"] == "review")
    # switch documentclass to myclass -> passes
    src = (inp / "manuscript.tex").read_text(encoding="utf-8").replace(
        "\\documentclass{article}", "\\documentclass{myclass}")
    (inp / "manuscript.tex").write_text(src, encoding="utf-8")
    res2, r2, out2, work2 = _run(tmp, "tmpl_match", inp)
    expect("template: matching class passes", _checks_by_id(r2)["C13"]["status"] == "pass")
    expect("template: class file copied to editable tree",
           (out2 / "manuscript" / "myclass.cls").is_file())


def test_repair_completion(tmp):
    inp = pathlib.Path(tmp) / "in_complete"
    inp.mkdir(parents=True, exist_ok=True)
    C.write_json(inp / "case.json", {
        "case_id": "T-COMPLETE",
        "task": "Complete the manuscript from the supplied material.",
        "required_fields": ["title", "author", "abstract", "keywords"],
        "required_sections": ["Introduction", "Methods", "Conclusion"],
        "output_contract": fixtures.DEFAULT_CONTRACT,
    })
    (inp / "task.md").write_text("# Task\n\nThe manuscript must include an abstract and a Conclusion section.\n",
                                 encoding="utf-8")
    C.write_json(inp / "material.json", {
        "title": "Synthetic Completion Source",
        "abstract": "This synthetic abstract reports a measured value of 7 units.",
        "keywords": ["synthetic", "completion"],
        "sections": [
            {"heading": "Introduction", "paragraphs": ["Intro text with value 7."]},
            {"heading": "Methods", "paragraphs": ["Methods text with value 7."]},
            {"heading": "Conclusion", "paragraphs": [
                "The synthetic completion run finished with value 7."]},
        ],
    })
    (inp / "manuscript.tex").write_text(
        "\\documentclass{article}\n\\title{Synthetic Completion Source}\n\\author{Test Author}\n"
        "\\begin{document}\n\\maketitle\n\\section{Introduction}\nIntro text with value 7.\n"
        "\\section{Methods}\nMethods text with value 7.\n\\end{document}\n", encoding="utf-8")
    original = (inp / "manuscript.tex").read_text(encoding="utf-8")
    res, r, out, work = _run(tmp, "complete", inp)
    rules = r["repairs"]["rules"]
    expect("completion: abstract filled from material",
           "fill_abstract_from_material" in rules, rules)
    expect("completion: keywords filled from material",
           "fill_keywords_from_material" in rules, rules)
    expect("completion: Conclusion section filled from material",
           "fill_required_section_from_material" in rules, rules)
    checks = _checks_by_id(r)
    expect("completion: C05/C06 pass after completion",
           checks["C05"]["status"] == "pass" and checks["C06"]["status"] == "pass",
           (checks["C05"]["status"], checks["C06"]["status"]))
    expect("completion: status not insufficient_evidence", r["status"] != "insufficient_evidence", r["status"])
    expect("completion: input manuscript untouched",
           (inp / "manuscript.tex").read_text(encoding="utf-8") == original)
    text = (out / "manuscript" / "manuscript.tex").read_text(encoding="utf-8")
    expect("completion: inserted section carries @source marker",
           "\\section{Conclusion}" in text and "% @source material.json#/sections/2/paragraphs/0" in text,
           text[-400:])
    rb = RC.check_result(out, inp, work)
    expect("completion: read-back passes (quotes re-verified)", rb["verdict"] == "pass", rb["failed"][:3])
    # idempotent on rerun (preserved output, no new repairs)
    res2, r2, out2, work2 = _run(tmp, "complete", inp)
    expect("completion: rerun is idempotent",
           (out2 / "manuscript" / "manuscript.tex").read_text(encoding="utf-8") == text)


def test_tables_math(tmp):
    inp = pathlib.Path(tmp) / "in_tables"
    inp.mkdir(parents=True, exist_ok=True)
    C.write_json(inp / "case.json", {"case_id": "T-TABLE", "output_contract": fixtures.DEFAULT_CONTRACT})
    (inp / "manuscript.tex").write_text(r"""\documentclass{article}
\begin{document}
\title{Tables and Math}\author{A}\maketitle
\section{Results}
\begin{table}[htbp]
\caption{Synthetic table}\label{tab:t}
\begin{tabular}{lc}
A & 1 \\
B & 2 & 3 \\
\end{tabular}
\end{table}
\begin{table}[htbp]
\caption{Wide}\label{tab:w}
\resizebox{\linewidth}{!}{\begin{tabular}{p{10cm}p{12cm}} x & y \\ \end{tabular}}
\end{table}
\begin{equation}\label{eq:a}\label{eq:b} a = b \end{equation}
\begin{equation*}\label{eq:s} c = d \end{equation*}
\end{document}
""", encoding="utf-8")
    res, r, out, work = _run(tmp, "tables", inp)
    c11 = _checks_by_id(r)["C11"]
    msgs = " | ".join(i["message"] for i in c11["issues"])
    expect("tables: row wider than column spec found (major)",
           "uses 3 column(s) but the column spec declares 2" in msgs
           and any(i["severity"] == "major" and "column spec" in i["message"] for i in c11["issues"]),
           msgs[:200])
    expect("tables: fixed width overflow found (major)",
           "above the 469.0 pt text-width guard" in msgs, msgs[:200])
    expect("tables: resizebox scaling flagged (minor)",
           any(i["severity"] == "minor" and "\\resizebox" in i["message"] for i in c11["issues"]),
           msgs[:200])
    expect("tables: structural.tables recorded",
           len(r["structural"].get("tables") or []) == 2
           and r["structural"]["tables"][0]["columns"] == 2)
    c04 = _checks_by_id(r)["C04"]
    c04_msgs = " | ".join(i["message"] for i in c04["issues"])
    expect("math: multiple labels in one equation flagged",
           "2 labels" in c04_msgs, c04_msgs[:200])
    expect("math: label in starred equation flagged",
           "starred equation*" in c04_msgs, c04_msgs[:200])
    expect("math: structural.math records environments",
           len((r["structural"].get("math") or {}).get("environments") or []) == 2)
    rb = RC.check_result(out, inp, work)
    expect("tables: read-back passes", rb["verdict"] == "pass", rb["failed"][:3])


def test_requirements(tmp):
    inp = pathlib.Path(tmp) / "in_req"
    inp.mkdir(parents=True, exist_ok=True)
    C.write_json(inp / "case.json", {"case_id": "T-REQ", "output_contract": fixtures.DEFAULT_CONTRACT})
    (inp / "task.md").write_text(
        "# Task\n\nThe manuscript must include a table and an equation, and must cite the supplied references.\n",
        encoding="utf-8")
    C.write_json(inp / "material.json", {
        "title": "Requirement Fixture",
        "abstract": "Synthetic abstract with value 42.7.",
        "sections": [{"heading": "Results", "paragraphs": [
            "The measured score is 42.7 on the synthetic split."]}],
    })
    (inp / "references.bib").write_text(
        "@article{ref2024,\n  author = {Doe, J.},\n  title = {Synthetic Study},\n"
        "  year = {2024},\n  journal = {J. Synth.}\n}\n", encoding="utf-8")
    (inp / "manuscript.tex").write_text(
        "\\documentclass{article}\n\\title{Requirement Fixture}\n\\author{A}\n"
        "\\begin{document}\n\\maketitle\n\\section{Results}\n"
        "The measured score is 42.7 on the synthetic split.\n\\end{document}\n", encoding="utf-8")
    res, r, out, work = _run(tmp, "req_unmet", inp)
    unmet = {x["kind"] for x in r["task_requirements"] if x["status"] == "unmet"}
    expect("requirements: table/equation/citations unmet detected",
           {"table", "math", "citations"} <= unmet, sorted(unmet))
    c15 = _checks_by_id(r)["C15"]
    expect("requirements: C15 review with major issues and remediation",
           c15["status"] == "review" and len(c15["issues"]) >= 3
           and all(i["severity"] == "major" and i.get("suggestion") for i in c15["issues"]),
           [(i["severity"], i["message"]) for i in c15["issues"]])
    expect("requirements: status needs_review", r["status"] == "needs_review", r["status"])
    expect("requirements: suggested_fixes carry unmet_requirement",
           any(x.get("finding") == "unmet_requirement" for x in r["structural"]["suggested_fixes"]))
    # complete the manuscript from material and re-run
    tex_path = out / "manuscript" / "manuscript.tex"
    C.write_json(inp / "material.json", {
        "title": "Requirement Fixture",
        "abstract": "Synthetic abstract with value 42.7.",
        "sections": [{"heading": "Results", "paragraphs": [
            "The measured score is 42.7 on the synthetic split.",
            "The baseline reaches 43.1 on the same split."]}],
    })
    completed = (
        "\\documentclass{article}\n\\title{Requirement Fixture}\n\\author{A}\n"
        "\\begin{document}\n\\maketitle\n\\section{Results}\n"
        "The measured score is 42.7 on the synthetic split~\\cite{ref2024}.\n"
        "\\begin{equation}\\label{eq:score} s = 42.7 \\end{equation}\n"
        "\\begin{table}[htbp]\n\\caption{Synthetic result}\\label{tab:score}\n"
        "\\begin{tabular}{lc}\nMethod & Score \\\\\nSynthetic & 43.1 \\\\\n\\end{tabular}\n"
        "\\end{table}\n"
        "The baseline reaches 43.1 on the same split.\n"
        "\\bibliographystyle{plain}\n\\bibliography{references}\n"
        "\\end{document}\n")
    tex_path.write_text(completed, encoding="utf-8")
    res2, r2, out2, work2 = _run(tmp, "req_unmet", inp)
    reqs2 = {x["kind"]: x["status"] for x in r2["task_requirements"]}
    expect("requirements: completed manuscript meets all C15 requirements",
           reqs2.get("table") == "met" and reqs2.get("math") == "met"
           and reqs2.get("citations") == "met" and _checks_by_id(r2)["C15"]["issues"] == [],
           reqs2)
    rb = RC.check_result(out2, inp, work2)
    expect("requirements: read-back passes", rb["verdict"] == "pass", rb["failed"][:3])


def _minimal_pdf(path, sentences):
    """Write a tiny deterministic one-page PDF with a text layer (pure stdlib)."""
    content = ["BT /F1 12 Tf 72 720 Td"]
    first = True
    for s in sentences:
        esc = s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if first:
            content.append("(%s) Tj" % esc)
            first = False
        else:
            content.append("0 -16 Td (%s) Tj" % esc)
    content.append("ET")
    stream = "\n".join(content).encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref_pos = len(out)
    out += b"xref\n0 %d\n" % (len(objs) + 1)
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref_pos)
    pathlib.Path(path).write_bytes(bytes(out))


def test_pdf_material(tmp):
    import tex_pdf
    pdf_path = pathlib.Path(tmp) / "paper.pdf"
    _minimal_pdf(pdf_path, [
        "Abstract",
        "We report a measured score of 42.7 on 512 synthetic papers.",
        "1 Introduction",
        "Scientific summarisation requires long context models and careful evaluation on 512 papers.",
        "2 Methods",
        "We train a 12-layer transformer with 8 heads and a window of 64 tokens.",
        "3 Results",
        "Sparse attention reaches 43.1 on the same benchmark of 512 papers.",
        "4 Conclusion",
        "Sparse attention is efficient on long synthetic inputs.",
    ])
    ext = tex_pdf.extract_text(pdf_path, min_chars=100)
    expect("pdf: pure-python extraction succeeds", ext["ok"] and ext["method"] in ("pure_python", "pdftotext"),
           {k: v for k, v in ext.items() if k != "text"})
    expect("pdf: extracted text contains the sentence and page marker",
           "42.7" in ext["text"] and "=== page 1 ===" in ext["text"], ext["text"][:120])
    # a PDF without text layer stays a graphic with a warning (honest)
    blank = pathlib.Path(tmp) / "scan.pdf"
    _minimal_pdf(blank, [])
    ext_blank = tex_pdf.extract_text(blank, min_chars=100)
    expect("pdf: text-less PDF reported honestly as not extracted",
           ext_blank["ok"] is False and ext_blank["chars"] < 100 and ext_blank["warnings"],
           ext_blank["warnings"])
    inp = pathlib.Path(tmp) / "in_pdf"
    inp.mkdir(parents=True, exist_ok=True)
    C.write_json(inp / "case.json", {"case_id": "T-PDF", "output_contract": fixtures.DEFAULT_CONTRACT})
    (inp / "task.md").write_text("# Task\n\nWrite a LaTeX manuscript from the supplied paper PDF.\n",
                                 encoding="utf-8")
    (inp / "paper.pdf").write_bytes(pdf_path.read_bytes())
    res, r, out, work = _run(tmp, "pdf", inp)
    expect("pdf: PDF classified as material and main.tex assembled",
           (out / "manuscript" / "main.tex").is_file()
           and any(e.get("chars", 0) > 0 for e in r["evidence"].get("pdf_extractions") or []),
           r["evidence"].get("pdf_extractions"))
    text = (out / "manuscript" / "main.tex").read_text(encoding="utf-8")
    expect("pdf: assembled sections come from PDF headings",
           "\\section{Introduction}" in text and "\\section{Methods}" in text,
           text[:300])
    expect("pdf: pdf locator kind recorded",
           "pdf_extracted_text_line_range" in (r["evidence"].get("locator_kinds") or []),
           r["evidence"].get("locator_kinds"))
    rb = RC.check_result(out, inp, work)
    expect("pdf: read-back passes", rb["verdict"] == "pass", rb["failed"][:3])


def test_tamper(tmp):
    inp = fixtures.write_valid_case(pathlib.Path(tmp) / "in_tamper")
    res, r, out, work = _run(tmp, "tamper", inp)
    r["measured"]["checks"] = 999
    C.write_json(out / "result.json", r)
    rb = RC.check_result(out, inp, work)
    expect("tamper: read-back flags measured mismatch", rb["verdict"] == "review"
           and any("measured counts" in f for f in rb["failed"]), rb["failed"][:3])
    # restore valid then tamper claim honesty
    res2, r2, out2, work2 = _run(tmp, "tamper2", inp)
    r2["compile"]["claims_compiled_pdf"] = True
    C.write_json(out2 / "result.json", r2)
    rb2 = RC.check_result(out2, inp, work2)
    expect("tamper: read-back flags fabricated PDF claim", rb2["verdict"] == "review"
           and any("claims_compiled_pdf" in f for f in rb2["failed"]), rb2["failed"][:3])


def test_empty_and_error(tmp):
    empty_in = pathlib.Path(tmp) / "empty_in"
    empty_in.mkdir(parents=True, exist_ok=True)
    res, r, out, work = _run(tmp, "empty", empty_in)
    expect("empty input: unable_to_judge", r["status"] == "unable_to_judge", r["status"])
    expect("empty input: result.json still written", (out / "result.json").is_file())
    res2, r2, out2, work2 = _run(tmp, "missing_dir", pathlib.Path(tmp) / "does_not_exist")
    expect("missing input dir: unable_to_judge", r2["status"] == "unable_to_judge", r2["status"])
    # malformed json material still handled
    bad = pathlib.Path(tmp) / "bad_json"
    fixtures.write_valid_case(bad)
    (bad / "material.json").write_text("{not valid json", encoding="utf-8")
    res3, r3, out3, work3 = _run(tmp, "bad_json", bad)
    expect("bad JSON material: pipeline completes with a declared status",
           r3["status"] in C.load_policy()["statuses"], r3["status"])


def main(argv=None):
    ap = argparse.ArgumentParser(description="Deterministic self-test (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    global CHECKS
    CHECKS = []
    tmp = tempfile.mkdtemp(prefix="latex-skill-selftest-")
    try:
        test_core()
        _, out, work = test_valid(tmp)
        test_defect(tmp)
        test_missing(tmp)
        test_materials(tmp)
        test_claims_and_markers(tmp)
        test_refresh(tmp)
        test_toolchain(tmp)
        test_template(tmp)
        test_repair_completion(tmp)
        test_tables_math(tmp)
        test_requirements(tmp)
        test_pdf_material(tmp)
        test_tamper(tmp)
        test_empty_and_error(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    passed = sum(1 for c in CHECKS if c["ok"])
    payload = {
        "suite": "self_test",
        "verdict": "PASS" if passed == len(CHECKS) else "FAIL",
        "passed": passed,
        "total": len(CHECKS),
        "failed": [c for c in CHECKS if not c["ok"]],
        "checks": CHECKS,
        "advisory": True,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print("self_test=%s passed=%d/%d" % (payload["verdict"], passed, len(CHECKS)))
        for c in payload["failed"]:
            print("  FAIL", c["name"], "-", c["detail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
