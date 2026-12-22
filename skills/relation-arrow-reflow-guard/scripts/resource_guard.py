#!/usr/bin/env python3
"""resource_guard — run the real pipeline on ~3x the shipped example workload.

PASS/REVIEW here is a **resource diagnosis, never a refusal**: the engineer still
runs the guard by the SKILL.md rules. The guard measures wall time and child RSS
of the real pipeline on an input about three times the largest shipped example
(bigger canvas -> ~3x pixels, ~3x nodes, ~3x edges) and compares them to the
published limits in `resources/relation-policy.json -> resource_guard`.

  python3 /skills/weekly-skill/scripts/resource_guard.py --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import resource
import shutil
import subprocess
import tempfile
import time

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT / "scripts"))
sys.path.insert(0, str(PKG_ROOT / "tests"))

import fixtures  # noqa: E402
import relation_guard as rg  # noqa: E402

PY = sys.executable


def example_workload():
    spec = fixtures.EXAMPLES["EX02"]["figure_spec"]
    rel = fixtures.EXAMPLES["EX02"]["relations"]
    return int(spec["width"]) * int(spec["height"]), len(rel["nodes"]), len(rel["edges"])


def big_case(multiple):
    px, n_nodes, n_edges = example_workload()
    target_px = px * multiple
    w = 600
    h = int(round(target_px / float(w)))
    nodes = []
    for i in range(n_nodes * multiple):
        nid = "B%02d" % i
        nodes.append({"id": nid, "label": "节点标签%02d" % i})
    edges = []
    for k in range(n_edges * multiple):
        s = nodes[k % len(nodes)]["id"]
        t = nodes[(k + 2) % len(nodes)]["id"]
        if s == t:
            t = nodes[(k + 3) % len(nodes)]["id"]
        edges.append({"id": "BE%02d" % k, "source": s, "target": t,
                      "direction": "directed" if k % 5 else "both",
                      "meaning": "关系%02d" % k})
    relations = {"diagram_id": "BIG", "nodes": nodes, "edges": edges}
    case = {"case_id": "BIG-RG", "topic_id": "G02",
            "output_contract": {"figure": {"type": "path", "required": True, "value": "figure.png"},
                                "changes": {"type": "path", "required": True, "value": "changes.md"}}}
    scope = {"case_id": "BIG-RG", "target_layout": {"orientation": "portrait"}}
    fig_spec = {"width": w, "height": h, "line_thickness": 3,
                "nodes": [{"id": n["id"], "label": n["label"],
                           "rect": [0.04 + 0.13 * (i % 6), 0.06 + 0.13 * (i // 6),
                                    0.13 + 0.13 * (i % 6), 0.14 + 0.13 * (i // 6)]}
                          for i, n in enumerate(nodes)],
                "edges": [{"id": e["id"], "drawn_from": e["source"], "drawn_to": e["target"],
                           "arrowhead_at": "to" if e["direction"] == "directed" else "both"}
                          for e in edges]}
    observed = {"case_id": "BIG-RG", "basis": "resource guard synthetic observations",
                "observations": [{"edge_id": e["id"], "drawn_from": e["source"],
                                  "drawn_to": e["target"],
                                  "arrowhead_at": "to" if e["direction"] == "directed" else "both",
                                  "basis": "ok"} for e in edges]}
    readback = {"case_id": "BIG-RG", "basis": "resource guard synthetic readback",
                "nodes_present": [n["id"] for n in nodes],
                "labels_present": [n["label"] for n in nodes],
                "edges": [{"edge_id": e["id"], "drawn_from": e["source"],
                           "drawn_to": e["target"],
                           "arrowhead_at": "to" if e["direction"] == "directed" else "both",
                           "basis": "ok"} for e in edges],
                "overlap_pairs": [], "label_clipped": []}
    return {"pixels": w * h, "nodes": len(nodes), "edges": len(edges), "width": w, "height": h,
            "relations": relations, "case": case, "scope": scope, "figure_spec": fig_spec,
            "observed": observed, "readback": readback}


def run(argv):
    t0 = time.time()
    proc = subprocess.run([PY, "-B"] + [str(a) for a in argv],
                          capture_output=True, text=True, cwd="/")
    return {"rc": proc.returncode, "seconds": round(time.time() - t0, 3),
            "stderr": proc.stderr[-300:]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Resource guard (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--multiple", type=int, default=3)
    args = ap.parse_args(argv)
    policy = rg.load_policy()
    guard = policy["resource_guard"]
    t0 = time.time()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="relrg_"))
    steps = []
    try:
        big = big_case(args.multiple)
        inp = tmp / "input"; work = tmp / "work"; out = tmp / "output"
        inp.mkdir(); work.mkdir(); out.mkdir()
        (inp / "case.json").write_text(json.dumps(big["case"], ensure_ascii=False, indent=2), encoding="utf-8")
        (inp / "relations.json").write_text(json.dumps(big["relations"], ensure_ascii=False, indent=2), encoding="utf-8")
        (inp / "capability_scope.json").write_text(json.dumps(big["scope"], ensure_ascii=False, indent=2), encoding="utf-8")
        (inp / "task.md").write_text("竖版 portrait 重排（resource guard synthetic）\n", encoding="utf-8")
        (inp / "observed.json").write_text(json.dumps(big["observed"], ensure_ascii=False, indent=2), encoding="utf-8")
        (inp / "readback.json").write_text(json.dumps(big["readback"], ensure_ascii=False, indent=2), encoding="utf-8")
        (inp / "figure-spec.json").write_text(json.dumps(big["figure_spec"], ensure_ascii=False, indent=2), encoding="utf-8")
        t_render = time.time()
        fixtures.render_figure(big["figure_spec"], inp / "original.png")
        render_orig_seconds = round(time.time() - t_render, 3)
        steps.append({"label": "inventory", **run([PKG_ROOT / "scripts" / "relation_guard.py", "inventory",
                                                   "--input-dir", inp, "--case", inp / "case.json",
                                                   "--out", work / "inventory.json"])})
        steps.append({"label": "plan", **run([PKG_ROOT / "scripts" / "relation_guard.py", "plan",
                                              "--input-dir", inp, "--case", inp / "case.json",
                                              "--observed", inp / "observed.json", "--work", work,
                                              "--out", work / "plan.json",
                                              "--prompt-out", work / "prompt.md"])})
        plan = rg.read_json(work / "plan.json", {}) or {}
        out_spec = {"width": big["height"], "height": big["width"], "line_thickness": 3,
                    "nodes": [{"id": n["id"], "label": n["label"], "rect": n["rect"]}
                              for n in plan.get("layout", {}).get("nodes", [])],
                    "edges": [{"id": e["edge_id"], "drawn_from": e["drawn_from"],
                               "drawn_to": e["drawn_to"],
                               "arrowhead_at": e["arrowhead_at"]}
                              for e in big["readback"]["edges"]]}
        t_render2 = time.time()
        fixtures.render_figure(out_spec, out / "figure.png")
        render_out_seconds = round(time.time() - t_render2, 3)
        steps.append({"label": "verify", **run([PKG_ROOT / "scripts" / "reflow_verify.py",
                                                "--case", inp / "case.json",
                                                "--original", inp / "original.png",
                                                "--figure", out / "figure.png",
                                                "--plan", work / "plan.json",
                                                "--readback", inp / "readback.json",
                                                "--changes", out / "changes.md",
                                                "--output-dir", out,
                                                "--out", work / "verification.json"])})
        steps.append({"label": "finalize", **run([PKG_ROOT / "scripts" / "relation_guard.py", "finalize",
                                                  "--case", inp / "case.json", "--work", work,
                                                  "--output-dir", out])})
        steps.append({"label": "check", **run([PKG_ROOT / "scripts" / "result_check.py",
                                               "--case", inp / "case.json",
                                               "--result", out / "result.json",
                                               "--output-dir", out, "--work", work,
                                               "--out", work / "readback.json"])})
        ver = rg.read_json(work / "verification.json", {}) or {}
        total_seconds = round(time.time() - t0, 3)
        usage = resource.getrusage(resource.RUSAGE_CHILDREN)
        rss_mib = round((usage.ru_maxrss / 1048576.0) if sys.platform == "darwin"
                        else (usage.ru_maxrss / 1024.0), 2)
        ex_px, ex_nodes, ex_edges = example_workload()
        ratios = {
            "pixels": round(big["pixels"] / float(ex_px), 3),
            "nodes": round(big["nodes"] / float(ex_nodes), 3),
            "edges": round(big["edges"] / float(ex_edges), 3),
        }
        max_single = max([s["seconds"] for s in steps] + [render_orig_seconds, render_out_seconds])
        problems = []
        if any(s["rc"] != 0 for s in steps):
            problems.append("non-zero rc in pipeline: %s" % [s["label"] for s in steps if s["rc"] != 0])
        if total_seconds > guard["max_total_seconds"]:
            problems.append("total_seconds %.3f > %s" % (total_seconds, guard["max_total_seconds"]))
        if max_single > guard["max_single_seconds"]:
            problems.append("max_single_seconds %.3f > %s" % (max_single, guard["max_single_seconds"]))
        if rss_mib > guard["max_child_rss_mib"]:
            problems.append("rss_mib %.2f > %s" % (rss_mib, guard["max_child_rss_mib"]))
        if min(ratios.values()) < args.multiple - 0.35:
            problems.append("workload ratio below ~%dx: %s" % (args.multiple, ratios))
        payload = {
            "schema": "relation-arrow-resource-guard/v1",
            "verdict": "PASS" if not problems else "REVIEW",
            "input_multiple": args.multiple,
            "workload": {"pixels": big["pixels"], "nodes": big["nodes"], "edges": big["edges"],
                         "width": big["width"], "height": big["height"],
                         "ratios_vs_EX02": ratios},
            "example_workload": {"pixels": ex_px, "nodes": ex_nodes, "edges": ex_edges},
            "total_seconds": total_seconds,
            "max_single_seconds": max_single,
            "render_seconds": {"original": render_orig_seconds, "figure": render_out_seconds},
            "child_rss_mib": rss_mib,
            "limits": guard,
            "steps": steps,
            "verification_status": ver.get("status"),
            "problems": problems,
            "note_zh": "资源守卫是诊断，恒 exit 0；REVIEW 只表示需要看一眼，不拒绝任何输入。",
        }
    except Exception as exc:  # noqa: BLE001
        payload = {"schema": "relation-arrow-resource-guard/v1", "verdict": "REVIEW",
                   "problems": ["%s: %s" % (type(exc).__name__, exc)], "steps": steps}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("resource_guard: %s total=%.2fs max_single=%.2fs rss=%.1fMiB problems=%s" % (
            payload.get("verdict"), payload.get("total_seconds", 0.0),
            payload.get("max_single_seconds", 0.0), payload.get("child_rss_mib", 0.0),
            payload.get("problems")))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"advisory": True, "verdict": "REVIEW", "exit_code": 0,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        raise SystemExit(0)
