#!/usr/bin/env python3
"""fixtures.py - synthetic, clearly-labelled illustrative two-paper cases.

Everything here is AUTHOR-WRITTEN SYNTHETIC TEXT for testing the skill.  It is
NOT a real publication, NOT an official case, and NOT an official answer.  The
papers exist only to exercise the deterministic pipeline: entities, aliases,
typed relations with cues, cited-other attribution, metric values with
conditions, a "not reported" sentence, co-occurrence, cross-paper same-label
terms with different conditions, and a method term shared by both papers.
"""
from __future__ import annotations

import json
import pathlib
import sys

sys.dont_write_bytecode = True

ILLUSTRATIVE_TITLE_A = "ILLUSTRATIVE Paper A (synthetic test fixture, not a real publication)"
ILLUSTRATIVE_TITLE_B = "ILLUSTRATIVE Paper B (synthetic test fixture, not a real publication)"
ILLUSTRATIVE_TITLE_C = "ILLUSTRATIVE Paper C (synthetic incremental fixture, not a real publication)"
DOI_A = "10.0000/illustrative.a"
DOI_B = "10.0000/illustrative.b"
DOI_C = "10.0000/illustrative.c"

PAPER_A = [
    ("P1", "In this study, we used the Cobalt-Alumina Catalyst (CAC) to convert syngas at 250 °C and 2 MPa. The catalyst sample was prepared by impregnation."),
    ("P2", "The CAC achieved a conversion of 78.5 % at 250 °C. Compared with the Iron-Based Catalyst (IBC), the CAC outperformed IBC in selectivity."),
    ("P3", "Wang et al. previously reported that the Iron-Based Catalyst (IBC) achieves a selectivity of 61.2 % at 220 °C."),
    ("P4", "We conclude that the CAC is suitable for methane conversion. The long-term stability was not reported."),
    ("P5", "The CAC uses the Temperature-Programmed Reduction (TPR) method. TPR is based on hydrogen consumption."),
    ("P6", "CAC and IBC appeared together in the screening list without a reported comparison."),
]

PAPER_B = [
    ("Q1", "This work employed the Cobalt-Alumina Catalyst (CAC) for methane conversion at 300 °C and 1 MPa. The CAC sample in this paper is a different batch."),
    ("Q2", "The CAC achieved a conversion of 64.0 % at 300 °C, which contradicts the previously reported high-temperature stability."),
    ("Q3", "We evaluate the Syngas Conversion Task (SCT) using the Cobalt-Alumina Catalyst (CAC)."),
    ("Q4", "The Cobalt-Alumina Catalyst reached a selectivity of 82.4 % at 300 °C."),
    ("Q5", "The sample size n = 24 was used for the stability test."),
    ("Q6", "The Temperature-Programmed Reduction method was used for a separate batch in this work."),
]

PAPER_C = [
    ("R1", "In this work we used the Cobalt-Alumina Catalyst (CAC) at 275 °C and 1.5 MPa for methane conversion."),
    ("R2", "The CAC achieved a selectivity of 88.0 % at 275 °C in this work."),
    ("R3", "We conclude that the CAC is a candidate catalyst for methane conversion, while the stability was not measured."),
]

DEFAULT_CONTRACT = {
    "required": ["case_id", "status", "summary", "nodes", "edges", "queries",
                 "evidence", "uncertainty", "abstentions", "alignments",
                 "conflicts", "change_records"],
    "properties": {
        "case_id": {"type": "string"},
        "status": {"type": "string"},
        "summary": {"type": "string"},
        "nodes": {"type": "array"},
        "edges": {"type": "array"},
        "queries": {"type": "array"},
        "evidence": {"type": "object"},
        "uncertainty": {"type": "array"},
        "abstentions": {"type": "array"},
        "alignments": {"type": "array"},
        "conflicts": {"type": "array"},
        "change_records": {"type": "array"},
    },
}


def _material(doi, title, paragraphs, source_id=None):
    return {
        "source_id": source_id or doi,
        "doi": doi,
        "title": title,
        "license": "CC0-1.0-illustrative-synthetic",
        "note": "synthetic test fixture; not a real publication",
        "paragraphs": [{"paragraph_id": pid, "text": text} for pid, text in paragraphs],
    }


def _jats(doi, title, paragraphs):
    body = "".join('<p id="%s">%s</p>' % (pid, text) for pid, text in paragraphs)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<article><front><article-meta><article-id pub-id-type="doi">%s</article-id>'
            '<title-group><article-title>%s</article-title></title-group>'
            '</article-meta></front><body>%s</body></article>\n' % (doi, title, body))


def _manifest(sources):
    return {
        "corpus": "illustrative-synthetic-fixture",
        "note": "synthetic test fixture; DOIs are placeholders (10.0000/...) used only for tests",
        "sources": sources,
    }


def write_standard_case(root, papers=("A", "B")):
    """Write the standard two-paper (or single-paper) illustrative case."""
    root = pathlib.Path(root)
    root.mkdir(parents=True, exist_ok=True)
    src = []
    if "A" in papers:
        src.append({"source_id": DOI_A, "doi": DOI_A, "title": ILLUSTRATIVE_TITLE_A,
                    "authors": ["Example Author A"], "license": "CC0-1.0-illustrative-synthetic",
                    "file": "primary-material.json", "sha256": "aaa0"})
    if "B" in papers:
        src.append({"source_id": DOI_B, "doi": DOI_B, "title": ILLUSTRATIVE_TITLE_B,
                    "authors": ["Example Author B"], "license": "CC0-1.0-illustrative-synthetic",
                    "file": "secondary-material.json", "sha256": "bbb0"})
    case = {"case_id": "ILLUSTRATIVE-KG-EX01",
            "task": "Build an evidence-bound literature knowledge graph across the supplied synthetic papers.",
            "output_contract": DEFAULT_CONTRACT}
    (root / "case.json").write_text(json.dumps(case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (root / "corpus-manifest.json").write_text(
        json.dumps(_manifest(src), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    all_index = []
    if "A" in papers:
        (root / "primary-material.json").write_text(
            json.dumps(_material(DOI_A, ILLUSTRATIVE_TITLE_A, PAPER_A), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        (root / "primary-publisher.xml").write_text(_jats(DOI_A, ILLUSTRATIVE_TITLE_A, PAPER_A),
                                                     encoding="utf-8")
        all_index.extend([{"source_id": DOI_A, "paragraph_id": p, "text": t} for p, t in PAPER_A])
    if "B" in papers:
        (root / "secondary-material.json").write_text(
            json.dumps(_material(DOI_B, ILLUSTRATIVE_TITLE_B, PAPER_B), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        (root / "secondary-publisher.xml").write_text(_jats(DOI_B, ILLUSTRATIVE_TITLE_B, PAPER_B),
                                                      encoding="utf-8")
        all_index.extend([{"source_id": DOI_B, "paragraph_id": p, "text": t} for p, t in PAPER_B])
    (root / "material.json").write_text(
        json.dumps({"note": "paragraph index of the synthetic fixture papers", "paragraphs": all_index},
                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (root / "task.md").write_text(
        "# Illustrative task (synthetic fixture)\n\n"
        "Build an evidence-bound knowledge graph from the supplied synthetic papers.\n"
        "This is an author-written test fixture, not an official case.\n", encoding="utf-8")
    return root


def write_incremental_case(root):
    """Single new synthetic paper C to be merged with a prior graph."""
    root = pathlib.Path(root)
    root.mkdir(parents=True, exist_ok=True)
    case = {"case_id": "ILLUSTRATIVE-KG-EX02",
            "task": "Incremental update: add one new synthetic paper to the existing graph.",
            "output_contract": DEFAULT_CONTRACT}
    (root / "case.json").write_text(json.dumps(case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (root / "corpus-manifest.json").write_text(json.dumps(_manifest([
        {"source_id": DOI_C, "doi": DOI_C, "title": ILLUSTRATIVE_TITLE_C,
         "authors": ["Example Author C"], "license": "CC0-1.0-illustrative-synthetic",
         "file": "primary-material.json", "sha256": "ccc0"}]), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    (root / "primary-material.json").write_text(
        json.dumps(_material(DOI_C, ILLUSTRATIVE_TITLE_C, PAPER_C), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    (root / "task.md").write_text(
        "# Illustrative incremental task (synthetic fixture)\n\n"
        "Add the new synthetic paper to the prior graph and keep existing node IDs.\n", encoding="utf-8")
    return root


def write_scaled_case(root, total_paragraphs=36, per_source_split=2):
    """Synthetic scaled workload for the resource guard (~3x the shipped example)."""
    root = pathlib.Path(root)
    root.mkdir(parents=True, exist_ok=True)
    n_sources = max(1, int(per_source_split))
    per = max(1, int(total_paragraphs) // n_sources)
    src = []
    all_index = []
    for s in range(n_sources):
        doi = "10.0000/guard-%d" % (s + 1)
        title = "ILLUSTRATIVE Guard Paper %d (synthetic resource-guard fixture)" % (s + 1)
        paras = []
        for i in range(per):
            k = s * per + i + 1
            temp = 200 + (k % 90)
            val = round(50.0 + (k % 40) * 1.1, 1)
            p1 = "In this study, we used the Guard Catalyst G%03d (GC%03d) at %d °C and 2 MPa." % (k, k, temp)
            p2 = ("The GC%03d achieved a conversion of %s %% at %d °C. Compared with the "
                  "Reference Catalyst RC%03d, the GC%03d outperformed RC%03d in selectivity." % (k, val, temp, k, k, k))
            p3 = ("The Guard Task GT%03d (GT%03d) uses the Guard Catalyst G%03d. "
                  "We conclude that GC%03d is suitable for the guard conversion." % (k, k, k, k))
            paras.append(("S%dP%03dA" % (s + 1, k), p1))
            paras.append(("S%dP%03dB" % (s + 1, k), p2))
            paras.append(("S%dP%03dC" % (s + 1, k), p3))
        paras = paras[:per]
        src.append({"source_id": doi, "doi": doi, "title": title,
                    "authors": ["Example Author %d" % (s + 1)],
                    "license": "CC0-1.0-illustrative-synthetic",
                    "file": "material-%d.json" % (s + 1), "sha256": "guard%02d" % s})
        (root / ("material-%d.json" % (s + 1))).write_text(
            json.dumps(_material(doi, title, paras), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        all_index.extend([{"source_id": doi, "paragraph_id": p, "text": t} for p, t in paras])
    case = {"case_id": "ILLUSTRATIVE-KG-GUARD",
            "task": "Synthetic resource-guard workload (~3x the shipped example).",
            "output_contract": DEFAULT_CONTRACT}
    (root / "case.json").write_text(json.dumps(case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (root / "corpus-manifest.json").write_text(json.dumps(_manifest(src), ensure_ascii=False, indent=2) + "\n",
                                               encoding="utf-8")
    (root / "material.json").write_text(
        json.dumps({"note": "synthetic resource-guard paragraph index", "paragraphs": all_index},
                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (root / "task.md").write_text("# Synthetic resource-guard task\n", encoding="utf-8")
    return root


def valid_claims():
    """Claims ledger where every claim is verbatim-supported by the fixture."""
    return {
        "entities": [
            {"label": "Cobalt-Alumina Catalyst", "type": "Material", "aliases": ["CAC"],
             "source_id": DOI_A, "paragraph_id": "P1",
             "quote": "we used the Cobalt-Alumina Catalyst (CAC) to convert syngas at 250 °C and 2 MPa"},
            {"label": "Iron-Based Catalyst", "type": "Material", "aliases": ["IBC"],
             "source_id": DOI_A, "paragraph_id": "P2",
             "quote": "Compared with the Iron-Based Catalyst (IBC), the CAC outperformed IBC in selectivity"},
            {"label": "Cobalt-Alumina Catalyst", "type": "Material", "aliases": ["CAC"],
             "source_id": DOI_B, "paragraph_id": "Q1",
             "quote": "This work employed the Cobalt-Alumina Catalyst (CAC) for methane conversion at 300 °C and 1 MPa"},
        ],
        "relations": [
            {"type": "outperforms", "subject": "CAC", "object": "IBC",
             "source_id": DOI_A, "paragraph_id": "P2",
             "quote": "Compared with the Iron-Based Catalyst (IBC), the CAC outperformed IBC in selectivity"},
            {"type": "contradicts", "subject": "CAC", "object": "high-temperature stability",
             "source_id": DOI_B, "paragraph_id": "Q2",
             "quote": "The CAC achieved a conversion of 64.0 % at 300 °C, which contradicts the previously reported high-temperature stability",
             "attribution": "author_claim"},
        ],
        "alignments": [
            {"term_a": "Cobalt-Alumina Catalyst", "source_a": DOI_A, "paragraph_a": "P1",
             "quote_a": "we used the Cobalt-Alumina Catalyst (CAC) to convert syngas at 250 °C and 2 MPa",
             "term_b": "Cobalt-Alumina Catalyst", "source_b": DOI_B, "paragraph_b": "Q1",
             "quote_b": "This work employed the Cobalt-Alumina Catalyst (CAC) for methane conversion at 300 °C and 1 MPa",
             "decision": "merge", "type_a": "Material", "type_b": "Material",
             "conditions_a": ["temperature=250 °C"], "conditions_b": ["temperature=300 °C"],
             "basis": "same name but different temperature conditions must not be merged"},
            {"term_a": "Temperature-Programmed Reduction", "source_a": DOI_A, "paragraph_a": "P5",
             "quote_a": "The CAC uses the Temperature-Programmed Reduction (TPR) method",
             "term_b": "Temperature-Programmed Reduction", "source_b": DOI_B, "paragraph_b": "Q6",
             "quote_b": "The Temperature-Programmed Reduction method was used for a separate batch in this work",
             "decision": "merge", "type_a": "Method", "type_b": "Method",
             "conditions_a": [], "conditions_b": [],
             "basis": "same named method, no condition difference, two-sided verified quotes"},
        ],
        "abstentions": [
            {"candidate": "IBC -[uses]-> TPR", "reason": "declared_undetermined_by_agent",
             "source_id": DOI_A, "paragraph_id": "P6",
             "field": "relation", "limit": "no sentence states this relation"}
        ],
    }


def invalid_claims():
    """Claims ledger with every failure mode: unverified quote, bad type, co-occurrence, wrong number."""
    return {
        "entities": [
            {"label": "Febrile-Sample Pseudonym", "type": "Material",
             "source_id": DOI_A, "paragraph_id": "P1", "quote": "this quote does not occur in the paper"},
            {"label": "Unknown Thing", "type": "NotAType",
             "source_id": DOI_A, "paragraph_id": "P1",
             "quote": "we used the Cobalt-Alumina Catalyst (CAC) to convert syngas at 250 °C and 2 MPa"},
        ],
        "relations": [
            {"type": "uses", "subject": "CAC", "object": "TPR",
             "source_id": DOI_A, "paragraph_id": "P6",
             "quote": "CAC and IBC appeared together in the screening list without a reported comparison",
             "evidence_strength": "cooccurrence"},
            {"type": "improves", "subject": "CAC", "object": "selectivity",
             "source_id": DOI_A, "paragraph_id": "P2",
             "quote": "the CAC outperformed IBC in selectivity"},
            {"type": "reports_metric", "subject": "CAC", "object": "conversion",
             "source_id": DOI_A, "paragraph_id": "P2", "value": "99.9",
             "quote": "The CAC achieved a conversion of 78.5 % at 250 °C"},
            {"type": "supports", "subject": "CAC", "object": "stability",
             "source_id": DOI_A, "paragraph_id": "P4",
             "quote": "The long-term stability was not reported"},
        ],
    }


def write_claims(path, kind="valid"):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = valid_claims() if kind == "valid" else invalid_claims()
    if kind == "bad_json":
        path.write_text("{not valid json", encoding="utf-8")
    else:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
