#!/usr/bin/env python3
"""Synthetic regression tests for translation_guard.py.

Run from the Skill root with:
    python3 -B -m unittest discover -s tests -v

Standard library only; all fixtures are synthetic and written to a temp dir.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
GUARD = SKILL_ROOT / "scripts" / "translation_guard.py"

_SPEC = importlib.util.spec_from_file_location("translation_guard_under_test", GUARD)
assert _SPEC is not None and _SPEC.loader is not None
guard = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(guard)


def run_guard(*args: object, expected: int = 0) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        [sys.executable, "-B", str(GUARD), *map(str, args)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != expected:
        raise AssertionError(
            f"expected exit {expected}, got {proc.returncode}\n"
            f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
        )
    return proc


def write_json(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def checks(name: str) -> list[dict[str, str]]:
    return [
        {"category": "meaning_and_reference", "status": "pass", "notes": f"{name} meaning"},
        {"category": "negation_modality_and_scope", "status": "pass", "notes": f"{name} scope"},
        {"category": "numbers_units_formulas_and_citations", "status": "pass", "notes": f"{name} literals"},
        {"category": "terminology", "status": "pass", "notes": f"{name} terms"},
        {"category": "completeness_and_alignment", "status": "pass", "notes": f"{name} complete"},
    ]


class GuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="guard-tests-"))
        cls.source = {
            "case_id": "SYN-01",
            "source_language": "English",
            "target_language": "Chinese",
            "requested_scope": "three synthetic segments",
            "source_files": [{"path": "synthetic.txt", "role": "demo"}],
            "segments": [
                {
                    "segment_id": "P1",
                    "kind": "paragraph",
                    "locator": "p. 1 paragraph 1",
                    "source_text": (
                        "At 20 °C and 5 cm, the value was 12.5% (p = 0.03) [7], "
                        "a 1,000-fold rise; see Figure 2A and 5 mg/kg, 10^6 copies, "
                        "https://example.org/a_(b)."
                    ),
                    "extraction_method": "synthetic",
                    "reading_order_basis": "single paragraph",
                },
                {
                    "segment_id": "P2",
                    "kind": "caption",
                    "locator": "Fig. 2",
                    "source_text": (
                        "Smith et al. (2020) reported it [1–3]; the 95% CI was 1.2–3.4."
                    ),
                    "extraction_method": "synthetic",
                    "reading_order_basis": "single caption",
                },
                {
                    "segment_id": "P3",
                    "kind": "equation",
                    "locator": "Eq. (3)",
                    "source_text": "Let $x = 10^6$ and use `run(42)` to verify.",
                    "extraction_method": "synthetic",
                    "reading_order_basis": "single equation",
                },
            ],
        }
        cls.source_path = write_json(cls.tmp / "source.json", cls.source)
        run_guard("protect", cls.source_path, cls.tmp / "protected.json")
        cls.protected = json.loads((cls.tmp / "protected.json").read_text(encoding="utf-8"))

        cls.draft = {"segments": []}
        for segment in cls.protected["segments"]:
            placeholders = [token["placeholder"] for token in segment["protected_tokens"]]
            body = "，".join(placeholders)
            if segment["segment_id"] == "P2":
                body += "；置信区间"
            cls.draft["segments"].append({
                "segment_id": segment["segment_id"],
                "translation_with_placeholders": "译：" + body + "。",
                "translator_notes": ["synthetic"],
            })
        cls.draft_path = write_json(cls.tmp / "draft.json", cls.draft)
        run_guard("restore", cls.tmp / "protected.json", cls.draft_path, cls.tmp / "restored.json")
        cls.restored = json.loads((cls.tmp / "restored.json").read_text(encoding="utf-8"))

        cls.result = {
            "case_id": "SYN-01",
            "result": {
                "source_language": "English",
                "target_language": "Chinese",
                "requested_scope": "three synthetic segments",
                "coverage": {
                    "source_segment_count": 3,
                    "completed_segment_count": 3,
                    "partial_segment_count": 0,
                    "untranslated_segment_count": 0,
                    "excluded_items": [],
                },
                "glossary": [{
                    "source_term": "CI",
                    "target_term": "置信区间",
                    "decision_basis": "synthetic",
                    "occurrence_ids": ["P2"],
                    "forbidden_variants": [],
                    "status": "locked",
                }],
                "segments": [
                    {
                        "segment_id": segment["segment_id"],
                        "kind": segment["kind"],
                        "locator": segment["locator"],
                        "source_text": segment["source_text"],
                        "translation": segment["translation"],
                        "translation_status": "translated",
                        "translator_notes": segment["translator_notes"],
                        "checks": checks(segment["segment_id"]),
                    }
                    for segment in cls.restored["segments"]
                ],
                "quality_summary": {"note": "synthetic"},
                "change_record": ["protect/restore/audit exercised"],
            },
            "evidence": {
                "inputs": [{"path": "synthetic.txt"}],
                "extraction": [{"method": "synthetic"}],
                "segment_manifest": "/app/work/source_segments.json",
                "validation": "/app/output/validation.json",
            },
            "status": "success",
            "uncertainties": [],
        }
        cls.result_path = write_json(cls.tmp / "result.json", cls.result)
        run_guard("audit", cls.tmp / "protected.json", cls.result_path, cls.tmp / "audit.json")
        cls.audit = json.loads((cls.tmp / "audit.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_protect_expected_spans_and_categories(self) -> None:
        values = {
            (token["value"], token["category"])
            for segment in self.protected["segments"]
            for token in segment["protected_tokens"]
        }
        expected = {
            ("20 °C", "number_unit"),
            ("5 cm", "number_unit"),
            ("12.5%", "number_unit"),
            ("0.03", "statistic"),
            ("7", "citation"),
            ("1,000", "number_unit"),
            ("2A", "cross_reference"),
            ("5 mg/kg", "number_unit"),
            ("10^6", "number_unit"),
            ("https://example.org/a_(b)", "url_or_doi"),
            ("2020", "number_unit"),
            ("1–3", "citation"),
            ("$x = 10^6$", "latex_math"),
            ("`run(42)`", "code"),
        }
        self.assertTrue(expected <= values, values - expected)

    def test_author_year_and_word_operators_are_not_overprotected(self) -> None:
        values = {
            token["value"]
            for segment in self.protected["segments"]
            for token in segment["protected_tokens"]
        }
        self.assertNotIn("(Smith et al., 2020)", values)
        self.assertFalse(any("was" in value for value in values), values)

    def test_restore_positive(self) -> None:
        text = {segment["segment_id"]: segment["translation"] for segment in self.restored["segments"]}
        self.assertIn("20 °C", text["P1"])
        self.assertIn("https://example.org/a_(b)", text["P1"])
        self.assertIn("2020", text["P2"])
        self.assertIn("10^6", text["P3"])

    def test_audit_positive(self) -> None:
        self.assertTrue(self.audit["all_structural_and_literal_checks_pass"], self.audit)
        self.assertEqual(self.audit["warnings"], [], self.audit)

    def test_audit_accepts_formatting_variants(self) -> None:
        variant = copy.deepcopy(self.result)
        text = variant["result"]["segments"][0]["translation"]
        replacements = [
            ("20 °C", "２０℃"),
            ("5 cm", "5cm"),
            ("12.5%", "12.5 %"),
            ("0.03", "０.０３"),
            ("1,000", "1000"),
            ("10^6", "10⁶"),
            ("5 mg/kg", "5mg/kg"),
        ]
        for old, new in replacements:
            text = text.replace(old, new)
        variant["result"]["segments"][0]["translation"] = text
        variant["result"]["segments"][1]["translation"] = (
            variant["result"]["segments"][1]["translation"].replace("2020", "２０２０")
        )
        path = write_json(self.tmp / "variant.json", variant)
        run_guard("audit", self.tmp / "protected.json", path, self.tmp / "variant-audit.json")
        report = json.loads((self.tmp / "variant-audit.json").read_text(encoding="utf-8"))
        self.assertTrue(report["all_structural_and_literal_checks_pass"], report)

    def test_audit_accepts_honest_partial_with_skipped_literal_checks(self) -> None:
        partial = copy.deepcopy(self.result)
        partial["status"] = "partial"
        partial["uncertainties"] = [{
            "type": "source_unreadable",
            "segment_ids": ["P3"],
            "evidence": "synthetic missing equation",
            "impact": "third segment remains untranslated",
            "required_resolution": "inspect the rendered equation",
        }]
        partial["result"]["coverage"].update({
            "completed_segment_count": 2,
            "partial_segment_count": 0,
            "untranslated_segment_count": 1,
        })
        last = partial["result"]["segments"][-1]
        last["translation"] = ""
        last["translation_status"] = "untranslated"
        last["checks"] = []
        path = write_json(self.tmp / "honest-partial.json", partial)
        run_guard("audit", self.tmp / "protected.json", path, self.tmp / "honest-partial-audit.json")
        report = json.loads((self.tmp / "honest-partial-audit.json").read_text(encoding="utf-8"))
        self.assertTrue(report["all_structural_and_literal_checks_pass"], report)
        self.assertTrue(any("literal-token checks skipped" in warning for warning in report["warnings"]), report)

    def test_restore_default_requires_all_draft_segments(self) -> None:
        subset = {"segments": [copy.deepcopy(self.draft["segments"][0])]}
        proc = run_guard(
            "restore", self.tmp / "protected.json",
            write_json(self.tmp / "subset-draft.json", subset),
            self.tmp / "subset-out.json", expected=1,
        )
        self.assertIn("missing draft segment", proc.stderr)

    def test_restore_allow_partial_accepts_subset(self) -> None:
        subset = {"segments": [copy.deepcopy(self.draft["segments"][0])]}
        run_guard(
            "restore", self.tmp / "protected.json",
            write_json(self.tmp / "subset-draft-ok.json", subset),
            self.tmp / "subset-out-ok.json", "--allow-partial",
        )
        restored = json.loads((self.tmp / "subset-out-ok.json").read_text(encoding="utf-8"))
        self.assertEqual([segment["segment_id"] for segment in restored["segments"]], ["P1"])

    def test_audit_rejects_changed_literal(self) -> None:
        bad = copy.deepcopy(self.result)
        bad["result"]["segments"][0]["translation"] = (
            bad["result"]["segments"][0]["translation"].replace("12.5%", "13%")
        )
        path = write_json(self.tmp / "bad-literal.json", bad)
        run_guard("audit", self.tmp / "protected.json", path, self.tmp / "bad-literal-audit.json", expected=1)
        report = json.loads((self.tmp / "bad-literal-audit.json").read_text(encoding="utf-8"))
        self.assertTrue(any("12.5%" in error for error in report["errors"]), report)

    def test_audit_rejects_changed_unit(self) -> None:
        bad = copy.deepcopy(self.result)
        bad["result"]["segments"][0]["translation"] = (
            bad["result"]["segments"][0]["translation"].replace("5 cm", "5 m")
        )
        path = write_json(self.tmp / "bad-unit.json", bad)
        run_guard("audit", self.tmp / "protected.json", path, self.tmp / "bad-unit-audit.json", expected=1)
        report = json.loads((self.tmp / "bad-unit-audit.json").read_text(encoding="utf-8"))
        self.assertTrue(any("5 cm" in error for error in report["errors"]), report)

    def test_audit_rejects_missing_segment_and_coverage_mismatch(self) -> None:
        bad = copy.deepcopy(self.result)
        bad["result"]["segments"].pop()
        path = write_json(self.tmp / "bad-missing.json", bad)
        run_guard("audit", self.tmp / "protected.json", path, self.tmp / "bad-missing-audit.json", expected=1)
        errors = json.loads((self.tmp / "bad-missing-audit.json").read_text(encoding="utf-8"))["errors"]
        self.assertTrue(any("missing translated segment" in error for error in errors), errors)
        self.assertTrue(any("coverage" in error for error in errors), errors)

    def test_restore_rejects_malformed_placeholder(self) -> None:
        bad = copy.deepcopy(self.draft)
        first = bad["segments"][0]["translation_with_placeholders"]
        bad["segments"][0]["translation_with_placeholders"] = first.replace("⟦T00001⟧", "⟦T1⟧")
        proc = run_guard(
            "restore", self.tmp / "protected.json",
            write_json(self.tmp / "bad-placeholder.json", bad),
            self.tmp / "bad-placeholder-out.json", expected=1,
        )
        self.assertIn("malformed", proc.stderr)

    def test_restore_rejects_nonarray_notes(self) -> None:
        bad = copy.deepcopy(self.draft)
        bad["segments"][0]["translator_notes"] = {}
        proc = run_guard(
            "restore", self.tmp / "protected.json",
            write_json(self.tmp / "bad-notes.json", bad),
            self.tmp / "bad-notes-out.json", expected=1,
        )
        self.assertIn("translator_notes", proc.stderr)

    def test_restore_rejects_duplicate_placeholder(self) -> None:
        bad = copy.deepcopy(self.draft)
        first = bad["segments"][0]["translation_with_placeholders"]
        bad["segments"][0]["translation_with_placeholders"] = first.replace(
            "⟦T00001⟧", "⟦T00001⟧⟦T00001⟧"
        )
        proc = run_guard(
            "restore", self.tmp / "protected.json",
            write_json(self.tmp / "duplicate-placeholder.json", bad),
            self.tmp / "duplicate-placeholder-out.json", expected=1,
        )
        self.assertIn("occurs 2 times", proc.stderr)

    def test_restore_rejects_unknown_placeholder(self) -> None:
        bad = copy.deepcopy(self.draft)
        first = bad["segments"][0]["translation_with_placeholders"]
        bad["segments"][0]["translation_with_placeholders"] = first.replace(
            "⟦T00001⟧", "⟦T99999⟧"
        )
        proc = run_guard(
            "restore", self.tmp / "protected.json",
            write_json(self.tmp / "unknown-placeholder.json", bad),
            self.tmp / "unknown-placeholder-out.json", expected=1,
        )
        self.assertIn("unknown placeholder", proc.stderr)

    def test_restore_rejects_cross_segment_placeholder(self) -> None:
        bad = copy.deepcopy(self.draft)
        foreign = self.protected["segments"][1]["protected_tokens"][0]["placeholder"]
        first = bad["segments"][0]["translation_with_placeholders"]
        bad["segments"][0]["translation_with_placeholders"] = first.replace("⟦T00001⟧", foreign)
        proc = run_guard(
            "restore", self.tmp / "protected.json",
            write_json(self.tmp / "foreign-placeholder.json", bad),
            self.tmp / "foreign-placeholder-out.json", expected=1,
        )
        self.assertIn("belong to another segment", proc.stderr)

    def test_protect_rejects_reserved_source_delimiter(self) -> None:
        bad = copy.deepcopy(self.source)
        bad["segments"][0]["source_text"] = "literal ⟦T00001⟧ in source"
        run_guard(
            "protect", write_json(self.tmp / "bad-source.json", bad),
            self.tmp / "bad-source-out.json", expected=2,
        )

    def test_audit_handles_non_object_result(self) -> None:
        path = self.tmp / "not-object.json"
        path.write_text("[]", encoding="utf-8")
        run_guard("audit", self.tmp / "protected.json", path, self.tmp / "not-object-audit.json", expected=1)
        report = json.loads((self.tmp / "not-object-audit.json").read_text(encoding="utf-8"))
        self.assertEqual(report["errors"], ["result must be a JSON object"])

    def test_audit_handles_wrong_field_types(self) -> None:
        bad = copy.deepcopy(self.result)
        bad["status"] = []
        bad["result"]["segments"][0]["translation_status"] = []
        bad["result"]["segments"][0]["checks"] = None
        bad["result"]["glossary"][0]["status"] = []
        bad["result"]["glossary"][0]["source_term"] = {}
        bad["result"]["glossary"][0]["occurrence_ids"] = [{}]
        path = write_json(self.tmp / "wrong-types.json", bad)
        run_guard("audit", self.tmp / "protected.json", path, self.tmp / "wrong-types-audit.json", expected=1)
        report = json.loads((self.tmp / "wrong-types-audit.json").read_text(encoding="utf-8"))
        self.assertFalse(report["all_structural_and_literal_checks_pass"])
        self.assertTrue(report["errors"], report)

    def test_audit_rejects_duplicate_protected_placeholder(self) -> None:
        bad = copy.deepcopy(self.protected)
        duplicate = copy.deepcopy(bad["segments"][0]["protected_tokens"][0])
        bad["segments"][0]["protected_tokens"].append(duplicate)
        path = write_json(self.tmp / "duplicate-protected.json", bad)
        proc = run_guard(
            "audit", path, self.result_path, self.tmp / "duplicate-protected-audit.json", expected=2
        )
        self.assertIn("duplicate protected placeholder", proc.stderr)

    def test_audit_rejects_malformed_protected_manifest(self) -> None:
        path = self.tmp / "bad-protected-shape.json"
        path.write_text('{"segments": "nope"}', encoding="utf-8")
        proc = run_guard(
            "audit", path, self.result_path, self.tmp / "bad-shape-audit.json", expected=2
        )
        self.assertIn("nonempty array", proc.stderr)

    def test_load_accepts_utf8_bom(self) -> None:
        path = self.tmp / "bom.json"
        path.write_text("\ufeff" + json.dumps(self.source, ensure_ascii=False), encoding="utf-8")
        run_guard("protect", path, self.tmp / "bom-protected.json")


class LiteralBoundaryTests(unittest.TestCase):
    def test_integer_boundaries(self) -> None:
        self.assertEqual(guard.literal_count("17", "7"), 0)
        self.assertEqual(guard.literal_count("7.5", "7"), 0)
        self.assertEqual(guard.literal_count("7, 8", "7"), 1)
        self.assertEqual(guard.literal_count("7-fold", "7"), 1)

    def test_decimal_and_percent_boundaries(self) -> None:
        self.assertEqual(guard.literal_count("112.5%", "12.5%"), 0)
        self.assertEqual(guard.literal_count("12.5 %", "12.5%"), 1)
        self.assertEqual(guard.literal_count("195%", "95%"), 0)

    def test_spacing_flexibility_preserves_prose_boundaries(self) -> None:
        self.assertEqual(guard.literal_count("At 20 °C,", "20 °C"), 1)
        self.assertEqual(guard.literal_count("At ２０℃,", "20 °C"), 1)
        self.assertEqual(guard.literal_count("used 5 mg/kg", "5 mg/kg"), 1)
        self.assertEqual(guard.literal_count("used 5mg / kg", "5 mg/kg"), 1)
        self.assertEqual(guard.literal_count("See Figure 2A.", "2A"), 1)
        self.assertEqual(guard.literal_count("At20 °C", "20 °C"), 0)
        self.assertEqual(guard.literal_count("25 mg/kg", "5 mg/kg"), 0)

    def test_unicode_and_notation_equivalences(self) -> None:
        self.assertEqual(guard.literal_count("２０℃", "20 °C"), 1)
        self.assertEqual(guard.literal_count("10⁶", "10^6"), 1)
        self.assertEqual(guard.literal_count("R2 = 0.5", "R² = 0.5"), 1)
        self.assertEqual(guard.literal_count("5cm", "5 cm"), 1)
        self.assertEqual(guard.literal_count("5 cm²", "5 cm"), 0)
        self.assertEqual(guard.literal_count("5 cm/s", "5 cm"), 0)
        self.assertEqual(guard.literal_count("5 cm–10 cm", "5 cm"), 1)
        self.assertEqual(guard.literal_count("1000", "1,000"), 1)
        self.assertEqual(guard.literal_count("［7］", "[7]"), 1)
        self.assertEqual(guard.literal_count("表1至3", "1–3"), 1)
        self.assertEqual(guard.literal_count("[1~3]", "1–3"), 1)
        self.assertEqual(guard.literal_count("[1–3, 5]", "1–3"), 1)
        self.assertEqual(guard.literal_count("[1–3, 5]", "5"), 1)

    def test_citation_year_suffix_and_plural(self) -> None:
        self.assertEqual(guard.year_count("2020s", "2020s"), 1)
        self.assertEqual(guard.year_count("2020年代", "2020s"), 1)
        self.assertEqual(guard.year_count("2020A", "2020a"), 1)
        self.assertEqual(guard.year_count("2020", "2020s"), 0)
        self.assertEqual(guard.year_count("2020b", "2020a"), 0)
        self.assertEqual(guard.year_count("2021s", "2020s"), 0)
        self.assertEqual(guard.year_count("12020s", "2020s"), 0)

    def test_code_and_url_are_exact(self) -> None:
        self.assertEqual(guard.literal_count("`foobar`", "`foo_bar`", equivalence=False), 0)
        self.assertEqual(guard.literal_count("https://x.org/ab", "https://x.org/a_b", equivalence=False), 0)
        self.assertEqual(
            guard.literal_count(
                "https://doi.org/10.1000/xyz", "10.1000/xyz", equivalence=False
            ),
            1,
        )

    def test_statistic_labels_remain_translatable(self) -> None:
        p_token = guard.find_tokens("p = 0.03")[0]
        self.assertEqual((p_token["value"], p_token["category"]), ("0.03", "statistic"))
        self.assertEqual(guard.literal_count("P值 = 0.03", p_token["value"]), 1)

        ci_token = guard.find_tokens("CI = 1.2–3.4")[0]
        self.assertEqual((ci_token["value"], ci_token["category"]), ("1.2–3.4", "statistic"))
        self.assertEqual(guard.literal_count("置信区间为1.2至3.4", ci_token["value"]), 1)

    def test_tokenization_avoids_false_positives(self) -> None:
        self.assertEqual(
            [(item["value"], item["category"]) for item in guard.find_tokens("CI was 1.2–3.4")],
            [("1.2", "number_unit"), ("3.4", "number_unit")],
        )
        self.assertEqual(
            [(item["value"], item["category"]) for item in guard.find_tokens("2020 m")],
            [("2020 m", "number_unit")],
        )
        self.assertEqual(
            [(item["value"], item["category"]) for item in guard.find_tokens("2020s")],
            [("2020s", "citation_year")],
        )
        self.assertEqual(
            [(item["value"], item["category"]) for item in guard.find_tokens("doi: 10.1000/xyz.")],
            [("10.1000/xyz", "url_or_doi")],
        )
        self.assertEqual(
            guard.find_tokens("https://example.org/a_(b).")[0]["value"],
            "https://example.org/a_(b)",
        )


if __name__ == "__main__":
    unittest.main()
