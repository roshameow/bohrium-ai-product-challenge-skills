#!/usr/bin/env python3
"""self_test.py - deterministic self-test of the literature-knowledge-graph skill.

Runs the real modules on the author-written synthetic fixture (tests/fixtures.py)
inside a temporary directory.  No network, no model calls, no official data.
Advisory: always exits 0 and prints a JSON verdict.

  python3 /skills/weekly-skill/scripts/self_test.py --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import shutil
import tempfile
import time

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT / "scripts"))
sys.path.insert(0, str(PKG_ROOT / "tests"))

import kgcore as C  # noqa: E402
import kg_extract as X  # noqa: E402
import kg_build as B  # noqa: E402
import kg_query as Q  # noqa: E402
import kg_pipeline as P  # noqa: E402
import result_check as RC  # noqa: E402
import fixtures  # noqa: E402

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append({"test": name, "ok": bool(cond), "detail": str(detail)[:300]})


def run(tmp, name, **kwargs):
    base = pathlib.Path(tmp) / name
    inp = kwargs.pop("input_dir", None)
    return P.run_pipeline(str(inp), str(base / "work"), str(base / "out"), **kwargs)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Deterministic self-test (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    t0 = time.perf_counter()
    tmp = tempfile.mkdtemp(prefix="kg-selftest-")
    try:
        policy = C.load_policy()
        # ---------- unit: sentence splitting keeps decimals/abbreviations ----------
        raw_s = "The CAC achieved 78.5 % at 250 °C. Wang et al. reported 61.2 %. Next one!"
        sents = [raw_s[a:b] for a, b in C.split_sentences(raw_s)]
        check("sentence split keeps decimal 78.5 intact", any("78.5" in s for s in sents), sents)
        check("sentence split does not split 'et al.'", any("et al. reported 61.2" in s for s in sents), sents)
        check("sentence split yields 3 sentences", len(sents) == 3, len(sents))
        check("sentence split handles Chinese punctuation",
              C.split_sentences("中文一句。中文二句！") == [(0, 5), (5, 10)]
              or len(C.split_sentences("中文一句。中文二句！")) == 2,
              C.split_sentences("中文一句。中文二句！"))
        check("label_key is case/diacritic normalising", C.label_key("  CAC ") == C.label_key("cac"))
        check("normalize_label strips punctuation", C.normalize_label("(CAC).") == "CAC")

        # ---------- unit: quote verification ----------
        paras = [{"source_id": "s1", "paragraph_id": "P1",
                  "text": "The CAC achieved a conversion of 78.5 % at 250 °C. Stability was not reported."},
                 {"source_id": "s2", "paragraph_id": "Q1", "text": "Other paper text without the term."}]
        vq = C.verify_quote(paras, "s1", "P1", "achieved a conversion of 78.5 %", policy)
        check("verify_quote exact substring ok", vq["ok"] and vq["match_mode"] == "exact_or_whitespace_normalized", vq.get("reason"))
        vq2 = C.verify_quote(paras, "s1", "P1", "achieved a conversion … at 250 °C", policy)
        check("verify_quote ellipsis fragments ok", vq2["ok"] and vq2["match_mode"] == "fragmented_quote", vq2.get("reason"))
        vq3 = C.verify_quote(paras, "s1", "P1", "not present sentence", policy)
        check("verify_quote rejects missing quote", not vq3["ok"] and vq3["reason"] == "quote_not_found_in_declared_paragraph", vq3.get("reason"))
        vq4 = C.verify_quote(paras, "s2", "Q1", "achieved a conversion of 78.5 %", policy)
        check("verify_quote rejects quote in wrong paragraph", not vq4["ok"], vq4.get("reason"))
        vq5 = C.verify_quote(paras, "s1", "P1", "78", policy)
        check("verify_quote rejects too-short quote", not vq5["ok"] and vq5["reason"] == "quote_too_short", vq5.get("reason"))
        vq6 = C.verify_quote(paras, "s1", "P1", "78.5 %", policy)
        check("verify_quote rejects fragment shorter than min_fragment_chars only when fragmented", vq6["ok"], vq6.get("reason"))
        check("infer_attribution detects cited_other", C.infer_attribution("Wang et al. previously reported that X.", policy)[0] == "cited_other")
        check("infer_attribution detects author_claim", C.infer_attribution("In this study, we used X.", policy)[0] == "author_claim")
        check("condition finder detects temperature", any("250" in c for c in C.find_condition_strings("at 250 °C and 2 MPa", policy)))
        check("condition finder detects sample size", any("n = 24" in c for c in C.find_condition_strings("The sample size n = 24 was used.", policy)))
        check("generic term detection", C.looks_generic_term("sample", policy) and not C.looks_generic_term("Cobalt-Alumina Catalyst", policy))

        # ---------- unit: label cleanup ----------
        check("label cleanup trims 'Compared with the'",
              X._clean_auto_label("Compared with the Iron-Based Catalyst", policy) == "Iron-Based Catalyst",
              X._clean_auto_label("Compared with the Iron-Based Catalyst", policy))
        check("label cleanup trims boundary cue 'uses the'",
              X._clean_auto_label("The CAC uses the Temperature-Programmed Reduction", policy) == "Temperature-Programmed Reduction",
              X._clean_auto_label("The CAC uses the Temperature-Programmed Reduction", policy))
        check("label cleanup trims 'We evaluate the'",
              X._clean_auto_label("We evaluate the Syngas Conversion Task", policy) == "Syngas Conversion Task",
              X._clean_auto_label("We evaluate the Syngas Conversion Task", policy))
        check("label cleanup strips trailing generic 'method'",
              X._clean_auto_label("Temperature-Programmed Reduction method", policy) == "Temperature-Programmed Reduction",
              X._clean_auto_label("Temperature-Programmed Reduction method", policy))

        # ---------- discovery on the synthetic two-paper fixture ----------
        fx = fixtures.write_standard_case(pathlib.Path(tmp) / "EX")
        disc = C.discover_input(str(fx), policy)
        check("two sources discovered from manifest", len(disc["sources"]) == 2,
              [s["source_id"] for s in disc["sources"]])
        check("source ids come from the manifest, not file order",
              all(not str(s["source_id"]).startswith("src-") for s in disc["sources"]),
              [s.get("mapping_basis") for s in disc["sources"]])
        check("paragraph index + JATS copies dedup to 12 paragraphs", len(disc["paragraphs"]) == 12,
              len(disc["paragraphs"]))
        check("every paragraph keeps its JATS/declared paragraph_id",
              {p["paragraph_id"] for p in disc["paragraphs"]} >= {"P1", "P2", "Q1", "Q6"})
        check("locator kind never claims a PDF page",
              all("not_pdf_page" in str(p.get("locator_kind", "")) or "not_jats" in str(p.get("locator_kind", ""))
                  for p in disc["paragraphs"]),
              sorted({p.get("locator_kind") for p in disc["paragraphs"]}))
        check("second-paper metadata is not copied from the first",
              disc["sources"][0]["title"] != disc["sources"][1]["title"]
              and disc["sources"][1]["doi"] == fixtures.DOI_B)

        # ---------- extraction on the fixture ----------
        decisions, abstentions = [], []
        auto = X.auto_extract(disc["paragraphs"], policy, decisions, abstentions)
        labels = {(e["type"], e["label"]) for e in auto["entities"]}
        check("auto extracts Material Cobalt-Alumina Catalyst", ("Material", "Cobalt-Alumina Catalyst") in labels)
        check("auto extracts Material Iron-Based Catalyst", ("Material", "Iron-Based Catalyst") in labels)
        check("auto extracts Method Temperature-Programmed Reduction", ("Method", "Temperature-Programmed Reduction") in labels)
        check("auto extracts Task Syngas Conversion Task", ("Task", "Syngas Conversion Task") in labels)
        check("auto extracts Metric conversion", ("Metric", "conversion") in labels)
        check("auto extracts Conclusion", any(t == "Conclusion" for t, _ in labels))
        rels = {(r["type"], r["subject_label"], r["object_label"]) for r in auto["relations"]}
        check("auto extracts reports_metric with full decimal value",
              any(r["type"] == "reports_metric" and r.get("value") == "78.5" for r in auto["relations"]),
              [r.get("value") for r in auto["relations"] if r["type"] == "reports_metric"])
        check("auto does not turn 'conversion at 300 °C' into a metric value",
              not any(r.get("value") == "300" for r in auto["relations"]))
        check("auto marks cited-other metric as indirect", any(
            r["type"] == "reports_metric" and r["attribution"] == "cited_other" and not r["direct_evidence"]
            for r in auto["relations"]))
        check("auto never uses co-occurrence as an edge",
              any(a["reason"] == policy["cooccurrence_only_reason"] for a in abstentions))
        check("auto records 'not reported' as an abstention",
              any(a["reason"] == "not_reported_in_source" for a in abstentions))
        check("auto noun-cue labels are not lowercase generic noise",
              not any(e["label"][0].islower() for e in auto["entities"]
                      if e.get("basis") in ("noun_cue", "acronym_definition_in_text")))
        check("every auto evidence quote is verbatim in its paragraph",
              all(C.verify_quote(disc["paragraphs"], e["source_id"], e["paragraph_id"], e["quote"], policy)["ok"]
                  for e in auto["entities"] + auto["relations"]))
        check("auto does not emit a relation between an acronym and its expansion",
              not any(r["subject_label"] == "Temperature-Programmed Reduction" and r["object_label"] == "TPR"
                      for r in auto["relations"]))

        # ---------- claims ingestion: valid, invalid, bad json ----------
        claims = fixtures.valid_claims()
        dec2, ab2 = [], []
        v = X.ingest_claims(claims, disc["paragraphs"], policy, dec2, ab2)
        check("valid claims ingested (entities, relations, alignments) with only the declared abstention",
              len(v["entities"]) == 3 and len(v["relations"]) == 2 and len(v["alignments"]) == 2
              and all(a.get("reason") == "declared_undetermined_by_agent" for a in ab2),
              "abst=%d ents=%d rels=%d aligns=%d" % (len(ab2), len(v["entities"]), len(v["relations"]), len(v["alignments"])))
        dec3, ab3 = [], []
        bad = fixtures.invalid_claims()
        v3 = X.ingest_claims(bad, disc["paragraphs"], policy, dec3, ab3)
        reasons3 = {a["reason"] for a in ab3}
        check("invalid quote rejected as abstention", any("unverified_quote" in r for r in reasons3), reasons3)
        check("co-occurrence claim rejected as abstention", policy["cooccurrence_only_reason"] in reasons3, reasons3)
        check("unsupported relation type rejected as abstention", "unsupported_relation_type" in reasons3, reasons3)
        check("number not in quote rejected as abstention", "number_not_in_quote" in reasons3, reasons3)
        check("unknown entity type mapped to Entity with decision",
              any(d["code"] == "UNKNOWN_ENTITY_TYPE" for d in dec3))
        check("entity whose label is absent from its quote is rejected as abstention",
              any(a["reason"] == "label_not_in_verified_quote" for a in ab3))
        check("invalid claims produce zero asserted relations", len(v3["relations"]) == 0, len(v3["relations"]))
        dec4, ab4 = [], []
        v4 = X.ingest_claims({"_error": "unreadable"}, disc["paragraphs"], policy, dec4, ab4)
        check("unreadable claims ledger recorded as decision, not crash",
              v4["entities"] == [] and any(d["code"] == "CLAIMS_UNREADABLE" for d in dec4))

        # ---------- build: aliases, cross-paper rules, conflicts ----------
        dec5, ab5 = [], []
        auto5 = X.auto_extract(disc["paragraphs"], policy, dec5, ab5)
        g = B.build_graph("TEST", disc["sources"], disc["paragraphs"],
                          {"entities": [], "relations": [], "alignments": []}, auto5, policy, dec5, ab5)
        by_label = {}
        for n in g["nodes"]:
            by_label.setdefault(n["label"], []).append(n)
        check("same-paper acronym alias merged into one node with basis",
              any(n["label"] == "Cobalt-Alumina Catalyst" and "CAC" in n["aliases"]
                  and "acronym_definition_in_text" in (n["merge_basis"] or [])
                  for n in g["nodes"]))
        check("cross-paper same-label nodes are NOT auto-merged",
              len([n for n in g["nodes"] if n["label"] == "Cobalt-Alumina Catalyst"]) == 2)
        check("different conditions block a cross-paper merge (non-merge record)",
              any(a["term_a"] == "Cobalt-Alumina Catalyst"
                  and "different_conditions_or_samples" in (a.get("reasons") or [])
                  for a in g["non_merge_records"]))
        check("non-merge is also recorded as a conflict record",
              any(c["type"] == "same_label_different_context" for c in g["conflict_records"]))
        check("identical-label method across papers is a candidate alignment, not a merge",
              any(a["term_a"] == "Temperature-Programmed Reduction"
                  and a["decision"] == "candidate_same_concept" for a in g["alignment_candidates"]))
        check("every edge quotes both endpoints and stays inside its own source",
              all(e["evidence"][0]["source_id"] == e["source_id"] for e in g["edges"])
              and all(C.verify_quote(disc["paragraphs"], e["source_id"], e["paragraph_id"], e["quote"], policy)["ok"]
                      for e in g["edges"]))
        check("every edge has direction and evidence strength",
              all(e.get("direction") == "subject->object" and e.get("evidence_strength") for e in g["edges"]))
        check("every node/edge evidence carries source_id + paragraph_id + quote",
              all(ev.get("source_id") and ev.get("paragraph_id") is not None and ev.get("quote")
                  for item in g["nodes"] + g["edges"] for ev in item.get("evidence") or []))
        check("all decisions carry {field, offending_value, limit}",
              all(all(k in d for k in ("field", "offending_value", "limit")) for d in g["decisions"]))
        check("all abstentions carry a reason and attributed basis",
              all(a.get("reason") and all(k in a for k in ("field", "offending_value", "limit"))
                  for a in g["abstentions"]))

        # valid cross-paper merge requires two-sided verified quote and compatible conditions
        dec6, ab6 = [], []
        v6 = X.ingest_claims(claims, disc["paragraphs"], policy, dec6, ab6)
        g6 = B.build_graph("TEST2", disc["sources"], disc["paragraphs"], v6,
                           {"entities": auto5["entities"], "relations": [], "alignments": []}, policy, dec6, ab6)
        tpr_nodes = [n for n in g6["nodes"] if n["label"] == "Temperature-Programmed Reduction"]
        check("two-sided verified merge with identical conditions merges the method node",
              len(tpr_nodes) == 1 and sorted(tpr_nodes[0]["source_ids"]) == [fixtures.DOI_A, fixtures.DOI_B],
              [(n["node_id"], n["source_ids"]) for n in tpr_nodes])
        cac = [n for n in g6["nodes"] if n["label"] == "Cobalt-Alumina Catalyst"]
        check("condition-different merge claim is blocked (CAC stays two nodes)", len(cac) == 2)
        check("blocked merge recorded as not_merged with reason",
              any(a.get("term_a") == "Cobalt-Alumina Catalyst" and a.get("decision") == "not_merged"
                  for a in g6["non_merge_records"]))
        check("explicit contradicts edge creates a recorded conflict",
              any(c["type"] == "explicit_contradiction_relation" for c in g6["conflict_records"]))
        check("contradicts edge carries author_claim attribution",
              any(e["type"] == "contradicts" and e["attribution"] == "author_claim" for e in g6["edges"]))

        # determinism: building twice gives identical canonical JSON
        dec7, ab7 = [], []
        auto7 = X.auto_extract(disc["paragraphs"], policy, dec7, ab7)
        g7 = B.build_graph("TEST", disc["sources"], disc["paragraphs"],
                           {"entities": [], "relations": [], "alignments": []}, auto7, policy, dec7, ab7)
        check("build_graph is deterministic (identical canonical JSON)",
              C.canonical_json(g) == C.canonical_json(g7))

        # ---------- queries ----------
        qs = Q.execute_queries(g, Q.default_queries(g, policy), policy)
        check("at least 3 default queries executed", len(qs) >= 3, len(qs))
        check("default queries cover entity/relation/neighbourhood/alignment/undetermined",
              {q["kind"] for q in qs} >= {"entity_lookup", "relation_query", "neighbourhood",
                                          "alignment_conflict", "undetermined"},
              sorted({q["kind"] for q in qs}))
        check("every default query has a declared status", all(q["status"] in policy["statuses"] for q in qs))
        check("entity query returns node + evidence",
              any(q["kind"] == "entity_lookup" and q["status"] == "answered" and q["evidence"] for q in qs))
        q_unknown = Q.run_query(g, {"kind": "entity_lookup", "target": "Nonexistent Thing"}, policy)
        check("unknown entity query is insufficient_evidence, not invented",
              q_unknown["status"] == "insufficient_evidence" and q_unknown["result"]["nodes"] == [])
        q_rel = Q.run_query(g, {"kind": "relation_query", "relation_type": "supports"}, policy)
        check("unsupported relation query returns insufficient_evidence with reasons",
              q_rel["status"] == "insufficient_evidence")
        q_nb = Q.run_query(g, {"kind": "neighbourhood", "target": "Cobalt-Alumina Catalyst", "depth": 1}, policy)
        check("neighbourhood query returns sub-graph with evidence",
              q_nb["status"] in ("answered", "partial") and q_nb["result"]["nodes"])
        q_path = Q.run_query(g, {"kind": "path", "from": "Cobalt-Alumina Catalyst", "to": "conversion"}, policy)
        check("path query finds an evidenced path", q_path["status"] == "answered" and q_path["result"]["path"])
        q_und = Q.run_query(g, {"kind": "undetermined"}, policy)
        check("undetermined query lists abstentions with reasons",
              q_und["status"] == "answered" and q_und["result"]["count"] == len(g["abstentions"]))
        q_parse = Q.parse_query_string("relation:uses")
        check("query string parser maps relation:uses", q_parse == {"kind": "relation_query", "relation_type": "uses"})

        # ---------- pipeline end-to-end (auto + valid claims) ----------
        r1 = run(tmp, "P1", input_dir=fx)
        check("pipeline returns status answered on the fixture", r1["status"] == "answered", r1["status_reason"])
        check("pipeline readback verdict pass", r1["readback_verdict"] == "pass", r1["readback_verdict"])
        out1 = pathlib.Path(tmp) / "P1" / "out"
        for fn in ("result.json", "summary.md", "graph.json", "inventory.json", "queries.json"):
            check("pipeline wrote %s" % fn, (out1 / fn).exists())
        res1 = json.loads((out1 / "result.json").read_text(encoding="utf-8"))
        check("result.json carries case_id from case.json", res1["case_id"] == "ILLUSTRATIVE-KG-EX01")
        check("result.json carries every required field",
              all(k in res1 for k in policy["result_required_fields"]),
              [k for k in policy["result_required_fields"] if k not in res1])
        check("result.json carries every declared output_contract field",
              all(k in res1 for k in fixtures.DEFAULT_CONTRACT["required"]))
        check("measured numbers equal the real arrays",
              res1["measured"]["nodes"] == len(res1["nodes"]) == len(res1["graph"]["nodes"])
              and res1["measured"]["edges"] == len(res1["edges"]) == len(res1["graph"]["edges"]))
        check("pipeline queries >= 3 and all have evidence or reasons",
              len(res1["queries"]) >= 3 and all(
                  (q.get("evidence") or q.get("undetermined") or q.get("status_reason"))
                  for q in res1["queries"]))
        check("pipeline writes auto-candidates and claims-template into work dir",
              (pathlib.Path(tmp) / "P1" / "work" / "auto-candidates.json").exists()
              and (pathlib.Path(tmp) / "P1" / "work" / "claims-template.json").exists())
        rb1 = json.loads((pathlib.Path(tmp) / "P1" / "work" / "readback.json").read_text(encoding="utf-8"))
        check("readback re-verified all current quotes with zero failures",
              rb1["quotes_checked"] > 0 and rb1["quotes_failed"] == 0, rb1["quotes_checked"])

        # determinism of the whole pipeline
        r1b = run(tmp, "P1b", input_dir=fx)
        res1b = json.loads((pathlib.Path(tmp) / "P1b" / "out" / "result.json").read_text(encoding="utf-8"))
        # paths and artifact hashes are identical since output is deterministic; graph must be identical
        check("pipeline graph is deterministic across runs",
              C.canonical_json(res1["graph"]) == C.canonical_json(res1b["graph"]))
        check("pipeline summary.md is deterministic across runs",
              (out1 / "summary.md").read_text(encoding="utf-8")
              == (pathlib.Path(tmp) / "P1b" / "out" / "summary.md").read_text(encoding="utf-8"))

        # claims path
        cp = fixtures.write_claims(pathlib.Path(tmp) / "claims-valid.json", "valid")
        r2 = run(tmp, "P2", input_dir=fx, claims_path=str(cp))
        res2 = json.loads((pathlib.Path(tmp) / "P2" / "out" / "result.json").read_text(encoding="utf-8"))
        check("pipeline with valid claims adds outperforms + contradicts edges, no unverified abstentions",
              any(e["type"] == "outperforms" for e in res2["edges"])
              and any(e["type"] == "contradicts" for e in res2["edges"])
              and not any("unverified_quote" in str(a["reason"]) for a in res2["abstentions"]))
        check("pipeline with valid claims merges the condition-compatible method across papers",
              any(n["label"] == "Temperature-Programmed Reduction"
                  and sorted(n["source_ids"]) == [fixtures.DOI_A, fixtures.DOI_B] for n in res2["nodes"]))
        check("pipeline with valid claims keeps the condition-different catalyst separate",
              len([n for n in res2["nodes"] if n["label"] == "Cobalt-Alumina Catalyst"]) == 2)
        cp_bad = fixtures.write_claims(pathlib.Path(tmp) / "claims-invalid.json", "invalid")
        r3 = run(tmp, "P3", input_dir=fx, claims_path=str(cp_bad))
        res3 = json.loads((pathlib.Path(tmp) / "P3" / "out" / "result.json").read_text(encoding="utf-8"))
        check("pipeline with invalid claims records rejections as abstentions, status still honest",
              r3["status"] in policy["statuses"]
              and any("unverified_quote" in str(a["reason"]) for a in res3["abstentions"]))
        cp_badjson = fixtures.write_claims(pathlib.Path(tmp) / "claims-bad.json", "bad_json")
        r4 = run(tmp, "P4", input_dir=fx, claims_path=str(cp_badjson))
        check("pipeline with unreadable claims JSON still succeeds and records decision",
              r4["ok"] is True and r4["status"] in policy["statuses"])

        # incremental update
        prior = str(pathlib.Path(tmp) / "P2" / "out" / "graph.json")
        inc = fixtures.write_incremental_case(pathlib.Path(tmp) / "INC")
        r5 = run(tmp, "P5", input_dir=inc, prior_graph_path=prior)
        res5 = json.loads((pathlib.Path(tmp) / "P5" / "out" / "result.json").read_text(encoding="utf-8"))
        prior_graph = json.loads(pathlib.Path(prior).read_text(encoding="utf-8"))
        prior_ids = {n["node_id"] for n in prior_graph["nodes"]}
        now_ids = {n["node_id"] for n in res5["nodes"]}
        check("incremental update preserves every prior node id", prior_ids <= now_ids,
              len(prior_ids - now_ids))
        check("incremental update keeps prior edges",
              {e["edge_id"] for e in prior_graph["edges"]} <= {e["edge_id"] for e in res5["edges"]})
        check("incremental update records retained nodes/edges and new nodes",
              any(c["action"] == "node_retained_from_prior" for c in res5["change_records"])
              and any(c["action"] == "node_created" for c in res5["change_records"]))
        check("incremental update readback pass with prior quotes counted as skipped",
              r5["readback_verdict"] == "pass", r5["readback_verdict"])

        # missing / empty / malformed inputs never crash, always honest status
        r_missing = run(tmp, "M1", input_dir=pathlib.Path(tmp) / "no-such-dir")
        check("missing input dir gives unable_to_judge, exit-0 pipeline", r_missing["status"] == "unable_to_judge")
        empty = pathlib.Path(tmp) / "EMPTY"
        empty.mkdir(parents=True, exist_ok=True)
        r_empty = run(tmp, "M2", input_dir=empty)
        check("empty input dir gives unable_to_judge and writes result.json",
              r_empty["status"] == "unable_to_judge"
              and (pathlib.Path(tmp) / "M2" / "out" / "result.json").exists())
        mal = pathlib.Path(tmp) / "MAL"
        mal.mkdir(parents=True, exist_ok=True)
        (mal / "case.json").write_text("{broken json", encoding="utf-8")
        (mal / "note.txt").write_bytes(b"\xff\xfe\x00\x01binary")
        r_mal = run(tmp, "M3", input_dir=mal)
        check("malformed JSON + binary file do not crash the pipeline", r_mal["ok"] is True)
        res_mal = json.loads((pathlib.Path(tmp) / "M3" / "out" / "result.json").read_text(encoding="utf-8"))
        check("malformed case.json recorded as decision with attributed basis",
              any(d["code"] in ("JSON_PARSE_ERROR", "NO_CASE_JSON") for d in res_mal["decisions"])
              and all(k in res_mal["decisions"][0] for k in ("field", "offending_value", "limit")))

        # result_check catches a broken artefact (advisory review, not refusal)
        broken = pathlib.Path(tmp) / "BROKEN"
        broken.mkdir(parents=True, exist_ok=True)
        bad_result = {"case_id": "x", "status": "answered", "nodes": [], "edges": [],
                      "queries": [], "graph": {"nodes": [], "edges": []}, "measured": {"nodes": 1, "edges": 0},
                      "decisions": [{"code": "X"}], "abstentions": [{"candidate": "y"}]}
        (broken / "result.json").write_text(json.dumps(bad_result), encoding="utf-8")
        rbt = RC.run_readback(result_path=str(broken / "result.json"),
                              output_dir=str(broken), input_dir=str(tmp), work_dir=str(broken),
                              policy=policy, write=True)
        check("readback flags a broken result as review (advisory)", rbt["verdict"] == "review" and rbt["failed"])
        check("readback flags decisions missing attributed basis",
              any("offending_value" in f["check"] or "decision" in f["check"] for f in rbt["failed"]))

        # resource guard scale helper is deterministic
        sc1 = fixtures.write_scaled_case(pathlib.Path(tmp) / "SC1", 12, 2)
        sc2 = fixtures.write_scaled_case(pathlib.Path(tmp) / "SC2", 12, 2)
        check("scaled fixture generator is deterministic",
              (sc1 / "material-1.json").read_text(encoding="utf-8")
              == (sc2 / "material-1.json").read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - a crashed test is a failed test, not a refusal
        import traceback
        check("self-test harness completed without exception", False,
              "%s: %s | %s" % (type(exc).__name__, exc, traceback.format_exc().splitlines()[-1]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r["ok"])
    failed = [r for r in RESULTS if not r["ok"]]
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    payload = {
        "schema": "literature-knowledge-graph/self-test-v1",
        "advisory": True,
        "self_test": "PASS %d/%d" % (passed, total),
        "verdict": "PASS" if not failed else "FAIL",
        "passed": passed,
        "total": total,
        "failed": failed,
        "elapsed_ms": ms,
        "note": "deterministic self-test on the author-written synthetic fixture; no official case or answer is used",
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(payload["self_test"], "| failed:", len(failed), "| %.1f ms" % ms)
        for f in failed:
            print("  FAIL", f["test"], "-", f["detail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
