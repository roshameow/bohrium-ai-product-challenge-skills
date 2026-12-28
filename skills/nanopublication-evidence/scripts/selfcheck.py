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
import shutil
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
PKG = HERE.parent
sys.path.insert(0, str(PKG))
sys.path.insert(0, str(HERE))
from bind import bind  # noqa: E402
import review_export  # noqa: E402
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
    for fn in ("result.json", "nanopub.json", "assertions.csv", "evidence.csv"):
        check((out_dir / fn).is_file(), f"export file exists: {fn}", results)
    check(not any(p.suffix in {".jsonl", ".ndjson"} for p in out_dir.iterdir()),
          "exports contain no forbidden formats", results)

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
        a = {"assertion_id": "x1", "claim": "Alpha reduced beta by 5% in sample S.",
             "subject": "Alpha", "predicate": "reduced beta by 5%", "object": "beta",
             "polarity": "affirmative", "claim_type": "measurement", "epistemic_type": "direct_report",
             "qualifiers": [], "evidence": [{"evidence_id": "e1", "source_id": "s", "version": "v1",
                                             "quote": "Alpha reduced beta by 5% in sample S.", "locator": "p1", "role": "primary"}],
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
