#!/usr/bin/env python3
"""Synthetic smoke test. Creates no persistent binary submission artifact."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def document_xml() -> str:
    paras = []
    for i in range(1, 9):
        tid = f"E{i:02d}"
        if i == 1:
            paras.append(f"""
<w:p>
  <w:commentRangeStart w:id="0"/>
  <w:r><w:t>{tid} We plan to test 3 samples; </w:t></w:r>
  <w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>the threshold remains to be validated.</w:t></w:r>
  <w:commentRangeEnd w:id="0"/>
  <w:r><w:commentReference w:id="0"/></w:r>
</w:p>""")
        else:
            paras.append(f"<w:p><w:r><w:t>{tid} We plan to test 3 samples; the threshold remains to be validated.</w:t></w:r></w:p>")
    table = """
<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Read-only context table.</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
"""
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W}"><w:body>{''.join(paras)}{table}<w:sectPr/></w:body></w:document>'''


def comments_xml() -> str:
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:comments xmlns:w="{W}"><w:comment w:id="0" w:author="Synthetic Editor"><w:p><w:r><w:t>Remove formulaic framing; preserve planned status.</w:t></w:r></w:p></w:comment></w:comments>'''


def make_docx(path: Path) -> None:
    content_types = '''<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>'''
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("word/document.xml", document_xml())
        zf.writestr("word/comments.xml", comments_xml())


def check_row(note: str) -> dict:
    return {"status": "pass", "note": note}


def make_result(extraction: dict) -> dict:
    by_loc = {p["locator"]: p for p in extraction["paragraphs"]}
    targets, evidence = [], []
    for i in range(1, 9):
        tid = f"E{i:02d}"
        loc = f"word/document.xml#body.p{i:04d}"
        original = by_loc[loc]["text"]
        replacement = f"{tid} We plan to test 3 samples; validation of the threshold remains pending."
        targets.append({
            "target_id": tid,
            "source_locator": loc,
            "original_text": original,
            "replacement_text": replacement,
            "disposition": "rewritten",
            "issue_addressed": "Synthetic clarity edit.",
            "change_summary": "Recast pending validation without changing status.",
            "editor_request": "Synthetic test only.",
            "highlighted_text": [x["text"] for x in by_loc[loc]["highlights"]],
            "protected_propositions": ["Testing is planned.", "There are 3 samples.", "Threshold validation is pending."],
            "approved_anchor_changes": [],
            "fidelity_check": {
                "facts": check_row("Test action, samples, and threshold are retained."),
                "numbers_units": check_row("3 is retained."),
                "terminology": check_row("Threshold and validation remain explicit."),
                "direction_comparison": {"status": "not_applicable", "note": "No directional comparison."},
                "conditions_exceptions": {"status": "not_applicable", "note": "No exception in fixture."},
                "research_status": check_row("Planned testing and pending validation remain explicit."),
                "citations_attribution": {"status": "not_applicable", "note": "No citation in fixture."},
                "evidence_relation": check_row("No result is claimed."),
                "claim_strength_scope": check_row("No strength or scope change."),
                "edit_scope": check_row("Only numbered fixture paragraph represented."),
                "new_content": check_row("No new source proposition."),
            },
        })
        evidence.append({
            "target_id": tid,
            "source_locator": loc,
            "source_excerpt": original,
            "basis": "Synthetic source paragraph and proposition mapping.",
            "comment_ids": by_loc[loc]["comment_ids"],
        })
    return {
        "case_id": "SYNTHETIC-SELFTEST",
        "result": {
            "task": "faithful_scientific_rewrite",
            "language": "en",
            "scope_statement": "Synthetic eight-target self-test.",
            "targets": targets,
        },
        "evidence": evidence,
        "status": "success",
        "uncertainties": [],
    }


def run() -> None:
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="faithful-rewrite-test-") as td:
        td = Path(td)
        docx = td / "fixture.docx"
        extracted = td / "extracted.json"
        md = td / "extracted.md"
        result = td / "result.json"
        report = td / "validation.json"
        make_docx(docx)
        subprocess.run([
            sys.executable, str(root / "scripts" / "extract_docx.py"), str(docx),
            "--json", str(extracted), "--markdown", str(md),
        ], check=True)
        ext = json.loads(extracted.read_text(encoding="utf-8"))
        assert ext["target_index"]["E01"] == ["word/document.xml#body.p0001"]
        p1 = ext["paragraphs"][0]
        assert p1["highlights"][0]["color"] == "yellow"
        assert p1["comments"][0]["author"] == "Synthetic Editor"
        assert any(p["locator"].endswith("tbl001.r001.c001.p001") for p in ext["paragraphs"])
        result.write_text(json.dumps(make_result(ext), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        subprocess.run([
            sys.executable, str(root / "scripts" / "validate_result.py"), str(result),
            "--extraction", str(extracted), "--report", str(report), "--strict",
        ], check=True)
        validation = json.loads(report.read_text(encoding="utf-8"))
        assert validation["strict_valid"] is True

        base = json.loads(result.read_text(encoding="utf-8"))

        def problem_codes(mutator) -> set:
            variant = copy.deepcopy(base)
            mutator(variant)
            variant_path = td / "variant.json"
            variant_report = td / "variant-report.json"
            variant_path.write_text(
                json.dumps(variant, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            subprocess.run([
                sys.executable, str(root / "scripts" / "validate_result.py"), str(variant_path),
                "--extraction", str(extracted), "--report", str(variant_report),
            ], check=False)
            data = json.loads(variant_report.read_text(encoding="utf-8"))
            return {p["code"] for p in data["problems"]}

        assert "missing_outer_fields" in problem_codes(lambda d: d.pop("uncertainties"))

        def bad_locator(d: dict) -> None:
            d["result"]["targets"][0]["source_locator"] = "word/document.xml#body.p9999"

        assert "unknown_locator" in problem_codes(bad_locator)

        def drop_number(d: dict) -> None:
            d["result"]["targets"][0]["replacement_text"] = (
                "E01 We plan to test samples; validation of the threshold remains pending."
            )

        assert "number_removed" in problem_codes(drop_number)

        def remove_status(d: dict) -> None:
            d["result"]["targets"][0]["replacement_text"] = (
                "E01 We tested 3 samples; validation of the threshold is complete."
            )

        assert "status_signal_removed" in problem_codes(remove_status)
        print("drift regressions: PASS")
    print("selftest: PASS")


if __name__ == "__main__":
    run()
