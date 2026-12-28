#!/usr/bin/env python3
"""Package self-check: binding contract, synthetic 20-assertion demo, adversarial cases.

Runs only against bundled synthetic fixtures and writes scratch files under
--workdir (default: work/selfcheck). Never claims platform measurements.
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
import copy
import json
import pathlib
import hashlib
import shutil
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
PKG = HERE.parent
sys.path.insert(0, str(PKG))
sys.path.insert(0, str(HERE))
from bind import bind  # noqa: E402
import review_export  # noqa: E402
import rdf_trig  # noqa: E402
import case_prepare  # noqa: E402


def check(cond, msg, results):
    results.append((bool(cond), msg))
    if not cond:
        print(f"FAIL: {msg}")


def binding_contract(results):
    docs = [
        {"source_id": "d1", "version": "v1", "blocks": [
            {"locator": "p1¶2", "text": "At 2 h, group A recorded 12 units. Group B recorded 9 units."},
            {"locator": "p3.table2.row1", "text": "Group B recorded 9 units."}]},
        {"source_id": "d1", "version": "v2", "blocks": [
            {"locator": "p1¶2", "text": "At 2 h, group A recorded 13 units."}]},
    ]
    a = "At 2 h, group A recorded 12 units."
    b = "Group B recorded 9 units."

    def run(quote, loc=None, v="v1", src="d1", data=docs):
        ref = {"source_id": src, "version": v, "quote": quote}
        if loc is not None:
            ref["locator"] = loc
        return bind(data, ref)

    check(run(a).get("status") == "located" and run(a).get("locator") == "p1¶2"
          and run(a).get("start") == 0 and run(a).get("end") == len(a),
          "contract: unique quote located with offsets", results)
    check(run(b).get("status") == "ambiguous", "contract: repeated quote ambiguous", results)
    check(run(b, "p1¶2").get("start") == len(a) + 1 and run(b, "p1¶2").get("status") == "located",
          "contract: locator hint disambiguates", results)
    check(run(a, "p3.table2.row1").get("status") == "quote_missing", "contract: wrong locator rejected", results)
    check(run(a, v="v2").get("status") == "quote_missing", "contract: cross-version rejected", results)
    check(run(a, v="v3").get("status") == "source_missing", "contract: missing version", results)
    check(run(a, src="d2").get("status") == "source_missing", "contract: missing source", results)
    check(run("  ").get("status") == "empty_quote", "contract: blank quote rejected", results)
    check(run("group A recorded 1.2 units.").get("status") == "quote_missing",
          "contract: numeric drift rejected", results)
    d2 = copy.deepcopy(docs)
    d2[0]["blocks"][0]["text"] = "aaaa"
    check(run("aaa", "p1¶2", data=d2).get("status") == "ambiguous", "contract: overlapping repeats ambiguous", results)


def mini_suite_check(results):
    suite = json.loads((PKG / "examples" / "mini_suite.json").read_text(encoding="utf-8"))
    if not suite.get("synthetic"):
        check(False, "mini_suite must be marked synthetic", results)
        return
    for case in suite["binding_cases"]:
        ref = {"source_id": case.get("source_id", "d1"), "version": case["version"], "quote": case["quote"]}
        if "locator" in case:
            ref["locator"] = case["locator"]
        got = bind(suite["documents"], ref)
        check(got.get("status") == case["expected_status"],
              f"mini_suite {case['id']} ({case['kind']}): expected {case['expected_status']}, got {got.get('status')}",
              results)


def pkg_checks(results):
    for rel in ("SKILL.md", "bind.py", "scripts/case_prepare.py", "scripts/review_export.py",
                "scripts/dedup_candidates.py",
                "vocab/controlled_vocab.json", "examples/synthetic_case.json",
                "examples/synthetic_assertions_20.json", "examples/mini_suite.json",
                "examples/demo_commands.md", "references/field_dictionary.md",
                "references/review_checklist.md", "SUBMISSION.md"):
        check((PKG / rel).is_file(), f"package file present: {rel}", results)
    skill = (PKG / "SKILL.md").read_text(encoding="utf-8")
    check(skill.startswith("---\n") and "\nname:" in skill and "\ndescription:" in skill,
          "SKILL.md has YAML frontmatter with name/description", results)
    for p in PKG.rglob("*"):
        if p.is_file():
            check(p.suffix.lower() not in {".jsonl", ".ndjson", ".sha256", ".pyc"},
                  f"no forbidden suffix: {p.relative_to(PKG)}", results)
    for jp in PKG.rglob("*.json"):
        try:
            json.loads(jp.read_text(encoding="utf-8"))
            ok = True
        except Exception:
            ok = False
        check(ok, f"valid JSON: {jp.relative_to(PKG)}", results)


def example_run(results, workdir):
    if workdir.exists():
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True)
    index_path = workdir / "case_index.json"
    out_dir = workdir / "demo_out"
    cp = subprocess.run([sys.executable, "-B", str(HERE / "case_prepare.py"),
                         "--case", str(PKG / "examples" / "synthetic_case.json"),
                         "--out", str(index_path)], capture_output=True, text=True)
    check(cp.returncode == 0 and index_path.exists(), "prepare synthetic case succeeds", results)
    rp = subprocess.run([sys.executable, "-B", str(HERE / "review_export.py"),
                         "--case-index", str(index_path),
                         "--draft", str(PKG / "examples" / "synthetic_assertions_20.json"),
                         "--out", str(out_dir)], capture_output=True, text=True)
    check(rp.returncode == 3, "20-assertion demo returns honest partial status (exit 3)", results)
    result = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    check(result["case_id"] == "SYNTHETIC-NANO-001", "case_id preserved", results)
    check(result["synthetic"] is True, "synthetic flag preserved", results)
    check(len(result["assertions"]) == 20, "20 synthetic assertions exported", results)
    check(result["status"] == "partial", "status partial because unresolved items remain", results)
    check(len(result["evidence"]) == 22, "all 22 evidence entries exported", results)
    check(sum(1 for e in result["evidence"] if e["status"] == "located") == 19,
          "19/22 evidence quotes located; failures not hidden", results)
    by_id = {a["assertion_id"]: a for a in result["assertions"]}
    for aid in ("a01", "a04", "a11", "a18", "a19"):
        check(by_id[aid]["outcome"] == "resolved", f"{aid} resolved", results)
    check(by_id["a20"]["outcome"] == "resolved_rejected"
          and by_id["a20"]["support"]["relation"] == "contradicted", "a20 contradicted not treated as support", results)
    for aid in ("a12", "a13", "a14"):
        check(by_id[aid]["outcome"] == "needs_fix", f"{aid} flagged for fix", results)
    check(by_id["a12"]["evidence"][0]["diagnostics"]["quote_present_in_other_versions_not_accepted"][0]["version"] == "v1",
          "cross-version diagnostic present but not accepted", results)
    check(by_id["a13"]["evidence"][0]["status"] == "ambiguous", "a13 ambiguity not hidden", results)
    check(by_id["a14"]["evidence"][0]["diagnostics"]["same_version_locations"] == ["p8¶1"],
          "a14 locator hint mismatch diagnostic", results)
    check(by_id["a11"]["epistemic_type"] == "inference" and by_id["a11"]["premises"] == ["a01", "a04"],
          "inference recorded with premises", results)
    check(all(a["binding_summary"]["location_only"] for a in result["assertions"]),
          "location marked as location-only everywhere", results)
    check(result["nanopublication"]["state"] == "local_draft_not_registered",
          "nanopublication not claimed registered", results)
    check(result["contract"]["missing_fields"] == [], "contract fields present", results)
    for fn in ("result.json", "nanopub.json", "nanopub.trig", "assertions.csv", "evidence.csv",
               "relations.csv", "dedup_decisions.csv", "dedup_candidates.csv"):
        check((out_dir / fn).is_file(), f"export file exists: {fn}", results)
    check(not any(p.suffix in {".jsonl", ".ndjson"} for p in out_dir.iterdir()),
          "exports contain no forbidden formats", results)

    # TriG serialization checks on the synthetic 20-assertion demo.
    trig_text = (out_dir / "nanopub.trig").read_text(encoding="utf-8")
    check(not rdf_trig.lint_trig(trig_text),
          f"nanopub.trig passes stdlib TriG lint: {rdf_trig.lint_trig(trig_text)[:3]}", results)
    check(all(f"{g} {{" in trig_text for g in ("sub:Head", "sub:assertion", "sub:provenance", "sub:pubinfo")),
          "nanopub.trig has head/assertion/provenance/pubinfo named graphs", results)
    check("@prefix np: <http://www.nanopub.org/nschema#> ." in trig_text
          and "a np:Nanopublication" in trig_text,
          "TriG uses public nanopublication np namespace", results)
    check("npev:publication-state-local-unpublished" in trig_text
          and "npev:publiclyRegistered false" in trig_text and "npev:signed false" in trig_text,
          "TriG declares local/unpublished state, no registration/signature", results)
    check("npev:mergedInto <urn:nanopub:local:" in trig_text
          and trig_text.count("npev:keptInExport true") == 20,
          "TriG keeps merged member a19 and all 20 assertions", results)
    check("npev:hasPremise <urn:nanopub:local:" in trig_text and "npev:inferencePremise" in trig_text
          and "npev:fromAssertion" in trig_text and "npev:toAssertion" in trig_text,
          "TriG links inference premises and controlled assertion relations", results)
    check("npev:binding-quote_missing" in trig_text and trig_text.count("oa:hasTarget") == 19,
          "TriG emits OA targets only for the 19 located evidence quotes", results)
    check(result["nanopublication"]["serializations"]["trig"] == "nanopub.trig"
          and result["nanopublication"]["trig_sha256"] == hashlib.sha256(trig_text.encode("utf-8")).hexdigest()
          and result["nanopublication"]["trig_graphs"] ==
          ["sub:Head", "sub:assertion", "sub:provenance", "sub:pubinfo"],
          "result.json records TriG serialization, graphs and sha256", results)

    # New capability checks on the synthetic 20-assertion demo.
    check(result["confidence_summary"]["authored"] == 20
          and all(a["confidence"]["level"] in review_export.load_vocab()["confidence_levels"]
                  and isinstance(a["confidence"]["rationale"], str) and a["confidence"]["rationale"].strip()
                  and a["confidence"]["machine_proven"] is False
                  for a in result["assertions"]),
          "all 20 synthetic assertions carry authored controlled confidence with rationale (not machine-proven)", results)
    rel_types = {r["type"] for r in result["assertion_relations"] if r["status"] == "valid"}
    check(result["relation_summary"]["valid"] == 6 and result["relation_summary"]["total"] == 6
          and rel_types == {"supports", "refutes", "equivalent_or_duplicate", "refines",
                            "different_scope_or_population"},
          "all six controlled assertion relations valid across five relation types", results)
    edge_types = [e["type"] for e in result["edges"]]
    check(edge_types.count("inference_premise") == 4
          and all(t in edge_types for t in ("supports", "refutes", "equivalent_or_duplicate",
                                            "refines", "different_scope_or_population")),
          "inference_premise edges preserved and assertion relations included in result edges", results)
    np_path = json.loads((out_dir / "nanopub.json").read_text(encoding="utf-8"))
    np_edge_types = [e["type"] for e in np_path["named_graphs"]["assertion_graph"]["edges"]]
    check("inference_premise" in np_edge_types and "refutes" in np_edge_types
          and len(np_path["named_graphs"]["assertion_graph"]["assertion_relations"]) == 6
          and "dedup_decisions" in np_path["named_graphs"]["assertion_graph"],
          "nanopub assertion graph includes inference edges, assertion relations and dedup decisions", results)
    csv_text = (out_dir / "relations.csv").read_text(encoding="utf-8")
    check("r03" in csv_text and "refutes" in csv_text and "located" in csv_text,
          "relations.csv exports relation with located evidence status", results)
    dedup_sum = result["dedup"]["summary"]
    check(dedup_sum["candidate_clusters"] == 2 and dedup_sum["candidate_pairs"] == 9
          and dedup_sum["decisions"] == 8 and dedup_sum["merged"] == 1
          and dedup_sum["unreviewed_pairs"] == 0
          and dedup_sum["assertions_kept_in_export"] == 20,
          "dedup candidates hinted, all pairs reviewed, true duplicate merged, no assertion deleted", results)
    check(result["dedup"]["merge_map"] == {"a05": ["a19"]}
          and by_id["a19"]["dedup"]["merged_into"] == "a05"
          and by_id["a19"]["outcome"] == "resolved",
          "merged representative/members recorded without deleting member assertion", results)
    check(all(c["candidate_only"] is True and c["auto_merge_applied"] is False
              and c["requires_agent_review"] is True for c in result["dedup"]["candidate_clusters"]),
          "dedup clusters are hint-only and never auto-merged", results)

    # No-text material handling.
    empty_txt = workdir / "empty.txt"
    empty_txt.write_text("   \n", encoding="utf-8")
    case = {"case_id": "SYNTHETIC-EMPTY-001", "synthetic": True,
            "materials": [{"source_id": "empty", "version": "v1", "path": "empty.txt"}]}
    case_path = workdir / "empty_case.json"
    case_path.write_text(json.dumps(case), encoding="utf-8")
    ep = subprocess.run([sys.executable, "-B", str(HERE / "case_prepare.py"),
                         "--case", str(case_path), "--out", str(workdir / "empty_index.json")],
                        capture_output=True, text=True)
    check(ep.returncode == 3, "empty/no-text source reported as ingestion issue (exit 3)", results)
    empty_index = json.loads((workdir / "empty_index.json").read_text(encoding="utf-8"))
    check(empty_index["sources"][0]["ingestion"]["status"] == "no_text_layer",
          "no_text_layer explicitly recorded", results)


def adversarial(results, workdir):
    index = {"schema_version": "1.0.0", "case_id": "T-1", "synthetic": True,
             "output_contract": {"required": ["case_id", "status", "assertions", "unresolved"]},
             "sources": [{"source_id": "s", "version": "v1", "metadata": {"title": "t", "authors": ["a"], "year": 2099},
                          "missing_metadata_fields": [], "ingestion": {"status": "ok"}, "blocks": [
                              {"locator": "p1", "text": "Alpha reduced beta by 5% in sample S. No change was seen in sample T."},
                              {"locator": "p2", "text": "Alpha reduced beta by 5% in sample S."}]},
                         {"source_id": "s", "version": "v2", "metadata": {}, "missing_metadata_fields": ["title", "authors", "year"],
                          "ingestion": {"status": "ok"}, "blocks": [{"locator": "p1", "text": "Alpha reduced beta by 9% in sample S."}]}]}

    def base_draft():
        return {"case_id": "T-1", "assertions": [], "unresolved": []}

    def run_case(name, draft, **kw):
        out = workdir / name
        return review_export.export(index, draft, out, **kw)

    def assertion(**over):
        ep = over.get("epistemic_type", "direct_report")
        direct = "inference" if ep == "inference" else ("unresolved" if ep == "unresolved" else "direct_report")
        strength = "derived_from_supported_premises" if ep == "inference" else "explicit_single_quote"
        a = {"assertion_id": "x1", "claim": "Alpha reduced beta by 5% in sample S.",
             "subject": "Alpha", "predicate": "reduced beta by 5%", "object": "beta",
             "polarity": "affirmative", "claim_type": "measurement", "epistemic_type": "direct_report",
             "qualifiers": [], "evidence": [{"evidence_id": "e1", "source_id": "s", "version": "v1",
                                             "quote": "Alpha reduced beta by 5% in sample S.", "locator": "p1", "role": "primary"}],
             "confidence": {"level": "moderate", "rationale": "test fixture confidence rationale",
                            "basis": {"directness": direct, "evidence_strength": strength,
                                      "consistency": "single_quote", "scope": "explicitly_bounded"}},
             "support": {"relation": "supported", "rationale": "explicit"}}
        a.update(over)
        return a

    # Cross-version quote rejected.
    d = base_draft(); d["assertions"] = [assertion(evidence=[{"evidence_id": "e1", "source_id": "s", "version": "v2",
        "quote": "Alpha reduced beta by 5% in sample S.", "role": "primary"}], support={"relation": "unclear", "rationale": "check"})]
    r = run_case("crossver", d)
    codes = [i["code"] for i in r["issues"]]
    check("evidence_quote_missing" in codes and r["evidence"][0]["status"] == "quote_missing", "cross-version not located", results)
    check(any(x["version"] == "v1" for x in r["evidence"][0]["diagnostics"]["quote_present_in_other_versions_not_accepted"]),
          "cross-version hint present", results)

    # Ambiguous quote rejected.
    d = base_draft(); d["assertions"] = [assertion(
        evidence=[{"evidence_id": "e1", "source_id": "s", "version": "v1",
                   "quote": "Alpha reduced beta by 5% in sample S.", "role": "primary"}],
        support={"relation": "unclear", "rationale": "check"})]
    r = run_case("ambiguous", d)
    check(r["evidence"][0]["status"] == "ambiguous", "ambiguous quote rejected", results)

    # Policy: supported without located primary evidence.
    d = base_draft(); d["assertions"] = [assertion(evidence=[{"evidence_id": "e1", "source_id": "s", "version": "v1",
        "quote": "fabricated sentence", "locator": "p1", "role": "primary"}])]
    r = run_case("noev", d)
    check("support_policy_violation" in [i["code"] for i in r["issues"]], "supported without located evidence rejected", results)

    # Policy: contradiction requires a contradicting role.
    d = base_draft(); d["assertions"] = [assertion(support={"relation": "contradicted", "rationale": "why"})]
    r = run_case("contra", d)
    check("contradiction_policy_violation" in [i["code"] for i in r["issues"]], "contradicted requires contradicting evidence", results)

    # Policy: missing qualifier quote.
    d = base_draft(); d["assertions"] = [assertion(qualifiers=[{"kind": "timepoint", "text": "at 3 h", "quote": "at 3 h"}])]
    r = run_case("qual", d)
    check(any(i["code"] == "qualifier_not_located" and i["severity"] == "error" for i in r["issues"]),
          "supported assertion with unlocated qualifier rejected", results)

    # Policy: inference requires premises and supported premises.
    d = base_draft(); d["assertions"] = [assertion(epistemic_type="inference", claim_type="synthesis_inference",
        support={"relation": "supported", "rationale": "derived"})]
    r = run_case("inf", d)
    check("inference_missing_premises" in [i["code"] for i in r["issues"]], "inference without premises rejected", results)

    d = base_draft()
    d["assertions"] = [
        assertion(assertion_id="p1", evidence=[{"evidence_id": "e1", "source_id": "s", "version": "v1",
            "quote": "does not exist", "locator": "p1", "role": "primary"}], support={"relation": "unclear", "rationale": "x"}),
        assertion(assertion_id="i1", claim="Derived claim.", claim_type="synthesis_inference", epistemic_type="inference",
                  premises=["p1"], support={"relation": "supported", "rationale": "derived"})]
    r = run_case("infprem", d)
    check("premise_not_supported" in [i["code"] for i in r["issues"]], "unsupported premise rejected", results)

    # Duplicate assertion id and case_id mismatch are fatal.
    d = base_draft(); d["assertions"] = [assertion(), assertion()]
    r = run_case("dup", d)
    check(r["status"] == "failed" and any(f["code"] == "duplicate_assertion_id" for f in r["fatal_errors"]),
          "duplicate assertion id fatal", results)
    d = base_draft(); d["case_id"] = "WRONG"; d["assertions"] = [assertion()]
    r = run_case("wrongcase", d)
    check(r["status"] == "failed" and any(f["code"] == "case_id_mismatch" for f in r["fatal_errors"]),
          "wrong case_id fatal", results)

    # Contract missing field fatal, downgrade allowed with explicit option.
    d = base_draft(); d["assertions"] = [assertion()]
    saved_contract = index["output_contract"]
    index["output_contract"] = {"required": ["case_id", "answer"]}
    r = run_case("contract", d)
    check(r["status"] == "failed" and any(f["code"] == "contract_fields_missing" for f in r["fatal_errors"]),
          "missing contract field fatal by default", results)
    r2 = run_case("contract_allow", d, allow_missing_contract=True)
    check(r2["status"] != "failed", "allow_missing_contract leaves status non-failed", results)
    d3 = base_draft(); d3["assertions"] = [assertion()]; d3["contract_values"] = {"answer": "present"}
    r3 = run_case("contract_ok", d3)
    check(r3["status"] == "success" and r3.get("answer") == "present",
          "contract_values supplies non-standard contract field", results)
    index["output_contract"] = saved_contract

    # Compound claim flagged, not auto-split.
    d = base_draft(); d["assertions"] = [assertion(claim="Alpha reduced beta by 5%. No change was seen in sample T.")]
    r = run_case("compound", d)
    check(any(f["code"] == "compound_claim_suspect" for f in r["review_flags"]), "multi-sentence claim flagged as suspect", results)

    # Empty quote and locator mismatch statuses.
    d = base_draft(); d["assertions"] = [assertion(evidence=[{"evidence_id": "e1", "source_id": "s", "version": "v1",
        "quote": "   ", "role": "primary"}], support={"relation": "unclear", "rationale": "x"})]
    r = run_case("emptyquote", d)
    check(r["evidence"][0]["status"] == "empty_quote", "empty quote status", results)
    d = base_draft(); d["assertions"] = [assertion(evidence=[{"evidence_id": "e1", "source_id": "s", "version": "v1",
        "quote": "Alpha reduced beta by 5% in sample S.", "locator": "p9", "role": "primary"}],
        support={"relation": "unclear", "rationale": "x"})]
    r = run_case("wrongloc", d)
    check(r["evidence"][0]["status"] == "quote_missing"
          and r["evidence"][0]["diagnostics"]["same_version_locations"] == ["p1", "p2"],
          "wrong locator plus duplicate locations reported", results)

    # Metadata gaps never invented.
    d = base_draft(); d["assertions"] = [assertion()]
    r = run_case("meta", d)
    v2 = [s for s in r["sources"] if s["version"] == "v2"][0]
    check(v2["missing_metadata_fields"] == ["title", "authors", "year"] and v2["metadata"] == {},
          "missing metadata recorded, not invented", results)




def feature_checks(results, workdir):
    """Adversarial tests for confidence, assertion relations and dedup/merge."""
    index = {
        "schema_version": "1.1.0", "case_id": "F-1", "synthetic": True,
        "output_contract": {"required": ["case_id", "status", "assertions", "unresolved"]},
        "sources": [{
            "source_id": "fs", "version": "v1",
            "metadata": {"title": "synthetic feature fixture", "authors": ["Example"], "year": 2099},
            "missing_metadata_fields": [], "ingestion": {"status": "ok"},
            "blocks": [
                {"locator": "p1", "text": "At 5 mg, compound Q reduced marker Z by 20% in sample A."},
                {"locator": "p2", "text": "At 10 mg, compound Q reduced marker Z by 20% in sample A."},
                {"locator": "p3", "text": "At 5 mg, compound Q did not reduce marker Z in sample A."},
                {"locator": "p4", "text": "At 5 mg, compound Q lowered marker Z by 20% in sample A."},
                {"locator": "p5", "text": "Marker Z was measured in sample A at 5 mg."},
            ],
        }],
    }
    vocab = review_export.load_vocab()

    def conf(level="moderate", direct="direct_report", strength="explicit_single_quote",
             consistency="single_quote", scope="explicitly_bounded",
             rationale="Fixture confidence rationale for structural tests."):
        return {"level": level, "rationale": rationale,
                "basis": {"directness": direct, "evidence_strength": strength,
                          "consistency": consistency, "scope": scope}}

    def base_assert(aid, claim, subject, predicate, obj, polarity, claim_type, quote, locator,
                    ev_id, qualifiers=None, **over):
        a = {
            "assertion_id": aid, "claim": claim, "subject": subject, "predicate": predicate,
            "object": obj, "polarity": polarity, "claim_type": claim_type,
            "epistemic_type": "direct_report", "qualifiers": qualifiers or [],
            "evidence": [{"evidence_id": ev_id, "source_id": "fs", "version": "v1",
                          "quote": quote, "locator": locator, "role": "primary"}],
            "support": {"relation": "supported", "rationale": "Explicit fixture sentence."},
            "confidence": conf(),
        }
        a.update(over)
        return a

    q1 = base_assert(
        "q1", "At 5 mg, compound Q reduced marker Z by 20% in sample A.",
        "compound Q", "reduced marker Z by 20% at 5 mg", "marker Z", "affirmative", "measurement",
        "At 5 mg, compound Q reduced marker Z by 20% in sample A.", "p1", "e_q1",
        qualifiers=[{"kind": "dose", "text": "5 mg", "quote": "At 5 mg", "locator": "p1"}],
        confidence=conf("high"))
    q2 = base_assert(
        "q2", "At a 5 mg dose, compound Q reduced marker Z by 20% in sample A.",
        "compound Q", "reduced marker Z by 20% at 5 mg", "marker Z", "affirmative", "measurement",
        "At 5 mg, compound Q lowered marker Z by 20% in sample A.", "p4", "e_q2",
        qualifiers=[{"kind": "dose", "text": "5 mg", "quote": "5 mg", "locator": "p4"}])
    q3 = base_assert(
        "q3", "At 10 mg, compound Q reduced marker Z by 20% in sample A.",
        "compound Q", "reduced marker Z by 20% at 10 mg", "marker Z", "affirmative", "measurement",
        "At 10 mg, compound Q reduced marker Z by 20% in sample A.", "p2", "e_q3",
        qualifiers=[{"kind": "dose", "text": "10 mg", "quote": "At 10 mg", "locator": "p2"}])
    q4 = base_assert(
        "q4", "At 5 mg, compound Q did not reduce marker Z in sample A.",
        "compound Q", "did not reduce marker Z at 5 mg", "marker Z", "negative", "negative_finding",
        "At 5 mg, compound Q did not reduce marker Z in sample A.", "p3", "e_q4",
        qualifiers=[{"kind": "dose", "text": "5 mg", "quote": "At 5 mg", "locator": "p3"}])
    q6 = {
        "assertion_id": "q6", "claim": "Marker Z was not measured in sample A.",
        "subject": "marker Z", "predicate": "was not measured in sample A", "object": None,
        "polarity": "negative", "claim_type": "negative_finding",
        "epistemic_type": "direct_report", "qualifiers": [],
        "evidence": [{"evidence_id": "e_q6", "source_id": "fs", "version": "v1",
                      "quote": "Marker Z was not measured in sample A.", "locator": "p5", "role": "primary"}],
        "support": {"relation": "unclear", "rationale": "Quote is absent from the fixture."},
        "confidence": conf("low", strength="not_located_or_not_assessed",
                           consistency="not_assessable", scope="not_bounded_or_not_assessed"),
    }

    def run_case(name, assertions, **extra):
        draft = {"case_id": "F-1", "assertions": assertions, "unresolved": []}
        draft.update(extra)
        return review_export.export(index, draft, workdir / name)

    # --- 1) Missing / invalid confidence: no crash, conservative default, honest partial.
    no_conf = {
        "assertion_id": "n1", "claim": "At 5 mg, compound Q reduced marker Z by 20% in sample A.",
        "subject": "compound Q", "predicate": "reduced marker Z by 20% at 5 mg", "object": "marker Z",
        "polarity": "affirmative", "claim_type": "measurement", "epistemic_type": "direct_report",
        "qualifiers": [],
        "evidence": [{"evidence_id": "e_n1", "source_id": "fs", "version": "v1",
                      "quote": "At 5 mg, compound Q reduced marker Z by 20% in sample A.",
                      "locator": "p1", "role": "primary"}],
        "support": {"relation": "supported", "rationale": "Explicit fixture sentence."},
    }
    r = run_case("conf_missing", [no_conf])
    a = r["assertions"][0]
    codes = [i["code"] for i in r["issues"]]
    check(r["status"] == "partial" and a["outcome"] == "resolved",
          "missing confidence does not crash or fail assertion; honest partial status kept", results)
    check(a["confidence"]["level"] == "low"
          and a["confidence"]["source"] == "default_conservative_missing"
          and a["confidence"]["honest_partial"] is True
          and a["confidence"]["machine_proven"] is False
          and bool(a["confidence"]["rationale"].strip()),
          "missing confidence gets conservative default level/rationale and honest_partial flag", results)
    check("confidence_missing_default_applied" in codes
          and any(f["code"] == "confidence_defaulted_diagnostic" for f in a["confidence"]["audit"]["findings"]),
          "missing confidence emits diagnostic and default-applied warning", results)
    check(a["confidence"]["basis"]["directness"] == "direct_report"
          and a["confidence"]["basis"]["evidence_strength"] == "not_located_or_not_assessed"
          and a["confidence"]["basis"]["consistency"] == "not_assessable",
          "missing confidence basis gets conservative per-field defaults", results)

    bad_conf = base_assert(
        "bc1", "At 5 mg, compound Q reduced marker Z by 20% in sample A.",
        "compound Q", "reduced marker Z by 20% at 5 mg", "marker Z", "affirmative", "measurement",
        "At 5 mg, compound Q reduced marker Z by 20% in sample A.", "p1", "e_bc1",
        confidence={"level": "certain", "rationale": "   ",
                    "basis": {"directness": "inference", "evidence_strength": "bogus",
                              "consistency": "single_quote", "scope": "explicitly_bounded"}})
    r = run_case("conf_bad", [bad_conf])
    bc = r["assertions"][0]
    codes = [i["code"] for i in r["issues"]]
    check(r["status"] == "partial" and bc["confidence"]["level"] == "low"
          and "confidence_level_invalid_default_applied" in codes
          and "confidence_rationale_missing_default_applied" in codes
          and "invalid_confidence_evidence_strength" in codes
          and "confidence_directness_mismatch" in codes,
          "invalid confidence level/basis and directness mismatch are diagnosed without crashing", results)
    check(bc["outcome"] == "needs_fix" and bc["confidence"]["honest_partial"] is True,
          "invalid confidence basis keeps honest partial and needs_fix diagnostics", results)

    # Confidence audit diagnostics: high confidence without located evidence.
    high_bad = dict(q6, assertion_id="hb1")
    high_bad["confidence"] = conf("high")
    high_bad["evidence"] = [dict(q6["evidence"][0], evidence_id="e_hb1")]
    r = run_case("conf_audit_high", [high_bad])
    flags = {f["code"] for f in r["review_flags"]}
    check("high_confidence_without_located_evidence" in flags
          and "strength_claimed_without_located_evidence" in flags
          and r["assertions"][0]["outcome"] == "needs_fix"
          and r["assertions"][0]["confidence"]["audit"]["semantic_truth_verified"] is False,
          "high confidence with unlocated evidence is flagged as non-authoritative audit diagnostic", results)

    # --- 2) Valid relation chain: inference_premise preserved + 5 relation types exported.
    a7 = base_assert(
        "a7", "At 5 mg in sample A, compound Q reduced marker Z by 20%.",
        "compound Q", "reduced marker Z by 20% at 5 mg in sample A", "marker Z",
        "affirmative", "measurement",
        "At 5 mg, compound Q reduced marker Z by 20% in sample A.", "p1", "e_a7",
        qualifiers=[{"kind": "dose", "text": "5 mg", "quote": "At 5 mg", "locator": "p1"},
                    {"kind": "sample", "text": "sample A", "quote": "sample A", "locator": "p1"}],
        confidence=conf("high"))
    a4 = base_assert(
        "a4", "Marker Z was measured in sample A at 5 mg.",
        "marker Z", "was measured in sample A at 5 mg", "sample A", "affirmative", "observation",
        "Marker Z was measured in sample A at 5 mg.", "p5", "e_a4",
        qualifiers=[{"kind": "dose", "text": "5 mg", "quote": "5 mg", "locator": "p5"}],
        confidence=conf("high"))
    a5 = {
        "assertion_id": "a5", "claim": "At 5 mg, marker Z was measured in sample A while compound Q reduced it by 20%.",
        "subject": "compound Q", "predicate": "reduced marker Z by 20% at 5 mg where marker Z was measured",
        "object": "marker Z", "polarity": "affirmative", "claim_type": "synthesis_inference",
        "epistemic_type": "inference", "premises": ["q1", "a4"],
        "qualifiers": [{"kind": "dose", "text": "5 mg", "quote": "At 5 mg", "locator": "p1"}],
        "evidence": [
            {"evidence_id": "e_a5a", "source_id": "fs", "version": "v1",
             "quote": "At 5 mg, compound Q reduced marker Z by 20% in sample A.", "locator": "p1", "role": "primary"},
            {"evidence_id": "e_a5b", "source_id": "fs", "version": "v1",
             "quote": "Marker Z was measured in sample A at 5 mg.", "locator": "p5", "role": "supporting"}],
        "support": {"relation": "supported", "rationale": "Combines two explicit fixture statements; labelled inference."},
        "confidence": conf("moderate", direct="inference", strength="derived_from_supported_premises",
                           consistency="multiple_consistent"),
    }
    clean_assertions = [q1, q2, q3, q4, a4, a7, a5]
    relations = [
        {"relation_id": "r_sup", "type": "supports", "from": "q1", "to": "a5",
         "rationale": "q1 is the direct 5 mg reduction report grounding inference a5.",
         "evidence_ids": ["e_q1", "e_a5a"]},
        {"relation_id": "r_ref", "type": "refutes", "from": "q4", "to": "q1",
         "rationale": "q4 states no reduction at 5 mg, contradicting q1's reduction claim.",
         "evidence_ids": ["e_q4", "e_q1"]},
        {"relation_id": "r_eq", "type": "equivalent_or_duplicate", "from": "q1", "to": "q2",
         "rationale": "q1 and q2 report the same 5 mg 20% reduction proposition with matching polarity and dose qualifier.",
         "evidence_ids": ["e_q1", "e_q2"]},
        {"relation_id": "r_refines", "type": "refines", "from": "a7", "to": "q1",
         "rationale": "a7 adds the explicit sample A qualifier, narrowing q1.",
         "evidence_ids": ["e_a7", "e_q1"]},
        {"relation_id": "r_diff", "type": "different_scope_or_population", "from": "q1", "to": "q3",
         "rationale": "q1 is at 5 mg and q3 at 10 mg; different dose scope, not duplicates.",
         "evidence_ids": ["e_q1", "e_q3"]},
    ]
    clean_decisions = [
        {"group_id": "dg1", "decision": "merged", "representative_assertion_id": "q1",
         "member_assertion_ids": ["q1", "q2"],
         "rationale": "True duplicate paraphrase at 5 mg with same qualifying dose and polarity; q1 representative.",
         "evidence_ids": ["e_q1", "e_q2"]},
    ]
    r = run_case("relation_chain", clean_assertions,
                 assertion_relations=relations, dedup_decisions=clean_decisions)
    valid_rels = [x for x in r["assertion_relations"] if x["status"] == "valid"]
    edge_types = [e["type"] for e in r["edges"]]
    check(len(valid_rels) == 5 and r["relation_summary"]["valid"] == 5,
          "valid relation chain: supports/refutes/equivalent/refines/different_scope all valid", results)
    check(edge_types.count("inference_premise") == 2
          and all(t in edge_types for t in ("supports", "refutes", "equivalent_or_duplicate",
                                            "refines", "different_scope_or_population")),
          "inference_premise preserved alongside relation edges", results)
    np = json.loads((workdir / "relation_chain" / "nanopub.json").read_text(encoding="utf-8"))
    check(len(np["named_graphs"]["assertion_graph"]["assertion_relations"]) == 5
          and len(np["named_graphs"]["assertion_graph"]["edges"]) == 7,
          "nanopub assertion graph carries both inference and relation edges", results)
    rows = (workdir / "relation_chain" / "relations.csv").read_text(encoding="utf-8").strip().splitlines()
    check(len(rows) == 6 and all("valid" in line for line in rows[1:]),
          "relations.csv exports all five valid relations", results)
    for rel in r["assertion_relations"]:
        if rel["status"] == "valid":
            refs_ok = all(x.get("status") == "located" and x.get("locator")
                          and isinstance(x.get("start"), int) and isinstance(x.get("end"), int)
                          for x in rel["evidence_refs"])
            if not refs_ok:
                check(False, f"relation {rel['relation_id']} evidence refs must carry located offsets", results)
    check(all(x.get("status") == "located" for rel in valid_rels for x in rel["evidence_refs"]),
          "all valid relation evidence refs are located with offsets", results)

    # --- 3) Wrong relation direction, polarity/qualifier equivalence, self-loop, dangling refs.
    bad_relations = [
        {"relation_id": "b_dir", "type": "supports", "from": "q6", "to": "q1",
         "rationale": "Wrong direction: q6 is unresolved and has no located evidence.",
         "evidence_ids": ["e_q1"]},
        {"relation_id": "b_eq_pol", "type": "equivalent_or_duplicate", "from": "q1", "to": "q4",
         "rationale": "Affirmative and negative cannot be equivalent.",
         "evidence_ids": ["e_q1", "e_q4"]},
        {"relation_id": "b_eq_dose", "type": "equivalent_or_duplicate", "from": "q1", "to": "q3",
         "rationale": "Different dose values cannot be equivalent.",
         "evidence_ids": ["e_q1", "e_q3"]},
        {"relation_id": "b_loop", "type": "supports", "from": "q1", "to": "q1",
         "rationale": "Self-loop must be rejected.",
         "evidence_ids": ["e_q1"]},
        {"relation_id": "b_endpoint", "type": "supports", "from": "missing_id", "to": "q1",
         "rationale": "Dangling endpoint must be rejected.",
         "evidence_ids": ["e_q1"]},
        {"relation_id": "b_ev_dangling", "type": "supports", "from": "q2", "to": "q1",
         "rationale": "Dangling evidence_id must be rejected.",
         "evidence_ids": ["e_missing"]},
        {"relation_id": "b_ev_unlocated", "type": "supports", "from": "q1", "to": "q6",
         "rationale": "Unlocated evidence must not be promoted to located.",
         "evidence_ids": ["e_q6"]},
        {"relation_id": "b_ev_other", "type": "supports", "from": "q1", "to": "q6",
         "rationale": "Evidence belonging to a non-endpoint assertion is rejected.",
         "evidence_ids": ["e_q2"]},
    ]
    r = run_case("relation_bad", [q1, q2, q3, q4, q6], assertion_relations=bad_relations)
    by_rel = {x["relation_id"]: x for x in r["assertion_relations"]}
    codes = [i["code"] for i in r["issues"]]
    check(by_rel["b_dir"]["status"] == "rejected" and "relation_direction_invalid" in codes,
          "supports with wrong/unsupported direction is rejected", results)
    check(by_rel["b_eq_pol"]["status"] == "rejected" and "relation_equivalence_polarity_mismatch" in codes,
          "equivalence across negation polarity is rejected", results)
    check(by_rel["b_eq_dose"]["status"] == "rejected" and "relation_equivalence_qualifier_conflict" in codes,
          "equivalence across different doses is rejected", results)
    check(by_rel["b_loop"]["status"] == "rejected" and "relation_self_loop" in codes,
          "self-loop relation is rejected", results)
    check(by_rel["b_endpoint"]["status"] == "rejected" and "relation_endpoint_not_found" in codes,
          "dangling relation endpoint is rejected", results)
    check(by_rel["b_ev_dangling"]["status"] == "rejected" and "relation_evidence_not_found" in codes,
          "dangling relation evidence_id is rejected", results)
    check(by_rel["b_ev_unlocated"]["status"] == "rejected" and "relation_evidence_not_located" in codes
          and r["assertions"][4]["evidence"][0]["status"] == "quote_missing",
          "unlocated evidence cited by relation is rejected and not upgraded", results)
    check(by_rel["b_ev_other"]["status"] == "rejected" and "relation_evidence_not_endpoint" in codes,
          "relation evidence outside endpoints is rejected", results)
    check(not any(e.get("relation_id") in by_rel for e in r["edges"]),
          "rejected relations are not exported as graph edges", results)
    # Duplicate relation id is fatal.
    dup_rel = [dict(relations[0]), dict(relations[1], relation_id="r_sup")]
    r = run_case("relation_dup_id", [q1, q3, a5], assertion_relations=dup_rel)
    check(r["status"] == "failed" and any(f["code"] == "duplicate_relation_id" for f in r["fatal_errors"]),
          "duplicate relation_id is fatal", results)
    # Refines direction suspect flag (from has fewer qualifiers than to).
    r = run_case("relation_refines_suspect", [q1, a7],
                 assertion_relations=[{"relation_id": "r_rev", "type": "refines", "from": "q1", "to": "a7",
                                       "rationale": "Likely reversed refinement; flagged for manual check.",
                                       "evidence_ids": ["e_q1", "e_a7"]}])
    check(any(f["code"] == "relation_refines_direction_suspect" for f in r["review_flags"])
          and r["assertion_relations"][0]["direction_check"]["status"] == "suspect",
          "refines with fewer from-qualifiers is flagged as direction suspect", results)

    # --- 4) Dedup: true duplicate merged vs negation / different dose rejected/kept.
    r = run_case("dedup_true_duplicate", [q1, q2], dedup_decisions=clean_decisions)
    check(r["status"] == "success", "clean true-duplicate merge yields success without unreviewed hints", results)
    check(r["dedup"]["summary"]["merged"] == 1 and r["dedup"]["merge_map"] == {"q1": ["q2"]}
          and len(r["assertions"]) == 2
          and r["assertions"][1]["dedup"]["merged_into"] == "q1",
          "true duplicate merged into representative; member kept in export with merged_into", results)
    check(r["dedup"]["summary"]["auto_merge_applied"] is False
          and r["dedup"]["candidate_clusters"][0]["candidate_only"] is True,
          "dedup merge only happens through explicit agent decision", results)

    neg_dose_decisions = [
        {"group_id": "nd1", "decision": "rejected", "member_assertion_ids": ["q1", "q4"],
         "rationale": "Negation differs (did not reduce vs reduced); not a duplicate.",
         "evidence_ids": ["e_q1", "e_q4"]},
        {"group_id": "nd2", "decision": "kept", "member_assertion_ids": ["q1", "q3"],
         "rationale": "Different dose (5 mg vs 10 mg); kept as distinct scope-specific assertions.",
         "evidence_ids": ["e_q1", "e_q3"]},
    ]
    r = run_case("dedup_neg_dose_ok", [q1, q3, q4], dedup_decisions=neg_dose_decisions)
    by_g = {d["group_id"]: d for d in r["dedup"]["decisions"]}
    check(by_g["nd1"]["status"] == "valid" and by_g["nd2"]["status"] == "valid"
          and r["dedup"]["merge_map"] == {}
          and all(a["dedup"]["merged_into"] is None for a in r["assertions"]),
          "negation and different-dose pairs are reviewed without merging", results)
    check(len(r["assertions"]) == 3,
          "no assertion is deleted by kept/rejected dedup decisions", results)

    try_merge_bad = [
        {"group_id": "m_pol", "decision": "merged", "representative_assertion_id": "q1",
         "member_assertion_ids": ["q1", "q4"], "rationale": "Attempt to merge negation.",
         "evidence_ids": ["e_q1", "e_q4"]},
        {"group_id": "m_dose", "decision": "merged", "representative_assertion_id": "q1",
         "member_assertion_ids": ["q1", "q3"], "rationale": "Attempt to merge different doses.",
         "evidence_ids": ["e_q1", "e_q3"]},
    ]
    r = run_case("dedup_merge_conflict", [q1, q3, q4], dedup_decisions=try_merge_bad)
    codes = [i["code"] for i in r["issues"]]
    by_g = {d["group_id"]: d for d in r["dedup"]["decisions"]}
    check("dedup_merge_polarity_conflict" in codes and by_g["m_pol"]["status"] == "rejected",
          "merging negation into affirmative duplicate is rejected", results)
    check("dedup_merge_qualifier_conflict" in codes and by_g["m_dose"]["status"] == "rejected",
          "merging different-dose assertions is rejected", results)
    check(r["dedup"]["merge_map"] == {},
          "rejected merge attempts produce no merge_map entry", results)

    bad_dedup = [
        {"group_id": "d1", "decision": "kept", "member_assertion_ids": ["q1", "missing_id"],
         "rationale": "dangling member", "evidence_ids": ["e_q1"]},
        {"group_id": "d2", "decision": "kept", "member_assertion_ids": ["q1", "q1"],
         "rationale": "duplicate member id", "evidence_ids": ["e_q1"]},
        {"group_id": "d3", "decision": "kept", "member_assertion_ids": ["q1", "q2"],
         "rationale": "  ", "evidence_ids": []},
        {"group_id": "d4", "decision": "merged", "representative_assertion_id": "q2",
         "member_assertion_ids": ["q1", "q2"], "rationale": "missing member evidence",
         "evidence_ids": ["e_q1"]},
        {"group_id": "d5", "decision": "merged", "representative_assertion_id": "q3",
         "member_assertion_ids": ["q1", "q2"], "rationale": "representative not a member",
         "evidence_ids": ["e_q1", "e_q2"]},
        {"group_id": "d6", "decision": "kept", "member_assertion_ids": ["q1"],
         "rationale": "dangling evidence", "evidence_ids": ["e_missing"]},
        {"group_id": "d7", "decision": "kept", "member_assertion_ids": ["q1"],
         "rationale": "evidence not from member", "evidence_ids": ["e_q2"]},
        {"group_id": "d8", "decision": "kept", "member_assertion_ids": ["q1"],
         "rationale": "unlocated evidence", "evidence_ids": ["e_q6"]},
        {"group_id": "d9", "decision": "merged", "representative_assertion_id": "q1",
         "member_assertion_ids": ["q1", "q6"], "rationale": "unsupported unlocated member",
         "evidence_ids": ["e_q1"]},
    ]
    r = run_case("dedup_bad_refs", [q1, q2, q3, q4, q6], dedup_decisions=bad_dedup)
    codes = [i["code"] for i in r["issues"]]
    for code in ("dedup_dangling_member_reference", "duplicate_dedup_member_id",
                 "dedup_missing_rationale", "dedup_evidence_required",
                 "dedup_merged_member_evidence_missing", "dedup_representative_invalid",
                 "dedup_evidence_not_found", "dedup_evidence_not_member",
                 "dedup_evidence_not_located", "dedup_merge_unsupported_member"):
        check(code in codes, f"dedup validation reports {code}", results)
    check(len(r["assertions"]) == 5 and r["dedup"]["merge_map"] == {},
          "invalid dedup decisions never drop assertions or create merges", results)

    dup_groups = [
        {"group_id": "gdup", "decision": "kept", "member_assertion_ids": ["q1", "q2"],
         "rationale": "first", "evidence_ids": ["e_q1", "e_q2"]},
        {"group_id": "gdup", "decision": "kept", "member_assertion_ids": ["q2", "q3"],
         "rationale": "duplicate group id", "evidence_ids": ["e_q2", "e_q3"]},
    ]
    r = run_case("dedup_dup_group", [q1, q2, q3], dedup_decisions=dup_groups)
    check(r["status"] == "failed" and any(f["code"] == "duplicate_dedup_group_id" for f in r["fatal_errors"]),
          "duplicate dedup group_id is fatal", results)

    double_merge = [
        {"group_id": "gm1", "decision": "merged", "representative_assertion_id": "q1",
         "member_assertion_ids": ["q1", "q2"], "rationale": "first merge",
         "evidence_ids": ["e_q1", "e_q2"]},
        {"group_id": "gm2", "decision": "merged", "representative_assertion_id": "q1",
         "member_assertion_ids": ["q1", "q2"], "rationale": "second merge of same members",
         "evidence_ids": ["e_q1", "e_q2"]},
    ]
    r = run_case("dedup_double_merge", [q1, q2], dedup_decisions=double_merge)
    check("dedup_assertion_in_multiple_merged_groups" in [i["code"] for i in r["issues"]]
          and r["dedup"]["decisions"][1]["status"] == "rejected",
          "assertion cannot be merged into more than one group", results)

    # Unreviewed candidate pairs stay visible as warnings, never auto-merged.
    r = run_case("dedup_unreviewed", [q1, q2])
    check(any(i["code"] == "dedup_candidate_unreviewed" for i in r["issues"])
          and r["dedup"]["summary"]["unreviewed_pairs"] > 0
          and r["dedup"]["merge_map"] == {}
          and any(u["unresolved_id"].startswith("dedup_hint_") for u in r["unresolved"]),
          "unreviewed candidate pairs are visible diagnostics and never auto-merged", results)
    check(all(a["dedup"]["merged_into"] is None for a in r["assertions"]),
          "similarity alone never merges assertions", results)

    # Standalone dedup candidate CLI: hints only, no merge.
    draft_path = workdir / "dedup_cli_draft.json"
    draft_path.write_text(json.dumps({"case_id": "F-1", "assertions": [q1, q2]}, ensure_ascii=False),
                          encoding="utf-8")
    cp = subprocess.run([sys.executable, "-B", str(HERE / "dedup_candidates.py"),
                         "--draft", str(draft_path)], capture_output=True, text=True)
    ok_json = False
    payload = {}
    try:
        payload = json.loads(cp.stdout)
        ok_json = True
    except Exception:
        ok_json = False
    check(cp.returncode == 0 and ok_json
          and payload.get("candidate_only") is True
          and payload.get("auto_merge_applied") is False
          and payload.get("requires_agent_review") is True
          and any(c["member_assertion_ids"] == ["q1", "q2"] for c in payload.get("candidate_clusters", [])),
          "dedup_candidates.py emits hint-only clusters without auto-merge", results)


def trig_checks(results, workdir):
    """Determinism, escaping, missing metadata, default-low confidence, empty/failed TriG."""
    idx = {"schema_version": "1.1.0", "case_id": "SC-TRIG", "synthetic": True,
           "output_contract": {"required": ["case_id", "status", "assertions", "unresolved"]},
           "sources": [{"source_id": "s 1/二", "version": "v1", "metadata": {},
                        "missing_metadata_fields": ["title", "authors", "year"],
                        "ingestion": {"status": "ok"},
                        "blocks": [{"locator": "p1",
                                    "text": 'Quote "x" \\ y\nnew line\ttab \x01 Δ 中文.'}]}]}
    quote = 'Quote "x" \\ y\nnew line\ttab \x01 Δ 中文.'
    draft = {"case_id": "SC-TRIG", "unresolved": [], "assertions": [{
        "assertion_id": "a 1/二", "claim": "Quote test claim.",
        "subject": "s", "predicate": "p", "object": None,
        "polarity": "affirmative", "claim_type": "observation", "epistemic_type": "direct_report",
        "qualifiers": [],
        "evidence": [{"evidence_id": "e 1", "source_id": "s 1/二", "version": "v1",
                      "quote": quote, "locator": "p1", "role": "primary"}],
        "support": {"relation": "supported", "rationale": 'quote "and" \\ rationale'},
    }]}
    d1 = workdir / "trig_escape_1"
    d2 = workdir / "trig_escape_2"
    r1 = review_export.export(idx, copy.deepcopy(draft), d1)
    r2 = review_export.export(idx, copy.deepcopy(draft), d2)
    t1 = (d1 / "nanopub.trig").read_text(encoding="utf-8")
    t2 = (d2 / "nanopub.trig").read_text(encoding="utf-8")
    check(t1 == t2 and r1["nanopublication"]["trig_sha256"] == r2["nanopublication"]["trig_sha256"],
          "TriG export is byte-stable across repeated exports", results)
    check(not rdf_trig.lint_trig(t1), f"escaping TriG passes lint: {rdf_trig.lint_trig(t1)[:3]}", results)
    check(r'\n' in t1 and r'\"' in t1 and r"\\" in t1 and r"\u0001" in t1 and "中文" in t1,
          "TriG escapes quotes/backslash/newline/control and keeps Unicode", results)
    check("dct:title" not in t1 and "dct:creator" not in t1 and "dct:date" not in t1
          and 'npev:missingMetadataField "title"' in t1,
          "TriG invents no metadata and marks missing fields", results)
    check("npev:confidence-low" in t1 and "npev:honestPartial true" in t1
          and "npev:machineProven false" in t1 and "npev:semanticSupportVerified false" in t1,
          "default-low confidence still serializes honestly", results)
    check("%E4%BA%8C" in t1, "non-ASCII IDs are percent-encoded into IRIs", results)
    empty = review_export.export(idx, {"case_id": "SC-TRIG", "assertions": [], "unresolved": []},
                                 workdir / "trig_empty")
    te = (workdir / "trig_empty" / "nanopub.trig").read_text(encoding="utf-8")
    check(empty["status"] == "failed" and not rdf_trig.lint_trig(te)
          and "npev:run-status-failed" in te and "npev:evidenceId" not in te,
          "empty/failed draft exports honest TriG without inventing evidence", results)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workdir", default="work/selfcheck")
    args = ap.parse_args()
    workdir = pathlib.Path(args.workdir).resolve()
    results = []
    binding_contract(results)
    mini_suite_check(results)
    pkg_checks(results)
    example_run(results, workdir)
    adversarial(results, workdir)
    feature_checks(results, workdir)
    trig_checks(results, workdir)
    passed = sum(1 for ok, _ in results if ok)
    failed = len(results) - passed
    print(f"selfcheck: {passed} passed, {failed} failed; workdir={workdir}")
    if failed:
        for ok, msg in results:
            if not ok:
                print("  FAILED:", msg)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
