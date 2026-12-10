#!/usr/bin/env python3
"""End-to-end synthetic context-judgment test; persists no DOCX in the package."""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def document_xml() -> str:
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W}"><w:body>
<w:p><w:r><w:t>P99-1 The analysis found no difference between groups. </w:t></w:r><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>It is important to note that</w:t></w:r><w:ins w:id="1" w:author="Synthetic"><w:r><w:t> this null result applies only to the pilot sample.</w:t></w:r></w:ins></w:p>
<w:p><w:commentRangeStart w:id="0"/><w:r><w:t>P99-2 Method sequence: </w:t></w:r><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>First,</w:t></w:r><w:r><w:t> preprocess the records; </w:t></w:r><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>second,</w:t></w:r><w:r><w:t> estimate the model; </w:t></w:r><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>third,</w:t></w:r><w:r><w:t> evaluate on the held-out set.</w:t></w:r><w:commentRangeEnd w:id="0"/><w:r><w:commentReference w:id="0"/></w:r></w:p>
<w:tbl><w:tr><w:tc><w:p><w:r><w:t>P99-3 The association </w:t></w:r><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>may</w:t></w:r><w:r><w:t> reflect unmeasured confounding (Lee, 2024).</w:t></w:r><w:r><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr><w:footnoteReference w:id="1"/></w:r></w:p></w:tc></w:tr></w:tbl>
<w:sectPr/></w:body></w:document>'''


def chinese_group_xml() -> str:
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W}"><w:body>
<w:p><w:r><w:t>P99-4 研究内容从五个方面展开：</w:t></w:r><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>其一，</w:t></w:r><w:r><w:t>急性睡眠限制；其二，睡眠结构；其三，昼夜节律；其四，情绪反应；其五，恢复过程。</w:t></w:r></w:p>
<w:sectPr/></w:body></w:document>'''


def comments_xml() -> str:
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:comments xmlns:w="{W}"><w:comment w:id="0" w:author="Synthetic Editor"><w:p><w:r><w:t>Check whether the ordinal pattern is functional.</w:t></w:r></w:p></w:comment></w:comments>'''


def footnotes_xml() -> str:
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:footnotes xmlns:w="{W}"><w:footnote w:id="1"><w:p><w:r><w:t>Footnote context for the association.</w:t></w:r></w:p></w:footnote></w:footnotes>'''


def make_docx(path: Path, document=None) -> None:
    content_types = '''<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>'''
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("word/document.xml", document or document_xml())
        zf.writestr("word/comments.xml", comments_xml())
        zf.writestr("word/footnotes.xml", footnotes_xml())


def candidate(cid: str, loc: str, excerpt: str, decision: str, feature: str, function: str, rationale: str, edit_scope: str, preserve: list[str], do_not: list[str], formal_match: str = "confirmed") -> dict:
    return {
        "candidate_id": cid,
        "source_locators": [loc],
        "observed_feature": feature,
        "formal_match": formal_match,
        "decision": decision,
        "verdict": "应修改" if decision == "revise" else "应保留",
        "context_function": function,
        "rationale": rationale,
        "evidence_refs": [{"source_locator": loc, "source_excerpt": excerpt, "supports": rationale}],
        "handling_direction": {"action": "remove_or_reduce" if decision == "revise" else "retain", "edit_scope": edit_scope, "must_preserve": preserve, "do_not": do_not},
        "confidence": "high",
        "review_reason": None,
    }


def make_result(ext: dict) -> dict:
    by_loc = {p["locator"]: p for p in ext["paragraphs"]}
    l1 = "word/document.xml#body.p0001"
    l2 = "word/document.xml#body.p0002"
    l3 = "word/document.xml#body.tbl001.r001.c001.p001"
    rows = [
        candidate(
            "P99-1", l1, by_loc[l1]["text"], "revise", "generic emphasis before a repeated null-result boundary",
            "The surrounding clauses already state the result and pilot-sample limit; the emphasis adds no scientific relation.",
            "The highlighted emphasis is dispensable because the null result and scope limit remain explicit on both sides.",
            "only: the empty emphasis phrase before the stated null result", ["null result", "pilot-sample applicability limit"],
            ["do not delete the scope limitation", "do not change the null result"],
        ),
        candidate(
            "P99-2", l2, by_loc[l2]["text"], "keep", "three ordinals in one declared candidate group",
            "The ordinals encode an executable preprocessing-modeling-evaluation sequence.",
            "Each marker maps to a distinct method phase, so the pattern is functional rather than decorative parallelism.",
            "none: retain the method-order markers", ["preprocess → estimate → held-out evaluation order", "three distinct phases"],
            ["do not merge phases", "do not output three candidate rows"], formal_match="confirmed",
        ),
        candidate(
            "P99-3", l3, by_loc[l3]["text"], "keep", "modal hedge attached to a cited interpretation",
            "The hedge limits an observational association and keeps the citation attached to a possible explanation.",
            "Removing the hedge would strengthen association into an unsupported explanation and weaken the evidence boundary.",
            "none: retain the evidential hedge", ["association rather than causation", "possible confounding", "Lee, 2024 attribution"],
            ["do not upgrade may to certainty", "do not move or remove the citation"], formal_match="surface_only",
        ),
    ]
    evidence = []
    for row in rows:
        ref = row["evidence_refs"][0]
        evidence.append({"candidate_id": row["candidate_id"], "source_locator": ref["source_locator"], "source_excerpt": ref["source_excerpt"], "basis": ref["supports"]})
    return {
        "case_id": "P99",
        "result": {"task": "scientific_writing_context_judgment", "language": "en", "scope_statement": "Synthetic three-candidate context judgment; no rewriting.", "candidate_order": ["P99-1", "P99-2", "P99-3"], "candidates": rows, "review_items": []},
        "evidence": evidence,
        "status": "success",
        "uncertainties": [],
    }


def run_validator(root: Path, result: Path, extraction: Path, case_json: Path, report: Path, strict: bool = False) -> int:
    cmd = [sys.executable, str(root / "scripts" / "validate_result.py"), str(result), "--extraction", str(extraction), "--case-json", str(case_json), "--expected-ids", "P99-1,P99-2,P99-3", "--report", str(report)]
    if strict:
        cmd.append("--strict")
    return subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL).returncode


def run_group_case(root: Path, td: Path, name: str, case: dict) -> dict:
    docx = td / f"{name}.docx"
    case_json = td / f"{name}.json"
    extraction = td / f"{name}-extraction.json"
    make_docx(docx, chinese_group_xml())
    case["case_id"] = "P99"
    case["material"] = {"path": docx.name, "sha256": hashlib.sha256(docx.read_bytes()).hexdigest()}
    case_json.write_text(json.dumps(case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    subprocess.run([sys.executable, str(root / "scripts" / "extract_docx.py"), str(docx), "--case-json", str(case_json), "--json", str(extraction)], check=True, stdout=subprocess.DEVNULL)
    return json.loads(extraction.read_text(encoding="utf-8"))


def run() -> None:
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="context-judgment-test-") as td_raw:
        td = Path(td_raw)
        docx, case_json = td / "fixture.docx", td / "input.json"
        extraction, markdown = td / "extraction.json", td / "extraction.md"
        result, report = td / "result.json", td / "validation.json"
        make_docx(docx)
        case_json.write_text(json.dumps({
            "case_id": "P99",
            "material": {"path": "fixture.docx", "sha256": hashlib.sha256(docx.read_bytes()).hexdigest()},
            "candidate_groups": [{
                "id": "P99-2", "scope": "three ordinals are one candidate",
                "paragraph_anchor": "Method sequence", "members": ["First,", "second,", "third,"],
                "label_on": "first_member",
                "reference_boundary": "functional within-paragraph sequence",
            }],
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        subprocess.run([sys.executable, str(root / "scripts" / "extract_docx.py"), str(docx), "--case-json", str(case_json), "--json", str(extraction), "--markdown", str(markdown)], check=True, stdout=subprocess.DEVNULL)
        ext = json.loads(extraction.read_text(encoding="utf-8"))
        assert ext["source"]["declared_sha256_match"] is True
        assert list(ext["candidate_index"]) == ["P99-1", "P99-2", "P99-3"]
        assert ext["candidate_groups"][0]["mapping_status"] == "mapped"
        assert ext["candidate_groups"][0]["highlight_completeness"] == "complete"
        assert len(ext["paragraphs"][1]["highlights"]) == 3
        assert ext["paragraphs"][1]["comments"][0]["author"] == "Synthetic Editor"
        assert any("tbl001" in x for x in ext["candidate_index"]["P99-3"])
        assert any("footnotes.xml" in p["locator"] and "Footnote context" in p["text"] for p in ext["paragraphs"])

        base = make_result(ext)
        result.write_text(json.dumps(base, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        assert run_validator(root, result, extraction, case_json, report, strict=True) == 0
        assert json.loads(report.read_text(encoding="utf-8"))["strict_valid"] is True

        def codes(mutator) -> set[str]:
            variant = copy.deepcopy(base)
            mutator(variant)
            vp, rp = td / "variant.json", td / "variant-report.json"
            vp.write_text(json.dumps(variant, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            run_validator(root, vp, extraction, case_json, rp)
            return {x["code"] for x in json.loads(rp.read_text(encoding="utf-8"))["problems"]}

        assert "candidate_coverage" in codes(lambda d: d["result"]["candidates"].pop(1))
        assert "duplicate_candidates" in codes(lambda d: d["result"]["candidates"].append(copy.deepcopy(d["result"]["candidates"][0])))
        assert "verdict_mismatch" in codes(lambda d: d["result"]["candidates"][0].update({"verdict": "应保留"}))
        assert "rewrite_field_forbidden" in codes(lambda d: d["result"]["candidates"][0].update({"replacement_text": "forbidden"}))
        assert "evidence_excerpt_mismatch" in codes(lambda d: d["result"]["candidates"][0]["evidence_refs"][0].update({"source_excerpt": "fabricated excerpt"}))
        assert "evidence_excerpt_mismatch" in codes(lambda d: d["result"]["candidates"][0]["evidence_refs"][0].update({"source_excerpt": "P99-1"}))
        assert "candidate_fields" in codes(lambda d: d["result"]["candidates"][0].update({"extra": "not allowed"}))
        assert "edit_scope_not_directive" in codes(lambda d: d["result"]["candidates"][0]["handling_direction"].update({"edit_scope": "The result is now more concise"}))
        assert "replacement_prose_in_scope" in codes(lambda d: d["result"]["candidates"][0]["handling_direction"].update({"edit_scope": "only: The result is now more concise"}))
        assert "bad_uncertainties" in codes(lambda d: d.update({"uncertainties": [3]}))
        assert "bad_decision" in codes(lambda d: d["result"]["candidates"][0].update({"decision": "needs_review"}))
        assert "binary_has_review_reason" in codes(lambda d: d["result"]["candidates"][0].update({"review_reason": "why"}))
        assert "duplicate_locators" in codes(lambda d: d["result"]["candidates"][0].update({"source_locators": [d["result"]["candidates"][0]["source_locators"][0]] * 2}))
        assert "candidate_locator_mismatch" in codes(
            lambda d: d["result"]["candidates"][1].update({"source_locators": [d["result"]["candidates"][0]["source_locators"][0]]})
        )
        assert "bad_candidate_order_id" in codes(lambda d: d["result"]["candidate_order"].__setitem__(0, "BOGUS"))
        assert "candidate_source_order" in codes(lambda d: d["result"]["candidates"].reverse())
        assert "complete_requires_success" in codes(lambda d: d.update({"status": "partial"}))
        assert "missing_candidate_context_ref" in codes(
            lambda d: d["result"]["candidates"][0]["evidence_refs"].__setitem__(0, {
                "source_locator": "word/document.xml#body.tbl001.r001.c001.p001",
                "source_excerpt": "P99-3 The association may reflect unmeasured confounding (Lee, 2024).",
                "supports": "distant context only",
            })
        )
        assert "outer_evidence_wrong_context" in codes(
            lambda d: d["evidence"][0].update({
                "source_locator": "word/document.xml#body.tbl001.r001.c001.p001",
                "source_excerpt": "P99-3 The association may reflect unmeasured confounding (Lee, 2024).",
            })
        )

        no_source_report = td / "no-source-report.json"
        subprocess.run([sys.executable, str(root / "scripts" / "validate_result.py"), str(result), "--report", str(no_source_report)], check=False, stdout=subprocess.DEVNULL)
        no_source_codes = {x["code"] for x in json.loads(no_source_report.read_text(encoding="utf-8"))["problems"]}
        assert {"extraction_required", "case_json_required"} <= no_source_codes

        no_inventory = copy.deepcopy(ext)
        no_inventory["candidate_index"] = {}
        no_inventory["candidate_groups"] = []
        no_inventory_path = td / "no-inventory-extraction.json"
        no_inventory_path.write_text(json.dumps(no_inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        no_inventory_report = td / "no-inventory-report.json"
        subprocess.run([
            sys.executable, str(root / "scripts" / "validate_result.py"), str(result),
            "--extraction", str(no_inventory_path), "--case-json", str(case_json),
            "--report", str(no_inventory_report),
        ], check=False, stdout=subprocess.DEVNULL)
        assert "no_candidate_inventory" in {x["code"] for x in json.loads(no_inventory_report.read_text(encoding="utf-8"))["problems"]}

        partial = copy.deepcopy(base)
        removed = partial["result"]["candidates"].pop(0)
        partial["result"]["review_items"].append({"candidate_id": removed["candidate_id"], "source_locators": removed["source_locators"], "classification": "needs_review", "reason": "candidate context is missing", "required_evidence": "the complete preceding paragraph"})
        partial["status"] = "partial"
        partial_path, partial_report = td / "partial.json", td / "partial-report.json"
        partial_path.write_text(json.dumps(partial, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        assert run_validator(root, partial_path, extraction, case_json, partial_report, strict=True) == 0

        def review_but_success(d: dict) -> None:
            removed = d["result"]["candidates"].pop(0)
            d["result"]["review_items"].append({"candidate_id": removed["candidate_id"], "source_locators": removed["source_locators"], "classification": "needs_review", "reason": "candidate context is missing", "required_evidence": "the complete preceding paragraph"})

        review_codes = codes(review_but_success)
        assert "success_not_binary_complete" in review_codes and "review_requires_partial" in review_codes

        bad_case = td / "bad-hash.json"
        bad_case.write_text(json.dumps({"case_id": "P99", "material": {"path": "fixture.docx", "sha256": "0" * 64}}, indent=2) + "\n", encoding="utf-8")
        bad_run = subprocess.run([sys.executable, str(root / "scripts" / "extract_docx.py"), str(docx), "--case-json", str(bad_case), "--json", str(td / "bad-extraction.json")], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        assert bad_run.returncode == 3

        incomplete_case = td / "incomplete-group.json"
        incomplete_case.write_text(json.dumps({"case_id": "P99", "material": {"path": "fixture.docx"}, "candidate_groups": [{"id": "P99-2", "paragraph_anchor": "Method sequence", "members": ["First,", "second,", "third,", "fourth,"]}]}, indent=2) + "\n", encoding="utf-8")
        incomplete_extraction = td / "incomplete-extraction.json"
        subprocess.run([sys.executable, str(root / "scripts" / "extract_docx.py"), str(docx), "--case-json", str(incomplete_case), "--json", str(incomplete_extraction)], check=True, stdout=subprocess.DEVNULL)
        assert json.loads(incomplete_extraction.read_text(encoding="utf-8"))["candidate_groups"][0]["mapping_status"] == "needs_review"

        first_member_group = run_group_case(root, td, "first-member-group", {
            "candidate_groups": [{
                "id": "P99-4", "scope": "first-member label represents the whole Chinese ordinal group",
                "paragraph_anchor": "研究内容从五个方面展开", "members": ["其一，", "其二，", "其三，", "其四，", "其五，"],
                "label_on": "first_member",
            }],
        })
        assert first_member_group["candidate_groups"][0]["mapping_status"] == "mapped"
        assert first_member_group["candidate_groups"][0]["highlight_completeness"] == "partial"
        assert first_member_group["candidate_index"]["P99-4"] == ["word/document.xml#body.p0001"]

        anchor_fallback = run_group_case(root, td, "anchor-fallback", {
            "candidate_groups": [{
                "id": "P99-4", "scope": "members locate the group when the anchor text differs",
                "paragraph_anchor": "不存在的锚点", "members": ["其一，", "其二，", "其三，", "其四，", "其五，"],
                "label_on": "first_member",
            }],
        })
        assert anchor_fallback["candidate_groups"][0]["mapping_status"] == "mapped"
        assert anchor_fallback["candidate_groups"][0]["mapping_diagnostics"][0]["anchor_present"] is False

        missing_member = run_group_case(root, td, "missing-member", {
            "candidate_groups": [{
                "id": "P99-4", "scope": "declared sixth member is absent",
                "paragraph_anchor": "研究内容从五个方面展开", "members": ["其一，", "其二，", "其三，", "其四，", "其五，", "其六，"],
                "label_on": "first_member",
            }],
        })
        assert missing_member["candidate_groups"][0]["mapping_status"] == "needs_review"

        empty_members = run_group_case(root, td, "empty-members", {
            "candidate_groups": [{"id": "P99-9", "scope": "no members declared", "members": []}],
        })
        assert empty_members["candidate_groups"][0]["mapping_status"] == "needs_review"
        assert empty_members["candidate_index"]["P99-9"] == []

        unlabeled_docx = td / "unlabeled-highlight.docx"
        unlabeled_xml = document_xml().replace(
            "<w:sectPr/>",
            '<w:p><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>Unlabelled script candidate</w:t></w:r></w:p><w:sectPr/>'
        )
        make_docx(unlabeled_docx, unlabeled_xml)
        unlabeled_case = td / "unlabeled-highlight.json"
        unlabeled_case.write_text(json.dumps({"case_id": "P99", "material": {"path": unlabeled_docx.name, "sha256": hashlib.sha256(unlabeled_docx.read_bytes()).hexdigest()}}, indent=2) + "\n", encoding="utf-8")
        unlabeled_extraction = td / "unlabeled-highlight-extraction.json"
        subprocess.run([sys.executable, str(root / "scripts" / "extract_docx.py"), str(unlabeled_docx), "--case-json", str(unlabeled_case), "--json", str(unlabeled_extraction)], check=True, stdout=subprocess.DEVNULL)
        unlabeled_data = json.loads(unlabeled_extraction.read_text(encoding="utf-8"))
        assert len(unlabeled_data["unassigned_highlights"]) == 1
        unlabeled_report = td / "unlabeled-highlight-report.json"
        subprocess.run([sys.executable, str(root / "scripts" / "validate_result.py"), str(result), "--extraction", str(unlabeled_extraction), "--case-json", str(unlabeled_case), "--expected-ids", "P99-1,P99-2,P99-3", "--report", str(unlabeled_report), "--strict"], check=False, stdout=subprocess.DEVNULL)
        assert "unassigned_highlight" in {x["code"] for x in json.loads(unlabeled_report.read_text(encoding="utf-8"))["problems"]}

        example_run = subprocess.run([sys.executable, str(root / "scripts" / "validate_result.py"), str(root / "examples" / "synthetic_result.json"), "--structural-only"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        assert example_run.returncode == 0

        print("selftest: PASS (binary revise/keep, hash match, grouped mapping incl. first-member/partial highlights, review separation, inventory/order/traceability/no-rewrite regressions, example validation)")


if __name__ == "__main__":
    run()
