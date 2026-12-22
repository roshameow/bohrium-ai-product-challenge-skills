#!/usr/bin/env python3
"""reflow_verify — measure the produced figure + audit the read-back.

Everything here is MEASURED from real bytes and real JSON files:
  * figure.png / original.png: existence, bytes, sha256, format, width/height,
    orientation aspect, ink coverage, changed pixels vs the original;
  * readback.json (written by the observing Agent from the produced figure):
    node/label presence, per-edge direction outcome, overlap pairs;
  * the 18 published checks (V01–V18) with attributed basis
    `{field, offending_value, limit}` and a severity from the published matrix.

Advisory layer: always exits 0. Missing evidence is recorded as `partial` and
`review`, never fabricated and never a refusal.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import pngkit  # noqa: E402
import relation_guard as rg  # noqa: E402


def sha256_file(path) -> str:
    p = pathlib.Path(path)
    if not p.exists():
        return ""
    h = hashlib.sha256()
    h.update(p.read_bytes())
    return h.hexdigest()


def measure_raster(path, policy):
    limits = policy["limits"]
    p = pathlib.Path(path)
    out = {"path": p.name, "exists": p.exists(), "bytes": 0, "sha256": "",
           "format": "missing", "readable": False, "error": None,
           "width": None, "height": None, "ink_coverage": None,
           "ink_bbox": None, "aspect_h_over_w": None}
    if not p.exists():
        out["error"] = "file_missing"
        return out, None
    out["bytes"] = p.stat().st_size
    out["sha256"] = sha256_file(p)
    out["format"] = pngkit.sniff_format(p)
    try:
        width, height, pix = pngkit.read_png(p)
    except pngkit.RasterError as exc:
        out["error"] = "unsupported_or_unreadable: %s" % exc
        dims = pngkit.read_dimensions(p)
        if dims:
            out["width"], out["height"] = dims
            out["aspect_h_over_w"] = round(dims[1] / float(max(1, dims[0])), 6)
        return out, None
    except Exception as exc:  # noqa: BLE001
        out["error"] = "decode_error: %s: %s" % (type(exc).__name__, exc)
        return out, None
    out["readable"] = True
    out["width"], out["height"] = width, height
    out["aspect_h_over_w"] = round(height / float(max(1, width)), 6)
    thr = int(limits["ink_threshold"])
    ink = 0
    x0, y0, x1, y1 = width, height, -1, -1
    for i in range(width * height):
        j = 4 * i
        if pix[j] < thr or pix[j + 1] < thr or pix[j + 2] < thr:
            ink += 1
            x = i % width
            y = i // width
            if x < x0:
                x0 = x
            if y < y0:
                y0 = y
            if x > x1:
                x1 = x
            if y > y1:
                y1 = y
    out["ink_coverage"] = round(ink / float(max(1, width * height)), 6)
    out["ink_bbox"] = None if ink == 0 else [x0, y0, x1 + 1, y1 + 1]
    return out, (width, height, pix)


def diff_rasters(orig, fig, tol):
    if orig is None or fig is None:
        return None
    ow, oh, opix = orig
    fw, fh, fpix = fig
    if (ow, oh) != (fw, fh):
        return {"applicable": False, "reason": "dimension_changed",
                "original_dimensions": [ow, oh], "figure_dimensions": [fw, fh],
                "changed_pixels": None, "changed_frac": None, "bbox": None}
    mask, count, bbox = pngkit.diff_masks(opix, fpix, ow, oh, tol)
    return {"applicable": True, "reason": "same_dimensions",
            "original_dimensions": [ow, oh], "figure_dimensions": [fw, fh],
            "changed_pixels": count,
            "changed_frac": round(count / float(max(1, ow * oh)), 6),
            "bbox": list(bbox) if bbox else None}


def evaluate_readback(plan, readback):
    relations = plan["relations"]
    limits = plan.get("limits", {})
    present = isinstance(readback, dict) and bool(readback)
    result = {"readback_present": present, "node_coverage": 0.0,
              "label_coverage": None, "edge_match_ratio": 0.0,
              "endpoint_match_ratio": 0.0, "extra_edge_count": 0,
              "overlap_count": 0, "overlap_pairs": [], "label_clipped": [],
              "missing_nodes": [], "missing_labels": [], "extra_nodes": [],
              "rows": [], "uncertainties": []}
    declared_ids = [n["id"] for n in relations["nodes"]]
    if not present:
        result["missing_nodes"] = list(declared_ids)
        result["uncertainties"].append({
            "id": "U-readback", "reason_zh": "缺少对成品图的 readback.json，节点/标签/方向无法验证（不猜测为通过）",
            "basis": {"field": "readback.json", "offending_value": "missing",
                      "limit": "readback_basis_required=true"}})
        return result
    nodes_present = readback.get("nodes_present")
    if isinstance(nodes_present, list):
        present_ids = {str(x) for x in nodes_present}
        matched = [i for i in declared_ids if i in present_ids]
        result["node_coverage"] = round(len(matched) / float(max(1, len(declared_ids))), 6)
        result["missing_nodes"] = [i for i in declared_ids if i not in present_ids]
        result["extra_nodes"] = sorted(present_ids - set(declared_ids))
    else:
        result["uncertainties"].append({
            "id": "U-nodes_present", "reason_zh": "readback 缺少 nodes_present，节点保留无法验证",
            "basis": {"field": "readback.nodes_present", "offending_value": "missing",
                      "limit": "node_coverage_min=%s" % limits.get("node_coverage_min", 1.0)}})
    labels_declared = [n["label"] for n in relations["nodes"]]
    labels_present = readback.get("labels_present")
    if isinstance(labels_present, list):
        lp = {str(x) for x in labels_present}
        matched = [lbl for lbl in labels_declared if lbl in lp]
        result["label_coverage"] = round(len(matched) / float(max(1, len(labels_declared))), 6)
        result["missing_labels"] = [lbl for lbl in labels_declared if lbl not in lp]
    else:
        result["uncertainties"].append({
            "id": "U-labels_present", "reason_zh": "readback 缺少 labels_present，标签完整性以节点保留近似并标注",
            "basis": {"field": "readback.labels_present", "offending_value": "missing",
                      "limit": "label_coverage_min=%s" % limits.get("label_coverage_min", 1.0)}})
    rows, extras = rg.build_observations(relations, {"observations": readback.get("edges", [])})
    result["rows"] = rows
    result["extra_edge_count"] = len(extras)
    result["extra_edges"] = extras
    total = len(relations["edges"])
    ok = len([r for r in rows if r["outcome"] == "ok"])
    endpoint_ok = len([r for r in rows if r["outcome"] in ("ok", "reversed", "arrowhead_mismatch")])
    result["edge_match_ratio"] = round(ok / float(max(1, total)), 6)
    result["endpoint_match_ratio"] = round(endpoint_ok / float(max(1, total)), 6)
    overlaps = readback.get("overlap_pairs", [])
    clipped = readback.get("label_clipped", [])
    result["overlap_pairs"] = overlaps if isinstance(overlaps, list) else []
    result["label_clipped"] = clipped if isinstance(clipped, list) else []
    result["overlap_count"] = len(result["overlap_pairs"]) + len(result["label_clipped"])
    basis = str(readback.get("basis", "") or "")
    result["readback_basis"] = basis
    if not basis:
        result["uncertainties"].append({
            "id": "U-readback-basis", "reason_zh": "readback.json 没有写 basis（观察依据）",
            "basis": {"field": "readback.basis", "offending_value": "",
                      "limit": "readback_basis_required=true"}})
    if any(r["outcome"] in ("direction_unknown", "observation_missing") for r in rows):
        result["uncertainties"].append({
            "id": "U-output-direction", "reason_zh": "成品中仍有方向不可判定/未观察的连线（诚实弃权）",
            "basis": {"field": "readback.edges.arrowhead_at", "offending_value": "unknown",
                      "limit": "edge_direction_match_min=%s" % limits.get("edge_direction_match_min", 1.0)}})
    return result


def build_checks(plan, policy, orig_m, fig_m, diff, rb, contract_info):
    limits = policy["limits"]
    check_meta = {c["id"]: c for c in policy["consistency_checks"]}
    severity = policy["severity_matrix"]

    def sev(cid):
        meta = check_meta[cid]
        return severity[meta["finding_type"]][meta["criticality"]]

    rows = []
    def add(cid, ok, field, offending, limit):
        meta = check_meta[cid]
        rows.append({"check_id": cid, "name": meta["name"], "ok": bool(ok),
                     "field": field, "offending_value": offending,
                     "limit": limit, "severity": None if ok else sev(cid),
                     "finding_type": meta["finding_type"],
                     "criticality": meta["criticality"]})

    plan_m = plan.get("metrics", {}) if isinstance(plan, dict) else {}
    rel = plan.get("relations", {}) if isinstance(plan, dict) else {}
    li = plan.get("checks_input", {}) if isinstance(plan, dict) else {}

    add("V01", bool(plan.get("case_id")), "case_id",
        plan.get("case_id") or "missing", "case_id_required=true")
    add("V02", orig_m["exists"] and bool(orig_m["sha256"]), "inputs.original.png",
        orig_m["sha256"] or "missing", "input_hash_required=true")
    add("V03", bool(rel.get("nodes") and rel.get("edges")), "relations.json",
        {"nodes": len(rel.get("nodes", [])), "edges": len(rel.get("edges", []))},
        "relations_required=true")
    obs_cov = plan_m.get("observation_coverage_ratio", 0.0)
    add("V04", obs_cov >= limits["edge_observation_coverage_min"],
        "observations.coverage_ratio", obs_cov,
        "edge_observation_coverage_min=%s" % limits["edge_observation_coverage_min"])
    prompt_cov = plan_m.get("prompt_coverage_ratio", 0.0)
    add("V05", prompt_cov >= limits["prompt_coverage_min"],
        "prompt.coverage_ratio", prompt_cov,
        "prompt_coverage_min=%s" % limits["prompt_coverage_min"])
    abstain_ok = bool(li.get("abstain_ok")) and all(
        a.get("abstain") and a.get("reason") for a in plan.get("abstentions", []))
    add("V06", abstain_ok, "abstentions",
        [a.get("edge_id") for a in plan.get("abstentions", []) if not a.get("abstain")],
        "abstain_required=true")
    extras_plan = plan.get("extra_observed_edges", [])
    extra_ok = all(any(c.get("edge_id") == (x.get("edge_id") or "%s->%s" % (x.get("from"), x.get("to")))
                       and c.get("remove") for c in plan.get("corrections", []))
                   for x in extras_plan)
    add("V07", extra_ok, "extra_observed_edges",
        len(extras_plan) - (0 if extra_ok else 1), "extra_edge_handling_required=true")
    layout = plan.get("layout", {}) if isinstance(plan, dict) else {}
    add("V08", layout.get("overlap_count", 0) <= limits["overlap_max"],
        "layout.overlap_count", layout.get("overlap_count", 0),
        "overlap_max=%s" % limits["overlap_max"])
    orient_ok = (layout.get("orientation") == plan.get("orientation")
                 and layout.get("axis") in ("top_to_bottom", "left_to_right"))
    add("V09", orient_ok, "layout.orientation",
        {"orientation": layout.get("orientation"), "axis": layout.get("axis")},
        "orientation_required=true")

    readable = bool(fig_m["readable"])
    ink = fig_m.get("ink_coverage")
    ink_ok = readable and ink is not None and limits["ink_coverage_min"] <= ink <= limits["ink_coverage_max"]
    add("V10", ink_ok, "figure.ink_coverage",
        ink if readable else (fig_m.get("error") or "missing"),
        "ink_coverage_min=%s,max=%s" % (limits["ink_coverage_min"], limits["ink_coverage_max"]))
    if diff is None:
        changed_ok = False
        changed_val = "not_comparable"
    elif not diff.get("applicable"):
        changed_ok = True
        changed_val = {"dimension_changed": True,
                       "original": diff.get("original_dimensions"),
                       "figure": diff.get("figure_dimensions")}
    else:
        changed_ok = diff.get("changed_frac", 0.0) >= limits["changed_frac_min"]
        changed_val = diff.get("changed_frac")
    add("V11", changed_ok and readable, "figure.changed_frac_or_dimensions", changed_val,
        "changed_frac_min=%s" % limits["changed_frac_min"])
    target = plan.get("orientation", "landscape")
    ratio = fig_m.get("aspect_h_over_w")
    if readable and ratio is not None and target == "portrait":
        orient_match = ratio >= limits["min_orientation_aspect"]
        orient_val = {"h_over_w": ratio, "target": "portrait"}
    elif readable and ratio is not None and target == "landscape":
        orient_match = (1.0 / max(1e-9, ratio)) >= limits["min_orientation_aspect"]
        orient_val = {"w_over_h": round(1.0 / max(1e-9, ratio), 6), "target": "landscape"}
    else:
        orient_match = False
        orient_val = "figure_not_readable"
    add("V12", orient_match, "figure.orientation", orient_val,
        "min_orientation_aspect=%s" % limits["min_orientation_aspect"])

    node_cov = rb.get("node_coverage", 0.0)
    label_cov = rb.get("label_coverage")
    effective_label = label_cov if label_cov is not None else node_cov
    cov_ok = (node_cov >= limits["node_coverage_min"]
              and effective_label >= limits["label_coverage_min"])
    add("V13", cov_ok, "readback.node_label_coverage",
        {"node_coverage": node_cov, "label_coverage": label_cov},
        "node_coverage_min=%s,label_coverage_min=%s" % (
            limits["node_coverage_min"], limits["label_coverage_min"]))
    edge_ratio = rb.get("edge_match_ratio", 0.0)
    add("V14", edge_ratio >= limits["edge_direction_match_min"], "readback.edge_direction_match_ratio",
        edge_ratio, "edge_direction_match_min=%s" % limits["edge_direction_match_min"])
    add("V15", rb.get("extra_edge_count", 0) <= limits["extra_edge_max"],
        "readback.extra_edge_count", rb.get("extra_edge_count", 0),
        "extra_edge_max=%s" % limits["extra_edge_max"])
    add("V16", rb.get("overlap_count", 0) <= limits["overlap_max"],
        "readback.overlap_count", rb.get("overlap_count", 0),
        "overlap_max=%s" % limits["overlap_max"])
    add("V17", contract_info["coverage"] >= limits["coverage_min"],
        "output_contract.missing", contract_info["missing"],
        "coverage_min=%s" % limits["coverage_min"])

    critical_or_standard_s1s2 = [r for r in rows if not r["ok"] and r["severity"] in ("S1", "S2")]
    answered_evidence = all(r["ok"] for r in rows if r["check_id"] in
                            ("V10", "V11", "V12", "V13", "V14", "V15", "V16", "V17")) \
        and rb.get("readback_present") and not critical_or_standard_s1s2
    status = "partial"
    if not plan.get("case_id"):
        status = "input_error"
    elif answered_evidence:
        status = "answered"
    add("V18", status != "answered" or answered_evidence, "status", status,
        "status_evidence_alignment=true")
    return rows, status


def write_changes(path, plan, policy, orig_m, fig_m, diff, rb, checks, status, verdict):
    limits = policy["limits"]
    lines = []
    lines.append("# 修改说明 — %s" % plan.get("case_id", "unknown-case"))
    lines.append("")
    lines.append("本文件由 `scripts/reflow_verify.py` 依据真实文件与实测像素写出；"
                 "所有数字均为实测值，未测得的项目明确写「未测得」。")
    lines.append("")
    lines.append("## 1. 结论")
    lines.append("")
    lines.append("- status: **%s**；verdict: **%s**" % (status, verdict))
    lines.append("- 目标版面朝向: **%s**（来源：%s）" % (
        plan.get("orientation"), plan.get("orientation_source")))
    lines.append("- 成品图稿: `%s`；字节 %s；sha256 `%s`；格式 %s" % (
        fig_m.get("path"), fig_m.get("bytes"), fig_m.get("sha256") or "未测得",
        fig_m.get("format")))
    if fig_m["readable"]:
        lines.append("- 成品尺寸: %d × %d px（高/宽比 %.4f）" % (
            fig_m["width"], fig_m["height"], fig_m["aspect_h_over_w"]))
        lines.append("- 非空白覆盖率: %s（阈值 [%s, %s]）" % (
            fig_m["ink_coverage"], limits["ink_coverage_min"], limits["ink_coverage_max"]))
    else:
        lines.append("- 成品栅格: 未测得（%s）" % (fig_m.get("error") or "missing"))
    if orig_m["readable"]:
        lines.append("- 原图尺寸: %d × %d px；sha256 `%s`" % (
            orig_m["width"], orig_m["height"], orig_m["sha256"][:16]))
    else:
        lines.append("- 原图栅格: 未测得（%s）" % (orig_m.get("error") or "missing"))
    if diff is None:
        lines.append("- 与原图差异: 未测得（原图或成品不可读）")
    elif not diff.get("applicable"):
        lines.append("- 与原图差异: 尺寸变化 %s → %s（视为已变化）" % (
            diff.get("original_dimensions"), diff.get("figure_dimensions")))
    else:
        lines.append("- 与原图差异: 改动像素 %d / 占比 %.6f（容差 channel_abs_tolerance=%d，"
                     "阈值 changed_frac_min=%s），包围盒 %s" % (
                         diff["changed_pixels"], diff["changed_frac"],
                         limits["channel_abs_tolerance"], limits["changed_frac_min"],
                         diff.get("bbox")))
    lines.append("")
    lines.append("## 2. 箭头校正与验证（逐条关系）")
    lines.append("")
    lines.append("| 关系 id | 端点 | 要求箭头 | 原图诊断 | 修正指令 | 成品读回 | 读回依据 |")
    lines.append("|---|---|---|---|---|---|---|")
    corrections_by_edge = {c["edge_id"]: c for c in plan.get("corrections", [])}
    readback_rows = {r["id"]: r for r in rb.get("rows", [])}
    for r in plan.get("observations", []):
        c = corrections_by_edge.get(r["id"])
        ctext = "无（已一致）" if c is None else (
            "移除" if c.get("remove") else "%s → %s，箭头 %s" % (
                c.get("from"), c.get("to"), c.get("arrowhead_at")))
        if r["outcome"] in ("direction_unknown", "observation_missing"):
            ctext = "弃权：保留原方向，不猜测"
        rb_row = readback_rows.get(r["id"])
        rb_text = rb_row["outcome"] if rb_row else "未读回"
        rb_basis = (rb_row.get("observation_basis") or "-") if rb_row else "-"
        lines.append("| `%s` | %s → %s | %s | %s | %s | %s | %s |" % (
            r["id"], r["source"], r["target"], r["required_arrowhead"],
            r["outcome"], ctext, rb_text, rb_basis))
    lines.append("")
    lines.append("## 3. 弃权（方向不可判定）")
    lines.append("")
    if plan.get("abstentions"):
        for a in plan["abstentions"]:
            lines.append("- `%s`（%s）：%s" % (a["edge_id"], a["outcome"], a["reason"]))
    else:
        lines.append("- 无。")
    lines.append("")
    lines.append("## 4. 内容保留与版面")
    lines.append("")
    lines.append("- 声明节点 %d 个、关系 %d 条。" % (
        len(plan.get("relations", {}).get("nodes", [])),
        len(plan.get("relations", {}).get("edges", []))))
    lines.append("- 读回节点覆盖 %s；标签覆盖 %s（缺失节点：%s；缺失标签：%s）" % (
        rb.get("node_coverage"), rb.get("label_coverage"),
        rb.get("missing_nodes") or [], rb.get("missing_labels") or []))
    lines.append("- 读回连线方向一致比 %s；多余连线 %d；重叠/遮挡 %d（%s）" % (
        rb.get("edge_match_ratio"), rb.get("extra_edge_count", 0),
        rb.get("overlap_count", 0),
        {"overlap_pairs": rb.get("overlap_pairs", []),
         "label_clipped": rb.get("label_clipped", [])}))
    layout = plan.get("layout", {})
    lines.append("- 版面规划: %s / %s；%d 层；节点框重叠 %d；缩放 %.3f；迭代 %d 次" % (
        layout.get("orientation"), layout.get("axis"),
        layout.get("metrics", {}).get("layer_count", 0),
        layout.get("overlap_count", 0), layout.get("box_scale", 0.0),
        layout.get("passes_used", 0)))
    lines.append("")
    lines.append("## 5. 检查与依据（V01–V18）")
    lines.append("")
    lines.append("| 检查 | 结果 | field | offending_value | limit | 严重度 |")
    lines.append("|---|---|---|---|---|---|")
    for c in checks:
        lines.append("| %s %s | %s | `%s` | `%s` | `%s` | %s |" % (
            c["check_id"], c["name"], "PASS" if c["ok"] else "FAIL",
            c["field"], json.dumps(c["offending_value"], ensure_ascii=False, sort_keys=True),
            c["limit"], c["severity"] or "-"))
    lines.append("")
    lines.append("## 6. 不确定性与限制")
    lines.append("")
    uncs = list(rb.get("uncertainties", []))
    if plan.get("conflicts"):
        for cf in plan["conflicts"]:
            lines.append("- 声明关系存在同一对端点的多条关系：`%s`（%s）；按 edge_id 分别处理，不合并。" % (
                cf["pair"], cf["edge_ids"]))
    for u in uncs:
        lines.append("- `%s`：%s；basis=%s" % (
            u["id"], u["reason_zh"], json.dumps(u["basis"], ensure_ascii=False, sort_keys=True)))
    if layout.get("cycle_detected"):
        lines.append("- relations.json 中存在有向环：环上节点置于额外一层（cycle_detected=true）。")
    lines.append("- 本 Skill 不做 OCR/目标检测：观察记录（observed.json / readback.json）由多模态 "
                 "Agent 读图填写；脚本只审计这些记录与真实像素几何，记录缺失时如实写「未验证」。")
    lines.append("")
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(path).write_text("\n".join(lines), encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Verify produced relation figure (advisory, exit 0).")
    ap.add_argument("--case", required=True)
    ap.add_argument("--original", required=True)
    ap.add_argument("--figure", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--readback", required=True)
    ap.add_argument("--changes", required=True)
    ap.add_argument("--output-dir", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--profile", default=None, help="unused; kept for CLI compatibility")
    args = ap.parse_args(argv)
    try:
        policy = rg.load_policy()
        limits = policy["limits"]
        case = rg.read_json(args.case, {}) or {}
        plan = rg.read_json(args.plan, {}) or {}
        readback = rg.read_json(args.readback, {}) or {}
        orig_m, orig_raster = measure_raster(args.original, policy)
        fig_m, fig_raster = measure_raster(args.figure, policy)
        diff = diff_rasters(orig_raster, fig_raster, int(limits["channel_abs_tolerance"]))
        rb = evaluate_readback(plan, readback)
        out_dir = pathlib.Path(args.output_dir) if args.output_dir else pathlib.Path(args.figure).parent
        contract = case.get("output_contract", {}) if isinstance(case, dict) else {}
        missing_fields = []
        required_fields = []
        changes_path = pathlib.Path(args.changes)
        changes_name = changes_path.name
        figure_path = pathlib.Path(args.figure)
        figure_name = figure_path.name
        # this invocation WRITES --changes itself, so a contract field that maps to
        # the changes file counts as produced (the figure must already exist).
        # A path field WITHOUT an explicit `value` falls back on its NAME with the
        # same mapping `relation_guard finalize` uses (and that OUTPUT_CONTRACT.md
        # §3 / SKILL.md already publish): figure*/image* -> figure.png,
        # change*/record*/log*/notes* -> changes.md. Without this the two halves of
        # the same run disagree on V17 whenever a case names its fields instead of
        # spelling a filename.
        contract_defaults = {"figure": "figure.png", "changes": "changes.md",
                             "comparison": "before_after.png",
                             "before_after": "before_after.png",
                             "change_log": "changes.md", "records": "changes.md",
                             "notes": "changes.md", "image": "figure.png"}

        def field_path(name: str, value: str) -> str:
            if value:
                return str(value)
            low = str(name or "").lower()
            for key, fallback in contract_defaults.items():
                if key in low:
                    return fallback
            return ""

        def field_present(name: str, value: str) -> bool:
            target_name = field_path(name, value)
            if not target_name:
                return False
            target = out_dir / target_name
            if str(target) == str(changes_path) or target_name == changes_name:
                return True
            if str(target) == str(figure_path) or target_name == figure_name:
                return figure_path.exists()
            return target.exists()

        if isinstance(contract, dict) and contract:
            for name, spec in contract.items():
                spec2 = spec if isinstance(spec, dict) else {"value": str(spec)}
                if spec2.get("required", True):
                    required_fields.append(name)
                value = spec2.get("value") or ""
                if not field_present(name, value):
                    missing_fields.append(name)
        else:
            required_fields = ["figure", "changes"]
            if not figure_path.exists():
                missing_fields.append("figure")
        covered = len(required_fields) - len(missing_fields)
        contract_info = {
            "required": required_fields,
            "missing": missing_fields,
            "coverage": (covered / float(len(required_fields))) if required_fields else 1.0,
        }
        checks, status = build_checks(plan, policy, orig_m, fig_m, diff, rb, contract_info)
        findings = [{"check_id": c["check_id"], "field": c["field"],
                     "offending_value": c["offending_value"], "limit": c["limit"],
                     "severity": c["severity"]} for c in checks if not c["ok"]]
        s1s2 = [f for f in findings if f["severity"] in ("S1", "S2")]
        verdict = "clean" if (not s1s2 and rb.get("readback_present")) else "review"
        uncertainties = list(rb.get("uncertainties", []))
        for e in plan.get("extra_observed_edges", []):
            uncertainties.append({
                "id": "U-extra-%s" % (e.get("edge_id") or "line"),
                "reason_zh": "原图观察中有一条未声明连线，已列入移除指令",
                "basis": {"field": "observed.edges", "offending_value": e.get("edge_id"),
                          "limit": "extra_edge_max=%s" % limits["extra_edge_max"]}})
        metrics = {
            "original": orig_m,
            "figure": fig_m,
            "diff": diff,
            "target_orientation": plan.get("orientation"),
            "orientation_source": plan.get("orientation_source"),
            "measured_aspect_h_over_w": fig_m.get("aspect_h_over_w"),
            "readback": {k: v for k, v in rb.items() if k != "rows"},
            "layout": plan.get("layout", {}).get("metrics", {}),
            "contract": contract_info,
            "plan_metrics": plan.get("metrics", {}),
        }
        payload = {
            "schema": "relation-arrow-verification/v1",
            "case_id": plan.get("case_id") or case.get("case_id") or "unknown-case",
            "status": status,
            "verdict": verdict,
            "target_orientation": plan.get("orientation"),
            "orientation_source": plan.get("orientation_source"),
            "metrics": metrics,
            "checks": checks,
            "findings": findings,
            "uncertainties": uncertainties,
            "corrections": plan.get("corrections", []),
            "abstentions": plan.get("abstentions", []),
            "status_rule_zh": "answered 仅当成品可读非空白、相对原图变化、朝向达标、读回节点/标签/方向/无多余连线/无重叠全部达标且契约字段齐全；否则 partial（诚实输出）。",
        }
        write_changes(args.changes, plan, policy, orig_m, fig_m, diff, rb, checks,
                      status, verdict)
        pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        rg.dump_json(args.out, payload)
        summary = {"status": status, "verdict": verdict,
                   "checks_passed": len([c for c in checks if c["ok"]]),
                   "checks_total": len(checks), "findings": len(findings)}
        print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
        return 0
    except Exception as exc:  # noqa: BLE001 - advisory layer
        print(json.dumps({"advisory": True, "exit_code": 0,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"advisory": True, "error": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False))
        raise SystemExit(0)
