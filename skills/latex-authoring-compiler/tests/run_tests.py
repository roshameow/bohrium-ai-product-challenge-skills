#!/usr/bin/env python3
"""run_tests.py - integration scenario suite (advisory, exit 0).

Exercises the documented CLI entry points from a DIFFERENT cwd with
`python3 -X utf8 -B`, checks exit code 0, declared statuses, artefacts,
read-back, claims ledger, refresh flag, examples and package gates.
Deterministic and standard-library only; writes only under temp directories.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import os
import pathlib
import subprocess
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import fixtures  # noqa: E402

CHECKS = []


def expect(name, cond, detail=""):
    CHECKS.append({"name": name, "ok": bool(cond), "detail": str(detail)[:240]})


def _env_without_tex(tmp):
    empty = pathlib.Path(tmp) / "empty-path"
    empty.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["PATH"] = str(empty)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_cmd(script, args, cwd, env, timeout=90):
    cmd = [sys.executable, "-X", "utf8", "-B", str(ROOT / "scripts" / script)] + list(args)
    proc = subprocess.run(cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout)
    out = proc.stdout.decode("utf-8", errors="replace")
    err = proc.stderr.decode("utf-8", errors="replace")
    return proc.returncode, out, err


def run_pipeline_cli(input_dir, out, work, cwd, env, extra=None):
    rc, out_s, err = run_cmd("latex_pipeline.py",
                             ["--input", str(input_dir), "--work", str(work),
                              "--output", str(out), "--json"] + (extra or []),
                             cwd, env)
    payload = {}
    try:
        payload = json.loads(out_s.strip().splitlines()[-1]) if out_s.strip() else {}
    except Exception:  # noqa: BLE001
        payload = {}
    result = {}
    try:
        result = json.loads((pathlib.Path(out) / "result.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        result = {}
    return rc, out_s, err, payload, result


def run_readback(input_dir, out, work, cwd, env):
    rc, out_s, err = run_cmd("result_check.py",
                             ["--input", str(input_dir), "--work", str(work),
                              "--output", str(out), "--json"], cwd, env)
    try:
        payload = json.loads(out_s)
    except Exception:  # noqa: BLE001
        payload = {}
    return rc, payload, err


def main(argv=None):
    ap = argparse.ArgumentParser(description="Integration scenario suite (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    tmp = tempfile.mkdtemp(prefix="latex-skill-runtests-")
    tmp_path = pathlib.Path(tmp)
    env = _env_without_tex(tmp_path)
    cwd = tmp_path / "elsewhere"
    cwd.mkdir()

    try:
        # S1: valid input from a different cwd, absolute entry point
        inp = fixtures.write_valid_case(tmp_path / "s1_in")
        rc, out_s, err, payload, r = run_pipeline_cli(inp, tmp_path / "s1_out",
                                                      tmp_path / "s1_work", cwd, env)
        expect("S1 valid: pipeline exit 0", rc == 0, err[-200:])
        expect("S1 valid: json payload ok", payload.get("ok") is True, payload)
        expect("S1 valid: status verified_static", r.get("status") == "verified_static", r.get("status"))
        expect("S1 valid: all checks pass", r.get("measured", {}).get("checks") == 16
               and r.get("measured", {}).get("checks_pass") == 16, r.get("measured"))
        expect("S1 valid: result has summary and case_id", bool(r.get("summary_markdown"))
               and r.get("case_id") == "T-VALID")
        rc2, rb, err2 = run_readback(inp, tmp_path / "s1_out", tmp_path / "s1_work", cwd, env)
        expect("S1 valid: read-back exit 0 + pass", rc2 == 0 and rb.get("verdict") == "pass", rb.get("failed"))

        # S2: defective input
        inp2 = fixtures.write_defect_case(tmp_path / "s2_in")
        rc, out_s, err, payload, r2 = run_pipeline_cli(inp2, tmp_path / "s2_out",
                                                       tmp_path / "s2_work", cwd, env)
        expect("S2 defect: pipeline exit 0", rc == 0, err[-200:])
        expect("S2 defect: status needs_review", r2.get("status") == "needs_review", r2.get("status"))
        expect("S2 defect: major findings >= 10", r2.get("measured", {}).get("major_findings", 0) >= 10,
               r2.get("measured", {}).get("major_findings"))
        expect("S2 defect: read-back pass",
               run_readback(inp2, tmp_path / "s2_out", tmp_path / "s2_work", cwd, env)[1].get("verdict") == "pass")

        # S3: missing required elements -> abstention as output, still exit 0
        inp3 = fixtures.write_missing_case(tmp_path / "s3_in")
        rc, out_s, err, payload, r3 = run_pipeline_cli(inp3, tmp_path / "s3_out",
                                                       tmp_path / "s3_work", cwd, env)
        expect("S3 missing: pipeline exit 0", rc == 0)
        expect("S3 missing: status insufficient_evidence", r3.get("status") == "insufficient_evidence",
               r3.get("status"))
        expect("S3 missing: 2 critical abstentions",
               r3.get("measured", {}).get("critical_abstentions") == 2,
               r3.get("measured", {}).get("critical_abstentions"))

        # S4: materials only -> assembled
        inp4 = fixtures.write_materials_case(tmp_path / "s4_in")
        rc, out_s, err, payload, r4 = run_pipeline_cli(inp4, tmp_path / "s4_out",
                                                       tmp_path / "s4_work", cwd, env)
        expect("S4 materials: pipeline exit 0", rc == 0)
        expect("S4 materials: assembled editable manuscript",
               r4.get("status") == "verified_static"
               and (tmp_path / "s4_out" / "manuscript" / "main.tex").is_file())
        expect("S4 materials: explicit provenance markers",
               r4.get("provenance", {}).get("explicit_marker_bound", 0) > 0)

        # S5: empty input
        empty = tmp_path / "s5_in"
        empty.mkdir()
        rc, out_s, err, payload, r5 = run_pipeline_cli(empty, tmp_path / "s5_out",
                                                       tmp_path / "s5_work", cwd, env)
        expect("S5 empty: exit 0 + unable_to_judge", rc == 0 and r5.get("status") == "unable_to_judge",
               (rc, r5.get("status")))

        # S6: nonexistent input
        rc, out_s, err, payload, r6 = run_pipeline_cli(tmp_path / "nope", tmp_path / "s6_out",
                                                       tmp_path / "s6_work", cwd, env)
        expect("S6 missing dir: exit 0 + unable_to_judge",
               rc == 0 and r6.get("status") == "unable_to_judge", (rc, r6.get("status")))

        # S7: malformed JSON material still completes
        inp7 = fixtures.write_valid_case(tmp_path / "s7_in")
        (inp7 / "material.json").write_text("{broken json", encoding="utf-8")
        rc, out_s, err, payload, r7 = run_pipeline_cli(inp7, tmp_path / "s7_out",
                                                       tmp_path / "s7_work", cwd, env)
        expect("S7 bad JSON: exit 0 + declared status",
               rc == 0 and r7.get("status") in ["verified_compiled", "verified_static", "needs_review",
                                                "insufficient_evidence", "unable_to_judge"],
               (rc, r7.get("status")))

        # S8: claims ledger via CLI
        inp8 = fixtures.write_valid_case(tmp_path / "s8_in")
        rc, out_s, err, payload, _ = run_pipeline_cli(inp8, tmp_path / "s8_out",
                                                      tmp_path / "s8_work", cwd, env)
        prov = json.loads((tmp_path / "s8_out" / "provenance.json").read_text(encoding="utf-8"))
        uid = (prov.get("units") or [{"unit_id": "U001"}])[0]["unit_id"]
        claims_path = tmp_path / "claims.json"
        claims_path.write_text(json.dumps({"claims": [
            {"unit_id": uid, "locator": "material.json#/abstract",
             "quote": "This synthetic abstract reports a measured value of 12.5 units for the valid fixture."},
            {"unit_id": uid, "locator": "material.json#/missing",
             "quote": "not a real quote"},
        ]}), encoding="utf-8")
        rc, out_s, err, payload, r8 = run_pipeline_cli(
            inp8, tmp_path / "s8_out", tmp_path / "s8_work", cwd, env,
            extra=["--claims", str(claims_path)])
        expect("S8 claims: exit 0", rc == 0)
        expect("S8 claims: 1 verified + 1 rejected",
               r8.get("provenance", {}).get("verified_claims") == 1
               and r8.get("provenance", {}).get("rejected_claims") == 1,
               (r8.get("provenance", {}).get("verified_claims"),
                r8.get("provenance", {}).get("rejected_claims")))

        # S9: agent edit preserved, refresh flag resets
        inp9 = fixtures.write_valid_case(tmp_path / "s9_in")
        rc, _, _, _, _ = run_pipeline_cli(inp9, tmp_path / "s9_out", tmp_path / "s9_work", cwd, env)
        tex = tmp_path / "s9_out" / "manuscript" / "manuscript.tex"
        tex.write_text(tex.read_text(encoding="utf-8").replace("Synthetic Valid Manuscript",
                                                               "Edited By Agent"), encoding="utf-8")
        rc, _, _, _, r9 = run_pipeline_cli(inp9, tmp_path / "s9_out", tmp_path / "s9_work", cwd, env)
        expect("S9 edit: preserved without refresh", "Edited By Agent" in tex.read_text(encoding="utf-8")
               and any(c.get("kind") == "modified" for c in r9.get("change_records") or []))
        rc, _, _, _, r9b = run_pipeline_cli(inp9, tmp_path / "s9_out", tmp_path / "s9_work", cwd, env,
                                            extra=["--refresh-manuscript"])
        expect("S9 edit: --refresh-manuscript restores input copy",
               "Edited By Agent" not in tex.read_text(encoding="utf-8"))

        # S10: same input from the package root cwd gives the same status/counts
        rc, _, _, _, r10 = run_pipeline_cli(inp, tmp_path / "s10_out", tmp_path / "s10_work", ROOT, env)
        expect("S10 cwd independence: same status/counts as S1",
               r10.get("status") == r.get("status")
               and r10.get("measured", {}).get("checks") == r.get("measured", {}).get("checks")
               and r10.get("provenance", {}).get("coverage") == r.get("provenance", {}).get("coverage"))

        # S11: precheck (fast public gate)
        rc, out_s, err = run_cmd("precheck.py", ["--skill-root", str(ROOT), "--json"], cwd, env)
        pre = {}
        try:
            pre = json.loads(out_s)
        except Exception:  # noqa: BLE001
            pre = {}
        expect("S11 precheck: exit 0 + PASS", rc == 0 and pre.get("verdict") == "PASS",
               (rc, pre.get("verdict"), pre.get("failed")))
        expect("S11 precheck: under 1000 ms budget",
               pre.get("elapsed_ms", 99999) <= 1000 and pre.get("elapsed_ms", 99999) > 0,
               pre.get("elapsed_ms"))

        # S12: package validation + manifest
        rc, out_s, err = run_cmd("validate_package.py", ["--skill-root", str(ROOT), "--json"], cwd, env)
        vp = {}
        try:
            vp = json.loads(out_s)
        except Exception:  # noqa: BLE001
            vp = {}
        expect("S12 validate_package: exit 0 + PASS",
               rc == 0 and vp.get("package_valid") == "PASS", (rc, vp.get("package_valid"), vp.get("problems")))

        # S13: shipped examples
        ex1_in = ROOT / "examples" / "example-case" / "EX01" / "input"
        ex1_expected = ROOT / "examples" / "example-case" / "EX01" / "expected"
        rc, _, _, _, re1 = run_pipeline_cli(ex1_in, tmp_path / "ex1_out", tmp_path / "ex1_work", cwd, env)
        exp1 = json.loads((ex1_expected / "result.json").read_text(encoding="utf-8"))
        expect("S13 EX01: expected status matches live run",
               exp1.get("status") == re1.get("status") == "verified_static",
               (exp1.get("status"), re1.get("status")))
        expect("S13 EX01: expected counts match live run",
               exp1.get("measured") == re1.get("measured"),
               (exp1.get("measured"), re1.get("measured")))
        ex2_in = ROOT / "examples" / "example-case" / "EX02" / "input"
        ex2_expected = ROOT / "examples" / "example-case" / "EX02" / "expected"
        rc, _, _, _, re2 = run_pipeline_cli(ex2_in, tmp_path / "ex2_out", tmp_path / "ex2_work", cwd, env)
        exp2 = json.loads((ex2_expected / "result.json").read_text(encoding="utf-8"))
        expect("S13 EX02: expected status matches live run",
               exp2.get("status") == re2.get("status") == "insufficient_evidence",
               (exp2.get("status"), re2.get("status")))
        expect("S13 EX02: expected checks match live run",
               [(c["check_id"], c["status"]) for c in exp2["structural"]["checks"]]
               == [(c["check_id"], c["status"]) for c in re2["structural"]["checks"]])
        tex_out = (tmp_path / "ex1_out" / "manuscript" / "manuscript.tex").read_text(encoding="utf-8")
        expect("S13 EX01: expected manuscript text equals live copy",
               (ex1_expected / "manuscript.tex").read_text(encoding="utf-8") == tex_out)
        expect("S13 examples labelled illustrative",
               "illustrative" in (ROOT / "examples" / "README.md").read_text(encoding="utf-8").casefold()
               and "synthetic" in (ex1_expected / "result.json").read_text(encoding="utf-8").casefold())

        # S14: read-back never exits nonzero even on missing output
        rc, rb, err = run_readback(tmp_path / "no_in", tmp_path / "no_out", tmp_path / "no_work", cwd, env)
        expect("S14 read-back on missing output: exit 0 + review",
               rc == 0 and rb.get("verdict") == "review", (rc, rb.get("verdict")))
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for c in CHECKS if c["ok"])
    payload = {
        "suite": "run_tests",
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
        print("run_tests=%s passed=%d/%d" % (payload["verdict"], passed, len(CHECKS)))
        for c in payload["failed"]:
            print("  FAIL", c["name"], "-", c["detail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
