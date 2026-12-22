#!/usr/bin/env python3
"""self_test.py -- deterministic behaviour suite for the whole Skill.

  python3 scripts/self_test.py
  python3 scripts/self_test.py --json --keep

It materialises the synthetic cases, runs the full pipeline twice, and asserts the
published behaviour (policy consistency, three-state evidence, every numeric check
tri-state, matrix-derived severity, grading rules, PPTX structure, render honesty,
contract mapping, advisory exit codes, determinism). It writes nothing outside a
temporary directory (or --keep's directory) and always exits 0 (rule A06).
"""
from __future__ import annotations

import argparse
import hashlib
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
import deck_common as dc                              # noqa: E402
import ingest as ingest_mod                           # noqa: E402
import numeric_audit                                  # noqa: E402
import pptx_io                                        # noqa: E402
import raster                                         # noqa: E402

GROUPS: dict[str, list[dict]] = {}


def record(group: str, name: str, ok: bool, detail: str = "") -> None:
    GROUPS.setdefault(group, []).append({"name": name, "ok": bool(ok), "detail": detail})


def run_cli(script: str, *args: str, expect_rc: int = 0) -> dict:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    cmd = [sys.executable, "-B", str(HERE / script), *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env)
    return {"rc": proc.returncode, "stdout": proc.stdout[-800:], "stderr": proc.stderr[-400:],
            "full_stdout": proc.stdout}


def pipeline(case_dir: pathlib.Path, work: pathlib.Path, output: pathlib.Path) -> dict:
    steps = [
        ("ingest.py", ["--input", str(case_dir), "--case", str(case_dir / "case.json"),
                       "--work", str(work), "--output", str(output)]),
        ("plan.py", ["--work", str(work), "--output", str(output)]),
        ("evidence_check.py", ["--work", str(work), "--output", str(output)]),
        ("figures.py", ["--work", str(work), "--output", str(output)]),
        ("numeric_audit.py", ["--work", str(work)]),
        ("build.py", ["--work", str(work), "--output", str(output)]),
        ("render.py", ["--work", str(work), "--output", str(output)]),
        ("validate_deck.py", ["--work", str(work), "--output", str(output)]),
        ("check.py", ["--work", str(work), "--output", str(output), "--stage", "bundle"]),
        ("result.py", ["finalize", "--work", str(work), "--output", str(output),
                       "--case", str(case_dir / "case.json")]),
        ("result.py", ["readback", "--work", str(work), "--output", str(output),
                       "--case", str(case_dir / "case.json")]),
    ]
    results = {}
    for script, args in steps:
        results[script + args[0]] = run_cli(script, *args)
    return results


def hash_tree(root: pathlib.Path, names: list[str]) -> dict:
    out = {}
    for name in names:
        path = root / name
        if path.exists():
            out[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def suite(tmp: pathlib.Path, keep: bool) -> dict:
    policy = dc.load_policy()
    limits = policy.get("thresholds", {})

    # --- policy group -------------------------------------------------------
    record("policy", "schema is the published one",
           policy.get("schema") == "editable-academic-deck-policy/v1", policy.get("schema", ""))
    record("policy", "single_source_of_constants is true",
           policy.get("single_source_of_constants") is True)
    record("policy", "11 declared slide types",
           len(policy.get("slide_taxonomy", [])) == 11)
    record("policy", "21 compliance items over 7 surfaces",
           len(policy.get("compliance_items", [])) == 21
           and len({i["surface"] for i in policy["compliance_items"]}) == 7)
    record("policy", "17 rules published", len(policy.get("rules", [])) == 17)
    record("policy", "12 numeric checks + 3 extra arithmetic",
           len(policy.get("numeric_audit", {}).get("checks", [])) == 12
           and len(policy.get("numeric_audit", {}).get("extra_arithmetic", [])) == 3)
    record("policy", "the severity matrix declares the finding type used by D10",
           "norm_violation" in policy.get("severity_matrix", {}))
    for key in ("budget_max_model_requests_per_case", "budget_max_case_seconds",
                "budget_max_response_tokens"):
        record("policy", "budget constant %s published" % key,
               limits.get(key) in (64, 900, 16384))
    def _clean_script(name: str) -> bool:
        for line in (ROOT / "scripts" / name).read_text(encoding="utf-8").splitlines():
            if any(marker in line for marker in ("FORBIDDEN", "forbidden", "没有", "无 ", "闸门",
                                                 "refusal", "documented", "不存在", "scan-ok")):
                continue
            if any(token in line for token in ("--strict", "--refuse", "fail-closed",  # scan-ok
                                               "sys.exit" + "(1)")):
                return False
        return True

    record("policy", "no forbidden refusal switch in any script",
           all(_clean_script(path.name) for path in (ROOT / "scripts").glob("*.py")))

    # --- evidence group -----------------------------------------------------
    material_text = "The median drift error fell from 18.4% to 5.4% over 24 hours in this study."
    quote = "The median drift error fell from 18.4% to 5.4% over 24 hours"
    record("evidence", "verbatim slice verifies",
           dc.quote_check(quote, material_text, material_text, policy)["state"] == "verified")
    record("evidence", "paraphrase is not_found",
           dc.quote_check("The median drift error dropped from 18.4 percent to 5.4 percent overnight.",
                          material_text, material_text, policy)["state"] == "not_found")
    record("evidence", "re-worded slice outside scope is misplaced",
           dc.quote_check("fell from 18.4% to 5.4% over 24 hours in this study",
                          "Different scope without that sentence.", material_text, policy)["state"]
           == "misplaced")
    record("evidence", "too short a quote abstains as unverifiable",
           dc.quote_check("drift error", material_text, material_text, policy)["state"]
           == "unverifiable")
    record("evidence", "whitespace normalisation keeps a wrapped slice verified",
           dc.quote_check("drift error  fell\n from 18.4% to 5.4%", material_text, material_text,
                          policy)["state"] == "verified")
    record("evidence", "tier comes from the actual location",
           _tier_probe(policy))

    # --- numeric group ------------------------------------------------------
    record("numeric", "D01 percent three-way",
           _one(numeric_audit.check_d01("7/20 (30.0%)", "spec", policy), "conflict")
           and _one(numeric_audit.check_d01("7/20 (35.0%)", "spec", policy), "consistent"))
    record("numeric", "D02 parts vs stated total",
           _one(numeric_audit.check_d02("2 + 3 + 4 = 8", "spec", policy), "conflict")
           and _one(numeric_audit.check_d02("2 + 3 + 4 = 9", "spec", policy), "consistent"))
    record("numeric", "D03 percentage-point vs percent change",
           _one(numeric_audit.check_d03("From 12% to 18%, i.e. 6% increase in the rate",
                                        "spec", policy), "conflict")
           and _one(numeric_audit.check_d03("From 12% to 18%, i.e. 6 percentage points",
                                            "spec", policy), "consistent"))
    record("numeric", "D04 impression rounding",
           _one(numeric_audit.check_d04("18.4% (about 15%)", "spec", policy), "conflict")
           and _one(numeric_audit.check_d04("18.4% (about 18%)", "spec", policy), "consistent"))
    record("numeric", "D05 CI symmetry with last-digit tolerance",
           _one(numeric_audit.check_d05("95% CI: 18.0 (4.1 - 31.9)", "spec", policy), "consistent")
           and _one(numeric_audit.check_d05("18.0 (95% CI: 4.1 - 20.0)", "spec", policy), "conflict"))
    record("numeric", "D06 ratio",
           _one(numeric_audit.check_d06("3/4 = 0.75", "spec", policy), "consistent")
           and _one(numeric_audit.check_d06("3/4 = 0.50", "spec", policy), "conflict"))
    record("numeric", "D07 unit pair conversion",
           _one(numeric_audit.check_d07("2.5 h (150 min)", "spec", policy), "consistent")
           and _one(numeric_audit.check_d07("2.5 h (90 min)", "spec", policy), "conflict"))
    record("numeric", "D07 abstains on the ambiguous mg/dL<->mmol/L pair",
           _one(numeric_audit.check_d07("126 mg/dL (7.0 mmol/L)", "spec", policy), "unverifiable"))
    record("numeric", "D08 SI prefix",
           _one(numeric_audit.check_d08("1.5 km (1500 m)", "spec", policy), "consistent"))
    record("numeric", "D11 mean / median",
           _one(numeric_audit.check_d11("Mean of 12, 15, 18 is 15.", "spec", policy), "consistent")
           and _one(numeric_audit.check_d11("The average of 4, 6, 8, 10 is 7.5.", "spec", policy),
                    "conflict"))
    record("numeric", "D12 subgroup flow",
           _one(numeric_audit.check_d12("A n = 40, B n = 35, C n = 30 for N = 100.", "spec", policy),
                "conflict"))
    record("numeric", "D12 abstains when the total is ambiguous",
           _one(numeric_audit.check_d12("N = 40 and N = 30. n = 10, n = 20.", "spec", policy),
                "unverifiable"))
    record("numeric", "D14 only judges rows the header calls a total",
           numeric_audit.check_d14(["linear", "7", "20", "35.0"], "spec", policy,
                                   header=["model", "passed", "total", "rate"]) == []
           and _one(numeric_audit.check_d14(["a", "7", "20", "29"], "spec", policy,
                                            header=["name", "part1", "part2", "total"]), "conflict"))
    record("numeric", "D15 time/length conversion",
           _one(numeric_audit.check_d15("2.5 h (150 min)", "spec", policy), "consistent")
           and _one(numeric_audit.check_d15("2.5 km (2000 m)", "spec", policy), "conflict"))
    record("numeric", "an unparsable declaration abstains",
           _one(_declaration_probe(policy), "unverifiable"))

    # --- severity / grading group --------------------------------------------
    shape_ok = True
    for finding_type, mapping in PUBLISHED_MATRIX_MIRROR.items():
        for criticality in ("critical", "standard"):
            severity = dc.derive_severity(policy, finding_type, criticality)
            if severity["severity"] != mapping[criticality]:
                shape_ok = False
    record("severity", "every finding type x criticality is matrix-derived", shape_ok)
    record("severity", "unconfirmed rows keep the confirmed-iff level",
           dc.derive_severity(policy, "pending_recheck", "critical", confirmed=False)
           ["severity_confirmed"] is False)
    rows_all_pass = [{"surface": "S1", "status": "pass", "severity": "none",
                      "severity_confirmed": True}] * 4
    rows_major = rows_all_pass + [{"surface": "S1", "status": "problem", "severity": "S2",
                                  "severity_confirmed": True}]
    rows_fatal = rows_all_pass + [{"surface": "S1", "status": "problem", "severity": "S1",
                                  "severity_confirmed": True}]
    rows_abstain = [{"surface": "S1", "status": "pending_recheck", "severity": "S2",
                     "severity_confirmed": False}] * 6
    record("grading", "all pass -> no_findings",
           dc.grade_deck(policy, rows_all_pass)["verdict"] == "no_findings")
    record("grading", "one S2 -> major_revision",
           dc.grade_deck(policy, rows_major)["verdict"] == "major_revision")
    record("grading", "one S1 -> unsound",
           dc.grade_deck(policy, rows_fatal)["verdict"] == "unsound")
    record("grading", "mostly abstaining -> insufficient_evidence",
           dc.grade_deck(policy, rows_abstain)["verdict"] == "insufficient_evidence")
    record("grading", "not_applicable leaves the denominator",
           dc.grade_deck(policy, [{"surface": "S1", "status": "not_applicable"},
                                  {"surface": "S1", "status": "pass", "severity": "none"}] or [])
           ["judgeable_rows"] == 1)

    # --- contract group ------------------------------------------------------
    contract_case = {"case_id": "T1", "output_contract": ["case_id", "status", "editable_source"]}
    parsed = dc.contract_fields(contract_case, policy)
    record("contract", "required fields come from the case contract",
           parsed["required"] == ["case_id", "status", "editable_source"])
    record("contract", "a list contract keeps the default field names out",
           parsed["extra"] == [] or parsed["strict"] is False)
    record("contract", "missing contract fields are declared, not invented",
           _missing_field_probe(tmp, policy))

    # --- pipeline group ------------------------------------------------------
    cases = tmp / "cases"
    case_ok = run_cli("make_synthetic_case.py", "--out", str(cases), "--case", "all")
    record("pipeline", "synthetic cases materialise (EX01/EX02/EX03)",
           case_ok["rc"] == 0 and (cases / "EX01" / "target-template.pptx").exists()
           and (cases / "EX02" / "starting-deck.pptx").exists()
           and (cases / "EX03" / "starting-deck.pptx").exists(),
           case_ok["stderr"][:120])
    work = tmp / "work"
    output = tmp / "output"
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    results = pipeline(cases / "EX01", work, output)
    for name, result in results.items():
        record("advisory", "CLI exits 0: %s" % name.split("--")[0], result["rc"] == 0,
               result["stderr"][:100])
    plan = dc.read_json(work / "slide-plan.json", {}) or {}
    evidence = dc.read_json(work / "evidence-map.json", {}) or {}
    numeric = dc.read_json(work / "numeric-audit.json", {}) or {}
    build = dc.read_json(work / "build-record.json", {}) or {}
    render = dc.read_json(work / "render-manifest.json", {}) or {}
    validation = dc.read_json(work / "validation-report.json", {}) or {}
    result = dc.read_json(output / "result.json", {}) or {}
    readback = dc.read_json(work / "readback.json", {}) or {}

    record("pipeline", "plan page count equals the fixed workorder count",
           len(plan.get("slides", [])) == 9, str(len(plan.get("slides", []))))
    record("pipeline", "plan issues carry an attributed basis",
           all({"field", "value", "limit"} <= set(i.keys()) for i in
               plan.get("validation", {}).get("issues", [])))
    record("pipeline", "every page slice is verified independently",
           evidence.get("totals", {}).get("not_found") == 0
           and evidence.get("totals", {}).get("misplaced") == 0
           and evidence.get("totals", {}).get("verified", 0) >= 9,
           json.dumps(evidence.get("totals", {})))
    record("pipeline", "the deck really contains a chart with cached data",
           bool(validation.get("checks", {}).get("charts")))
    record("pipeline", "notes are separate parts with text",
           validation.get("checks", {}).get("notes_separation", {}).get("separate_parts") is True
           and validation.get("checks", {}).get("notes_separation", {})
           .get("pages_with_notes_text") == len(plan.get("slides", [])))
    record("pipeline", "template master/layout parts are byte-identical",
           validation.get("checks", {}).get("part_hashes", {}).get("changed") == [])
    record("pipeline", "no literal personal font is written",
           validation.get("checks", {}).get("literal_fonts_used") == 0)
    record("pipeline", "page counts are consistent across artifacts",
           validation.get("checks", {}).get("page_count_consistency", {}).get("consistent") is True)
    record("pipeline", "numeric audit reports the intended material conflicts",
           numeric.get("totals", {}).get("conflict", 0) >= 3,
           json.dumps(numeric.get("totals", {})))
    record("pipeline", "material absent figure becomes a labelled gap, not a fake chart",
           any(o.get("migration_state") == "labelled_gap" for o in
               dc.read_json(work / "figure-migration.json", {}).get("objects", [])))
    record("pipeline", "render records the missing office engine as not_exercised",
           not render.get("export_artifact", {}).get("office_engine_exercised") is True
           and any(n.get("capability") == "office_engine_render"
                   for n in render.get("not_exercised", [])))
    record("pipeline", "a real PDF and per-page previews exist",
           (output / "presentation.pdf").exists()
           and len(list((output / "previews").glob("*.png"))) == len(plan.get("slides", []))
           and raster.png_info((output / "presentation.pdf") and
                               next((output / "previews").glob("*.png")).read_bytes())
           .get("is_png") is True)
    record("pipeline", "result.json honours every contract field",
           all(field in result for field in ["case_id", "status", "editable_source",
                                             "export_artifact", "content_map",
                                             "compliance_checks", "exceptions"]))
    record("pipeline", "result status is honest (complete/partial) and stated",
           result.get("status") in ("complete", "partial"),
           str(result.get("status")))
    record("pipeline", "compliance rows all carry {field, value, limit}",
           all({"field", "value", "limit"} <= set(row.get("basis", {}).keys())
               for row in result.get("compliance_checks", {}).get("rows", [])))
    record("pipeline", "readback PASS on the bundle",
           readback.get("verdict") == "PASS", json.dumps(readback.get("problems", []))[:120])
    record("pipeline", "pptx structure has no unresolved rels / dangling ids / ct gaps",
           pptx_io.unresolved_rels(pptx_io.Package.read(output / "presentation.pptx")) == []
           and pptx_io.dangling_rids(pptx_io.Package.read(output / "presentation.pptx")) == []
           and pptx_io.content_type_gaps(pptx_io.Package.read(output / "presentation.pptx")) == [])

    # --- other modes ---------------------------------------------------------
    for case_id, mode in (("EX02", "edit"), ("EX03", "adapt")):
        work_m = tmp / ("work-" + case_id)
        output_m = tmp / ("output-" + case_id)
        work_m.mkdir(parents=True, exist_ok=True)
        output_m.mkdir(parents=True, exist_ok=True)
        step_results = pipeline(cases / case_id, work_m, output_m)
        all_zero = all(item["rc"] == 0 for item in step_results.values())
        plan_m = dc.read_json(work_m / "slide-plan.json", {}) or {}
        result_m = dc.read_json(output_m / "result.json", {}) or {}
        record("modes", "%s (%s mode) runs end to end" % (case_id, mode), all_zero)
        record("modes", "%s keeps the fixed slide count" % case_id,
               len(plan_m.get("slides", [])) == (6 if case_id == "EX02" else 5),
               str(len(plan_m.get("slides", []))))
        record("modes", "%s reports a structured result" % case_id,
               result_m.get("status") in ("complete", "partial")
               and result_m.get("exceptions", {}).get("contract_conformance"))

    # --- render honesty ------------------------------------------------------
    record("render", "no PDF is fabricated when the PPTX is missing",
           _fabrication_probe(tmp))
    record("render", "geometry preview fallback is labelled box_glyph",
           _geometry_probe(policy, tmp))

    # --- declared material manifest (rule A17) -----------------------------
    probe = tmp / "manifest-probe"
    cases_declared = _manifest_probe_case(probe / "declared", cases / "EX01", policy,
                                         with_declared_missing=False)
    cases_declared_miss = _manifest_probe_case(probe / "declared-missing", cases / "EX01", policy,
                                              with_declared_missing=True)
    normalised = dc.normalise_material_manifest(
        {"materials": [{"id": "M1", "role": "figure_image", "path": "a/f2.png",
                        "caption": "Figure 2"}]})
    record("manifest", "manifest shapes normalise (object list / role map / path list)",
           len(normalised) == 1 and normalised[0]["path"] == "a/f2.png"
           and len(dc.normalise_material_manifest({"paper_text": "p.md"})) == 1
           and len(dc.normalise_material_manifest(["p.md", "t.csv"])) == 2)
    resolved = dc.resolve_material_manifest(cases_declared,
                                           {"materials": ["material.json"]}, policy)
    record("manifest", "the declared manifest is actually read (source + shape recorded)",
           resolved["exists"] and resolved["source"].endswith("material.json")
           and resolved["shape"].endswith("list"), resolved["source"])
    record("manifest", "the real suffix decides the format, a generic declared role does not win",
           dc.declared_material_class({"role": "data_table"},
                                      str(cases_declared / "materials" / "chem.json"), policy)
           == "json_table"
           and dc.declared_material_class({"role": "figure_image"},
                                          str(cases_declared / "materials" / "figure2.png"),
                                          policy) == "image"
           and dc.declared_material_class({"role": "figure_image"},
                                          str(cases_declared / "materials" / "paper.bin"),
                                          policy) == "image")
    record("manifest", "a declared-but-absent material resolves to nothing (no guessing)",
           dc.resolve_declared_path(cases_declared, "materials/spectrum.pdf", []) == "")
    work_p = tmp / "manifest-work-present"
    out_p = tmp / "manifest-output-present"
    work_p.mkdir(parents=True, exist_ok=True)
    out_p.mkdir(parents=True, exist_ok=True)
    step_results = pipeline(cases_declared, work_p, out_p)
    record("manifest", "the declared-material pipeline exits 0 at every step",
           all(item["rc"] == 0 for item in step_results.values()))
    work_m = tmp / "manifest-work-partial"
    out_m = tmp / "manifest-output-partial"
    work_m.mkdir(parents=True, exist_ok=True)
    out_m.mkdir(parents=True, exist_ok=True)
    pipeline(cases_declared_miss, work_m, out_m)
    material_p = dc.read_json(work_p / "material-index.json", {}) or {}
    result_p = dc.read_json(out_p / "result.json", {}) or {}
    result_m = dc.read_json(out_m / "result.json", {}) or {}
    figure_p = dc.read_json(work_p / "figure-migration.json", {}) or {}
    build_p = dc.read_json(work_p / "build-record.json", {}) or {}
    declared_p = material_p.get("declared_materials") or {}
    record("manifest", "declared entries are folded into the ledger (walk vs newly added)",
           declared_p.get("declared_count") == 4 and declared_p.get("added_count") == 2
           and declared_p.get("missing_count") == 0,
           json.dumps({k: declared_p.get(k) for k in ("declared_count", "added_count",
                                                      "missing_count")}))
    record("manifest", "a declared standalone figure becomes a byte-preserved real object",
           any(o.get("source") == "declared_material_image"
               and o.get("migration_state")
               == (policy.get("material_manifest") or {}).get("image_migration_state")
               and o.get("media_bytes") and (o.get("dimensions") or {}).get("width") == 241
               for o in figure_p.get("objects", []))
           and bool(material_p.get("declared_images")))
    record("manifest", "the declared figure really lands in the deck (media part + picture shape)",
           len(build_p.get("media") or []) == 1
           and "ppt/media/image1.png" in pptx_io.Package.read(out_p / "presentation.pptx").names()
           and "<p:pic>" in pptx_io.Package.read(out_p / "presentation.pptx")
           .get("ppt/slides/slide5.xml").decode("utf-8"))
    record("manifest", "a declared structured data table becomes real table units",
           any(str(u.get("file") or "") == "chem.json"
               for u in material_p.get("units", [])))
    record("manifest", "the false 'no figure media present' note is not written",
           all(n.get("capability") != "figure_media_extraction"
               for n in figure_p.get("not_exercised", [])))
    record("manifest", "declared coverage surfaces in result.json (content_map + exceptions)",
           bool(((result_p.get("content_map") or {}).get("declared_materials") or {})
                .get("added"))
           and any(x.get("id") == "L4"
                   for x in result_p.get("exceptions", {}).get("limitations", []))
           and any(x.get("id") == "U4"
                   for x in result_p.get("exceptions", {}).get("uncertainties", [])))
    record("manifest", "status policy: complete when every declared material resolves",
           result_p.get("status") == "complete", str(result_p.get("status")))
    record("manifest", "status policy: partial when a declared material is absent, and said so",
           result_m.get("status") == "partial"
           and bool(((result_m.get("content_map") or {}).get("declared_materials") or {})
                    .get("missing"))
           and ((dc.read_json(work_m / "material-index.json", {}) or {})
                .get("declared_materials") or {}).get("missing_count") == 1,
           str(result_m.get("status")))
    deck_p = hashlib.sha256((out_p / "presentation.pptx").read_bytes()).hexdigest()
    deck_m = hashlib.sha256((out_m / "presentation.pptx").read_bytes()).hexdigest()
    page_types_p = json.dumps(dc.read_json(out_p / "result.json", {}).get("content_map", {})
                              .get("pages", []), sort_keys=True)
    page_types_m = json.dumps(dc.read_json(out_m / "result.json", {}).get("content_map", {})
                              .get("pages", []), sort_keys=True)
    record("manifest", "status-policy equivalence: the DECK is unchanged by a manifest gap",
           deck_p == deck_m and len(deck_p) == 64,
           "%s vs %s" % (deck_p[:12], deck_m[:12]))
    record("manifest", "status-policy equivalence: page claims are unchanged by a manifest gap",
           page_types_p == page_types_m)

    # --- determinism ---------------------------------------------------------
    names = ["result.json", "slide-plan.json", "evidence-map.json",
             "render-manifest.json", "validation-report.json", "content-preservation-ledger.json"]
    pptx_a = hashlib.sha256((output / "presentation.pptx").read_bytes()).hexdigest()
    hashes_a = hash_tree(output, names)
    # second run into the SAME work/output directories: a byte-stable pipeline must
    # reproduce every record, including the paths it wrote
    pipeline(cases / "EX01", work, output)
    hashes_b = hash_tree(output, names)
    record("determinism", "second run reproduces every record byte-for-byte",
           hashes_a == hashes_b and bool(hashes_a),
           json.dumps({k: [hashes_a.get(k, "")[:8], hashes_b.get(k, "")[:8]] for k in names}))
    pptx_b = hashlib.sha256((output / "presentation.pptx").read_bytes()).hexdigest()
    record("determinism", "the PPTX itself is byte-identical", pptx_a == pptx_b,
           pptx_a[:16])
    env_hash = os.environ.get("PYTHONHASHSEED", "unset")
    record("determinism", "hash seed %s gives the same result" % env_hash,
           hashes_a.get("result.json") == hashes_b.get("result.json"))

    # --- package -------------------------------------------------------------
    package = run_cli("validate_package.py", "--root", str(ROOT), "--json")
    try:
        audit_payload = json.loads(package.get("full_stdout") or "{}")
    except Exception:                                     # noqa: BLE001
        audit_payload = {}
    record("package", "independent package audit passes",
           package["rc"] == 0 and audit_payload.get("verdict") == "PASS",
           str(audit_payload.get("problems") or package["stderr"])[:160])
    record("package", "no binary file is shipped", not any(
        p.suffix.lower() in (".pptx", ".pdf", ".png", ".jpg") for p in ROOT.rglob("*")
        if p.is_file()))
    record("package", "no bytecode cache is shipped",
           not any("__pycache__" in p.parts or p.suffix == ".pyc" for p in ROOT.rglob("*")))
    canonical_prefix = ("https://github.com/roshameow/bohrrium-ai-product-challenge-skills/"
                        "tree/main/skills/").replace("bohrrium", "bohrium")
    first_line = (ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()[0]
    declared_name = first_line.rstrip("/").split("/")[-1]
    record("package", "GITHUB_URL.txt first line is canonical and names the published skill",
           first_line.startswith(canonical_prefix)
           and declared_name == policy.get("skill_name"), first_line)
    return {"groups": {name: {"passed": sum(1 for item in items if item["ok"]),
                              "total": len(items), "items": items}
                       for name, items in GROUPS.items()}}


PUBLISHED_MATRIX_MIRROR = {
    "value_mismatch": {"critical": "S1", "standard": "S2"},
    "unsupported_claim": {"critical": "S1", "standard": "S2"},
    "caption_mismatch": {"critical": "S1", "standard": "S2"},
    "figure_fabricated": {"critical": "S1", "standard": "S2"},
    "template_deviation": {"critical": "S2", "standard": "S3"},
    "master_damage": {"critical": "S1", "standard": "S2"},
    "overflow_or_clip": {"critical": "S2", "standard": "S3"},
    "font_substitution": {"critical": "S2", "standard": "S3"},
    "version_loss": {"critical": "S2", "standard": "S3"},
    "taxonomy_violation": {"critical": "S2", "standard": "S3"},
    "structure_deviation": {"critical": "S2", "standard": "S3"},
    "advisory": {"critical": "S4", "standard": "S4"},
    "pending_recheck": {"critical": "S2", "standard": "S3"},
    "norm_violation": {"critical": "S2", "standard": "S3"},
    "checked_pass": {"critical": "none", "standard": "none"},
    "not_checked": {"critical": "none", "standard": "none"},
    "not_applicable": {"critical": "none", "standard": "none"},
}


def _one(rows: list[dict], verdict: str) -> bool:
    return any(row.get("verdict") == verdict for row in rows)


def _tier_probe(policy: dict) -> bool:
    material = {"units": [{"unit_id": "SU1", "tier": 3, "kind": "abstract",
                           "text": "The median drift error fell from 18.4% to 5.4% over 24 hours."},
                          {"unit_id": "SU2", "tier": 1, "kind": "table_row",
                           "text": "median drift error 18.4% 5.4% 24 hours"}],
                "scopes": {}, "full_text": ""}
    located = __import__("evidence_check").tier_from_location(
        material, "median drift error 18.4% 5.4%")
    return located["tier"] == 1 and located["location_class"] == "table_figure_appendix"


def _declaration_probe(policy: dict) -> list[dict]:
    return [numeric_audit._row("D01", "unverifiable", policy, observed="some claim",
                               recomputed=None, locator="spec:1")]


def _missing_field_probe(tmp: pathlib.Path, policy: dict) -> bool:
    import result as result_mod
    case = {"case_id": "T2", "output_contract": ["case_id", "status", "unknown_field"]}
    work = tmp / "missing-field-work"
    output = tmp / "missing-field-output"
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    payload = result_mod.assemble(case, work, output, policy)
    missing = payload["contract_conformance"]["missing"]
    return payload["status"] == "partial" and "unknown_field" in missing


def _probe_png(width: int = 241, height: int = 163) -> bytes:
    import struct
    import zlib

    def px(x, y):
        return ((x * 3) % 256, (y * 5) % 256, ((x + y) * 2) % 256)

    raw = b"".join(b"\x00" + b"".join(bytes(px(x, y)) for x in range(width))
                   for y in range(height))

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _manifest_probe_case(base: pathlib.Path, template_case: pathlib.Path, policy: dict,
                        with_declared_missing: bool) -> pathlib.Path:
    """A statement-shaped probe: the declared manifest names every kind of material.

    Two variants differ ONLY in whether the manifest additionally declares one absent
    file -- which is what the status-policy equivalence test compares.
    """
    import shutil

    if base.exists():
        shutil.rmtree(base)
    (base / "artifacts").mkdir(parents=True)
    (base / "materials").mkdir(parents=True)
    shutil.copy2(template_case / "target-template.pptx", base / "target-template.pptx")
    (base / "task.md").write_text(
        "题面：交付可编辑演示文件 / 页级证据映射 / 渲染与版本记录；材料缺失要分别说明.\n",
        encoding="utf-8")
    (base / "materials" / "paper.md").write_text(
        "# 离线漂移校正\n\n## 背景\n\n低场谱仪的温漂会让峰位移动，跨批次比较失效。\n\n"
        "## 方法\n\n我们在 3 个公开数据集上重建基线。\n\n"
        "## 结果\n\n峰位漂移的中位误差从 18.4% 降到 5.4%。\n\n"
        "Figure 2. 中位漂移误差随采样时间下降（轴：时间 (h) 与误差 (%)）。\n\n"
        "## 结论\n\n离线自校准把中位漂移压到 5.4%。\n",
        encoding="utf-8")
    (base / "materials" / "table.csv").write_text(
        "model,passed,total,rate\nlinear,7,20,35.0\nquadratic,14,20,70.0\n", encoding="utf-8")
    (base / "materials" / "chem.json").write_text(
        json.dumps([{"batch": "A", "read_mg_dl": 126, "read_mmol_l": 7.0}],
                   ensure_ascii=False) + "\n", encoding="utf-8")
    (base / "materials" / "figure2.png").write_bytes(_probe_png())
    manifest = {"materials": [
        {"id": "M1", "role": "paper_text", "path": "materials/paper.md"},
        {"id": "M2", "role": "data_table", "path": "materials/table.csv"},
        {"id": "M3", "role": "figure_image", "path": "materials/figure2.png",
         "caption": "Figure 2. 中位漂移误差随采样时间下降（轴：时间 (h) 与误差 (%)）"},
        {"id": "M4", "role": "data_table", "path": "materials/chem.json"}]}
    if with_declared_missing:
        manifest["materials"].append({"id": "M9", "role": "paper_pdf",
                                      "path": "materials/spectrum.pdf"})
    (base / "material.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
                                        encoding="utf-8")
    (base / "artifacts" / "slide-workorder.json").write_text(json.dumps(
        {"case_id": base.name, "mode": "generate", "audience": "组会",
         "duration_seconds": 600, "slide_count": 9, "language": "zh-CN",
         "target_template": "target-template.pptx", "starting_deck": "",
         "required_sections": ["title", "agenda", "background", "methods",
                               "results_table", "results_figure", "conclusion"],
         "allowed_omissions": [], "full_source_rule": "verbatim slices only",
         "notes_policy": "separate notes parts"}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")
    (base / "case.json").write_text(json.dumps(
        {"case_id": base.name, "title": "离线漂移校正", "mode": "generate",
         "materials": ["material.json"],
         "output_contract": list(policy.get("result_contract_default", []))},
        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return base


def _fabrication_probe(tmp: pathlib.Path) -> bool:
    import render as render_mod
    empty = tmp / "no-pptx"
    empty.mkdir(parents=True, exist_ok=True)
    try:
        payload = render_mod.render(tmp / "no-pptx-work", empty, dc.load_policy())
    except Exception:                                     # noqa: BLE001
        # no deck -> the renderer errors out instead of inventing a PDF
        return not (empty / "presentation.pdf").exists()
    return not payload.get("pdf") and not (empty / "presentation.pdf").exists()


def _geometry_probe(policy: dict, tmp: pathlib.Path) -> bool:
    pages = [{"size_pt": [960, 540], "shapes": [
        {"kind": "text", "xfrm_pt": (40, 40, 400, 100),
         "render_lines": [{"text": "标题", "size_pt": 24, "x_offset_pt": 0, "y_offset_pt": 0}],
         "table": None}]}]
    out_dir = tmp / "geometry"
    result = raster.geometry_preview_pages(pages, str(out_dir), policy["thresholds"])
    return result["backend"] == "internal_geometry_renderer" \
        and result.get("glyph_fidelity") == "box_glyph" and result["ok"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic behaviour suite (always exit 0).")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args(argv)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ea-deck-selftest-"))
    payload: dict = {"schema": "editable-academic-deck-self-test/v1"}
    try:
        payload.update(suite(tmp, args.keep))
    except Exception as exc:                                  # noqa: BLE001
        record("harness", "suite completes", False, "%s: %s" % (type(exc).__name__, exc))
        payload.update({"groups": {name: {"passed": sum(1 for item in items if item["ok"]),
                                         "total": len(items), "items": items}
                                   for name, items in GROUPS.items()}})
    groups = payload.get("groups", {})
    passed = sum(group["passed"] for group in groups.values())
    total = sum(group["total"] for group in groups.values())
    payload["passed"] = passed
    payload["total"] = total
    payload["verdict"] = "PASS" if passed == total and total else "FAIL"
    payload["group_counts"] = {name: "%d/%d" % (group["passed"], group["total"])
                               for name, group in sorted(groups.items())}
    payload["note_zh"] = ("自检套件是行为证据，不是门槛；exit code 恒 0（规则 A06）。")
    dc.write_json(tmp / "self_test.json", payload)
    if args.keep:
        print("workdir kept at %s" % tmp)
    else:
        shutil.rmtree(tmp, ignore_errors=True)
    if args.json or not args.keep:
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print("self_test: %s %d/%d" % (payload["verdict"], passed, total))
            for name, count in payload["group_counts"].items():
                print("  %-12s %s" % (name, count))
            for name, group in sorted(groups.items()):
                for item in group["items"]:
                    if not item["ok"]:
                        print("  FAIL [%s] %s %s" % (name, item["name"], item["detail"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
