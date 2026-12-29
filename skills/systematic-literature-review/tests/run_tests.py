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

    def test_null_outcome_not_promoted_by_secondary_metric(self):
        self.assertEqual(slr.classify_direction(
            "decreased training time but did not significantly change forecast error (RMSE)"),
            "no_significant_difference")

    def test_confidence_level_is_not_an_effect_measure(self):
        built = core.make_record("/nonexistent", 0, "/records/0",
                                 {"title": "Solar benchmark", "abstract":
                                  "RMSE was 1.24 (95% CI 1.05 to 1.43)."})
        fields = slr.extract_record(built, [], slr.DEFAULT_POLICY)
        raws = [item["raw"] for item in fields["effect_measures"]["value"]]
        self.assertNotIn("95%", raws)


class DedupAndLinkTests(unittest.TestCase):
    def test_conflicting_dois_not_collapsed_by_title_year(self):
        tmp = tempfile.mkdtemp()
        try:
            recs = []
            for i in (1, 2):
                rec = fx.record(i, doi="10.1000/solar.%d" % i)
                rec["title"] = "Same benchmark title"
                rec["year"] = 2022
                rec.pop("file")
                rec["full_text"] = rec["abstract"]
                recs.append(rec)
            payload = slr.run_pipeline(fx.write_case(tmp, fx.base_case(recs), {}),
                                       os.path.join(tmp, "out"), run_at="2026-01-01")
            prisma = payload["substantive"]["prisma"]
            self.assertEqual(prisma["duplicates_removed"], 0)
            self.assertEqual(prisma["included"], 2)
            self.assertEqual(payload["substantive"]["included_records"],
                             ["R001", "R002"])
        finally:
            shutil.rmtree(tmp)

    def test_reordered_materials_are_not_matched_by_position(self):
        tmp = tempfile.mkdtemp()
        try:
            r1 = fx.record(1)
            r2 = fx.record(2, direction="null")
            r1.pop("file")
            r2.pop("file")
            r1["title"] = "Alpha solar benchmark"
            r2["title"] = "Beta wind benchmark"
            case = fx.base_case([r1, r2])
            case["materials"] = ["materials/beta.md", "materials/alpha.md"]
            materials = {
                "materials/alpha.md": fx.material_text(r1),
                "materials/beta.md": fx.material_text(r2),
            }
            payload = slr.run_pipeline(fx.write_case(tmp, case, materials),
                                       os.path.join(tmp, "out"), run_at="2026-01-01")
            matrix = {row["record_id"]: row for row in
                      payload["substantive"]["evidence_matrix"]}
            self.assertEqual(matrix["R001"]["material_path"], "materials/alpha.md")
            self.assertEqual(matrix["R002"]["material_path"], "materials/beta.md")
        finally:
            shutil.rmtree(tmp)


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
