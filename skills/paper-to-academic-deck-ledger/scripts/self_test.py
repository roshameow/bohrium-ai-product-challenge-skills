#!/usr/bin/env python3
"""Deterministic behaviour self-test suite (advisory, exit 0).

Runs the whole pipeline in-process on synthetic fixtures and asserts the published
rules. Fixtures are synthetic and clearly labelled; they are NOT organizer cases.

Usage:
  python3 scripts/self_test.py [--json]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import _common as C  # noqa: E402
import _contract as CC  # noqa: E402
import _ooxml as OO  # noqa: E402
import figures as FIG  # noqa: E402
import ingest as ING  # noqa: E402
import precheck as PRE  # noqa: E402

RESULTS: list[dict[str, Any]] = []
GROUP = "general"


def assert_true(cond: Any, label: str) -> None:
    RESULTS.append({"group": GROUP, "label": label, "ok": bool(cond)})


def load(mod_name: str, filename: str):
    spec = importlib.util.spec_from_file_location(mod_name, HERE / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_cli(mod, argv: list[str]) -> int:
    import contextlib
    import io
    old = sys.argv
    buf = io.StringIO()
    sys.argv = [mod.__name__] + argv
    try:
        with contextlib.redirect_stdout(buf):
            return mod.main()
    finally:
        sys.argv = old


PAPER = """# Effect of a Two-Stage Filter on Sensor Drift

## Abstract
Sensor drift is a persistent problem in long-running environmental monitoring. We propose a two-stage filter that combines a moving-average front end with a learned residual corrector. In a randomized bench experiment with 48 sensors we reduced the median drift error from 18% to 5.4% over 24 hours.

## 1 Introduction
Low-cost sensors drift, and drift corrupts long-term records. Existing calibration pipelines assume periodic recalibration, which field deployments cannot always provide.

## 2 Methods
We randomly assigned 48 sensors to a control group (factory calibration) and a treatment group (two-stage filter). Each sensor logged for 24 hours at 1 Hz.

## 3 Results
Figure 1 shows the drift error over 24 hours for both groups. The median drift error fell from 18% to 5.4% (n = 48, p < 0.001). Table 1 lists the per-band results; the improvement held in every band. Figure 2 is a schematic of the two-stage filter, not measured data.

## 4 Discussion
The filter clearly helps under the tested conditions, but the effect depends on the sensor family. We did not test chemical sensors, and drift mechanisms differ there.

## 5 Limitations
Our study did not test sensors in the field, only on the bench. We did not report long-term stability beyond 24 hours.

## 6 Conclusion
A two-stage filter can cut bench drift error substantially, but field validation and longer horizons are still needed.
"""

CASE = {
    "case_id": "SYN-SELFTEST-01",
    "task": "Build a 9-page academic presentation from the supplied paper using the supplied template.",
    "materials": {"paper": "paper-fulltext.md", "template": "template.pptx"},
    "constraints": {"audience": "graduate seminar", "duration_minutes": 12, "slide_count": 9, "language": "en"},
    "output_contract": {
        "type": "object", "additionalProperties": False,
        "required": ["case_id", "status", "result", "evidence", "uncertainties", "changes"],
        "properties": {
            "case_id": {"type": "string"},
            "status": {"type": "string", "enum": ["complete", "partial", "failed"]},
            "result": {"type": "object"}, "evidence": {"type": "object"},
            "uncertainties": {"type": "array"}, "changes": {"type": "array"},
        },
    },
}


def fixture(tmp: Path, *, with_template: bool = True, with_paper: bool = True) -> Path:
    inp = tmp / "input"
    inp.mkdir(parents=True, exist_ok=True)
    (inp / "case.json").write_text(json.dumps(CASE, ensure_ascii=False), encoding="utf-8")
    (inp / "task.md").write_text("9 slides, 12 minutes, graduate seminar.\n", encoding="utf-8")
    if with_paper:
        (inp / "paper-fulltext.md").write_text(PAPER, encoding="utf-8")
    if with_template:
        OO.write_package(OO.package_from_generated(), inp / "template.pptx")
    return inp


def full_run(tmp: Path, inp: Path, backend: str = "builtin_preview") -> Path:
    work = tmp / "work"
    out = tmp / "out"
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    ingest = load("t_ingest", "ingest.py")
    plan = load("t_plan", "plan.py")
    figures = load("t_figures", "figures.py")
    check = load("t_check", "check.py")
    build = load("t_build", "build.py")
    render = load("t_render", "render.py")
    result = load("t_result", "result.py")
    run_cli(ingest, ["--input", str(inp), "--case", str(inp / "case.json"), "--task", str(inp / "task.md"),
                     "--work", str(work), "--output", str(out)])
    run_cli(plan, ["--work", str(work), "--output", str(out)])
    run_cli(figures, ["--work", str(work), "--output", str(out)])
    run_cli(check, ["--work", str(work), "--output", str(out), "--stage", "plan"])
    run_cli(build, ["--work", str(work), "--output", str(out)])
    run_cli(check, ["--work", str(work), "--output", str(out), "--stage", "bundle"])
    run_cli(render, ["--work", str(work), "--output", str(out), "--backend", backend])
    run_cli(result, ["finalize", "--work", str(work), "--output", str(out), "--case", str(inp / "case.json")])
    return out


def main() -> int:
    global GROUP
    do_json = "--json" in sys.argv
    policy = C.load_policy()

    GROUP = "policy"
    assert_true(policy["single_source_of_constants"] is True, "policy declares the single constant source")
    assert_true(len(policy["rules"]) == 18, "18 published rules A01-A18")
    assert_true(len(policy["six_elements"]["keys"]) == 6, "six rubric elements published")
    assert_true(set(policy["slide_types"]["taxonomy"]) ==
                {"title", "motivation", "method", "figure-explanation", "result", "limitation", "conclusion"},
                "slide-type taxonomy is the declared seven")
    assert_true(policy["abstention"]["is_output_not_refusal"] is True, "abstention is an output, not a refusal")
    assert_true("blocking" not in json.dumps(policy["coverage"]), "policy has no blocking vocabulary")
    thresholds = policy["thresholds"]
    for key in ("notes_repeat_overlap_max", "max_bullets_per_slide", "min_body_font_pt",
                "coverage_floor_pass", "met_tier_max", "overflow_ratio_flag"):
        assert_true(key in thresholds, f"threshold {key} published")

    GROUP = "frontmatter"
    fm = PRE.frontmatter(HERE.parent / "SKILL.md") if (HERE.parent / "SKILL.md").is_file() else {}
    assert_true(fm.get("name") == policy["skill_name"], "SKILL.md frontmatter name matches policy")
    assert_true(len(fm.get("description", "")) >= 40, "SKILL.md description is substantive")

    GROUP = "evidence"
    pages = [{"page": 1, "text": PAPER, "extraction": "native"}]
    real = "The median drift error fell from 18% to 5.4% (n = 48, p < 0.001)."
    v = C.find_quote(pages, real, "p.1 Results", policy)
    assert_true(v["state"] == "verified", "a real slice verifies")
    v2 = C.find_quote(pages, "The median drift error rose to 99% on Mars.", "p.1 Results", policy)
    assert_true(v2["state"] == "not_found", "a fabricated slice is not_found")
    v3 = C.find_quote(pages, "Low-cost sensors drift, and drift corrupts long-term records.",
                      "p.9 Methods", policy)
    assert_true(v3["state"] == "verified_moved", "a real slice outside the cited location is verified_moved")
    v4 = C.find_quote(pages, "drift", "p.1", policy)
    assert_true(v4["state"] == "unverifiable", "a too-short slice is unverifiable")
    v5 = C.find_quote([{"page": 1, "text": "", "extraction": "requires_ocr"}], real, "p.1", policy)
    assert_true(v5["state"] == "not_checked", "a missing text layer is not_checked")
    assert_true(v["credit"] == 1.0 and v2["credit"] == 0.0, "verification credit follows the published table")
    assert_true(v["basis"].get("limit_key") is None or "field" in v["basis"], "verification carries an attributed basis")

    GROUP = "numbers"
    assert_true(C.normalize_number("18") == "18", "integer normalisation")
    assert_true(C.normalize_number("05.40") == "5.4", "trailing-zero normalisation")
    n = C.extract_numbers("The error fell from 18% to 5.4% (n = 48).")
    assert_true(any(x["value"] == "18" and x["unit"] == "%" for x in n), "percent with unit detected")
    assert_true(ING.normalize_object_id("Fig. 3a") == "Figure 3a", "object id normalisation Fig. 3a")
    assert_true(ING.normalize_object_id("表. 2") in ("表 2", "表 2") or ING.normalize_object_id("表 2") == "表 2",
                "Chinese table id normalisation")

    GROUP = "figures-region"
    bbox = FIG.parse_bbox('<page width="612" height="792">'
                          '<word xMin="60" yMin="120" xMax="300" yMax="132">previous paragraph text</word>'
                          '<word xMin="60" yMin="300" xMax="120" yMax="312">Figure</word>'
                          '<word xMin="125" yMin="300" xMax="140" yMax="312">1.</word>'
                          '<word xMin="60" yMin="600" xMax="300" yMax="612">below text here</word></page>')
    assert_true(len(bbox) == 1 and bbox[0]["width"] == 612, "bbox page parsed")
    region = FIG.region_for_object(bbox[0], "Figure 1")
    assert_true(region.get("ok") is True, "figure band computed above a mid-page caption")
    assert_true(region.get("y1", 0) < 300 and region.get("y0", 0) >= 24, "band sits above the caption line")
    top_bbox = FIG.parse_bbox('<page width="612" height="792">'
                              '<word xMin="60" yMin="70" xMax="120" yMax="82">Figure</word>'
                              '<word xMin="125" yMin="70" xMax="140" yMax="82">2</word>'
                              '<word xMin="60" yMin="400" xMax="300" yMax="412">caption body here</word></page>')
    r2 = FIG.region_for_object(top_bbox[0], "Figure 2")
    assert_true(r2.get("ok") is True and r2.get("y0", 0) >= 82, "top caption uses the band below it")
    missing = FIG.region_for_object(FIG.parse_bbox('<page width="612" height="792">'
                                                   '<word xMin="60" yMin="300" xMax="120" yMax="312">other</word></page>')[0],
                                    "Table 9")
    assert_true(missing.get("ok") is False, "an absent caption is not extractable")

    GROUP = "ingest-plan"
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        inp = fixture(tmp)
        out = full_run(tmp, inp)
        work = tmp / "work"
        paper = C.read_json(work / "paper-index.json", {})
        assert_true(paper.get("page_count", 0) >= 1, "paper pages indexed")
        ids = {f["object_id"] for f in paper.get("figures", [])} | {t["object_id"] for t in paper.get("tables", [])}
        assert_true("Figure 1" in ids, "Figure 1 indexed")
        assert_true("Table 1" in ids, "Table 1 indexed")
        assert_true(paper.get("design_profile", {}).get("profile") == "empirical_experiment",
                    "design profile recognised from real text")
        plan = C.read_json(work / "slide-plan.json", {})
        types = [s["slide_type"] for s in plan["slides"]]
        assert_true(len(plan["slides"]) == 9, "plan honours the declared 9-slide constraint")
        assert_true(set(policy["slide_types"]["required_page_roles"]) <= set(types),
                    "every required page role present")
        assert_true(types[0] == "title" and types[-1] == "conclusion", "main line starts at title and ends at conclusion")
        for s in plan["slides"]:
            assert_true(bool(s.get("claim")), f"slide {s['index']} has a claim")
            assert_true(bool(s.get("sources")), f"slide {s['index']} has a source row")
            assert_true(s["title"] == "" or C.char_len(s["title"]) <= thresholds["title_max_chars_latin"],
                        f"slide {s['index']} title within the published budget")
            assert_true(len(s.get("bullets", [])) <= thresholds["max_bullets_per_slide"],
                        f"slide {s['index']} bullets within the published budget")
        figrefs = sum(len(s.get("figure_refs", [])) for s in plan["slides"])
        assert_true(len(plan["figure_migration"]) == figrefs, "one migration record per used object")
        assert_true(all(m.get("kind") for m in plan["figure_migration"]), "every migration record declares its object kind")
        schematic = [m for m in plan["figure_migration"] if m.get("kind") == "schematic"]
        assert_true(schematic and schematic[0].get("quantitative_use") is False,
                    "a schematic is never flagged as quantitative evidence")
        assert_true(all(str(m.get("migration_state")) in policy["figure_rules"]["migration_states"]
                        for m in plan["figure_migration"]), "migration states come from the published vocabulary")
        ev = C.read_json(out / "evidence-map.json", {})
        assert_true(len(ev.get("slides", [])) == len(plan["slides"]), "evidence map has one entry per page")
        credited = [x for sl in ev["slides"] for x in sl["sources"]]
        assert_true(all(x["verification"]["state"] in policy["evidence_rules"]["verification_states"]
                        for x in credited), "verification states come from the published vocabulary")
        verified = [x for x in credited if x["verification"]["state"] == "verified"]
        assert_true(len(verified) >= 4, "most source slices verify against the real source")
        gold = C.read_json(out / "page-gold-standard.json", {})
        assert_true(len(gold.get("pages", [])) == len(plan["slides"]), "a page-level gold standard per slide")
        assert_true(all("acceptance" in p and "checks" in p for p in gold["pages"]),
                    "gold standard carries acceptance criteria and per-source checks")
        audit = C.read_json(out / "fidelity-audit.json", {})
        assert_true(audit.get("schematic_as_quantitative_flagged", 1) == 0,
                    "no schematic was used as quantitative evidence")
        adv = C.read_json(work / "advisory-report.json", {})
        assert_true(adv.get("review_verdict") in ("clean", "review"), "review verdict is clean|review")
        assert_true("blocking_gate" not in adv, "advisory report has no blocking gate")
        val = C.read_json(out / "validation-report.json", {})
        assert_true(val.get("advisory_only") is True and val.get("blocking_gate") is None,
                    "validation report is advisory only")

        GROUP = "template-build"
        build = C.read_json(work / "deck-build.json", {})
        assert_true(build.get("generated_template") is False, "a real supplied template was used")
        assert_true(not build.get("preserved_parts_changed"), "preserved template parts are byte-identical")
        assert_true(build.get("slide_count") == len(plan["slides"]), "deck page count equals the plan")
        tpl = OO.open_template(Path(str(build["template"])))
        names = set(tpl.layout_names())
        assert_true(all(d["selected"] in names for d in build["layout_decisions"]),
                    "every generated slide references a real template layout")
        out_tpl = OO.open_template(out / "presentation.pptx")
        assert_true(len(out_tpl.existing_slides) == len(plan["slides"]), "compiled deck re-reads with the same page count")
        assert_true(out_tpl.has_notes_master, "compiled deck keeps the template's notes master")
        notes = C.read_json(out / "speaker-notes.json", {})
        assert_true(len(notes.get("slides", [])) == len(plan["slides"]), "speaker-notes sidecar per page")
        assert_true(all(n["notes"].get("transition") for n in notes["slides"]), "notes carry a transition")
        assert_true(all(n["notes"].get("explain") for n in notes["slides"]), "notes carry an explanation")

        GROUP = "render-result"
        man = C.read_json(out / "render-manifest.json", {})
        assert_true(man.get("backend") == "builtin_preview", "render backend recorded")
        assert_true(man["parity"]["slide_count"] == man["parity"]["png_previews"] == man["parity"]["pdf_pages"],
                    "slide count == PDF pages == PNG previews")
        assert_true(man.get("pdf_bytes", 0) >= thresholds["min_render_pdf_bytes"], "PDF produced with real bytes")
        assert_true(len(man.get("previews", [])) == len(plan["slides"]), "one PNG preview per slide")
        assert_true(any("not a PowerPoint-fidelity render" in x for x in man.get("known_limitations", [])),
                    "builtin preview limitation is declared honestly")
        res = C.read_json(out / "result.json", {})
        assert_true(res.get("case_id") == "SYN-SELFTEST-01", "case_id preserved")
        assert_true(set(res.keys()) <= set(CASE["output_contract"]["properties"]),
                    "additionalProperties=false respected: only declared fields present")
        assert_true(res.get("status") in ("complete", "partial", "failed"), "status is from the declared enum")
        assert_true(isinstance(res.get("uncertainties"), list) and res["uncertainties"],
                    "uncertainties are reported, not empty")
        assert_true(isinstance(res.get("changes"), list) and res["changes"], "changes recorded")
        audit_ct = C.read_json(out / "contract-status.json", {})
        assert_true(audit_ct.get("contract_covered") is True, "contract fully covered")
        readback = load("t_result", "result.py")
        rb = readback.readback(type("A", (), {"work": str(work), "output": str(out),
                                             "case": str(inp / "case.json")})())
        assert_true(rb["review_verdict"] == "clean", "readback is clean")
        assert_true(all(c["status"] == "pass" for c in rb["checks"]), "every readback check passes")

        GROUP = "determinism"
        run_cli(load("t_plan2", "plan.py"), ["--work", str(work), "--output", str(out)])
        first_plan = (work / "slide-plan.json").read_bytes()
        run_cli(load("t_plan3", "plan.py"), ["--work", str(work), "--output", str(out)])
        assert_true((work / "slide-plan.json").read_bytes() == first_plan, "plan rerun is byte-identical")
        run_cli(load("t_check4", "check.py"), ["--work", str(work), "--output", str(out), "--stage", "bundle"])
        first_ev = (out / "evidence-map.json").read_bytes()
        run_cli(load("t_check5", "check.py"), ["--work", str(work), "--output", str(out), "--stage", "bundle"])
        assert_true((out / "evidence-map.json").read_bytes() == first_ev, "evidence map rerun is byte-identical")
        os.environ["PYTHONHASHSEED"] = "1"
        env = dict(os.environ, PYTHONHASHSEED="1", PYTHONDONTWRITEBYTECODE="1")
        import subprocess
        subprocess.run([sys.executable, str(HERE / "plan.py"), "--work", str(work), "--output", str(out)],
                       capture_output=True, text=True, env=env, timeout=120)
        assert_true((work / "slide-plan.json").read_bytes() == first_plan,
                    "plan is byte-identical in a fresh process with a different PYTHONHASHSEED")

        GROUP = "boundary"
        tmp2 = Path(td) / "b2"
        inp2 = fixture(tmp2, with_template=False, with_paper=False)
        out2 = full_run(tmp2, inp2)
        work2 = tmp2 / "work"
        plan2 = C.read_json(work2 / "slide-plan.json", {})
        abst = plan2.get("abstention", [])
        assert_true(any(a["grade"] in ("not_checked", "not_stated_in_source") for a in abst),
                    "empty material yields graded abstention, not invented content")
        build2 = C.read_json(work2 / "deck-build.json", {})
        assert_true(build2.get("generated_template") is True, "no template -> generated template is recorded")
        res2 = C.read_json(out2 / "result.json", {})
        assert_true(res2.get("status") in ("partial", "complete", "failed"), "empty case still yields an honest status")
        adv2 = C.read_json(work2 / "advisory-report.json", {})
        assert_true(any(e["status"] in ("partial", "not_applicable", "missing")
                        for e in adv2["six_elements"].values()), "unusable material is reflected in coverage")

        GROUP = "contract"
        r3, a3 = CC.compose_result({"case_id": "X", "output_contract": CASE["output_contract"]},
                                   "partial", {"summary": "s", "uncertainties": [{"item": "i"}]})
        assert_true(set(r3.keys()) <= set(CASE["output_contract"]["properties"]),
                    "compose_result respects additionalProperties=false")
        assert_true(r3["status"] == "partial", "status maps into the enum")
        contract_enum = {"case_id": "X", "output_contract": {"required": ["status"],
                        "properties": {"status": {"type": "string", "enum": ["success", "error"]}}}}
        r4, a4 = CC.compose_result(contract_enum, "complete", {})
        assert_true(r4["status"] in ("success", "error"), "status enum alias mapping works")
        assert_true(a4["missing_required"] == [], "required field mapped")

    GROUP = "advisory-layer"
    problems: list[str] = []
    for name in PRE.EXIT_SCRIPTS:
        p = HERE / name
        if p.is_file():
            problems += PRE.audit_exit_codes(p)
    assert_true(not problems, "no script returns nonzero or declares --strict")
    for name in PRE.EXIT_SCRIPTS:
        text = (HERE / name).read_text(encoding="utf-8")
        assert_true('if __name__ == "__main__":' in text, f"{name} has a __main__ guard")

    GROUP = "package"
    hyg_problems, hyg = PRE.hygiene(HERE.parent)
    assert_true(not hyg_problems, "package hygiene passes (types/limits/symlinks/home paths)")
    assert_true(hyg["files"] <= 50, "<= 50 text files")
    assert_true(hyg["bytes"] <= 2_000_000, "<= 2 MB total")

    GROUP = "cli-safety"
    with tempfile.TemporaryDirectory() as td:
        missing_base = Path(td) / "missing"
        for name in ("ingest.py", "plan.py", "figures.py", "check.py", "build.py", "render.py", "result.py"):
            mod = load(f"cli_{name}", name)
            argv = ["--work", str(missing_base / "work"), "--output", str(missing_base / "out")]
            if name == "ingest.py":
                argv = ["--input", str(missing_base / "input"), "--work", str(missing_base / "work"),
                        "--output", str(missing_base / "out")]
            if name == "result.py":
                argv = ["finalize"] + argv
            if name == "render.py":
                argv = argv + ["--backend", "builtin_preview"]
            rc = run_cli(mod, argv)
            assert_true(rc == 0, f"{name} exits 0 on an unusable path")

    passed = sum(1 for r in RESULTS if r["ok"])
    total = len(RESULTS)
    grouped = {}
    for r in RESULTS:
        grouped.setdefault(r["group"], [0, 0])
        grouped[r["group"]][0] += 1
        grouped[r["group"]][1] += 1 if r["ok"] else 0
    report = {"suite": "paper-to-academic-deck-ledger/self-test", "passed": passed, "total": total,
              "status": "PASS" if passed == total else "FAIL", "groups": grouped,
              "failures": [r for r in RESULTS if not r["ok"]]}
    if do_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for group, (tot, ok) in sorted(grouped.items()):
            print(f"[{'PASS' if ok == tot else 'FAIL'}] {group}: {ok}/{tot}")
        print(f"self_test: {report['status']} {passed}/{total}")
        for r in report["failures"][:10]:
            print(f"  FAIL {r['group']}: {r['label']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
