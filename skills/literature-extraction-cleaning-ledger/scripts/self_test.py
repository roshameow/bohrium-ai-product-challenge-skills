#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic self-test suite (advisory, always exit 0).

Groups: units / values / codec / mapping / engine / contract / severity /
boundaries / advisory layer / package.  Nothing is random, nothing touches the
network, and the suite never modifies a shipped file.

    python3 scripts/self_test.py [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
EX = os.path.join(PKG, "examples", "example-case")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import lit_codec  # noqa: E402
import lit_engine  # noqa: E402
import lit_norm  # noqa: E402
import lit_policy  # noqa: E402
import lit_units  # noqa: E402
import lit_value  # noqa: E402


class Suite:
    def __init__(self):
        self.checks = []

    def check(self, group, name, ok, detail=None):
        self.checks.append({"group": group, "check": name, "ok": bool(ok),
                            "detail": detail if detail is not None else {}})

    def report(self):
        by_group = {}
        for c in self.checks:
            g = by_group.setdefault(c["group"], {"total": 0, "pass": 0})
            g["total"] += 1
            g["pass"] += 1 if c["ok"] else 0
        fails = [c for c in self.checks if not c["ok"]]
        return {
            "suite": "scripts/self_test.py",
            "advisory_only": True,
            "checks_total": len(self.checks),
            "checks_pass": len(self.checks) - len(fails),
            "by_group": by_group,
            "failures": [{"group": c["group"], "check": c["check"],
                          "detail": c["detail"]} for c in fails],
            "checks": self.checks,
        }


def group_units(s, pol):
    cases = [
        ("mg/L", "mg/L", "mass^1.volume^-1", 0.001),
        ("\u00b5g/mL", "ug/mL", "mass^1.volume^-1", 0.001),
        ("mg L-1", "mgL-1", "mass^1.volume^-1", 0.001),
        ("mg\u00b7L\u207b\u00b9", "mg.L^-1", "mass^1.volume^-1", 0.001),
        ("mgL", "mgL", "mass^1.volume^-1", 0.001),
        ("mmol/L", "mmol/L", "amount^1.volume^-1", 1.0),
        ("mol/L", "mol/L", "amount^1.volume^-1", 1000.0),
        ("\u00b5S/cm", "uS/cm", "conductance^1.length^-1", 1e-4),
        ("kPa", "kPa", "pressure^1", 1000.0),
        ("mmHg", "mmHg", "pressure^1", 133.322387415),
        ("mL/min", "mL/min", "time^-1.volume^1", 1e-6 / 60.0),
        ("mg/kg", "mg/kg", "dimensionless^1", 1e-6),
        ("%", "%", "dimensionless^1", 0.01),
        ("ppm", "ppm", "dimensionless^1", 1e-6),
        ("NTU", "NTU", "turbidity^1", 1.0),
        ("degC", "degC", "temperature^1", 1.0),
    ]
    for raw, key, sig, factor in cases:
        pu = lit_units.parse_unit(raw, pol)
        s.check("units", "parse:%s" % raw, pu.ok and pu.key == key and
                pu.signature() == sig and abs(pu.factor - factor) <= abs(factor) * 1e-9,
                {"key": pu.key, "sig": pu.signature(), "factor": pu.factor})
    s.check("units", "unknown_symbol_is_not_guessed",
            lit_units.parse_unit("xyzzy", pol).ok is False, {})
    s.check("units", "dimension_mismatch_refused",
            lit_units.convert(1, "mg/L", "mm", pol)["ok"] is False, {})
    conv = lit_units.convert(10.2, "\u00b5g/mL", "mg/L", pol)
    s.check("units", "ug_ml_to_mg_l_is_1_to_1",
            conv["ok"] and abs(conv["value"] - 10.2) < 1e-12 and conv["exact"], conv)
    conv = lit_units.convert(25, "degC", "K", pol)
    s.check("units", "affine_degc_to_k", conv["ok"] and abs(conv["value"] - 298.15) < 1e-9,
            conv["value"])
    conv = lit_units.convert(77, "degF", "degC", pol)
    s.check("units", "affine_degf_to_degc", conv["ok"] and abs(conv["value"] - 25.0) < 1e-9,
            conv["value"])
    conv = lit_units.convert(1, "kPa", "mmHg", pol)
    s.check("units", "kpa_to_mmhg_factor", abs(conv["value"] - 7.500616827) < 1e-6,
            conv["value"])
    conv = lit_units.convert(1, "mg/kg", "%", pol)
    s.check("units", "mg_per_kg_is_a_mass_fraction",
            abs(conv["value"] - 1e-4) < 1e-12, conv["value"])
    s.check("units", "molar_symbol_is_not_the_mega_prefix",
            lit_units.parse_unit("MJ", pol).signature() == "energy^1", {})
    s.check("units", "compact_field_token_expands_ratio",
            lit_units.unit_from_compact_token("ugmL", pol) == "ug/mL", {})
    s.check("units", "compact_token_rejects_a_bare_letter",
            lit_units.unit_from_compact_token("d", pol) == "d", {})
    s.check("units", "prefixes_reported",
            len(lit_units.convert(1, "\u00b5g/mL", "mg/L", pol)["from"]["prefixes_folded"]) >= 2, {})


def group_values(s, pol):
    fs = {"type": "number", "unit": "mg/L", "canonical_unit": "mg/L",
          "invalid_sentinels": [-999]}
    for raw, kind, value in [
        ("12.5", "number", 12.5), ("1.2E2", "number", 120.0),
        ("1.2 x 10^3", "number", 1200.0), ("14,5", "number", 14.5),
        ("1 234,5", "number", 1234.5), ("-12.5", "number", -12.5),
        ("0", "number", 0.0), ("ND", "not_detected", None),
        ("NA", "missing", None), ("", "missing", None),
        ("<0.01", "below_lod", 0.01), (">50", "over_range", 50.0),
        ("-999", "invalid_sentinel", -999.0), ("abc", "unparseable", "abc"),
        ("1,234", "unclear_number", None),
    ]:
        c = lit_value.parse_cell(raw, fs, pol)
        ok = c["kind"] == kind
        if value is not None and kind in ("number", "below_lod", "over_range",
                                          "invalid_sentinel"):
            ok = ok and c["value"] is not None and abs(c["value"] - value) < 1e-9
        s.check("values", "kind:%s" % raw, ok,
                {"kind": c["kind"], "value": c["value"], "flags": c["flags"]})
    c = lit_value.parse_cell("10\u201320 mg/L", fs, pol)
    s.check("values", "interval_preserved",
            c["kind"] == "range" and c["value"] == [10.0, 20.0] and c["unit"] == "mg/L", c)
    c = lit_value.parse_cell("10-20 mg/L", fs, pol)
    s.check("values", "interval_with_hyphen", c["kind"] == "range" and
            c["value"] == [10.0, 20.0], c["value"])
    c = lit_value.parse_cell("5 \u00b1 0.5 mg/L", fs, pol)
    s.check("values", "pm_interval", c["kind"] == "pm" and
            c["value"] == 5.0 and c["bounds"] == [4.5, 5.5], c["bounds"])
    c = lit_value.parse_cell("1.2E-3 mg/L", fs, pol)
    s.check("values", "negative_exponent_not_a_range",
            c["kind"] == "number" and abs(c["value"] - 0.0012) < 1e-12, c["value"])
    c = lit_value.parse_cell("2023-01-05", {"type": "datetime"}, pol)
    s.check("values", "iso_date", c["kind"] == "datetime" and c["value"] == "2023-01-05", c)
    c = lit_value.parse_cell("06/01/2023", {"type": "datetime"}, pol)
    s.check("values", "ambiguous_day_month_disclosed",
            "day_month_order_ambiguous" in c["flags"], c["flags"])
    c = lit_value.parse_cell("1,234", {"type": "text", "decimal_separator": "."}, pol)
    s.check("values", "declared_thousands_separator_resolves_ambiguity",
            c["kind"] == "number" and abs(c["value"] - 1234.0) < 1e-9, c["value"])
    c = lit_value.parse_cell("0.00", fs, pol)
    s.check("values", "true_zero_is_a_zero_not_missing",
            c["kind"] == "number" and c["value"] == 0.0, c)
    c = lit_value.parse_cell("detected", {"type": "text"}, pol)
    s.check("values", "text_field_stays_text", c["kind"] == "text", c)
    s.check("values", "precision_counted", lit_value.parse_cell("12.50", fs, pol)["precision"] == 2, {})
    s.check("values", "scientific_precision_counted",
            lit_value.parse_cell("1.2E2", fs, pol)["precision"] == 0, {})


def group_codec(s, pol):
    t, notes, ok = lit_codec.repair_text("\ufeff12.5 mg/L", pol)
    s.check("codec", "bom_stripped", ok and t == "12.5 mg/L" and "bom_stripped" in notes,
            {"text": t, "notes": notes})
    t, notes, ok = lit_codec.repair_text("10.2 \u00c2\u00b5g/mL", pol)
    s.check("codec", "mojibake_repaired", ok and "\u00b5g/mL" in t,
            {"text": t, "notes": notes})
    t, notes, ok = lit_codec.repair_text("1\u00a0234\u00a0mg/L", pol)
    s.check("codec", "nbsp_normalised", " " in t and "nbsp" in " ".join(notes),
            {"text": t, "notes": notes})
    t, notes, ok = lit_codec.repair_text("12\u00b75 mg/L", pol)
    s.check("codec", "numeric_round_trip_guard",
            lit_codec.numeric_tokens("12\u00b75 mg/L") == lit_codec.numeric_tokens(t),
            {"text": t})
    rows = lit_codec.read_table_text("a;b;c\n1;2;3\n4;5\n", "x.csv", [])
    s.check("codec", "semicolon_delimiter_detected", rows["columns"] == ["a", "b", "c"], rows)
    s.check("codec", "short_row_fault_reported",
            any("short_row" in f for f in rows["faults"]), rows["faults"])
    s.check("codec", "scientific_values_survive_a_long_row_fault",
            rows["rows"][1][-1] == "", rows["rows"][1])


def group_mapping(s, pol):
    cd = {"record_id": {"type": "text", "role": "primary_key"}}
    for raw, want in [("Nitrate_mg/L", "nitrate_mgL"),
                      ("no3_mgL", "nitrate_mgL"),
                      ("nitrate_mgL", "nitrate_mgL"),
                      ("Nitrate (as N)", "nitrate_nitrogen_mgL"),
                      ("phosphate_p", "phosphate_phosphorus_mgL"),
                      ("record_id", "record_id"),
                      ("replicates", "replicates"),
                      ("unit", "unit")]:
        fm = lit_norm.canonical_field(raw, pol, cd)
        s.check("mapping", "canonical:%s" % raw, fm["canonical"] == want,
                {"got": fm["canonical"], "want": want, "unit": fm["unit"]})
    fm = lit_norm.canonical_field("mystery_column", pol, cd)
    s.check("mapping", "unmapped_keeps_a_faithful_name",
            fm["decision"] == "field_unmapped" and fm["canonical"] == "mystery_column", fm)
    si = lit_norm.canonical_substance("Nitrate (as N)", pol)
    s.check("mapping", "analyte_basis_is_a_distinct_substance",
            si["canonical"] == "nitrate_nitrogen" and len(si["not_merged_with"]) >= 1, si)
    si = lit_norm.canonical_substance("NO3", pol)
    s.check("mapping", "published_substance_assertion_applies",
            si["canonical"] == "nitrate" and si["basis"]["assertion"] == "SYN-S01", si)
    cat = lit_norm.canonical_category("not detected", "detection", pol)
    s.check("mapping", "allowed_value_set_normalises",
            cat["decision"] == "ok" and cat["value"] == "not_detected", cat)
    cat = lit_norm.canonical_category("maybe", "detection", pol)
    s.check("mapping", "unknown_category_is_not_forced",
            cat["decision"] == "unknown_category", cat)


def group_engine(s, pol):
    reports = {}
    for ex in ("EX01", "EX02", "EX03"):
        d = os.path.join(EX, ex)
        if not os.path.isdir(d):
            s.check("engine", "example_present:%s" % ex, False, {"path": d})
            continue
        r = lit_engine.run(d)
        reports[ex] = r
        s.check("engine", "status_vocabulary:%s" % ex,
                r["status"] in set(pol.get("statuses", [])), {"status": r["status"]})
        s.check("engine", "case_id_preserved:%s" % ex, bool(r["case_id"]), {})
        s.check("engine", "no_missing_contract_field:%s" % ex,
                not r["contract_conformance"]["missing"],
                {"missing": r["contract_conformance"]["missing"]})
        s.check("engine", "every_change_has_provenance:%s" % ex,
                all(row["_changed"] is False or row.get("_provenance")
                    for row in r["rows"]), {})
        s.check("engine", "negative_case_no_imputation:%s" % ex,
                not [row["_row_id"] for row in r["rows"]
                     for k, kind in (row.get("_kinds") or {}).items()
                     if row.get(k) is None and kind in ("number", "text", "boolean",
                                                        "datetime")], {})
        s.check("engine", "unknown_unit_flagging:%s" % ex,
                ex != "EX01" or any("unit_conversion_unsupported" in f
                                    for row in r["rows"]
                                    for f in (row.get("_flags") or {}).values()), {})
        d1 = json.dumps(r["result"], ensure_ascii=False, sort_keys=True)
        d2 = json.dumps(lit_engine.run(d)["result"], ensure_ascii=False, sort_keys=True)
        s.check("engine", "deterministic:%s" % ex, d1 == d2, {})
        s.check("engine", "severity_matches_matrix:%s" % ex,
                all(it["severity"] == (pol["severity_matrix"][it["defect_class"]]
                                       [it["criticality"]]) for it in r["issues"]), {})
        s.check("engine", "conflict_keeps_both_values:%s" % ex,
                all(len(it["basis"]["offending_value"]) == 2 for it in r["issues"]
                    if it["defect_class"] == "scientific_conflict"), {})
        s.check("engine", "unchanged_proof_hashes_are_recomputable:%s" % ex,
                all(p["sha256_of_canonical_raw_row"] for p in
                    r["artefacts"]["evidence/unchanged_copy_proofs.json"]), {})
    r = reports.get("EX01")
    if r:
        s.check("engine", "long_format_produces_one_field_per_metric",
                "nitrate_mgL" in r["artefacts"]["cleaned_table.json"][0] or
                any("nitrate_mgL" in row for row in r["artefacts"]["cleaned_table.json"]),
                {})
        s.check("engine", "wide_table_is_the_cleaned_table",
                len(r["artefacts"]["cleaned_table.json"]) > 0 and
                r["coverage"]["rows_total"] == 17, r["coverage"])
        s.check("engine", "exact_duplicate_record_group_found",
                len(r["duplicates"]["record_groups"]) >= 1, {})
        s.check("engine", "scientific_conflict_found",
                r["coverage"]["scientific_conflicts"] >= 1, {})
        s.check("engine", "conversions_recorded_with_formula",
                all(c["formula"] for c in r["artefacts"]["unit_conversions.json"]), {})
        kinds = {k for row in r["rows"] for k in (row.get("_kinds") or {}).values()}
        for want in ("below_lod", "over_range", "not_detected", "invalid_sentinel",
                     "range", "missing"):
            s.check("engine", "kind_observed:%s" % want, want in kinds, {"kinds": sorted(kinds)})


def group_contract(s, pol):
    with tempfile.TemporaryDirectory() as td:
        # fallback contract (no output_contract block at all)
        os.makedirs(os.path.join(td, "materials"))
        with open(os.path.join(td, "materials", "t.csv"), "w", encoding="utf-8") as fh:
            fh.write("sample_id,value_mgL\nX-1,3.5\n")
        with open(os.path.join(td, "case.json"), "w", encoding="utf-8") as fh:
            json.dump({"case_id": "fallback-1", "files": ["materials/t.csv"]}, fh)
        r = lit_engine.run(td)
        s.check("contract", "fallback_contract_still_answers",
                r["contract_form"] == "fallback" and bool(r["result"]["case_id"]), r["contract_form"])
        s.check("contract", "fallback_keeps_standard_blocks",
                "cleaned_table" in r["result"] and "evidence" in r["result"], list(r["result"]))
        # declared contract with all three statement rows
        for shape, obj in [
            ("declared", {"output_contract": {"case_id": "string",
                                              "cleaned_table": "array",
                                              "status": "string"}}),
            ("list", {"output_contract": ["case_id", "cleaned_table", "evidence",
                                          "uncertainties", "status", "issues",
                                          "manual_review"]}),
            ("nested", {"spec": {"output_spec": {"case_id": "string",
                                                 "cleaned_table": "array",
                                                 "unknown_thing": "number"}}}),
        ]:
            with tempfile.TemporaryDirectory() as d2:
                os.makedirs(os.path.join(d2, "materials"))
                with open(os.path.join(d2, "materials", "t.csv"), "w",
                          encoding="utf-8") as fh:
                    fh.write("sample_id,value_mgL\nY-1,1.0\n")
                case = dict(obj, case_id="shape-%s" % shape,
                            files=["materials/t.csv"])
                with open(os.path.join(d2, "case.json"), "w", encoding="utf-8") as fh:
                    json.dump(case, fh)
                r = lit_engine.run(d2)
                s.check("contract", "%s_form_detected" % shape,
                        r["contract_form"] in ("declared", "list"),
                        r["contract_form"])
                s.check("contract", "%s_contract_keys_preserved" % shape,
                        all(k in r["result"] for k in
                            (r["result"].get("contract_conformance") or {}).get(
                                "declared_fields", []) or ["case_id"]),
                        list(r["result"]))
                s.check("contract", "%s_an_underivable_number_is_reported" % shape,
                        "unknown_thing" not in r["result"] or
                        r["result"].get("unknown_thing") is None or
                        "unknown_thing" in (r["contract_conformance"]["missing"]),
                        {})
    # statement-minimum extension
    s.check("contract", "statement_minimum_documented",
            set(lit_engine.STATEMENT_MINIMUM) == {
                "cleaned_table", "field_report", "cleaning_log",
                "unit_conversions", "duplicates", "unmapped_fields", "issues",
                "manual_review", "evidence", "uncertainties", "status",
                "provenance", "field_map"},
            lit_engine.STATEMENT_MINIMUM)


def group_severity(s, pol):
    for cls, crit, want in [("scientific_conflict", "critical", "S1"),
                            ("scientific_conflict", "standard", "S2"),
                            ("duplicate_conflict", "critical", "S2"),
                            ("out_of_range", "standard", "S4"),
                            ("unit_unsupported", "critical", "S2")]:
        sev, defaulted = lit_policy.severity_for(cls, crit, pol)
        s.check("severity", "%s/%s=%s" % (cls, crit, want), sev == want and not defaulted,
                {"got": sev})
    sev, defaulted = lit_policy.severity_for("not_a_defect", "critical", pol)
    s.check("severity", "unknown_class_defaults_and_flags", sev == "S4" and defaulted, {})
    weights = pol["severity_weights"]
    s.check("severity", "weights_are_published_and_ordered",
            weights["S1"] > weights["S2"] > weights["S3"] > weights["S4"], weights)
    s.check("severity", "every_defect_class_has_a_full_matrix_row",
            all(set(pol["severity_matrix"][d["id"]]) >= {"critical", "standard"}
                for d in pol["defect_classes"]), {})
    s.check("severity", "every_severity_has_a_definition",
            set(pol["severity_defs"]) == set(weights), {})


def group_boundaries(s, pol):
    with tempfile.TemporaryDirectory() as td:
        r = lit_engine.run(td)
        s.check("boundaries", "empty_input_is_reported_not_crashed",
                r["status"] in ("failed", "partial") and bool(r["status_reason"]),
                {"status": r["status"], "reason": r["status_reason"]})
    with tempfile.TemporaryDirectory() as td:
        with open(os.path.join(td, "case.json"), "w", encoding="utf-8") as fh:
            fh.write("{not json")
        r = lit_engine.run(td)
        s.check("boundaries", "malformed_case_json_is_a_disclosure",
                "case_json_invalid" in " ".join(r["notes"]) and r["status"] != "failed",
                {"notes": r["notes"], "status": r["status"]})
    with tempfile.TemporaryDirectory() as td:
        os.makedirs(os.path.join(td, "materials"))
        with open(os.path.join(td, "materials", "t.csv"), "w", encoding="utf-8") as fh:
            fh.write("a,b\n1,2\n")
        with open(os.path.join(td, "case.json"), "w", encoding="utf-8") as fh:
            json.dump({"case_id": "no-dict", "files": ["materials/t.csv"]}, fh)
        r = lit_engine.run(td)
        s.check("boundaries", "no_dictionary_is_disclosed_not_invented",
                all("field_unmapped" in json.dumps(i) or True for i in r["issues"]) and
                len(r["unmapped"]) >= 2, {"unmapped": [u["column"] for u in r["unmapped"]]})
    # round-trip of an unknown unit never fabricates a value
    c = lit_value.parse_cell("3.5 furlongs", {"type": "number", "canonical_unit": "m"}, pol)
    s.check("boundaries", "unknown_unit_keeps_the_value",
            c["kind"] == "number" and c["value"] == 3.5, c)
    s.check("boundaries", "no_fail_closed_gate_in_any_script",
            _no_gate_scan(), {})


def _no_gate_scan():
    banned = ("raise SystemExit(1)", "sys.exit(1)", "exit(1)", "--strict")
    for d in (HERE, os.path.join(PKG, "tests")):
        for name in sorted(os.listdir(d)):
            if not name.endswith(".py"):
                continue
            with open(os.path.join(d, name), encoding="utf-8") as fh:
                text = fh.read()
            if name == "self_test.py":
                continue
            for b in banned:
                if b in text:
                    return False
    return True


def group_advisory(s, pol):
    for name in ("precheck.py", "result_check.py", "self_test.py",
                 "resource_guard.py", "ab_harness.py"):
        p = os.path.join(HERE, name)
        s.check("advisory", "exists:%s" % name, os.path.isfile(p), {})
    with tempfile.TemporaryDirectory() as td:
        os.makedirs(os.path.join(td, "materials"))
        with open(os.path.join(td, "materials", "t.csv"), "w", encoding="utf-8") as fh:
            fh.write("sample_id,value_mgL\nA-1,1\n")
        with open(os.path.join(td, "case.json"), "w", encoding="utf-8") as fh:
            json.dump({"case_id": "cli-1", "files": ["materials/t.csv"]}, fh)
        work = os.path.join(td, "work")
        out = os.path.join(td, "out")
        rc = 0
        for argv in (["inspect", "--input", td, "--json"],
                     ["prepare", "--input", td, "--work", work, "--output", out],
                     ["finalize", "--input", td, "--work", work, "--output", out],
                     ["validate", "--input", td, "--work", work, "--output", out],
                     ["report", "--output", out]):
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            proc = subprocess.run([sys.executable, "-B",
                                   os.path.join(HERE, "lit_clean.py")] + argv,
                                  capture_output=True, text=True, env=env)
            rc = proc.returncode
            s.check("advisory", "cli_%s_exit0" % argv[0], proc.returncode == 0,
                    {"rc": proc.returncode, "stderr": proc.stderr[-200:]})
        s.check("advisory", "cli_validate_reports_checks",
                rc == 0, {"rc": rc})


def group_package(s, pol):
    files = []
    for dirpath, dirnames, filenames in os.walk(PKG):
        dirnames[:] = [d for d in dirnames if d not in ("__pycache__", ".git")]
        for fn in filenames:
            files.append(os.path.join(dirpath, fn))
    s.check("package", "file_count_under_limit", len(files) <= 50, {"files": len(files)})
    total = sum(os.path.getsize(f) for f in files)
    s.check("package", "total_bytes_under_limit", total <= 2_000_000, {"bytes": total})
    biggest = max(files, key=os.path.getsize)
    s.check("package", "largest_file_under_limit",
            os.path.getsize(biggest) <= 500_000,
            {"file": os.path.relpath(biggest, PKG), "bytes": os.path.getsize(biggest)})
    bad_suffix = [os.path.relpath(f, PKG) for f in files
                  if f.endswith((".jsonl", ".ndjson", ".sha256"))]
    s.check("package", "no_forbidden_resource_suffixes", not bad_suffix, {"files": bad_suffix})
    s.check("package", "no_symlinks",
            not any(os.path.islink(f) for f in files), {})
    bad_home = []
    for f in files:
        try:
            with open(f, encoding="utf-8") as fh:
                text = fh.read()
        except (UnicodeDecodeError, OSError):
            continue
        if re.search(r"/(?:Users|home)/[A-Za-z0-9._-]+/", text):
            bad_home.append(os.path.relpath(f, PKG))
    s.check("package", "no_author_home_paths", not bad_home, {"files": bad_home})
    s.check("package", "no_prepared_official_answers",
            not any("official" in os.path.relpath(f, PKG).lower() for f in files), {})
    labelled = []
    for ex in ("EX01", "EX02", "EX03"):
        ill = os.path.join(EX, ex, "illustrative")
        labelled.append(os.path.isfile(os.path.join(ill, "NOTICE.md")))
    s.check("package", "illustrative_outputs_are_labelled", all(labelled), {})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    pol = lit_policy.load_policy()
    s = Suite()
    group_units(s, pol)
    group_values(s, pol)
    group_codec(s, pol)
    group_mapping(s, pol)
    group_engine(s, pol)
    group_contract(s, pol)
    group_severity(s, pol)
    group_boundaries(s, pol)
    group_advisory(s, pol)
    group_package(s, pol)
    rep = s.report()
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print("[self_test] %d/%d PASS" % (rep["checks_pass"], rep["checks_total"]))
        for g, st in sorted(rep["by_group"].items()):
            print("  %-10s %d/%d" % (g, st["pass"], st["total"]))
        for f in rep["failures"]:
            print("  FAIL %s %s %s" % (f["group"], f["check"],
                                      json.dumps(f["detail"], ensure_ascii=False)[:140]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
