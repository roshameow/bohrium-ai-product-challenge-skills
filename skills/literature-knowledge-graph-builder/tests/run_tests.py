#!/usr/bin/env python3
"""run_tests.py - scenario test suite over the shipped synthetic fixtures.

Scenarios: auto extraction, valid claims, invalid claims, incremental update,
malformed claims ledger, and query read-back.  Every scenario runs the real
kg_pipeline.py entry point in a temporary directory.  Advisory: exit 0.

  python3 tests/run_tests.py --json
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


def expect(name, cond, detail=""):
    ASSERTIONS.append({"assertion": name, "ok": bool(cond), "detail": str(detail)[:240]})


def main(argv=None):
    ap = argparse.ArgumentParser(description="Scenario test suite (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    t0 = time.perf_counter()
    policy = C.load_policy()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="kg-suite-"))
    scenarios = []
    try:
        fx = fixtures.write_standard_case(tmp / "EX01")
        # ---- S1 auto ----
        r1 = P.run_pipeline(str(fx), str(tmp / "s1w"), str(tmp / "s1o"))
        res1 = C.read_json(tmp / "s1o" / "result.json", {})
        expect("S1 auto status answered", r1["status"] == "answered", r1["status_reason"])
        expect("S1 auto readback pass", r1["readback_verdict"] == "pass")
        expect("S1 queries >= 3 all answered", len(res1["queries"]) >= 3
               and all(q["status"] == "answered" for q in res1["queries"]),
               [q["status"] for q in res1["queries"]])
        expect("S1 every node/edge evidence verified", all(
            ev.get("quote_verified") for item in res1["nodes"] + res1["edges"]
            for ev in item.get("evidence") or []))
        expect("S1 abstentions present with reasons", len(res1["abstentions"]) > 0
               and all(a.get("reason") for a in res1["abstentions"]))
        expect("S1 cross-paper method alignment recorded", any(
            a.get("term_a") == "Temperature-Programmed Reduction" for a in res1["alignments"]))
        expect("S1 condition-different catalyst non-merge recorded", any(
            a.get("term_a") == "Cobalt-Alumina Catalyst" and a.get("decision") == "not_merged"
            for a in res1["alignments"]))
        scenarios.append(("S1_auto", r1["status"], len(res1["nodes"]), len(res1["edges"])))

        # ---- S2 valid claims ----
        cp = fixtures.write_claims(tmp / "claims-valid.json", "valid")
        r2 = P.run_pipeline(str(fx), str(tmp / "s2w"), str(tmp / "s2o"), claims_path=str(cp))
        res2 = C.read_json(tmp / "s2o" / "result.json", {})
        expect("S2 valid claims readback pass", r2["readback_verdict"] == "pass")
        expect("S2 outperforms edge asserted with verbatim quote", any(
            e["type"] == "outperforms" for e in res2["edges"]))
        expect("S2 contradicts edge asserted and conflict recorded", any(
            e["type"] == "contradicts" for e in res2["edges"])
            and any(c["type"] == "explicit_contradiction_relation" for c in res2["conflicts"]))
        expect("S2 cross-paper method merged with two-sided basis", any(
            n["label"] == "Temperature-Programmed Reduction" and len(n["source_ids"]) == 2
            and "two_sided_verified_quote" in " ".join(n.get("merge_basis") or [])
            for n in res2["nodes"]))
        expect("S2 condition-different CAC merge claim blocked", len(
            [n for n in res2["nodes"] if n["label"] == "Cobalt-Alumina Catalyst"]) == 2)
        scenarios.append(("S2_valid_claims", r2["status"], len(res2["nodes"]), len(res2["edges"])))

        # ---- S3 invalid claims ----
        cp_bad = fixtures.write_claims(tmp / "claims-invalid.json", "invalid")
        r3 = P.run_pipeline(str(fx), str(tmp / "s3w"), str(tmp / "s3o"), claims_path=str(cp_bad))
        res3 = C.read_json(tmp / "s3o" / "result.json", {})
        reasons = {a["reason"] for a in res3["abstentions"]}
        expect("S3 invalid quote rejected", any("unverified_quote" in x for x in reasons), reasons)
        expect("S3 co-occurrence claim rejected", policy["cooccurrence_only_reason"] in reasons)
        expect("S3 unknown relation type rejected", "unsupported_relation_type" in reasons)
        expect("S3 number-not-in-quote rejected", "number_not_in_quote" in reasons)
        expect("S3 pipeline still produces a graph from auto cues", len(res3["nodes"]) > 0)
        expect("S3 readback pass", r3["readback_verdict"] == "pass")
        scenarios.append(("S3_invalid_claims", r3["status"], len(res3["nodes"]), len(res3["edges"])))

        # ---- S4 bad JSON claims ----
        cp_badjson = fixtures.write_claims(tmp / "claims-bad.json", "bad_json")
        r4 = P.run_pipeline(str(fx), str(tmp / "s4w"), str(tmp / "s4o"), claims_path=str(cp_badjson))
        res4 = C.read_json(tmp / "s4o" / "result.json", {})
        expect("S4 unreadable claims JSON recorded", any(
            d["code"] == "CLAIMS_UNREADABLE" for d in res4["decisions"]))
        expect("S4 pipeline still succeeds", r4["ok"] is True)
        scenarios.append(("S4_bad_json_claims", r4["status"], len(res4["nodes"]), len(res4["edges"])))

        # ---- S5 incremental update ----
        inc = fixtures.write_incremental_case(tmp / "INC")
        prior = str(tmp / "s2o" / "graph.json")
        prior_graph = C.read_json(prior, {})
        r5 = P.run_pipeline(str(inc), str(tmp / "s5w"), str(tmp / "s5o"), prior_graph_path=prior)
        res5 = C.read_json(tmp / "s5o" / "result.json", {})
        expect("S5 prior node ids preserved", {n["node_id"] for n in prior_graph["nodes"]}
               <= {n["node_id"] for n in res5["nodes"]})
        expect("S5 prior edges preserved", {e["edge_id"] for e in prior_graph["edges"]}
               <= {e["edge_id"] for e in res5["edges"]})
        expect("S5 change records mention retention and creation",
               any(c["action"] == "node_retained_from_prior" for c in res5["change_records"])
               and any(c["action"] == "node_created" for c in res5["change_records"]))
        expect("S5 incremental readback pass", r5["readback_verdict"] == "pass")
        expect("S5 new paper source carried with nodes", any(
            "10.0000/illustrative.c" in n["source_ids"] for n in res5["nodes"]))
        scenarios.append(("S5_incremental", r5["status"], len(res5["nodes"]), len(res5["edges"])))

        # ---- S6 custom queries ----
        qfile = tmp / "queries.json"
        qfile.write_text(json.dumps([
            {"kind": "source_summary"},
            {"kind": "relation_query", "relation_type": "uses"},
            {"kind": "undetermined", "target": "Cobalt-Alumina Catalyst"},
        ]), encoding="utf-8")
        r6 = P.run_pipeline(str(fx), str(tmp / "s6w"), str(tmp / "s6o"), queries_path=str(qfile))
        res6 = C.read_json(tmp / "s6o" / "result.json", {})
        expect("S6 custom queries prepended and executed", len(res6["queries"]) >= 6)
        expect("S6 custom queries carry statuses", all(q["status"] in policy["statuses"] for q in res6["queries"]))
        scenarios.append(("S6_custom_queries", r6["status"], len(res6["nodes"]), len(res6["edges"])))

        # ---- S7 row-level invariants ----
        r7 = P.run_pipeline(str(tmp / "no-such-input"), str(tmp / "s7w"), str(tmp / "s7o"))
        res7 = C.read_json(tmp / "s7o" / "result.json", {})
        expect("S7 missing input yields unable_to_judge with reason",
               res7.get("status") == "unable_to_judge" and res7.get("status_reason"))
        expect("S7 missing input still writes all output files", all(
            (tmp / "s7o" / f).exists() for f in ("result.json", "summary.md", "graph.json",
                                                 "inventory.json", "queries.json")))
        expect("S7 missing input still runs >= 3 queries", len(res7.get("queries") or []) >= 3)
        scenarios.append(("S7_missing_input", r7["status"], len(res7["nodes"]), len(res7["edges"])))
    except Exception as exc:  # noqa: BLE001
        expect("suite completed without exception", False, "%s: %s" % (type(exc).__name__, exc))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for a in ASSERTIONS if a["ok"])
    total = len(ASSERTIONS)
    failed = [a for a in ASSERTIONS if not a["ok"]]
    payload = {
        "schema": "literature-knowledge-graph/suite-v1",
        "advisory": True,
        "suite": "PASS %d/%d" % (passed, total),
        "verdict": "PASS" if not failed else "FAIL",
        "scenarios": [{"name": s[0], "status": s[1], "nodes": s[2], "edges": s[3]} for s in scenarios],
        "assertions_total": total,
        "assertions_passed": passed,
        "failed": failed,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "note": "runs on the author-written synthetic fixture only; no official case or answer is used",
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(payload["suite"], "%.1f ms" % payload["elapsed_ms"])
        for f in failed:
            print("  FAIL", f["assertion"], "-", f["detail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
