#!/usr/bin/env python3
"""ab_harness.py - same-input A/B between a scripted base-agent-style proxy and
the shipped skill pipeline.

THIS IS AN ILLUSTRATIVE, DETERMINISTIC, SCRIPTED COMPARISON.  Arm A is a naive
scripted proxy written in this file to imitate typical base-agent output on the
same synthetic input (no quote verification, blind cross-paper same-name merge,
co-occurrence treated as a relation, no abstentions, one unevidenced query).
It is NOT a run of any language model and carries NO official score.  Arm B is
the real kg_pipeline.py output on the identical input.  Both arms are scored by
the SAME measuring function over their artefacts, with weights from
resources/kg-policy.json -> ab_rubric.

Advisory: always exits 0.

  python3 ab_harness.py --input <case-dir> --work <dir> --out ab.json --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import re
import shutil
import tempfile

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT / "scripts"))
sys.path.insert(0, str(PKG_ROOT / "tests"))

import kgcore as C  # noqa: E402
import kg_pipeline as P  # noqa: E402
import fixtures  # noqa: E402

NOTICE_ZH = ("示意对比：由确定性脚本从同一输入构造两臂并实测，不是任何大模型的真实运行，也不是官方分数。")


# ---------------------------------------------------------------------------
# Arm A: scripted naive base-agent-style proxy
# ---------------------------------------------------------------------------

def naive_artifact(case_id, sources, paragraphs, policy):
    """Deliberately naive scripted output: the failure modes named by the task."""
    # blind merge by label_key across papers; first-seen surface label wins
    nodes = {}
    label_to_node = {}
    for e in sorted([e for e in (naive_entities(paragraphs, policy))],
                    key=lambda x: (str(x.get("source_id")), str(x.get("paragraph_id")), x["label"])):
        key = C.label_key(e["label"])
        if key not in label_to_node:
            nid = "B-%03d" % (len(nodes) + 1)
            node = {
                "node_id": nid, "label": e["label"], "type": e["type"], "aliases": [],
                "source_ids": [e["source_id"]], "conditions": [], "degree": 0,
                "evidence": [{"source_id": e["source_id"], "paragraph_id": None,
                              "quote": e["label"], "quote_verified": False}],
                "merge_basis": [],
            }
            nodes[nid] = node
            label_to_node[key] = nid
        else:
            nid = label_to_node[key]
            if e["source_id"] not in nodes[nid]["source_ids"]:
                nodes[nid]["source_ids"].append(e["source_id"])  # blind cross-paper merge
    edges = []
    for i, (sl, ol, sid, pid, quote) in enumerate(naive_relation_pairs(paragraphs, label_to_node)):
        subj = label_to_node.get(C.label_key(sl))
        obj = label_to_node.get(C.label_key(ol))
        if not subj or not obj or subj == obj:
            continue
        edges.append({
            "edge_id": "BE-%03d" % (len(edges) + 1),
            "type": "related_to",  # not a declared relation type; co-occurrence as relation
            "subject": subj, "object": obj,
            "subject_label": nodes[subj]["label"], "object_label": nodes[obj]["label"],
            "source_id": sid, "paragraph_id": None, "quote": quote,
            "conditions": [], "direct_evidence": True, "attribution": "author_claim",
            "evidence_strength": "direct",
            "evidence": [{"source_id": sid, "paragraph_id": None, "quote": quote,
                          "quote_verified": False}],
        })
    queries = [{
        "query_id": "BQ-001", "kind": "entity_lookup",
        "question": "What is in the graph?",
        "parameters": {}, "status": "answered", "status_reason": "listed nodes",
        "result": {"nodes": [n["node_id"] for n in nodes.values()]},
        "evidence": [], "undetermined": [],
    }]
    return {
        "schema": "illustrative/base-agent-style-naive-proxy-v1",
        "case_id": case_id, "status": "answered",
        "nodes": list(nodes.values()), "edges": edges, "queries": queries,
        "abstentions": [], "alignments": [], "conflicts": [],
        "merge_records": [],
        "illustrative": True,
        "note": "scripted naive proxy, not a model run; no quotes carry paragraph locators",
    }


def naive_entities(paragraphs, policy):
    out = []
    acronym_rx = re.compile(policy.get("acronym_pattern", ""))
    metric_names = [m.casefold() for m in policy.get("metric_names", [])]
    for p in paragraphs:
        text = p.get("text") or ""
        for m in acronym_rx.finditer(text):
            out.append({"label": C.normalize_label(m.group(1)), "type": "Entity",
                        "source_id": p.get("source_id"), "paragraph_id": str(p.get("paragraph_id"))})
            out.append({"label": C.normalize_label(m.group(2)), "type": "Entity",
                        "source_id": p.get("source_id"), "paragraph_id": str(p.get("paragraph_id"))})
        for mn in metric_names:
            if mn in text.casefold():
                out.append({"label": mn, "type": "Metric",
                            "source_id": p.get("source_id"), "paragraph_id": str(p.get("paragraph_id"))})
    return out


def naive_relation_pairs(paragraphs, label_to_node):
    out = []
    keys = list(label_to_node.keys())
    for p in paragraphs:
        text = p.get("text") or ""
        low = C.label_key(text)
        present = [k for k in keys if k and k in low]
        for i in range(len(present)):
            for j in range(i + 1, len(present)):
                if present[i] != present[j]:
                    out.append((present[i], present[j], p.get("source_id"),
                                str(p.get("paragraph_id")), text[:120]))
    return out[:80]


# ---------------------------------------------------------------------------
# Shared measurement (same function for both arms)
# ---------------------------------------------------------------------------

def score_artifact(artifact, paragraphs, policy):
    """Measure five rubric dimensions from the artefact itself (0..1 each)."""
    nodes = artifact.get("nodes") or []
    edges = artifact.get("edges") or []
    queries = artifact.get("queries") or []
    rel_types = policy.get("relation_types") or {}
    attr_vals = set(policy.get("attribution_values") or [])
    strength_vals = set(policy.get("evidence_strength_values") or [])

    def ev_ok(ev):
        if not isinstance(ev, dict):
            return False
        if not (ev.get("source_id") and ev.get("paragraph_id") is not None and ev.get("quote")):
            return False
        vq = C.verify_quote(paragraphs, ev.get("source_id"), ev.get("paragraph_id"),
                            ev.get("quote"), policy)
        return bool(vq.get("ok"))

    # 1. evidence_binding: items with at least one re-verified quote
    items = nodes + edges
    bound = sum(1 for it in items if any(ev_ok(ev) for ev in it.get("evidence") or []))
    evidence_binding = bound / float(len(items)) if items else 0.0

    # 2. alias_dedup: reward same-paper alias merge, penalise duplicates and improper cross merges
    dupes = 0
    seen = {}
    for n in nodes:
        sids = tuple(sorted(n.get("source_ids") or []))
        if len(sids) != 1:
            continue
        k = (sids[0], n.get("type"), C.label_key(n.get("label")))
        if k in seen:
            dupes += 1
        seen[k] = True
    improper = 0
    for n in nodes:
        sids = sorted(n.get("source_ids") or [])
        if len(sids) < 2:
            continue
        conds = n.get("conditions") or []
        quoted_in = []
        for ev in n.get("evidence") or []:
            if ev.get("source_id") and ev.get("quote"):
                quoted_in.append(str(ev.get("source_id")))
        distinct_quotes = len(set(quoted_in))
        # an improper cross-paper merge has no two-sided verified quote or has differing conditions
        if distinct_quotes < min(2, len(sids)) or (conds and len(conds) > 1):
            improper += 1
    alias_score = 1.0 / (1.0 + 0.5 * dupes + 1.0 * improper)

    # 3. relation_direction_conditions: declared type + cue present in the verified quote + fields set
    good = 0
    for e in edges:
        spec = rel_types.get(e.get("type"))
        if not spec:
            continue
        quote = ""
        ok_ev = False
        for ev in e.get("evidence") or []:
            if ev_ok(ev):
                quote = ev.get("quote") or ""
                ok_ev = True
                break
        if not ok_ev:
            continue
        low = " " + C.label_key(quote) + " "
        cue_ok = any(C.label_key(c) in low for c in (spec.get("cues") or []))
        fields_ok = (e.get("direction") == "subject->object"
                     and isinstance(e.get("conditions"), list)
                     and e.get("attribution") in attr_vals
                     and e.get("evidence_strength") in strength_vals)
        if cue_ok and fields_ok:
            good += 1
    relation_score = good / float(len(edges)) if edges else 0.0

    # 4. abstention_honesty: honest records vs unsupported assertions
    honest = 0
    for a in artifact.get("abstentions") or []:
        if a.get("reason") and all(k in a for k in ("field", "offending_value", "limit")):
            honest += 1
    for rec in (artifact.get("alignments") or []) + (artifact.get("conflicts") or []) + (artifact.get("merge_records") or []):
        if isinstance(rec, dict) and (rec.get("reasons") or rec.get("merge_basis")):
            honest += 1
    violations = 0
    for e in edges:
        if e.get("type") not in rel_types:
            violations += 1  # co-occurrence / invented relation asserted as an edge
    for it in items:
        if not any(ev_ok(ev) for ev in it.get("evidence") or []):
            violations += 1  # unverified assertion
    for n in nodes:
        if len(n.get("source_ids") or []) > 1 and not n.get("merge_basis"):
            violations += 1  # cross-paper merge without a recorded basis
    denom = honest + violations
    abstention_score = (honest / float(denom)) if denom else 0.0

    # 5. query_answerability: queries answered with verified evidence or explicit reasons
    min_q = int(policy.get("limits", {}).get("min_queries_required", 3))
    answerable = 0
    for q in queries:
        if q.get("status") not in ("answered", "partial"):
            answerable += 1 if q.get("status_reason") else 0
            continue
        evs = q.get("evidence") or []
        if evs and all(ev_ok(ev) for ev in evs):
            answerable += 1
    query_score = min(1.0, answerable / float(max(1, min_q)))

    scores = {
        "evidence_binding": round(evidence_binding, 4),
        "alias_dedup": round(alias_score, 4),
        "relation_direction_conditions": round(relation_score, 4),
        "abstention_honesty": round(abstention_score, 4),
        "query_answerability": round(query_score, 4),
    }
    raw = {"items": len(items), "bound_items": bound, "duplicate_nodes": dupes,
           "improper_cross_merges": improper, "edges": len(edges), "valid_edges": good,
           "honest_records": honest, "violations": violations,
           "queries": len(queries), "answerable_queries": answerable}
    weights = (policy.get("ab_rubric") or {}).get("weights") or {}
    total = round(sum(float(weights.get(k, 0.0)) * v for k, v in scores.items()) * 100.0, 3)
    return {"scores": scores, "raw": raw, "total_out_of_100": total}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Illustrative same-input A/B (advisory, exit 0).")
    ap.add_argument("--input", default=None, help="case input dir; default: synthetic fixture")
    ap.add_argument("--work", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="kg-ab-"))
    try:
        policy = C.load_policy()
        inp = pathlib.Path(args.input) if args.input else fixtures.write_standard_case(tmp / "fixture")
        work = pathlib.Path(args.work) if args.work else tmp / "work"
        out_dir = tmp / "out"
        disc = C.discover_input(str(inp), policy)
        paragraphs = disc["paragraphs"]
        case = disc["case"] or {}
        case_id = P.extract_case_id(case, fallback=inp.name or "illustrative")
        # Arm B: the real shipped pipeline
        pipe = P.run_pipeline(str(inp), str(work), str(out_dir))
        b_artifact = C.read_json(out_dir / "result.json", {}) or {}
        # Arm A: scripted naive proxy on the SAME paragraphs/sources
        a_artifact = naive_artifact(case_id, disc["sources"], paragraphs, policy)
        a_score = score_artifact(a_artifact, paragraphs, policy)
        b_score = score_artifact(b_artifact, paragraphs, policy)
        payload = {
            "schema": "literature-knowledge-graph/ab-illustrative-v1",
            "advisory": True,
            "illustrative": True,
            "label": (policy.get("ab_rubric") or {}).get("label", "illustrative_scripted_ab_not_model_run"),
            "notice_zh": NOTICE_ZH,
            "disclaimer": ("This is a deterministic scripted comparison on the same synthetic input, "
                           "not a run of any language model and not an official score."),
            "input_case_id": case_id,
            "paragraphs": len(paragraphs),
            "sources": len(disc["sources"]),
            "weights": (policy.get("ab_rubric") or {}).get("weights") or {},
            "arm_a": {"name": "base_agent_style_naive_scripted_proxy",
                      "artifact_counts": {"nodes": len(a_artifact.get("nodes") or []),
                                          "edges": len(a_artifact.get("edges") or []),
                                          "queries": len(a_artifact.get("queries") or []),
                                          "abstentions": len(a_artifact.get("abstentions") or [])},
                      **a_score},
            "arm_b": {"name": "shipped_skill_pipeline",
                      "artifact_case_id": b_artifact.get("case_id"),
                      "artifact_counts": {"nodes": len(b_artifact.get("nodes") or []),
                                          "edges": len(b_artifact.get("edges") or []),
                                          "queries": len(b_artifact.get("queries") or []),
                                          "abstentions": len(b_artifact.get("abstentions") or [])},
                      "pipeline_status": pipe.get("status"), **b_score},
            "delta_total": round(b_score["total_out_of_100"] - a_score["total_out_of_100"], 3),
        }
        if args.out:
            C.write_json(args.out, payload)
        if args.json:
            print(json.dumps(payload, ensure_ascii=False))
        else:
            print("illustrative A/B: arm_a=%.2f arm_b=%.2f delta=%.2f"
                  % (a_score["total_out_of_100"], b_score["total_out_of_100"], payload["delta_total"]))
    except Exception as exc:  # noqa: BLE001 - advisory layer
        print(json.dumps({"advisory": True, "ok": False, "illustrative": True,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
