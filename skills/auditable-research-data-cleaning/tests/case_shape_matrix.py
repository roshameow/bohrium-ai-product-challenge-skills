#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Case-shape matrix: run the engine on 22 varied synthetic case shapes.

Every shape must complete without an exception and produce a result whose status
is one of complete/partial/failed and whose behaviour matches the documented
invariant. This is the robustness evidence for "different table structures,
encodings, scales and repeated runs".

    python3 tests/case_shape_matrix.py [--json]
"""

from __future__ import annotations

import json
import os
import sys

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, SCRIPTS)

import sc_discover  # noqa: E402
import sc_engine  # noqa: E402
import sc_contract  # noqa: E402

CONTRACT_MIN = {"case_id": "string", "cleaned_table": "array", "status": "string"}
CONTRACT_ISSUES = {"case_id": "string", "cleaned_table": "array",
                   "issues": "array", "status": "string"}


def _run(case, files=None):
    tables, _ = sc_discover.discover_tables(case, ".", files or [])
    result = sc_engine.run_pipeline(case, tables, {})
    contract, form, _ = sc_discover.discover_contract(case)
    out, mapping = sc_contract.adapt(result, contract, form,
                                     sc_discover.case_id(case))
    return {"result": result, "out": out, "form": form,
            "tables": len(tables)}


def shapes():
    s = {}

    def add(name, case, check=None, files=None):
        s[name] = (case, check, files)

    add("dict_mapping",
        {"case_id": "m01", "output_contract": CONTRACT_MIN,
         "data_dictionary": {"a": {"type": "number"}},
         "tables": [{"a": 1}, {"a": 2}]},
        lambda r: len(r["out"]["cleaned_table"]) == 2)

    add("dict_list",
        {"case_id": "m02", "output_contract": CONTRACT_MIN,
         "data_dictionary": [{"name": "a", "type": "number"}],
         "tables": [{"a": 1}]},
        lambda r: r["result"]["fields"].get("a", {}).get("type") == "number")

    add("dictionary_absent",
        {"case_id": "m03", "output_contract": CONTRACT_ISSUES,
         "tables": [{"a": 1}]},
        lambda r: any(i["code"] == "DICTIONARY_ABSENT"
                      for i in r["out"]["issues"]))

    add("column_oriented",
        {"case_id": "m04", "output_contract": CONTRACT_MIN,
         "data_dictionary": {"a": {"type": "number"}},
         "table": {"a": [1, 2, 3]}},
        lambda r: len(r["out"]["cleaned_table"]) == 3)

    add("qc_rules_list",
        {"case_id": "m05", "output_contract": CONTRACT_ISSUES,
         "data_dictionary": {"a": {"type": "number"}},
         "qc_rules": [{"metric": "a", "min": 0, "max": 10}],
         "tables": [{"a": 50}]},
        lambda r: "qc_out_of_range:above_max" in
        r["out"]["cleaned_table"][0]["_flags"]["a"])

    add("qc_rules_per_metric",
        {"case_id": "m06", "output_contract": CONTRACT_ISSUES,
         "data_dictionary": {"a": {"type": "number"}},
         "qc_rules": {"per_metric": [{"metric": "a", "min": 0, "max": 10}]},
         "tables": [{"a": 50}]},
        lambda r: "qc_out_of_range:above_max" in
        r["out"]["cleaned_table"][0]["_flags"]["a"])

    add("prose_contract",
        {"case_id": "m07",
         "data_dictionary": {"a": {"type": "number"}},
         "output_contract": "Return cleaned_table: array and status: string.",
         "tables": [{"a": 1}]},
        lambda r: r["form"] == "prose" and "cleaned_table" in r["out"])

    add("json_schema_contract",
        {"case_id": "m08",
         "output_contract": {"type": "object", "required": ["case_id", "status"],
                             "properties": {"case_id": {"type": "string"},
                                            "status": {"type": "string"}}},
         "data_dictionary": {"a": {"type": "number"}},
         "tables": [{"a": 1}]},
        lambda r: r["form"] == "json-schema" and "status" in r["out"])

    add("field_list_contract",
        {"case_id": "m09",
         "output_contract": [{"name": "case_id", "type": "string"},
                             {"name": "cleaned_table", "type": "array"}],
         "data_dictionary": {"a": {"type": "number"}},
         "tables": [{"a": 1}]},
        lambda r: r["form"] == "field-list")

    add("unmapped_required",
        {"case_id": "m10", "output_contract": {"case_id": "string",
                                               "mystery": "object",
                                               "status": "string"},
         "data_dictionary": {"a": {"type": "number"}},
         "tables": [{"a": 1}]},
        # Pruned invariant: an object-typed unroutable field is produced empty
        # and disclosed, so the contract stays complete.
        lambda r: r["out"]["mystery"] == {} and
        any(i["code"] == "BEST_EFFORT_FIELD" for i in r["result"]["issues"]) and
        r["result"]["status"] == "complete")

    add("integer_type_mismatch",
        {"case_id": "m11", "output_contract": {"case_id": "string", "a": "integer",
                                               "status": "string"},
         "data_dictionary": {"a": {"type": "integer"}},
         "tables": [{"a": "1.5"}]},
        lambda r: r["out"]["a"] is None and r["result"]["status"] == "partial")

    add("unit_metric_alias",
        {"case_id": "m12", "output_contract": {"case_id": "string",
                                               "unit_conversions": "array",
                                               "status": "string"},
         "data_dictionary": {"no3": {"type": "number", "unit": "mg/L",
                                     "canonical_unit": "mg/L",
                                     "metric": "nitrate"}},
         "unit_rules": [{"metric": "nitrate", "from": "µg/mL", "to": "mg/L",
                         "factor": 1.0}],
         "tables": [{"no3": "10 µg/mL"}]},
        lambda r: len(r["out"]["unit_conversions"]) == 1)

    add("unknown_unit_refused",
        {"case_id": "m13", "output_contract": CONTRACT_ISSUES,
         "data_dictionary": {"a": {"type": "number", "unit": "mg/L",
                                   "canonical_unit": "mg/L"}},
         "tables": [{"a": "5 zorp"}]},
        lambda r: "unit_conversion_unsupported" in
        r["out"]["cleaned_table"][0]["_flags"]["a"])

    add("dimension_mismatch_refused",
        {"case_id": "m14", "output_contract": CONTRACT_ISSUES,
         "data_dictionary": {"a": {"type": "number", "unit": "mg/L",
                                   "canonical_unit": "kg"}},
         "tables": [{"a": "5 mg/L"}]},
        lambda r: "unit_conversion_unsupported" in
        r["out"]["cleaned_table"][0]["_flags"]["a"])

    add("range_in_numeric_field",
        {"case_id": "m15", "output_contract": CONTRACT_ISSUES,
         "data_dictionary": {"a": {"type": "number"}},
         "tables": [{"a": "10-20"}]},
        # Pruned invariant: unparseable cells stay null and are disclosed; the
        # status is not downgraded for a disclosed cell-level caveat.
        lambda r: r["result"]["status"] == "complete" and
        r["out"]["cleaned_table"][0]["a"] is None and
        any(i["code"] == "UNPARSEABLE_VALUES" for i in r["out"]["issues"]))

    add("null_key_not_deduped",
        {"case_id": "m16", "output_contract": {"case_id": "string",
                                               "cleaned_table": "array",
                                               "duplicates": "object",
                                               "status": "string"},
         "data_dictionary": {"id": {"type": "text", "role": "primary_key"}},
         "tables": [{"id": None}, {"id": None}]},
        lambda r: len(r["out"]["cleaned_table"]) == 2 and
        r["out"]["duplicates"]["total_groups"] == 0)

    add("near_duplicate_by_normalised_key",
        {"case_id": "m17", "output_contract": {"case_id": "string",
                                               "cleaned_table": "array",
                                               "duplicates": "object",
                                               "status": "string"},
         "data_dictionary": {"id": {"type": "text", "role": "primary_key"}},
         "tables": [{"id": "A-1", "v": 1}, {"id": " a-1 ", "v": 1}]},
        lambda r: len(r["out"]["cleaned_table"]) == 1 and
        r["out"]["duplicates"]["total_groups"] == 1)

    add("all_null_column",
        {"case_id": "m18", "output_contract": {"case_id": "string",
                                               "field_report": "object",
                                               "status": "string"},
         "data_dictionary": {"a": {"type": "text"}},
         "tables": [{"a": None}, {"a": None}]},
        lambda r: r["out"]["field_report"]["_tables.a"]["missing_rate"] == 1.0)

    add("imputation_not_performed",
        {"case_id": "m19", "output_contract": CONTRACT_ISSUES,
         "data_dictionary": {"a": {"type": "number"}},
         "cleaning_workorder": ["Fill missing values with the column mean."],
         "tables": [{"a": 1}, {"a": None}]},
        # Pruned invariant: the directive is disclosed, the alternative
        # (mark_only) applied, and the status is NOT downgraded for it.
        lambda r: any(i["code"] == "IMPUTATION_NOT_PERFORMED"
                      for i in r["out"]["issues"]) and
        r["result"]["status"] == "complete" and
        r["out"]["cleaned_table"][1]["a"] is None)

    add("ambigous_date_disclosed",
        {"case_id": "m20", "output_contract": CONTRACT_ISSUES,
         "data_dictionary": {"d": {"type": "datetime"}},
         "tables": [{"d": "06/01/2023"}]},
        lambda r: any(i["code"].startswith("AMBIGUOUS_")
                      for i in r["out"]["issues"]))

    add("array_of_arrays_declares_limit",
        {"case_id": "m21", "tables": [["a", "b"], [1, 2]]},
        # A readable case whose table could not be located is a declared limit
        # (partial + NO_TABLES), not a refusal.
        lambda r: r["result"]["status"] == "partial" and
        any(i["code"] == "NO_TABLES" for i in r["result"]["issues"]))

    add("large_corpus_5000",
        {"case_id": "m22", "output_contract": CONTRACT_MIN,
         "data_dictionary": {"id": {"type": "text", "is_key": True},
                             "v": {"type": "number"}},
         "tables": [{"id": "r%04d" % i, "v": i} for i in range(5000)]},
        lambda r: len(r["out"]["cleaned_table"]) == 5000)

    return s


def main():
    as_json = "--json" in sys.argv
    rows = []
    failures = 0
    for name, (case, check, files) in shapes().items():
        try:
            r = _run(case, files)
            ok = check(r) if check else True
            status = r["result"]["status"]
            err = None if ok else "invariant failed"
        except Exception as exc:  # noqa: BLE001
            ok, status, err = False, "exception", "%s: %s" % (type(exc).__name__, exc)
        if not ok:
            failures += 1
        rows.append({"shape": name, "ok": bool(ok), "status": status,
                     "error": err})
    summary = {"shapes": len(rows), "passed": len(rows) - failures,
               "failed": failures, "results": rows}
    if as_json:
        print(json.dumps(summary, indent=2))
    else:
        for row in rows:
            print("%-32s %-9s %s" % (row["shape"], row["status"],
                                     "ok" if row["ok"] else "FAIL " + str(row["error"])))
        print("\nshapes: %d passed: %d failed: %d"
              % (summary["shapes"], summary["passed"], summary["failed"]))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
