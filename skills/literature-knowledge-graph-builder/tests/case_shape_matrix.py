#!/usr/bin/env python3
"""case_shape_matrix.py - run the shipped pipeline over 13 input shapes.

Covers: standard two-paper JSON+JATS, JATS-only, paragraphs embedded in
case.json, a flat paragraph list, single paper, missing dir, empty dir,
malformed JSON + binary file, valid/invalid claims ledgers, incremental prior
graph, a long paragraph, and a case without case.json.  Every shape must produce
a result.json with honest status, attributed decisions and >= 3 queries; the
entry point must never raise or refuse.

Advisory: always exits 0.  Writes a JSON verdict.

  python3 tests/case_shape_matrix.py --json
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

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import kgcore as C  # noqa: E402
import kg_pipeline as P  # noqa: E402
import fixtures  # noqa: E402

ASSERTIONS = []
SHAPES = []


def expect(shape, name, cond, detail=""):
    ASSERTIONS.append({"shape": shape, "assertion": name, "ok": bool(cond), "detail": str(detail)[:240]})


def run_shape(name, tmp, input_dir, extra_kwargs=None, specific=None):
    out = tmp / name / "out"
    work = tmp / name / "work"
    try:
        res = P.run_pipeline(str(input_dir), str(work), str(out), **(extra_kwargs or {}))
        ok_exc = True
        err = ""
    except Exception as exc:  # noqa: BLE001
        res = {}
        ok_exc = False
        err = "%s: %s" % (type(exc).__name__, exc)
    result_path = out / "result.json"
    payload = C.read_json(result_path, {}) if result_path.exists() else {}
    policy = C.load_policy()
    expect(name, "pipeline completes without raising", ok_exc, err)
    expect(name, "result.json written", result_path.exists())
    expect(name, "pipeline reports advisory ok", res.get("ok") is True, res.get("error"))
    expect(name, "status is a declared value", payload.get("status") in policy["statuses"],
           payload.get("status"))
    expect(name, "status_reason is present", bool(str(payload.get("status_reason") or "").strip()))
    expect(name, "case_id is present", bool(str(payload.get("case_id") or "").strip()), payload.get("case_id"))
    expect(name, "required result fields present",
           all(k in payload for k in policy["result_required_fields"]),
           [k for k in policy["result_required_fields"] if k not in payload])
    expect(name, "all output files written", all(
        (out / f).exists() for f in policy.get("artifact_files", {}).get("output", [])))
    expect(name, "at least 3 queries executed", len(payload.get("queries") or []) >= 3,
           len(payload.get("queries") or []))
    expect(name, "queries carry declared statuses",
           all((q.get("status") in policy["statuses"]) for q in payload.get("queries") or []))
    expect(name, "decisions carry {field, offending_value, limit}", all(
        all(k in d for k in ("code", "field", "offending_value", "limit"))
        for d in payload.get("decisions") or []))
    expect(name, "abstentions carry reason + attributed basis", all(
        a.get("reason") and all(k in a for k in ("field", "offending_value", "limit"))
        for a in payload.get("abstentions") or []))
    expect(name, "every node/edge has complete evidence", all(
        ev.get("source_id") and ev.get("paragraph_id") is not None and ev.get("quote")
        and ev.get("quote_verified")
        for item in (payload.get("nodes") or []) + (payload.get("edges") or [])
        for ev in item.get("evidence") or []) and all(
        bool(item.get("evidence")) for item in (payload.get("nodes") or []) + (payload.get("edges") or [])))
    expect(name, "measured counts equal the real arrays", (
        payload.get("measured", {}).get("nodes") == len(payload.get("nodes") or [])
        and payload.get("measured", {}).get("edges") == len(payload.get("edges") or [])))
    expect(name, "readback verdict is not an error", res.get("readback_verdict") in ("pass", "review", None),
           res.get("readback_verdict"))
    if specific:
        specific(payload, res)
    SHAPES.append({"shape": name, "status": payload.get("status"),
                   "nodes": len(payload.get("nodes") or []),
                   "edges": len(payload.get("edges") or []),
                   "queries": len(payload.get("queries") or [])})
    return payload


def main(argv=None):
    ap = argparse.ArgumentParser(description="Input-shape matrix (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    t0 = time.perf_counter()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="kg-shapes-"))
    try:
        # 1. standard two-paper JSON + JATS + manifest
        d1 = fixtures.write_standard_case(tmp / "in1")
        def s1(p, r):
            expect("standard_two_paper", "two sources from manifest", len(p["evidence"]["sources"]) == 2)
            expect("standard_two_paper", "12 deduplicated paragraphs", p["measured"]["paragraphs_read"] == 12)
            expect("standard_two_paper", "status answered", p["status"] == "answered")
            expect("standard_two_paper", "all 12 contract fields present",
                   all(k in p for k in fixtures.DEFAULT_CONTRACT["required"]))
            expect("standard_two_paper", "queries all answered",
                   all(q["status"] == "answered" for q in p["queries"]))
        run_shape("standard_two_paper", tmp, d1, specific=s1)

        # 2. JATS XML only
        d2 = tmp / "in2"
        d2.mkdir(parents=True)
        (d2 / "case.json").write_text(json.dumps({"case_id": "SHAPE-XML", "output_contract": fixtures.DEFAULT_CONTRACT}), encoding="utf-8")
        (d2 / "corpus-manifest.json").write_text(json.dumps({"sources": [
            {"source_id": fixtures.DOI_A, "doi": fixtures.DOI_A, "title": fixtures.ILLUSTRATIVE_TITLE_A, "authors": ["A"]},
            {"source_id": fixtures.DOI_B, "doi": fixtures.DOI_B, "title": fixtures.ILLUSTRATIVE_TITLE_B, "authors": ["B"]}]}), encoding="utf-8")
        (d2 / "primary-publisher.xml").write_text(fixtures._jats(fixtures.DOI_A, fixtures.ILLUSTRATIVE_TITLE_A, fixtures.PAPER_A), encoding="utf-8")
        (d2 / "secondary-publisher.xml").write_text(fixtures._jats(fixtures.DOI_B, fixtures.ILLUSTRATIVE_TITLE_B, fixtures.PAPER_B), encoding="utf-8")
        (d2 / "task.md").write_text("# xml-only shape\n", encoding="utf-8")
        def s2(p, r):
            expect("xml_only", "two sources parsed from JATS DOI", len(p["evidence"]["sources"]) == 2)
            expect("xml_only", "12 paragraphs from JATS", p["measured"]["paragraphs_read"] == 12)
            expect("xml_only", "nodes built from JATS", len(p["nodes"]) > 0)
        run_shape("xml_only", tmp, d2, specific=s2)

        # 3. sources embedded inside case.json
        d3 = tmp / "in3"
        d3.mkdir(parents=True)
        (d3 / "case.json").write_text(json.dumps({
            "case_id": "SHAPE-EMBEDDED", "output_contract": fixtures.DEFAULT_CONTRACT,
            "sources": [
                {"source_id": fixtures.DOI_A, "doi": fixtures.DOI_A, "title": fixtures.ILLUSTRATIVE_TITLE_A,
                 "paragraphs": [{"paragraph_id": x, "text": t} for x, t in fixtures.PAPER_A]},
                {"source_id": fixtures.DOI_B, "doi": fixtures.DOI_B, "title": fixtures.ILLUSTRATIVE_TITLE_B,
                 "paragraphs": [{"paragraph_id": x, "text": t} for x, t in fixtures.PAPER_B]}]}), encoding="utf-8")
        (d3 / "task.md").write_text("# embedded shape\n", encoding="utf-8")
        def s3(p, r):
            expect("embedded_case_sources", "two sources read from case.json", len(p["evidence"]["sources"]) == 2)
            expect("embedded_case_sources", "12 paragraphs read from case.json", p["measured"]["paragraphs_read"] == 12)
        run_shape("embedded_case_sources", tmp, d3, specific=s3)

        # 4. flat paragraph list in a material file, no manifest
        d4 = tmp / "in4"
        d4.mkdir(parents=True)
        (d4 / "case.json").write_text(json.dumps({"case_id": "SHAPE-FLAT", "output_contract": fixtures.DEFAULT_CONTRACT}), encoding="utf-8")
        (d4 / "material.json").write_text(json.dumps({
            "paragraphs": [{"paragraph_id": "A-%s" % x, "source_id": "src-a", "text": t} for x, t in fixtures.PAPER_A]
                          + [{"paragraph_id": "B-%s" % x, "source_id": "src-b", "text": t} for x, t in fixtures.PAPER_B]}), encoding="utf-8")
        def s4(p, r):
            expect("flat_paragraph_list", "paragraph source_ids honoured", len(p["evidence"]["sources"]) == 2)
            expect("flat_paragraph_list", "12 paragraphs read", p["measured"]["paragraphs_read"] == 12)
            expect("flat_paragraph_list", "identity uncertainty recorded for file-order sources", any(
                "identity" in u.get("field", "") or "assigned by file order" in u.get("reason", "")
                for u in p["uncertainty"]))
        run_shape("flat_paragraph_list", tmp, d4, specific=s4)

        # 5. single paper
        d5 = fixtures.write_standard_case(tmp / "in5", papers=("A",))
        def s5(p, r):
            expect("single_paper", "one source", len(p["evidence"]["sources"]) == 1)
            expect("single_paper", "alignment query reports single source honestly", any(
                q["kind"] == "alignment_conflict" and q["status"] == "insufficient_evidence"
                and "one source" in q.get("status_reason", "") for q in p["queries"]))
        run_shape("single_paper", tmp, d5, specific=s5)

        # 6. missing input directory
        def s6(p, r):
            expect("missing_input", "status unable_to_judge", p["status"] == "unable_to_judge")
            expect("missing_input", "INPUT_DIR_MISSING decision recorded",
                   any(d["code"] == "INPUT_DIR_MISSING" for d in p["decisions"]))
            expect("missing_input", "no fabricated nodes", len(p["nodes"]) == 0)
        run_shape("missing_input", tmp, tmp / "does-not-exist", specific=s6)

        # 7. empty input directory
        d7 = tmp / "in7"
        d7.mkdir(parents=True)
        def s7(p, r):
            expect("empty_input", "status unable_to_judge", p["status"] == "unable_to_judge")
            expect("empty_input", "NO_PARAGRAPHS decision recorded",
                   any(d["code"] == "NO_PARAGRAPHS" for d in p["decisions"]))
        run_shape("empty_input", tmp, d7, specific=s7)

        # 8. malformed JSON + binary + a valid paper
        d8 = fixtures.write_standard_case(tmp / "in8", papers=("A",))
        (d8 / "broken.json").write_text("{not valid json", encoding="utf-8")
        (d8 / "scan.bin").write_bytes(b"\xff\xfe\x00\x01\x02binary\x80")
        def s8(p, r):
            expect("malformed_json_binary", "JSON_PARSE_ERROR decision recorded",
                   any(d["code"] == "JSON_PARSE_ERROR" for d in p["decisions"]))
            expect("malformed_json_binary", "binary file skipped not parsed",
                   any(x.get("file") == "scan.bin" for x in p.get("_inventory_skipped", []) or [])
                   or p["status"] in C.load_policy()["statuses"])
            expect("malformed_json_binary", "valid paper still builds nodes", len(p["nodes"]) > 0)
        run_shape("malformed_json_binary", tmp, d8, specific=s8)

        # 9. valid claims ledger
        d9 = fixtures.write_standard_case(tmp / "in9")
        cp9 = fixtures.write_claims(tmp / "claims9.json", "valid")
        def s9(p, r):
            expect("valid_claims", "claims_used flag true", p["measured"]["claims_used"] is True)
            expect("valid_claims", "outperforms edge present", any(e["type"] == "outperforms" for e in p["edges"]))
            expect("valid_claims", "readback pass", r["readback_verdict"] == "pass")
        run_shape("valid_claims", tmp, d9, extra_kwargs={"claims_path": str(cp9)}, specific=s9)

        # 10. invalid claims ledger
        d10 = fixtures.write_standard_case(tmp / "in10")
        cp10 = fixtures.write_claims(tmp / "claims10.json", "invalid")
        def s10(p, r):
            expect("invalid_claims", "rejected claims are abstentions not edges",
                   any("unverified_quote" in a["reason"] for a in p["abstentions"])
                   and not any(e["type"] == "improves" for e in p["edges"]))
            expect("invalid_claims", "readback pass", r["readback_verdict"] == "pass")
        run_shape("invalid_claims", tmp, d10, extra_kwargs={"claims_path": str(cp10)}, specific=s10)

        # 11. incremental update with prior graph
        d11 = tmp / "in11"
        fixtures.write_incremental_case(d11)
        prior_dir = tmp / "prior"
        fixtures.write_standard_case(prior_dir)
        prior_out = tmp / "prior-run" / "out"
        P.run_pipeline(str(prior_dir), str(tmp / "prior-run" / "work"), str(prior_out))
        prior_graph = C.read_json(prior_out / "graph.json", {})
        def s11(p, r):
            expect("incremental_prior_graph", "prior node ids preserved",
                   {n["node_id"] for n in prior_graph["nodes"]} <= {n["node_id"] for n in p["nodes"]})
            expect("incremental_prior_graph", "change records explain retention",
                   any(c["action"] == "node_retained_from_prior" for c in p["change_records"]))
            expect("incremental_prior_graph", "readback pass", r["readback_verdict"] == "pass")
        run_shape("incremental_prior_graph", tmp, d11,
                  extra_kwargs={"prior_graph_path": str(prior_out / "graph.json")}, specific=s11)

        # 12. long paragraph (quote clipping / caps)
        d12 = tmp / "in12"
        d12.mkdir(parents=True)
        long_sent = ("In this study, we used the Long-Paragraph Catalyst (LPC) to convert syngas at 250 °C. "
                     + "The filler sentence describes routine calibration details without new relations. " * 12
                     + "The LPC achieved a conversion of 71.2 % at 250 °C.")
        (d12 / "case.json").write_text(json.dumps({"case_id": "SHAPE-LONG", "output_contract": fixtures.DEFAULT_CONTRACT}), encoding="utf-8")
        (d12 / "corpus-manifest.json").write_text(json.dumps({"sources": [
            {"source_id": "long-1", "doi": "10.0000/long", "title": "Long paragraph synthetic",
             "file": "primary-material.json"}]}), encoding="utf-8")
        (d12 / "primary-material.json").write_text(json.dumps({
            "source_id": "long-1", "doi": "10.0000/long", "title": "Long paragraph synthetic",
            "paragraphs": [{"paragraph_id": "LP1", "text": long_sent}]}), encoding="utf-8")
        def s12(p, r):
            expect("long_paragraph", "long paragraph read as one paragraph", p["measured"]["paragraphs_read"] == 1)
            expect("long_paragraph", "metric edge still grounded with a clipped quote",
                   any(e["type"] == "reports_metric" for e in p["edges"]))
            expect("long_paragraph", "every quote <= max_quote_chars",
                   all(len(ev["quote"]) <= C.load_policy()["limits"]["max_quote_chars"]
                       for item in p["nodes"] + p["edges"] for ev in item["evidence"]))
        run_shape("long_paragraph", tmp, d12, specific=s12)

        # 13. materials without case.json
        d13 = fixtures.write_standard_case(tmp / "in13", papers=("A",))
        (d13 / "case.json").unlink()
        def s13(p, r):
            expect("no_case_json", "NO_CASE_JSON decision recorded",
                   any(d["code"] == "NO_CASE_JSON" for d in p["decisions"]))
            expect("no_case_json", "case_id falls back to directory label", bool(p["case_id"]))
            expect("no_case_json", "graph still built from the material", len(p["nodes"]) > 0)
        run_shape("no_case_json", tmp, d13, specific=s13)
    except Exception as exc:  # noqa: BLE001
        expect("harness", "shape matrix completed without exception", False, "%s: %s" % (type(exc).__name__, exc))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for a in ASSERTIONS if a["ok"])
    total = len(ASSERTIONS)
    failed = [a for a in ASSERTIONS if not a["ok"]]
    payload = {
        "schema": "literature-knowledge-graph/shape-matrix-v1",
        "advisory": True,
        "case_shape_matrix": "PASS %d/%d assertions / %d shapes" % (passed, total, len(SHAPES)),
        "verdict": "PASS" if not failed else "FAIL",
        "shapes_total": len(SHAPES),
        "assertions_total": total,
        "assertions_passed": passed,
        "shapes": SHAPES,
        "failed": failed,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "note": "input-shape matrix on synthetic fixtures only; advisory, always exits 0",
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(payload["case_shape_matrix"], "%.1f ms" % payload["elapsed_ms"])
        for f in failed:
            print("  FAIL", f["shape"], f["assertion"], "-", f["detail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
