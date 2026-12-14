#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Behaviour suite for the auditable research-data cleaning Skill.

Run:  python3 tests/run_tests.py
All tests are standard-library only and never write inside the package.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")
sys.path.insert(0, SCRIPTS)

import sc_codec  # noqa: E402
import sc_valueparse  # noqa: E402
import sc_units  # noqa: E402
import sc_discover  # noqa: E402
import sc_engine  # noqa: E402
import sc_contract  # noqa: E402

CLEAN = os.path.join(SCRIPTS, "clean.py")
EXAMPLE = os.path.join(PKG, "examples", "synthetic-cleaning")


def run_cli(args):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run([sys.executable, CLEAN] + args,
                          capture_output=True, text=True, env=env)
    return proc


def write_case(dirpath, case, task_md=None, extra=None):
    os.makedirs(dirpath, exist_ok=True)
    with open(os.path.join(dirpath, "case.json"), "w", encoding="utf-8") as fh:
        json.dump(case, fh, ensure_ascii=False)
    if task_md is not None:
        with open(os.path.join(dirpath, "task.md"), "w", encoding="utf-8") as fh:
            fh.write(task_md)
    for rel, content in (extra or {}).items():
        p = os.path.join(dirpath, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        mode = "wb" if isinstance(content, bytes) else "w"
        with open(p, mode) as fh:
            fh.write(content)
    return dirpath


# ---------------------------------------------------------------------------
class TestCodec(unittest.TestCase):
    def test_utf8_bom_stripped(self):
        text, notes = sc_codec.decode_bytes(b"\xef\xbb\xbfa,b\n1,2\n", None)
        self.assertEqual(text, "a,b\n1,2\n")
        self.assertEqual(notes[0]["fault"], "byte_order_mark")

    def test_utf16_bom(self):
        raw = "sample,value\n".encode("utf-16")
        text, notes = sc_codec.decode_bytes(raw, None)
        self.assertIn("sample", text)
        self.assertEqual(notes[0]["fault"], "byte_order_mark")

    def test_mojibake_cell_repair(self):
        repaired, ok = sc_codec.repair_mojibake("10.2 \u00c2\u00b5g/mL")
        self.assertTrue(ok)
        self.assertEqual(repaired, "10.2 \u00b5g/mL")
        token, notes = sc_codec.clean_cell("10.2 \u00c2\u00b5g/mL")
        # clean_cell also applies NFKC (micro sign -> Greek mu); the unit resolver
        # treats both spellings identically.
        self.assertIn("g/mL", token)
        self.assertTrue(sc_codec._has_mojibake_marker(token) is False)
        self.assertTrue(any(n["fault"] == "mojibake" for n in notes))

    def test_mojibake_refused_when_not_provable(self):
        text, ok = sc_codec.repair_mojibake("plain text")
        self.assertEqual(text, "plain text")
        self.assertFalse(ok)

    def test_delimiter_sniff(self):
        delim, notes = sc_codec.sniff_delimiter("a;b;c\n1;2;3\n")
        self.assertEqual(delim, ";")

    def test_unbalanced_quotes_fail_closed(self):
        rows, unbalanced = sc_codec.split_records('a,b\n"1,2\n', ",")
        self.assertTrue(unbalanced)

    def test_unicode_space_and_control(self):
        text, notes = sc_codec.normalize_text("a\u00a0b\x07c")
        self.assertEqual(text, "a bc")
        self.assertTrue(notes)


# ---------------------------------------------------------------------------
class TestValueParse(unittest.TestCase):
    def test_plain_number(self):
        out = sc_valueparse.parse_cell("12.5", {"type": "number"})
        self.assertEqual(out["kind"], "number")
        self.assertEqual(out["value"], 12.5)

    def test_true_zero_is_number(self):
        out = sc_valueparse.parse_cell("0", {"type": "number"})
        self.assertEqual(out["kind"], "number")
        self.assertEqual(out["value"], 0.0)

    def test_missing_markers(self):
        for tok in ("", "NA", "n/a", "null", "--"):
            out = sc_valueparse.parse_cell(tok, {"type": "number"})
            self.assertEqual(out["kind"], "missing", tok)

    def test_not_detected(self):
        out = sc_valueparse.parse_cell("ND", {"type": "number"})
        self.assertEqual(out["kind"], "not_detected")

    def test_below_lod(self):
        out = sc_valueparse.parse_cell("<0.01", {"type": "number"})
        self.assertEqual(out["kind"], "below_lod")
        self.assertEqual(out["value"], 0.01)

    def test_over_range(self):
        out = sc_valueparse.parse_cell(">50", {"type": "number"})
        self.assertEqual(out["kind"], "over_range")

    def test_sentinel(self):
        out = sc_valueparse.parse_cell("-999", {"type": "number",
                                                "invalid_sentinels": [-999]})
        self.assertEqual(out["kind"], "invalid_sentinel")

    def test_scientific_notation(self):
        out = sc_valueparse.parse_cell("1.2E2", {"type": "number"})
        self.assertEqual(out["kind"], "number")
        self.assertAlmostEqual(out["value"], 120.0)
        self.assertIsNone(out["unit"])

    def test_scientific_x10(self):
        out = sc_valueparse.parse_cell("1.5×10^3", {"type": "number"})
        self.assertAlmostEqual(out["value"], 1500.0)

    def test_comma_decimal_flagged(self):
        out = sc_valueparse.parse_cell("14,5", {"type": "number"})
        self.assertAlmostEqual(out["value"], 14.5)
        self.assertIn("comma_decimal", out["flags"])

    def test_decimal_ambiguity_flagged(self):
        out = sc_valueparse.parse_cell("1,234", {"type": "number"})
        self.assertIn("decimal_separator_ambiguous", out["flags"])

    def test_unit_attached(self):
        out = sc_valueparse.parse_cell("10.2 mg/L", {"type": "number"})
        self.assertEqual(out["unit"], "mg/L")
        self.assertEqual(out["value"], 10.2)

    def test_bracketed_unit(self):
        out = sc_valueparse.parse_cell("12.5 (mg/L)", {"type": "number"})
        self.assertEqual(out["value"], 12.5)
        self.assertEqual(out["unit"], "mg/L")

    def test_space_thousands(self):
        out = sc_valueparse.parse_cell("1 234.5", {"type": "number"})
        self.assertAlmostEqual(out["value"], 1234.5)
        self.assertIn("space_thousands", out["flags"])

    def test_value_with_uncertainty(self):
        out = sc_valueparse.parse_cell("12.5 \u00b1 0.3", {"type": "number"})
        self.assertEqual(out["value"], 12.5)
        self.assertEqual(out["uncertainty"], 0.3)

    def test_text_column_keeps_nd(self):
        out = sc_valueparse.parse_cell("not detected", {"type": "text"})
        self.assertEqual(out["kind"], "text")
        self.assertEqual(out["value"], "not detected")

    def test_date_iso_and_ambiguous(self):
        ok = sc_valueparse.parse_cell("2023-01-05", {"type": "datetime"})
        self.assertEqual(ok["kind"], "datetime")
        amb = sc_valueparse.parse_cell("06/01/2023", {"type": "datetime"})
        self.assertIn("day_month_order_ambiguous", amb["flags"])

    def test_declared_range_flags(self):
        out = sc_valueparse.parse_cell("15", {"type": "number",
                                              "max_allowed": 10})
        self.assertIn("above_declared_max", out["flags"])


# ---------------------------------------------------------------------------
class TestUnits(unittest.TestCase):
    def test_ug_ml_to_mg_l(self):
        r = sc_units.convert(10.2, "\u00b5g/mL", "mg/L")
        self.assertTrue(r["ok"])
        self.assertAlmostEqual(r["value"], 10.2)
        self.assertEqual(r["factor"], 1.0)

    def test_ug_l_to_mg_l(self):
        r = sc_units.convert(500.0, "µg/L", "mg/L")
        self.assertTrue(r["ok"])
        self.assertAlmostEqual(r["value"], 0.5)

    def test_case_rule_wins(self):
        rules = [{"metric": "x", "from": "foo", "to": "bar", "factor": 2.5}]
        r = sc_units.convert(4.0, "foo", "bar", rules, metric="x")
        self.assertTrue(r["ok"])
        self.assertAlmostEqual(r["value"], 10.0)
        self.assertEqual(r["rule_source"], "case_unit_rule")

    def test_dimension_mismatch_refused(self):
        r = sc_units.convert(1.0, "mg/L", "kg")
        self.assertFalse(r["ok"])
        self.assertIn("dimension_mismatch", r["reason"])

    def test_unknown_unit_refused(self):
        r = sc_units.convert(1.0, "zorp", "mg/L")
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "unknown_unit")

    def test_temperature_affine(self):
        r = sc_units.convert(25.0, "°C", "K")
        self.assertTrue(r["ok"])
        self.assertAlmostEqual(r["value"], 298.15)
        self.assertTrue(r["affine"])


# ---------------------------------------------------------------------------
class TestPolicy(unittest.TestCase):
    def test_negated_impute_not_triggered(self):
        p = sc_engine.resolve_policy(
            [{"text": "Do not impute missing values; mark them."}], {})
        self.assertNotEqual(p["missing_policy"], "imputation_requested")
        self.assertFalse(p["policy_conflicts"])

    def test_impute_requested_recorded_not_performed(self):
        p = sc_engine.resolve_policy(
            [{"text": "Fill missing values with the column mean."}], {})
        self.assertEqual(p["missing_policy"], "imputation_requested")
        self.assertEqual(p["policy_conflicts"][0]["code"],
                         "IMPUTATION_NOT_PERFORMED")
        self.assertEqual(p["policy_conflicts"][0]["applied_alternative"],
                         "mark_only")

    def test_status_gate_classification(self):
        # Pruning invariant: only genuine deliverable gaps downgrade the status.
        for code in ("AMBIGUOUS_DAY_MONTH_ORDER", "UNPARSEABLE_VALUES",
                     "UNIT_RULES_PARTIAL", "DICTIONARY_ABSENT",
                     "REPORT_INCONSISTENT", "BEST_EFFORT_FIELD"):
            self.assertEqual(sc_engine.issue_kind(code), "disclosure", code)
        self.assertEqual(sc_engine.issue_kind("IMPUTATION_NOT_PERFORMED"),
                         "policy_conflict")
        self.assertEqual(sc_engine.issue_kind("NO_TABLES"), "gap")
        self.assertEqual(sc_engine.issue_kind("UNMAPPED_REQUIRED_FIELD"), "gap")

    def test_status_complete_with_disclosures(self):
        issues = [{"code": "AMBIGUOUS_DAY_MONTH_ORDER"},
                  {"code": "UNPARSEABLE_VALUES"},
                  {"code": "IMPUTATION_NOT_PERFORMED"}]
        self.assertEqual(sc_engine.status_from_issues(True, issues, True),
                         "complete")
        self.assertEqual(sc_engine.status_from_issues(True, [], True), "complete")
        self.assertEqual(
            sc_engine.status_from_issues(True, [{"code": "NO_TABLES"}], True),
            "partial")
        self.assertEqual(sc_engine.status_from_issues(False, [], False),
                         "failed")

    def test_cap_directive(self):
        p = sc_engine.resolve_policy(
            [{"text": "Cap values above the QC bound to the bound."}], {})
        self.assertEqual(p["outlier_policy"], "cap")

    def test_cap_word_in_conditional_not_triggered(self):
        p = sc_engine.resolve_policy(
            [{"text": "keep them unless the workorder explicitly says cap or exclude."}],
            {})
        self.assertEqual(p["outlier_policy"], "keep")

    def test_author_decision_recorded(self):
        p = sc_engine.resolve_policy([], {"duplicate_keep": "most_complete"})
        self.assertEqual(p["duplicate_keep"], "most_complete")
        self.assertTrue(any(e["source"] == "author_decision"
                            for e in p["evidence"]))

    def test_structured_workorder_policy(self):
        p = sc_engine.resolve_policy([{"id": "w1", "text": "coerce",
                                       "outlier_policy": "cap"}], {})
        self.assertEqual(p["outlier_policy"], "cap")

    def test_structured_workorder_impute_recorded(self):
        p = sc_engine.resolve_policy([{"id": "w2", "text": "handle missing",
                                       "missing_policy": "impute_mean"}], {})
        self.assertEqual(p["missing_policy"], "imputation_requested")
        self.assertTrue(p["policy_conflicts"])


# ---------------------------------------------------------------------------
class TestContract(unittest.TestCase):
    def _result(self):
        return {"status": "complete", "policy": {"evidence": []},
                "workorder": [], "workorder_pointer": None,
                "dictionary_pointer": None, "unit_rules_pointer": None,
                "qc_rules_pointer": None, "fields": {},
                "tables": {}, "duplicates": [], "unit_conversions": [],
                "qc_flags": [], "cleaning_log": [], "issues": []}

    def test_json_schema_form(self):
        case = {"output_contract": {
            "type": "object", "required": ["case_id", "cleaned_table"],
            "properties": {"case_id": {"type": "string"},
                           "cleaned_table": {"type": "array"}}}}
        contract, form, ptr = sc_discover.discover_contract(case)
        self.assertEqual(form, "json-schema")
        self.assertEqual([c["name"] for c in contract],
                         ["case_id", "cleaned_table"])

    def test_empty_contract_falls_back(self):
        # Pruned: a contract block that parses to no fields must not collapse
        # result.json to {"case_id": ...}; the standard set is used instead.
        for case in ({"output_contract": {}}, {"output_contract": []},
                     {"output_contract": {"properties": {}}}):
            contract, form, ptr = sc_discover.discover_contract(case)
            self.assertTrue(contract, case)
            self.assertEqual([c["name"] for c in contract][:2],
                             ["case_id", "cleaned_table"], case)

    def test_fallback_contract(self):
        contract, form, ptr = sc_discover.discover_contract({})
        self.assertEqual(form, "fallback")
        names = [c["name"] for c in contract]
        self.assertIn("cleaned_table", names)
        self.assertIn("status", names)

    def test_unmapped_text_field_filled_best_effort(self):
        # Pruning invariant: an unroutable *text* field is produced from the run
        # and disclosed, not left null and not used to downgrade the status.
        result = self._result()
        contract = [{"name": "case_id", "type": "string", "required": True},
                    {"name": "executive_view", "type": "string",
                     "required": True}]
        out, mapping = sc_contract.adapt(result, contract, "flat", "cid")
        self.assertIsInstance(out["executive_view"], str)
        self.assertIn("cid", out["executive_view"])
        self.assertEqual(result["status"], "complete")
        self.assertTrue(any(i["code"] == "BEST_EFFORT_FIELD"
                            for i in result["issues"]))

    def test_unmapped_object_field_filled_best_effort(self):
        result = self._result()
        contract = [{"name": "case_id", "type": "string", "required": True},
                    {"name": "mystery", "type": "object", "required": True}]
        out, _ = sc_contract.adapt(result, contract, "flat", "cid")
        self.assertEqual(out["mystery"], {})
        self.assertEqual(result["status"], "complete")

    def test_underivable_typed_field_marks_partial(self):
        # A number/boolean the case never supplies cannot be derived: honest null
        # + partial (the only remaining status gate in adapter territory).
        result = self._result()
        contract = [{"name": "case_id", "type": "string", "required": True},
                    {"name": "mystery_score", "type": "number",
                     "required": True}]
        out, _ = sc_contract.adapt(result, contract, "flat", "cid")
        self.assertIsNone(out["mystery_score"])
        self.assertEqual(result["status"], "partial")
        self.assertTrue(any(i["code"] == "UNMAPPED_REQUIRED_FIELD"
                            for i in result["issues"]))

    def test_string_typed_route_serialised_not_nulled(self):
        # Pruned: a contract that declares a structured payload as a string gets
        # faithful JSON text, not null + partial.
        result = self._result()
        result["tables"] = {"t": {"included": [{"a": 1}], "cleaned": [{"a": 1}],
                                  "report": {}, "duplicates": {},
                                  "table": {"columns": ["a"]}}}
        contract = [{"name": "cleaned_table", "type": "string",
                     "required": True}]
        out, _ = sc_contract.adapt(result, contract, "flat", "cid")
        self.assertIsInstance(out["cleaned_table"], str)
        self.assertIn('"a": 1', out["cleaned_table"])
        self.assertEqual(result["status"], "complete")

    def test_cleaning_log_not_captured_by_cleaned_table(self):
        self.assertEqual(sc_contract._resolve("cleaning_log", {}),
                         "cleaning_log")
        self.assertEqual(sc_contract._resolve("cleaned_table", {}),
                         "cleaned_table")
        self.assertEqual(sc_contract._resolve("cleaned_data", {}),
                         "cleaned_table")

    def test_unit_conversions_route(self):
        result = self._result()
        contract = [{"name": "unit_conversions", "type": "array", "required": True}]
        out, mapping = sc_contract.adapt(result, contract, "flat", "cid")
        self.assertIsInstance(out["unit_conversions"], list)

    def test_object_typed_cleaned_table_wrapped(self):
        result = self._result()
        result["tables"] = {"t": {"included": [{"a": 1}], "cleaned": [{"a": 1}],
                                  "report": {}, "duplicates": {},
                                  "table": {"columns": ["a"]}}}
        contract = [{"name": "cleaned_table", "type": "object", "required": True}]
        out, mapping = sc_contract.adapt(result, contract, "flat", "cid")
        self.assertIsInstance(out["cleaned_table"], dict)
        self.assertIn("rows", out["cleaned_table"])


# ---------------------------------------------------------------------------
class TestEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="clean-e2e-")
        cls.work = os.path.join(cls.tmp, "work")
        cls.out = os.path.join(cls.tmp, "out")
        proc = run_cli(["prepare", "--input", EXAMPLE, "--work", cls.work,
                        "--output", cls.out])
        assert proc.returncode == 0, proc.stderr
        cls.result = json.load(open(os.path.join(cls.out, "result.json"),
                                    encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_exact_case_id(self):
        self.assertEqual(self.result["case_id"], "syn-cleaning-nutrients-001")

    def test_contract_keys_exact(self):
        case = json.load(open(os.path.join(EXAMPLE, "case.json"),
                              encoding="utf-8"))
        self.assertEqual(set(self.result.keys()),
                         set(case["output_contract"].keys()))

    def test_no_extra_top_level_keys(self):
        # Pruning rule 2: informative detail lives inside declared fields or in
        # sidecar artifacts, never as an undeclared top-level key.
        for key in self.result:
            self.assertNotIn(key, ("cleaning", "_contract_mapping", "version",
                                   "discovery_notes", "disclosures",
                                   "status_reason"))

    def test_status_is_complete_with_disclosure(self):
        # The example's only caveat is a recorded date ambiguity; a disclosed
        # ambiguity must not downgrade a complete deliverable.
        self.assertEqual(self.result["status"], "complete")
        codes = [i["code"] for i in self.result["issues"]]
        self.assertIn("AMBIGUOUS_DAY_MONTH_ORDER", codes)
        kinds = {i["code"]: i["kind"] for i in self.result["issues"]}
        self.assertEqual(kinds["AMBIGUOUS_DAY_MONTH_ORDER"], "disclosure")

    def test_status_coherent_across_artifacts(self):
        inv = json.load(open(os.path.join(self.out, "evidence",
                                          "inventory.json"), encoding="utf-8"))
        self.assertEqual(inv["status"], self.result["status"])
        gaps = [i for i in self.result["issues"] if i.get("kind") == "gap"]
        self.assertEqual(self.result["status"] == "partial", bool(gaps))

    def test_cleaning_log_is_the_log(self):
        # The contract key `cleaning_log` must receive the operation log, not the
        # cleaned rows (a base-package routing defect fixed in the prune).
        log = self.result["cleaning_log"]
        self.assertTrue(log)
        self.assertTrue(all(isinstance(e, dict) and "op" in e for e in log))
        self.assertTrue(any(e["op"] == "unit_convert" for e in log))
        self.assertNotEqual(json.dumps(log, sort_keys=True),
                            json.dumps(self.result["cleaned_table"],
                                       sort_keys=True))

    def test_duplicates_removed(self):
        ids = [r["sample_id"] for r in self.result["cleaned_table"]]
        self.assertEqual(ids.count("S-001"), 1)
        self.assertEqual(ids.count("S-003"), 1)
        self.assertEqual(self.result["duplicates"]["total_groups"], 2)

    def test_no_imputation(self):
        for row in self.result["cleaned_table"]:
            flags = row.get("_flags", {})
            for f, fl in flags.items():
                self.assertNotIn("imputed", fl)
        self.assertFalse(any(e.get("op") in ("impute", "fill_missing")
                             for e in self.result["cleaning_log"]))

    def test_censored_kept_distinct(self):
        by_id = {r["sample_id"]: r for r in self.result["cleaned_table"]
                 if r.get("sample_id", "").startswith("S-")}
        self.assertIsNone(by_id["S-002"]["nitrate_mgL"])
        self.assertIn("not_detected", by_id["S-002"]["_flags"]["nitrate_mgL"])
        self.assertIn("below_lod_qualified",
                      by_id["S-002"]["_flags"]["phosphate_mgL"])
        self.assertIsNone(by_id["S-004"]["nitrate_mgL"])
        self.assertIn("dictionary_sentinel",
                      by_id["S-004"]["_flags"]["nitrate_mgL"])

    def test_unit_conversion_provenance(self):
        conv = self.result["unit_conversions"]
        self.assertEqual(len(conv), 2)
        for c in conv:
            self.assertIsNotNone(c["rule_source"])
            self.assertIsNotNone(c["from_value"])

    def test_out_of_range_kept(self):
        by_id = {r["sample_id"]: r for r in self.result["cleaned_table"]}
        self.assertEqual(by_id["S-008"]["turbidity_NTU"], 2000.0)
        self.assertIn("qc_out_of_range:above_max",
                      by_id["S-008"]["_flags"]["turbidity_NTU"])

    def test_report_matches_table(self):
        rep = self.result["field_report"]
        for key, counts in rep.items():
            tname, field = key.split(".", 1)
            rows = [r for r in self.result["cleaned_table"]
                    if r["_table"] == tname]
            present = sum(1 for r in rows if r.get(field) is not None)
            self.assertEqual(counts["n_present"], present, key)
            self.assertEqual(counts["n_rows"], len(rows), key)

    def test_validate_passes(self):
        proc = run_cli(["validate", "--input", EXAMPLE, "--work", self.work,
                        "--output", self.out])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["status"], "pass")

    def test_validate_never_blocks(self):
        # Pruned: the self-check reports, it does not withhold the deliverable.
        empty = os.path.join(self.tmp, "empty-out")
        os.makedirs(empty, exist_ok=True)
        proc = run_cli(["validate", "--input", EXAMPLE, "--work",
                        os.path.join(self.tmp, "nope"), "--output", empty])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertIn(report["status"], ("pass", "attention"))
        self.assertIn("policy", report)

    def test_deterministic(self):
        out2 = os.path.join(self.tmp, "out2")
        run_cli(["finalize", "--input", EXAMPLE, "--work", self.work,
                 "--output", out2])
        a = open(os.path.join(self.out, "result.json"), "rb").read()
        b = open(os.path.join(out2, "result.json"), "rb").read()
        self.assertEqual(a, b)


# ---------------------------------------------------------------------------
class TestEdgeCases(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="clean-edge-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, case, name):
        d = write_case(os.path.join(self.tmp, name), case)
        out = os.path.join(self.tmp, name + "-out")
        work = os.path.join(self.tmp, name + "-work")
        proc = run_cli(["prepare", "--input", d, "--work", work, "--output", out])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))

    def test_empty_dir_fails_closed(self):
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        out = os.path.join(self.tmp, "empty-out")
        proc = run_cli(["prepare", "--input", empty, "--work",
                        os.path.join(self.tmp, "empty-work"), "--output", out])
        self.assertEqual(proc.returncode, 0)
        r = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
        self.assertEqual(r["status"], "failed")
        self.assertTrue(any(i["code"] == "NO_TABLES" for i in r["issues"]))

    def test_malformed_case_json(self):
        d = os.path.join(self.tmp, "malformed")
        os.makedirs(d)
        open(os.path.join(d, "case.json"), "w").write("{not json")
        out = os.path.join(self.tmp, "malformed-out")
        proc = run_cli(["prepare", "--input", d, "--work",
                        os.path.join(self.tmp, "malformed-work"), "--output", out])
        self.assertEqual(proc.returncode, 0)
        r = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
        self.assertIn(r["status"], ("failed", "partial"))

    def test_no_dictionary_refuses_typed_coercion(self):
        r = self._run({"case_id": "n1", "tables": [{"a": "1"}]}, "nodict")
        self.assertTrue(any(i["code"] == "DICTIONARY_ABSENT"
                            for i in r["issues"]))

    def test_imputation_workorder_recorded_without_downgrade(self):
        r = self._run({
            "case_id": "n2",
            "output_contract": {"case_id": "string", "issues": "array",
                                "status": "string",
                                "cleaned_table": "array"},
            "data_dictionary": {"a": {"type": "number"}},
            "cleaning_workorder": ["Fill missing values with the mean."],
            "tables": [{"a": 1}, {"a": None}]}, "impute")
        self.assertTrue(any(i["code"] == "IMPUTATION_NOT_PERFORMED"
                            for i in r["issues"]))
        # No imputation happened and the complete contract still ships.
        self.assertEqual([row.get("a") for row in r["cleaned_table"]], [1.0, None])
        self.assertEqual(r["status"], "complete")

    def test_workorder_key_inference(self):
        r = self._run({
            "case_id": "n3",
            "output_contract": {"case_id": "string", "duplicates": "object",
                                "status": "string"},
            "data_dictionary": {"sid": {"type": "text"}},
            "cleaning_workorder": ["Deduplicate by sid, keep the first occurrence."],
            "tables": [{"sid": "a", "v": 1}, {"sid": "a", "v": 2}]}, "keyinf")
        self.assertEqual(r["duplicates"]["total_groups"], 1)

    def test_outlier_exclude(self):
        r = self._run({
            "case_id": "n4",
            "output_contract": {"case_id": "string", "cleaned_table": "array",
                                "issues": "array", "status": "string"},
            "data_dictionary": {"a": {"type": "number"}},
            "qc_rules": {"a": {"min": 0, "max": 10}},
            "cleaning_workorder": ["Exclude values outside the QC bound."],
            "tables": [{"a": 5}, {"a": 15}]}, "exclude")
        values = [row.get("a") for row in r["cleaned_table"]]
        self.assertEqual(values, [5.0])

    def test_all_null_column(self):
        r = self._run({
            "case_id": "n5",
            "output_contract": {"case_id": "string", "field_report": "object",
                                "status": "string"},
            "data_dictionary": {"a": {"type": "text"}, "b": {"type": "number"}},
            "tables": [{"a": None, "b": None}, {"a": None, "b": None}]}, "nullcol")
        self.assertEqual(r["field_report"]["_tables.a"]["n_missing"], 2)
        self.assertAlmostEqual(r["field_report"]["_tables.b"]["missing_rate"], 1.0)

    def test_large_row_corpus_completes(self):
        rows = [{"id": "r%04d" % i, "v": i} for i in range(5000)]
        r = self._run({"case_id": "n6",
                       "output_contract": {"case_id": "string",
                                           "cleaned_table": "array",
                                           "status": "string"},
                       "data_dictionary": {"id": {"type": "text", "is_key": True},
                                           "v": {"type": "number"}},
                       "tables": rows}, "large")
        self.assertEqual(len(r["cleaned_table"]), 5000)


# ---------------------------------------------------------------------------
class TestDeliverables(unittest.TestCase):
    """The added review artefacts must be real, consistent and non-downgrading."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="clean-deliv-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _emit(self, case, name):
        d = write_case(os.path.join(self.tmp, name), case)
        out = os.path.join(self.tmp, name + "-out")
        proc = run_cli(["prepare", "--input", d, "--work",
                        os.path.join(self.tmp, name + "-work"),
                        "--output", out])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return out, json.load(open(os.path.join(out, "result.json"),
                                   encoding="utf-8"))

    def test_new_sidecars_are_written(self):
        out, _ = self._emit({
            "output_contract": {"case_id": "string", "cleaned_table": "array",
                                "statistical_assumptions": "object",
                                "figure_plan": "object",
                                "database_schema": "object",
                                "code_record": "object",
                                "status": "string"},
            "data_dictionary": {"sid": {"type": "text", "is_key": True},
                                "v": {"type": "number", "unit": "mg/L"}},
            "tables": [{"sid": "a", "v": 1}, {"sid": "b", "v": 2}]}, "side")
        for name in ("statistical_assumptions.json", "figure_plan.json",
                     "database_schema.json", "code_record.json"):
            self.assertTrue(os.path.isfile(os.path.join(out, name)), name)

    def test_declared_fields_get_real_payload_not_empty(self):
        out, r = self._emit({
            "output_contract": {"case_id": "string", "cleaned_table": "array",
                                "statistical_assumptions": "object",
                                "figure_plan": "object",
                                "database_schema": "object",
                                "code_record": "object",
                                "status": "string"},
            "data_dictionary": {"sid": {"type": "text", "is_key": True},
                                "v": {"type": "number", "unit": "mg/L"}},
            "tables": [{"sid": "a", "v": 1}, {"sid": "b", "v": 2}]}, "real")
        self.assertTrue(r["statistical_assumptions"]["tables"])
        self.assertTrue(r["figure_plan"]["tables"])
        self.assertTrue(r["database_schema"]["tables"][0]["ddl"])
        self.assertTrue(r["code_record"]["scripts"])
        # real payloads must not be flagged as best-effort empties
        issues = json.load(open(os.path.join(out, "issues.json"),
                                encoding="utf-8"))
        codes = [i["code"] for i in issues]
        self.assertNotIn("BEST_EFFORT_FIELD", codes)
        self.assertEqual(r["status"], "complete")

    def test_censored_field_does_not_recommend_mean(self):
        _, r = self._emit({
            "output_contract": {"case_id": "string", "cleaned_table": "array",
                                "statistical_assumptions": "object",
                                "status": "string"},
            "data_dictionary": {"sid": {"type": "text", "is_key": True},
                                "v": {"type": "number", "unit": "mg/L"}},
            "tables": [{"sid": "a", "v": 1}, {"sid": "b", "v": 2},
                       {"sid": "c", "v": "<0.5"}, {"sid": "d", "v": 3}]}, "censor")
        rec = r["statistical_assumptions"]["tables"][0]["fields"][1]
        self.assertEqual(rec["field"], "v")
        self.assertGreaterEqual(rec["n_censored"], 1)
        self.assertNotIn("mean", [x for x in rec["supported_statistics"]
                                  if isinstance(x, str)])
        self.assertTrue(any(isinstance(x, dict) and x["statistic"] == "mean"
                            for x in rec["unsupported_statistics"]))
        ops = {a["op"] for a in rec["applied_actions"]}
        self.assertIn("flag_censored", ops)
        self.assertGreaterEqual(rec["n_affected_actions"], 1)

    def test_figure_plan_covers_every_column(self):
        _, r = self._emit({
            "output_contract": {"case_id": "string", "cleaned_table": "array",
                                "figure_plan": "object", "status": "string"},
            "data_dictionary": {"sid": {"type": "text", "is_key": True},
                                "t": {"type": "datetime", "date_format": "%Y-%m-%d"},
                                "v": {"type": "number"}},
            "tables": [{"sid": "a", "t": "2023-01-01", "v": 1},
                       {"sid": "b", "t": "2023-01-02", "v": 2}]}, "fig")
        fields = [rec["field"] for rec in r["figure_plan"]["tables"][0]["fields"]]
        self.assertEqual(fields, ["sid", "t", "v"])

    def test_array_typed_artefact_matches_declared_container(self):
        result = TestContract()._result()
        result["tables"] = {"t": {"included": [{"a": 1}], "cleaned": [{"a": 1}],
                                  "report": {"a": {"n_rows": 1, "n_present": 1}},
                                  "duplicates": {}, "table": {"columns": ["a"]}}}
        contract = [{"name": "case_id", "type": "string", "required": True},
                    {"name": "statistical_assumptions", "type": "array",
                     "required": True}]
        out, _ = sc_contract.adapt(result, contract, "flat", "cid")
        self.assertIsInstance(out["statistical_assumptions"], list)
        self.assertTrue(all(isinstance(x, dict)
                            for x in out["statistical_assumptions"]))

    def test_route_resolution_specific_first(self):
        for name, route in (("statistical_assumptions", "statistical_assumptions"),
                            ("analysis_assumptions", "statistical_assumptions"),
                            ("figures", "figure_plan"),
                            ("charts", "figure_plan"),
                            ("database_fields", "database_schema"),
                            ("sql_query", "database_schema"),
                            ("code_execution", "code_record"),
                            ("scripts", "code_record")):
            self.assertEqual(sc_contract._resolve(name, {}), route, name)

    def test_ddl_is_deterministic(self):
        case = {"output_contract": {"case_id": "string", "status": "string"},
                "data_dictionary": {"sid": {"type": "text", "is_key": True},
                                    "ph": {"type": "number", "min_allowed": 0,
                                           "max_allowed": 14}},
                "tables": [{"sid": "a", "ph": 7}]}
        a, _ = self._emit(case, "ddl-a")
        b, _ = self._emit(case, "ddl-b")
        da = open(os.path.join(a, "database_schema.json"), encoding="utf-8").read()
        db = open(os.path.join(b, "database_schema.json"), encoding="utf-8").read()
        self.assertEqual(da, db)

    def test_designated_text_field_keeps_narrative(self):
        # A contract field named like a figure but typed text gets the figure
        # record serialised as JSON text, never null and never partial.
        result = TestContract()._result()
        result["tables"] = {"t": {"included": [{"a": 1}], "cleaned": [{"a": 1}],
                                  "report": {"a": {"n_rows": 1, "n_present": 1}},
                                  "duplicates": {}, "table": {"columns": ["a"]}}}
        contract = [{"name": "figure_plan", "type": "string", "required": True}]
        out, _ = sc_contract.adapt(result, contract, "flat", "cid")
        self.assertIsInstance(out["figure_plan"], str)
        self.assertIn("recommended_chart", out["figure_plan"])


def main():
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    total = result.testsRun
    failed = len(result.failures) + len(result.errors)
    print("\nchecks: %d passed: %d failed: %d" % (total, total - failed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
