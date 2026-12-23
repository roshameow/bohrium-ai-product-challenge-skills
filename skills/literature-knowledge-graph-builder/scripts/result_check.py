#!/usr/bin/env python3
"""result_check.py - read the finished result.json back against the published rules.

Re-derives, from the artefacts on disk and the supplied material:
  * result.json schema fields (including every declared output_contract field),
  * status vs measured evidence,
  * that every node/edge evidence quote is verbatim in the declared paragraph,
  * that every edge endpoint exists and every relation type is declared,
  * that >= 3 queries ran and each one carries a status + evidence or reasons,
  * that decisions carry {field, offending_value, limit} and abstentions carry reasons.

ADVISORY: always exits 0.  `verdict: review` is a hint to look at `failed`,
never a refusal.  Writes work/readback.json.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import kgcore as C  # noqa: E402


def run_readback(case_path=None, result_path="/app/output/result.json",
                 output_dir="/app/output", input_dir="/input", work_dir="/app/work",
                 policy=None, write=True):
    policy = policy or C.load_policy()
    res_path = pathlib.Path(result_path)
    out = pathlib.Path(output_dir)
    work = pathlib.Path(work_dir)
    checks = []
    failed = []

    def check(name, ok, detail=""):
        rec = {"check": name, "ok": bool(ok), "detail": detail}
        checks.append(rec)
        if not ok:
            failed.append(rec)

    result = C.read_json(res_path, None)
    check("result.json exists and parses as JSON", isinstance(result, dict),
          str(res_path) if isinstance(result, dict) else "missing or invalid JSON")
    if not isinstance(result, dict):
        payload = {"schema": "literature-knowledge-graph/readback-v1", "advisory": True,
                   "verdict": "review", "checks_total": len(checks),
                   "checks_passed": 0, "failed": failed, "quotes_checked": 0,
                   "quotes_failed": 0,
                   "note": "advisory read-back; exit code is always 0"}
        if write:
            C.write_json(work / "readback.json", payload)
        return payload

    statuses = policy.get("statuses", [])
    check("status is a declared value", result.get("status") in statuses,
          str(result.get("status")))
    check("case_id is present", bool(str(result.get("case_id") or "").strip()),
          str(result.get("case_id")))
    for field in policy.get("result_required_fields", []):
        check("required field present: %s" % field, field in result, "")
    # every declared output_contract field (if case.json is readable)
    contract_fields = []
    if case_path and pathlib.Path(case_path).exists():
        case = C.read_json(case_path, {}) or {}
        oc = case.get("output_contract") or {}
        if isinstance(oc, dict):
            props = oc.get("properties")
            if isinstance(props, dict):
                contract_fields = list(props.keys())
            elif isinstance(oc.get("required"), list):
                contract_fields = list(oc["required"])
    for field in contract_fields:
        check("output_contract field present: %s" % field, field in result, "")
    # graph consistency
    graph = result.get("graph") if isinstance(result.get("graph"), dict) else {}
    nodes = result.get("nodes") if isinstance(result.get("nodes"), list) else []
    edges = result.get("edges") if isinstance(result.get("edges"), list) else []
    measured = result.get("measured") if isinstance(result.get("measured"), dict) else {}
    check("graph.nodes matches result.nodes", len(graph.get("nodes") or []) == len(nodes),
          "%d vs %d" % (len(graph.get("nodes") or []), len(nodes)))
    check("graph.edges matches result.edges", len(graph.get("edges") or []) == len(edges),
          "%d vs %d" % (len(graph.get("edges") or []), len(edges)))
    check("measured.nodes equals len(nodes)", measured.get("nodes") == len(nodes),
          "%s vs %d" % (measured.get("nodes"), len(nodes)))
    check("measured.edges equals len(edges)", measured.get("edges") == len(edges),
          "%s vs %d" % (measured.get("edges"), len(edges)))
    node_ids = {n.get("node_id") for n in nodes if isinstance(n, dict)}
    rel_types = set((policy.get("relation_types") or {}).keys())
    min_quote = int(policy.get("limits", {}).get("min_quote_chars", 4))
    bad_ev = []
    for n in nodes:
        ev = n.get("evidence") or []
        if not ev:
            bad_ev.append({"item": n.get("node_id"), "problem": "node has no evidence"})
        for e in ev:
            if not (e.get("source_id") and e.get("paragraph_id") is not None
                    and isinstance(e.get("quote"), str) and len(e.get("quote")) >= min_quote
                    and e.get("quote_verified")):
                bad_ev.append({"item": n.get("node_id"), "problem": "node evidence incomplete or unverified"})
    for e in edges:
        ev = e.get("evidence") or []
        if not ev:
            bad_ev.append({"item": e.get("edge_id"), "problem": "edge has no evidence"})
        if e.get("type") not in rel_types:
            bad_ev.append({"item": e.get("edge_id"), "problem": "undeclared relation type %s" % e.get("type")})
        if e.get("subject") not in node_ids or e.get("object") not in node_ids:
            bad_ev.append({"item": e.get("edge_id"), "problem": "edge endpoint missing from nodes"})
        for evi in ev:
            if not (evi.get("source_id") and evi.get("paragraph_id") is not None
                    and isinstance(evi.get("quote"), str) and len(evi.get("quote")) >= min_quote
                    and evi.get("quote_verified")):
                bad_ev.append({"item": e.get("edge_id"), "problem": "edge evidence incomplete or unverified"})
    check("every node/edge has complete verified evidence and valid endpoints", not bad_ev,
          json.dumps(bad_ev[:5], ensure_ascii=False))

    # re-verify quotes against the material actually on disk
    quotes_checked = 0
    quotes_failed = 0
    quotes_skipped_prior = 0
    quote_failures = []
    if input_dir and pathlib.Path(input_dir).exists():
        disc = C.discover_input(str(input_dir), policy,
                                case_path=case_path if case_path and pathlib.Path(case_path).exists() else None)
        paragraphs = disc["paragraphs"]
        seen = set()
        for item in nodes + edges:
            # Items carried from a prior graph were verified against the prior material,
            # which is not part of the current input directory; they are counted
            # separately instead of being re-checked against the wrong files.
            if item.get("retained_from_prior"):
                for evi in item.get("evidence") or []:
                    key = (evi.get("source_id"), str(evi.get("paragraph_id")), evi.get("quote"))
                    if key not in seen:
                        seen.add(key)
                        quotes_skipped_prior += 1
                continue
            for evi in item.get("evidence") or []:
                key = (evi.get("source_id"), str(evi.get("paragraph_id")), evi.get("quote"))
                if key in seen:
                    continue
                seen.add(key)
                vq = C.verify_quote(paragraphs, evi.get("source_id"), evi.get("paragraph_id"),
                                    evi.get("quote"), policy)
                quotes_checked += 1
                if not vq.get("ok"):
                    quotes_failed += 1
                    quote_failures.append({"source_id": evi.get("source_id"),
                                           "paragraph_id": evi.get("paragraph_id"),
                                           "reason": vq.get("reason")})
        check("all evidence quotes re-verify verbatim in the supplied material "
              "(%d prior-graph quotes skipped: prior material not in this input)" % quotes_skipped_prior,
              quotes_failed == 0, json.dumps(quote_failures[:5], ensure_ascii=False))

    # queries
    queries = result.get("queries") if isinstance(result.get("queries"), list) else []
    min_q = int(policy.get("limits", {}).get("min_queries_required", 3))
    check("at least %d queries executed" % min_q, len(queries) >= min_q, str(len(queries)))
    bad_q = []
    for q in queries:
        if q.get("status") not in statuses:
            bad_q.append({"query": q.get("query_id"), "problem": "status not declared"})
            continue
        if not q.get("question"):
            bad_q.append({"query": q.get("query_id"), "problem": "no question text"})
        if q.get("status") in ("answered", "partial"):
            if not q.get("result"):
                bad_q.append({"query": q.get("query_id"), "problem": "answered without result"})
            if not (q.get("evidence") or []) and q.get("kind") != "source_summary":
                bad_q.append({"query": q.get("query_id"), "problem": "answered without evidence refs"})
        elif q.get("status") == "insufficient_evidence":
            if not (q.get("undetermined") or q.get("status_reason")):
                bad_q.append({"query": q.get("query_id"), "problem": "insufficient_evidence without reason"})
    check("every query carries a declared status, result and evidence/reason", not bad_q,
          json.dumps(bad_q[:5], ensure_ascii=False))

    # decisions {field, offending_value, limit}
    decisions = result.get("decisions") if isinstance(result.get("decisions"), list) else []
    bad_dec = [d for d in decisions if not isinstance(d, dict)
               or not all(k in d for k in ("code", "field", "offending_value", "limit"))]
    check("every decision carries {field, offending_value, limit}", not bad_dec,
          "%d incomplete" % len(bad_dec))
    abstentions = result.get("abstentions") if isinstance(result.get("abstentions"), list) else []
    bad_ab = [a for a in abstentions if not isinstance(a, dict)
              or not a.get("reason")
              or not all(k in a for k in ("field", "offending_value", "limit"))]
    check("every abstention carries a reason and attributed basis", not bad_ab,
          "%d incomplete" % len(bad_ab))
    # status vs measured evidence
    answered_q = sum(1 for q in queries if q.get("status") == "answered")
    if result.get("status") == "answered":
        check("status=answered implies nodes, edges and >= min queries answered",
              len(nodes) > 0 and len(edges) > 0 and answered_q >= min(min_q, len(queries)),
              "nodes=%d edges=%d answered=%d" % (len(nodes), len(edges), answered_q))
    if result.get("status") == "unable_to_judge":
        check("status=unable_to_judge implies zero paragraphs read",
              measured.get("paragraphs_read", 0) == 0, str(measured.get("paragraphs_read")))
    # artifacts
    artifacts = result.get("artifacts") if isinstance(result.get("artifacts"), dict) else {}
    for name, info in artifacts.items():
        if isinstance(info, dict) and info.get("written_last"):
            continue
        check("artifact exists: %s" % name, (out / name).exists(), str(out / name))
    verdict = "pass" if not failed else "review"
    payload = {
        "schema": "literature-knowledge-graph/readback-v1",
        "advisory": True,
        "verdict": verdict,
        "checks_total": len(checks),
        "checks_passed": len(checks) - len(failed),
        "failed": failed,
        "quotes_checked": quotes_checked,
        "quotes_failed": quotes_failed,
        "quotes_skipped_prior_graph": quotes_skipped_prior,
        "status": result.get("status"),
        "case_id": result.get("case_id"),
        "node_count": len(nodes),
        "edge_count": len(edges),
        "query_count": len(queries),
        "note": "advisory read-back; exit code is always 0",
        "checks": checks,
    }
    if write:
        C.write_json(work / "readback.json", payload)
    return payload


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read the result back (advisory, exit 0).")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--result", default="/app/output/result.json")
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        payload = run_readback(case_path=args.case, result_path=args.result,
                               output_dir=args.output_dir, input_dir=args.input,
                               work_dir=args.work, write=bool(args.out) or True)
        if args.out:
            C.write_json(args.out, payload)
        if args.json:
            print(json.dumps(payload, ensure_ascii=False))
        else:
            print("readback verdict=%s checks=%d/%d quotes=%d failed=%d"
                  % (payload["verdict"], payload["checks_passed"], payload["checks_total"],
                     payload["quotes_checked"], payload["quotes_failed"]))
    except Exception as exc:  # noqa: BLE001 - advisory layer
        print(json.dumps({"advisory": True, "ok": False,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
