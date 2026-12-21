#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic, bounded behaviour tests for the trend-analysis engine.

    python3 tests/run_tests.py          # full suite
    python3 tests/run_tests.py -v       # per-check output

The suite never touches the network, never writes inside the package and always
works in a throwaway temporary directory. It exits 0 only when every check
passes. Every fixture is explicitly synthetic; passing proves the mechanics,
not real-world trend quality.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")
EXAMPLES = os.path.join(PKG, "examples", "synthetic-frontier")
TREND = os.path.join(SCRIPTS, "trend.py")

sys.path.insert(0, SCRIPTS)
import trend  # noqa: E402
import case_shape_matrix  # noqa: E402

CHECKS = []
VERBOSE = "-v" in sys.argv or "--verbose" in sys.argv


def check(check_id, description, condition, detail=None):
    ok = bool(condition)
    CHECKS.append({"id": check_id, "description": description, "ok": ok,
                   "detail": detail})
    if VERBOSE or not ok:
        print("%s %-6s %s" % ("PASS" if ok else "FAIL", check_id, description))
        if not ok and detail is not None:
            print("        %s" % (detail,))
    return ok


def run_cli(args, timeout=120):
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run([sys.executable, "-B", TREND] + list(args),
                          capture_output=True, text=True, env=env, timeout=timeout)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def write_json(path, obj):
    write(path, json.dumps(obj, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------------------
# Unit-level checks
# ---------------------------------------------------------------------------

def test_inflection():
    counts = {2015: 1, 2016: 2, 2017: 2, 2018: 2, 2019: 8, 2020: 9, 2021: 9,
              2022: 10, 2023: 9, 2024: 10}
    inf, fluct = trend.detect_inflections(counts, trend.DEFAULT_POLICY)
    check("inflection-up", "sustained rise produces an up inflection at 2019",
          any(i["at_year"] == 2019 and i["direction"] == "up" for i in inf),
          inf)
    spike = {2015: 2, 2016: 2, 2017: 2, 2018: 2, 2019: 20, 2020: 2, 2021: 2,
             2022: 2, 2023: 2, 2024: 2}
    inf2, fluct2 = trend.detect_inflections(spike, trend.DEFAULT_POLICY)
    check("spike-not-inflection",
          "a single-year spike yields no inflection at all and is a fluctuation",
          not inf2 and any(f["at_year"] == 2019 for f in fluct2),
          (inf2, fluct2))
    flat = {2015: 2, 2016: 2, 2017: 2, 2018: 2, 2019: 2, 2020: 2}
    inf3, _ = trend.detect_inflections(flat, trend.DEFAULT_POLICY)
    check("flat-no-inflection", "a flat series reports no inflection", not inf3)


def test_inflection_consolidation():
    counts = {2014: 1, 2015: 2, 2016: 2, 2017: 2, 2018: 2, 2019: 8, 2020: 9,
              2021: 9, 2022: 10, 2023: 9, 2024: 10}
    inf, _ = trend.detect_inflections(counts, trend.DEFAULT_POLICY)
    ups = [i for i in inf if i["direction"] == "up"]
    check("inflection-consolidated",
          "a multi-year ramp is reported as one changepoint with a span",
          len(ups) == 1 and ups[0]["at_year"] == 2019 and ups[0]["span"][1] >= 2020,
          ups)


def test_year_basis_sensitivity():
    records = []
    for i in range(12):
        printed = 2016 + (i // 3)
        records.append({"record_id": "R%02d" % i, "title": "t", "year": printed,
                        "online_year": printed - 2, "topics": ["x"]})
    policy = trend.DEFAULT_POLICY
    counts_p, _, _ = trend.annual_counts(records, "printed")
    counts_o, _, _ = trend.annual_counts(records, "online")
    sens = trend.year_basis_sensitivity(records, "printed", ["printed", "online"], policy)
    check("basis-sensitivity-recorded",
          "year-basis sensitivity is computed for every declared basis",
          len(sens["by_basis"]) == 2 and "basis_changes_conclusion" in sens,
          sens)
    check("basis-sensitivity-values",
          "each basis yields its own annual distribution",
          counts_p != counts_o)


def test_missing_years_and_undated():
    records = [{"record_id": "R1", "year": 2020, "topics": ["a"]},
               {"record_id": "R2", "topics": ["a"]},
               {"record_id": "R3", "year": "not-a-year", "topics": ["a"]}]
    counts, undated, _ = trend.annual_counts(records, "printed")
    check("undated-retained",
          "records without a usable year are retained and reported as undated",
          counts == {2020: 1} and set(undated) == {"R2", "R3"}, (counts, undated))


def test_evidence_resolution():
    with tempfile.TemporaryDirectory() as td:
        write(os.path.join(td, "materials", "paper.md"),
              "# Title\n\nWe measured a yield of 68 percent in 2021.\n")
        case = {"case_id": "c1", "note": "the corrected value is 68 percent"}
        good = {"path": "materials/paper.md", "locator": "p1",
                "excerpt": "yield of 68 percent"}
        bad = {"path": "materials/paper.md", "locator": "p1",
               "excerpt": "yield of 99 percent"}
        binary = {"path": "materials/figure.bin", "locator": "p2",
                  "excerpt": "not machine readable"}
        escaped = {"path": "../outside.md", "locator": "p1", "excerpt": "x"}
        pointer = {"pointer": "/note", "excerpt": "corrected value is 68 percent"}
        check("evidence-exact", "an exact text excerpt verifies",
              trend.resolve_evidence(td, case, good)["verified"])
        check("evidence-fabricated", "a fabricated excerpt fails resolution",
              not trend.resolve_evidence(td, case, bad)["verified"])
        with open(os.path.join(td, "materials", "figure.bin"), "wb") as handle:
            handle.write(b"PDF-\xff\x00binary")
        verdict = trend.resolve_evidence(td, case, binary)
        check("evidence-binary-locator-only",
              "non-text material keeps a locator-only honest verdict",
              verdict["verified"] and verdict["level"] == "locator_only", verdict)
        check("evidence-path-escape", "a path escaping the input is rejected",
              not trend.resolve_evidence(td, case, escaped)["verified"])
        check("evidence-pointer", "a JSON-pointer evidence entry verifies",
              trend.resolve_evidence(td, case, pointer)["verified"])


def test_gap_gating():
    records = [
        {"record_id": "R1", "year": 2016, "topics": ["a"]},
        {"record_id": "R2", "year": 2019, "topics": ["a"]},
        {"record_id": "R3", "year": 2021, "topics": ["a"]},
    ]
    phases = [{"phase_id": "P1", "start": 2015, "end": 2018, "record_ids": ["R1"]},
              {"phase_id": "P2", "start": 2019, "end": 2024, "record_ids": ["R2", "R3"]}]
    good = {"gap_id": "G1", "type": "repeatedly_raised_unresolved",
            "statement": "open", "raised_by": ["R1", "R2", "R3"],
            "resolved_by": [], "checked_scope": {"corpus": "supplied"},
            "inclusion_criteria": ["topic a"], "exclusion_criteria": ["no topic a"],
            "absence_statement": "bounded", "evidence": [{"path": "x", "excerpt": "y"}]}
    result = trend.assemble_gaps([good], [], records, phases, "printed")
    check("gap-accepted", "a scope-bounded, time-spanning gap is accepted",
          [g["gap_id"] for g in result["gaps"]] == ["G1"], result)
    thin = dict(good, gap_id="G2", raised_by=["R1"])
    result2 = trend.assemble_gaps([thin], [], records, phases, "printed")
    check("gap-thin-rejected", "a gap raised by too few records is rejected",
          not result2["gaps"] and result2["rejected_or_incomplete"])
    resolved = dict(good, gap_id="G3", resolved_by=["R2"])
    result3 = trend.assemble_gaps([resolved], [], records, phases, "printed")
    check("gap-resolved-rejected", "a gap with a resolving record is rejected",
          not result3["gaps"])
    noscope = dict(good, gap_id="G4")
    noscope.pop("checked_scope")
    result4 = trend.assemble_gaps([noscope], [], records, phases, "printed")
    check("gap-scope-required", "a gap without checked_scope is rejected",
          not result4["gaps"])
    check("gap-not-global", "an accepted gap declares non-global absence",
          all(g["not_global_absence"] for g in result["gaps"]))
    noev = dict(good, gap_id="G5", evidence=[])
    result5 = trend.assemble_gaps([noev], [], records, phases, "printed")
    check("gap-evidence-required", "a gap with no evidence is rejected",
          not result5["gaps"] and result5["rejected_or_incomplete"])


def test_contract_adaptation():
    substantive = {
        "case_id": "c1",
        "status": {"state": "complete", "reasons": []},
        "scope": {"statement": "bounded"},
        "time_trend": {"annual_counts": [{"year": 2020, "count": 1}]},
        "topic_evolution": {"topics": [], "phases": [], "events": []},
        "representative_works": {"by_phase": []},
        "research_gaps": {"gaps": []},
        "evidence_matrix": [{"owner": "R1"}],
        "sources": [],
        "uncertainty": {"unknowns": []},
    }
    contract = {"fields": {"case_id": "string", "status": "string",
                           "time_trend": "object", "research_gaps": "object",
                           "evidence": "array", "summary": "string"},
                "required": ["case_id", "status", "time_trend", "research_gaps"],
                "additionalProperties": False}
    result, mapping = trend.build_result(substantive, contract, "/output_contract")
    check("contract-exact-keys",
          "additionalProperties=false keeps only declared keys (plus case_id)",
          set(result) <= {"case_id", "status", "time_trend", "research_gaps",
                          "evidence", "summary"}, sorted(result))
    check("contract-status-string", "a string status maps to the state string",
          result["status"] == "complete", result.get("status"))
    check("contract-array-coercion", "evidence maps to an array",
          isinstance(result["evidence"], list))
    check("contract-summary-synth", "an unmapped summary field is synthesized",
          isinstance(result.get("summary"), str) and result["summary"])

    nested = {"fields": {"case_id": "string",
                         "time_trend": {"type": "object",
                                        "properties": {"year_basis": {"type": "string"},
                                                       "annual_counts": {"type": "array"}},
                                        "required": ["year_basis", "annual_counts"]}},
              "required": ["case_id", "time_trend"]}
    substantive2 = dict(substantive)
    substantive2["time_trend"] = {"year_basis": "printed",
                                  "annual_counts": [{"year": 2020, "count": 1}]}
    result3, mapping3 = trend.build_result(substantive2, nested, "/output_contract")
    check("contract-nested-object",
          "a nested contract object is mapped by subfield name",
          result3["time_trend"].get("year_basis") == "printed"
          and isinstance(result3["time_trend"].get("annual_counts"), list),
          result3.get("time_trend"))

    bad_contract = {"fields": {"case_id": "string", "phase_table": "object",
                               "time_trend": "object"},
                    "required": ["case_id", "phase_table", "time_trend"]}
    result2, mapping2 = trend.build_result(substantive, bad_contract, "/output_contract")
    check("contract-required-unmapped",
          "an unmappable required field is reported, not invented",
          any(x.endswith("phase_table") for x in (mapping2.get("_unmapped_required") or [])),
          mapping2)

    # A required field nested inside a contract object must also force partial.
    nested_missing = {"fields": {"case_id": "string", "status": "string",
                                 "time_trend": {"type": "object",
                                                "properties": {"year_basis": {"type": "string"},
                                                               "missing_metric": {"type": "string"}},
                                                "required": ["year_basis", "missing_metric"]}},
                      "required": ["case_id", "time_trend"]}
    sub3 = dict(substantive)
    sub3["time_trend"] = {"year_basis": "printed"}
    result4, mapping4 = trend.build_result(sub3, nested_missing, "/output_contract")
    check("contract-nested-required",
          "a missing nested required field forces partial, not complete",
          sub3["status"]["state"] == "partial" and result4["status"] != "complete",
          (result4.get("status"), mapping4.get("_unmapped_required")))


def test_topic_relation_evidence_gate():
    with tempfile.TemporaryDirectory() as td:
        write(os.path.join(td, "materials", "src.md"),
              "# Card\n\nStack pressure and interface stability are coupled.\n")
        case = {"case_id": "c1"}
        record = {"record_id": "R1", "year": 2019, "topics": ["a", "b"],
                  "title": "t",
                  "evidence": [{"path": "materials/src.md", "locator": "p1",
                                "excerpt": "Stack pressure and interface stability are coupled."}]}
        good_rel = {"type": "merge", "topics": ["a", "b"], "at_year": 2019,
                    "statement": "merged",
                    "evidence": [{"path": "materials/src.md", "locator": "p1",
                                  "excerpt": "Stack pressure and interface stability are coupled."}]}
        bad_rel = {"type": "merge", "topics": ["a", "b"], "at_year": 2019,
                   "statement": "merged", "evidence": []}
        analysis = {"case_id": "c1", "research_question": "q", "year_basis": "printed",
                    "records": [record], "topic_relations": [good_rel, bad_rel]}
        materials = trend.inventory_input(td)
        substantive, failures = trend.build_substantive(analysis, td, case, None, materials)
        accepted = [e for e in substantive["topic_evolution"]["events"] if e["type"] == "merge"]
        check("merge-evidence-gate",
              "an unevidenced authored merge is rejected; an evidenced one survives",
              len(accepted) == 1 and substantive["topic_evolution"]
              ["rejected_or_incomplete_relations"], substantive["topic_evolution"]["events"])
        check("merge-failures-empty", "all cited evidence resolves", not failures, failures)


def test_basis_strict_and_binary_honesty():
    # A declared basis must not silently fall back to another basis.
    records = [{"record_id": "R1", "online_year": 2020, "topics": ["a"]},
               {"record_id": "R2", "year": 2020, "topics": ["a"]}]
    counts, undated, _ = trend.annual_counts(records, "printed")
    check("basis-strict",
          "a record with only an online year is undated under the printed basis",
          counts == {2020: 1} and undated == ["R1"], (counts, undated))
    with tempfile.TemporaryDirectory() as td:
        os.makedirs(os.path.join(td, "materials"))
        with open(os.path.join(td, "materials", "figure.bin"), "wb") as handle:
            handle.write(b"%PDF-1.4\xff\x00binary")
        case = {"case_id": "b1"}
        binary = {"path": "materials/figure.bin", "locator": "p1", "excerpt": "x"}
        record = {"record_id": "R1", "year": 2020, "topics": ["a"], "title": "t",
                  "evidence": [binary]}
        analysis = {"case_id": "b1", "research_question": "q", "year_basis": "printed",
                    "records": [record],
                    "topic_relations": [{"type": "merge", "topics": ["a", "b"],
                                         "evidence": [binary]}],
                    "gap_claims": [{"gap_id": "G1", "type": "unresolved_conflict",
                                    "statement": "s", "raised_by": ["R1"],
                                    "resolved_by": [], "checked_scope": {"c": "x"},
                                    "inclusion_criteria": [], "exclusion_criteria": [],
                                    "absence_statement": "a", "evidence": [binary]}]}
        materials = trend.inventory_input(td)
        substantive, failures = trend.build_substantive(analysis, td, case, None, materials)
        check("binary-locator-only-counted",
              "locator-only evidence is counted and disclosed",
              substantive["uncertainty"]["locator_only_count"] >= 1,
              substantive["uncertainty"])
        check("binary-cannot-support-claim",
              "binary-only evidence cannot support a merge or gap claim",
              not substantive["topic_evolution"]["events"]
              or all(e["type"] not in ("merge", "split")
                     for e in substantive["topic_evolution"]["events"])
              and not substantive["research_gaps"]["gaps"],
              (substantive["topic_evolution"]["events"],
               substantive["research_gaps"]["gaps"]))


def test_representative_coverage():
    records = []
    for i, (year, topics) in enumerate([(2015, ["a"]), (2016, ["a", "b"]),
                                        (2017, ["b"]), (2020, ["c"]),
                                        (2021, ["c"])]):
        records.append({"record_id": "R%d" % i, "year": year, "topics": topics,
                        "title": "t"})
    phases = [{"phase_id": "P1", "label": "A", "start": 2014, "end": 2018},
              {"phase_id": "P2", "label": "B", "start": 2019, "end": 2024}]
    reps = trend.select_representatives(records, "printed", phases, trend.DEFAULT_POLICY)
    check("reps-every-phase", "every phase receives representatives",
          all(b["representatives"] for b in reps["by_phase"]))
    check("reps-coverage", "representative coverage lists observed topics",
          set(reps["coverage"]["topics_covered_by_representatives"]) == {"a", "b", "c"},
          reps["coverage"])


def test_contract_forms_and_case_id():
    ok_forms = {
        trend.contract_form({"case_id": "string", "status": "string"}): "flat_mapping",
        trend.contract_form({"fields": {"case_id": "string"}}): "fields_dict",
        trend.contract_form({"type": "object", "properties": {"a": {}}}): "json_schema",
        trend.contract_form({"type": "array", "items": {"properties": {"a": {}}}}): "array_schema",
        trend.contract_form({"fields": ["a", "b"]}): "field_list",
        trend.contract_form(["a long prose requirement " * 4]): "checklist_prose",
        trend.contract_form(["case_id", "status"]): "checklist_fields",
        trend.contract_form(None): "absent",
    }
    check("contract-forms-classified",
          "every supported contract form is classified",
          all(k == v for k, v in ok_forms.items()), ok_forms)
    array_fields = trend.contract_fields({"type": "array", "items": {
        "properties": {"case_id": {}, "status": {}}}})
    check("contract-array-fields",
          "an array-schema contract exposes its item properties",
          set(array_fields) == {"case_id", "status"}, array_fields)
    list_fields = trend.contract_fields([{"field": "case_id"}, {"name": "status"}])
    check("contract-checklist-fields",
          "a checklist of field entries exposes names",
          set(list_fields) == {"case_id", "status"}, list_fields)
    nested_id, pointer = trend.find_case_id({"meta": {"case_id": "X9"}})
    check("case-id-search-nested",
          "a nested case_id is found with its pointer",
          nested_id == "X9" and pointer == "/meta/case_id", (nested_id, pointer))
    deep_id, _ = trend.find_case_id({"records": [{"id": "R1"}, {"id": "R2"}],
                                     "sample_id": "S7"})
    check("case-id-skips-record-ids",
          "record ids inside a corpus are not mistaken for the case id",
          deep_id == "S7", deep_id)


def test_date_ambiguity_and_merge_candidates():
    kinds = {}
    for raw in ("2019/2020", "Spring 2020", "circa 2021", "03/04/2020"):
        found = trend.detect_ambiguous_year_fields({"year": raw})
        kinds[raw] = found[0]["kind"] if found else None
    check("ambiguous-date-kinds",
          "multiple years, fuzzy periods and day/month order are all detected",
          set(kinds.values()) == {"multiple_years_in_field", "fuzzy_period",
                                 "day_month_order_ambiguous"}, kinds)
    timeline = [{"topic": "solid electrolyte", "total": 3},
                {"topic": "solid-electrolyte", "total": 2},
                {"topic": "SE", "total": 1},
                {"topic": "dendrite growth", "total": 2}]
    candidates = trend.detect_merge_candidates(timeline, [])
    reasons = {tuple(sorted(c["topics"])): c["reason"] for c in candidates}
    check("merge-candidates",
          "substring/token-overlap/abbreviation synonyms are surfaced, not merged",
          any(r == "token_overlap" for r in reasons.values())
          and any(r == "possible_abbreviation" for r in reasons.values()),
          reasons)


def test_trend_support_and_refusals():
    policy = trend.DEFAULT_POLICY
    check("trend-support-one-year",
          "a single year cannot support a trend",
          trend.trend_support({2020: 9}, policy)[0] is False)
    check("trend-support-two-years",
          "two adjacent years cannot support a trend",
          trend.trend_support({2020: 3, 2021: 4}, policy)[0] is False)
    check("trend-support-three-years",
          "three years with enough records can support a trend",
          trend.trend_support({2019: 3, 2020: 4, 2021: 5}, policy)[0] is True)
    substantive = {
        "case_id": "c1", "status": {"state": "complete", "reasons": []},
        "scope": {"statement": "bounded"},
        "time_trend": {"annual_counts": [], "inflections": []},
        "topic_evolution": {"topics": [], "phases": [], "events": []},
        "representative_works": {"by_phase": []},
        "research_gaps": {"gaps": []},
        "evidence_matrix": [], "sources": [], "uncertainty": {},
        "refusals": [{"code": "NO_DEFENSIBLE_GAP", "scope": "x", "reason": "y"}],
    }
    result, _ = trend.build_result(substantive, None, None)
    check("default-shape-has-refusals",
          "the default shape exposes machine-readable refusals",
          result.get("refusals") and result["refusals"][0]["code"] == "NO_DEFENSIBLE_GAP",
          result.get("refusals"))


def test_duplicate_detection():
    records = [{"record_id": "R1", "title": "Same", "year": 2020,
                "source_path": "materials/corpus.jsonl"},
               {"record_id": "R2", "title": "same", "year": 2020,
                "source_path": "materials/corpus.jsonl"},
               {"record_id": "R3", "title": "Other", "year": 2021,
                "source_path": "materials/corpus.jsonl"}]
    groups = trend.detect_duplicate_records(records)
    check("duplicate-detection",
          "same title/year is grouped and reported without dropping records",
          groups and sorted(groups[0]["record_ids"]) == ["R1", "R2"], groups)
    check("duplicate-not-by-source-path",
          "distinct records sharing one corpus file are not called duplicates",
          all(sorted(g["record_ids"]) != ["R1", "R2", "R3"] for g in groups),
          groups)
    check("citations-negative-ignored",
          "a negative or non-numeric citation count is never used",
          trend.get_citations({"citations": -3}) is None
          and trend.get_citations({"citations": "x"}) is None
          and trend.get_citations({"citations": 4}) == 4)


def _statement_fixture():
    """Build a representative synthetic case that requires a statement field."""
    td = tempfile.TemporaryDirectory()
    inp = os.path.join(td.name, "input")
    work = os.path.join(td.name, "work")
    out = os.path.join(td.name, "output")
    os.makedirs(os.path.join(inp, "materials"))
    write(os.path.join(inp, "materials", "src-01.md"),
          "# Baseline\n\nYear: 2018\n\nWe measured interfacial resistance growth in a solid electrolyte cell.\n")
    write(os.path.join(inp, "materials", "src-02.md"),
          "# Stack pressure\n\nYear: 2019\n\nStack pressure and interface stability are coupled through contact loss.\n")
    write(os.path.join(inp, "materials", "src-03.md"),
          "# Review\n\nYear: 2022\n\nThis review states that no supplied study has linked interphase composition to dendrite growth.\n")
    contract = {
        "fields": {
            "case_id": "string",
            "status": "string",
            "statement": "string",
            "statements": "array",
            "time_trend": "object",
            "topic_evolution": "object",
            "representative_works": "object",
            "research_gaps": "object",
            "evidence": "array",
            "uncertainty": "object",
        },
        "required": ["case_id", "status", "statement", "time_trend",
                     "topic_evolution", "representative_works", "research_gaps",
                     "evidence", "uncertainty"],
        "additionalProperties": False,
    }
    case = {"case_id": "synthetic-statement-unit-001", "_synthetic": True,
            "research_question": "How has interface stability work evolved and what remains unresolved?",
            "output_contract": contract}
    write_json(os.path.join(inp, "case.json"), case)
    analysis = {
        "case_id": "synthetic-statement-unit-001",
        "research_question": case["research_question"],
        "year_basis": "printed",
        "records": [
            {"record_id": "R01", "source_path": "materials/src-01.md",
             "title": "Baseline", "year": 2018, "source_type": "journal_article",
             "access": "full_text", "topics": ["interface stability", "solid electrolyte"],
             "evidence": [{"path": "materials/src-01.md", "locator": "body",
                           "excerpt": "We measured interfacial resistance growth in a solid electrolyte cell."}]},
            {"record_id": "R02", "source_path": "materials/src-02.md",
             "title": "Stack pressure", "year": 2019, "source_type": "journal_article",
             "access": "full_text", "topics": ["stack pressure", "interface stability"],
             "evidence": [{"path": "materials/src-02.md", "locator": "body",
                           "excerpt": "Stack pressure and interface stability are coupled through contact loss."}]},
            {"record_id": "R03", "source_path": "materials/src-03.md",
             "title": "Review", "year": 2022, "source_type": "review",
             "access": "full_text", "topics": ["interface stability", "dendrite growth"],
             "evidence": [{"path": "materials/src-03.md", "locator": "body",
                           "excerpt": "This review states that no supplied study has linked interphase composition to dendrite growth."}]},
        ],
        "topic_relations": [{
            "event_id": "EV-merge-stack", "type": "merge",
            "topics": ["stack pressure", "interface stability"], "at_year": 2019,
            "statement": "Stack pressure and interface stability become co-reported in 2019.",
            "evidence": [{"path": "materials/src-02.md", "locator": "body",
                          "excerpt": "Stack pressure and interface stability are coupled through contact loss."}],
        }],
        "gap_claims": [{
            "gap_id": "GAP1", "type": "repeatedly_raised_unresolved",
            "statement": "An interphase-composition to dendrite-growth link is not established in the supplied corpus.",
            "raised_by": ["R01", "R02", "R03"], "resolved_by": [],
            "checked_scope": {"corpus": "all 3 supplied sources", "years": "2018-2022"},
            "inclusion_criteria": ["source discusses interface or dendrite evidence"],
            "exclusion_criteria": ["source reports no interface or dendrite content"],
            "absence_statement": "No supplied source reports a measured link; this is a retrieval-scope gap, not global absence.",
            "evidence": [{"path": "materials/src-03.md", "locator": "body",
                          "excerpt": "This review states that no supplied study has linked interphase composition to dendrite growth."}],
            "epistemic_class": "bounded_inference", "confidence": "moderate",
        }],
    }
    write_json(os.path.join(work + ".analysis", "analysis.json"), analysis)
    return td, inp, work, out, case, analysis, os.path.join(work + ".analysis", "analysis.json")


def test_statement_deliverable():
    td, inp, work, out, case, analysis, analysis_path = _statement_fixture()
    try:
        materials = trend.inventory_input(inp)
        contract, ptr = trend.find_contract(case)
        substantive, failures = trend.build_substantive(analysis, inp, case, contract, materials)
        result, mapping = trend.build_result(substantive, contract, ptr)
        check("statement-required-mapped",
              "a required statement field is mapped to a non-empty synthesis statement",
              isinstance(result.get("statement"), str) and result["statement"].strip()
              and result["status"] == "complete" and not mapping.get("_unmapped_required"),
              (result.get("statement"), result.get("status"), mapping.get("_unmapped_required")))
        statement = result.get("statement") or ""
        check("statement-covers-four-products",
              "the synthesis statement covers trend, evolution, representatives, gaps and scope",
              "Time trend (printed basis)" in statement
              and "Topic evolution covers" in statement
              and "Representative works:" in statement
              and "Research gaps (1 accepted)" in statement
              and "retrieval-scope gap" in statement
              and "global absence" in statement, statement)
        check("statement-bounded",
              "the synthesis statement is deterministically length-bounded",
              len(statement) <= 1800 and not failures, (len(statement), failures))
        statements = result.get("statements") or []
        gap_rows = [row for row in statements if row.get("statement_id") == "GAP1"]
        check("statement-evidence-backlink",
              "key gap statement carries its exact evidence entry and raised-by record ids",
              len(gap_rows) == 1
              and gap_rows[0]["evidence_records"] == ["R01", "R02", "R03"]
              and gap_rows[0]["evidence"][0]["path"] == "materials/src-03.md"
              and "linked interphase composition" in gap_rows[0]["evidence"][0]["excerpt"],
              gap_rows)
        check("statements-include-relation-and-reps",
              "statements include the evidenced relation and per-phase representative selection",
              any(r.get("statement_id") == "EV-merge-stack" and r.get("evidence")
                  for r in statements)
              and any(r.get("kind") == "representative_works"
                      and r.get("evidence_records") for r in statements)
              and all(r.get("statement_id") for r in statements), statements)
        check("statement-default-shape",
              "the default contract-less shape exposes synthesis_statement and statements",
              "synthesis_statement" in trend.build_result(substantive, None, None)[0]
              and "statements" in trend.build_result(substantive, None, None)[0])
        # Synonym coverage without adding a gate elsewhere.
        synonyms = ["statement", "synthesis", "research_statement",
                    "review_statement", "conclusion_statement", "narrative"]
        syn_contract = {"fields": {"case_id": "string", "status": "string",
                                   **{name: "string" for name in synonyms}},
                        "required": ["case_id", "status"] + synonyms}
        syn_result, syn_map = trend.build_result(substantive, syn_contract, "/output_contract")
        check("statement-synonyms",
              "statement/synthesis/review/narrative contract names all map to the statement",
              all(isinstance(syn_result.get(n), str) and syn_result[n].strip()
                  for n in synonyms)
              and not syn_map.get("_unmapped_required"), syn_map)
        # No new gate: an unevidenced gap still makes the run partial and remains visible.
        bad = json.loads(json.dumps(analysis))
        bad["gap_claims"][0]["evidence"] = []
        sub_bad, _ = trend.build_substantive(bad, inp, case, contract, materials)
        res_bad, _ = trend.build_result(sub_bad, contract, ptr)
        check("statement-does-not-hide-partial",
              "an unresolved authored claim still yields partial with refusals, not hidden by the statement",
              res_bad["status"] == "partial"
              and any(r["code"] == "REJECTED_GAP_CLAIMS" for r in sub_bad["refusals"])
              and isinstance(res_bad.get("statement"), str)
              and "Refusals recorded" in res_bad["statement"],
              (res_bad.get("status"), sub_bad.get("refusals")))
        # CLI repeat is byte-identical for result.json and the statement is in REPORT.md.
        env = {"PYTHONDONTWRITEBYTECODE": "1"}
        proc = subprocess.run([sys.executable, "-B", TREND, "finalize",
                               "--input", inp, "--work", work, "--output", out,
                               "--analysis", analysis_path],
                              capture_output=True, text=True, env={**os.environ, **env})
        first = open(os.path.join(out, "result.json"), "rb").read()
        proc2 = subprocess.run([sys.executable, "-B", TREND, "finalize",
                                "--input", inp, "--work", work, "--output", out,
                                "--analysis", analysis_path],
                               capture_output=True, text=True, env={**os.environ, **env})
        second = open(os.path.join(out, "result.json"), "rb").read()
        report = open(os.path.join(out, "REPORT.md"), encoding="utf-8").read()
        check("statement-deterministic-and-reported",
              "two finalize runs yield byte-identical result.json and REPORT.md shows the statement",
              proc.returncode == 0 and proc2.returncode == 0 and first == second
              and "## Research statement" in report
              and json.loads(first)["statement"] in report,
              (proc.returncode, proc2.returncode, first == second))
        # Deterministic resource check: 120-record corpus keeps the statement bounded,
        # all records counted, and repeated derivation identical.
        notes = "materials/bulk.md"
        bulk_input = os.path.join(td.name, "bulk_input")
        os.makedirs(os.path.join(bulk_input, "materials"))
        lines = ["abstract for R%03d marker" % i for i in range(1, 121)]
        write(os.path.join(bulk_input, notes), "\n".join(lines) + "\n")
        bulk_case = {"case_id": "bulk-120"}
        bulk_analysis = {"case_id": "bulk-120", "research_question": "q",
                         "year_basis": "printed", "records": []}
        for i in range(1, 121):
            bulk_analysis["records"].append({
                "record_id": "R%03d" % i, "year": 2015 + (i % 10),
                "topics": ["topic%d" % (i % 5)], "title": "t%d" % i,
                "evidence": [{"path": notes, "locator": "p1",
                              "excerpt": "abstract for R%03d marker" % i}],
            })
        bulk_mats = trend.inventory_input(bulk_input)
        sub1, fail1 = trend.build_substantive(bulk_analysis, bulk_input, bulk_case, None, bulk_mats)
        sub2, fail2 = trend.build_substantive(bulk_analysis, bulk_input, bulk_case, None, bulk_mats)
        total = sum(row["count"] for row in sub1["time_trend"]["annual_counts"])
        check("statement-resource-bounded",
              "120-record corpus: all records counted, statement <=1800 chars, repeats identical",
              total == 120 and not fail1 and not fail2
              and len(sub1["synthesis_statement"]) <= 1800
              and sub1["synthesis_statement"] == sub2["synthesis_statement"]
              and sub1["statements"] == sub2["statements"],
              (total, len(sub1["synthesis_statement"]), fail1))
    finally:
        td.cleanup()


# ---------------------------------------------------------------------------
# End-to-end checks
# ---------------------------------------------------------------------------

def test_end_to_end_example():
    if not os.path.isdir(EXAMPLES):
        check("e2e-present", "shipped synthetic example exists", False, EXAMPLES)
        return
    with tempfile.TemporaryDirectory() as td:
        inp = os.path.join(td, "input")
        work = os.path.join(td, "work")
        out = os.path.join(td, "output")
        os.makedirs(inp)
        shutil.copy(os.path.join(EXAMPLES, "case.json"), inp)
        shutil.copytree(os.path.join(EXAMPLES, "materials"), os.path.join(inp, "materials"))
        proc = run_cli(["prepare", "--input", inp, "--work", work, "--output", out])
        check("e2e-prepare", "prepare succeeds and scaffolds analysis.json",
              proc.returncode == 0 and os.path.isfile(os.path.join(work, "analysis.json")),
              proc.stdout + proc.stderr)
        proc = run_cli(["finalize", "--input", inp, "--work", work, "--output", out,
                        "--analysis", os.path.join(EXAMPLES, "analysis.json")])
        check("e2e-finalize", "finalize succeeds", proc.returncode == 0,
              proc.stdout + proc.stderr)
        proc = run_cli(["validate", "--input", inp, "--work", work, "--output", out,
                        "--analysis", os.path.join(EXAMPLES, "analysis.json")])
        check("e2e-validate", "validate passes on the realised example",
              proc.returncode == 0 and json.loads(proc.stdout)["valid"],
              proc.stdout + proc.stderr)
        result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
        check("e2e-contract-keys",
              "result.json preserves the declared contract keys only",
              set(result) <= {"case_id", "status", "summary", "time_trend",
                              "topic_evolution", "representative_works",
                              "research_gaps", "evidence", "uncertainty"}, sorted(result))
        check("e2e-case-id", "result.json keeps the exact case_id",
              result["case_id"] == "synthetic-frontier-001")
        substantive = json.load(open(os.path.join(out, "substantive_result.json"),
                                     encoding="utf-8"))
        check("e2e-four-products",
              "time trend, topic evolution, representatives and gaps are all present",
              all(substantive[k] for k in ("time_trend", "topic_evolution",
                                           "representative_works", "research_gaps")))
        check("e2e-determinism",
              "a second finalize reproduces result.json byte-for-byte",
              _same_after_second_finalize(inp, work, out))


def _same_after_second_finalize(inp, work, out):
    first = open(os.path.join(out, "result.json"), "rb").read()
    proc = run_cli(["finalize", "--input", inp, "--work", work, "--output", out,
                    "--analysis", os.path.join(EXAMPLES, "analysis.json")])
    if proc.returncode != 0:
        return False
    return open(os.path.join(out, "result.json"), "rb").read() == first


def test_contract_recompute_and_negative():
    with tempfile.TemporaryDirectory() as td:
        inp = os.path.join(td, "input")
        work = os.path.join(td, "work")
        out = os.path.join(td, "output")
        os.makedirs(inp)
        write(os.path.join(inp, "case.json"),
              json.dumps({"case_id": "neg1",
                          "output_contract": {"fields": {"case_id": "string",
                                                         "status": "string"},
                                              "required": ["case_id", "status"]}}))
        write(os.path.join(inp, "materials", "a.md"), "Year 2020 data.\n")
        analysis = {"case_id": "neg1", "research_question": "q",
                    "year_basis": "printed",
                    "records": [{"record_id": "R1", "year": 2020, "topics": ["a"],
                                 "evidence": [{"path": "materials/a.md", "locator": "p1",
                                               "excerpt": "Year 2020 data."}]},
                                {"record_id": "R2", "year": 2021, "topics": ["a"],
                                 "evidence": [{"path": "materials/a.md", "locator": "p1",
                                               "excerpt": "THIS TEXT IS NOT PRESENT"}]}]}
        write_json(os.path.join(work, "analysis.json"), analysis)
        proc = run_cli(["validate", "--input", inp, "--work", work, "--output", out])
        report = json.loads(proc.stdout)
        check("negative-fails-closed",
              "a fabricated excerpt makes validation fail",
              proc.returncode != 0 or not report["valid"], report)
        check("negative-lists-failure", "the failing evidence entry is reported",
              report.get("evidence_failures"), report)


def test_empty_and_malformed():
    errors, _ = trend.validate_analysis({"records": []}, "/tmp", {})
    check("empty-records", "an empty record list is a validation error", errors)
    errors2, _ = trend.validate_analysis({"records": [{"record_id": "R1",
                                                       "year": 2020}]}, "/tmp", {})
    check("record-without-evidence",
          "a record without evidence is a validation error", errors2)
    with tempfile.TemporaryDirectory() as td:
        write(os.path.join(td, "case.json"), "{ not json")
        proc = run_cli(["inspect", "--input", td, "--out", os.path.join(td, "i.json")])
        check("malformed-case-json",
              "a malformed case.json fails without a traceback",
              proc.returncode != 0 and "Traceback" not in proc.stderr,
              proc.stderr[-300:])
    with tempfile.TemporaryDirectory() as td:
        inp = os.path.join(td, "input")
        write(os.path.join(inp, "case.json"),
              json.dumps({"case_id": "x", "output_contract": {"fields": {"case_id": "string"}}}))
        proc = run_cli(["validate", "--input", inp, "--work", os.path.join(td, "work"),
                        "--output", os.path.join(td, "out")])
        check("missing-analysis-fails-closed",
              "a missing analysis.json fails closed without a traceback",
              proc.returncode == 1 and not json.loads(proc.stdout)["valid"]
              and "Traceback" not in proc.stderr, proc.stdout + proc.stderr[-200:])


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

def main():
    test_inflection()
    test_inflection_consolidation()
    test_year_basis_sensitivity()
    test_missing_years_and_undated()
    test_evidence_resolution()
    test_gap_gating()
    test_contract_adaptation()
    test_topic_relation_evidence_gate()
    test_representative_coverage()
    test_contract_forms_and_case_id()
    test_date_ambiguity_and_merge_candidates()
    test_trend_support_and_refusals()
    test_duplicate_detection()
    test_basis_strict_and_binary_honesty()
    test_statement_deliverable()
    test_end_to_end_example()
    test_contract_recompute_and_negative()
    test_empty_and_malformed()
    # The case-shape matrix runs the same engine against 29 synthetic
    # contract/corpus shapes and reports each as its own check.
    for item in case_shape_matrix.run():
        check(item["id"], item["description"], item["ok"], item["detail"])
    failed = [c for c in CHECKS if not c["ok"]]
    print("checks: %d  passed: %d  failed: %d"
          % (len(CHECKS), len(CHECKS) - len(failed), len(failed)))
    if failed:
        print("FAILURES:")
        for item in failed:
            print("  - %s %s" % (item["id"], item["description"]))
            if item["detail"] is not None:
                print("      %s" % (item["detail"],))
        print("self_test: FAIL")
        return 1
    print("self_test: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
