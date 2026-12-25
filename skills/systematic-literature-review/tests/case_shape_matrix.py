#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Synthetic case-shape matrix for the systematic-literature-review engine.

Each shape is an explicitly synthetic case that exercises one plausible
organizer input shape or one failure mode. Nothing here is real literature or a
benchmark score. Run:

    python3 tests/case_shape_matrix.py -v
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import traceback

import _fixtures as fx
import slr
import slr_core as core

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)

SHAPES = []


def shape(case_id, description, build, expect, analysis=None):
    SHAPES.append({"case_id": case_id, "description": description,
                   "build": build, "expect": expect, "analysis": analysis})


# ---------------------------------------------------------------------------
# 1-9: contract shapes
# ---------------------------------------------------------------------------

def build_flat(tmp):
    records = [fx.record(1), fx.record(2, direction="null")]
    flat = {"case_id": "string", "status": "string", "summary": "string",
            "prisma": "object", "synthesis": "object", "evidence": "array",
            "uncertainty": "object"}
    case = fx.base_case(records, contract=flat)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("flat-contract-tiny", "flat name->type contract; 2 records",
      build_flat, {"keys": ["case_id", "evidence", "prisma", "status", "summary",
                            "synthesis", "uncertainty"],
                   "status": "complete", "included": 2, "problems": 0})


def build_fields_dict(tmp):
    records = [fx.record(i) for i in range(1, 6)]
    case = fx.base_case(records, contract=fx.DEFAULT_CONTRACT)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("fields-dict-default", "documented fields/required form; 5 records",
      build_fields_dict, {"status": "complete", "included": 5, "problems": 0,
                          "required_present": True})


def build_nested_schema(tmp):
    records = [fx.record(i) for i in range(1, 4)]
    contract = {
        "type": "object",
        "properties": {
            "case_id": {"type": "string"},
            "status": {"type": "string"},
            "outcome": {
                "type": "object",
                "properties": {
                    "prisma": {"type": "object"},
                    "synthesis": {"type": "object"},
                    "quality": {"type": "object"},
                },
                "required": ["prisma", "synthesis"],
            },
            "evidence": {"type": "array"},
            "uncertainty": {"type": "object"},
        },
        "required": ["case_id", "status", "outcome", "uncertainty"],
    }
    case = fx.base_case(records, contract=contract)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("nested-json-schema", "JSON schema with a nested required object",
      build_nested_schema, {"status": "complete", "included": 3, "problems": 0,
                            "nested_required": True})


def build_array_contract(tmp):
    records = [fx.record(i) for i in range(1, 4)]
    contract = {"type": "array", "items": {"properties": {
        "case_id": {"type": "string"}, "status": {"type": "string"},
        "prisma": {"type": "object"}, "synthesis": {"type": "object"},
        "uncertainty": {"type": "object"}}}}
    case = fx.base_case(records, contract=contract)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("array-contract", "top-level array contract; item properties become fields",
      build_array_contract, {"status": "complete", "included": 3, "problems": 0})


def build_field_list(tmp):
    records = [fx.record(i) for i in range(1, 4)]
    contract = {"fields": ["case_id", "status", "prisma", "synthesis",
                           "uncertainty"]}
    case = fx.base_case(records, contract=contract)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("field-list-contract", "{fields:[names]} contract",
      build_field_list, {"status": "complete", "included": 3, "problems": 0,
                         "keys": ["case_id", "prisma", "status", "synthesis",
                                  "uncertainty"]})


def build_prose_rubric(tmp):
    records = [fx.record(1), fx.record(2)]
    contract = [
        "The review must state the question, the search protocol and the exact counts.",
        "Every screening decision needs a reason that a second reviewer can check.",
        "The synthesis must separate convergence, conflict and research gaps.",
    ]
    case = fx.base_case(records, contract=contract)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("rubric-prose-contract", "prose rubric with no field names",
      build_prose_rubric, {"status": "complete", "included": 2, "problems": 0,
                           "contract_form": "checklist_prose", "default_shape": True})


def build_nested_contract(tmp):
    records = [fx.record(i) for i in range(1, 4)]
    case = {"meta": {"case_id": "nested-contract-9"},
            "research_question": fx.BASE_QUESTION,
            "task": {"output_contract": {
                "fields": {"case_id": "string", "status": "string",
                           "protocol": "object", "prisma": "object",
                           "synthesis": "object", "uncertainty": "object"},
                "required": ["case_id", "status", "protocol", "prisma"]}},
            "records": records}
    case.update(fx.BASE_PICO)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("contract-under-task", "contract nested under task.output_contract",
      build_nested_contract, {"status": "complete", "included": 3, "problems": 0,
                              "case_id": "nested-contract-9"})


def build_case_id_nested(tmp):
    records = [fx.record(1)]
    case = {"meta": {"sample_id": "sample-42"},
            "research_question": fx.BASE_QUESTION,
            "output_contract": fx.DEFAULT_CONTRACT,
            "records": records}
    case.update(fx.BASE_PICO)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("case-id-sample-id", "case id under meta.sample_id",
      build_case_id_nested, {"status": "complete", "included": 1, "problems": 0,
                             "case_id": "sample-42"})


def build_enum_status(tmp):
    records = [fx.record(1), fx.record(2)]
    contract = {"fields": {"case_id": "string",
                           "status": {"type": "string",
                                      "enum": ["ok", "incomplete", "error"]},
                           "prisma": "object", "synthesis": "object",
                           "uncertainty": "object"},
                "required": ["case_id", "status", "prisma"]}
    case = fx.base_case(records, contract=contract)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("enum-status", "status enum ok/incomplete/error (complete -> ok)",
      build_enum_status, {"status": "ok", "included": 2, "problems": 0})


# ---------------------------------------------------------------------------
# 10-17: corpus shapes and failure modes
# ---------------------------------------------------------------------------

def build_empty(tmp):
    case = fx.base_case([], contract=fx.DEFAULT_CONTRACT)
    fx.write_case(tmp, case, {})
    return tmp


shape("empty-corpus", "records: [] -> delivered empty-corpus review + boundary notice",
      build_empty, {"status": "complete", "included": 0, "refusal": "NO_RECORDS",
                    "problems": 0})


def build_documents_only(tmp):
    case = {"case_id": "docs-only", "research_question": fx.BASE_QUESTION,
            "output_contract": fx.DEFAULT_CONTRACT}
    case.update(fx.BASE_PICO)
    materials = {}
    for i in range(1, 4):
        rec = fx.record(i)
        materials["materials/src-%02d.md" % i] = fx.material_text(rec)
    fx.write_case(tmp, case, materials)
    return tmp


shape("documents-only", "no record array; each material document is a record",
      build_documents_only, {"status": "complete", "included": 3, "problems": 0})


def build_duplicates(tmp):
    records = [fx.record(1), fx.record(2, direction="null"),
               fx.record(1, doi="10.1000/syn.1", title="A different title but same DOI")]
    case = fx.base_case(records)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("duplicate-doi", "identical DOI collapses to one screened record",
      build_duplicates, {"status": "complete", "included": 2, "problems": 0,
                         "duplicates": 1})


def build_cjk(tmp):
    question = "间歇性禁食能否改善2型糖尿病患者的血糖控制？"
    records = [{
        "id": "C1", "title": "间歇性禁食改善2型糖尿病患者的血糖控制：随机对照试验",
        "abstract": "本研究纳入80例2型糖尿病成人，随机接受间歇性禁食或常规饮食12周。"
                    "间歇性禁食组HbA1c显著降低（p=0.03）。局限：单中心研究。无利益冲突。",
        "authors": "张示例", "year": 2021, "venue": "合成内分泌杂志",
        "doi": "10.1000/cjk.1", "language": "zh", "database": "CNKI",
        "file": "materials/c1.md"},
        {"id": "C2", "title": "间歇性禁食与体重管理",
         "abstract": "本文讨论间歇性禁食对体重的影响，未涉及血糖控制。",
         "authors": "李示例", "year": 2020, "venue": "合成营养杂志",
         "doi": "10.1000/cjk.2", "language": "zh", "database": "CNKI",
         "file": "materials/c2.md"}]
    case = {"case_id": "cjk-case", "research_question": question,
            "population": "2型糖尿病患者", "intervention": "间歇性禁食",
            "outcome": "血糖控制", "output_contract": fx.DEFAULT_CONTRACT,
            "records": records}
    materials = {r["file"]: fx.material_text(r) for r in records}
    fx.write_case(tmp, case, materials)
    return tmp


shape("cjk-topic", "Chinese question, PICO and records survive end to end",
      build_cjk, {"status": "complete", "included": 1, "problems": 0})


def build_malformed(tmp):
    fx.write_case(tmp, None, {}, raw_case='{"case_id": "broken", "records": [')
    return tmp


shape("malformed-case-json", "invalid case.json is disclosed, review still delivered",
      build_malformed, {"status": "complete", "included": 0,
                        "refusal": "NO_RECORDS", "problems": 0,
                        "run_issue": "could not be parsed"})


def build_mixed_record_types(tmp):
    records = [fx.record(1), "Free-text citation: Author (2019) Intermittent fasting.",
               None, fx.record(2)]
    case = fx.base_case(records)
    fx.write_case(tmp, case, fx.materials_for([r for r in records if isinstance(r, dict)]))
    return tmp


shape("mixed-record-types", "string/null entries in the record array are retained",
      build_mixed_record_types, {"status": "complete", "included": 2,
                                 "problems": 0, "identified": 4})


def build_pdf_material(tmp):
    rec = fx.record(1)
    rec.pop("file", None)
    rec["file"] = "materials/paper.pdf"
    case = fx.base_case([rec, fx.record(2)])
    materials = {"materials/paper.pdf": fx.pdf_bytes(rec["abstract"]),
                 "materials/src-02.md": fx.material_text(fx.record(2))}
    fx.write_case(tmp, case, materials)
    return tmp


shape("pdf-material", "PDF full text is parsed from its own text layer",
      build_pdf_material, {"status": "complete", "included": 2, "problems": 0})


def build_jsonl_material(tmp):
    case = {"case_id": "jsonl-corpus", "research_question": fx.BASE_QUESTION,
            "output_contract": fx.DEFAULT_CONTRACT, "records": [],
            "materials": ["corpus.jsonl"]}
    case.update(fx.BASE_PICO)
    rows = [fx.record(1), fx.record(2, direction="null")]
    for row in rows:
        row.pop("file", None)
        row["full_text"] = row["abstract"]
    content = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
    fx.write_case(tmp, case, {"corpus.jsonl": content})
    return tmp


shape("jsonl-corpus", "JSONL material rows become records at runtime",
      build_jsonl_material, {"status": "complete", "included": 2, "problems": 0})


def build_csv_corpus(tmp):
    case = {"case_id": "csv-corpus", "research_question": fx.BASE_QUESTION,
            "output_contract": fx.DEFAULT_CONTRACT, "materials": ["corpus.csv"]}
    case.update(fx.BASE_PICO)
    header = "id,title,abstract,year,doi,file\n"
    rows = []
    for i in (1, 2):
        rec = fx.record(i)
        rows.append('S%d,"%s","%s",%d,%s,materials/src-%02d.md\n' % (
            i, rec["title"], rec["abstract"].replace('"', "'"), rec["year"],
            rec["doi"], i))
    fx.write_case(tmp, case, {"corpus.csv": header + "".join(rows),
                              "materials/src-01.md": fx.material_text(fx.record(1)),
                              "materials/src-02.md": fx.material_text(fx.record(2))})
    return tmp


shape("csv-corpus", "CSV material rows become records at runtime",
      build_csv_corpus, {"status": "complete", "included": 2, "problems": 0})


# ---------------------------------------------------------------------------
# 18-27: criteria, refusal, conflict and packaging shapes
# ---------------------------------------------------------------------------

def build_declared_criteria(tmp):
    records = [fx.record(1), fx.record(2, direction="null"),
               fx.record(3, pub_type="editorial")]
    case = fx.base_case(records)
    case.pop("population", None)
    case.pop("intervention", None)
    case.pop("comparator", None)
    case.pop("outcome", None)
    case["inclusion_criteria"] = [
        "Randomised or observational studies of intermittent fasting in adults with type 2 diabetes",
    ]
    case["exclusion_criteria"] = ["Editorials and commentaries"]
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("declared-prose-criteria", "prose inclusion/exclusion criteria are operationalised",
      build_declared_criteria, {"status": "complete", "problems": 0,
                                "criteria_mode": "declared"})


def build_additional_props(tmp):
    records = [fx.record(1), fx.record(2)]
    contract = {"fields": {"case_id": "string", "status": "string",
                           "prisma": "object", "synthesis": "object",
                           "uncertainty": "object"},
                "required": ["case_id", "status", "prisma"],
                "additionalProperties": False}
    case = fx.base_case(records, contract=contract)
    case["extra_unused"] = {"note": "must not leak into result.json"}
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("additional-properties-false", "no undeclared keys may appear",
      build_additional_props, {"status": "complete", "included": 2, "problems": 0,
                               "strict_keys": True})


def build_no_fulltext(tmp):
    records = [fx.record(1, material=False), fx.record(2, material=False)]
    case = fx.base_case(records, records_identified_note="abstracts only")
    fx.write_case(tmp, case, {})
    return tmp


shape("no-full-text", "abstract-only corpus degrades to an audited abstract-level run",
      build_no_fulltext, {"status": "complete", "included": 2, "problems": 0})


def build_conflict(tmp):
    records = [fx.record(1, direction="decrease"), fx.record(2, direction="increase"),
               fx.record(3, direction="decrease"), fx.record(4, direction="increase")]
    case = fx.base_case(records)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("conflicting-evidence", "opposite directions produce a conflict record",
      build_conflict, {"status": "complete", "included": 4, "problems": 0,
                       "conflicts": 1})


def build_missing_year(tmp):
    records = [fx.record(1, year=2020), fx.record(2, year=None)]
    records[1]["year"] = None
    case = fx.base_case(records, year_from=2018, year_to=2024)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("missing-year-with-window", "undated record inside a declared window is pending",
      build_missing_year, {"status": "complete", "included": 1, "pending": 1,
                           "problems": 0})


def build_unmappable_required(tmp):
    records = [fx.record(1)]
    contract = {"fields": {"case_id": "string", "status": "string",
                           "prisma": "object", "synthesis": "object",
                           "uncertainty": "object",
                           "novel_boolean_axis": "object"},
                "required": ["case_id", "status", "novel_boolean_axis"]}
    case = fx.base_case(records, contract=contract)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("unmappable-required", "unmappable required field is audited, result delivered",
      build_unmappable_required, {"status": "complete", "included": 1,
                                  "unmapped": ["/novel_boolean_axis"],
                                  "problems": 0})


def build_large(tmp):
    records = [fx.record(i, direction=("decrease", "null", "increase")[i % 3])
               for i in range(1, 121)]
    case = fx.base_case(records)
    # one material per record would be 120 files; share a single material instead
    for rec in records:
        rec.pop("file", None)
        rec["full_text"] = rec["abstract"]
    body = "\n\n".join(fx.material_text(rec) for rec in records[:3])
    fx.write_case(tmp, case, {"materials/shared.md": body})
    return tmp


shape("large-corpus-120", "120 records scale without silent drops",
      build_large, {"status": "complete", "problems": 0, "identified": 120,
                    "included": 120})


def build_unreadable_material(tmp):
    rec = fx.record(1)
    rec["file"] = "materials/scan.bin"
    case = fx.base_case([rec, fx.record(2)])
    fx.write_case(tmp, case, {"materials/scan.bin": b"\x00\x01\x02binary",
                              "materials/src-02.md": fx.material_text(fx.record(2))})
    return tmp


shape("unreadable-material", "binary material is reported, not guessed",
      build_unreadable_material, {"status": "complete", "included": 1, "problems": 0,
                                  "run_issue": "unreadable"})


def build_no_case_file(tmp):
    return tmp


shape("missing-case-json", "no case.json at all: disclosed empty case, not a crash",
      build_no_case_file, {"status": "complete", "included": 0,
                           "refusal": "NO_RECORDS", "problems": 0})


def build_single_record(tmp):
    records = [fx.record(1)]
    case = fx.base_case(records)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("single-record", "one included record yields bounded, single-study wording",
      build_single_record, {"status": "complete", "included": 1, "problems": 0})


def build_content_linked(tmp):
    records = []
    for i in range(1, 11):
        rec = fx.record(1)
        rec["id"] = "S%02d" % i
        rec["doi"] = "10.1000/matrix.link.%02d" % i
        rec["title"] = "Alpha matrix study %d" % i
        rec["abstract"] = ("We studied 100 adults with type 2 diabetes receiving "
                           "intermittent fasting; HbA1c decreased significantly "
                           "(p = 0.01). Limitations: small sample.")
        rec.pop("file", None)
        records.append(rec)
    records[9]["doi"] = records[0]["doi"]
    files = {}
    for i in range(1, 10):
        files["sources/paper-%d.md" % i] = (
            "# Source %d\n\nWe studied 100 adults with type 2 diabetes receiving "
            "intermittent fasting; HbA1c decreased significantly (p = 0.01). "
            "Limitations: small sample.\n" % i)
    case = fx.base_case(records)
    fx.write_case(tmp, case, files)
    return tmp


shape("content-linked-materials", "10 records / 9 unnamed source files link by filename number",
      build_content_linked, {"status": "complete", "identified": 10, "duplicates": 1,
                             "included": 9, "problems": 0, "links": 9})


def build_analysis_overlay(tmp):
    records = [fx.record(1), fx.record(2, direction="null")]
    contract = {"fields": {"case_id": "string", "status": "string",
                           "prisma": "object", "synthesis": "object",
                           "uncertainty": "object", "summary": "string",
                           "conflict_matrix": "array", "case_requirements": "array",
                           "change_log": "object", "custom_note": "string"},
                "required": ["case_id", "status", "summary", "custom_note"]}
    case = fx.base_case(records, contract=contract)
    fx.write_case(tmp, case, fx.materials_for(records))
    return tmp


shape("analysis-overlay", "validated analyst overlay fills a custom required field and adjudicates",
      build_analysis_overlay,
      {"status": "complete", "included": 1, "problems": 0, "required_present": True,
       "analysis_clean": True, "keys_check_required": ["summary", "custom_note"]},
      analysis={
          "summary": "Bounded matrix analyst summary.",
          "claims": [{"type": "finding", "statement": "Analyst matrix finding.",
                      "support": ["S01"],
                      "evidence": [{"pointer": "/records/0/abstract",
                                    "excerpt": "We studied 100 adults with type 2 diabetes"}]}],
          "proposals": [{"statement": "Bounded matrix proposal.",
                         "grounded_in": ["S01"],
                         "constraints": ["same outcome definition"],
                         "evidence": [{"pointer": "/records/0/abstract",
                                       "excerpt": "HbA1c decreased significantly"}]}],
          "adjudications": [{"record_id": "R002", "decision": "exclude",
                             "reason": "matrix adjudication",
                             "evidence": [{"pointer": "/records/1/abstract",
                                           "excerpt": "did not significantly change"}]}],
          "extra_fields": {"custom_note": "validated custom note"},
          "case_requirements": [{"requirement": "custom note", "addressed": "overlay",
                                 "evidence": []}],
      })


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

def check_shape(spec):
    tmp = tempfile.mkdtemp(prefix="slr-matrix-")
    try:
        spec["build"](tmp)
        out = os.path.join(tmp, "out")
        payload = slr.run_pipeline(tmp, out, run_at="2026-01-01",
                                   analysis=spec.get("analysis"))
        result = payload["result"]
        substantive = payload["substantive"]
        mapping = payload["contract_mapping"]
        expectations = spec["expect"]
        failures = []

        status = result.get("status")
        refusal_codes = [r["code"] for r in substantive.get("refusals", [])]
        prisma = substantive["prisma"]
        if "status" in expectations and status != expectations["status"]:
            failures.append("status %r != expected %r (refusals=%s)"
                            % (status, expectations["status"], refusal_codes))
        if "included" in expectations and prisma["included"] != expectations["included"]:
            failures.append("included %d != expected %d"
                            % (prisma["included"], expectations["included"]))
        if "identified" in expectations and prisma["identified"] != expectations["identified"]:
            failures.append("identified %d != expected %d"
                            % (prisma["identified"], expectations["identified"]))
        if "duplicates" in expectations and prisma["duplicates_removed"] != expectations["duplicates"]:
            failures.append("duplicates %d != expected %d"
                            % (prisma["duplicates_removed"], expectations["duplicates"]))
        if "pending" in expectations and prisma["pending"] != expectations["pending"]:
            failures.append("pending %d != expected %d"
                            % (prisma["pending"], expectations["pending"]))
        if "conflicts" in expectations and len(substantive["conflicts"]) != expectations["conflicts"]:
            failures.append("conflicts %d != expected %d"
                            % (len(substantive["conflicts"]), expectations["conflicts"]))
        if "refusal" in expectations and expectations["refusal"] not in refusal_codes:
            failures.append("refusal %r not in %s"
                            % (expectations["refusal"], refusal_codes))
        if "contract_form" in expectations and mapping["_contract_form"] != expectations["contract_form"]:
            failures.append("contract form %r != %r"
                            % (mapping["_contract_form"], expectations["contract_form"]))
        if expectations.get("default_shape"):
            for field in ("prisma", "synthesis", "evidence", "uncertainty"):
                if field not in result:
                    failures.append("default shape lost field %r" % field)
        if "keys" in expectations and sorted(result.keys()) != sorted(expectations["keys"]):
            failures.append("keys %s != %s" % (sorted(result.keys()),
                                               sorted(expectations["keys"])))
        if expectations.get("strict_keys"):
            declared = set(core.contract_fields(core.find_contract(
                core.load_case(tmp)[0])[0])) | {"case_id"}
            extra = [k for k in result if k not in declared]
            if extra:
                failures.append("undeclared keys emitted: %s" % extra)
        if "case_id" in expectations and result.get("case_id") != expectations["case_id"]:
            failures.append("case_id %r != %r" % (result.get("case_id"),
                                                  expectations["case_id"]))
        if "unmapped" in expectations:
            got = mapping.get("_unmapped_required") or []
            if got != expectations["unmapped"]:
                failures.append("unmapped %s != %s" % (got, expectations["unmapped"]))
        if "criteria_mode" in expectations:
            mode = substantive["protocol"]["eligibility"]["operationalisation"]["mode"]
            if mode != expectations["criteria_mode"]:
                failures.append("criteria mode %r != %r"
                                % (mode, expectations["criteria_mode"]))
        if expectations.get("nested_required"):
            outcome = result.get("outcome") or {}
            for key in ("prisma", "synthesis"):
                if key not in outcome:
                    failures.append("nested required %r missing" % key)
        if expectations.get("required_present"):
            for field in mapping.get("_required", []):
                if result.get(field) in (None, "", [], {}):
                    failures.append("required field empty: %s" % field)
        if "links" in expectations:
            links = (substantive.get("run_manifest", {}).get("material_links") or {})
            got_links = len(links.get("links") or [])
            if got_links != expectations["links"]:
                failures.append("material links %d != expected %d"
                                % (got_links, expectations["links"]))
        if expectations.get("analysis_clean"):
            audit = substantive.get("analysis_audit") or {}
            if not audit:
                failures.append("analysis_audit missing from overlay shape")
            elif audit.get("rejected"):
                failures.append("overlay entries rejected: %s" % audit["rejected"][:2])
            elif not (audit.get("accepted") or {}).get("claims"):
                failures.append("overlay accepted no claims")
        for field in expectations.get("keys_check_required") or []:
            if not result.get(field):
                failures.append("required overlay field empty: %s" % field)
        if "run_issue" in expectations:
            issues = substantive["status"]["reasons"]
            if not any(expectations["run_issue"] in reason for reason in issues):
                failures.append("run issue %r not recorded (%s)"
                                % (expectations["run_issue"], issues))
        if not prisma["reconciles"]:
            failures.append("PRISMA counts do not reconcile")
        problems, _detail = slr.validate_run(tmp, os.path.join(out, "result.json"))
        if len(problems) > expectations.get("problems", 0):
            failures.append("validation problems: %s" % problems[:3])
        if not substantive["protocol"]["eligibility"].get("criteria_version"):
            failures.append("criteria_version missing from protocol")
        for rid, entry in substantive["screening_log"]["records"].items():
            basis = entry.get("basis")
            if not isinstance(basis, dict) or not all(
                    key in basis for key in ("field", "offending_value", "limit")):
                failures.append("%s missing attributed basis" % rid)
            for stage in ("title_abstract", "full_text"):
                node = entry.get(stage)
                if isinstance(node, dict):
                    if not isinstance(node.get("basis"), dict):
                        failures.append("%s.%s missing stage basis" % (rid, stage))
                    for cell in node.get("cells") or []:
                        if not isinstance(cell.get("basis"), dict):
                            failures.append("%s.%s cell missing basis" % (rid, stage))
        return {"case_id": spec["case_id"], "description": spec["description"],
                "ok": not failures, "failures": failures}
    except Exception as exc:  # noqa: BLE001 - the matrix must survive any shape
        return {"case_id": spec["case_id"], "description": spec["description"],
                "ok": False, "failures": ["crash: %s: %s" % (exc.__class__.__name__, exc)],
                "traceback": traceback.format_exc(limit=4)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--out", default=None,
                        help="write machine-readable results (JSON)")
    args = parser.parse_args(argv)
    results = []
    failed = 0
    for spec in SHAPES:
        outcome = check_shape(spec)
        results.append(outcome)
        if not outcome["ok"]:
            failed += 1
        if args.verbose or not outcome["ok"]:
            mark = "PASS" if outcome["ok"] else "FAIL"
            print("%-4s %-28s %s" % (mark, outcome["case_id"], outcome["description"]))
            for failure in outcome["failures"]:
                print("      - %s" % failure)
    print("%d/%d case shapes passed" % (len(SHAPES) - failed, len(SHAPES)))
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump({"engine_version": slr.VERSION, "synthetic": True,
                       "total": len(SHAPES), "passed": len(SHAPES) - failed,
                       "results": results}, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
