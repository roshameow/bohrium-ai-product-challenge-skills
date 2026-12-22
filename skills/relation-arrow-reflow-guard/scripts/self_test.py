#!/usr/bin/env python3
"""self_test — deterministic behavioural self-test of the Skill package.

Covers:
  A. end-to-end EX01/EX02 on rendered synthetic figures vs shipped measured
     expected metrics (status, checks, pixel numbers, readback ratios);
  B. relation adapter + all 8 direction outcomes + honest abstention;
  C. deterministic layout (portrait/landscape, cycles, overlap relaxation);
  D. failure branches: missing figure, wrong orientation, missing readback,
     extra edge, overlap, missing node, wrong direction, missing contract field;
  E. determinism across two independent work dirs (byte-identical verification,
     changes.md, result.json);
  F. advisory contract: every entry point exits 0 even on missing inputs, and
     CLI works from a different cwd with `python -X utf8`.

Advisory: always exits 0; prints `self_test: PASS|FAIL`.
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
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
PKG_ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(PKG_ROOT / "tests"))
sys.path.insert(0, str(PKG_ROOT / "scripts"))

import fixtures  # noqa: E402
import layout_engine  # noqa: E402
import relation_guard as rg  # noqa: E402
import reflow_verify  # noqa: E402
import ab_harness  # noqa: E402

PY = sys.executable
POLICY = rg.load_policy()
LIMITS = POLICY["limits"]
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append({"name": name, "ok": bool(cond), "detail": str(detail)[:300]})
    return bool(cond)


def run_cli(args, cwd=None, utf8=False):
    argv = [PY] + (["-X", "utf8"] if utf8 else []) + ["-B"] + [str(a) for a in args]
    proc = subprocess.run(argv, capture_output=True, text=True, cwd=str(cwd) if cwd else None)
    return proc


def setup_input(tmp: pathlib.Path, name: str) -> pathlib.Path:
    inp = tmp / "input"
    inp.mkdir(parents=True, exist_ok=True)
    data = fixtures.EXAMPLES[name]
    (inp / "case.json").write_text(json.dumps(data["case"], ensure_ascii=False, indent=2), encoding="utf-8")
    (inp / "relations.json").write_text(json.dumps(data["relations"], ensure_ascii=False, indent=2), encoding="utf-8")
    (inp / "capability_scope.json").write_text(json.dumps(data["capability_scope"], ensure_ascii=False, indent=2), encoding="utf-8")
    (inp / "task.md").write_text(data["task_md"], encoding="utf-8")
    (inp / "figure-spec.json").write_text(json.dumps(data["figure_spec"], ensure_ascii=False, indent=2), encoding="utf-8")
    (inp / "observed.json").write_text(json.dumps(data["observed"], ensure_ascii=False, indent=2), encoding="utf-8")
    (inp / "readback.json").write_text(json.dumps(data["readback"], ensure_ascii=False, indent=2), encoding="utf-8")
    fixtures.render_figure(data["figure_spec"], inp / "original.png")
    return inp


def run_pipeline(name: str, tmp: pathlib.Path, cwd=None, utf8=False,
                 mutate_output=None):
    inp = setup_input(tmp, name)
    work = tmp / "work"
    out = tmp / "output"
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    data = fixtures.EXAMPLES[name]
    steps = []
    steps.append(run_cli([PKG_ROOT / "scripts" / "relation_guard.py", "inventory",
                          "--input-dir", inp, "--case", inp / "case.json",
                          "--out", work / "inventory.json"], cwd=cwd, utf8=utf8))
    steps.append(run_cli([PKG_ROOT / "scripts" / "relation_guard.py", "plan",
                          "--input-dir", inp, "--case", inp / "case.json",
                          "--inventory", work / "inventory.json",
                          "--observed", inp / "observed.json",
                          "--work", work, "--out", work / "plan.json",
                          "--prompt-out", work / "prompt.md"], cwd=cwd, utf8=utf8))
    plan = rg.read_json(work / "plan.json", {}) or {}
    spec = fixtures.output_spec(name, plan, data["readback"])
    if mutate_output:
        spec = mutate_output(spec, plan, work, out, inp)
    fixtures.render_figure(spec, out / "figure.png")
    steps.append(run_cli([PKG_ROOT / "scripts" / "reflow_verify.py",
                          "--case", inp / "case.json", "--original", inp / "original.png",
                          "--figure", out / "figure.png", "--plan", work / "plan.json",
                          "--readback", inp / "readback.json", "--changes", out / "changes.md",
                          "--output-dir", out, "--out", work / "verification.json"], cwd=cwd, utf8=utf8))
    steps.append(run_cli([PKG_ROOT / "scripts" / "relation_guard.py", "finalize",
                          "--case", inp / "case.json", "--work", work,
                          "--output-dir", out], cwd=cwd, utf8=utf8))
    steps.append(run_cli([PKG_ROOT / "scripts" / "result_check.py",
                          "--case", inp / "case.json", "--result", out / "result.json",
                          "--output-dir", out, "--work", work,
                          "--out", work / "readback.json"], cwd=cwd, utf8=utf8))
    return {"input": inp, "work": work, "output": out, "steps": steps,
            "plan": plan, "verification": rg.read_json(work / "verification.json", {}) or {},
            "result": rg.read_json(out / "result.json", {}) or {},
            "readback": rg.read_json(work / "readback.json", {}) or {}}


def expected_metrics_path(name):
    return fixtures.example_dir(name) / "expected" / "metrics.json"


def compare_expected(name, run):
    exp_path = expected_metrics_path(name)
    if not exp_path.exists():
        return check("e2e:%s:expected_exists" % name, False, "expected/metrics.json missing")
    exp = json.loads(exp_path.read_text(encoding="utf-8"))
    ver = run["verification"]
    got = summarize(ver)
    ok = check("e2e:%s:expected_match" % name, got == exp,
               "got=%s expected=%s" % (json.dumps(got, sort_keys=True),
                                       json.dumps(exp, sort_keys=True)))
    return ok


def summarize(ver: dict) -> dict:
    m = ver.get("metrics", {}) or {}
    fig = m.get("figure", {}) or {}
    diff = m.get("diff", {}) or {}
    rb = m.get("readback", {}) or {}
    return {
        "case_id": ver.get("case_id"),
        "status": ver.get("status"),
        "verdict": ver.get("verdict"),
        "checks_passed": len([c for c in ver.get("checks", []) if c.get("ok")]),
        "checks_total": len(ver.get("checks", [])),
        "findings": [[f["check_id"], f["severity"], f["field"],
                      f["offending_value"], f["limit"]] for f in ver.get("findings", [])],
        "target_orientation": ver.get("target_orientation"),
        "figure": {"width": fig.get("width"), "height": fig.get("height"),
                   "readable": fig.get("readable"),
                   "ink_coverage": fig.get("ink_coverage"),
                   "aspect_h_over_w": fig.get("aspect_h_over_w")},
        "diff": {"applicable": diff.get("applicable"),
                 "changed_pixels": diff.get("changed_pixels"),
                 "changed_frac": diff.get("changed_frac"),
                 "original_dimensions": diff.get("original_dimensions"),
                 "figure_dimensions": diff.get("figure_dimensions")},
        "readback": {"present": rb.get("readback_present"),
                     "node_coverage": rb.get("node_coverage"),
                     "label_coverage": rb.get("label_coverage"),
                     "edge_match_ratio": rb.get("edge_match_ratio"),
                     "extra_edge_count": rb.get("extra_edge_count"),
                     "overlap_count": rb.get("overlap_count")},
        "contract": m.get("contract"),
        "plan_metrics": m.get("plan_metrics"),
    }


# --------------------------------------------------------------------- A. e2e
def test_e2e():
    for name in ("EX01", "EX02"):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="reltest_%s_" % name))
        try:
            run = run_pipeline(name, tmp, cwd="/", utf8=True)
            all_zero = all(s.returncode == 0 for s in run["steps"])
            check("e2e:%s:rc0" % name, all_zero,
                  [s.returncode for s in run["steps"]])
            ver = run["verification"]
            if name == "EX01":
                check("e2e:EX01:status_partial_abstain", ver.get("status") == "partial",
                      ver.get("status"))
                check("e2e:EX01:abstention_present",
                      any(a["edge_id"] == "E5" for a in ver.get("abstentions", [])),
                      ver.get("abstentions"))
                check("e2e:EX01:no_guess_correction",
                      not any(c["edge_id"] == "E5" for c in ver.get("corrections", [])),
                      ver.get("corrections"))
            else:
                check("e2e:EX02:status_answered", ver.get("status") == "answered",
                      ver.get("status"))
                check("e2e:EX02:verdict_clean", ver.get("verdict") == "clean",
                      ver.get("verdict"))
                check("e2e:EX02:portrait_measured",
                      ver["metrics"]["figure"]["height"] > ver["metrics"]["figure"]["width"],
                      ver["metrics"]["figure"])
            check("e2e:%s:finalize_contract" % name,
                  not run["result"].get("contract_conformance", {}).get("missing"),
                  run["result"].get("contract_conformance"))
            check("e2e:%s:result_check_clean" % name,
                  run["readback"].get("verdict") == "clean",
                  run["readback"].get("verdict"))
            compare_expected(name, run)
            if name == "EX02":
                ab = ab_harness.compute(run["plan"], ver, POLICY)
                check("e2e:EX02:ab_illustrative", ab["illustrative"] is True, "")
                check("e2e:EX02:ab_b_gt_a", ab["arm_b_with_skill"]["score"] > ab["arm_a_without_skill"]["score"],
                      ab)
                ab_path = fixtures.example_dir("EX02") / "illustrative" / "ab.json"
                if ab_path.exists():
                    shipped = json.loads(ab_path.read_text(encoding="utf-8"))
                    check("e2e:EX02:ab_shipped_match", shipped == ab,
                          {"shipped": shipped.get("arm_b_with_skill", {}).get("score"),
                           "computed": ab["arm_b_with_skill"]["score"]})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------- B. relations
def test_relations():
    rel = rg.normalize_relations({
        "nodes": {"A": "起点", "B": {"label": "终点"}},
        "relations": [
            {"relation_id": "R1", "from": "A", "to": "B", "arrow": "forward", "label": "激活"},
            {"id": "R2", "source": "B", "target": "A", "direction": "both", "meaning": "反馈"},
            {"id": "R3", "source": "A", "target": "C", "direction": "none", "meaning": "关联"},
        ]})
    check("rel:normalized_counts", rel["nodes_count"] == 3 and rel["edges_count"] == 3, rel)
    by_id = {e["id"]: e for e in rel["edges"]}
    check("rel:synonyms_forward", by_id["R1"]["direction"] == "directed", by_id.get("R1"))
    check("rel:synonyms_both", by_id["R2"]["direction"] == "both", by_id.get("R2"))
    check("rel:synonyms_none", by_id["R3"]["direction"] == "none", by_id.get("R3"))
    check("rel:meaning_adapter", by_id["R1"]["meaning"] == "激活", by_id.get("R1"))
    check("rel:node_synthesised", any(n["id"] == "C" for n in rel["nodes"]), rel["nodes"])
    list_rel = rg.normalize_relations([{"source": "X", "target": "Y"}])
    check("rel:list_input", list_rel["edges_count"] == 1 and list_rel["nodes_count"] == 2, list_rel)
    empty = rg.normalize_relations({})
    check("rel:empty", empty["edges_count"] == 0 and empty["nodes_count"] == 0, empty)

    declared = {"id": "E1", "source": "A", "target": "B", "direction": "directed", "meaning": "m"}
    cases = [
        ("ok", {"drawn_from": "A", "drawn_to": "B", "arrowhead_at": "to"}, "ok"),
        ("reversed", {"drawn_from": "A", "drawn_to": "B", "arrowhead_at": "from"}, "reversed"),
        ("reversed_swapped", {"drawn_from": "B", "drawn_to": "A", "arrowhead_at": "to"}, "reversed"),
        ("arrowhead_mismatch_both", {"drawn_from": "A", "drawn_to": "B", "arrowhead_at": "both"}, "arrowhead_mismatch"),
        ("arrowhead_mismatch_none", {"drawn_from": "A", "drawn_to": "B", "arrowhead_at": "none"}, "arrowhead_mismatch"),
        ("endpoint_wrong", {"drawn_from": "A", "drawn_to": "C", "arrowhead_at": "to"}, "endpoint_wrong"),
        ("unknown", {"drawn_from": "A", "drawn_to": "B", "arrowhead_at": "unknown"}, "direction_unknown"),
        ("missing_present_false", {"present": False}, "missing_edge"),
        ("observation_missing", None, "observation_missing"),
    ]
    for label, obs, expected in cases:
        got = rg.classify_edge(declared, obs)["outcome"]
        check("classify:%s" % label, got == expected, got)
    declared_both = dict(declared, direction="both")
    check("classify:both_ok", rg.classify_edge(declared_both,
          {"drawn_from": "A", "drawn_to": "B", "arrowhead_at": "both"})["outcome"] == "ok", "")
    check("classify:both_mismatch", rg.classify_edge(declared_both,
          {"drawn_from": "A", "drawn_to": "B", "arrowhead_at": "to"})["outcome"] == "arrowhead_mismatch", "")
    declared_none = dict(declared, direction="none")
    check("classify:none_ok", rg.classify_edge(declared_none,
          {"drawn_from": "A", "drawn_to": "B", "arrowhead_at": "none"})["outcome"] == "ok", "")
    check("classify:none_mismatch", rg.classify_edge(declared_none,
          {"drawn_from": "A", "drawn_to": "B", "arrowhead_at": "to"})["outcome"] == "arrowhead_mismatch", "")

    rows, extras = rg.build_observations(
        {"nodes": [{"id": "A", "label": "a"}, {"id": "B", "label": "b"}],
         "edges": [declared]},
        {"observations": [{"drawn_from": "A", "drawn_to": "B", "arrowhead_at": "to",
                           "basis": "pair match no id"}]})
    check("obs:pair_match", rows[0]["outcome"] == "ok" and not extras, rows)
    amb_rows, _ = rg.build_observations(
        {"nodes": [], "edges": [dict(declared, id="E1"), dict(declared, id="E2")]},
        {"observations": [{"drawn_from": "A", "drawn_to": "B", "arrowhead_at": "to"}]})
    check("obs:ambiguous_pair_abstain",
          any(r["outcome"] == "direction_unknown" and r["abstain"] for r in amb_rows), amb_rows)
    xrows, xextras = rg.build_observations(
        {"nodes": [], "edges": [declared]},
        {"observations": [{"edge_id": "E1", "drawn_from": "A", "drawn_to": "B", "arrowhead_at": "to"},
                          {"edge_id": "X9", "drawn_from": "A", "drawn_to": "C", "arrowhead_at": "to"}]})
    check("obs:extra_edge", len(xextras) == 1 and xextras[0]["edge_id"] == "X9", xextras)
    corr, abst = rg.build_corrections(
        [dict(declared, outcome="direction_unknown", abstain=True, basis="模糊", required_arrowhead="to")],
        [])
    check("abstain:no_correction", corr == [] and len(abst) == 1 and abst[0]["abstain"] is True, abst)
    corr2, _ = rg.build_corrections(
        [dict(declared, outcome="reversed", abstain=False, basis="b", required_arrowhead="to")], [])
    check("correction:reversed_valid",
          len(corr2) == 1 and corr2[0]["from"] == "A" and corr2[0]["to"] == "B"
          and corr2[0]["arrowhead_at"] == "to", corr2)


# --------------------------------------------------------------------- C. layout
def test_layout():
    nodes = [{"id": "N%d" % i, "label": "节点%d" % i} for i in range(1, 8)]
    edges = [{"id": "E1", "source": "N1", "target": "N2", "direction": "directed"},
             {"id": "E2", "source": "N2", "target": "N3", "direction": "directed"},
             {"id": "E3", "source": "N1", "target": "N4", "direction": "directed"},
             {"id": "E4", "source": "N4", "target": "N5", "direction": "directed"},
             {"id": "E5", "source": "N2", "target": "N5", "direction": "directed"},
             {"id": "E6", "source": "N5", "target": "N6", "direction": "directed"},
             {"id": "E7", "source": "N6", "target": "N7", "direction": "directed"}]
    port = layout_engine.compute_layout(nodes, edges, "portrait", LIMITS)
    land = layout_engine.compute_layout(nodes, edges, "landscape", LIMITS)
    check("layout:portrait_axis", port["axis"] == "top_to_bottom" and port["orientation"] == "portrait", port["axis"])
    check("layout:landscape_axis", land["axis"] == "left_to_right" and land["orientation"] == "landscape", land["axis"])
    layer = {nid: i for i, members in enumerate(port["layers"]) for nid in members}
    check("layout:longest_path_layer",
          layer["N1"] == 0 and layer["N2"] == 1 and layer["N3"] == 2
          and layer["N4"] == 1 and layer["N5"] == 2 and layer["N6"] == 3 and layer["N7"] == 4,
          layer)
    check("layout:no_overlap", port["overlap_count"] == 0 and land["overlap_count"] == 0,
          (port["overlap_count"], land["overlap_count"]))
    check("layout:deterministic",
          json.dumps(layout_engine.compute_layout(nodes, edges, "portrait", LIMITS), sort_keys=True)
          == json.dumps(port, sort_keys=True), "different outputs")
    within = all(0.0 <= r[0] < r[2] <= 1.0 and 0.0 <= r[1] < r[3] <= 1.0
                 for n in port["nodes"] for r in [n["rect"]])
    check("layout:rects_in_unit", within, "")
    cyc_nodes = [{"id": "A", "label": "a"}, {"id": "B", "label": "b"}, {"id": "C", "label": "c"}]
    cyc_edges = [{"id": "1", "source": "A", "target": "B", "direction": "directed"},
                 {"id": "2", "source": "B", "target": "A", "direction": "directed"},
                 {"id": "3", "source": "B", "target": "C", "direction": "directed"}]
    cyc = layout_engine.compute_layout(cyc_nodes, cyc_edges, "landscape", LIMITS)
    check("layout:cycle_flagged", cyc["cycle_detected"] is True, cyc)
    crowd_nodes = [{"id": "X%02d" % i, "label": "很长的中文标签%d" % i} for i in range(10)]
    crowd = layout_engine.compute_layout(crowd_nodes, [], "portrait", LIMITS)
    check("layout:crowd_relaxed", crowd["overlap_count"] == 0
          and (crowd["passes_used"] > 0 or crowd["clamped_to_cell"]),
          {"overlaps": crowd["overlap_count"], "passes": crowd["passes_used"],
           "clamped": crowd["clamped_to_cell"]})
    w_cjk = layout_engine.label_text_width("中文", LIMITS)
    w_ascii = layout_engine.label_text_width("ab", LIMITS)
    check("layout:cjk_wider", w_cjk > w_ascii, (w_cjk, w_ascii))
    empty = layout_engine.compute_layout([], [], "portrait", LIMITS)
    check("layout:empty", empty["nodes"] == [] and empty["overlap_count"] == 0, empty)


# --------------------------------------------------------------------- D2. render
def _ink_width_along(figure, tip, back, policy):
    """Perpendicular ink width just behind `tip` (pixels). Reads the PNG only."""
    import pngkit
    w, h, pix = pngkit.read_png(figure)
    tol = int(policy["limits"]["channel_abs_tolerance"])
    head = int(policy["limits"].get("render_arrowhead_size", 14))
    dx, dy = back[0] - tip[0], back[1] - tip[1]
    n = (dx * dx + dy * dy) ** 0.5 or 1.0
    ux, uy = dx / n, dy / n
    px, py = -uy, ux
    at = int(max(4, round(head * 0.75)))
    cx, cy = tip[0] + ux * at, tip[1] + uy * at
    span = head + 4
    hits = 0
    for k in range(-span, span + 1):
        x, y = int(round(cx + px * k)), int(round(cy + py * k))
        if not (0 <= x < w and 0 <= y < h):
            continue
        i = 4 * (y * w + x)
        if (abs(pix[i] - 60) <= tol + 6 and abs(pix[i + 1] - 60) <= tol + 6
                and abs(pix[i + 2] - 70) <= tol + 6):
            hits += 1
    return hits


def test_render():
    import pngkit
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="relrender_"))
    try:
        # ---- EX01: landscape, E5 direction_unknown (abstain), X1 undeclared ----
        inp = setup_input(tmp, "EX01")
        work, out = tmp / "work", tmp / "output"
        work.mkdir(); out.mkdir()
        run_cli([PKG_ROOT / "scripts" / "relation_guard.py", "inventory",
                 "--input-dir", inp, "--case", inp / "case.json",
                 "--out", work / "inventory.json"])
        run_cli([PKG_ROOT / "scripts" / "relation_guard.py", "plan",
                 "--input-dir", inp, "--case", inp / "case.json",
                 "--observed", inp / "observed.json", "--work", work,
                 "--out", work / "plan.json", "--prompt-out", work / "prompt.md"])
        fig = out / "figure.png"
        proc = run_cli([PKG_ROOT / "scripts" / "relation_guard.py", "render",
                        "--plan", work / "plan.json", "--out", fig, "--work", work,
                        "--text", "ascii"])
        report = rg.read_json(work / "render_report.json", {}) or {}
        plan = rg.read_json(work / "plan.json", {}) or {}
        check("render:exit0", proc.returncode == 0, proc.stderr[-200:])
        check("render:png_written", fig.exists() and pngkit.is_raster(fig), str(fig))
        mw, mh, _pix = pngkit.read_png(fig) if fig.exists() else (0, 0, b"")
        check("render:landscape_orientation",
              mh > 0 and (mw / float(max(1, mh))) >= LIMITS["min_orientation_aspect"],
              (mw, mh))
        check("render:all_declared_nodes_drawn",
              report.get("counts", {}).get("nodes_drawn") == plan["relations"]["nodes_count"],
              report.get("counts"))
        check("render:all_declared_edges_present",
              report.get("counts", {}).get("edges_drawn") == plan["relations"]["edges_count"],
              report.get("counts"))
        abstained = [e["edge_id"] for e in report.get("abstained", [])]
        check("render:abstained_edge_kept_as_connector",
              "E5" in abstained and plan.get("abstentions")
              and plan["abstentions"][0]["edge_id"] == "E5", abstained)
        check("render:extra_edge_removed",
              [x["edge_id"] for x in report.get("removed_extra_edges", [])] == ["X1"],
              report.get("removed_extra_edges"))
        # isolated geometry: an undetermined relation must stay a plain connector
        iso_nodes = [{"id": "A", "label": "Alpha"}, {"id": "B", "label": "Beta"},
                     {"id": "C", "label": "Gamma"}, {"id": "D", "label": "Delta"}]
        iso_edges = [{"id": "K1", "source": "A", "target": "B", "direction": "directed"},
                     {"id": "K2", "source": "C", "target": "D", "direction": "directed"}]
        iso_plan = {
            "case_id": "ISO", "orientation": "landscape",
            "observations": [
                {"id": "K1", "source": "A", "target": "B", "direction": "directed",
                 "meaning": "", "outcome": "ok", "required_arrowhead": "to",
                 "observed_from": "A", "observed_to": "B", "observed_arrowhead_at": "to"},
                {"id": "K2", "source": "C", "target": "D", "direction": "directed",
                 "meaning": "", "outcome": "direction_unknown", "required_arrowhead": "to",
                 "observed_from": "C", "observed_to": "D",
                 "observed_arrowhead_at": "unknown"}],
            "extra_observed_edges": [], "corrections": [],
            "abstentions": [{"edge_id": "K2", "outcome": "direction_unknown", "abstain": True}],
            "layout": layout_engine.compute_layout(iso_nodes, iso_edges, "landscape", LIMITS)}
        iso_png = out / "iso.png"
        iso_rep = rg.render_figure(iso_plan, iso_png, POLICY, text_mode="ascii")
        widths = {}
        for e in iso_rep["edges"]:
            poly = e["geometry"]["polyline"]
            widths[e["edge_id"]] = (_ink_width_along(iso_png, poly[0], poly[1], POLICY),
                                    _ink_width_along(iso_png, poly[-1], poly[-2], POLICY))
        check("render:abstained_has_no_invented_arrowhead",
              max(widths["K2"]) < 6, widths)
        check("render:determined_edge_has_arrowhead",
              widths["K1"][1] >= 6 and widths["K1"][0] < 6, widths)
        # a directed edge that IS determined must carry a real arrowhead
        ok_head = None
        for e in report.get("edges", []):
            if e.get("edge_id") == "E1" and e.get("drawn"):
                poly = e["geometry"]["polyline"]
                ok_head = _ink_width_along(fig, poly[-1], poly[-2], POLICY)
        check("render:directed_edge_has_arrowhead", ok_head is not None and ok_head >= 6,
              ok_head)
        # ASCII label ink is really rasterised (EX01 N1 label is "TFEE")
        if mw:
            rect = [n for n in report.get("nodes", []) if n["id"] == "N1"][0]["rect_px"]
            buf = pngkit.read_png(fig)[2]
            dark = 0
            for y in range(rect[1] + 2, rect[3] - 2):
                for x in range(rect[0] + 2, rect[2] - 2):
                    i = 4 * (y * mw + x)
                    if (buf[i] + buf[i + 1] + buf[i + 2]) / 3.0 < 130.0:
                        dark += 1
            check("render:ascii_label_ink", dark >= 12, dark)
        # determinism of the pure-stdlib path
        fig2 = out / "figure2.png"
        run_cli([PKG_ROOT / "scripts" / "relation_guard.py", "render",
                 "--plan", work / "plan.json", "--out", fig2, "--work", work,
                 "--text", "ascii"])
        check("render:deterministic_bytes",
              fig.exists() and fig2.exists() and fig.read_bytes() == fig2.read_bytes(),
              "byte difference")

        # ---- EX02: portrait reflow ----
        tmp2 = pathlib.Path(tempfile.mkdtemp(prefix="relrender2_"))
        try:
            inp2 = setup_input(tmp2, "EX02")
            work2, out2 = tmp2 / "work", tmp2 / "output"
            work2.mkdir(); out2.mkdir()
            run_cli([PKG_ROOT / "scripts" / "relation_guard.py", "inventory",
                     "--input-dir", inp2, "--case", inp2 / "case.json",
                     "--out", work2 / "inventory.json"])
            run_cli([PKG_ROOT / "scripts" / "relation_guard.py", "plan",
                     "--input-dir", inp2, "--case", inp2 / "case.json",
                     "--observed", inp2 / "observed.json", "--work", work2,
                     "--out", work2 / "plan.json", "--prompt-out", work2 / "prompt.md"])
            figp = out2 / "figure.png"
            run_cli([PKG_ROOT / "scripts" / "relation_guard.py", "render",
                     "--plan", work2 / "plan.json", "--out", figp, "--work", work2])
            pw, ph, _p = pngkit.read_png(figp) if figp.exists() else (0, 0, b"")
            check("render:portrait_orientation",
                  ph > 0 and (ph / float(max(1, pw))) >= LIMITS["min_orientation_aspect"],
                  (pw, ph))
            rep2 = rg.read_json(work2 / "render_report.json", {}) or {}
            check("render:portrait_no_abstention", rep2.get("abstained") == [],
                  rep2.get("abstained"))
        finally:
            shutil.rmtree(tmp2, ignore_errors=True)

        # ---- advisory: render on a missing plan still exits 0 ----
        proc = run_cli([PKG_ROOT / "scripts" / "relation_guard.py", "render",
                        "--plan", tmp / "nope.json", "--out", tmp / "nope.png",
                        "--work", tmp])
        check("render:advisory_exit0_missing_plan", proc.returncode == 0, proc.returncode)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------- D. failure branches
def test_failures():
    name = "EX02"
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="relfail_"))
    try:
        inp = setup_input(tmp, name)
        work = tmp / "work"
        out = tmp / "output"
        work.mkdir(); out.mkdir()
        run_cli([PKG_ROOT / "scripts" / "relation_guard.py", "inventory",
                 "--input-dir", inp, "--case", inp / "case.json", "--out", work / "inventory.json"])
        run_cli([PKG_ROOT / "scripts" / "relation_guard.py", "plan",
                 "--input-dir", inp, "--case", inp / "case.json", "--observed", inp / "observed.json",
                 "--work", work, "--out", work / "plan.json", "--prompt-out", work / "prompt.md"])
        plan = rg.read_json(work / "plan.json", {}) or {}
        data = fixtures.EXAMPLES[name]
        base_spec = fixtures.output_spec(name, plan, data["readback"])

        def verify_variant(tag, spec, readback, contract_extra=False):
            vtmp = tmp / tag
            vinp = vtmp / "input"; vwork = vtmp / "work"; vout = vtmp / "output"
            shutil.copytree(inp, vinp)
            vwork.mkdir(parents=True); vout.mkdir()
            fixtures.render_figure(spec, vout / "figure.png")
            rb_path = vinp / "readback.json"
            rb_path.write_text(json.dumps(readback, ensure_ascii=False, indent=2), encoding="utf-8")
            case_path = vinp / "case.json"
            if contract_extra:
                case = rg.read_json(case_path, {})
                case["output_contract"]["extra_report"] = {"type": "path", "required": True,
                                                           "value": "extra_report.md"}
                case_path.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8")
            vwork.mkdir(exist_ok=True)
            rg.dump_json(vwork / "plan.json", plan)
            run_cli([PKG_ROOT / "scripts" / "reflow_verify.py",
                     "--case", case_path, "--original", vinp / "original.png",
                     "--figure", vout / "figure.png", "--plan", vwork / "plan.json",
                     "--readback", rb_path, "--changes", vout / "changes.md",
                     "--output-dir", vout, "--out", vwork / "verification.json"])
            ver = rg.read_json(vwork / "verification.json", {}) or {}
            run_cli([PKG_ROOT / "scripts" / "relation_guard.py", "finalize",
                     "--case", case_path, "--work", vwork, "--output-dir", vout])
            res = rg.read_json(vout / "result.json", {}) or {}
            return ver, res

        # missing figure
        t1 = tmp / "missing_fig"; t1.mkdir()
        (t1 / "output").mkdir(); (t1 / "work").mkdir()
        shutil.copytree(inp, t1 / "input")
        rg.dump_json(t1 / "work" / "plan.json", plan)
        run_cli([PKG_ROOT / "scripts" / "reflow_verify.py",
                 "--case", t1 / "input" / "case.json", "--original", t1 / "input" / "original.png",
                 "--figure", t1 / "output" / "figure.png", "--plan", t1 / "work" / "plan.json",
                 "--readback", t1 / "input" / "readback.json", "--changes", t1 / "output" / "changes.md",
                 "--output-dir", t1 / "output", "--out", t1 / "work" / "verification.json"])
        v1 = rg.read_json(t1 / "work" / "verification.json", {}) or {}
        check("fail:missing_figure_partial", v1.get("status") == "partial", v1.get("status"))
        check("fail:missing_figure_V10",
              any(f["check_id"] == "V10" and f["severity"] == "S1" for f in v1.get("findings", [])),
              v1.get("findings"))
        check("fail:missing_figure_changes_written",
              (t1 / "output" / "changes.md").exists(), "changes.md not written")

        # missing readback
        rb_missing = tmp / "rb_missing"; rb_missing.mkdir()
        v2, r2 = verify_variant("no_readback", base_spec, {})
        check("fail:no_readback_V13_V14",
              any(f["check_id"] == "V13" for f in v2.get("findings", []))
              and any(f["check_id"] == "V14" for f in v2.get("findings", [])),
              v2.get("findings"))
        check("fail:no_readback_partial", v2.get("status") == "partial", v2.get("status"))
        check("fail:no_readback_uncertainty",
              any(u["id"] == "U-readback" for u in v2.get("uncertainties", [])), v2.get("uncertainties"))

        # wrong orientation (degrade EX02 portrait to landscape 360x240)
        land_spec = {"width": 360, "height": 240, "line_thickness": 3,
                     "nodes": [{"id": n["id"], "label": n["label"],
                                "rect": [0.05 + 0.02 * i, 0.1 + 0.08 * i, 0.2 + 0.02 * i, 0.18 + 0.08 * i]}
                               for i, n in enumerate(plan["relations"]["nodes"])],
                     "edges": base_spec["edges"]}
        v3, _ = verify_variant("wrong_orient", land_spec, data["readback"])
        check("fail:wrong_orientation_V12",
              any(f["check_id"] == "V12" for f in v3.get("findings", [])), v3.get("findings"))
        check("fail:wrong_orientation_partial", v3.get("status") == "partial", v3.get("status"))

        # readback with wrong direction on E2
        rb_wrong = copy.deepcopy(data["readback"])
        for e in rb_wrong["edges"]:
            if e["edge_id"] == "E2":
                e["arrowhead_at"] = "from"
        v4, _ = verify_variant("wrong_dir", base_spec, rb_wrong)
        check("fail:wrong_direction_V14",
              any(f["check_id"] == "V14" for f in v4.get("findings", [])), v4.get("findings"))
        check("fail:wrong_direction_partial", v4.get("status") == "partial", v4.get("status"))

        # extra edge in readback
        rb_extra = copy.deepcopy(data["readback"])
        rb_extra["edges"].append({"edge_id": "X9", "drawn_from": "N1", "drawn_to": "N5",
                                  "arrowhead_at": "to", "basis": "捏造连线"})
        v5, _ = verify_variant("extra_edge", base_spec, rb_extra)
        check("fail:extra_edge_V15",
              any(f["check_id"] == "V15" for f in v5.get("findings", [])), v5.get("findings"))

        # overlap + missing node + clipped label
        rb_overlap = copy.deepcopy(data["readback"])
        rb_overlap["overlap_pairs"] = [["N1", "N2"]]
        rb_overlap["label_clipped"] = ["N2"]
        rb_overlap["nodes_present"] = ["N1", "N3", "N4", "N5", "N6"]
        rb_overlap["labels_present"] = ["配体", "激酶A", "激酶B", "转录因子", "靶基因"]
        v6, _ = verify_variant("overlap_missing", base_spec, rb_overlap)
        check("fail:overlap_V16", any(f["check_id"] == "V16" for f in v6.get("findings", [])),
              v6.get("findings"))
        check("fail:missing_node_V13", any(f["check_id"] == "V13" for f in v6.get("findings", [])),
              v6.get("findings"))
        check("fail:overlap_partial", v6.get("status") == "partial", v6.get("status"))

        # contract has an extra required field we cannot fabricate
        v7, r7 = verify_variant("contract_extra", base_spec, data["readback"], contract_extra=True)
        check("fail:contract_missing_V17",
              any(f["check_id"] == "V17" for f in v7.get("findings", [])), v7.get("findings"))
        check("fail:contract_missing_partial",
              v7.get("status") == "partial"
              and "extra_report" in r7.get("contract_conformance", {}).get("missing", []),
              {"status": v7.get("status"), "missing": r7.get("contract_conformance")})

        # direction_unknown in output readback keeps honest partial
        rb_unknown = copy.deepcopy(data["readback"])
        for e in rb_unknown["edges"]:
            if e["edge_id"] == "E4":
                e["arrowhead_at"] = "unknown"
        v8, _ = verify_variant("unknown_out", base_spec, rb_unknown)
        check("fail:output_unknown_partial", v8.get("status") == "partial", v8.get("status"))
        check("fail:output_unknown_V14",
              any(f["check_id"] == "V14" for f in v8.get("findings", [])), v8.get("findings"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------- E. determinism
def test_determinism():
    runs = []
    for k in range(2):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="reldet%d_" % k))
        try:
            r = run_pipeline("EX01", tmp, cwd=str(tmp), utf8=False)
            runs.append({
                "verification": (r["work"] / "verification.json").read_bytes(),
                "changes": (r["output"] / "changes.md").read_bytes(),
                "result": (r["output"] / "result.json").read_bytes(),
                "prompt": (r["work"] / "prompt.md").read_bytes(),
            })
            setup_input  # no-op reference
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    for key in ("verification", "changes", "result", "prompt"):
        check("determinism:%s" % key, runs[0][key] == runs[1][key],
              "byte mismatch between two work dirs")


# --------------------------------------------------------------------- F. advisory
def test_advisory():
    bogus = tempfile.mkdtemp(prefix="relbogus_")
    try:
        cmds = [
            [PKG_ROOT / "scripts" / "relation_guard.py", "inventory", "--input-dir", bogus,
             "--case", pathlib.Path(bogus) / "nope.json", "--out", pathlib.Path(bogus) / "inv.json"],
            [PKG_ROOT / "scripts" / "relation_guard.py", "plan", "--input-dir", bogus,
             "--case", pathlib.Path(bogus) / "nope.json", "--observed", pathlib.Path(bogus) / "nope2.json",
             "--work", bogus, "--out", pathlib.Path(bogus) / "plan.json",
             "--prompt-out", pathlib.Path(bogus) / "prompt.md"],
            [PKG_ROOT / "scripts" / "reflow_verify.py", "--case", pathlib.Path(bogus) / "nope.json",
             "--original", pathlib.Path(bogus) / "no.png", "--figure", pathlib.Path(bogus) / "no2.png",
             "--plan", pathlib.Path(bogus) / "plan.json", "--readback", pathlib.Path(bogus) / "no3.json",
             "--changes", pathlib.Path(bogus) / "changes.md", "--out", pathlib.Path(bogus) / "ver.json"],
            [PKG_ROOT / "scripts" / "relation_guard.py", "finalize",
             "--case", pathlib.Path(bogus) / "nope.json", "--work", bogus,
             "--output-dir", bogus],
            [PKG_ROOT / "scripts" / "result_check.py", "--case", pathlib.Path(bogus) / "nope.json",
             "--result", pathlib.Path(bogus) / "result.json", "--output-dir", bogus],
            [PKG_ROOT / "scripts" / "ab_harness.py", "--plan", pathlib.Path(bogus) / "plan.json",
             "--verification", pathlib.Path(bogus) / "ver.json", "--json"],
        ]
        rcs = []
        for argv in cmds:
            proc = run_cli(argv, cwd="/", utf8=True)
            rcs.append(proc.returncode)
        check("advisory:all_exit0_missing_inputs", all(rc == 0 for rc in rcs), rcs)
        pre = run_cli([PKG_ROOT / "scripts" / "precheck.py", "--json"], cwd="/", utf8=True)
        check("advisory:precheck_rc0", pre.returncode == 0, pre.returncode)
        try:
            payload = json.loads(pre.stdout)
            check("advisory:precheck_pass", payload.get("verdict") == "PASS", payload.get("problems"))
            check("advisory:precheck_fast", payload.get("elapsed_ms", 9999) < payload.get("budget_ms", 1000),
                  payload.get("elapsed_ms"))
        except Exception as exc:  # noqa: BLE001
            check("advisory:precheck_json", False, str(exc))
    finally:
        shutil.rmtree(bogus, ignore_errors=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Behavioural self-test (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    t0 = time.time()
    try:
        test_e2e()
        test_relations()
        test_layout()
        test_render()
        test_failures()
        test_determinism()
        test_advisory()
    except Exception as exc:  # noqa: BLE001
        RESULTS.append({"name": "harness_exception", "ok": False,
                        "detail": "%s: %s" % (type(exc).__name__, exc)})
    passed = len([r for r in RESULTS if r["ok"]])
    total = len(RESULTS)
    failures = [r for r in RESULTS if not r["ok"]]
    payload = {
        "schema": "relation-arrow-self-test/v1",
        "self_test": "PASS" if not failures else "FAIL",
        "passed": passed, "total": total,
        "failures": failures,
        "elapsed_ms": round((time.time() - t0) * 1000, 1),
        "note_zh": "行为自检是诊断，恒 exit 0；FAIL 表示需要修包，不会拒绝任何输入。",
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("self_test: %s (%d/%d, %.0f ms)" % (payload["self_test"], passed, total,
                                                 payload["elapsed_ms"]))
        for f in failures[:20]:
            print("  FAIL %s: %s" % (f["name"], f["detail"]))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"advisory": True, "self_test": "FAIL", "exit_code": 0,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        raise SystemExit(0)
