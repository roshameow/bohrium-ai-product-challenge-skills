import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import audit_package  # noqa: E402
import query_terms  # noqa: E402
import terminology_pipeline  # noqa: E402


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


class PipelineTest(unittest.TestCase):
    def test_declared_counts_and_ids(self):
        expected = {
            "C01": {"collected": 6, "pending": 1, "deprecations": 3, "ambiguities": 6, "ids": {"PM-GAS-001", "PM-GAS-002", "PM-GAS-003", "PM-GAS-004", "PM-GAS-005", "PM-GAS-006"}},
            "C02": {"collected": 6, "pending": 0, "deprecations": 0, "ambiguities": 6, "ids": {"PM-GAS-001", "PM-GAS-002", "PM-GAS-003", "PM-GAS-004", "PM-GAS-009", "PM-GAS-010"}},
            "C03": {"collected": 7, "pending": 1, "deprecations": 3, "ambiguities": 6, "ids": {"PM-GAS-001", "PM-GAS-002", "PM-GAS-003", "PM-GAS-004", "PM-GAS-005", "PM-GAS-006", "PM-GAS-007"}},
        }
        for case, spec in expected.items():
            terms_doc = load(ROOT / f"results/{case}/terms.json")
            terms = terms_doc["terms"]
            pending_doc = load(ROOT / f"results/{case}/pending.json")
            self.assertEqual(len(terms), spec["collected"], case)
            self.assertEqual(len(pending_doc["terms"]), spec["pending"], case)
            self.assertEqual({term["term_id"] for term in terms}, spec["ids"], case)
            self.assertEqual(len(pending_doc["source_gaps"]), 1, case)
            self.assertEqual(pending_doc["source_gaps"][0]["source_id"], "SRC-CN-JIA-2019", case)
            self.assertEqual(len(terms_doc["deprecations"]), spec["deprecations"], case)
            self.assertEqual(len(terms_doc["ambiguities"]), spec["ambiguities"], case)

    def test_regeneration_matches_committed_results(self):
        for case in ["C01", "C02", "C03"]:
            with tempfile.TemporaryDirectory() as td:
                subprocess.run(
                    [sys.executable, str(ROOT / "scripts/terminology_pipeline.py"),
                     str(ROOT / f"public-cases/{case}/input.json"), "--out", td],
                    check=True, capture_output=True, text=True,
                )
                for name in ["terms.json", "pending.json", "sources.json", "evidence.json", "changes.json", "index.json"]:
                    self.assertEqual(load(Path(td) / name), load(ROOT / f"results/{case}/{name}"), f"{case}/{name}")
                self.assertEqual(
                    (Path(td) / "summary.md").read_text(encoding="utf-8"),
                    (ROOT / f"results/{case}/summary.md").read_text(encoding="utf-8"),
                    f"{case}/summary.md",
                )

    def test_concept_boundaries_are_not_flattened(self):
        catalog = load(ROOT / "config/term-catalog.json")
        by_id = {term["term_id"]: term for term in catalog["terms"]}
        self.assertEqual(by_id["PM-GAS-004"]["en"], "pore volume")
        self.assertEqual(by_id["PM-GAS-008"]["en"], "porosity")
        self.assertNotIn("porosity", [value.lower() for value in by_id["PM-GAS-004"]["aliases"]["en"]])
        self.assertNotIn("BET surface area", by_id["PM-GAS-010"]["aliases"]["en"])
        self.assertNotIn("specific surface area", by_id["PM-GAS-005"]["aliases"]["en"])
        self.assertNotIn("adsorption isotherm", by_id["PM-GAS-006"]["aliases"]["en"])
        self.assertIn("PM-GAS-009", by_id["PM-GAS-006"]["usage_boundary"])
        self.assertIn("PM-GAS-006", by_id["PM-GAS-009"]["usage_boundary"])
        for tid in ["PM-GAS-001", "PM-GAS-002", "PM-GAS-003"]:
            self.assertIn("约", by_id[tid]["usage_boundary"])
        self.assertIn("唯一", by_id["PM-GAS-007"]["usage_boundary"])
        owners = {}
        for term in catalog["terms"]:
            for value in [term["zh"], term["en"], *term["aliases"]["zh"], *term["aliases"]["en"]]:
                key = "".join(ch for ch in value.casefold() if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")
                if key in owners:
                    self.assertEqual(owners[key], term["term_id"], f"alias collision for {value}")
                owners[key] = term["term_id"]

    def test_source_work_deduplication_and_evidence_resolution(self):
        for case in ["C01", "C02", "C03"]:
            doc = load(ROOT / f"results/{case}/sources.json")
            work_ids = [source["work_id"] for source in doc["sources"]]
            self.assertEqual(len(work_ids), len(set(work_ids)), case)
            self.assertEqual(len(doc["works"]), len(doc["sources"]), case)
            self.assertTrue(any(alias["duplicate_source_id"] == "SRC-EN-IUPAC-2015-ALT" for alias in doc["source_aliases"]), case)
            canonical = {source["source_id"] for source in doc["sources"]}
            for item in load(ROOT / f"results/{case}/evidence.json")["evidence"]:
                self.assertIn(item["source_id"], canonical, case)
                self.assertTrue(item["quote"].strip(), case)
                self.assertTrue(item["locator"].strip(), case)

    def test_c03_change_request_coverage(self):
        doc = load(ROOT / "results/C03/changes.json")
        coverage = {item["request_id"]: item for item in doc["request_coverage"]}
        self.assertEqual(set(coverage), {f"CR-{i:02d}" for i in range(1, 7)})
        self.assertTrue(all(item["status"] == "resolved" for item in coverage.values()))
        changes = doc["changes"]
        self.assertTrue(any(c["action"] == "merge" and c["merged_into"] == "PM-GAS-006" for c in changes))
        self.assertTrue(any(c["action"] == "add" and c["term_id"] == "PM-GAS-007" for c in changes))
        self.assertTrue(any(c["action"] == "merge_source" for c in changes))
        self.assertTrue(any(c["action"] == "record_access_limit" for c in changes))
        pv = next(c for c in changes if c.get("term_id") == "PM-GAS-004" and c["action"] == "modify")
        self.assertEqual(pv["before"]["en"], "porosity")
        self.assertEqual(pv["after"]["en"], "pore volume")
        boundary_ids = {c["term_id"] for c in changes if "CR-04" in c.get("request_ids", [])}
        self.assertEqual(boundary_ids, {"PM-GAS-001", "PM-GAS-002", "PM-GAS-003"})

    def test_pending_states_are_honest(self):
        c01 = load(ROOT / "results/C01/pending.json")
        self.assertEqual(c01["terms"][0]["term_id"], "PENDING-HYST-001")
        self.assertEqual(c01["terms"][0]["status"], "pending")
        self.assertIn("personal note", c01["terms"][0]["status_reason"].lower())
        c03 = load(ROOT / "results/C03/pending.json")
        self.assertEqual(c03["terms"][0]["term_id"], "PENDING-BJH-PSD-001")
        self.assertIn("BJH", c03["terms"][0]["status_reason"])
        self.assertIn("no supplied excerpt", c03["terms"][0]["status_reason"])
        self.assertEqual(c03["source_gaps"][0]["access_status"], "access_failed")

    def test_manifest_and_package_audit(self):
        errors, counts, checks = audit_package.audit(ROOT)
        self.assertEqual(errors, [], "\n".join(errors))
        self.assertEqual(counts["C01"]["collected"], 6)
        self.assertEqual(counts["C02"]["collected"], 6)
        self.assertEqual(counts["C03"]["collected"], 7)
        self.assertEqual(counts["C01"]["deprecations"], 3)
        self.assertEqual(counts["C02"]["deprecations"], 0)
        self.assertEqual(counts["C03"]["ambiguities"], 6)
        self.assertIn("package audit passed", checks)

    def test_audit_detects_a_tampered_quote(self):
        with tempfile.TemporaryDirectory() as td:
            copy = Path(td) / "package"
            shutil.copytree(ROOT, copy)
            evidence_path = copy / "results/C01/evidence.json"
            evidence = load(evidence_path)
            evidence["evidence"][0]["quote"] = ""
            evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            errors, _, _ = audit_package.audit(copy)
            self.assertTrue(errors)
            self.assertTrue(any("empty quote" in error for error in errors))

    def test_audit_rejects_evidence_term_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            copy = Path(td) / "package"
            shutil.copytree(ROOT, copy)
            evidence_path = copy / "results/C01/evidence.json"
            evidence = load(evidence_path)
            evidence["evidence"][0]["term_id"] = "PM-GAS-002"
            evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            errors, _, _ = audit_package.audit(copy)
            self.assertTrue(any("term_id mismatch" in error for error in errors), errors)

    def test_audit_rejects_blank_collected_boundary_fields(self):
        for field in ["definition", "usage_boundary"]:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as td:
                copy = Path(td) / "package"
                shutil.copytree(ROOT, copy)
                terms_path = copy / "results/C01/terms.json"
                terms = load(terms_path)
                terms["terms"][0][field] = ""
                terms_path.write_text(json.dumps(terms, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                errors, _, _ = audit_package.audit(copy)
                self.assertTrue(any(f"blank {field}" in error for error in errors), errors)

    def test_offline_standard_library_only(self):
        for name in ["terminology_pipeline.py", "audit_case.py", "build_case.py", "maintain_case.py", "audit_package.py", "query_terms.py", "quality_report.py", "update_manifest.py"]:
            text = (ROOT / "scripts" / name).read_text(encoding="utf-8")
            for token in ["import requests", "import urllib", "import socket", "from urllib", "http://", "https://"]:
                self.assertNotIn(token, text, f"{name} contains network token {token}")

    def test_submission_and_github_url(self):
        github_url = (ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()[0]
        self.assertTrue(github_url.startswith("https://github.com/"))
        submission = (ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
        for heading in ["# 好任务", "# 好作品", "# 好效果"]:
            self.assertIn(heading, submission)
        for case in ["C01", "C02", "C03"]:
            fixture = load(ROOT / f"public-cases/{case}/input.json")
            self.assertFalse(fixture["fixture_is_organizer_material"])
            self.assertIn("not", fixture["fixture_notice"].lower())
            self.assertIn("organizer", fixture["fixture_notice"].lower())

    def test_unknown_build_topic_is_retained_as_pending(self):
        with tempfile.TemporaryDirectory() as td:
            case_dir = Path(td) / "C02"
            shutil.copytree(ROOT / "public-cases/C02", case_dir)
            brief_path = case_dir / "materials/brief.json"
            brief = load(brief_path)
            brief["concept_topics"].append("unknown-spectroscopy-concept")
            brief_path.write_text(json.dumps(brief, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            out = Path(td) / "out"
            subprocess.run([sys.executable, str(ROOT / "scripts/terminology_pipeline.py"), str(case_dir / "input.json"), "--out", str(out)], check=True)
            pending = load(out / "pending.json")["terms"]
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0]["topic"], "unknown-spectroscopy-concept")
            self.assertEqual(pending[0]["pending_kind"], "topic_not_in_frozen_catalog")

    def test_unmatched_legacy_row_is_not_dropped(self):
        with tempfile.TemporaryDirectory() as td:
            case_dir = Path(td) / "C01"
            shutil.copytree(ROOT / "public-cases/C01", case_dir)
            library_path = case_dir / "materials/existing-library.json"
            library = load(library_path)
            library["terms"].append({
                "term_id": "LEGACY-UNKNOWN-99", "zh": "未知术语", "en": "unknown term",
                "subfield": "孔容与表面积", "definition": "", "usage_boundary": "",
                "aliases": [], "evidence_ids": [], "status": "collected", "status_reason": "legacy",
            })
            library_path.write_text(json.dumps(library, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            out = Path(td) / "out"
            subprocess.run([sys.executable, str(ROOT / "scripts/terminology_pipeline.py"), str(case_dir / "input.json"), "--out", str(out)], check=True)
            pending_ids = {item["term_id"] for item in load(out / "pending.json")["terms"]}
            self.assertIn("PENDING-LEGACY-UNKNOWN-99", pending_ids)

    def test_domain_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            case_dir = Path(td) / "C02"
            shutil.copytree(ROOT / "public-cases/C02", case_dir)
            input_path = case_dir / "input.json"
            case = load(input_path)
            case["domain"] = "分子生物学"
            input_path.write_text(json.dumps(case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "scripts/terminology_pipeline.py"), str(input_path), "--out", str(Path(td) / "out")], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("domain does not match", proc.stderr)

    def test_nonempty_fabricated_quote_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            copy = Path(td) / "package"
            shutil.copytree(ROOT, copy)
            for relative in ["results/C01/evidence.json", "results/C01/raw/evidence.json"]:
                path = copy / relative
                doc = load(path)
                doc["evidence"][0]["quote"] = "FABRICATED NONEMPTY QUOTE"
                path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            errors, _, _ = audit_package.audit(copy)
            self.assertTrue(any("quote/locator differs" in error for error in errors), errors)

    def test_query_retrieves_alias_and_evidence(self):
        matches = query_terms.search(ROOT / "results/C03", "迟滞环", exact=True)
        self.assertEqual([item["term_id"] for item in matches], ["PM-GAS-007"])
        enriched = query_terms.attach_evidence(ROOT / "results/C03", matches)
        self.assertTrue(enriched[0]["evidence"])
        self.assertTrue(all(item["locator"] for item in enriched[0]["evidence"]))

    def test_run_id_is_deterministic_and_shared(self):
        with tempfile.TemporaryDirectory() as td:
            ids = []
            for index in [1, 2]:
                out = Path(td) / f"out{index}"
                subprocess.run([sys.executable, str(ROOT / "scripts/terminology_pipeline.py"), str(ROOT / "public-cases/C02/input.json"), "--out", str(out)], check=True)
                docs = [load(out / name) for name in ["terms.json", "pending.json", "sources.json", "evidence.json", "changes.json", "run-log.json"]]
                run_ids = {doc["run_id"] for doc in docs}
                self.assertEqual(len(run_ids), 1)
                ids.append(run_ids.pop())
            self.assertEqual(ids[0], ids[1])

    def test_custom_domain_and_same_work_alternate_excerpt(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "materials").mkdir()
            domain = {"domain": "分子生物学", "subfield": "基因编辑", "scope": ["编辑系统"], "catalog_version": "1.0.0", "case_targets": {}}
            catalog = {
                "catalog_version": "1.0.0", "domain": "分子生物学", "subfield": "基因编辑", "scope": ["编辑系统"],
                "boundary_policy": ["Do not equate a nuclease with the complete editing system."],
                "terms": [{
                    "term_id": "GE-001", "topic": "crispr-cas9", "zh": "CRISPR-Cas9基因编辑系统", "en": "CRISPR-Cas9 genome editing system",
                    "subfield": "编辑系统", "definition_zh": "由向导RNA与Cas9核酸酶组成的靶向基因组编辑系统。",
                    "definition_en": "A targeted genome-editing system comprising guide RNA and the Cas9 nuclease.",
                    "usage_boundary": "Cas9 alone is not the complete editing system.", "aliases": {"zh": [], "en": ["CRISPR-Cas9"]},
                    "concept_relations": {}, "status_reason": "Direct bilingual usage and a bounded definition are supplied.",
                    "evidence_refs": [{"source_id": "SRC-ALT", "excerpt_id": "X-ALT", "support_type": "definition", "note": "Direct definition."}],
                }],
            }
            sources = {"sources": [
                {"source_id": "SRC-MAIN", "work_id": "W-1", "title": "Main entry", "year": 2024, "version": "synthetic v1", "retrieved_at": "2026-12-01", "domain": "分子生物学", "access_status": "read", "read_scope": "abstract", "excerpts": [{"excerpt_id": "X-MAIN", "quote": "Genome editing overview.", "locator": "abstract sentence 1"}]},
                {"source_id": "SRC-ALT", "work_id": "W-1", "title": "Alternate entry", "year": 2024, "version": "synthetic v1", "retrieved_at": "2026-12-01", "domain": "分子生物学", "access_status": "read", "read_scope": "section 2", "excerpts": [{"excerpt_id": "X-ALT", "quote": "CRISPR-Cas9 uses guide RNA and Cas9 nuclease for targeted genome editing.", "locator": "section 2, sentence 3"}]},
            ]}
            brief = {"concept_topics": ["crispr-cas9", "prime-editing"]}
            case = {"case_id": "SIM-GE", "mode": "build", "domain": "分子生物学", "subfield": "基因编辑", "scope": ["编辑系统"], "target_term_count": 2,
                    "source_index": "materials/sources.json", "brief": "materials/brief.json", "catalog": "catalog.json", "domain_config": "domain.json", "output_directory": "out"}
            for name, obj in [("domain.json", domain), ("catalog.json", catalog), ("input.json", case)]:
                (base / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (base / "materials/sources.json").write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (base / "materials/brief.json").write_text(json.dumps(brief, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            out = base / "out"
            subprocess.run([sys.executable, str(ROOT / "scripts/terminology_pipeline.py"), str(base / "input.json"), "--out", str(out)], check=True)
            self.assertEqual(load(out / "terms.json")["terms"][0]["term_id"], "GE-001")
            self.assertEqual(load(out / "pending.json")["terms"][0]["topic"], "prime-editing")
            evidence = load(out / "evidence.json")["evidence"][0]
            self.assertEqual(evidence["source_id"], "SRC-MAIN")
            self.assertEqual(evidence["origin_source_id"], "SRC-ALT")
            merged = next(item for item in load(out / "sources.json")["sources"] if item["source_id"] == "SRC-MAIN")
            self.assertIn("X-ALT", {item["excerpt_id"] for item in merged["excerpts"]})
    def test_evidence_carries_source_fidelity_and_anchor_kind(self):
        for case in ["C01", "C02", "C03"]:
            sources = {item["source_id"]: item for item in load(ROOT / f"results/{case}/sources.json")["sources"]}
            for item in load(ROOT / f"results/{case}/evidence.json")["evidence"]:
                source = sources[item["source_id"]]
                self.assertEqual(item["source_version"], source["version"], case)
                self.assertEqual(item["source_retrieved_at"], source["retrieved_at"], case)
                self.assertEqual(item["source_domain"], source["domain"], case)
                self.assertTrue(item["source_version"].strip())
                self.assertTrue(item["source_domain"].strip())
                self.assertIn(item["locator_kind"], {"page", "section", "table", "figure", "abstract", "paragraph", "sentence", "caption"}, case)
                self.assertEqual(item["locator_kind"], terminology_pipeline.locator_kind(item["locator"]))

    def test_deprecation_register_records_redirects_and_legacy_aliases(self):
        c01 = load(ROOT / "results/C01/terms.json")
        by_form = {item["form"]: item for item in c01["deprecations"]}
        self.assertEqual(by_form["porosity"]["kind"], "misassigned_mapping")
        self.assertEqual(by_form["porosity"]["superseded_by"], "PM-GAS-008")
        self.assertEqual(by_form["porosity"]["accepted_term_id"], "PM-GAS-004")
        self.assertEqual(by_form["中孔"]["kind"], "unattested_legacy_alias")
        self.assertEqual(by_form["中孔"]["superseded_by"], "PM-GAS-002")
        self.assertEqual(by_form["宏孔"]["superseded_by"], "PM-GAS-003")
        self.assertFalse(load(ROOT / "results/C02/terms.json")["deprecations"])
        index = load(ROOT / "results/C01/index.json")
        self.assertEqual(index["deprecated_term_redirects"], {"PM-GAS-004": "PM-GAS-008"})

    def test_ambiguity_guards_cover_every_confusable_term(self):
        catalog = load(ROOT / "config/term-catalog.json")
        self.assertEqual(len(catalog["ambiguity_guards"]), 6)
        for case in ["C01", "C02", "C03"]:
            doc = load(ROOT / f"results/{case}/terms.json")
            collected = {term["term_id"] for term in doc["terms"]}
            emitted = {guard["guard_id"]: guard for guard in doc["ambiguities"]}
            for guard in catalog["ambiguity_guards"]:
                touched = collected & set(guard["concepts"])
                self.assertIn(guard["guard_id"], emitted, case)
                self.assertEqual(set(emitted[guard["guard_id"]]["present_term_ids"]), touched, case)
                self.assertEqual(set(emitted[guard["guard_id"]]["absent_term_ids"]), set(guard["concepts"]) - touched, case)
            for term in doc["terms"]:
                expected = sorted(g["guard_id"] for g in catalog["ambiguity_guards"] if term["term_id"] in g["concepts"])
                self.assertEqual(term["ambiguity_guard_ids"], expected, case)

    def test_index_is_deterministic_and_reproducible(self):
        for case in ["C01", "C02", "C03"]:
            committed = load(ROOT / f"results/{case}/index.json")
            rebuilt = query_terms.rebuild_index(ROOT / f"results/{case}")
            self.assertEqual(committed, rebuilt, case)
            self.assertEqual(list(committed["zh"].keys()), sorted(committed["zh"].keys()), case)
            self.assertEqual(committed["term_id"]["PM-GAS-001"], ["PM-GAS-001"], case)

    def test_query_confusables_and_deprecations(self):
        guards = query_terms.confusables(ROOT / "results/C03", "孔容")
        self.assertEqual([guard["guard_id"] for guard in guards], ["AMB-001"])
        self.assertIn("porosity", guards[0]["criterion_en"])
        records = query_terms.deprecations(ROOT / "results/C03", "porosity")
        self.assertEqual([record["deprecation_id"] for record in records], ["DEP-C03-003"])
        self.assertEqual(records[0]["request_ids"], ["CR-01"])

    def test_generic_locator_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            case_dir = Path(td) / "C02"
            shutil.copytree(ROOT / "public-cases/C02", case_dir)
            sources_path = case_dir / "materials/sources.json"
            sources = load(sources_path)
            sources["sources"][0]["excerpts"][0]["locator"] = "reading notes"
            sources_path.write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "scripts/terminology_pipeline.py"),
                                   str(case_dir / "input.json"), "--out", str(Path(td) / "out")],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("non-specific", proc.stderr)

    def test_source_fidelity_fields_are_required(self):
        with tempfile.TemporaryDirectory() as td:
            case_dir = Path(td) / "C02"
            shutil.copytree(ROOT / "public-cases/C02", case_dir)
            sources_path = case_dir / "materials/sources.json"
            sources = load(sources_path)
            sources["sources"][1]["domain"] = ""
            sources_path.write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "scripts/terminology_pipeline.py"),
                                   str(case_dir / "input.json"), "--out", str(Path(td) / "out")],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("missing fidelity fields", proc.stderr)

    def test_same_work_version_disagreement_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            case_dir = Path(td) / "C02"
            shutil.copytree(ROOT / "public-cases/C02", case_dir)
            sources_path = case_dir / "materials/sources.json"
            sources = load(sources_path)
            alt = next(item for item in sources["sources"] if item["source_id"] == "SRC-EN-IUPAC-2015-ALT")
            alt["version"] = "a different edition"
            sources_path.write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "scripts/terminology_pipeline.py"),
                                   str(case_dir / "input.json"), "--out", str(Path(td) / "out")],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("disagree on version", proc.stderr)

    def test_audit_rejects_a_bad_deprecation_redirect(self):
        with tempfile.TemporaryDirectory() as td:
            copy = Path(td) / "package"
            shutil.copytree(ROOT, copy)
            for relative in ["results/C01/terms.json", "results/C01/raw/terms.json"]:
                path = copy / relative
                doc = load(path)
                doc["deprecations"][0]["superseded_by"] = "PM-GAS-999"
                path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            errors, _, _ = audit_package.audit(copy)
            self.assertTrue(any("superseded_by is not a catalog term" in error for error in errors), errors)

    def test_electrochemistry_cross_domain_case(self):
        """A second synthetic domain with a homonym guard and a deprecated form."""
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "materials").mkdir()
            domain = {"domain": "电化学", "subfield": "锂离子电池界面", "scope": ["界面膜"],
                      "catalog_version": "1.0.0", "case_targets": {}}
            catalog = {
                "catalog_version": "1.0.0", "domain": "电化学", "subfield": "锂离子电池界面", "scope": ["界面膜"],
                "boundary_policy": ["SEI means the interphase, not an arbitrary applied coating."],
                "ambiguity_guards": [{
                    "guard_id": "AMB-EC-001", "kind": "false_synonym",
                    "concepts": ["EC-SEI-001", "EC-COATING-001"],
                    "criterion_zh": "SEI 是电化学原位形成的钝化界面，不是外加涂层。",
                    "criterion_en": "SEI is an in-situ electrochemical interphase, not an applied coating.",
                    "safe_test": "Check whether the layer formed by electrolyte reduction at the electrode.",
                    "evidence_refs": [{"source_id": "SRC-SEI", "excerpt_id": "X-SEI", "support_type": "definition", "note": "Definition card."}],
                }],
                "terms": [
                    {"term_id": "EC-SEI-001", "topic": "solid-electrolyte-interphase", "zh": "固体电解质界面膜",
                     "en": "solid electrolyte interphase", "subfield": "界面膜",
                     "definition_zh": "电解液在电极界面还原分解形成并允许离子传输的钝化界面层。",
                     "definition_en": "A passivating interphase formed by electrolyte reduction at an electrode while permitting ion transport.",
                     "usage_boundary": "Use SEI for the electrochemically formed interphase, not for an arbitrary applied coating.",
                     "aliases": {"zh": ["固态电解质界面膜"], "en": ["SEI"]}, "concept_relations": {},
                     "status_reason": "The full English term, abbreviation and bounded function are supplied.",
                     "evidence_refs": [{"source_id": "SRC-SEI", "excerpt_id": "X-SEI", "support_type": "definition", "note": "Definition card."}]},
                    {"term_id": "EC-COATING-001", "topic": "applied-coating", "zh": "外加涂层",
                     "en": "applied coating", "subfield": "界面膜",
                     "definition_zh": "人为涂覆在电极表面的层。",
                     "definition_en": "A layer deliberately coated onto an electrode surface.",
                     "usage_boundary": "An applied coating is not the electrochemically formed SEI.",
                     "aliases": {"zh": [], "en": []}, "concept_relations": {},
                     "status_reason": "Synthetic contrast concept.",
                     "evidence_refs": [{"source_id": "SRC-SEI", "excerpt_id": "X-SEI", "support_type": "concept_boundary", "note": "Definition card contrasts interphase and coating."}]},
                ],
            }
            sources = {"sources": [{
                "source_id": "SRC-SEI", "work_id": "W-SEI-1", "title": "Synthetic electrochemistry source card", "year": 2025,
                "version": "synthetic source card v1", "retrieved_at": "2026-12-01", "domain": "电化学",
                "access_status": "read", "read_scope": "definition card",
                "excerpts": [{"excerpt_id": "X-SEI", "quote": "The solid electrolyte interphase (SEI) is a passivating layer formed by electrolyte reduction and remains permeable to lithium ions.", "locator": "definition card, sentence 1"}],
            }]}
            brief = {"concept_topics": ["solid-electrolyte-interphase", "applied-coating"]}
            case = {"case_id": "SIM-EC", "mode": "build", "domain": "电化学", "subfield": "锂离子电池界面", "scope": ["界面膜"],
                    "target_term_count": 2, "source_index": "materials/sources.json", "brief": "materials/brief.json",
                    "catalog": "catalog.json", "domain_config": "domain.json", "output_directory": "out"}
            for name, obj in [("domain.json", domain), ("catalog.json", catalog), ("input.json", case)]:
                (base / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (base / "materials/sources.json").write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (base / "materials/brief.json").write_text(json.dumps(brief, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            out = base / "out"
            subprocess.run([sys.executable, str(ROOT / "scripts/terminology_pipeline.py"), str(base / "input.json"), "--out", str(out)], check=True)
            doc = load(out / "terms.json")
            self.assertEqual({term["term_id"] for term in doc["terms"]}, {"EC-SEI-001", "EC-COATING-001"})
            self.assertEqual(doc["deprecations"], [])
            guard = doc["ambiguities"][0]
            self.assertEqual(guard["guard_id"], "AMB-EC-001")
            self.assertEqual(guard["present_term_ids"], ["EC-SEI-001", "EC-COATING-001"])
            self.assertEqual(guard["status"], "both_present")
            self.assertEqual(load(out / "evidence.json")["evidence"][0]["source_version"], "synthetic source card v1")
            self.assertTrue(query_terms.rebuild_index(out) == load(out / "index.json"))
            matches = query_terms.search(out, "SEI", exact=True)
            self.assertEqual([item["term_id"] for item in matches], ["EC-SEI-001"])
    def test_superseded_expression_is_recorded_for_a_wrong_legacy_english(self):
        """A legacy English form that no excerpt supports becomes a deprecation, not a silent edit."""
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "materials").mkdir()
            domain = {"domain": "电化学", "subfield": "锂离子电池界面", "scope": ["界面膜"],
                      "catalog_version": "1.0.0", "case_targets": {}}
            catalog = {
                "catalog_version": "1.0.0", "domain": "电化学", "subfield": "锂离子电池界面", "scope": ["界面膜"],
                "boundary_policy": ["SEI means the interphase, not an arbitrary coating."], "ambiguity_guards": [],
                "terms": [{"term_id": "EC-SEI-001", "topic": "solid-electrolyte-interphase", "zh": "固体电解质界面膜",
                           "en": "solid electrolyte interphase", "subfield": "界面膜",
                           "definition_zh": "电解液还原分解形成的钝化界面层。",
                           "definition_en": "A passivating interphase formed by electrolyte reduction.",
                           "usage_boundary": "Not an applied coating.", "aliases": {"zh": [], "en": ["SEI"]},
                           "concept_relations": {}, "status_reason": "Synthetic.",
                           "evidence_refs": [{"source_id": "SRC-SEI", "excerpt_id": "X-SEI", "support_type": "definition", "note": "card"}]}],
            }
            sources = {"sources": [{"source_id": "SRC-SEI", "work_id": "W-SEI-1", "title": "card", "year": 2025,
                       "version": "v1", "retrieved_at": "2026-12-01", "domain": "电化学", "access_status": "read", "read_scope": "card",
                       "excerpts": [{"excerpt_id": "X-SEI", "quote": "The solid electrolyte interphase (SEI) is a passivating layer formed by electrolyte reduction.", "locator": "definition card, sentence 1"}]}]}
            legacy = {"library_version": "0.1.0", "terms": [{"term_id": "EC-SEI-001", "zh": "固体电解质界面膜",
                      "en": "solid electrolyte interface", "subfield": "界面膜", "definition": "膜。", "usage_boundary": "旧。",
                      "aliases": ["SEI"], "evidence_ids": ["OLD-1"], "status": "collected", "status_reason": "旧表"}]}
            legacy_ev = {"evidence": [{"evidence_id": "OLD-1", "term_id": "EC-SEI-001", "source_id": "SRC-SEI",
                         "excerpt_id": "X-SEI", "quote": "placeholder", "locator": "旧表记录", "support_type": "term_usage", "concept_note": "placeholder"}]}
            requests = {"requests": [{"request_id": "CR-EC-01", "action": "verify_mapping", "target": "EC-SEI-001", "detail": "interphase"}]}
            case = {"case_id": "SIM-EC-M", "mode": "maintain", "domain": "电化学", "subfield": "锂离子电池界面", "scope": ["界面膜"],
                    "target_term_count": 1, "source_index": "materials/sources.json", "existing_library": "materials/existing-library.json",
                    "evidence_file": "materials/existing-evidence.json", "change_requests": "materials/change-requests.json",
                    "catalog": "catalog.json", "domain_config": "domain.json", "output_directory": "out"}
            for name, obj in [("domain.json", domain), ("catalog.json", catalog), ("input.json", case)]:
                (base / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            for name, obj in [("sources.json", sources), ("existing-library.json", legacy), ("existing-evidence.json", legacy_ev), ("change-requests.json", requests)]:
                (base / "materials" / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            out = base / "out"
            subprocess.run([sys.executable, str(ROOT / "scripts/terminology_pipeline.py"), str(base / "input.json"), "--out", str(out)], check=True)
            deprecations = load(out / "terms.json")["deprecations"]
            self.assertEqual(len(deprecations), 1)
            self.assertEqual(deprecations[0]["kind"], "superseded_expression")
            self.assertEqual(deprecations[0]["form"], "solid electrolyte interface")
            self.assertEqual(deprecations[0]["superseded_by"], "EC-SEI-001")
            self.assertEqual(deprecations[0]["request_ids"], ["CR-EC-01"])


if __name__ == "__main__":
    unittest.main()
