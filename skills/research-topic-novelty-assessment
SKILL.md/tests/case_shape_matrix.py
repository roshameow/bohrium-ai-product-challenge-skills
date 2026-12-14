#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Case-shape matrix: run the engine over 22 synthetic input shapes.

Every shape is a synthetic case (never an organizer case).  Each shape asserts
a specific, checkable outcome — status, classification, contract fields,
locator integrity — and the engine's own ``validate`` must pass on each one.

    python3 tests/case_shape_matrix.py
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
import zlib

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")
sys.path.insert(0, SCRIPTS)
import contract as C  # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []


def check(condition, label):
    global PASS, FAIL
    if condition:
        PASS += 1
    else:
        FAIL += 1
        FAILURES.append(label)
        print("FAIL: %s" % label)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def write_json(path, obj):
    write(path, json.dumps(obj, ensure_ascii=False, indent=2))


def make_pdf(text):
    stream = ("BT /F1 12 Tf 72 720 Td (%s) Tj ET" % text).encode("latin-1")
    packed = zlib.compress(stream)
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
               b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(packed)
               + packed + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for idx, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % idx + obj + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
              % (len(objects) + 1, xref))
    return out.getvalue()


def make_docx(paragraphs):
    xml = ('<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://'
           'schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>')
    for text, style in paragraphs:
        xml += ('<w:p><w:pPr><w:pStyle w:val="%s"/></w:pPr><w:r><w:t>%s'
                '</w:t></w:r></w:p>' % (style, text))
    xml += "</w:body></w:document>"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("[Content_Types].xml",
                    '<?xml version="1.0"?><Types xmlns="http://schemas.'
                    'openxmlformats.org/package/2006/content-types"/>')
        zf.writestr("word/document.xml", xml)
    return buffer.getvalue()


def run(name, case, files, spec=None, expect=None, validate=True, task=None):
    root = tempfile.mkdtemp(prefix="shape-%s-" % name)
    try:
        write_json(os.path.join(root, "case.json"), case)
        write(os.path.join(root, "task.md"),
              task if task is not None else "# synthetic shape %s\n" % name)
        for rel, content in (files or {}).items():
            full = os.path.join(root, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            if isinstance(content, bytes):
                with open(full, "wb") as handle:
                    handle.write(content)
            else:
                write(full, content)
        work = tempfile.mkdtemp(prefix="shape-work-")
        out = tempfile.mkdtemp(prefix="shape-out-")
        if spec is not None:
            write_json(os.path.join(work, "spec.json"), spec)
        proc = subprocess.run([sys.executable, "-B",
                               os.path.join(SCRIPTS, "assess.py"), "assess",
                               "--input", root, "--work", work, "--output", out],
                              capture_output=True, text=True, timeout=180)
        check(proc.returncode == 0, "%s: assess exits 0 (%s)"
              % (name, proc.stderr.strip()[:300]))
        result_path = os.path.join(out, "result.json")
        check(os.path.exists(result_path), "%s: result.json written" % name)
        if not os.path.exists(result_path):
            return
        result = json.load(open(result_path, encoding="utf-8"))
        check(isinstance(result.get("case_id"), str),
              "%s: case_id present" % name)
        check(isinstance(result.get("status_detail"), dict),
              "%s: status_detail present" % name)
        if expect:
            expect(name, result)
        if validate:
            vproc = subprocess.run([sys.executable, "-B",
                                    os.path.join(SCRIPTS, "assess.py"),
                                    "validate", "--input", root, "--work", work,
                                    "--output", out], capture_output=True,
                                   text=True, timeout=180)
            check(vproc.returncode == 0, "%s: validate passes (%s)"
                  % (name, (vproc.stdout + vproc.stderr).strip()[:300]))
    finally:
        shutil.rmtree(root, ignore_errors=True)


BASELINE_IDEA = ("We propose a causal graph neural network that predicts "
                 "single-cell perturbation responses and we expect it to "
                 "improve generalisation to unseen perturbations compared with "
                 "linear baselines.")
BASELINE_FILES = {
    "sources/a.md": "# Graph models\n\nWe present a graph neural network for "
                    "perturbation response prediction that improves error over "
                    "a linear baseline.\n",
    "sources/b.md": "# Contrastive pretraining\n\nA contrastive objective is "
                    "used to pretrain a transformer on single-cell data.\n",
    "sources/c.md": "# Causal discovery\n\nCausal discovery methods recover "
                    "directed graphs from perturbation screens; recovery is "
                    "below 30% of edges.\n",
    "sources/d.md": "# Public resource\n\nA public resource provides 1.2 "
                    "million cells with guide annotations but no directed "
                    "regulatory labels.\n",
    "sources/e.md": "# Limitations\n\nReported gains over linear baselines "
                    "are not significant under a perturbation-disjoint split.\n",
}


def main():
    def baseline_expect(name, result):
        check(result["status_detail"]["state"] in ("complete", "partial"),
              "%s: assessment is usable" % name)
        check(result["comparison_matrix"], "%s: comparison matrix" % name)
        check(result["evidence_matrix"], "%s: evidence matrix" % name)
        check(result["novelty"]["relative_to"] == "supplied_corpus_only",
              "%s: corpus-relative novelty" % name)
        check(len(result["sources"]) >= 2, "%s: sources indexed" % name)
        check(result["method"]["search_plan"]["queries"],
              "%s: search plan recorded" % name)

    # 1. markdown corpus + name->type contract
    run("md_name_type", {
        "case_id": "SHAPE-01",
        "research_idea": BASELINE_IDEA,
        "output_contract": {"summary": "string", "novelty": "object",
                            "feasibility": "object", "evidence": "array",
                            "status": "string"},
    }, BASELINE_FILES, expect=lambda n, r: (
        baseline_expect(n, r),
        check(r["summary"] is not None, "%s: summary filled" % n),
        check(isinstance(r["status"], str), "%s: status coerced to string" % n),
        check(r["contract_mapping"]["shape"] == "name_type_map",
              "%s: name->type contract detected" % n)))

    # 2. inline documents + JSON-schema contract
    run("inline_json_schema", {
        "case_id": "SHAPE-02",
        "research_idea": BASELINE_IDEA,
        "sources": [
            {"title": "Inline A", "abstract": "Graph neural networks predict "
             "single-cell perturbation responses."},
            {"title": "Inline B", "abstract": "Causal discovery from "
             "perturbation screens recovers directed edges."},
            {"title": "Inline C", "abstract": "Linear baselines remain strong "
             "on perturbation prediction."},
        ],
        "output_schema": {"properties": {
            "prior_art_comparison": {"type": "array"},
            "novelty_assessment": {"type": "object"},
            "research_question": {"type": "object"}},
            "required": ["prior_art_comparison", "novelty_assessment"]},
    }, {}, expect=lambda n, r: (
        baseline_expect(n, r),
        check(r["prior_art_comparison"], "%s: mapped array field" % n),
        check(r["novelty_assessment"], "%s: mapped object field" % n)))

    # 3. PDF-only corpus
    run("pdf_only", {
        "case_id": "SHAPE-03",
        "research_idea": ("We propose a causal graph neural network for "
                          "single-cell perturbation prediction."),
    }, {
        "sources/paper1.pdf": make_pdf(
            "We present a graph neural network that predicts single-cell "
            "perturbation responses with a fixed interaction graph."),
        "sources/paper2.pdf": make_pdf(
            "Causal discovery methods recover directed regulatory graphs but "
            "recovery remains below thirty percent of true edges."),
        "sources/paper3.pdf": make_pdf(
            "Linear baselines are competitive for perturbation response "
            "prediction under strict splits."),
        "sources/paper4.pdf": make_pdf(
            "Contrastive pretraining improves single-cell representations "
            "without providing causal structure."),
    }, expect=lambda n, r: (
        baseline_expect(n, r),
        check(len(r["sources"]) == 4, "%s: all four PDFs read" % n),
        check(any("pdf" == s.get("file_type") for s in r["sources"]),
              "%s: pdf file type recorded" % n)))

    # 4. DOCX + HTML
    run("docx_html", {
        "case_id": "SHAPE-04",
        "research_idea": BASELINE_IDEA,
    }, {
        "docs/report.docx": make_docx([
            ("Graph models for perturbations", "Heading1"),
            ("We train a graph neural network on paired control and perturbed "
             "cells and compare with a linear baseline.", "Normal"),
            ("Results show an eight percent error reduction, but the gain is "
             "not significant for small perturbations.", "Normal")]),
        "docs/page.html": "<html><body><h2>Contrastive models</h2><p>A "
                          "contrastive objective aligns augmented views of the "
                          "same cell.</p></body></html>",
        "docs/notes.txt": "Causal discovery benchmarks report low edge "
                          "recovery at realistic sample sizes.",
    }, expect=lambda n, r: (
        baseline_expect(n, r),
        check(any(s.get("file_type") == "docx" for s in r["sources"]),
              "%s: docx read" % n),
        check(any(s.get("file_type") == "html" for s in r["sources"]),
              "%s: html read" % n)))

    # 5. CSV/TSV corpus + structured records
    run("tabular_records", {
        "case_id": "SHAPE-05",
        "research_idea": BASELINE_IDEA,
        "records": [
            {"source_id": "S01", "field": "method", "quote":
             "graph neural network on paired control and perturbed cells"},
            {"source_id": "S02", "field": "evaluation", "quote":
             "mean absolute error on held-out perturbations"},
        ],
    }, {
        "data/screens.csv": "screen,cells,metric,value\nA,120000,mae,0.31\n"
                            "B,80000,mae,0.29\n",
        "data/metrics.tsv": "method\tmae\nlinear\t0.33\ngraph\t0.30\n",
    }, expect=lambda n, r: (
        baseline_expect(n, r),
        check(r["summary"]["corpus"]["records"] == 2, "%s: records counted" % n),
        check(any(s.get("file_type") == "csv" for s in r["sources"]),
              "%s: csv read" % n)))

    # 6. JSON list of documents + list-of-specs contract
    run("json_docs_list_contract", {
        "case_id": "SHAPE-06",
        "research_idea": BASELINE_IDEA,
        "output_contract": [
            {"name": "research_question", "type": "object"},
            {"name": "novelty", "type": "object"},
            {"name": "feasibility", "type": "object"},
            {"name": "evidence", "type": "array"}],
    }, {
        "corpus/library.json": json.dumps([
            {"title": "Doc 1", "abstract": "Graph neural network for "
             "perturbation response prediction."},
            {"title": "Doc 2", "abstract": "Causal discovery recovers directed "
             "regulatory graphs from screens."},
            {"title": "Doc 3", "abstract": "Linear baselines remain strong "
             "under perturbation-disjoint splits."}]),
    }, expect=lambda n, r: (
        baseline_expect(n, r),
        check(len([s for s in r["sources"] if s.get("file_type") == "json"]) == 3,
              "%s: json list expanded" % n),
        check(r["contract_mapping"]["shape"] == "list_of_specs",
              "%s: list-of-specs contract" % n)))

    # 7. Chinese corpus and Chinese contract names
    run("chinese_case", {
        "case_id": "SHAPE-07",
        "research_idea": ("我们提出一种因果图神经网络，用于预测单细胞扰动响应，"
                          "并预期其在未见扰动上的泛化优于线性基线。"),
        "claims": ["我们提出一种因果图神经网络来预测单细胞扰动响应。",
                   "我们构建了一个包含120万细胞的新数据集。"],
        "研究问题": "object",
        "创新性": "object",
        "可行性": "object",
        "状态": "string",
    }, {
        "sources/zh1.md": "# 图神经网络\n\n我们提出图神经网络预测单细胞扰动响应，"
                          "并在线性基线上取得误差下降。\n",
        "sources/zh2.md": "# 因果发现\n\n因果发现方法可以恢复有向调控图，"
                          "但在真实样本量下边恢复率低于30%。\n",
        "sources/zh3.md": "# 数据资源\n\n公开资源包含120万细胞与向导注释，"
                          "但没有有向调控标签。\n",
        "sources/zh4.md": "# 局限\n\n在严格划分下，图模型相对线性基线的提升不显著。\n",
    }, expect=lambda n, r: (
        check(len(r["sources"]) == 4, "%s: four zh sources" % n),
        check(r["research_question"]["testable_question"],
              "%s: zh question derived" % n),
        check(r["novelty"]["per_claim"], "%s: zh claims assessed" % n),
        check(r["contract_mapping"]["declared_fields"] and
              all(f in r for f in r["contract_mapping"]["declared_fields"]),
              "%s: zh contract fields present" % n)))

    # 8. empty input
    run("empty_input", {"case_id": "SHAPE-08"}, {},
        expect=lambda n, r: (
            check(r["status_detail"]["state"] == "refused",
                  "%s: empty input refused" % n),
            check(r["novelty"]["classification"] == "refused",
                  "%s: novelty refused" % n),
            check(r["exceptions"], "%s: refusal reason recorded" % n)))

    # 9. single source (thin corpus)
    run("thin_corpus", {
        "case_id": "SHAPE-09",
        "research_idea": BASELINE_IDEA,
    }, {"sources/only.md": "# Only\n\nA graph neural network on cells.\n"},
        expect=lambda n, r: (
            check(r["novelty"]["classification"] == "undetermined",
                  "%s: thin corpus undetermined" % n),
            check(r["status_detail"]["state"] == "complete",
                  "%s: thin corpus delivered, thinness disclosed" % n),
            check(r["status_detail"]["corpus_sufficient"] is False,
                  "%s: thinness still flagged" % n),
            check(r["status_detail"]["corpus_sufficient"] is False,
                  "%s: corpus sufficiency flagged" % n)))

    # 10. absolute firstness claim
    run("absolute_claim", {
        "case_id": "SHAPE-10",
        "research_idea": ("We propose the first causal graph neural network "
                          "for single-cell perturbation prediction ever built."),
        "claims": ["This is the first method that nobody has ever proposed "
                   "for causal perturbation prediction."],
    }, BASELINE_FILES, expect=lambda n, r: (
        check(r["novelty"]["per_claim"],
              "%s: absolute claim assessed" % n),
        check(r["novelty"]["per_claim"][0]["verdict"] == "undetermined",
              "%s: absolute claim undetermined" % n),
        check(r["novelty"]["absolute_novelty_refused"] == ["C1"],
              "%s: absolute novelty refused listed" % n)))

    # 11. nested schema + status string
    run("nested_schema_status", {
        "case_id": "SHAPE-11",
        "research_idea": BASELINE_IDEA,
        "output_contract": {"schema": {"properties": {
            "prior_art": {"type": "object"},
            "novelty": {"type": "object"},
            "feasibility": {"type": "object"},
            "uncertainty": {"type": "object"},
            "status": {"type": "string"}}, "required": ["novelty"]}},
    }, BASELINE_FILES, expect=lambda n, r: (
        baseline_expect(n, r),
        check(r["contract_mapping"]["shape"].startswith("schema_"),
              "%s: nested schema unwrapped" % n),
        check(isinstance(r["status"], str) and r["status"] in
              ("complete", "partial", "refused"),
              "%s: status string is the state" % n)))

    # 12. free-text contract
    run("free_text_contract", {
        "case_id": "SHAPE-12",
        "research_idea": BASELINE_IDEA,
        "output_contract": "Return JSON with fields: \"novelty\": object, "
                           "\"feasibility\": object, \"evidence\": array",
    }, BASELINE_FILES, expect=lambda n, r: (
        check(r["contract_mapping"]["declared_fields"],
              "%s: free-text fields parsed" % n),
        check("novelty" in r["contract_mapping"]["declared_fields"],
              "%s: novelty field present" % n)))

    # 13. spec override reaches complete
    spec = {
        "case_id": "SHAPE-13",
        "research_idea": ("We propose a causal graph neural network for "
                          "perturbation prediction."),
        "question": {
            "testable_question": "Does the causal graph reduce error on unseen "
                                 "perturbations?",
            "object": "causal graph neural network",
            "variables": ["graph structure", "error"],
            "comparison_baseline": "linear baseline",
            "expected_conclusion": "lower error",
            "falsification_conditions": ["no error reduction"],
            "scope": "single-cell screens",
            "operationalisation": ["MAE on held-out perturbations"]},
        "claims": [{"id": "K1", "text": "We propose a causal graph neural "
                                        "network for perturbation prediction.",
                    "type": "method",
                    "elements": ["causal", "graph", "perturb", "predict"]}],
        "premises": [{"id": "Q1", "category": "data",
                      "text": "A public resource provides 1.2 million cells.",
                      "declared_status": "available"}],
        "criteria": {"min_sources": 3},
    }
    run("spec_override", {
        "case_id": "SHAPE-13",
        "research_idea": "placeholder",
        "output_contract": {"novelty": "object", "feasibility": "object"},
    }, BASELINE_FILES, spec=spec, expect=lambda n, r: (
        check(r["status_detail"]["state"] == "complete",
              "%s: spec reaches complete" % n),
        check([c["claim_id"] for c in r["novelty"]["per_claim"]] == ["K1"],
              "%s: spec claims used" % n),
        check(r["feasibility"]["premises"][0]["premise_id"] == "Q1",
              "%s: spec premises used" % n)))

    # 14. malformed and binary files
    run("malformed_files", {
        "case_id": "SHAPE-14",
        "research_idea": BASELINE_IDEA,
    }, {
        "sources/bad.json": "{this is not json",
        "sources/junk.bin": b"\x00\x01\x02binary junk",
        "sources/ok.md": "# OK\n\nA graph model for perturbation prediction.\n",
        "sources/empty.md": "",
    }, expect=lambda n, r: (
        check(r["exceptions"], "%s: malformed files reported" % n),
        check(any("json_parse_failed" in str(e) for e in r["exceptions"]),
              "%s: bad json named" % n),
        check(r["status_detail"]["state"] in ("complete", "partial",
                                              "refused"),
              "%s: honest status for bad input" % n)))

    # 15. near-duplicate sources
    duplicate = "# Duplicate\n\nWe present a graph neural network for " \
                "perturbation response prediction.\n"
    run("duplicate_sources", {
        "case_id": "SHAPE-15",
        "research_idea": BASELINE_IDEA,
    }, {
        "sources/one.md": duplicate,
        "sources/two.md": duplicate,
        "sources/three.md": duplicate,
        "sources/four.md": "# Other\n\nCausal discovery recovers directed "
                           "graphs from screens.\n",
    }, expect=lambda n, r: (
        check(len(r["sources"]) == 4, "%s: duplicates all indexed" % n),
        check(len({s["sha1"] for s in r["sources"]}) == 2,
              "%s: duplicate hashes identical" % n)))

    # 16. off-topic-only corpus
    run("offtopic_only", {
        "case_id": "SHAPE-16",
        "research_idea": ("We propose a causal graph neural network for "
                          "single-cell perturbation prediction."),
    }, {
        "sources/climate.md": "# Climate\n\nRegional precipitation downscaling "
                              "with a multi-model ensemble.\n",
        "sources/soil.md": "# Soil\n\nSoil carbon turnover under warming.\n",
        "sources/optics.md": "# Optics\n\nLens aberration correction.\n",
        "sources/econ.md": "# Economics\n\nLabour market returns to schooling.\n",
    }, expect=lambda n, r: (
        check(any(row["decision"] == "excluded_distant"
                  for row in r["method"]["screening"]),
              "%s: distant sources excluded" % n),
        check(r["novelty"]["classification"] == "undetermined",
              "%s: unrelated corpus undetermined" % n)))

    # 17. no contract at all
    run("no_contract", {"case_id": "SHAPE-17",
                        "research_idea": BASELINE_IDEA}, BASELINE_FILES,
        expect=lambda n, r: (
            baseline_expect(n, r),
            check(r["contract_mapping"]["shape"] == "documented_default",
                  "%s: documented default used" % n),
            check(all(f["name"] in r for f in C.DEFAULT_FIELDS),
                  "%s: all default fields present" % n)))

    # 18. contract with only optional fields
    run("optional_contract", {
        "case_id": "SHAPE-18",
        "research_idea": BASELINE_IDEA,
        "output_contract": {
            "novelty": {"type": "object", "required": False},
            "feasibility": {"type": "object", "optional": True},
            "not_a_real_field": {"type": "string", "required": False}},
    }, BASELINE_FILES, expect=lambda n, r: (
        check(r["status_detail"]["unmapped_contract_fields"] == [],
              "%s: optional unmapped field does not force partial" % n),
        check(r["not_a_real_field"] is None,
              "%s: unmapped optional field left null" % n)))

    # 19. required field that cannot be mapped
    run("unmappable_required", {
        "case_id": "SHAPE-19",
        "research_idea": BASELINE_IDEA,
        "output_contract": {"novelty": "object",
                            "grant_number": {"type": "string",
                                             "required": True}},
    }, BASELINE_FILES, expect=lambda n, r: (
        check("grant_number" in r["status_detail"]["unmapped_contract_fields"],
              "%s: unmappable required field listed" % n),
        check(r["grant_number"] is None,
              "%s: unmappable field null, not invented" % n),
        check(r["status_detail"]["state"] == "complete",
              "%s: unmappable string field is disclosed, not downgraded" % n),
        check(any(a["component"] == "contract_mapping" for a in
                  r["status_detail"]["advisories"]),
              "%s: unmappable field disclosed as an advisory" % n)))

    # 20. long multi-section corpus
    long_sources = {}
    for i in range(12):
        body = "\n\n".join([
            "## Section %d" % j +
            "\n\nGraph neural networks for perturbation response prediction "
            "use propagated expression features; evaluation reports mean "
            "absolute error against a linear baseline. Causal discovery "
            "methods recover directed regulatory graphs with low precision. "
            "Contrastive pretraining aligns augmented single-cell views."
            for j in range(6)])
        long_sources["sources/long%02d.md" % i] = "# Long source %d\n\n%s\n" % (i, body)
    run("long_corpus", {"case_id": "SHAPE-20",
                        "research_idea": BASELINE_IDEA}, long_sources,
        expect=lambda n, r: (
            check(len(r["sources"]) == 12, "%s: twelve sources" % n),
            check(len(r["evidence_matrix"]) > 0, "%s: evidence rows" % n),
            check(r["status_detail"]["state"] in ("complete", "partial"),
                  "%s: usable status" % n)))

    # 21. the case question lives in task.md
    run("task_md_idea", {"case_id": "SHAPE-21"}, BASELINE_FILES,
        task="# Case brief\n\nResearch question: does a causal graph neural "
             "network predict unseen perturbation responses better than a "
             "linear baseline in single-cell screens?\n",
        expect=lambda n, r: (
            check(bool(r["research_question"]["testable_question"]),
                  "%s: question derived from task.md" % n),
            check(r["method"]["search_plan"]["queries"],
                  "%s: search plan built" % n)))

    # 22. contract declared as required-list + types map
    run("required_list_contract", {
        "case_id": "SHAPE-22",
        "research_idea": BASELINE_IDEA,
        "output_contract": {
            "required": ["novelty", "feasibility"],
            "types": {"novelty": "object", "feasibility": "object",
                      "evidence": "array"}},
    }, BASELINE_FILES, expect=lambda n, r: (
        check(r["contract_mapping"]["shape"] == "required_list",
              "%s: required-list contract detected" % n),
        check(r["novelty"] is not None and r["feasibility"] is not None,
              "%s: required fields mapped" % n),
        check(isinstance(r["evidence"], list), "%s: typed array filled" % n)))

    print("")
    if FAIL:
        print("case_shape_matrix: FAIL (%d passed, %d failed)"
              % (PASS, FAIL))
        for failure in FAILURES:
            print("  - %s" % failure)
        return 1
    print("case_shape_matrix: PASS (%d checks across 22 shapes)" % PASS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
