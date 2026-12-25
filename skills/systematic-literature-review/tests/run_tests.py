#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Test-suite for the systematic-literature-review Skill.

Runs offline, standard library only:

    python3 tests/run_tests.py            # unit + end-to-end + matrix
    python3 tests/run_tests.py -v         # verbose unittest output

The end-to-end tests use the explicitly synthetic example in
``examples/synthetic-review`` and the synthetic fixtures in ``_fixtures.py``.
No organizer case, hidden data or benchmark score is used or claimed.
"""

from __future__ import annotations

import copy
import json
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

import _fixtures as fx
import case_shape_matrix as matrix
import slr
import slr_core as core

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
EXAMPLE = os.path.join(SKILL, "examples", "synthetic-review")
SCRIPTS = os.path.join(SKILL, "scripts")


class ContractTests(unittest.TestCase):
    def test_flat_mapping(self):
        contract = {"case_id": "string", "status": "string", "prisma": "object"}
        self.assertEqual(core.contract_form(contract), "flat_mapping")
        self.assertEqual(list(core.contract_fields(contract)),
                         ["case_id", "status", "prisma"])

    def test_fields_dict_and_required(self):
        contract = {"fields": {"a": "string", "b": "object"}, "required": ["a"]}
        self.assertEqual(core.contract_form(contract), "fields_dict")
        self.assertEqual(core.contract_required(contract), ["a"])

    def test_field_list(self):
        contract = {"fields": ["case_id", "status"]}
        self.assertEqual(core.contract_form(contract), "field_list")
        self.assertEqual(set(core.contract_fields(contract)), {"case_id", "status"})

    def test_array_schema(self):
        contract = {"type": "array", "items": {"properties": {"prisma": {"type": "object"}}}}
        self.assertEqual(core.contract_form(contract), "array_schema")
        self.assertIn("prisma", core.contract_fields(contract))

    def test_prose_rubric(self):
        contract = ["A long rubric sentence that is clearly not a field name at all.",
                    "Another long sentence describing what the review must contain."]
        self.assertEqual(core.contract_form(contract), "checklist_prose")
        self.assertEqual(core.contract_fields(contract), {})

    def test_contract_discovery_prefers_specific(self):
        case = {"rubric": ["x"], "output_contract": {"fields": {"a": "string"}}}
        contract, pointer = core.find_contract(case)
        self.assertEqual(pointer, "/output_contract")
        self.assertEqual(list(core.contract_fields(contract)), ["a"])

    def test_status_enum_alias(self):
        value, note = slr.map_field("status", {"status": {"state": "complete", "reasons": []}},
                                    {"type": "string", "enum": ["ok", "incomplete"]})
        self.assertEqual(value, "ok")

    def test_unmappable_field_reported(self):
        substantive = {"status": {"state": "complete", "reasons": []},
                       "case_id": "x"}
        result, mapping = slr.build_result(
            substantive,
            {"fields": {"case_id": "string", "novel": "object"},
             "required": ["novel"]}, "/output_contract")
        # Pruned policy: the audit is kept, the delivered result is not
        # downgraded to `partial` for an unmappable declared field.
        self.assertEqual(mapping["_unmapped_required"], ["/novel"])
        self.assertTrue(mapping["_audit_advisories"])
        self.assertEqual(substantive["status"]["state"], "complete")
        self.assertIn("could not be mapped", " ".join(substantive["status"]["reasons"]))


class ScreeningTests(unittest.TestCase):
    def setUp(self):
        self.question = fx.BASE_QUESTION
        self.case = fx.base_case([fx.record(1)])
        self.blocks = slr.derive_blocks(self.question, self.case)
        self.scope = slr.declared_scope(self.case)
        self.criteria, _meta = slr.compile_criteria(
            self.case, self.blocks, self.scope, slr.DEFAULT_POLICY)

    def _record(self, text):
        rec = fx.record(1)
        rec["title"] = "A study record"
        rec["abstract"] = text
        built = core.make_record("/nonexistent", 0, "/records/0", rec)
        return built

    def test_negated_population_is_not_a_match(self):
        rec = self._record("A cohort of 300 adults without diabetes followed for "
                           "12 months showed weight loss with intermittent fasting. "
                           "HbA1c was not measured.")
        decision = slr.derive_decision(rec, self.criteria, "title_abstract")
        self.assertEqual(decision["decision"], "exclude")

    def test_negated_measure_is_not_an_outcome(self):
        text = "intermittent fasting in adults with type 2 diabetes; HbA1c was not measured."
        self.assertEqual(slr.match_terms(text, ["HbA1c"]), [])

    def test_abbreviation_matches(self):
        variants = slr.block_variants(["glycaemic control (HbA1c)"])
        self.assertIn("HbA1c", variants)

    def test_off_topic_gets_an_exclusion_code(self):
        rec = self._record("Weight-loss diets for healthy volunteers without diabetes.")
        decision = slr.derive_decision(rec, self.criteria, "title_abstract")
        self.assertIn(decision["decision"], ("exclude", "pending"))
        if decision["decision"] == "exclude":
            self.assertTrue(decision["exclusion_code"])

    def test_pending_when_evidence_missing(self):
        rec = core.make_record("/nonexistent", 0, "/records/0",
                               {"title": "Adults with type 2 diabetes and intermittent fasting",
                                "year": 2020})
        scope = {"year_min": 2018, "year_max": 2024}
        criteria, _ = slr.compile_criteria(self.case, self.blocks, scope,
                                           slr.DEFAULT_POLICY)
        # no abstract text -> topic gate is unknown -> pending, not excluded
        decision = slr.derive_decision(rec, criteria, "title_abstract")
        self.assertEqual(decision["decision"], "pending")


class EvidenceTests(unittest.TestCase):
    def test_pointer_and_excerpt(self):
        tmp = tempfile.mkdtemp()
        try:
            case = fx.base_case([fx.record(1)])
            fx.write_case(tmp, case, fx.materials_for([fx.record(1)]))
            ok, detail = core.resolve_evidence(
                tmp, case, {"pointer": "/records/0/title",
                            "excerpt": case["records"][0]["title"][:20]})
            self.assertTrue(ok, detail)
            ok, detail = core.resolve_evidence(
                tmp, case, {"pointer": "/records/0/title", "excerpt": "not in the title"})
            self.assertFalse(ok)
        finally:
            shutil.rmtree(tmp)

    def test_material_line(self):
        tmp = tempfile.mkdtemp()
        try:
            rec = fx.record(1)
            fx.write_case(tmp, fx.base_case([rec]), {"materials/src-01.md": fx.material_text(rec)})
            ok, detail = core.resolve_evidence(
                tmp, {}, {"path": "materials/src-01.md", "line": 5,
                          "excerpt": "We studied 100 adults"})
            self.assertTrue(ok, detail)
            ok, _ = core.resolve_evidence(
                tmp, {}, {"path": "materials/src-01.md", "line": 1,
                          "excerpt": "We studied 100 adults"})
            self.assertFalse(ok)
        finally:
            shutil.rmtree(tmp)

    def test_pdf_text_resolution(self):
        tmp = tempfile.mkdtemp()
        try:
            text = fx.abstract(1)
            fx.write_case(tmp, fx.base_case([]), {"materials/paper.pdf": fx.pdf_bytes(text)})
            ok, detail = core.resolve_evidence(
                tmp, {}, {"path": "materials/paper.pdf", "line": 1,
                          "excerpt": text[:40]})
            self.assertTrue(ok, detail)
        finally:
            shutil.rmtree(tmp)

    def test_missing_material_is_not_silently_accepted(self):
        ok, detail = core.resolve_evidence("/nonexistent", {}, {"path": "a.md", "excerpt": "x"})
        self.assertFalse(ok)


class ExtractionTests(unittest.TestCase):
    def test_sample_size_and_follow_up(self):
        rec = fx.record(1)
        built = core.make_record("/nonexistent", 0, "/records/0", rec)
        fields = slr.extract_record(built, [], slr.DEFAULT_POLICY)
        self.assertEqual(fields["sample_size"]["value"], 100)
        self.assertEqual(fields["follow_up"]["value"]["unit"], "week")
        self.assertEqual(fields["effect_measures"]["status"], "reported")

    def test_missing_fields_are_not_invented(self):
        built = core.make_record("/nonexistent", 0, "/records/0",
                                 {"title": "A paper with no numbers", "abstract": ""})
        fields = slr.extract_record(built, [], slr.DEFAULT_POLICY)
        self.assertEqual(fields["sample_size"]["status"], "not_reported")
        self.assertEqual(fields["effect_measures"]["value"], [])

    def test_direction_labels(self):
        self.assertEqual(slr.classify_direction("HbA1c decreased significantly"), "decrease")
        self.assertEqual(slr.classify_direction("HbA1c increased significantly"), "increase")
        self.assertEqual(slr.classify_direction("did not significantly change HbA1c"),
                         "no_significant_difference")
        self.assertEqual(slr.classify_direction("the intervention adherence was low"),
                         "not_classified")


class QualityTests(unittest.TestCase):
    def _appraisal(self, text, design="randomized_controlled_trial"):
        built = core.make_record("/nonexistent", 0, "/records/0",
                                 {"title": "t", "abstract": text})
        fields = {"design": {"value": design}}
        return slr.appraise_record(built, fields, [])

    def test_unreported_domain_is_unclear_not_low(self):
        appraisal = self._appraisal("We randomised participants and measured HbA1c.")
        judgements = {d["domain"]: d["judgement"] for d in appraisal["domains"]}
        self.assertEqual(judgements["attrition"], "unclear")
        self.assertEqual(appraisal["overall"], "unclear")

    def test_contradiction_is_high_risk(self):
        appraisal = self._appraisal("A non-randomised convenience sample was used.")
        judgements = {d["domain"]: d["judgement"] for d in appraisal["domains"]}
        self.assertEqual(judgements["randomisation"], "high")
        self.assertEqual(appraisal["overall"], "high")
        self.assertLess(appraisal["weight"], 0.5)

    def test_family_by_design(self):
        self.assertEqual(slr.DESIGN_FAMILY["cohort"], "observational")
        self.assertEqual(slr.DESIGN_FAMILY["benchmark"], "modeling")
        self.assertEqual(slr.DESIGN_FAMILY["systematic_review"], "review")


class EndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.mkdtemp(prefix="slr-e2e-")
        cls.payload = slr.run_pipeline(EXAMPLE, cls.out, run_at="2026-01-01")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.out, ignore_errors=True)

    def test_result_contract(self):
        result = self.payload["result"]
        contract = fx.load(EXAMPLE, "case.json")["output_contract"]
        self.assertEqual(sorted(result.keys()), sorted(contract["fields"].keys()))
        for field in contract["required"]:
            self.assertNotIn(result[field], (None, "", [], {}))

    def test_prisma_reconciles(self):
        prisma = self.payload["substantive"]["prisma"]
        self.assertTrue(prisma["reconciles"])
        self.assertEqual(prisma["identified"],
                         prisma["duplicates_removed"] + prisma["screened"])
        self.assertEqual(prisma["full_text_assessed"],
                         prisma["full_text_not_retrieved"] + prisma["excluded_full_text"]
                         + prisma["included"] + prisma["pending"])

    def test_every_record_has_a_reason(self):
        log = self.payload["substantive"]["screening_log"]["records"]
        self.assertEqual(len(log), self.payload["substantive"]["prisma"]["identified"])
        for rid, entry in log.items():
            self.assertTrue(entry["final_reason"], rid)
            if entry["final_decision"] == "exclude":
                self.assertTrue(entry["exclusion_code"], rid)

    def test_validation_clean(self):
        problems, _detail = slr.validate_run(EXAMPLE, os.path.join(self.out, "result.json"))
        self.assertEqual(problems, [])

    def test_duplicate_and_language_handled(self):
        log = self.payload["substantive"]["screening_log"]["records"]
        codes = {entry.get("exclusion_code") for entry in log.values()}
        self.assertIn("duplicate", codes)
        self.assertIn("wrong_language", codes)

    def test_claims_have_locators(self):
        substantive = self.payload["substantive"]
        for claim in substantive["claims"]:
            if claim["type"] in ("direction", "bounded"):
                self.assertTrue(claim["evidence"], claim["claim_id"])
                for evidence in claim["evidence"]:
                    ok, detail = core.resolve_evidence(EXAMPLE, fx.load(EXAMPLE, "case.json"),
                                                       evidence)
                    self.assertTrue(ok, detail)

    def test_artifacts_written(self):
        for name in ("result.json", "substantive_result.json", "prisma_flow.json",
                     "evidence_matrix.json", "screening_log.json",
                     "quality_appraisal.json", "extraction_table.json",
                     "synthesis.json", "contract_mapping.json", "protocol.json",
                     "review.md"):
            self.assertTrue(os.path.isfile(os.path.join(self.out, name)), name)

    def test_deterministic(self):
        out2 = tempfile.mkdtemp(prefix="slr-det-")
        try:
            slr.run_pipeline(EXAMPLE, out2, run_at="2026-01-01")
            first = open(os.path.join(self.out, "result.json"), encoding="utf-8").read()
            second = open(os.path.join(out2, "result.json"), encoding="utf-8").read()
            self.assertEqual(first, second)
        finally:
            shutil.rmtree(out2, ignore_errors=True)

    def test_authored_override_is_audited(self):
        tmp = tempfile.mkdtemp()
        try:
            records = [fx.record(1), fx.record(2, direction="null")]
            case = fx.base_case(records)
            fx.write_case(tmp, case, fx.materials_for(records))
            payload = slr.run_pipeline(
                tmp, os.path.join(tmp, "out"), run_at="2026-01-01",
                screening_overrides=[{"record_id": "R002", "decision": "exclude",
                                      "reason": "population is not type 2 diabetes",
                                      "exclusion_code": "wrong_population",
                                      "reviewer": "reviewer-b",
                                      "evidence": [{"pointer": "/records/1/abstract",
                                                    "excerpt": "type 2 diabetes"}]}])
            substantive = payload["substantive"]
            applied = substantive["run_manifest"]["overrides_applied"]
            self.assertEqual(applied[0]["record_id"], "R002")
            self.assertEqual(substantive["screening_log"]["records"]["R002"]["reviewer"],
                             "reviewer-b")
            self.assertEqual(substantive["prisma"]["included"], 1)
        finally:
            shutil.rmtree(tmp)


class BasisAndVersionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.mkdtemp(prefix="slr-basis-")
        cls.payload = slr.run_pipeline(EXAMPLE, cls.out, run_at="2026-01-01")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.out, ignore_errors=True)

    def _basis_ok(self, value):
        return isinstance(value, dict) and all(
            key in value for key in ("field", "offending_value", "limit"))

    def test_policy_single_source(self):
        path = os.path.join(SKILL, "references", "policy.json")
        source = json.load(open(path, encoding="utf-8"))
        self.assertTrue(source.get("single_source_of_constants"))
        self.assertEqual(slr.DEFAULT_POLICY, source["engine"])
        self.assertEqual(sorted(slr.QUALITY_DOMAINS),
                         sorted(source["engine"]["quality"]["domains"]))

    def test_every_decision_has_attributed_basis(self):
        substantive = self.payload["substantive"]
        for rid, entry in substantive["screening_log"]["records"].items():
            self.assertTrue(self._basis_ok(entry.get("basis")), rid)
            for stage in ("title_abstract", "full_text"):
                node = entry.get(stage)
                if isinstance(node, dict):
                    self.assertTrue(self._basis_ok(node.get("basis")), (rid, stage))
                    for cell in node.get("cells") or []:
                        self.assertTrue(self._basis_ok(cell.get("basis")),
                                        (rid, stage, cell.get("criterion_id")))
        for rid, appraisal in substantive["quality"].items():
            self.assertTrue(self._basis_ok(appraisal.get("basis")), rid)
            for domain in appraisal["domains"]:
                self.assertTrue(self._basis_ok(domain.get("basis")), (rid, domain["domain"]))
        for claim in substantive["claims"]:
            self.assertTrue(self._basis_ok(claim.get("basis")), claim["claim_id"])

    def test_criteria_version_recorded(self):
        eligibility = self.payload["substantive"]["protocol"]["eligibility"]
        self.assertTrue(eligibility["criteria_version"].startswith("criteria-v1-"))
        self.assertEqual(eligibility["criteria_version"],
                         self.payload["substantive"]["run_manifest"]["criteria_version"])

    def test_gap_claim_evidence_resolves(self):
        case = fx.load(EXAMPLE, "case.json")
        gaps = [c for c in self.payload["substantive"]["claims"] if c["type"] == "gap"]
        self.assertTrue(gaps)
        for claim in gaps:
            self.assertTrue(claim["evidence"])
            for evidence in claim["evidence"]:
                ok, detail = core.resolve_evidence(EXAMPLE, case, evidence)
                self.assertTrue(ok, detail)

    def test_dual_review_disagreement_becomes_pending(self):
        tmp = tempfile.mkdtemp()
        try:
            records = [fx.record(1), fx.record(2)]
            case = fx.base_case(records)
            fx.write_case(tmp, case, fx.materials_for(records))
            payload = slr.run_pipeline(
                tmp, os.path.join(tmp, "out"), run_at="2026-01-01",
                screening_overrides=[{
                    "record_id": "R001",
                    "reviewer_a": "rev-a", "reviewer_a_decision": "include",
                    "reviewer_b": "rev-b", "reviewer_b_decision": "exclude",
                    "evidence": [],
                }])
            log = payload["substantive"]["screening_log"]
            row = log["records"]["R001"]
            self.assertEqual(row["final_decision"], "pending")
            self.assertFalse(row["divergence"]["agrees"])
            self.assertTrue(payload["substantive"]["run_manifest"]
                            ["dual_review"][0]["unresolved"])
            self.assertTrue(any("R001" in item for item in
                                payload["substantive"]["uncertainty"]["limitations"]))
            problems, _ = slr.validate_run(tmp, os.path.join(tmp, "out", "result.json"))
            self.assertEqual(problems, [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class MaterialLinkTests(unittest.TestCase):
    def test_title_content_linking_without_declared_file(self):
        tmp = tempfile.mkdtemp()
        try:
            records = []
            for i in (1, 2, 3):
                rec = fx.record(i)
                rec.pop("file", None)
                records.append(rec)
            files = {}
            for i, rec in enumerate(records, 1):
                files["sources/unrelated-%d.md" % i] = (
                    "# Paper %d\n\n%s\n" % (i, fx.material_text(rec)))
            fx.write_case(tmp, fx.base_case(records), files)
            payload = slr.run_pipeline(tmp, os.path.join(tmp, "out"), run_at="2026-01-01")
            substantive = payload["substantive"]
            self.assertEqual(substantive["prisma"]["identified"], 3)
            self.assertEqual(substantive["prisma"]["included"], 3)
            rules = [l["rule"] for l in substantive["run_manifest"]["material_links"]["links"]]
            self.assertEqual(len(rules), 3)
            self.assertTrue(all(("contained in material" in r or "material name" in r
                                 or "positional" in r) for r in rules), rules)
            self.assertEqual(substantive["run_manifest"]["material_links"]["unlinked"], [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_numeric_filename_linking_with_one_duplicate(self):
        tmp = tempfile.mkdtemp()
        try:
            records = []
            for i in range(1, 11):
                rec = fx.record(1)
                rec["id"] = "S%02d" % i
                rec["doi"] = "10.1000/link.%02d" % i
                rec["title"] = "Alpha study number %d" % i
                rec["abstract"] = ("We studied 100 adults with type 2 diabetes "
                                   "receiving intermittent fasting; HbA1c decreased "
                                   "significantly (p = 0.01). Limitations: small sample.")
                rec.pop("file", None)
                records.append(rec)
            records[9]["doi"] = records[0]["doi"]  # one duplicate row
            files = {}
            for i in range(1, 10):
                files["sources/paper-%d.md" % i] = (
                    "# Source %d\n\nWe studied 100 adults with type 2 diabetes "
                    "receiving intermittent fasting; HbA1c decreased significantly "
                    "(p = 0.01). Limitations: small sample.\n" % i)
            fx.write_case(tmp, fx.base_case(records), files)
            payload = slr.run_pipeline(tmp, os.path.join(tmp, "out"), run_at="2026-01-01")
            substantive = payload["substantive"]
            self.assertEqual(substantive["prisma"]["identified"], 10)
            self.assertEqual(substantive["prisma"]["duplicates_removed"], 1)
            self.assertEqual(substantive["prisma"]["included"], 9)
            links = substantive["run_manifest"]["material_links"]["links"]
            self.assertEqual(len(links), 9)
            self.assertTrue(all("material name" in l["rule"] or "positional" in l["rule"]
                                for l in links), links)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_two_word_block_salient_token_variant(self):
        self.assertIn("cohort", slr.block_variants(["cohort adults"]))


class SearchProtocolTests(unittest.TestCase):
    def test_abbreviation_and_intent_in_query(self):
        blocks = slr.derive_blocks(
            "Does intermittent fasting improve glycaemic control (HbA1c)?",
            {"population": "adults with type 2 diabetes",
             "intervention": "intermittent fasting",
             "outcome": "glycaemic control (HbA1c)"})
        protocol = slr.build_protocol(
            {}, "q", "/research_question", blocks, {}, [], {},
            [], {"record_arrays": []}, "2026-01-01", [])
        query = protocol["search"]["query_string"]
        self.assertIn("HbA1c", query)
        self.assertIn("TITLE-ABS-KEY", query)
        self.assertTrue(all(block.get("intent") for block in protocol["concept_blocks"]))
        self.assertEqual(protocol["search"]["fields"], ["title", "abstract", "keywords"])
        self.assertTrue(protocol["search"]["execution_date"])
        self.assertIn("search_blocks", protocol["search"])


class ConflictMatrixAndProposalTests(unittest.TestCase):
    def test_conflict_matrix_has_both_directions(self):
        tmp = tempfile.mkdtemp()
        try:
            records = [fx.record(1, direction="decrease"),
                       fx.record(2, direction="increase"),
                       fx.record(3, direction="null")]
            fx.write_case(tmp, fx.base_case(records), fx.materials_for(records))
            payload = slr.run_pipeline(tmp, os.path.join(tmp, "out"), run_at="2026-01-01")
            substantive = payload["substantive"]
            self.assertTrue(substantive["conflicts"])
            matrix = substantive["conflict_matrix"]
            self.assertTrue(matrix)
            directions = {m["direction"] for m in matrix[0]["records"]}
            self.assertIn("decrease", directions)
            self.assertIn("increase", directions)
            self.assertTrue(matrix[0]["conflict_detected"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_proposal_constraints_and_case_constraints(self):
        tmp = tempfile.mkdtemp()
        try:
            records = [fx.record(1), fx.record(2)]
            case = fx.base_case(records)
            case["constraints"] = ["proposal must stay inside the supplied corpus",
                                   "no budget above 100k USD"]
            fx.write_case(tmp, case, fx.materials_for(records))
            payload = slr.run_pipeline(tmp, os.path.join(tmp, "out"), run_at="2026-01-01")
            proposal = payload["substantive"]["proposal"]
            self.assertIn("proposal must stay inside the supplied corpus",
                          proposal["case_constraints"])
            self.assertTrue(proposal["bounded_proposals"])
            for item in proposal["bounded_proposals"]:
                self.assertEqual(item["status"], "not_tested")
                self.assertTrue(item["constraints"])
                self.assertIn("no budget above 100k USD", item["constraints"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_fallback_proposal_exists_without_gaps_or_conflicts(self):
        proposal = slr._bounded_proposal({"claims": [], "conflicts": [], "groups": {}},
                                         {"included": 0}, {"state": "complete"},
                                         case={}, question="Does X affect Y?")
        self.assertEqual(len(proposal["bounded_proposals"]), 1)
        self.assertTrue(proposal["bounded_proposals"][0]["constraints"])


class AnalysisOverlayTests(unittest.TestCase):
    def _case(self, tmp, extra_contract=None):
        records = [fx.record(1), fx.record(2, direction="null")]
        case = copy.deepcopy(fx.base_case(records))
        if extra_contract:
            case["output_contract"]["fields"].update(extra_contract)
        fx.write_case(tmp, case, fx.materials_for(records))
        return case

    def test_overlay_validates_merges_and_audits(self):
        tmp = tempfile.mkdtemp()
        try:
            case = self._case(tmp)
            quote = case["records"][0]["abstract"][:80]
            analysis = {
                "summary": "Bounded analyst answer grounded in the included records.",
                "claims": [{
                    "type": "finding", "statement": "Analyst finding.",
                    "support": [case["records"][0]["id"]],
                    "evidence": [{"pointer": "/records/0/abstract", "excerpt": quote}],
                    "confidence": "moderate"}],
                "proposals": [{
                    "statement": "Run a comparable prospective study.",
                    "grounded_in": [case["records"][0]["id"]],
                    "constraints": ["use the same outcome definition"],
                    "evidence": [{"pointer": "/records/0/abstract", "excerpt": quote}]}],
                "adjudications": [{
                    "record_id": "R002", "decision": "exclude",
                    "reason": "analyst audit of the abstract",
                    "evidence": [{"pointer": "/records/1/abstract",
                                  "excerpt": case["records"][1]["abstract"][:40]}]}],
                "extraction_additions": {"R001": {"custom_metric": {
                    "value": "reported in abstract",
                    "evidence": [{"pointer": "/records/0/abstract", "excerpt": quote}]}}},
                "case_requirements": [{"requirement": "state a bounded proposal",
                                       "addressed": "overlay proposal with constraint",
                                       "evidence": []}],
                "extra_sections": [{"heading": "Scope note", "body": "Only supplied records."}],
            }
            out = os.path.join(tmp, "out")
            payload = slr.run_pipeline(tmp, out, run_at="2026-01-01", analysis=analysis)
            substantive = payload["substantive"]
            audit = substantive["analysis_audit"]
            self.assertEqual(audit["rejected"], [])
            self.assertEqual(audit["accepted"]["claims"], 1)
            self.assertEqual(audit["accepted"]["proposals"], 1)
            self.assertEqual(audit["accepted"]["adjudications"], 1)
            self.assertEqual(audit["accepted"]["extraction_additions"], 1)
            self.assertTrue(any(c.get("source", "").startswith("analyst")
                                for c in substantive["claims"]))
            self.assertIn("use the same outcome definition",
                          [c for p in substantive["proposal"]["bounded_proposals"]
                           for c in p["constraints"]])
            log = substantive["screening_log"]["records"]
            self.assertEqual(log["R002"]["final_decision"], "exclude")
            self.assertTrue(substantive["run_manifest"]["overrides_applied"])
            self.assertIn("custom_metric", substantive["extraction"]["R001"])
            self.assertTrue(os.path.isfile(os.path.join(out, "change_log.json")))
            self.assertTrue(os.path.isfile(os.path.join(out, "analysis_audit.json")))
            self.assertIn("Bounded analyst answer",
                          substantive.get("analyst_summary") or "")
            review = open(os.path.join(out, "review.md"), encoding="utf-8").read()
            self.assertIn("Scope note", review)
            self.assertIn("Case requirements compliance", review)
            problems, _ = slr.validate_run(tmp, os.path.join(out, "result.json"))
            self.assertEqual(problems, [])
            # deterministic with the same overlay
            out2 = os.path.join(tmp, "out2")
            slr.run_pipeline(tmp, out2, run_at="2026-01-01", analysis=analysis)
            self.assertEqual(
                open(os.path.join(out, "result.json"), encoding="utf-8").read(),
                open(os.path.join(out2, "result.json"), encoding="utf-8").read())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_overlay_rejects_bad_evidence_and_unknown_record(self):
        tmp = tempfile.mkdtemp()
        try:
            self._case(tmp)
            analysis = {
                "claims": [
                    {"type": "finding", "statement": "Bad quote claim.",
                     "evidence": [{"pointer": "/records/0/abstract",
                                   "excerpt": "this text is not in the abstract"}]},
                    {"type": "finding", "statement": "Unknown record claim.",
                     "support": ["R999"],
                     "evidence": [{"pointer": "/records/0/abstract",
                                   "excerpt": "adults"}]},
                ],
                "adjudications": [{"record_id": "R999", "decision": "exclude",
                                   "reason": "x",
                                   "evidence": [{"pointer": "/records/0/abstract",
                                                 "excerpt": "adults"}]}],
                "proposals": [{"statement": "Proposal without constraints."}],
            }
            out = os.path.join(tmp, "out")
            payload = slr.run_pipeline(tmp, out, run_at="2026-01-01", analysis=analysis)
            audit = payload["substantive"]["analysis_audit"]
            self.assertEqual(audit["accepted"]["claims"], 0)
            self.assertEqual(len([r for r in audit["rejected"]
                                  if r["kind"] == "claim"]), 2)
            self.assertEqual(len([r for r in audit["rejected"]
                                  if r["kind"] == "adjudication"]), 1)
            # proposal accepted with a noted bounded default
            self.assertEqual(audit["accepted"]["proposals"], 1)
            self.assertTrue(audit["notes"])
            self.assertTrue(all(p["constraints"] for p in
                                payload["substantive"]["proposal"]["bounded_proposals"]))
            problems, _ = slr.validate_run(tmp, os.path.join(out, "result.json"))
            self.assertEqual(problems, [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_extra_fields_fill_unmapped_or_allowed_only(self):
        tmp = tempfile.mkdtemp()
        try:
            records = [fx.record(1)]
            case = copy.deepcopy(fx.base_case(records))
            case["output_contract"]["fields"]["custom_note"] = "string"
            case["output_contract"]["required"].append("custom_note")
            fx.write_case(tmp, case, fx.materials_for(records))
            analysis = {"extra_fields": {"custom_note": "case-specific grounded note",
                                          "undeclared_extra": "should be dropped"}}
            out = os.path.join(tmp, "out")
            payload = slr.run_pipeline(tmp, out, run_at="2026-01-01", analysis=analysis)
            result = payload["result"]
            self.assertEqual(result.get("custom_note"),
                             "case-specific grounded note")
            self.assertNotIn("undeclared_extra", result)
            audit = payload["substantive"]["analysis_audit"]
            self.assertTrue(any(r.get("field") == "undeclared_extra"
                                for r in audit["rejected"]))
            problems, _ = slr.validate_run(tmp, os.path.join(out, "result.json"))
            self.assertEqual(problems, [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class ContractAliasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.mkdtemp(prefix="slr-alias-")
        cls.payload = slr.run_pipeline(EXAMPLE, cls.out, run_at="2026-01-01")
        cls.sub = cls.payload["substantive"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.out, ignore_errors=True)

    def test_alias_mapping(self):
        for field, declared in (("search_query", "string"),
                                ("inclusion_criteria", "array"),
                                ("conflict_matrix", "array"),
                                ("constraints", "array"),
                                ("case_requirements", "array"),
                                ("change_log", "object")):
            value, note = slr.map_field(field, self.sub, declared)
            self.assertIsNotNone(value, (field, note))
            if declared == "array":
                self.assertIsInstance(value, list, field)
            if field == "search_query":
                self.assertIn("TITLE-ABS-KEY", value)
        constraints, _ = slr.map_field("constraints", self.sub, "array")
        self.assertTrue(all(isinstance(c, str) for c in constraints))

    def test_evaluate_result_checklist_clean(self):
        sys.path.insert(0, SCRIPTS)
        import evaluate_result
        report = evaluate_result.evaluate(self.out, EXAMPLE)
        self.assertEqual(report["failed_checks"], [], report["checks"])
        self.assertEqual(report["passed"], report["total"])
        self.assertGreaterEqual(report["total"], 17)


class ResourceGuardTests(unittest.TestCase):
    def test_large_corpus_time_and_memory(self):
        tmp = tempfile.mkdtemp()
        try:
            records = []
            for i in range(1, 301):
                rec = fx.record(i, direction=("decrease", "null", "increase")[i % 3])
                rec.pop("file", None)
                rec["full_text"] = rec["abstract"]
                records.append(rec)
            case = fx.base_case(records)
            fx.write_case(tmp, case, {})
            start = time.time()
            payload = slr.run_pipeline(tmp, os.path.join(tmp, "out"), run_at="2026-01-01")
            elapsed = time.time() - start
            peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)
            self.assertEqual(payload["substantive"]["prisma"]["included"], 300)
            self.assertLess(elapsed, 20.0, "300-record run took %.1fs" % elapsed)
            self.assertLess(peak_mb, 200.0, "peak RSS %.0f MB" % peak_mb)
        finally:
            shutil.rmtree(tmp)


class CliTests(unittest.TestCase):
    def test_cli_prepare_finalize_validate(self):
        tmp = tempfile.mkdtemp()
        try:
            work = os.path.join(tmp, "work")
            out = os.path.join(tmp, "out")
            env = dict(os.environ, PYTHONPATH=SCRIPTS, PYTHONIOENCODING="utf-8")
            run = lambda args: subprocess.run(  # noqa: E731
                [sys.executable, os.path.join(SCRIPTS, "slr.py")] + args,
                capture_output=True, text=True, env=env, timeout=120)
            prepared = run(["prepare", "--input", EXAMPLE, "--out-dir", work,
                            "--run-at", "2026-01-01"])
            self.assertEqual(prepared.returncode, 0, prepared.stderr)
            self.assertTrue(os.path.isfile(os.path.join(work, "protocol.json")))
            self.assertTrue(os.path.isfile(os.path.join(work, "screening_workbook.json")))
            finalized = run(["finalize", "--input", EXAMPLE, "--out-dir", out,
                             "--run-at", "2026-01-01"])
            self.assertEqual(finalized.returncode, 0, finalized.stderr)
            validated = run(["validate", "--input", EXAMPLE,
                             "--result", os.path.join(out, "result.json")])
            self.assertEqual(validated.returncode, 0, validated.stdout)
            # locate an exact quote from a supplied material file
            quote = "HbA1c decreased significantly in the intermittent fasting group"
            located = run(["locate", "--input", EXAMPLE, "--find", quote])
            self.assertEqual(located.returncode, 0, located.stderr)
            matches = json.loads(located.stdout)["matches"]
            self.assertTrue(any(m.get("path") and m.get("line") for m in matches))
            self.assertTrue(any(m.get("pointer") for m in matches))
            # check-analysis accepts a valid overlay
            analysis_path = os.path.join(tmp, "analysis.json")
            with open(analysis_path, "w", encoding="utf-8") as handle:
                json.dump({"claims": [{
                    "type": "finding", "statement": "quote linked",
                    "evidence": [{"pointer": "/records/0/abstract",
                                  "excerpt": "We randomised 120 adults"}]}]}, handle)
            checked = run(["check-analysis", "--input", EXAMPLE,
                           "--analysis", analysis_path])
            self.assertEqual(checked.returncode, 0, checked.stderr)
            self.assertTrue(json.loads(checked.stdout)["ok"])
        finally:
            shutil.rmtree(tmp)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    run_matrix = "--no-matrix" not in argv
    argv = [a for a in argv if a != "--no-matrix"]
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    matrix_failed = 0
    if run_matrix:
        print("\n== synthetic case-shape matrix ==")
        matrix_failed = matrix.main(["-v"])
    ok = result.wasSuccessful() and not matrix_failed
    print("\nRESULT: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
