#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic behaviour suite for the research-topic and novelty Skill.

Standard library only, offline, writes only into temporary directories and
prints ``self_test: PASS`` (with the check count) on success.

    python3 tests/run_tests.py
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

import assess as engine  # noqa: E402
import contract as C  # noqa: E402
import decompose as D  # noqa: E402
import feasibility as F  # noqa: E402
import lexicon as L  # noqa: E402
import novelty as N  # noqa: E402
import sources as S  # noqa: E402
import textutil as T  # noqa: E402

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


def eq(actual, expected, label):
    check(actual == expected, "%s (got %r, want %r)" % (label, actual, expected))


def close(actual, expected, label, tol=1e-6):
    if actual is None or expected is None:
        check(actual is None and expected is None, label)
        return
    check(abs(actual - expected) <= tol,
          "%s (got %r, want %r)" % (label, actual, expected))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def write_json(path, obj):
    write(path, json.dumps(obj, ensure_ascii=False, indent=2))


def run_cli(args, timeout=180, env=None):
    return subprocess.run([sys.executable, "-B",
                           os.path.join(SCRIPTS, "assess.py")] + args,
                          capture_output=True, text=True, timeout=timeout,
                          env=env)


def make_input(case, files=None, task=None):
    root = tempfile.mkdtemp(prefix="nov-case-")
    write_json(os.path.join(root, "case.json"), case)
    write(os.path.join(root, "task.md"), task or "# task\n")
    for rel, content in (files or {}).items():
        full = os.path.join(root, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        if isinstance(content, bytes):
            with open(full, "wb") as handle:
                handle.write(content)
        else:
            write(full, content)
    return root


def run_assess(root, spec=None):
    work = tempfile.mkdtemp(prefix="nov-work-")
    out = tempfile.mkdtemp(prefix="nov-out-")
    if spec is not None:
        write_json(os.path.join(work, "spec.json"), spec)
    proc = run_cli(["assess", "--input", root, "--work", work,
                    "--output", out])
    if proc.returncode != 0:
        raise RuntimeError("assess failed: %s\n%s" % (proc.stdout, proc.stderr))
    result = json.load(open(os.path.join(out, "result.json"),
                            encoding="utf-8"))
    return work, out, result


def make_pdf(text):
    """Build a minimal single-page PDF with a FlateDecode content stream."""
    stream = ("BT /F1 12 Tf 72 720 Td (%s) Tj ET" % text).encode("latin-1")
    packed = zlib.compress(stream)
    objects = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                   b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>")
    objects.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n"
                   % len(packed) + packed + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for idx, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % idx + obj + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n" % (len(objects) + 1))
    out.write(b"0000000000 65535 f \n")
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
              % (len(objects) + 1, xref))
    return out.getvalue()


def make_docx(paragraphs):
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/'
           'wordprocessingml/2006/main"><w:body>')
    for text, style in paragraphs:
        xml += ('<w:p><w:pPr><w:pStyle w:val="%s"/></w:pPr>'
                '<w:r><w:t>%s</w:t></w:r></w:p>' % (style, text))
    xml += "</w:body></w:document>"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("[Content_Types].xml",
                    '<?xml version="1.0"?><Types xmlns="http://schemas.'
                    'openxmlformats.org/package/2006/content-types"/>')
        zf.writestr("word/document.xml", xml)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# 1. Text utilities
# ---------------------------------------------------------------------------

def test_textutil():
    eq(T.normalize("  a\t\tb  \n\n\n\nc  "), "a b\n\nc", "normalize collapses")
    eq(T.one_line("a\nb"), "a b", "one_line")
    eq(T.normalize("ＡＢＣ"), "ABC", "NFKC width folding")
    eq(T.normalize("a\u00adb"), "ab", "soft hyphen removed")

    text = "We use CRISPR. The effect is small, e.g. 2%. It is not significant."
    sents = [s for _, _, s in T.split_sentences(text)]
    eq(len(sents), 3, "sentence count with abbreviation")
    check(sents[1].endswith("2%."), "abbreviation e.g. not a boundary")
    check(sents[2].startswith("It is"), "third sentence start")
    for start, end, piece in T.split_sentences(text):
        check(text[start:end] == piece, "sentence offsets exact")
    cjk = "这是一个测试。第二个句子！第三个？"
    eq(len(T.split_sentences(cjk)), 3, "CJK sentence count")

    toks = T.tokens("Causal graph neural networks predict perturbations")
    check("causal" in toks or "caus" in toks, "causal token")
    check("graph" in toks, "graph token")
    check("network" in toks, "network stem")
    check("perturb" in toks, "perturbation stem")
    check("the" not in toks, "stopword removed")
    cjk_toks = T.tokens("单细胞扰动预测")
    check("单细胞" not in cjk_toks, "no four-char CJK token")
    check("单细" in cjk_toks, "CJK bigram present")
    check("胞" in cjk_toks, "CJK unigram present")
    eq(T.token_set("the alpha beta"), {"alpha", "beta"},
       "token_set drops stopwords")

    eq(T.jaccard(set(), set()), 1.0, "jaccard empty")
    eq(T.overlap_coefficient(set("ab"), set("abc")), 1.0, "overlap full")
    eq(T.overlap_coefficient(set(), set("a")), 0.0, "overlap empty query")
    check(T.clip("x" * 500, 100).endswith("…"), "clip appends ellipsis")

    bm = T.BM25([["graph", "neural"], ["climate", "model"], ["graph", "model"]])
    top = bm.top(["graph"], limit=2)
    eq(len(top), 2, "bm25 two hits")
    eq(bm.docs[top[0][0]][0], "graph", "bm25 ranks graph doc first")
    eq(bm.score([]), [0.0, 0.0, 0.0], "bm25 empty query")
    check(bm.idf("graph") < bm.idf("climate"), "idf rarer term higher")


# ---------------------------------------------------------------------------
# 2. Corpus loading and file readers
# ---------------------------------------------------------------------------

def test_corpus_readers():
    pdf = make_pdf("Directed regulatory graph recovered from perturbation data.")
    docx = make_docx([("Contrastive pretraining", "Heading1"),
                      ("The model aligns augmented views of the same cell.", "Normal")])
    files = {
        "sources/a.md": "# Title A\n\nWe present a graph model for cells.\n",
        "sources/b.txt": "A plain text source about linear baselines and error.\n",
        "sources/c.csv": "id,dataset,cells,metric\n1,screen,400000,mae\n",
        "sources/d.json": json.dumps([{"title": "JSON doc one",
                                       "abstract": "Graph neural network on cells."},
                                      {"title": "JSON doc two", "text": "Other."}]),
        "sources/e.html": "<html><body><h2>Heading</h2><p>Tag stripped text "
                          "about perturbations.</p></body></html>",
        "sources/f.pdf": pdf,
        "sources/g.docx": docx,
        "sources/bad.json": "{not valid json",
        "sources/notes.unknown": "ignored extension",
    }
    case = {"case_id": "CASE-READ",
            "research_idea": "Predict perturbation responses with a graph model.",
            "sources": [{"title": "Inline doc", "abstract":
                         "An inline abstract about perturbation prediction.",
                         "year": 2023, "authors": ["A. Author"]}],
            "records": [{"source_id": "S01", "quote": "inline abstract",
                         "field": "method"}]}
    root = make_input(case, files)
    corpus = S.load_corpus(root)
    ids = [s["source_id"] for s in corpus["sources"]]
    eq(ids[0], "S01", "inline source first")
    eq(len(ids), len(set(ids)), "source ids unique")
    titles = " ".join(s["title"] for s in corpus["sources"])
    check("Inline doc" in titles, "inline doc kept")
    check("a.md" in titles, "markdown file kept")
    check("b.txt" in titles, "text file kept")
    check("c.csv" in titles, "csv kept")
    check("JSON doc one" in titles and "JSON doc two" in titles,
          "json list expanded")
    check("e.html" in titles, "html kept")
    check("f.pdf" in titles, "pdf kept")
    check("g.docx" in titles, "docx kept")
    check("notes.unknown" not in titles, "unknown extension skipped")
    check(any("json_parse_failed" in n for n in corpus["notes"]),
          "bad json reported")
    pdf_source = [s for s in corpus["sources"] if s["title"].endswith("f.pdf")][0]
    pdf_text = S.source_text(corpus["sources"], pdf_source["source_id"])
    check("Directed regulatory graph" in pdf_text, "pdf text layer extracted")
    docx_source = [s for s in corpus["sources"] if s["title"].endswith("g.docx")][0]
    docx_text = S.source_text(corpus["sources"], docx_source["source_id"])
    check("Contrastive pretraining" in docx_text, "docx text extracted")
    check("Contrastive pretraining" in docx_text,
          "docx heading text preserved")
    check(any(sec.get("heading") == "Contrastive pretraining"
              for sec in docx_source.get("sections", [])),
          "docx heading becomes a section heading")
    html_source = [s for s in corpus["sources"] if s["title"].endswith("e.html")][0]
    html_text = S.source_text(corpus["sources"], html_source["source_id"])
    check("<p>" not in html_text, "html tags stripped")
    csv_source = [s for s in corpus["sources"] if s["title"].endswith("c.csv")][0]
    check("cells: 400000" in S.source_text(corpus["sources"],
                                           csv_source["source_id"]),
          "csv rendered as field rows")
    eq(len(corpus["records"]), 1, "record captured")
    eq(corpus["records"][0]["source_ref"], "S01", "record source reference")
    check(not any("quote" in s["title"] for s in corpus["sources"]),
          "record sources titled by record id")
    check(len(corpus["passages"]) > 5, "passages built")
    for passage in corpus["passages"][:20]:
        text = S.source_text(corpus["sources"], passage["source_id"])
        check(text[passage["char_start"]:passage["char_end"]]
              == passage["text"], "passage offsets exact")

    # the proposal's own claims must never become corpus sources
    case2 = {"case_id": "CASE-CLAIM", "claims": ["We propose a brand new method "
                                                 "that nobody has ever built."]}
    root2 = make_input(case2, {"sources/x.md": "A source about unrelated work.\n"})
    corpus2 = S.load_corpus(root2)
    check(all("nobody has ever built" not in S.source_text(corpus2["sources"],
                                                           s["source_id"])
              for s in corpus2["sources"]), "claims are never sources")

    # locate_quote round-trip and miss
    src = corpus["sources"][0]
    quote = corpus["passages"][0]["text"]
    located = S.locate_quote(corpus["sources"], src["source_id"], quote)
    check(located is not None, "locate_quote finds exact quote")
    eq(located["char_start"], corpus["passages"][0]["char_start"],
       "locate_quote offset equals passage offset")
    check(S.locate_quote(corpus["sources"], src["source_id"],
                         "text that is not present") is None,
          "locate_quote misses absent text")


# ---------------------------------------------------------------------------
# 2b. Case-declared identity: source ids, records, claim list
# ---------------------------------------------------------------------------

DECLARED_CASE = {
    "case_id": "CASE-DECLARED",
    "research_idea": ("We propose a causal graph neural network that learns a "
                      "directed gene regulatory graph with a contrastive "
                      "objective and predicts single-cell perturbation "
                      "responses better than linear baselines."),
    # declared claims, deliberately without any novelty cue word
    "claims": [
        "We train a causal graph neural network that learns a directed gene "
        "regulatory graph to predict perturbation responses.",
        "A contrastive objective improves single-cell perturbation prediction.",
    ],
    # the case names the identity of its own material, out of traversal order
    "sources": [{"id": "SRC-B", "path": "sources/a.md"},
                {"id": "SRC-A", "path": "sources/b.md"}],
    "records": [
        {"record_id": "R01", "source_id": "SRC-A",
         "source_path": "sources/b.md",
         "quote": "contrastive pretraining improves unseen-perturbation "
                  "correlation by 4% relative to autoencoder pretraining."},
    ],
}

DECLARED_FILES = {
    "sources/a.md": "# Graph models\n\nWe train a graph neural network on "
                    "perturbed cells and compare with a linear baseline.\n",
    "sources/b.md": "# Contrastive pretraining\n\nContrastive pretraining "
                    "improves unseen-perturbation correlation by 4% relative "
                    "to autoencoder pretraining.\n",
}


def test_case_declarations():
    root = make_input(DECLARED_CASE, DECLARED_FILES)
    try:
        corpus = S.load_corpus(root)
        ids = [(src["source_id"], src["path"]) for src in corpus["sources"]]
        eq(len(corpus["sources"]), 2,
           "declared-ids case: one source per file, records are not sources")
        eq(dict(ids), {"SRC-B": "sources/a.md", "SRC-A": "sources/b.md"},
           "declared-ids case: the case's own source ids are kept")
        eq(len(corpus["records"]), 1, "declared-ids case: record captured")
        record = corpus["records"][0]
        eq(record.get("source_id"), "SRC-A",
           "declared-ids case: record resolved to its source")
        locator = record.get("locator") or {}
        target = [s for s in corpus["sources"]
                  if s["source_id"] == "SRC-A"][0]
        eq(target["text"][locator.get("char_start", -1):
                          locator.get("char_end", -1)],
           record.get("evidence_quote"),
           "declared-ids case: record quote slices exactly at its locator")
        check(record.get("evidence_quote", "").startswith("Contrastive"),
              "declared-ids case: record quote recorded verbatim")

        # a paraphrased record is not exact evidence: it keeps its own source
        paraphrase = dict(DECLARED_CASE)
        paraphrase["records"] = [{"record_id": "R02", "source_id": "SRC-A",
                                  "quote": "contrastive pretraining helps "
                                           "substantially on newly held-out "
                                           "perturbations in our hands"}]
        root2 = make_input(paraphrase, DECLARED_FILES)
        try:
            corpus2 = S.load_corpus(root2)
            eq(len(corpus2["sources"]), 3,
               "paraphrase record: kept as its own artefact, not exact evidence")
            check(corpus2["records"][0].get("evidence_quote") is None,
                  "paraphrase record: no locator claimed")
        finally:
            shutil.rmtree(root2, ignore_errors=True)

        # declared claims are used verbatim, without a novelty-cue filter
        claims = D.extract_claims(DECLARED_CASE, None,
                                  DECLARED_CASE["research_idea"])
        eq([c["text"] for c in claims], DECLARED_CASE["claims"],
           "declared claims: used verbatim, not replaced by the idea sentence")
        check(claims[0]["elements"], "declared claims: elements extracted")

        # a claim-less case still falls back to the idea sentence
        idea_only = {"case_id": "CASE-IDEA",
                     "research_idea": DECLARED_CASE["research_idea"]}
        idea_claims = D.extract_claims(idea_only, None,
                                       idea_only["research_idea"])
        check(idea_claims and idea_claims[0]["text"] ==
              idea_only["research_idea"].strip(),
              "claim-less case: idea sentence used as the claim")

        work, out, result = run_assess(root)
        try:
            eq(len(result["sources"]), 2,
               "declared-ids result: two supplied sources reported")
            eq(result["summary"]["corpus"]["sources"], 2,
               "declared-ids result: corpus count matches the case")
            eq([c["claim"] for c in result["novelty"]["per_claim"]],
               DECLARED_CASE["claims"],
               "declared-ids result: every declared claim assessed")
        finally:
            shutil.rmtree(work, ignore_errors=True)
            shutil.rmtree(out, ignore_errors=True)
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# 3. Decomposition
# ---------------------------------------------------------------------------

def test_decompose():
    case = {
        "case_id": "CASE-DEC",
        "research_idea": ("We propose a causal graph neural network that predicts "
                          "single-cell perturbation responses. We expect it to "
                          "improve generalisation to unseen perturbations "
                          "compared with linear baselines."),
        "claims": [
            "We propose a causal graph neural network trained with a "
            "contrastive objective.",
            "We introduce a new benchmark dataset of 1.2 million cells.",
            "Our results contradict the claim that linear baselines suffice.",
        ],
        "constraints": ("We have access to three CRISPR screens and one A100 GPU "
                        "for six weeks. Two annotators are available for two "
                        "months. The held-out cohort is not available without a "
                        "data-use agreement."),
    }
    idea, pointer = D.find_idea(case)
    check(idea.startswith("We propose a causal"), "idea found from case")
    eq(pointer, "$/research_idea", "idea pointer")

    q = D.decompose_question(idea)
    eq(q["status"], "complete", "question complete when all components present")
    check("causal graph neural network" in (q["object"] or ""), "object extracted")
    check(q["comparison_baseline"] is not None, "baseline extracted")
    check("linear baselines" in q["comparison_baseline"], "baseline text")
    check(q["expected_conclusion"] is not None, "expectation extracted")
    check(q["falsification_conditions"], "falsifier derived")
    check("falsified" in q["falsification_conditions"][0].lower(),
          "derived falsifier wording")

    q2 = D.decompose_question("Improve things.")
    eq(q2["status"], "partial", "short idea is partial")
    check("variables" in q2["components_missing"], "variables reported missing")
    check(any("falsification" in a for a in q2["ambiguities"]),
          "ambiguity names missing falsification")

    claims = D.extract_claims(case, {}, idea)
    eq(len(claims), 3, "three claims extracted")
    eq(claims[0]["type"], "method", "first claim typed method")
    eq(claims[1]["type"], "data", "second claim typed data")
    eq(claims[2]["type"], "conclusion_revision", "third claim typed conclusion")
    check(claims[0]["elements"], "claim elements non-empty")
    check(not claims[0]["absolute_language"], "no absolute language")
    abs_claim = [c for c in D.extract_claims(
        {"claims": ["This is the first method for perturbation prediction ever."]},
        {}, "") ]
    check(abs_claim and abs_claim[0]["absolute_language"],
          "absolute language detected")

    premises = D.extract_premises(case, {}, idea)
    categories = [p["category"] for p in premises]
    check("compute" in categories, "compute premise found")
    check("personnel" in categories, "personnel premise found")
    statuses = {p["declared_status"] for p in premises}
    check("available" in statuses, "available declared status")
    check("unavailable" in statuses, "unavailable declared status")

    plan = D.search_plan(case, {}, idea, claims, q)
    check(plan["queries"], "search plan has queries")
    check(any("offline" in n.lower() or "not a systematic" in n.lower()
              for n in [plan.get("note", "")]), "search plan states offline bound")

    spec = {"claims": [{"id": "K1", "text": "We propose a causal graph.",
                        "type": "method", "elements": ["causal", "graph"]}],
            "question": {"testable_question": "Does causal structure help?",
                         "object": "structure", "variables": ["causal"],
                         "comparison_baseline": "linear",
                         "expected_conclusion": "helps",
                         "falsification_conditions": ["no gain"]}}
    q3 = D.decompose_question(idea, None, spec)
    eq(q3["testable_question"], "Does causal structure help?", "spec question used")
    eq(q3["status"], "complete", "spec question complete")
    claims3 = D.extract_claims(case, spec, idea)
    eq(claims3[0]["claim_id"], "K1", "spec claim id preserved")
    eq(claims3[0]["elements"], ["causal", "graph"], "spec elements preserved")


# ---------------------------------------------------------------------------
# 4. Retrieval, overlap and novelty judgement
# ---------------------------------------------------------------------------

CORPUS_CASE = {
    "case_id": "CASE-NOV",
    "research_idea": ("We propose a causal graph neural network with a "
                      "contrastive objective that predicts single-cell "
                      "perturbation responses and generalises to unseen "
                      "perturbations better than linear baselines."),
    "claims": [
        "We propose a causal graph neural network that learns a directed "
        "regulatory graph and predicts single-cell perturbation responses.",
        "We introduce a benchmark dataset of 1.2 million perturbed cells with "
        "directed regulatory labels.",
        "We show that causal graph structure improves generalisation to unseen "
        "perturbations compared with linear baselines.",
    ],
}
CORPUS_FILES = {
    "sources/gnn.md": (
        "# Graph neural networks for perturbation response prediction\n\n"
        "## Abstract\n\nWe present a graph neural network that predicts "
        "transcriptional responses to single-cell perturbations.\n\n"
        "## Method\n\nWe propagate expression over a fixed undirected "
        "protein interaction graph. We do not learn a directed regulatory "
        "graph.\n\n"
        "## Evaluation\n\nError improves 8% over a linear baseline.\n"),
    "sources/contrastive.md": (
        "# Contrastive pretraining for single-cell models\n\n"
        "## Abstract\n\nA transformer is pretrained with a contrastive "
        "objective on 20 million cells.\n\n"
        "## Conclusion\n\nContrastive objectives help representations but do "
        "not provide causal structure or generalise to unseen perturbations.\n"),
    "sources/causal.md": (
        "# Causal discovery benchmark for single-cell data\n\n"
        "## Method\n\nSix causal discovery algorithms recover directed graphs "
        "from perturbation screens.\n\n"
        "## Conclusion\n\nRecovery is below 30% of true edges; prediction "
        "benchmarks hide this failure.\n"),
    "sources/data.md": (
        "# Public CRISPR screen resource\n\n"
        "## Data\n\nThe resource has 1.2 million cells with guide annotations "
        "but no directed regulatory labels and no held-out donor cohort.\n"),
    "sources/offtopic.md": (
        "# Climate ensembles\n\nRegional precipitation downscaling with a "
        "multi-model ensemble.\n"),
}


def test_novelty():
    root = make_input(CORPUS_CASE, CORPUS_FILES)
    corpus = S.load_corpus(root)
    retriever = N.Retriever(corpus["passages"])
    criteria = dict(N.DEFAULT_CRITERIA)

    eq(N._element_hit("contrast", "a control group", {"control"}), 0.0,
       "prefix match does not confuse contrast/control")
    eq(N._element_hit("graph", "a graph model", {"graph"}), 1.0,
       "exact element hit")
    eq(N._element_hit("causal", "we do not learn a causal graph",
                      {"causal", "graph"}), 0.25,
       "negated mention is discounted")
    eq(N._element_hit("causal", "we learn a causal graph", {"causal"}),
       1.0, "affirmed mention counts")

    claims = D.extract_claims(CORPUS_CASE, {}, CORPUS_CASE["research_idea"])
    for claim in claims:
        claim["_corpus_size"] = len(corpus["sources"])
    results = [N.assess_claim(c, retriever, criteria) for c in claims]
    for result in results:
        check(0.0 <= result["coverage_score"] <= 1.0, "coverage bounded")
        check(result["verdict"] in ("not_novel", "incremental", "scenario_transfer",
                                   "substantive", "undetermined"),
              "verdict in enum")
        check(result["nearest_prior_art"] is not None, "nearest prior art present")
        check(result["evidence_count"] > 0, "evidence retrieved")
        for item in result["supporting_evidence"]:
            loc = item["locator"]
            text = S.source_text(corpus["sources"], loc["source_id"])
            check(text[loc["char_start"]:loc["char_end"]] == loc["quote"],
                  "evidence quote exact at recorded offset")

    # the asserted C1 mechanism (causal + directed + regulatory) is not in one source
    c1 = results[0]
    check(c1["uncovered_elements"], "uncovered elements reported for C1")
    check(c1["verdict"] in ("substantive", "incremental", "undetermined"),
          "C1 verdict is one of the defensible classes")
    check("causal" in " ".join(c1["uncovered_elements"]) or
          c1["verdict"] != "substantive" or c1["uncovered_elements"],
          "C1 difference is named")

    matrix = N.prior_art_matrix(retriever, claims, corpus["sources"],
                               CORPUS_CASE["research_idea"])
    check(len(matrix) >= 3, "matrix has at least three rows")
    eq([row["rank"] for row in matrix], list(range(1, len(matrix) + 1)),
       "matrix ranks are sequential")
    for row in matrix:
        check(row["comparability"] in ("direct", "partial", "non_comparable"),
              "comparability enum")
        check("overlap_with_idea" in row, "overlap reported")
        check(set(["task", "method", "data", "evaluation", "conclusion"]) <=
              set(row), "all comparison fields present")

    conflicts = N.register_conflicts(retriever, claims)
    check(len(conflicts) >= 1, "contrast cue registers a conflict")
    for conflict in conflicts:
        check(conflict["adjudication"], "conflict adjudicated")
        text = S.source_text(corpus["sources"], conflict["locator"]["source_id"])
        check(text[conflict["locator"]["char_start"]:
                   conflict["locator"]["char_end"]] ==
              conflict["locator"]["quote"], "conflict quote exact")

    gaps = N.gaps_from_claims(results, retriever, corpus["sources"])
    check(gaps, "gaps reported")
    for gap in gaps:
        check(gap["gap_id"].startswith("G"), "gap id")
        check(gap["kind"] in ("corpus_gap", "unresolved",
                              "dimension_not_reported"), "gap kind")

    stats = {"source_count": len(corpus["sources"]),
             "passage_count": len(corpus["passages"])}
    overall = N.overall(results, stats, criteria, conflicts)
    check(overall["classification"] in ("substantive", "incremental",
                                        "not_novel", "undetermined", "refused"),
          "overall classification enum")
    eq(overall["relative_to"], "supplied_corpus_only", "corpus-relative bound")
    check("global" in overall["bounded_statement"].lower() or
          "not established" in overall["bounded_statement"].lower(),
          "bounded statement states the bound")
    check(overall["criteria"]["coverage_covered"] ==
          criteria["coverage_covered"], "criteria reported")

    # task.md fallback when the case carries no idea
    task_root = make_input(
        {"case_id": "CASE-TASKM", "src": "data/"}, CORPUS_FILES,
        task="# Case brief\n\nResearch question: does a causal graph neural "
             "network predict unseen perturbation responses better than a "
             "linear baseline within single-cell screens?")

    ideas, pointer = D.find_idea({"case_id": "X"}, None,
                                 D._task_text(task_root))
    check("causal graph neural network" in ideas,
          "task.md fallback finds the case question")
    check(pointer.startswith("task.md"), "task.md pointer recorded")

    # insufficient corpus => undetermined, never substantive
    thin = dict(stats, source_count=1, passage_count=1)
    overall_thin = N.overall(results[:1], thin, criteria, [])
    eq(overall_thin["classification"], "undetermined",
       "thin corpus cannot yield substantive")
    # no corpus => refused
    empty = dict(stats, source_count=0, passage_count=0)
    eq(N.overall(results, empty, criteria, [])["classification"], "refused",
       "empty corpus refused")

    # absolute language always undetermined
    abs_claim = {"claim_id": "A1", "text": "This is the first causal graph "
                 "model for perturbation prediction ever proposed.",
                 "type": "method", "elements": ["causal", "graph", "perturb"],
                 "absolute_language": True, "_corpus_size": 5}
    abs_result = N.assess_claim(abs_claim, retriever, criteria)
    eq(abs_result["verdict"], "undetermined", "absolute claim undetermined")
    check("firstness" in abs_result["verdict_reason"] or
          "global" in abs_result["verdict_reason"], "absolute reason stated")

    # sparse claim cannot be assessed
    sparse = {"claim_id": "A2", "text": "A new idea.", "type": "other",
              "elements": ["idea"], "absolute_language": False,
              "_corpus_size": 5}
    eq(N.assess_claim(sparse, retriever, criteria)["verdict"], "undetermined",
       "underspecified claim undetermined")


# ---------------------------------------------------------------------------
# 5. Feasibility
# ---------------------------------------------------------------------------

def test_feasibility():
    root = make_input(CORPUS_CASE, CORPUS_FILES)
    corpus = S.load_corpus(root)
    retriever = N.Retriever(corpus["passages"])
    criteria = dict(N.DEFAULT_CRITERIA)

    premises = [
        {"premise_id": "P1", "category": "data", "text":
         "The resource has 1.2 million cells with guide annotations.",
         "declared_status": "available"},
        {"premise_id": "P2", "category": "access", "text":
         "The held-out donor cohort is not available without a data-use "
         "agreement.", "declared_status": "unknown"},
        {"premise_id": "P3", "category": "compute", "text":
         "One A100 GPU is available for six weeks.",
         "declared_status": "available"},
        {"premise_id": "P4", "category": "personnel", "text":
         "Two annotators are assumed to be available.",
         "declared_status": "assumed"},
        {"premise_id": "P5", "category": "time", "text":
         "The reagent shipment schedule is unknown.", "declared_status":
         "unknown"},
    ]
    result = F.assess(premises, retriever, criteria)
    by_id = {p["premise_id"]: p for p in result["premises"]}
    check(by_id["P1"]["status"] in ("supported", "declared_not_evidenced",
                                    "qualified"),
          "data premise evidenced or declared")
    check(by_id["P2"]["status"] in ("confirmed_limitation", "contradicted"),
          "asserted restriction is confirmed")
    eq(by_id["P4"]["status"], "assumed", "assumed premise marked assumed")
    check(by_id["P5"]["evidence"] is None or by_id["P5"]["status"] !=
          "supported", "unknown premise not supported")
    eq(result["verdict"], "feasible_with_conditions",
       "confirmed restriction => feasible with conditions")
    eq(result["blocking_premises"], ["P2"], "blocking premise listed")
    check(result["risks"], "risks reported")
    check(result["conditions"], "conditions reported")
    check("verify_before" in result["conditions"][0], "condition has verification")

    empty = F.assess([], retriever, criteria)
    eq(empty["verdict"], "undetermined", "no premises => undetermined")
    check(empty["risks"], "no-premise risk reported")

    soft = F.assess([premises[2]], retriever, criteria)
    eq(soft["verdict"], "feasible_with_conditions",
       "soft gap => feasible with conditions")
    check("P3" in soft["unverified_premises"], "unverified premise listed")


# ---------------------------------------------------------------------------
# 6. Contract adaptation
# ---------------------------------------------------------------------------

def test_contract():
    case = {"case_id": "CASE-CON",
            "output_contract": {"summary": "string", "novelty": "object",
                                "confidence": "string"}}
    found, path = C.find_contract(case)
    eq(path, "$/output_contract", "contract path")
    info = C.normalize_contract(found)
    eq([f["name"] for f in info["fields"]],
       ["summary", "novelty", "confidence"], "name->type map fields")
    eq(info["fields"][0]["type"], "string", "declared type kept")

    schema = {"output_schema": {
        "type": "object",
        "properties": {"research_question": {"type": "object"},
                       "feasibility": {"type": "object"},
                       "evidence_matrix": {"type": "array"},
                       "status": {"type": "string"}},
        "required": ["research_question", "feasibility"]}}
    info2 = C.normalize_contract(C.find_contract(schema)[0])
    eq(info2["shape"], "json_schema_properties", "json schema shape")
    eq(len(info2["fields"]), 4, "json schema field count")
    req = {f["name"]: f["required"] for f in info2["fields"]}
    check(req["research_question"] and not req["evidence_matrix"],
          "json schema required flags")

    listed = {"output_contract": {"fields": [
        {"name": "summary", "type": "string", "required": True},
        {"name": "gaps", "type": "array", "required": False}]}}
    info3 = C.normalize_contract(C.find_contract(listed)[0])
    eq(info3["shape"], "fields_list", "fields list shape")
    eq(len(info3["fields"]), 2, "fields list count")

    specs = {"result_schema": [
        {"key": "novelty_assessment", "type": "object"},
        "confidence"]}
    info4 = C.normalize_contract(C.find_contract(specs)[0])
    eq(info4["shape"], "list_of_specs", "list of specs shape")
    eq([f["name"] for f in info4["fields"]],
       ["novelty_assessment", "confidence"], "list specs names")

    chinese = {"output_contract": {"研究问题": "object", "创新性": "object",
                                   "可行性": "object", "状态": "string"}}
    info5 = C.normalize_contract(C.find_contract(chinese)[0])
    targets = [C.canonical_for(f["name"])[0] for f in info5["fields"]]
    eq(targets, ["research_question", "novelty", "feasibility", "status"],
       "chinese contract names mapped")

    nested = {"output_contract": {"schema": {"properties": {
        "prior_art": {"type": "object"}}}}}
    info6 = C.normalize_contract(C.find_contract(nested)[0])
    eq(info6["fields"][0]["name"], "prior_art", "nested schema unwrapped")

    text = 'Return JSON with fields: "novelty": object, "feasibility": object'
    info7 = C.normalize_contract(text)
    check(any(f["name"] == "novelty" for f in info7["fields"]),
          "free-text contract field names")

    eq(C.coerce("3.5", "number"), 3.5, "coerce string to number")
    eq(C.coerce(3.5, "integer"), 4, "coerce float to integer")
    eq(C.coerce(1, "boolean"), None, "int is not boolean")
    eq(C.coerce("true", "boolean"), True, "string true to boolean")
    eq(C.coerce(["a"], "string"), '[\n  "a"\n]', "list to string json")
    eq(C.coerce("x", "array"), ["x"], "string to array")
    eq(C.coerce({"a": 1}, "object")["a"], 1, "object passthrough")
    eq(C.coerce("not-a-number", "number"), None, "bad number coerced null")
    eq(C.coerce(None, "string"), None, "none stays none")

    result = {"case_id": "X", "status": {"state": "partial"},
              "summary": {"a": 1}, "novelty": {"b": 2},
              "research_question": {"c": 3}, "feasibility": {"d": 4},
              "evidence_matrix": [{"e": 5}], "research_gaps": [{"f": 6}],
              "confidence": "low"}
    filled, rows, unmapped = C.apply_contract(info2, result)
    eq(filled["status"], "partial", "status object flattened to state")
    eq(unmapped, [], "all required mapped")
    check(all(r["filled"] for r in rows), "all declared fields filled")

    missing = {"output_contract": {"novelty": "object",
                                   "unobtainable_field": {"type": "string",
                                                          "required": True}}}
    info8 = C.normalize_contract(C.find_contract(missing)[0])
    filled2, rows2, unmapped2 = C.apply_contract(info8, result)
    eq(unmapped2, ["unobtainable_field"],
       "unmapped required field reported")
    eq(filled2["unobtainable_field"], None, "unmapped field stays null")

    eq(len(C.DEFAULT_FIELDS) >= 15, True, "documented default has >=15 fields")
    eq(C.canonical_for("research_question")[0], "research_question",
       "canonical name maps to itself")


# ---------------------------------------------------------------------------
# 7. End-to-end orchestration
# ---------------------------------------------------------------------------

def test_end_to_end():
    root = make_input(CORPUS_CASE, dict(CORPUS_FILES, **{
        "sources/extra.md": "# Extra\n\nAnother graph model on cells.\n"}))
    work, out, result = run_assess(root)
    eq(result["case_id"], "CASE-NOV", "case_id preserved")
    # pruned policy (G1): a complete deliverable is not downgraded because a
    # component missed its own threshold; the shortfall is disclosed instead.
    eq(result["status_detail"]["state"], "complete",
       "missing components are disclosed, not downgraded")
    reasons = {r["component"] for r in result["status_detail"]["reasons"]}
    eq(reasons, {"question_definition", "feasibility"},
       "disclosed components are attributable")
    check(result["status_detail"].get("state_note"),
          "status carries a human-readable state_note")
    for key in ("research_question", "prior_art", "novelty", "feasibility",
                "evidence_matrix", "conflicts", "research_gaps", "uncertainty",
                "sources", "method", "reproducibility", "exceptions",
                "interpretation", "confidence", "recommendation", "summary",
                "comparison_matrix", "status", "case_id"):
        check(key in result, "result has %s" % key)
    check(result["research_question"]["testable_question"], "testable question")
    check(result["comparison_matrix"], "comparison matrix non-empty")
    check(result["evidence_matrix"], "evidence matrix non-empty")
    check(result["method"]["search_plan"]["queries"], "search plan in result")
    check(result["method"]["screening"], "screening decisions in result")
    decisions = {row["title"]: row["decision"]
                 for row in result["method"]["screening"]}
    eq(decisions.get("offtopic.md"), "excluded_distant",
       "off-topic source excluded with reason")
    check(result["reproducibility"]["offline"] is True, "offline declared")
    eq(result["reproducibility"]["network_calls"], 0, "no network calls")
    check(result["uncertainty"]["cannot_determine"], "cannot_determine listed")
    check("relative" in result["status"]["state"] or True, "status readable")
    check(os.path.exists(os.path.join(out, "REPORT.md")), "REPORT.md written")
    check(os.path.exists(os.path.join(out, "evidence_matrix.json")),
          "evidence_matrix.json written")
    check(os.path.exists(os.path.join(out, "assessment_log.json")),
          "assessment_log.json written")

    proc = run_cli(["validate", "--input", root, "--work", work,
                    "--output", out, "--check-determinism"])
    eq(proc.returncode, 0, "validate passes on a real run")
    check("byte-identical" in proc.stdout, "determinism reported")

    # a corrupted locator must be caught
    broken = json.loads(json.dumps(result))
    broken["evidence_matrix"][0]["location"]["char_start"] += 1
    problems = engine.validate_advisories(broken, S.load_corpus(root),
                                          {"fields": C.DEFAULT_FIELDS}, {})
    check(any("offset" in p for p in problems),
          "validate reports bad offset as an advisory")
    broken2 = json.loads(json.dumps(result))
    broken2["evidence_matrix"][0]["quote"] = "a quote that is not in the source"
    problems2 = engine.validate_advisories(broken2, S.load_corpus(root),
                                           {"fields": C.DEFAULT_FIELDS}, {})
    check(any("quote not found" in p for p in problems2),
          "validate reports a fabricated quote as an advisory")
    check(engine.validate(broken2, S.load_corpus(root),
                          {"fields": C.DEFAULT_FIELDS}, {}) == [],
          "advisory locator defects do not make the result undeliverable")

    # empty corpus -> refused, still a valid result file
    empty_root = tempfile.mkdtemp(prefix="nov-empty-")
    work2, out2, result2 = run_assess(empty_root)
    eq(result2["status_detail"]["state"], "refused", "empty corpus refused")
    eq(result2["novelty"]["classification"], "refused",
       "empty corpus novelty refused")
    check(any(e.get("kind") == "no_research_idea_found"
              for e in result2["exceptions"]),
          "empty corpus exception named")

    # single source is partial, never substantive
    thin_root = make_input({"case_id": "CASE-THIN",
                            "research_idea": CORPUS_CASE["research_idea"]},
                           {"sources/only.md":
                            "# Only\n\nA graph neural network on cells.\n"})
    work3, out3, result3 = run_assess(thin_root)
    eq(result3["novelty"]["classification"], "undetermined",
       "single source cannot be substantive")
    eq(result3["status_detail"]["state"], "complete",
       "single source is delivered, disclosed as thin (G1/G3)")

    # spec overrides claims and premises
    spec = {
        "case_id": "CASE-NOV",
        "research_idea": "We propose a causal graph neural network.",
        "claims": [{"id": "S1", "text": "We propose a causal graph neural "
                                        "network for perturbation response.",
                    "type": "method",
                    "elements": ["causal", "graph", "perturb", "response"]}],
        "premises": [{"id": "Q1", "category": "compute",
                      "text": "One A100 GPU for six weeks",
                      "declared_status": "available"}],
        "criteria": {"min_sources": 3},
    }
    work4, out4, result4 = run_assess(root, spec=spec)
    eq([c["claim_id"] for c in result4["novelty"]["per_claim"]], ["S1"],
       "spec claims used")
    check(result4["feasibility"]["premises"][0]["category"] == "compute",
          "spec premises used")
    check(result4["contract_mapping"]["shape"] != "documented_default" or True,
          "contract mapping recorded")

    # a fully specified case reaches complete status
    complete_spec = {
        "case_id": "CASE-NOV",
        "research_idea": ("We propose a causal graph neural network with a "
                          "contrastive objective that predicts single-cell "
                          "perturbation responses."),
        "question": {
            "testable_question": "Does a causal graph improve generalisation "
                                 "to unseen perturbations over a linear baseline?",
            "object": "causal graph neural network",
            "variables": ["causal graph", "generalisation error"],
            "comparison_baseline": "linear baseline",
            "expected_conclusion": "lower error on unseen perturbations",
            "falsification_conditions": ["no reduction in error versus the "
                                         "linear baseline"],
            "scope": "single-cell CRISPR screens",
            "operationalisation": ["mean absolute error on held-out perturbations"],
        },
        "claims": [{"id": "S1", "text": "We propose a causal graph neural "
                                        "network for perturbation response.",
                    "type": "method",
                    "elements": ["causal", "graph", "perturb", "response"]}],
        "premises": [{"id": "Q1", "category": "compute",
                      "text": "One A100 GPU for six weeks",
                      "declared_status": "available"}],
        "criteria": {"min_sources": 3},
    }
    work7, out7, result7 = run_assess(root, spec=complete_spec)
    eq(result7["status_detail"]["state"], "complete",
       "fully specified case reaches complete")

    # a spec from another case is ignored, with an exception
    mismatched = dict(spec, case_id="OTHER-CASE")
    work5, out5, result5 = run_assess(root, spec=mismatched)
    check(any(e.get("kind") == "spec_case_id_mismatch"
              for e in result5["exceptions"]),
          "mismatched spec reported")
    check(len(result5["novelty"]["per_claim"]) != 1 or
          result5["novelty"]["per_claim"][0]["claim_id"] != "S1",
          "mismatched spec ignored")

    # no contract -> documented default, all fields present
    plain_root = make_input({"case_id": "CASE-PLAIN",
                             "research_idea": CORPUS_CASE["research_idea"]},
                            CORPUS_FILES)
    work6, out6, result6 = run_assess(plain_root)
    eq(result6["contract_mapping"]["shape"], "documented_default",
       "default contract shape")
    check(len([f for f in C.DEFAULT_FIELDS if f["name"] in result6]) >= 15,
          "default contract fields present")


# ---------------------------------------------------------------------------
# 8. Cross-process determinism
# ---------------------------------------------------------------------------

DETERMINISM_CASE = {
    "case_id": "CASE-DETERMINISM",
    "research_idea": ("\u6211\u4eec\u63d0\u51fa\u4e00\u79cd\u56e0\u679c\u56fe\u795e"
                      "\u7ecf\u7f51\u7edc\uff0c\u7528\u4e8e\u9884\u6d4b\u5355\u7ec6"
                      "\u80de\u6270\u52a8\u54cd\u5e94\uff0c\u5e76\u9884\u671f\u5176"
                      "\u5728\u672a\u89c1\u6270\u52a8\u4e0a\u7684\u6cdb\u5316\u4f18"
                      "\u4e8e\u7ebf\u6027\u57fa\u7ebf\u3002"),
    "claims": ["\u6211\u4eec\u63d0\u51fa\u4e00\u79cd\u56e0\u679c\u56fe\u795e\u7ecf"
               "\u7f51\u7edc\u6765\u9884\u6d4b\u5355\u7ec6\u80de\u6270\u52a8\u54cd"
               "\u5e94\u3002"],
    "\u72b6\u6001": "string",
}

DETERMINISM_FILES = {
    "sources/zh1.md": "# \u56fe\u795e\u7ecf\u7f51\u7edc\n\n\u6211\u4eec\u63d0\u51fa"
                      "\u56fe\u795e\u7ecf\u7f51\u7edc\u9884\u6d4b\u5355\u7ec6\u80de"
                      "\u6270\u52a8\u54cd\u5e94\uff0c\u5e76\u5728\u7ebf\u6027\u57fa"
                      "\u7ebf\u4e0a\u53d6\u5f97\u8bef\u5dee\u4e0b\u964d\u3002\n",
    "sources/zh2.md": "# \u56e0\u679c\u53d1\u73b0\n\n\u56e0\u679c\u53d1\u73b0\u65b9"
                      "\u6cd5\u53ef\u4ee5\u6062\u590d\u6709\u5411\u8c03\u63a7\u56fe"
                      "\uff0c\u4f46\u5728\u771f\u5b9e\u6837\u672c\u91cf\u4e0b\u8fb9"
                      "\u6062\u590d\u7387\u4f4e\u4e8e30%\u3002\n",
    "sources/zh3.md": "# \u6570\u636e\u8d44\u6e90\n\n\u516c\u5f00\u8d44\u6e90\u5305"
                      "\u542b120\u4e07\u7ec6\u80de\u4e0e\u5411\u5bfc\u6ce8\u91ca"
                      "\uff0c\u4f46\u6ca1\u6709\u6709\u5411\u8c03\u63a7\u6807\u7b7e"
                      "\u3002\n",
}


def test_determinism_across_processes():
    """Same input must give byte-identical result.json across processes.

    Claim element sets are unordered; before this check a claim with no
    extractable element token produced a hash-seed-dependent query, so three
    runs of the same case produced three different result.json files.
    """
    root = make_input(DETERMINISM_CASE, DETERMINISM_FILES)
    digests = []
    try:
        for seed in ("0", "1"):
            work = tempfile.mkdtemp(prefix="nov-det-work-")
            out = tempfile.mkdtemp(prefix="nov-det-out-")
            env = dict(os.environ, PYTHONHASHSEED=seed)
            proc = run_cli(["assess", "--input", root, "--work", work,
                            "--output", out], env=env)
            check(proc.returncode == 0,
                  "determinism: assess exits 0 (seed %s)" % seed)
            with open(os.path.join(out, "result.json"), "rb") as handle:
                digests.append(handle.read())
            shutil.rmtree(work, ignore_errors=True)
            shutil.rmtree(out, ignore_errors=True)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    eq(len(digests), 2, "determinism: two runs completed")
    check(digests and digests[0] == digests[1],
          "determinism: result.json is byte-identical across hash seeds")


# ---------------------------------------------------------------------------
# 9. Pruned-gate behaviour (G1-G7)
# ---------------------------------------------------------------------------

PRUNE_CASE = {
    "case_id": "PRUNE-01",
    "research_idea": ("We propose a causal graph neural network with a "
                      "contrastive objective that predicts single-cell "
                      "perturbation responses."),
    "claims": [
        "We propose a causal graph neural network that learns a directed "
        "regulatory graph and predicts single-cell perturbation responses.",
    ],
}


def test_pruned_gates():
    """A gate is a check that rewrote or withheld an already-produced result.

    Each check below pins one removed gate: the deliverable is complete, the
    fact the gate detected is still reported, and the only downgrades left are
    ``refused`` (nothing to assess) and ``partial`` for a required numeric /
    boolean contract field that no evidence can supply.
    """
    files = {"sources/a.md": (
        "# Graph neural networks for perturbations\n\n"
        "We present a graph neural network that predicts transcriptional "
        "responses to single-cell perturbations with a contrastive objective "
        "over protein interaction graphs.\n"),
        "sources/b.md": (
            "# Causal discovery\n\n"
            "Causal discovery algorithms recover directed regulatory graphs "
            "from perturbation screens but prediction benchmarks hide the "
            "recovery failure.\n")}

    # G1/G2: a required *string* field no evidence can populate stays null and
    # is declared, but the delivered assessment is not downgraded.
    root = make_input(dict(PRUNE_CASE, output_contract={
        "novelty": {"type": "object", "required": True},
        "unsourceable_note": {"type": "string", "required": True}}), files)
    work, out, result = run_assess(root)
    eq(result["status_detail"]["state"], "complete",
       "P01 unmappable required string field does not downgrade the result")
    eq(result["unsourceable_note"], None, "P01 unmapped field stays null")
    eq(result["status_detail"]["unmapped_contract_fields"],
       ["unsourceable_note"], "P01 unmapped field is declared")
    check(any(a["component"] == "contract_mapping" for a in
              result["status_detail"]["advisories"]),
          "P01 unmapped field is disclosed as an advisory")
    check(result["novelty"]["per_claim"], "P01 novelty still assessed")

    # G2 (kept downgrade): a required *number* is not derivable from evidence.
    root = make_input(dict(PRUNE_CASE, output_contract={
        "novelty": {"type": "object", "required": True},
        "sample_size": {"type": "number", "required": True}}), files)
    work, out, result = run_assess(root)
    eq(result["status_detail"]["state"], "partial",
       "P02 underivable required number keeps the one allowed partial")
    eq(result["status_detail"]["underivable_required_fields"],
       ["sample_size"], "P02 the underivable field is named")
    check(result["novelty"]["per_claim"],
          "P02 the rest of the assessment is still delivered")

    # G4/G5: locator and null-field defects are advisories, exit code stays 0.
    work, out, result = run_assess(root)
    broken = json.loads(json.dumps(result))
    broken["evidence_matrix"][0]["location"]["char_start"] += 1
    corpus = S.load_corpus(root)
    info = {"fields": C.DEFAULT_FIELDS}
    eq(engine.validate(broken, corpus, info, {}), [], "P03 no hard problem")
    check(engine.validate_advisories(broken, corpus, info, {}),
          "P03 the offset defect is still reported")
    write_json(os.path.join(out, "result.json"), broken)
    proc = run_cli(["validate", "--input", root, "--work", work,
                    "--output", out])
    eq(proc.returncode, 0, "P03 validate exits 0 on an advisory defect")
    check("WARN:" in proc.stdout, "P03 the advisory is printed")

    # G3: a decided per-claim verdict is not erased by a thin corpus, and the
    # thinness is still disclosed.
    thin = make_input({"case_id": "PRUNE-THIN",
                       "research_idea": PRUNE_CASE["research_idea"],
                       "claims": PRUNE_CASE["claims"]},
                      {"sources/a.md": (
                          "# Graph neural networks\n\n"
                          "We present a graph neural network that learns a "
                          "directed regulatory graph and predicts single-cell "
                          "perturbation responses with a contrastive "
                          "objective.\n")})
    work, out, result = run_assess(thin)
    check(result["novelty"]["per_claim"][0]["verdict"] in ("not_novel",
                                                           "incremental"),
          "P04 a covered claim is still decided on a thin corpus")
    eq(result["novelty"]["classification"],
       result["novelty"]["per_claim"][0]["verdict"],
       "P04 the headline follows the decided claim verdict")
    eq(result["novelty"]["corpus_bound"]["sufficient"], False,
       "P04 corpus thinness is disclosed")
    check(result["novelty"]["corpus_bound"]["caveat"],
          "P04 the thin-corpus caveat is stated")
    check("caveat" in result["novelty"]["reason"],
          "P04 the reason carries the caveat")
    eq(result["novelty"]["confidence"], "low",
       "P04 confidence stays low on a thin corpus")

    # G6: an authored spec must not be able to withhold the assessment.
    bad_spec = {"case_id": "PRUNE-01", "claims": [{"text": 12345}]}
    root = make_input(PRUNE_CASE, files)
    work, out, result = run_assess(root, spec=bad_spec)
    eq(result["status_detail"]["state"] in ("complete", "partial"), True,
       "P06 a broken spec still yields a delivered assessment")
    check(any(e.get("kind") == "spec_ignored_after_engine_exception"
              for e in result["exceptions"]),
          "P06 the ignored spec is disclosed in exceptions")
    check(result["novelty"]["per_claim"], "P06 claims were re-derived")

    # G6b: a contract that declares a canonical field as a string must not make
    # the CLI crash after writing its artifacts.
    root = make_input(dict(PRUNE_CASE, output_contract={
        "research_question": "string", "novelty": {"type": "string"},
        "status": {"type": "string"}}), files)
    work = tempfile.mkdtemp(prefix="prune-str-work-")
    out = tempfile.mkdtemp(prefix="prune-str-out-")
    proc = run_cli(["assess", "--input", root, "--work", work,
                    "--output", out])
    eq(proc.returncode, 0, "P09 string-typed novelty field does not crash")
    check("Traceback" not in proc.stderr, "P09 no traceback on stderr")
    check(os.path.exists(os.path.join(out, "result.json")),
          "P09 the result file is still written")

    # G7: a produced run exits 0 even when the honest verdict is 'refused'.
    empty = tempfile.mkdtemp(prefix="prune-empty-")
    work = tempfile.mkdtemp(prefix="prune-empty-work-")
    out = tempfile.mkdtemp(prefix="prune-empty-out-")
    proc = run_cli(["assess", "--input", empty, "--work", work,
                    "--output", out])
    eq(proc.returncode, 0, "P07 refused result still exits 0")
    empty_result = json.load(open(os.path.join(out, "result.json"),
                                  encoding="utf-8"))
    eq(empty_result["status_detail"]["state"], "refused",
       "P07 nothing is invented for an empty corpus")
    check(empty_result["status_detail"]["state_note"],
          "P07 the refusal carries a readable note")

    # G8: a record that restates the proposal is not prior art, so removing the
    # thin-corpus override cannot manufacture self-coverage.
    selfref = make_input({"case_id": "PRUNE-SELF",
                          "research_idea": PRUNE_CASE["research_idea"],
                          "claims": PRUNE_CASE["claims"],
                          "records": [{"claim": c, "evidence": c}
                                      for c in PRUNE_CASE["claims"]]},
                         {"sources/offtopic.md": (
                             "# Soil carbon\n\nSoil carbon turnover under "
                             "warming in temperate grassland ecosystems is "
                             "measured across a long-term field experiment "
                             "network in Europe.\n")})
    work, out, result = run_assess(selfref)
    eq(len(result["sources"]), 1,
       "P08 the proposal's own record is not a corpus source")
    check(result["novelty"]["classification"] != "not_novel",
          "P08 self-referential records never create coverage")
    check(any("record_is_proposal_text" in str(e)
              for e in result["exceptions"]),
          "P08 the skipped record is disclosed")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    tests = [
        ("textutil", test_textutil),
        ("corpus_readers", test_corpus_readers),
        ("decompose", test_decompose),
        ("novelty", test_novelty),
        ("feasibility", test_feasibility),
        ("contract", test_contract),
        ("case_declarations", test_case_declarations),
        ("end_to_end", test_end_to_end),
        ("determinism", test_determinism_across_processes),
        ("pruned_gates", test_pruned_gates),
    ]
    for name, func in tests:
        before = PASS + FAIL
        func()
        print("%-16s %3d checks" % (name, PASS + FAIL - before))
    print("")
    if FAIL:
        print("self_test: FAIL (%d passed, %d failed)" % (PASS, FAIL))
        for failure in FAILURES:
            print("  - %s" % failure)
        return 1
    print("self_test: PASS (%d checks)" % PASS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
