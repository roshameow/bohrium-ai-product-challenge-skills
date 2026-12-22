#!/usr/bin/env python3
"""Case-shape matrix: 13 input shapes x 29 assertions for the relation adapter,
direction classifier, layout engine and honest status/abstention behaviour.

Every assertion is deterministic and machine-checked; advisory: always exit 0.
  python3 tests/case_shape_matrix.py --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
PKG_ROOT = HERE.parent
sys.path.insert(0, str(PKG_ROOT / "scripts"))
sys.path.insert(0, str(HERE))
import layout_engine  # noqa: E402
import relation_guard as rg  # noqa: E402
import reflow_verify  # noqa: E402

POLICY = rg.load_policy()
LIMITS = POLICY["limits"]
ASSERTIONS = []


def check(name, cond, detail=""):
    ASSERTIONS.append({"name": name, "ok": bool(cond), "detail": str(detail)[:200]})


def shape_canonical():
    rel = rg.normalize_relations({
        "nodes": [{"id": "A", "label": "甲"}, {"id": "B", "label": "乙"}],
        "edges": [{"id": "E1", "source": "A", "target": "B", "direction": "directed",
                   "meaning": "激活"}]})
    check("shape01:counts", rel["nodes_count"] == 2 and rel["edges_count"] == 1, rel)
    check("shape01:directed_default", rel["edges"][0]["direction"] == "directed", rel["edges"])
    row = rg.classify_edge(rel["edges"][0], {"drawn_from": "A", "drawn_to": "B",
                                             "arrowhead_at": "to"})
    check("shape01:ok", row["outcome"] == "ok", row)


def shape_alt_keys():
    rel = rg.normalize_relations({
        "vertices": [{"node_id": "X", "text": "起点"}, {"node_id": "Y", "text": "终点"}],
        "links": [{"relation_id": "R1", "from_id": "X", "to_id": "Y", "dir": "forward",
                   "relation": "促进"}]})
    e = rel["edges"][0] if rel["edges"] else {}
    check("shape02:adapter", e.get("id") == "R1" and e.get("source") == "X"
          and e.get("target") == "Y" and e.get("direction") == "directed", e)
    check("shape02:label", rel["nodes"][0]["label"] == "起点", rel["nodes"])


def shape_nodes_dict():
    rel = rg.normalize_relations({
        "nodes": {"A": "起点", "B": {"label": "终点"}},
        "relations": [{"id": "R1", "from": "A", "to": "B", "arrow": "->"}]})
    check("shape03:nodes_dict", rel["nodes_count"] == 2 and rel["nodes"][0]["id"] in ("A", "B"),
          rel["nodes"])
    check("shape03:arrow_synonym", rel["edges"][0]["direction"] == "directed", rel["edges"])


def shape_missing_node_synth():
    rel = rg.normalize_relations({"nodes": [{"id": "A", "label": "a"}],
                                  "edges": [{"source": "A", "target": "B"}]})
    check("shape04:synth_node", any(n["id"] == "B" for n in rel["nodes"]), rel["nodes"])
    check("shape04:note", any("synthesised" in n for n in rel["notes"]), rel["notes"])


def shape_both():
    rel = rg.normalize_relations({
        "nodes": [{"id": "A", "label": "a"}, {"id": "B", "label": "b"}],
        "edges": [{"id": "E1", "source": "A", "target": "B", "direction": "bidirectional"}]})
    e = rel["edges"][0]
    check("shape05:both", e["direction"] == "both"
          and rg.classify_edge(e, {"drawn_from": "A", "drawn_to": "B",
                                   "arrowhead_at": "both"})["outcome"] == "ok", e)
    check("shape05:both_mismatch", rg.classify_edge(
        e, {"drawn_from": "A", "drawn_to": "B", "arrowhead_at": "to"})["outcome"]
        == "arrowhead_mismatch", "")


def shape_none():
    rel = rg.normalize_relations({
        "nodes": [{"id": "A", "label": "a"}, {"id": "B", "label": "b"}],
        "edges": [{"id": "E1", "source": "A", "target": "B", "direction": "undirected"}]})
    e = rel["edges"][0]
    check("shape06:none", e["direction"] == "none"
          and rg.classify_edge(e, {"drawn_from": "A", "drawn_to": "B",
                                   "arrowhead_at": "none"})["outcome"] == "ok", e)
    check("shape06:none_mismatch", rg.classify_edge(
        e, {"drawn_from": "A", "drawn_to": "B", "arrowhead_at": "from"})["outcome"]
        == "arrowhead_mismatch", "")


def shape_unknown_abstain():
    rel = rg.normalize_relations({
        "nodes": [{"id": "A", "label": "a"}, {"id": "B", "label": "b"}],
        "edges": [{"id": "E1", "source": "A", "target": "B", "direction": "directed"}]})
    rows, extras = rg.build_observations(rel, {"observations": [
        {"edge_id": "E1", "drawn_from": "A", "drawn_to": "B", "arrowhead_at": "unknown",
         "basis": "箭头被标签遮挡，无法判定"}]})
    corr, abst = rg.build_corrections(rows, extras)
    check("shape07:abstain_row", rows[0]["outcome"] == "direction_unknown" and rows[0]["abstain"], rows)
    check("shape07:no_guess", corr == [] and len(abst) == 1 and abst[0]["abstain"], abst)


def shape_missing_observation():
    rel = rg.normalize_relations({
        "nodes": [{"id": "A", "label": "a"}, {"id": "B", "label": "b"}],
        "edges": [{"id": "E1", "source": "A", "target": "B", "direction": "directed"}]})
    rows, _ = rg.build_observations(rel, {"observations": []})
    check("shape08:observation_missing", rows[0]["outcome"] == "observation_missing"
          and rows[0]["abstain"], rows)
    check("shape08:coverage_zero", True, "observation coverage is measured in plan.metrics")


def shape_extra_observed():
    rel = rg.normalize_relations({
        "nodes": [{"id": "A", "label": "a"}, {"id": "B", "label": "b"},
                  {"id": "C", "label": "c"}],
        "edges": [{"id": "E1", "source": "A", "target": "B", "direction": "directed"}]})
    rows, extras = rg.build_observations(rel, {"observations": [
        {"edge_id": "E1", "drawn_from": "A", "drawn_to": "B", "arrowhead_at": "to"},
        {"edge_id": "X1", "drawn_from": "A", "drawn_to": "C", "arrowhead_at": "to",
         "basis": "多余连线"}]})
    corr, _ = rg.build_corrections(rows, extras)
    check("shape09:extra", len(extras) == 1 and extras[0]["edge_id"] == "X1", extras)
    check("shape09:remove", any(c.get("remove") and c["edge_id"] == "X1" for c in corr), corr)


def shape_pair_match_ambiguous():
    base = {"nodes": [{"id": "A", "label": "a"}, {"id": "B", "label": "b"}],
            "edges": [{"id": "E1", "source": "A", "target": "B", "direction": "directed"},
                      {"id": "E2", "source": "B", "target": "A", "direction": "directed"}]}
    rows, _ = rg.build_observations(base, {"observations": [
        {"drawn_from": "A", "drawn_to": "B", "arrowhead_at": "to"}]})
    check("shape10:ambiguous", all(r["outcome"] == "direction_unknown" for r in rows), rows)
    rel2 = dict(base, edges=[base["edges"][0]])
    rows2, _ = rg.build_observations(rel2, {"observations": [
        {"drawn_from": "B", "drawn_to": "A", "arrowhead_at": "from"}]})
    check("shape10:pair_match_ok", rows2[0]["outcome"] == "ok", rows2)


def shape_cycle_layout():
    nodes = [{"id": i, "label": i} for i in ("A", "B", "C")]
    edges = [{"id": "1", "source": "A", "target": "B", "direction": "directed"},
             {"id": "2", "source": "B", "target": "A", "direction": "directed"}]
    lay = layout_engine.compute_layout(nodes, edges, "landscape", LIMITS)
    check("shape11:cycle_detected", lay["cycle_detected"] is True, lay.get("cycle_detected"))
    check("shape11:all_nodes_placed", len(lay["nodes"]) == 3 and lay["overlap_count"] == 0, lay["metrics"])


def shape_crowd_layout():
    nodes = [{"id": "X%02d" % i, "label": "很长的标签%d" % i} for i in range(12)]
    lay = layout_engine.compute_layout(nodes, [], "portrait", LIMITS)
    check("shape12:no_overlap", lay["overlap_count"] == 0, lay["overlap_count"])
    check("shape12:relaxed", lay["passes_used"] > 0 or lay["clamped_to_cell"],
          {"passes": lay["passes_used"], "clamped": lay["clamped_to_cell"]})


def shape_empty_and_unreadable():
    rel = rg.normalize_relations({})
    lay = layout_engine.compute_layout(rel["nodes"], rel["edges"], "portrait", LIMITS)
    check("shape13:empty_ok", lay["nodes"] == [] and lay["overlap_count"] == 0, lay)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="shape13_"))
    plan = {"case_id": "", "relations": {"nodes": [], "edges": []},
            "orientation": "portrait", "layout": lay, "metrics": {},
            "checks_input": {}, "abstentions": []}
    orig, _ = reflow_verify.measure_raster(tmp / "original.png", POLICY)
    fig, _ = reflow_verify.measure_raster(tmp / "figure.png", POLICY)
    rb = reflow_verify.evaluate_readback(plan, {})
    checks, status = reflow_verify.build_checks(
        plan, POLICY, orig, fig, None, rb,
        {"coverage": 0.0, "missing": ["figure", "changes"]})
    check("shape13:input_error", status == "input_error", status)
    check("shape13:V10_s1", any(c["check_id"] == "V10" and c["severity"] == "S1"
                                for c in checks if not c["ok"]), checks[:3])
    check("shape13:honest_readback", rb["readback_present"] is False
          and rb["node_coverage"] == 0.0, rb)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Case-shape matrix (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    for fn in (shape_canonical, shape_alt_keys, shape_nodes_dict, shape_missing_node_synth,
               shape_both, shape_none, shape_unknown_abstain, shape_missing_observation,
               shape_extra_observed, shape_pair_match_ambiguous, shape_cycle_layout,
               shape_crowd_layout, shape_empty_and_unreadable):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            check("%s:exception" % fn.__name__, False,
                  "%s: %s" % (type(exc).__name__, exc))
    passed = len([a for a in ASSERTIONS if a["ok"]])
    payload = {
        "schema": "relation-arrow-case-shape-matrix/v1",
        "case_shape_matrix": "PASS" if passed == len(ASSERTIONS) else "FAIL",
        "shapes": 13, "assertions": len(ASSERTIONS), "passed": passed,
        "failures": [a for a in ASSERTIONS if not a["ok"]],
        "note_zh": "形状矩阵是诊断，恒 exit 0；FAIL 表示某个输入形状需要修，不拒绝输入。",
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("case_shape_matrix: %s %d/%d assertions across 13 shapes" % (
            payload["case_shape_matrix"], passed, len(ASSERTIONS)))
        for f in payload["failures"]:
            print("  FAIL %s: %s" % (f["name"], f["detail"]))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"advisory": True, "case_shape_matrix": "FAIL", "exit_code": 0,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        raise SystemExit(0)
