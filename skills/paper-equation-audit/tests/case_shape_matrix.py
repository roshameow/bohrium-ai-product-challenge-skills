#!/usr/bin/env python3
"""case_shape_matrix.py - exercise the pipeline across input shapes (advisory).

Builds synthetic shapes, runs eq_pipeline.py via `python -X utf8` (from a
different cwd for at least one shape), and asserts honest statuses, counts and
findings.  Always exits 0; prints a JSON report.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import shutil
from pathlib import Path

sys.dont_write_bytecode = True

TESTS_DIR = Path(__file__).resolve().parent
PKG_ROOT = TESTS_DIR.parent
SCRIPTS = PKG_ROOT / "scripts"
sys.path.insert(0, str(TESTS_DIR))

import fixtures as FX


class Checker:
    def __init__(self):
        self.assertions = 0
        self.failed = 0
        self.failures = []
        self.shapes = {}

    def ok(self, shape, cond, name, detail=""):
        self.assertions += 1
        rec = self.shapes.setdefault(shape, {"assertions": 0, "failed": 0})
        rec["assertions"] += 1
        if not cond:
            self.failed += 1
            rec["failed"] += 1
            self.failures.append({"shape": shape, "name": name, "detail": str(detail)[:240]})
        return bool(cond)


def run_shape(shape, builder, cwd=None, **kwargs):
    tmp = Path(tempfile.mkdtemp(prefix="eq_shape_"))
    inp, work, out = builder(tmp, **kwargs)
    try:
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPTS / "eq_pipeline.py"), "run",
             "--input", str(inp), "--work", str(work), "--output-dir", str(out)],
            capture_output=True, text=True, timeout=120, cwd=cwd)
        result = None
        rp = out / "result.json"
        if rp.is_file():
            try:
                result = json.loads(rp.read_text(encoding="utf-8"))
            except Exception:
                result = None
        extras = {
            "result_json": rp.is_file(),
            "result_md": (out / "result.md").is_file(),
            "result_md_chars": len((out / "result.md").read_text(encoding="utf-8")) if (out / "result.md").is_file() else 0,
        }
        return proc, result, extras
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def has_rule(result, rid):
    return any(f.get("rule_id") == rid for f in (result or {}).get("findings", []))


def main():
    c = Checker()
    # 1. full MathML + notes + plan + contract
    proc, res, extra = run_shape("mathml_full", FX.write_full_case)
    c.ok("mathml_full", proc.returncode == 0, "rc 0", proc.stderr[:200])
    c.ok("mathml_full", res and res.get("status") == "answered", "status answered", res and (res.get("status"), res.get("status_reason")))
    c.ok("mathml_full", res and len(res.get("equations", [])) == 2, "two equations")
    c.ok("mathml_full", res and res["summary"]["equations_by_format"]["mathml"] == 2, "both mathml")
    c.ok("mathml_full", res and all(cd["verdict"] == "pass" for cd in res["checks"]["dimension"]), "dimension pass")
    c.ok("mathml_full", res and res["contract_meta"]["unmapped"] == [], "contract fully mapped")
    c.ok("mathml_full", res and res["derivation"]["status"] == "steps_verified", "derivation verified")
    c.ok("mathml_full", extra.get("result_md") and extra.get("result_md_chars", 0) > 2000, "result.md exists with content", extra)
    # 2. complex MathML: subsup, sqrt, fenced, table, greek, text
    proc, res, extra = run_shape("mathml_complex", FX.write_complex_mathml_case)
    c.ok("mathml_complex", proc.returncode == 0, "rc 0")
    c.ok("mathml_complex", res and len(res.get("equations", [])) == 1, "one equation")
    if res and res.get("equations"):
        m = res["equations"][0]["metrics"]
        c.ok("mathml_complex", m.get("subsups", 0) >= 1, "subsup metric", m)
        c.ok("mathml_complex", m.get("sqrts", 0) >= 1, "sqrt metric", m)
        c.ok("mathml_complex", m.get("fenced", 0) >= 1, "fenced metric", m)
        c.ok("mathml_complex", m.get("tables", 0) >= 1, "table metric", m)
        c.ok("mathml_complex", m.get("greek_identifiers", 0) >= 2, "greek identifiers", m)
    else:
        c.ok("mathml_complex", False, "equation missing")
    # 3. LaTeX delimiters in task.md
    proc, res, extra = run_shape("latex_delimiters", FX.write_latex_case)
    c.ok("latex_delimiters", proc.returncode == 0, "rc 0")
    c.ok("latex_delimiters", res and len(res.get("equations", [])) >= 2, ">=2 latex equations", res and len(res.get("equations", [])))
    c.ok("latex_delimiters", res and res["summary"]["equations_by_format"]["latex"] >= 1, "latex format counted")
    c.ok("latex_delimiters", res and all(e.get("canonical_latex") for e in res.get("equations", [])), "canonical latex present")
    # 4. plain-text only
    proc, res, extra = run_shape("plain_only", FX.write_plain_case)
    c.ok("plain_only", proc.returncode == 0, "rc 0")
    c.ok("plain_only", res and len(res.get("equations", [])) >= 3, ">=3 plain equations", res and len(res.get("equations", [])))
    c.ok("plain_only", res and res["summary"]["equations_by_format"]["plain"] >= 3, "plain format counted")
    c.ok("plain_only", res and res.get("status") == "partial", "plain-only status partial", res and res.get("status"))
    c.ok("plain_only", res and "plain-text" in str(res.get("status_reason", "")), "plain-only reason recorded")
    # 5. unicode greek + minus
    proc, res, extra = run_shape("unicode_math", FX.write_unicode_case)
    c.ok("unicode_math", proc.returncode == 0, "rc 0")
    c.ok("unicode_math", res and len(res.get("equations", [])) >= 2, ">=2 unicode equations")
    c.ok("unicode_math", res and any("\\alpha" in e.get("canonical_latex", "") for e in res.get("equations", [])), "greek latex restored")
    c.ok("unicode_math", res and res.get("status") == "partial", "unicode plain only -> partial")
    # 6. missing branch with explicit metrics/conditions
    proc, res, extra = run_shape("missing_branch", FX.write_missing_case)
    c.ok("missing_branch", proc.returncode == 0, "rc 0")
    c.ok("missing_branch", res and res.get("status") == "insufficient_evidence", "status insufficient_evidence", res and res.get("status"))
    c.ok("missing_branch", res and len(res.get("equations", [])) == 0, "zero equations fabricated")
    c.ok("missing_branch", res and len(res.get("variables", [])) == 0, "zero variables fabricated")
    c.ok("missing_branch", res and has_rule(res, "H01") and has_rule(res, "H02"), "H01+H02 findings")
    em = (res or {}).get("checks", {}).get("explicit_metrics", [])
    c.ok("missing_branch", any(x.get("field", "").endswith("accuracy") and x.get("verdict") == "pass" for x in em), "accuracy condition pass", em)
    c.ok("missing_branch", any(x.get("field", "").endswith("macro_f1") and x.get("verdict") == "fail" for x in em), "macro_f1 condition fail", em)
    c.ok("missing_branch", has_rule(res, "M01"), "M01 finding recorded")
    c.ok("missing_branch", res and all(v.get("definition") is None for v in res.get("variables", [])), "no fabricated variables")
    # 7. missing branch without explicit metrics
    proc, res, extra = run_shape("missing_no_metrics", FX.write_missing_case, with_metrics=False)
    c.ok("missing_no_metrics", proc.returncode == 0, "rc 0")
    c.ok("missing_no_metrics", res and res.get("status") == "insufficient_evidence", "insufficient_evidence", res and res.get("status"))
    c.ok("missing_no_metrics", res and len(res.get("checks", {}).get("explicit_metrics", [])) == 0, "no metric checks fabricated")
    # 8. malformed XML + fallback latex
    proc, res, extra = run_shape("malformed_xml", FX.write_malformed_xml_case)
    c.ok("malformed_xml", proc.returncode == 0, "rc 0")
    c.ok("malformed_xml", res and has_rule(res, "P01"), "P01 finding recorded")
    c.ok("malformed_xml", res and res["summary"]["equations_by_format"]["latex"] >= 1, "latex fallback parsed")
    c.ok("malformed_xml", res and res.get("status") in ("partial", "answered", "insufficient_evidence"), "honest status")
    # 9. empty input -> unable_to_judge
    proc, res, extra = run_shape("empty_input", FX.write_empty_case)
    c.ok("empty_input", proc.returncode == 0, "rc 0")
    c.ok("empty_input", res and res.get("status") == "unable_to_judge", "status unable_to_judge", res and res.get("status"))
    c.ok("empty_input", res and len(res.get("equations", [])) == 0, "no equations")
    c.ok("empty_input", res and res.get("contract", {}).get("case_id") is not None, "case_id present in contract")
    # 10. missing case.json
    proc, res, extra = run_shape("missing_case_json", FX.write_missing_case_json)
    c.ok("missing_case_json", proc.returncode == 0, "rc 0")
    c.ok("missing_case_json", res and len(res.get("equations", [])) >= 1, "equations still parsed")
    c.ok("missing_case_json", has_rule(res, "H04"), "H04 finding for no output_contract")
    c.ok("missing_case_json", res and res["contract"].get("case_id"), "case_id derived")
    # 11. contract unmappable required field
    proc, res, extra = run_shape("contract_unmappable", FX.write_full_case, contract={
        "status": "string", "parsed_equations": "array", "mystery_required": {"type": "string", "required": True}})
    c.ok("contract_unmappable", proc.returncode == 0, "rc 0")
    c.ok("contract_unmappable", res and res.get("status") == "partial", "partial status", res and res.get("status"))
    c.ok("contract_unmappable", res and res["contract"].get("mystery_required") is None, "unmapped field null")
    c.ok("contract_unmappable", has_rule(res, "H03"), "H03 finding")
    c.ok("contract_unmappable", any("mystery_required" in str(u.get("field")) for u in (res or {}).get("uncertainty", [])), "uncertainty entry")
    # 12. bad quote in symbol notes
    proc, res, extra = run_shape("bad_quote_notes", FX.write_bad_quote_notes_case)
    c.ok("bad_quote_notes", proc.returncode == 0, "rc 0")
    c.ok("bad_quote_notes", has_rule(res, "Y05"), "Y05 finding")
    ek = [v for v in (res or {}).get("variables", []) if v.get("name") == "E_k"]
    c.ok("bad_quote_notes", ek and ek[0].get("basis") == "context_inference" and ek[0].get("verified") is False, "downgraded basis", ek[:1])
    c.ok("bad_quote_notes", res and res.get("status") == "partial", "partial status")
    # 13. bad derivation steps
    proc, res, extra = run_shape("bad_derivation", FX.write_bad_derivation_case)
    c.ok("bad_derivation", proc.returncode == 0, "rc 0")
    c.ok("bad_derivation", has_rule(res, "R02") and has_rule(res, "R03"), "R02+R03 findings")
    c.ok("bad_derivation", res and res["derivation"]["status"] == "partial", "derivation partial")
    steps = {s["step_id"]: s for s in (res or {}).get("derivation", {}).get("steps", [])}
    c.ok("bad_derivation", steps.get("s1", {}).get("verdict") == "fail", "wrong transform fails")
    c.ok("bad_derivation", steps.get("s2", {}).get("verdict") == "fail", "bad quote fails")
    c.ok("bad_derivation", steps.get("s3", {}).get("verdict") == "pass" and steps.get("s3", {}).get("basis") == "assumption", "assumption passes")
    # 14. numeric substitution
    proc, res, extra = run_shape("substitution", FX.write_substitution_case)
    c.ok("substitution", proc.returncode == 0, "rc 0")
    ns = (res or {}).get("checks", {}).get("numeric_substitution", [])
    c.ok("substitution", any(x.get("verdict") == "pass" and x.get("equation_id", "").startswith("eq-001") for x in ns), "pass substitution", ns[:2])
    proc, res, extra = run_shape("substitution_fail", FX.write_substitution_case, values={"m": 2.0, "v": 3.0, "E_k": 10.0})
    c.ok("substitution_fail", has_rule(res, "A03"), "A03 finding on wrong substitution")
    # 15. many equations within limits
    proc, res, extra = run_shape("many_equations", FX.write_many_equations_case, count=12)
    c.ok("many_equations", proc.returncode == 0, "rc 0")
    c.ok("many_equations", res and len(res.get("equations", [])) == 12, "12 equations parsed", res and len(res.get("equations", [])))
    c.ok("many_equations", res and res["summary"]["equations_by_format"]["mathml"] == 12, "12 mathml")
    c.ok("many_equations", res and not has_rule(res, "P09"), "no truncation finding")
    # 16. different cwd invocation (documented python -X utf8 from /tmp)
    proc, res, extra = run_shape("different_cwd", FX.write_full_case, cwd="/tmp")
    c.ok("different_cwd", proc.returncode == 0, "rc 0 from /tmp", proc.stderr[:200])
    c.ok("different_cwd", res and res.get("status") == "answered", "answered from /tmp")
    # 17. result.md + readback on the full case
    proc, res, extra = run_shape("readback", FX.write_full_case)
    c.ok("readback", res is not None, "result json loaded")
    c.ok("readback", all(k in (res or {}) for k in ("schema", "skill", "case_id", "status", "status_reason", "summary", "contract",
                                                   "equations", "variables", "derivation", "checks", "findings", "uncertainty",
                                                   "sources", "change_records", "limitations")), "all required top-level keys present")

    report = {
        "status": "PASS" if c.failed == 0 else "FAIL",
        "assertions": c.assertions,
        "passed": c.assertions - c.failed,
        "failed": c.failed,
        "shapes": c.shapes,
        "failures": c.failures[:30],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "exception": str(exc), "advisory": True}))
        sys.exit(0)
