#!/usr/bin/env python3
"""Self-tests for the federated evidence ledger Skill.

Run from the package root:
    python3 tests/run_tests.py

Every fixture is synthetic. The tests use only the standard library and a
temporary output directory; no network access or credentials are required.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import fedlib  # noqa: E402
import federated_search  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures")


def load(name):
    with open(os.path.join(FIXTURES, name), "r", encoding="utf-8") as f:
        return json.load(f)


class BaseCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fedlib-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_case(self, name, subdir="out"):
        case = load(name)
        out = os.path.join(self.tmp, subdir)
        outcome = fedlib.run_pipeline(case, out)
        with open(os.path.join(out, "substantive_result.json"), encoding="utf-8") as f:
            substantive = json.load(f)
        with open(os.path.join(out, "result.json"), encoding="utf-8") as f:
            result = json.load(f)
        return case, out, substantive, result, outcome

    def run_case_object(self, case, subdir="out-obj"):
        """Run an inline case dict (no fixture file) through the pipeline."""
        out = os.path.join(self.tmp, subdir)
        fedlib.run_pipeline(case, out)
        with open(os.path.join(out, "substantive_result.json"), encoding="utf-8") as f:
            substantive = json.load(f)
        with open(os.path.join(out, "result.json"), encoding="utf-8") as f:
            result = json.load(f)
        with open(os.path.join(out, "screening.json"), encoding="utf-8") as f:
            screening = json.load(f)
        return out, substantive, result, screening

    @staticmethod
    def pair(substantive, a, b):
        for p in substantive["deduplication"]["pair_reports"]:
            if {p["record_a"], p["record_b"]} == {a, b}:
                return p
        return None

    @staticmethod
    def cluster_for(substantive, record_id):
        for c in substantive["cluster_details"]:
            if record_id in c["member_record_ids"]:
                return c
        return None


class TestDuplicatesAndMerge(BaseCase):
    def test_exact_doi_duplicate_auto_merges(self):
        _, _, s, _, _ = self.run_case("duplicates.json")
        p = self.pair(s, "r0001", "r0006")
        self.assertIsNotNone(p)
        self.assertEqual(p["decision"], "auto_merge")
        self.assertEqual(p["rule"], "shared_persistent_identifier")
        c = self.cluster_for(s, "r0001")
        self.assertEqual(c["decision"], "auto_merge")
        self.assertEqual(set(c["source_ids"]), {"crossref", "europe_pmc"})
        self.assertEqual(c["identifiers"]["doi"]["values"][0]["value"],
                         "10.9999/syn.2020.001")

    def test_doi_conflict_is_not_merged(self):
        _, _, s, _, _ = self.run_case("duplicates.json")
        p = self.pair(s, "r0002", "r0007")
        self.assertIsNotNone(p)
        self.assertEqual(p["decision"], "manual_review")
        self.assertEqual(p["rule"], "identifier_conflict")
        self.assertNotEqual(self.cluster_for(s, "r0002")["cluster_id"],
                            self.cluster_for(s, "r0007")["cluster_id"])
        self.assertTrue(p["identifier_conflicts"])

    def test_fuzzy_probable_duplicate_goes_to_manual_review(self):
        _, _, s, _, _ = self.run_case("duplicates.json")
        p = self.pair(s, "r0003", "r0008")
        self.assertIsNotNone(p)
        self.assertEqual(p["decision"], "manual_review")
        self.assertEqual(p["rule"], "fuzzy_probable_duplicate")
        self.assertGreaterEqual(p["components"]["title"], 0.9)
        self.assertGreaterEqual(p["components"]["author_overlap"], 0.5)
        self.assertEqual(p["components"]["year_diff"], 1)
        self.assertNotEqual(self.cluster_for(s, "r0003")["cluster_id"],
                            self.cluster_for(s, "r0008")["cluster_id"])

    def test_similar_title_only_never_auto_merges(self):
        _, _, s, _, _ = self.run_case("duplicates.json")
        p = self.pair(s, "r0003", "r0004")
        self.assertIsNotNone(p)
        self.assertNotEqual(p["decision"], "auto_merge")
        self.assertEqual(p["decision"], "distinct")
        self.assertEqual(p["components"]["author_overlap"], 0.0)
        self.assertIn("disjoint", p["rule"])

    def test_metadata_conflict_keeps_winner_and_alternatives(self):
        _, _, s, _, _ = self.run_case("duplicates.json")
        c = self.cluster_for(s, "r0005")
        self.assertEqual(c["decision"], "auto_merge")
        for field in ("year", "venue", "abstract"):
            self.assertEqual(c["fields"][field]["state"], "conflicting")
            self.assertIsNotNone(c["fields"][field]["winner"])
            self.assertTrue(c["fields"][field]["alternatives"])
            self.assertIn("majority", c["fields"][field]["rule"])

    def test_retraction_and_version_relations_remain_visible(self):
        _, _, s, _, _ = self.run_case("duplicates.json")
        c = self.cluster_for(s, "r0011")
        kinds = {r["kind"] for r in c["relations"]}
        self.assertIn("retraction", kinds)
        self.assertIn("update_to", kinds)
        self.assertTrue(any("retraction" in f for f in c["flags"]))


class TestNormalizationAndCoverage(BaseCase):
    def test_missing_unknown_and_not_applicable_are_distinct(self):
        _, _, s, _, _ = self.run_case("duplicates.json")
        r12 = next(r for r in s["source_records"] if r["record_id"] == "r0012")
        r13 = next(r for r in s["source_records"] if r["record_id"] == "r0013")
        self.assertEqual(r12["field_states"]["year"], "missing")
        self.assertEqual(r12["field_states"]["venue"], "missing")
        self.assertEqual(r12["field_states"]["pmid"], "not_applicable")
        self.assertEqual(r13["field_states"]["year"], "unknown")
        self.assertEqual(r13["field_states"]["venue"], "unknown")
        self.assertIsNone(r13["year"])
        self.assertIsNone(r13["venue"])

    def test_unique_to_source_and_overlap_matrix(self):
        _, _, s, _, _ = self.run_case("duplicates.json")
        cov = s["coverage"]
        self.assertTrue(cov["unique_to_source"]["publisher_response"])
        self.assertTrue(cov["unique_to_source"]["reference_graph"])
        matrix = cov["overlap_matrix"]
        self.assertGreaterEqual(matrix["crossref"]["europe_pmc"], 2)
        self.assertEqual(matrix["publisher_response"]["crossref"], 0)
        self.assertIn("not global recall", cov["scope_statement"])

    def test_query_plans_are_source_specific(self):
        _, out, _, _, _ = self.run_case("duplicates.json")
        with open(os.path.join(out, "query_plans.json"), encoding="utf-8") as f:
            plans = json.load(f)
        by_source = {p["source_id"]: p for p in plans["plans"]}
        self.assertIn("query.bibliographic", by_source["crossref"]["query_expression"])
        self.assertIn("TITLE_ABS", by_source["europe_pmc"]["query_expression"])
        self.assertIn("q=", by_source["publisher_response"]["query_expression"])
        self.assertEqual(by_source["reference_graph"]["mode"], "reference")
        expressions = [p["query_expression"] for p in plans["plans"]
                       if p["query_expression"]]
        self.assertEqual(len(expressions), len(set(expressions)))

    def test_coverage_has_no_global_recall_claim(self):
        _, _, s, _, _ = self.run_case("duplicates.json")
        text = json.dumps(s).lower()
        self.assertIn("not global recall", text)
        for phrase in ("complete global coverage", "all publications in",
                       "we found every paper"):
            self.assertNotIn(phrase, text)

    def test_non_latin_title_and_author_survive_normalization(self):
        source = {
            "source_id": "local_import", "kind": "local",
            "capabilities": {"fields": ["title", "authors", "year"]},
            "priority_rank": 0,
        }
        rec = fedlib.normalize_record(
            {"title": "合成催化剂循环稳定性", "authors": ["刘示例"], "year": 2024},
            source, 0, "/records/0")
        self.assertIn("合成催化剂", rec["title_normalized"])
        self.assertTrue(rec["author_keys"])

    def test_fuzzy_candidate_block_survives_small_title_edit(self):
        source = {
            "source_id": "local_import", "kind": "local",
            "capabilities": {"fields": ["title", "authors", "year"]},
            "priority_rank": 0,
        }
        a = fedlib.normalize_record(
            {"title": "Synthetic adaptive catalyst cycling stability",
             "authors": ["A Example"], "year": 2024}, source, 0, "/records/0")
        b = fedlib.normalize_record(
            {"title": "Synthetic adaptive catalyst long term cycling stability",
             "authors": ["A Example"], "year": 2024}, source, 1, "/records/1")
        pairs, truncated = fedlib.candidate_pairs([a, b])
        self.assertFalse(truncated)
        self.assertIn((0, 1), pairs)


class TestFailureAndStates(BaseCase):
    def test_partial_source_failure_preserves_successful_records(self):
        _, out, s, result, _ = self.run_case("failure.json")
        self.assertEqual(s["status"], "partial")
        self.assertEqual(result["status"], "partial")
        self.assertEqual(s["counts"]["source_records"], 2)
        self.assertEqual(s["counts"]["clusters"], 1)
        gap_sources = {g["source_id"] for g in s["coverage"]["gaps"]
                       if g["type"] == "source_failure"}
        self.assertEqual(gap_sources, {"europe_pmc", "publisher_response"})
        issue_types = {i["type"] for i in s["run_issues"]}
        self.assertIn("source_failed", issue_types)
        self.assertTrue(any("retry" in g["action"].lower()
                            for g in s["coverage"]["gaps"]))
        with open(os.path.join(out, "result.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["case_id"], "synthetic-failure-001")

    def test_incremental_import_batches_and_merge(self):
        _, _, s, _, _ = self.run_case("incremental.json")
        self.assertEqual(s["imports"]["total_batches"], 2)
        self.assertEqual([b["batch_id"] for b in s["imports"]["batches"]],
                         ["batch-1", "batch-2"])
        self.assertEqual(s["counts"]["clusters"], 2)
        merged = self.cluster_for(s, "r0001")
        self.assertEqual(set(merged["member_record_ids"]), {"r0001", "r0002"})
        self.assertEqual(merged["fields"]["abstract"]["state"], "present")
        self.assertEqual(merged["fields"]["abstract"]["winner"]["source_id"],
                         "local_import")

    def test_zero_results_are_honest(self):
        _, _, s, result, _ = self.run_case("zero.json")
        self.assertEqual(s["status"], "complete")
        self.assertEqual(s["counts"]["clusters"], 0)
        self.assertEqual(result["results"], [])
        self.assertTrue(result["uncertainty"]["zero_results"])
        self.assertTrue(any(g["type"] == "zero_records_in_snapshot"
                            for g in s["coverage"]["gaps"]))
        self.assertEqual(result["case_id"], "synthetic-zero-001")

    def test_malformed_records_are_retained(self):
        _, _, s, result, _ = self.run_case("malformed.json")
        self.assertEqual(s["counts"]["source_records"], 3)
        self.assertEqual(s["counts"]["malformed_records"], 2)
        self.assertEqual(s["status"], "partial")
        pointers = {r["source_pointer"] for r in s["source_records"]}
        self.assertIn("/sources/publisher_response/records/1", pointers)
        self.assertIn("/sources/publisher_response/records/2", pointers)
        self.assertTrue(all(r["raw_snippet"] for r in s["source_records"]))
        self.assertEqual(result["status"], "partial")


class TestDeterminismAndContracts(BaseCase):
    def test_repeated_run_is_byte_identical(self):
        case = load("duplicates.json")
        out1 = os.path.join(self.tmp, "a")
        out2 = os.path.join(self.tmp, "b")
        fedlib.run_pipeline(case, out1)
        fedlib.run_pipeline(json.loads(json.dumps(case)), out2)
        for name in ("result.json", "substantive_result.json",
                     "clusters.jsonl", "coverage_report.json",
                     "query_plans.json"):
            with open(os.path.join(out1, name), "rb") as f:
                a = f.read()
            with open(os.path.join(out2, name), "rb") as f:
                b = f.read()
            self.assertEqual(a, b, "%s is not deterministic" % name)

    def test_custom_contract_preserves_fields_and_flags_partial(self):
        _, _, s, result, _ = self.run_case("contract-custom.json")
        self.assertEqual(result["case_id"], "synthetic-contract-001")
        for field in ("case_id", "custom_metric", "narrative", "papers",
                      "source_coverage", "uncertainties", "run_status"):
            self.assertIn(field, result)
        self.assertIsInstance(result["papers"], list)
        self.assertIsInstance(result["papers"][0], dict)
        self.assertIn("title", result["papers"][0])
        self.assertIsInstance(result["source_coverage"], dict)
        self.assertIsInstance(result["source_coverage"]["crossref"], dict)
        self.assertEqual(result["source_coverage"]["europe_pmc"]["status"],
                         "not_supplied")
        self.assertEqual(result["run_status"], "partial")
        self.assertEqual(s["status"], "partial")

    def test_default_contract_has_status_evidence_uncertainty_changes(self):
        _, out, _, result, _ = self.run_case("incremental.json")
        for field in ("case_id", "status", "result", "evidence",
                      "uncertainty", "changes"):
            self.assertIn(field, result)
        with open(os.path.join(out, "contract_mapping.json"), encoding="utf-8") as f:
            mapping = json.load(f)
        self.assertEqual(mapping["mapping_status"], "absent")

    def test_validate_command_accepts_duplicates_result(self):
        case = load("duplicates.json")
        out = os.path.join(self.tmp, "validated")
        fedlib.run_pipeline(case, out)
        code = federated_search.main([
            "validate", "--case", os.path.join(FIXTURES, "duplicates.json"),
            "--result", os.path.join(out, "result.json")])
        self.assertEqual(code, 0)


def screening_case(case_id="synthetic-screening-001", question=None,
                   terms=("federated ledger screening",), records=None,
                   year_from=None, year_to=None, contract=None):
    """Build a minimal inline case for the screening layer."""
    case = {"case_id": case_id, "sources": {}}
    if question is not None:
        case["research_question"] = question
    if terms is not None:
        case["search_terms"] = list(terms)
    if year_from is not None:
        case["year_from"] = year_from
    if year_to is not None:
        case["year_to"] = year_to
    if contract is not None:
        case["output_contract"] = contract
    case["sources"]["crossref"] = {
        "status": "ok",
        "records": records if records is not None else [
            {"title": "Federated ledger screening of synthetic studies",
             "author": [{"family": "Screen", "given": "S."}],
             "issued": {"date-parts": [[2021]]},
             "container-title": ["Journal of Screening Fixtures"],
             "DOI": "10.9999/syn.scr.001"},
        ],
    }
    return case


class TestScreeningAndRanking(BaseCase):
    def test_policy_is_declared_and_weights_are_normalised(self):
        _, _, _, screening = self.run_case_object(screening_case())
        policy = screening["policy"]
        self.assertAlmostEqual(sum(policy["weights"].values()), 1.0, places=6)
        self.assertLess(policy["thresholds"]["borderline"],
                        policy["thresholds"]["include"])
        self.assertEqual(policy["critical_fields"],
                         ["title", "authors", "year", "doi", "venue"])
        self.assertEqual(screening["screening_version"],
                         fedlib.SCREENING_VERSION)
        self.assertTrue(screening["scope_statement"])

    def test_declared_terms_score_and_explain_each_decision(self):
        _, substantive, _, screening = self.run_case_object(screening_case())
        row = screening["ranking"]["ordered"][0]
        self.assertEqual(row["rank"], 1)
        self.assertEqual(row["screening_decision"], "include")
        self.assertGreaterEqual(row["score"], screening["policy"]["thresholds"]["include"])
        rel = screening["per_cluster"][row["cluster_id"]]
        self.assertTrue(rel["screening_rationale"])
        self.assertTrue(rel["matched_terms"])
        self.assertEqual(rel["matched_terms"][0]["field"], "title")
        self.assertIn("query_match", rel["components"])
        cluster = [c for c in substantive["cluster_details"]
                   if c["cluster_id"] == row["cluster_id"]][0]
        self.assertEqual(cluster["relevance"]["score"], row["score"])

    def test_ranked_order_is_score_descending_then_year(self):
        case = screening_case(records=[
            {"title": "Unrelated publication about mineralogy",
             "author": [{"family": "Other"}], "issued": {"date-parts": [[2020]]},
             "DOI": "10.9999/syn.scr.900"},
            {"title": "Federated ledger screening with matching terms",
             "author": [{"family": "Match"}], "issued": {"date-parts": [[2019]]},
             "DOI": "10.9999/syn.scr.901"},
            {"title": "Another federated ledger screening study",
             "author": [{"family": "Match"}], "issued": {"date-parts": [[2022]]},
             "DOI": "10.9999/syn.scr.902"},
        ])
        _, _, _, screening = self.run_case_object(case)
        ordered = screening["ranking"]["ordered"]
        scores = [row["score"] for row in ordered]
        self.assertEqual(scores, sorted(scores, reverse=True))
        included = [r for r in ordered if r["screening_decision"] == "include"]
        self.assertGreaterEqual(len(included), 2)
        # Same score resolves by descending year, then cluster_id.
        self.assertGreater(included[0]["year"], included[1]["year"])

    def test_excluded_clusters_are_retained_with_a_reason(self):
        case = screening_case(records=[
            {"title": "Federated ledger screening of synthetic studies",
             "author": [{"family": "Screen"}], "issued": {"date-parts": [[2021]]},
             "DOI": "10.9999/syn.scr.001"},
            {"title": "Unrelated mineralogy of synthetic crystals",
             "author": [{"family": "Other"}], "issued": {"date-parts": [[2021]]},
             "DOI": "10.9999/syn.scr.002"},
        ])
        _, substantive, _, screening = self.run_case_object(case)
        self.assertEqual(len(substantive["cluster_details"]), 2)
        self.assertEqual(len(screening["per_cluster"]), 2)
        decisions = screening["decisions"]
        self.assertEqual(sum(decisions.values()), 2)
        excluded = screening["excluded_or_unscored"]
        self.assertEqual(len(excluded), decisions["exclude"] + decisions["unscored"])
        for item in excluded:
            self.assertTrue(item["retained"])
            self.assertTrue(item["reason"])

    def test_no_query_definition_is_unscored_not_invented(self):
        case = screening_case(question=None, terms=None)
        case.pop("research_question", None)
        _, _, _, screening = self.run_case_object(case)
        self.assertFalse(screening["query"]["defined"])
        self.assertEqual(screening["query"]["definition_source"], "absent")
        self.assertEqual(screening["decisions"]["unscored"],
                         len(screening["per_cluster"]))
        for rel in screening["per_cluster"].values():
            self.assertIsNone(rel["score"])
            self.assertEqual(rel["screening_reason"], "no_query_definition")
        self.assertEqual(screening["ranking"]["ordered"], [])

    def test_zero_hit_term_is_reported_as_an_omission(self):
        case = screening_case(terms=("federated ledger screening",
                                     "unobtainable quasispecies telemetry"))
        _, _, _, screening = self.run_case_object(case)
        zero = [row for row in screening["term_coverage"] if row["zero_hits"]]
        self.assertEqual([row["term"] for row in zero],
                         ["unobtainable quasispecies telemetry"])
        omissions = screening["omissions"]
        self.assertEqual([o["term"] for o in omissions
                          if o["type"] == "query_term_no_match"],
                         ["unobtainable quasispecies telemetry"])

    def test_all_terms_unmatched_reports_snapshot_gap_and_keeps_status(self):
        case = screening_case(terms=("unobtainable quasispecies telemetry",))
        _, substantive, _, screening = self.run_case_object(case)
        self.assertEqual(substantive["status"], "complete")
        types = {o["type"] for o in screening["omissions"]}
        self.assertIn("no_query_term_matched_snapshot", types)
        self.assertGreaterEqual(screening["decisions"]["exclude"], 1)

    def test_cjk_query_terms_match_by_character_bigrams(self):
        case = screening_case(
            question="哪些合成研究讨论联合检索的证据台账？",
            terms=("联合检索 证据台账",),
            records=[{"title": "合成研究的联合检索与证据台账方法",
                      "author": [{"family": "Zhao"}],
                      "issued": {"date-parts": [[2022]]},
                      "DOI": "10.9999/syn.scr.cjk"}],
        )
        _, _, _, screening = self.run_case_object(case)
        rel = list(screening["per_cluster"].values())[0]
        self.assertTrue(rel["matched_terms"])
        self.assertIsNotNone(rel["score"])
        self.assertIn(rel["screening_decision"], ("include", "borderline"))

    def test_title_hit_outweighs_abstract_hit(self):
        abstract = "Federated ledger screening is discussed in this synthetic abstract."
        case = screening_case(records=[
            {"title": "Federated ledger screening in the title",
             "author": [{"family": "Title"}], "issued": {"date-parts": [[2021]]},
             "DOI": "10.9999/syn.scr.t01"},
            {"title": "Synthetic study without the phrase",
             "abstract": abstract, "author": [{"family": "Abstract"}],
             "issued": {"date-parts": [[2021]]}, "DOI": "10.9999/syn.scr.a01"},
        ])
        _, _, _, screening = self.run_case_object(case)
        by_field = {}
        for rel in screening["per_cluster"].values():
            field = rel["matched_terms"][0]["field"] if rel["matched_terms"] else None
            if field:
                by_field[field] = rel["components"]["query_match"]
        self.assertIn("title", by_field)
        self.assertIn("abstract", by_field)
        self.assertGreater(by_field["title"], by_field["abstract"])

    def test_recency_component_only_applies_with_a_declared_window(self):
        without = screening_case()
        _, _, _, screening_a = self.run_case_object(without, subdir="no-window")
        rel_a = list(screening_a["per_cluster"].values())[0]
        self.assertFalse(rel_a["recency"]["applicable"])
        self.assertNotIn("recency", rel_a["applied_weights"])
        with_window = screening_case(year_from=2019, year_to=2024)
        _, _, _, screening_b = self.run_case_object(with_window, subdir="window")
        rel_b = list(screening_b["per_cluster"].values())[0]
        self.assertTrue(rel_b["recency"]["applicable"])
        self.assertIn("recency", rel_b["applied_weights"])
        self.assertAlmostEqual(sum(rel_b["applied_weights"].values()), 1.0, places=4)

    def test_malformed_cluster_is_unscored_and_flagged_for_review(self):
        case = screening_case(records=[
            {"title": "Federated ledger screening of synthetic studies",
             "author": [{"family": "Screen"}], "issued": {"date-parts": [[2021]]},
             "DOI": "10.9999/syn.scr.001"},
            {"note": "record with no bibliographic fields at all"},
        ])
        _, substantive, _, screening = self.run_case_object(case)
        self.assertEqual(substantive["counts"]["malformed_records"], 1)
        malformed = [cid for cid, rel in screening["per_cluster"].items()
                     if rel["screening_reason"] == "no_indexable_text"]
        self.assertEqual(len(malformed), 1)
        rel = screening["per_cluster"][malformed[0]]
        self.assertEqual(rel["screening_decision"], "unscored")
        self.assertTrue(rel["human_review_required"])

    def test_screening_evidence_pointers_resolve_to_source_rows(self):
        _, substantive, _, screening = self.run_case_object(screening_case())
        pointers = {r["source_pointer"] for r in substantive["source_records"]}
        evidence = [e for rel in screening["per_cluster"].values()
                    for e in rel["term_evidence"]]
        self.assertTrue(evidence)
        for item in evidence:
            self.assertIn(item["pointer"], pointers)
            self.assertTrue(item["excerpt"])

    def test_screening_evidence_and_uncertainty_reach_the_default_result(self):
        _, _, result, screening = self.run_case_object(screening_case())
        kinds = {item.get("kind") for item in result["evidence"]}
        self.assertIn("screening_decision", kinds)
        self.assertIn("screening", result["uncertainty"])
        self.assertIn("query_term_omissions", result["uncertainty"])
        self.assertIn("ranked_candidates", result["result"])
        self.assertEqual(result["result"]["screening"]["decisions"],
                         screening["decisions"])

    def test_clusters_jsonl_carries_the_same_relevance_records(self):
        out, substantive, _, screening = self.run_case_object(screening_case())
        with open(os.path.join(out, "clusters.jsonl"), encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual(len(rows), len(substantive["cluster_details"]))
        for row in rows:
            self.assertIn("relevance", row)
            self.assertEqual(row["relevance"]["screening_version"],
                             fedlib.SCREENING_VERSION)
            self.assertEqual(row["relevance"]["score"],
                             screening["per_cluster"][row["cluster_id"]]["score"])

    def test_screening_evidence_rows_helper_is_reusable(self):
        _, substantive, _, screening = self.run_case_object(screening_case())
        rows = fedlib.relevance.screening_evidence_rows(
            screening, substantive["clusters"])
        self.assertTrue(rows)
        kinds = {row["kind"] for row in rows}
        self.assertEqual(kinds, {"screening_decision"})
        cluster_ids = {c["cluster_id"] for c in substantive["clusters"]}
        for row in rows:
            self.assertIn(row["cluster_id"], cluster_ids)
            self.assertEqual(row["policy_version"], fedlib.SCREENING_VERSION)
            self.assertIn(row["screening_decision"],
                          ("include", "borderline", "exclude", "unscored"))

    def test_contract_item_schema_keeps_relevance_when_extras_allowed(self):
        contract = {
            "type": "object",
            "properties": {
                "case_id": {"type": "string"},
                "papers": {"type": "array", "items": {
                    "type": "object",
                    "properties": {"title": {"type": "string"},
                                   "doi": {"type": "string"}}}},
            },
            "required": ["case_id", "papers"],
        }
        _, _, result, _ = self.run_case_object(
            screening_case(contract=contract), subdir="contract-open")
        self.assertIn("relevance", result["papers"][0])
        self.assertIsNotNone(result["papers"][0]["relevance"]["screening_decision"])

    def test_contract_item_schema_can_forbid_supplementary_keys(self):
        contract = {
            "type": "object",
            "properties": {
                "case_id": {"type": "string"},
                "papers": {"type": "array", "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {"title": {"type": "string"},
                                   "doi": {"type": "string"}}}},
            },
            "required": ["case_id", "papers"],
        }
        _, _, result, _ = self.run_case_object(
            screening_case(contract=contract), subdir="contract-closed")
        self.assertNotIn("relevance", result["papers"][0])

    def test_declared_field_name_maps_to_screening_semantics(self):
        contract = {
            "type": "object",
            "properties": {"case_id": {"type": "string"},
                           "ranking": {"type": "array"},
                           "screening_rationale": {"type": "object"}},
            "required": ["case_id", "ranking", "screening_rationale"],
        }
        _, _, result, screening = self.run_case_object(
            screening_case(contract=contract), subdir="contract-named")
        self.assertIsInstance(result["ranking"], list)
        self.assertEqual(result["ranking"][0]["cluster_id"],
                         screening["ranking"]["ordered"][0]["cluster_id"])
        self.assertEqual(result["screening_rationale"]["screening_version"],
                         fedlib.SCREENING_VERSION)

    def test_screening_output_is_byte_deterministic(self):
        case = screening_case()
        out_a, _, _, _ = self.run_case_object(case, subdir="det-a")
        out_b, _, _, _ = self.run_case_object(json.loads(json.dumps(case)),
                                              subdir="det-b")
        for name in ("screening.json", "result.json",
                     "substantive_result.json", "clusters.jsonl"):
            with open(os.path.join(out_a, name), "rb") as fh:
                first = fh.read()
            with open(os.path.join(out_b, name), "rb") as fh:
                second = fh.read()
            self.assertEqual(first, second, name)

    def test_screening_artifact_matches_the_run_manifest(self):
        out, _, _, screening = self.run_case_object(screening_case())
        with open(os.path.join(out, "screening.json"), "rb") as fh:
            on_disk = json.loads(fh.read().decode("utf-8"))
        self.assertEqual(on_disk, screening)
        with open(os.path.join(out, "run_manifest.json"), encoding="utf-8") as fh:
            manifest = json.load(fh)
        self.assertIn("screening.json", manifest["artifacts"])
        self.assertEqual(manifest["screening_version"],
                         fedlib.SCREENING_VERSION)
        self.assertEqual(manifest["screening_counts"], screening["decisions"])

    def test_supplied_source_queries_become_the_screen_terms(self):
        case = {
            "case_id": "synthetic-screening-queries-001",
            "research_question": "Which synthetic supplied-query records match?",
            "sources": {
                "crossref": {
                    "status": "ok",
                    "queries": [{"query": 'query.bibliographic="screening basis" '
                                        'AND "federated ledger"', "page": 1}],
                    "records": [{
                        "title": "A federated ledger with an auditable screening basis",
                        "author": [{"family": "Query"}],
                        "issued": {"date-parts": [[2021]]},
                        "DOI": "10.9999/syn.scr.q01"}],
                },
            },
        }
        _, _, _, screening = self.run_case_object(case, subdir="supplied-queries")
        self.assertEqual(screening["query"]["definition_source"],
                         "source_supplied_queries")
        self.assertEqual(screening["query"]["definition_strength"],
                         "declared_queries")
        self.assertEqual(screening["query"]["terms"],
                         ["screening basis", "federated ledger"])
        rel = list(screening["per_cluster"].values())[0]
        self.assertEqual(rel["screening_decision"], "include")
        self.assertEqual({m["term"] for m in rel["matched_terms"]},
                         {"screening basis", "federated ledger"})

    def test_case_declared_terms_win_over_supplied_queries(self):
        case = screening_case()
        case["sources"]["crossref"]["queries"] = [
            {"query": 'TITLE_ABS:"other phrase"'}]
        _, _, _, screening = self.run_case_object(case, subdir="declared-wins")
        self.assertEqual(screening["query"]["definition_source"],
                         "case.search_terms")
        self.assertEqual(screening["query"]["terms"],
                         ["federated ledger screening"])

    def test_package_ships_no_platform_rejected_resource_type(self):
        """Guard the precheck failure that rejected a previous package."""
        rejected = (".jsonl", ".ndjson", ".sha256")
        offenders = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames if d not in {".git", "__pycache__"}]
            for name in filenames:
                if name.lower().endswith(rejected):
                    offenders.append(os.path.join(dirpath, name))
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
