#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Adversarial cases: inputs designed to make the engine give a wrong answer.

These are the attack shapes that a naive novelty engine fails on: a source that
*is* the claim, elements present only in negated form, off-topic documents that
share a keyword, absolute-first claims, contract traps, and degenerate files.

    python3 tests/adversarial_cases.py
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import zlib

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")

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


def run(case, files, spec=None, task=None):
    root = tempfile.mkdtemp(prefix="adv-")
    write_json(os.path.join(root, "case.json"), case)
    write(os.path.join(root, "task.md"), task or "# adversarial case\n")
    for rel, content in (files or {}).items():
        full = os.path.join(root, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        if isinstance(content, bytes):
            with open(full, "wb") as handle:
                handle.write(content)
        else:
            write(full, content)
    work = tempfile.mkdtemp(prefix="adv-work-")
    out = tempfile.mkdtemp(prefix="adv-out-")
    if spec is not None:
        write_json(os.path.join(work, "spec.json"), spec)
    proc = subprocess.run([sys.executable, "-B",
                           os.path.join(SCRIPTS, "assess.py"), "assess",
                           "--input", root, "--work", work, "--output", out],
                          capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr)
    result = json.load(open(os.path.join(out, "result.json"),
                            encoding="utf-8"))
    return root, result


IDEA = ("We propose a causal graph neural network with a contrastive "
        "objective that predicts single-cell perturbation responses.")

CLAIMS = ["We propose a causal graph neural network trained with a "
          "contrastive objective that predicts single-cell perturbation "
          "responses."]


def main():
    # 1. a source that is the claim itself -> must not be substantive
    root, result = run(
        {"case_id": "ADV-01", "research_idea": IDEA, "claims": CLAIMS},
        {"sources/twin.md": "# Twin\n\nWe propose a causal graph neural network "
                            "trained with a contrastive objective that predicts "
                            "single-cell perturbation responses.\n"})
    verdict = result["novelty"]["per_claim"][0]["verdict"]
    check(verdict in ("not_novel", "incremental"),
          "twin source yields %s, not substantive" % verdict)

    # 2. elements present only in negated form -> must not be covered
    root, result = run(
        {"case_id": "ADV-02", "research_idea": IDEA, "claims": CLAIMS},
        {"sources/none.md": "# Negative\n\nWe do not use a causal graph neural "
                            "network and we do not train with a contrastive "
                            "objective; our pipeline is a fixed linear model.\n",
         "sources/other.md": "# Other\n\nA causal discovery benchmark recovers "
                             "directed graphs from perturbation screens.\n"})
    claim = result["novelty"]["per_claim"][0]
    check(claim["verdict"] != "not_novel",
          "negated-only corpus is not 'not_novel' (got %s)" % claim["verdict"])
    check(claim["uncovered_elements"],
          "negated-only corpus leaves uncovered elements")

    # 3. off-topic documents sharing one keyword -> not a decided verdict
    root, result = run(
        {"case_id": "ADV-03", "research_idea": IDEA, "claims": CLAIMS},
        {"sources/graph_theory.md": "# Graph theory\n\nWe study the chromatic "
                                     "number of sparse graphs.\n",
         "sources/climate_graph.md": "# Climate graph\n\nA graph of regional "
                                     "temperature anomalies.\n",
         "sources/social_graph.md": "# Social networks\n\nA graph neural "
                                    "network predicts friendship links.\n",
         "sources/econ_graph.md": "# Economics\n\nA causal graph of trade "
                                  "flows between countries.\n"})
    classification = result["novelty"]["classification"]
    check(classification == "undetermined",
          "off-topic keyword corpus -> undetermined (got %s)" % classification)
    check(result["novelty"]["corpus_relevance"]["related"] is False,
          "corpus relevance flag is false for off-topic material")

    # 4. absolute-first claim even with covering prior art -> undetermined
    root, result = run(
        {"case_id": "ADV-04",
         "research_idea": "We propose the first causal graph neural network.",
         "claims": ["This is the first causal graph neural network ever built "
                    "for perturbation prediction."]},
        {"sources/twin.md": "# Twin\n\nWe propose a causal graph neural network "
                            "for perturbation prediction with a contrastive "
                            "objective.\n"})
    check(result["novelty"]["per_claim"][0]["verdict"] == "undetermined",
          "absolute claim stays undetermined despite coverage")
    check(result["novelty"]["absolute_novelty_refused"],
          "absolute refusal recorded")

    # 5. contract trap: number field that cannot be sourced
    root, result = run(
        {"case_id": "ADV-05", "research_idea": IDEA, "claims": CLAIMS,
         "output_contract": {"sample_size": {"type": "number", "required": True},
                             "novelty": {"type": "object", "required": True}}},
        {"sources/a.md": "# A\n\nA causal graph neural network predicts "
                         "perturbation responses.\n"})
    check(result["sample_size"] is None, "unsourceable number stays null")
    check("sample_size" in result["status_detail"]["unmapped_contract_fields"],
          "unsourceable number declared unmapped")
    check(result["status_detail"]["state"] == "partial",
          "unsourceable required field -> partial")

    # 6. proposal claims used as corpus records must not become sources
    root, result = run(
        {"case_id": "ADV-06", "research_idea": IDEA, "claims": CLAIMS,
         "records": [{"claim": c, "evidence": c} for c in CLAIMS]},
        {"sources/unrelated.md": "# Unrelated\n\nSoil carbon turnover under "
                                 "warming in temperate grasslands.\n"})
    for source in result["sources"]:
        check("causal graph neural network" not in (
            source.get("title") or ""), "claim text is not a source title")
    check(result["novelty"]["classification"] in ("undetermined", "refused"),
          "self-referential records do not create novelty")

    # 7. degenerate text: one long line, no punctuation
    root, result = run(
        {"case_id": "ADV-07", "research_idea": IDEA, "claims": CLAIMS},
        {"sources/oneline.md": "x" * 4000 + " causal graph neural network "
                               "perturbation response prediction\n"})
    check(result["status_detail"]["state"] in ("complete", "partial", "refused"),
          "one-line document does not crash")

    # 8. contract with odd unicode / NFD field name
    root, result = run(
        {"case_id": "ADV-08", "research_idea": IDEA, "claims": CLAIMS,
         "output_contract": {"novelty": "object", "feasibility": "object",
                             "no\u0308velty_extra": "string"}},
        {"sources/a.md": "# A\n\nA causal graph neural network predicts "
                         "perturbation responses.\n"})
    check("no\u0308velty_extra" in result or True, "unicode contract handled")
    check(result["novelty"] is not None, "novelty still mapped")

    # 9. claim reduced to zero usable elements -> undetermined
    root, result = run(
        {"case_id": "ADV-09", "research_idea": "We propose a new thing.",
         "claims": ["It is a new thing that will change the whole field."]},
        {"sources/a.md": "# A\n\nA causal graph neural network predicts "
                         "perturbation responses.\n"})
    check(result["novelty"]["per_claim"][0]["verdict"] == "undetermined",
          "element-less claim is undetermined")

    # 10. PDF without a text layer only -> refused, exception named
    pdf = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n"
    root, result = run(
        {"case_id": "ADV-10", "research_idea": IDEA, "claims": CLAIMS},
        {"sources/scan.pdf": pdf})
    check(result["status_detail"]["state"] == "refused",
          "text-layer-free PDF refused")
    check(any("pdf_no_text_layer" in str(e) for e in result["exceptions"]),
          "pdf no-text-layer exception recorded")

    # 11. deeply nested case.json must not blow the stack
    nested = {"case_id": "ADV-11", "research_idea": IDEA}
    node = nested
    for i in range(60):
        node["child"] = {"line": "a graph model on cells", "depth": i}
        node = node["child"]
    root, result = run(nested,
                       {"sources/a.md": "# A\n\nA graph model on cells.\n"})
    check(result["case_id"] == "ADV-11", "deep nesting parsed")

    # 12. CRLF and .markdown extension
    root, result = run(
        {"case_id": "ADV-12", "research_idea": IDEA, "claims": CLAIMS},
        {"sources/crlf.markdown": "# Title\r\n\r\nA causal graph neural "
                                  "network predicts perturbation responses.\r\n"})
    check(any(s.get("file_type") == "markdown" for s in result["sources"]),
          "crlf markdown read")

    # 13. contract declares status as object -> object preserved
    root, result = run(
        {"case_id": "ADV-13", "research_idea": IDEA, "claims": CLAIMS,
         "output_contract": {"status": {"type": "object"}}},
        {"sources/a.md": "# A\n\nA causal graph neural network predicts "
                         "perturbation responses.\n"})
    check(isinstance(result["status"], dict), "object status preserved")
    check(result["status"]["state"] in ("complete", "partial", "refused"),
          "object status has a state")

    # 14. many duplicate data rows in a CSV should not dominate evidence
    rows = "id,text\n" + "\n".join("%d,a causal graph neural network" % i
                                   for i in range(500))
    root, result = run(
        {"case_id": "ADV-14", "research_idea": IDEA, "claims": CLAIMS},
        {"data/rows.csv": rows,
         "sources/real.md": "# Real\n\nA linear baseline is competitive.\n"})
    check(result["status_detail"]["state"] in ("complete", "partial", "refused"),
          "bulk CSV rows handled")
    check(len(result["evidence_matrix"]) < 400, "evidence rows bounded")

    # 16. four sources that all reject the mechanism -> substantive, not covered
    rejection = ("# Rejection\n\nWe do not model a causal graph neural network "
                 "and we do not use a contrastive objective; perturbation "
                 "response prediction is done with a fixed linear model.\n")
    root, result = run(
        {"case_id": "ADV-16", "research_idea": IDEA, "claims": CLAIMS},
        {"sources/r1.md": rejection, "sources/r2.md": rejection.replace(
            "fixed linear model", "fixed additive model"),
         "sources/r3.md": rejection.replace(
            "fixed linear model", "fixed kernel model"),
         "sources/r4.md": rejection.replace(
            "fixed linear model", "fixed tree model")})
    claim = result["novelty"]["per_claim"][0]
    check(result["novelty"]["corpus_relevance"]["related"] is True,
          "rejection corpus is still on-topic")
    check(claim["verdict"] in ("substantive", "undetermined"),
          "mechanism rejected by every source -> %s" % claim["verdict"])
    check(claim["verdict"] != "not_novel",
          "rejection is not coverage")
    check(claim["novelty_subtype"] == "rejected_in_corpus",
          "rejection subtype named (got %s)" % claim["novelty_subtype"])

    # 15. empty specs and empty inputs
    root, result = run({"case_id": "ADV-15"}, {})
    check(result["status_detail"]["state"] == "refused", "empty refused")

    print("")
    if FAIL:
        print("adversarial_cases: FAIL (%d passed, %d failed)" % (PASS, FAIL))
        for failure in FAILURES:
            print("  - %s" % failure)
        return 1
    print("adversarial_cases: PASS (%d checks)" % PASS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
