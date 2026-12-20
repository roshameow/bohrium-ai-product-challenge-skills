#!/usr/bin/env python3
"""Package behaviour / integration tests (advisory, exit 0).

Covers: the full call flow on a synthetic case, artifact existence and parity, the six
rubric elements, the published vocabularies, and the package audit hooks. Uses synthetic
fixtures only — never organizer cases.

Usage:
  python3 tests/run_tests.py [--json]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
sys.path.insert(0, str(PKG / "scripts"))
sys.dont_write_bytecode = True

import _common as C  # noqa: E402
import _ooxml as OO  # noqa: E402

ROWS: list[dict] = []


def ok(cond, label):
    ROWS.append({"label": label, "ok": bool(cond)})


def run(script: str, argv: list[str]) -> int:
    env = dict(**{k: v for k, v in __import__("os").environ.items()})
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    p = subprocess.run([sys.executable, str(PKG / "scripts" / script)] + argv,
                       capture_output=True, text=True, env=env, timeout=300)
    return p.returncode


CASE = {
    "case_id": "SYN-RUNTESTS-01",
    "materials": {"paper": "paper-fulltext.md"},
    "constraints": {"slide_count": 9, "language": "en", "audience": "seminar", "duration_minutes": 12},
    "output_contract": {"required": ["case_id", "status", "result", "evidence", "uncertainties", "changes"],
                        "properties": {"case_id": {}, "status": {}, "result": {}, "evidence": {},
                                       "uncertainties": {}, "changes": {}}},
}
PAPER = ("# Synthetic study\n\n## Abstract\nWe propose a filter. In a randomized bench experiment with 48 sensors "
         "we reduced the drift error from 18% to 5.4%.\n\n## 1 Introduction\nSensors drift and records are corrupted.\n\n"
         "## 2 Methods\nWe randomly assigned 48 sensors to a control group and a treatment group.\n\n"
         "## 3 Results\nFigure 1 shows the drift error over 24 hours. Table 1 lists the per-band results.\n\n"
         "## 4 Limitations\nWe did not test sensors in the field.\n\n## 5 Conclusion\nField validation is still needed.\n")


with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    inp = tmp / "input"
    inp.mkdir(parents=True)
    (inp / "case.json").write_text(json.dumps(CASE, ensure_ascii=False), encoding="utf-8")
    (inp / "task.md").write_text("9 slides, 12 minutes.\n", encoding="utf-8")
    (inp / "paper-fulltext.md").write_text(PAPER, encoding="utf-8")
    OO.write_package(OO.package_from_generated(), inp / "template.pptx")
    work, out = tmp / "work", tmp / "out"
    work.mkdir(); out.mkdir()

    rc0 = run("ingest.py", ["--input", str(inp), "--case", str(inp / "case.json"),
                            "--task", str(inp / "task.md"), "--work", str(work), "--output", str(out)])
    ok(rc0 == 0, "ingest exits 0")
    ok((out / "result.json").is_file(), "early partial result.json exists right after ingest")
    early = C.read_json(out / "result.json", {})
    ok(early.get("case_id") == "SYN-RUNTESTS-01", "early result carries the case id")

    run("plan.py", ["--work", str(work), "--output", str(out)])
    run("figures.py", ["--work", str(work), "--output", str(out)])
    run("check.py", ["--work", str(work), "--output", str(out), "--stage", "plan"])
    run("build.py", ["--work", str(work), "--output", str(out)])
    run("render.py", ["--work", str(work), "--output", str(out), "--backend", "builtin_preview"])
    run("check.py", ["--work", str(work), "--output", str(out), "--stage", "bundle"])
    rc1 = run("result.py", ["finalize", "--work", str(work), "--output", str(out),
                            "--case", str(inp / "case.json")])
    ok(rc1 == 0, "finalize exits 0")

    for name in ("presentation.pptx", "presentation.pdf", "slide-plan.json", "evidence-map.json",
                 "page-gold-standard.json", "figure-migration.json", "speaker-notes.json",
                 "fidelity-audit.json", "source-index.json", "deck-inventory.json",
                 "render-manifest.json", "validation-report.json", "contract-status.json",
                 "content-preservation.json"):
        ok((out / name).is_file(), f"artifact present: {name}")
    ok((out / "previews").glob("slide-*.png") and len(list((out / "previews").glob("slide-*.png"))) >= 6,
       "per-slide PNG previews exist")

    plan = C.read_json(out / "slide-plan.json", {})
    ev = C.read_json(out / "evidence-map.json", {})
    gold = C.read_json(out / "page-gold-standard.json", {})
    man = C.read_json(out / "render-manifest.json", {})
    val = C.read_json(out / "validation-report.json", {})
    res = C.read_json(out / "result.json", {})
    ok(len(plan.get("slides", [])) == 9, "plan honours the declared 9-page constraint")
    ok(len(ev.get("slides", [])) == len(plan["slides"]), "evidence map covers every page")
    ok(len(gold.get("pages", [])) == len(plan["slides"]), "page gold standard covers every page")
    ok(all(s.get("claim") for s in plan["slides"]), "every page has a claim")
    ok(all(s.get("sources") for s in plan["slides"]), "every page has a source row")
    ok(len(plan.get("figure_migration", [])) == sum(len(s.get("figure_refs", [])) for s in plan["slides"]),
       "one migration record per cited object")
    ok(man["parity"]["slide_count"] == man["parity"]["pdf_pages"] == man["parity"]["png_previews"],
       "parity slide = pdf pages = png previews")
    ok(val.get("advisory_only") is True and val.get("blocking_gate") is None, "validation report is advisory only")
    covered = set(val["six_element_coverage"]["elements"].keys())
    ok(covered == set(C.load_policy()["six_elements"]["keys"]), "all six rubric elements reported")
    ok(all(res.get(k) is not None for k in ("case_id", "status", "result", "evidence", "uncertainties", "changes")),
       "result carries every required contract field")
    ok(res.get("status") in ("complete", "partial", "failed"), "result status is honest")
    rb = subprocess.run([sys.executable, str(PKG / "scripts" / "result.py"), "readback", "--work", str(work),
                         "--output", str(out), "--case", str(inp / "case.json")],
                        capture_output=True, text=True, env={**__import__("os").environ,
                                                             "PYTHONDONTWRITEBYTECODE": "1"}, timeout=120)
    ok(rb.returncode == 0 and '"clean"' in rb.stdout, "readback is clean and exits 0")

    # determinism of the compiled deck record
    build1 = (work / "deck-build.json").read_bytes()
    run("build.py", ["--work", str(work), "--output", str(out)])
    ok((work / "deck-build.json").read_bytes() == build1, "deck build record is reproducible")

ok(Path(PKG / "SKILL.md").is_file(), "SKILL.md present in the package root")
ok((PKG / "resources" / "deck-policy.json").is_file(), "single constant source present")
ok(len(list((PKG / "examples").rglob("*"))) > 0, "examples present")
ok(all((PKG / "tests" / n).is_file() for n in ("run_tests.py", "gap_matrix.py", "validate_package.py")),
   "test suite present")

passed = sum(1 for r in ROWS if r["ok"])
report = {"suite": "run_tests", "passed": passed, "total": len(ROWS),
          "status": "PASS" if passed == len(ROWS) else "FAIL",
          "failures": [r["label"] for r in ROWS if not r["ok"]]}
if "--json" in sys.argv:
    print(json.dumps(report, ensure_ascii=False, indent=2))
else:
    print(f"run_tests: {report['status']} {passed}/{len(ROWS)}")
    for f in report["failures"]:
        print("  FAIL", f)
raise SystemExit(0)
