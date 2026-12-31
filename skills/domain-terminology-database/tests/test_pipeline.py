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
from reference_results import unpack
# Preserve negative tests against an unpacked copy; audit the distributed
# manifest before constructing the independent modifiable copy.
SOURCE=ROOT
scratch=tempfile.TemporaryDirectory()
ROOT=Path(scratch.name)/'example'
shutil.copytree(SOURCE,ROOT)
unpack(ROOT,ROOT/'results')
subprocess.run([sys.executable,str(ROOT/'scripts/update_manifest.py')],check=True,capture_output=True)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


class PipelineTest(unittest.TestCase):
    def test_source_manifest(self):
        self.assertEqual(audit_package.audit(SOURCE)[0],[])

    def test_declared_counts_and_ids(self):
        expected = {
            "C01": {"collected": 6, "pending": 1, "ids": {"PM-GAS-001", "PM-GAS-002", "PM-GAS-003", "PM-GAS-004", "PM-GAS-005", "PM-GAS-006"}},
            "C02": {"collected": 6, "pending": 0, "ids": {"PM-GAS-001", "PM-GAS-002", "PM-GAS-003", "PM-GAS-004", "PM-GAS-009", "PM-GAS-010"}},
            "C03": {"collected": 7, "pending": 1, "ids": {"PM-GAS-001", "PM-GAS-002", "PM-GAS-003", "PM-GAS-004", "PM-GAS-005", "PM-GAS-006", "PM-GAS-007"}},
        }
        for case, spec in expected.items():
            terms = load(ROOT / f"results/{case}/terms.json")["terms"]
            pending_doc = load(ROOT / f"results/{case}/pending.json")
            self.assertEqual(len(terms), spec["collected"], case)
            self.assertEqual(len(pending_doc["terms"]), spec["pending"], case)
            self.assertEqual({term["term_id"] for term in terms}, spec["ids"], case)
            self.assertEqual(len(pending_doc["source_gaps"]), 1, case)
            self.assertEqual(pending_doc["source_gaps"][0]["source_id"], "SRC-CN-JIA-2019", case)

    def test_regeneration_matches_committed_results(self):
        for case in ["C01", "C02", "C03"]:
            with tempfile.TemporaryDirectory() as td:
                subprocess.run(
                    [sys.executable, str(ROOT / "scripts/terminology_pipeline.py"),
                     str(ROOT / f"public-cases/{case}/input.json"), "--out", td],
                    check=True, capture_output=True, text=True,
                )
                for name in ["terms.json", "pending.json", "sources.json", "evidence.json", "changes.json"]:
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
        for name in ["terminology_pipeline.py", "audit_case.py", "build_case.py", "maintain_case.py", "audit_package.py", "update_manifest.py"]:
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


if __name__ == "__main__":
    unittest.main()
