#!/usr/bin/env python3
"""Synthetic tests for the readable bilingual Markdown renderer.

Run from the Skill root with:
    python3 -B -m unittest discover -s tests -v
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
RENDERER = SKILL_ROOT / "scripts" / "render_bilingual.py"

_SPEC = importlib.util.spec_from_file_location("render_bilingual_under_test", RENDERER)
assert _SPEC is not None and _SPEC.loader is not None
renderer = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(renderer)


def sample_result() -> dict:
    return {
        "case_id": "SYN-RENDER",
        "result": {
            "source_language": "English",
            "target_language": "Chinese",
            "requested_scope": "one title and one caption",
            "coverage": {
                "source_segment_count": 2,
                "completed_segment_count": 1,
                "partial_segment_count": 0,
                "untranslated_segment_count": 1,
                "excluded_items": [],
            },
            "glossary": [{
                "source_term": "CI|interval",
                "target_term": "置信区间",
                "decision_basis": "synthetic",
                "occurrence_ids": ["P2"],
                "forbidden_variants": [],
                "status": "locked",
            }],
            "segments": [
                {
                    "segment_id": "P1",
                    "kind": "title",
                    "locator": "p. 1 title",
                    "source_text": "A cautious title",
                    "translation": "一个谨慎的标题",
                    "translation_status": "translated",
                    "translator_notes": ["kept hedge"],
                    "checks": [
                        {"category": "meaning_and_reference", "status": "pass", "notes": "title claim"},
                        {"category": "negation_modality_and_scope", "status": "pass", "notes": "hedge kept"},
                        {"category": "numbers_units_formulas_and_citations", "status": "not_applicable", "notes": "none"},
                        {"category": "terminology", "status": "pass", "notes": "locked"},
                        {"category": "completeness_and_alignment", "status": "pass", "notes": "one-to-one"},
                    ],
                },
                {
                    "segment_id": "P2",
                    "kind": "caption",
                    "locator": "Fig. 1",
                    "source_text": "Unreadable caption",
                    "translation": "",
                    "translation_status": "untranslated",
                    "translator_notes": [],
                    "checks": [
                        {"category": "meaning_and_reference", "status": "uncertain", "notes": "scan"},
                        {"category": "negation_modality_and_scope", "status": "uncertain", "notes": "scan"},
                        {"category": "numbers_units_formulas_and_citations", "status": "uncertain", "notes": "scan"},
                        {"category": "terminology", "status": "uncertain", "notes": "scan"},
                        {"category": "completeness_and_alignment", "status": "uncertain", "notes": "scan"},
                    ],
                },
            ],
            "quality_summary": {"note": "synthetic"},
            "change_record": ["backfilled the synthetic term"],
        },
        "evidence": {
            "inputs": [{"path": "synthetic.pdf"}],
            "extraction": [{"method": "synthetic"}],
            "segment_manifest": "/app/work/source_segments.json",
            "validation": "/app/output/validation.json",
        },
        "status": "partial",
        "uncertainties": [{
            "type": "source_unreadable",
            "segment_ids": ["P2"],
            "evidence": "synthetic scan",
            "impact": "caption not translated",
            "required_resolution": "rerender the page",
        }],
    }


class RenderTests(unittest.TestCase):
    def test_render_keeps_order_alignment_and_metadata(self) -> None:
        markdown = renderer.render(sample_result())
        self.assertIn("# Bilingual translation — SYN-RENDER", markdown)
        self.assertIn("- Status: partial", markdown)
        self.assertIn("1/2 completed; 0 partial; 1 untranslated", markdown)
        self.assertIn("**Source**", markdown)
        self.assertIn("A cautious title", markdown)
        self.assertIn("一个谨慎的标题", markdown)
        self.assertIn("_(untranslated — see status and trace)_", markdown)
        self.assertLess(markdown.index("### P1"), markdown.index("### P2"))

    def test_render_escapes_glossary_pipes_and_lists_uncertainties(self) -> None:
        markdown = renderer.render(sample_result())
        self.assertIn("CI\\|interval", markdown)
        self.assertIn("source_unreadable", markdown)
        self.assertIn("rerender the page", markdown)
        self.assertIn("backfilled the synthetic term", markdown)

    def test_cli_writes_requested_and_default_paths(self) -> None:
        with tempfile.TemporaryDirectory(prefix="render-tests-") as tmp:
            result_path = Path(tmp) / "result.json"
            result_path.write_text(json.dumps(sample_result(), ensure_ascii=False), encoding="utf-8")
            explicit = Path(tmp) / "view.md"
            proc = subprocess.run(
                [sys.executable, "-B", str(RENDERER), str(result_path), str(explicit)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("一个谨慎的标题", explicit.read_text(encoding="utf-8"))

            proc = subprocess.run(
                [sys.executable, "-B", str(RENDERER), str(result_path)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue((Path(tmp) / "bilingual.md").exists())

    def test_cli_rejects_non_object_result(self) -> None:
        with tempfile.TemporaryDirectory(prefix="render-tests-") as tmp:
            result_path = Path(tmp) / "result.json"
            result_path.write_text("[]", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-B", str(RENDERER), str(result_path), str(Path(tmp) / "view.md")],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("result must be a JSON object", proc.stderr)


if __name__ == "__main__":
    unittest.main()
