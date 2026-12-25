#!/usr/bin/env python3
"""case_shape_matrix.py - run the shipped pipeline over 15 input shapes.

Every shape must complete without raising, write result.json with a declared
status, preserve case_id when supplied, emit attributed decisions/checks/
abstentions/change records, write the declared output files and never refuse
(exit 0). Diagnostic only: always exits 0.

  python3 tests/case_shape_matrix.py --json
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
sys.path.insert(0, str(HERE))

import texcore as C  # noqa: E402
import latex_pipeline as P  # noqa: E402
import result_check as RC  # noqa: E402
import fixtures  # noqa: E402

ASSERTIONS = []
SHAPES = []


def expect(shape, name, cond, detail=""):
    ASSERTIONS.append({"shape": shape, "assertion": name, "ok": bool(cond),
                       "detail": str(detail)[:240]})


@contextlib.contextmanager
def no_toolchain():
    orig = shutil.which
    shutil.which = lambda name, path=None: None
    try:
        yield
    finally:
        shutil.which = orig


def _write(path, text):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def run_shape(name, tmp, input_dir, policy, claims=None, refresh=False, specific=None):
    out = tmp / name / "out"
    work = tmp / name / "work"
    try:
        with no_toolchain():
            res = P.run_pipeline(str(input_dir), str(work), str(out), claims=claims,
                                 refresh=refresh)
        ok_exc = True
        err = ""
    except Exception as exc:  # noqa: BLE001
        res = {}
        ok_exc = False
        err = "%s: %s" % (type(exc).__name__, exc)
    result_path = out / "result.json"
    payload = C.read_json(result_path, {})
    expect(name, "pipeline completes without raising", ok_exc, err)
    expect(name, "result.json written", result_path.is_file())
    expect(name, "returned ok True", res.get("ok") is True, res.get("error"))
    expect(name, "status is a declared value", payload.get("status") in policy["statuses"],
           payload.get("status"))
    expect(name, "status_reason present", bool(str(payload.get("status_reason") or "").strip()))
    expect(name, "case_id present", bool(str(payload.get("case_id") or "").strip()),
           payload.get("case_id"))
    expect(name, "required result fields present",
           all(k in payload for k in policy.get("result_required_fields") or []),
           [k for k in policy.get("result_required_fields") or [] if k not in payload])
    expect(name, "all declared output files written",
           all((out / f).is_file() for f in ("result.json", "summary.md", "structural-report.json",
                                             "provenance.json", "compile-report.json", "changes.json")))
    expect(name, "decisions carry {field, offending_value, limit}", all(
        all(k in d for k in ("code", "field", "offending_value", "limit"))
        for d in payload.get("decisions") or []))
    checks = (payload.get("structural") or {}).get("checks") or []
    expect(name, "checks carry ids/status/basis", len(checks) > 0 and all(
        c.get("check_id") and c.get("status") in policy["check_statuses"]
        and all(k in (c.get("basis") or {}) for k in ("field", "offending_value", "limit"))
        for c in checks))
    expect(name, "abstentions carry reason + basis", all(
        a.get("reason") and all(k in a for k in ("field", "offending_value", "limit"))
        for a in payload.get("abstentions") or []))
    expect(name, "measured counts equal real arrays", (
        payload.get("measured", {}).get("checks") == len(checks)
        and payload.get("measured", {}).get("abstentions") == len(payload.get("abstentions") or [])
        and payload.get("measured", {}).get("decisions") == len(payload.get("decisions") or [])
        and payload.get("measured", {}).get("change_records") == len(payload.get("change_records") or [])))
    expect(name, "compile status declared", (payload.get("compile") or {}).get("status")
           in policy["compile_statuses"], (payload.get("compile") or {}).get("status"))
    if payload.get("status") != "unable_to_judge":
        rb = RC.check_result(out, input_dir, work, policy)
        expect(name, "read-back verdict is pass or review", rb.get("verdict") in ("pass", "review"),
               rb.get("failed"))
    if specific:
        specific(payload, res, out, work)
    SHAPES.append({"shape": name, "status": payload.get("status"),
                   "checks": len(checks), "abstentions": len(payload.get("abstentions") or []),
                   "units": payload.get("provenance", {}).get("units_total", 0)})
    return payload


def main(argv=None):
    ap = argparse.ArgumentParser(description="Input-shape matrix (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = C.load_policy()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="latex-shapes-"))
    try:
        # 1 valid standard
        d1 = fixtures.write_valid_case(tmp / "in1")
        def s1(p, r, o, w):
            expect("standard_valid", "status verified_static", p["status"] == "verified_static")
            expect("standard_valid", "all 8 contract fields present",
                   all(f in p for f in fixtures.DEFAULT_CONTRACT))
        run_shape("standard_valid", tmp, d1, policy, specific=s1)

        # 2 defect
        d2 = fixtures.write_defect_case(tmp / "in2")
        def s2(p, r, o, w):
            expect("defective", "status needs_review", p["status"] == "needs_review")
            expect("defective", "many major findings", p["measured"]["major_findings"] >= 10)
        run_shape("defective", tmp, d2, policy, specific=s2)

        # 3 missing required
        d3 = fixtures.write_missing_case(tmp / "in3")
        def s3(p, r, o, w):
            expect("missing_required", "status insufficient_evidence", p["status"] == "insufficient_evidence")
            expect("missing_required", "critical abstentions >= 1", p["measured"]["critical_abstentions"] >= 1)
        run_shape("missing_required", tmp, d3, policy, specific=s3)

        # 4 materials only (JSON)
        d4 = fixtures.write_materials_case(tmp / "in4")
        def s4(p, r, o, w):
            expect("materials_json", "assembled status verified_static", p["status"] == "verified_static")
            expect("materials_json", "main.tex written", (o / "manuscript" / "main.tex").is_file())
            expect("materials_json", "explicit markers bound", p["provenance"]["explicit_marker_bound"] > 0)
        run_shape("materials_json", tmp, d4, policy, specific=s4)

        # 5 materials only markdown + case metadata
        d5 = tmp / "in5"
        _write(d5 / "case.json", json.dumps({
            "case_id": "T-MDMAT", "title": "Markdown Material Manuscript",
            "authors": ["MD Author"], "output_contract": fixtures.DEFAULT_CONTRACT}))
        _write(d5 / "task.md", "# Task\n\nAssemble from markdown material.\n")
        _write(d5 / "notes.md", "# Background\n\nThe markdown material reports a value of 31 units.\n\n"
                                 "# Methods\n\nWe checked the markdown paragraphs deterministically.\n")
        def s5(p, r, o, w):
            expect("materials_markdown", "completed with declared status", p["status"] in policy["statuses"])
            expect("materials_markdown", "main.tex assembled", (o / "manuscript" / "main.tex").is_file())
        run_shape("materials_markdown", tmp, d5, policy, specific=s5)

        # 6 single .tex only (no case.json)
        d6 = tmp / "in6"
        _write(d6 / "paper.tex", "\\documentclass{article}\n\\title{Tex Only}\n\\author{A}\n"
                                  "\\begin{document}\n\\maketitle\n\\section{Intro}\nHello world.\n"
                                  "\\end{document}\n")
        def s6(p, r, o, w):
            expect("tex_only", "case_id falls back to dir name", p["case_id"] == "in6", p["case_id"])
            expect("tex_only", "tex copied", (o / "manuscript" / "paper.tex").is_file())
        run_shape("tex_only", tmp, d6, policy, specific=s6)

        # 7 empty directory
        d7 = tmp / "in7"
        d7.mkdir()
        def s7(p, r, o, w):
            expect("empty_dir", "status unable_to_judge", p["status"] == "unable_to_judge")
        run_shape("empty_dir", tmp, d7, policy, specific=s7)

        # 8 nonexistent directory
        d8 = tmp / "in8_does_not_exist"
        def s8(p, r, o, w):
            expect("missing_dir", "status unable_to_judge", p["status"] == "unable_to_judge")
        run_shape("missing_dir", tmp, d8, policy, specific=s8)

        # 9 malformed JSON + binary file in input
        d9 = fixtures.write_valid_case(tmp / "in9")
        _write(d9 / "extra.json", "{ malformed json")
        (d9 / "binary.bin").write_bytes(b"\x00\x01\x02\xff\xfe\x00")
        def s9(p, r, o, w):
            expect("malformed_and_binary", "completed with declared status", p["status"] in policy["statuses"])
        run_shape("malformed_and_binary", tmp, d9, policy, specific=s9)

        # 10 unreadable claims ledger
        d10 = fixtures.write_valid_case(tmp / "in10")
        bad_claims = tmp / "bad-claims.json"
        _write(bad_claims, "{not json")
        def s10(p, r, o, w):
            expect("bad_claims", "CLAIMS_UNREADABLE decision present",
                   any(d["code"] == "CLAIMS_UNREADABLE" for d in p["decisions"]))
        run_shape("bad_claims", tmp, d10, policy, claims=str(bad_claims), specific=s10)

        # 11 explicit bad marker
        d11 = fixtures.write_valid_case(tmp / "in11")
        tex_path = d11 / "manuscript.tex"
        _write(tex_path, tex_path.read_text(encoding="utf-8").replace(
            "\\section{Conclusion}",
            "% @source material.json#/sections/0/paragraphs/0 :: totally wrong quote not in source\n"
            "\\section{Conclusion}"))
        def s11(p, r, o, w):
            expect("bad_marker", "marker rejected with abstention",
                   any(a["reason"].startswith("marker_rejected:") for a in p["abstentions"]))
        run_shape("bad_marker", tmp, d11, policy, specific=s11)

        # 12 long paragraph (10k+ chars)
        d12 = tmp / "in12"
        long_para = ("This is a long synthetic paragraph with value 55. "
                     + ("Additional deterministic filler sentence. " * 220))
        _write(d12 / "case.json", json.dumps({
            "case_id": "T-LONG", "title": "Long Paragraph", "authors": ["Long Author"],
            "output_contract": fixtures.DEFAULT_CONTRACT}))
        _write(d12 / "material.json", json.dumps({
            "title": "Long Paragraph", "sections": [{"heading": "Long", "paragraphs": [long_para]}]}))
        def s12(p, r, o, w):
            expect("long_paragraph", "completes and writes result", p["status"] in policy["statuses"])
            expect("long_paragraph", "provenance units >= 1", p["provenance"]["units_total"] >= 1)
        run_shape("long_paragraph", tmp, d12, policy, specific=s12)

        # 13 template mismatch
        d13 = fixtures.write_valid_case(tmp / "in13")
        _write(d13 / "synthetic.cls", "\\ProvidesClass{synthetic}\n\\LoadClass{article}\n")
        def s13(p, r, o, w):
            checks = {c["check_id"]: c for c in p["structural"]["checks"]}
            expect("template_mismatch", "supplied class auto-selected (C13 pass)",
                   checks["C13"]["status"] == "pass",
                   [(c["check_id"], c["status"]) for c in p["structural"]["checks"]
                    if c["status"] != "pass"])
            expect("template_mismatch", "switch_documentclass repair recorded",
                   any(x["rule"] == "switch_documentclass" for x in p["repairs"]["records"]))
        run_shape("template_mismatch", tmp, d13, policy, specific=s13)

        # 15 supplied PDF paper as the only material (text layer extracted)
        d15 = fixtures.write_pdf_case(tmp / "in15")
        def s15(p, r, o, w):
            expect("pdf_material", "PDF extracted and main.tex assembled",
                   (o / "manuscript" / "main.tex").is_file()
                   and any(e.get("chars", 0) > 0 for e in p["evidence"].get("pdf_extractions") or []))
            expect("pdf_material", "PDF headings become sections",
                   "\\section{Introduction}" in (o / "manuscript" / "main.tex").read_text(encoding="utf-8"))
            expect("pdf_material", "pdf locator kind recorded",
                   "pdf_extracted_text_line_range" in p["evidence"].get("locator_kinds", []))
        run_shape("pdf_material", tmp, d15, policy, specific=s15)

        # 14 no case.json but structured material + explicit markers
        d14 = tmp / "in14"
        _write(d14 / "material.json", json.dumps({
            "title": "No Case File", "authors": ["No Case Author"], "abstract": "Abstract with value 9.",
            "keywords": ["nofile"],
            "sections": [{"heading": "Intro", "paragraphs": ["Material paragraph with value 9."]}]}))
        def s14(p, r, o, w):
            expect("no_case_json", "case_id falls back to dir name", p["case_id"] == "in14", p["case_id"])
            expect("no_case_json", "main.tex assembled", (o / "manuscript" / "main.tex").is_file())
        run_shape("no_case_json", tmp, d14, policy, specific=s14)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for a in ASSERTIONS if a["ok"])
    payload = {
        "suite": "case_shape_matrix",
        "verdict": "PASS" if passed == len(ASSERTIONS) else "FAIL",
        "passed": passed,
        "total": len(ASSERTIONS),
        "shapes": len(SHAPES),
        "shape_summary": SHAPES,
        "failed": [a for a in ASSERTIONS if not a["ok"]],
        "advisory": True,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print("case_shape_matrix=%s passed=%d/%d shapes=%d"
              % (payload["verdict"], passed, len(ASSERTIONS), len(SHAPES)))
        for a in payload["failed"]:
            print("  FAIL", a["shape"], a["assertion"], "-", a["detail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
