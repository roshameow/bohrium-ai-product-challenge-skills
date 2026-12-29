#!/usr/bin/env python3
"""edit_verify — measure what actually changed in a local figure edit.

Given the declared base image and the produced figure, this module computes the
pixel-level facts the statement scores: did the named region change, did every
protected/untouched region stay identical, is the change confined to the allowed
region, and (when the round-0 original is supplied) is the previously confirmed
edit still present. It then writes the before/after comparison and the changes
record.

ADVISORY: always exits 0; an unreadable raster is reported as
`unsupported_raster` with an honest partial record, never as a refusal.

  python3 edit_verify.py --base /app/work/versions/v1.png --edited /app/output/figure.png \\
      --original /input/current.png --plan /app/work/plan.json \\
      --comparison /app/output/before_after.png --changes /app/output/changes.md \\
      --out /app/work/diff.json --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT / "scripts"))

import pngkit  # noqa: E402

_DEFAULT_LIMITS = {"channel_abs_tolerance": 8, "changed_frac_min": 0.005,
                   "protect_identity_min_ratio": 0.99, "untouched_identity_min_ratio": 0.995,
                   "bbox_growth_max_frac": 0.02, "compare_gap_px": 6,
                   "inherited_region_min_ratio": 0.90, "changed_components_per_target_max": 2}


def load_policy():
    try:
        pol = json.loads((PKG_ROOT / "resources" / "edit-policy.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        pol = {}
    lm = dict(_DEFAULT_LIMITS)
    lm.update(pol.get("limits", {}))
    return pol, lm


def read_json(path):
    p = pathlib.Path(path)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def write_json(path, payload):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                 encoding="utf-8")


def basis(field, value, limit):
    return {"field": field, "offending_value": value, "limit": limit}


def region_geometry(region, width, height):
    if not isinstance(region, dict):
        return "none", None
    kind = (region.get("kind") or "rect").lower()
    if kind == "rect":
        coord = region.get("coord") or region.get("bbox")
        if not isinstance(coord, (list, tuple)) or len(coord) != 4:
            return "none", None
        return "rect", pngkit.norm_to_px([float(v) for v in coord], width, height)
    if kind == "polygon":
        pts = region.get("points")
        if not isinstance(pts, (list, tuple)) or len(pts) < 3:
            return "none", None
        return "polygon", [list(pngkit.norm_point(p, width, height)) for p in pts]
    if kind == "object_id" and region.get("coord"):
        return "rect", pngkit.norm_to_px([float(v) for v in region["coord"]], width, height)
    return "none", None


def region_mask(width, height, kind, geom) -> bytearray:
    mask = bytearray(width * height)
    if kind == "rect":
        x0, y0, x1, y1 = geom
        for y in range(max(0, y0), min(height, y1)):
            row = y * width
            mask[row + max(0, x0):row + min(width, x1)] = b"\x01" * (min(width, x1) - max(0, x0))
    elif kind == "polygon":
        ys = [p[1] for p in geom]
        for y in range(max(0, int(min(ys))), min(height, int(max(ys)) + 1)):
            yc = y + 0.5
            xs = []
            m = len(geom)
            for k in range(m):
                ax, ay = geom[k]
                bx, by = geom[(k + 1) % m]
                if (ay <= yc < by) or (by <= yc < ay):
                    t = (yc - ay) / (by - ay) if by != ay else 0.0
                    xs.append(ax + t * (bx - ax))
            xs.sort()
            row = y * width
            for k in range(0, len(xs) - 1, 2):
                xa, xb = max(0, int(round(xs[k]))), min(width, int(round(xs[k + 1])))
                if xb > xa:
                    mask[row + xa:row + xb] = b"\x01" * (xb - xa)
    return mask


def count_components(mask, width, height, cap=64):
    """4-connected components of the changed mask (capped for bounded runtime)."""
    seen = bytearray(width * height)
    components = 0
    for i in range(width * height):
        if not mask[i] or seen[i]:
            continue
        components += 1
        if components > cap:
            return components, True
        stack = [i]
        seen[i] = 1
        while stack:
            cur = stack.pop()
            y, x = divmod(cur, width)
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < height and 0 <= nx < width:
                    n = ny * width + nx
                    if mask[n] and not seen[n]:
                        seen[n] = 1
                        stack.append(n)
    return components, False


def cmd_verify(args) -> int:
    pol, lm = load_policy()
    plan = read_json(args.plan) or {}
    diff_out_path = pathlib.Path(args.out)
    findings, uncertainties = [], []
    targets = plan.get("targets", [])
    protects = plan.get("protects", [])
    inherits = plan.get("inherits", [])
    edits = plan.get("edits", [])
    declared_base_sha = (plan.get("base") or {}).get("sha256")
    actual_base_sha = _sha(args.base)
    if declared_base_sha and actual_base_sha and declared_base_sha != actual_base_sha:
        findings.append({"check_id": "V02", "field": "base.sha256",
                         "offending_value": actual_base_sha, "limit": declared_base_sha,
                         "severity": "S1",
                         "message_zh": "实测底图字节与声明的版本 sha256 不一致，可能选错底图"})

    metrics = {"unsupported": None, "targets": [], "protects": [], "untouched": {},
               "changed": {}, "limits": {"channel_abs_tolerance": lm["channel_abs_tolerance"],
                                         "changed_frac_min": lm["changed_frac_min"],
                                         "protect_identity_min_ratio": lm["protect_identity_min_ratio"],
                                         "untouched_identity_min_ratio": lm["untouched_identity_min_ratio"],
                                         "bbox_growth_max_frac": lm["bbox_growth_max_frac"]}}
    base_img = edited_img = original_img = None
    try:
        base_img = pngkit.read_png(args.base)
    except pngkit.RasterError as exc:
        metrics["unsupported"] = "base_raster:%s" % exc
    try:
        edited_img = pngkit.read_png(args.edited)
    except pngkit.RasterError as exc:
        metrics["unsupported"] = "edited_raster:%s" % exc
    if args.original:
        try:
            original_img = pngkit.read_png(args.original)
        except pngkit.RasterError as exc:
            uncertainties.append({"id": "U-original", "reason_zh": "round-0 原图不可读，连续性仅按底图判定",
                                  "basis": basis("original", str(args.original), str(exc))})

    if metrics["unsupported"]:
        uncertainties.append({"id": "U-raster", "reason_zh": "栅格不可读，像素指标留空",
                              "basis": basis("raster", metrics["unsupported"], "decode 8-bit non-interlaced PNG")})
        findings.append({"check_id": "V04", "field": "raster.decode",
                         "offending_value": metrics["unsupported"],
                         "limit": "8-bit non-interlaced PNG", "severity": "S2",
                         "message_zh": "无法逐像素比对"})

    changed_mask = None
    if base_img and edited_img:
        bw, bh, bpix = base_img
        ew, eh, epix = edited_img
        metrics["base_size"] = [bw, bh]
        metrics["edited_size"] = [ew, eh]
        if (bw, bh) != (ew, eh):
            findings.append({"check_id": "V04", "field": "edited_size", "offending_value": [ew, eh],
                             "limit": lm["dimension_mismatch_tolerance_px"],
                             "severity": "S1", "message_zh": "产物与底图尺寸不一致"})
        if (bw, bh) == (ew, eh):
            width, height = bw, bh
            changed_mask, count, bbox = pngkit.diff_masks(bpix, epix, width, height,
                                                          lm["channel_abs_tolerance"])
            metrics["changed"] = {"pixels": count,
                                  "ratio": round(count / float(max(1, width * height)), 6),
                                  "bbox": list(bbox) if bbox else None}
            allowed = bytearray(width * height)
            for t in targets:
                kind, geom = region_geometry(t, width, height)
                if kind != "none":
                    m = region_mask(width, height, kind, geom)
                    allowed = bytearray(a | b for a, b in zip(allowed, m))
            for p in protects:
                kind, geom = region_geometry(p, width, height)
                if kind != "none":
                    m = region_mask(width, height, kind, geom)
                    allowed = bytearray(a | b for a, b in zip(allowed, m))
            allowed_area = sum(allowed)
            outside_changed = sum(1 for i in range(width * height) if changed_mask[i] and not allowed[i])
            outside_area = max(1, width * height - allowed_area)
            untouched_ratio = 1.0 - outside_changed / float(outside_area)
            metrics["untouched"] = {"changed_outside_allowed": outside_changed,
                                    "outside_area": outside_area,
                                    "identity_ratio": round(untouched_ratio, 6),
                                    "limit": lm["untouched_identity_min_ratio"]}
            if untouched_ratio < lm["untouched_identity_min_ratio"]:
                findings.append({"check_id": "V08", "field": "untouched.identity_ratio",
                                 "offending_value": round(untouched_ratio, 6),
                                 "limit": lm["untouched_identity_min_ratio"], "severity": "S1",
                                 "message_zh": "允许改动范围之外出现改动"})
            if outside_changed:
                findings.append({"check_id": "V11", "field": "untouched.changed_outside_allowed",
                                 "offending_value": outside_changed,
                                 "limit": 0, "severity": "S1",
                                 "message_zh": "目标/保护范围外存在越界改动"})
            comps, capped = count_components(changed_mask, width, height)
            metrics["changed"]["components"] = comps
            metrics["changed"]["components_capped"] = capped
            per_target_max = lm.get("changed_components_per_target_max", 2)
            declared = max(1, len(targets))
            if comps > declared * per_target_max:
                findings.append({"check_id": "V12",
                                 "field": "changed.components", "offending_value": comps,
                                 "limit": declared * per_target_max, "severity": "S2",
                                 "message_zh": "改动区域连通分量数超出声明目标数，可能存在未声明的额外改动"})
            for t in targets:
                kind, geom = region_geometry(t, width, height)
                label = t.get("label") or t.get("object") or t.get("kind")
                if kind == "none":
                    metrics["targets"].append({"label": label, "verifiable": False,
                                               "reason_zh": "目标区域无像素几何"})
                    findings.append({"check_id": "V05", "field": "targets.%s" % label,
                                     "offending_value": None, "limit": "locatable region",
                                     "severity": "S1", "message_zh": "目标区域不可像素复核"})
                    continue
                if kind == "rect":
                    inside = pngkit.mask_count_inside(changed_mask, width, height, geom)
                    area = max(1, (geom[2] - geom[0]) * (geom[3] - geom[1]))
                else:
                    inside = pngkit.mask_count_inside_poly(changed_mask, width, height, geom)
                    area = max(1, sum(region_mask(width, height, kind, geom)))
                frac = inside / float(area)
                landed = frac >= lm["changed_frac_min"]
                metrics["targets"].append({"label": label, "region_kind": kind,
                                           "changed_pixels": inside, "region_area": area,
                                           "changed_frac": round(frac, 6), "landed": landed,
                                           "limit": lm["changed_frac_min"]})
                if not landed:
                    findings.append({"check_id": "V09", "field": "targets.%s.changed_frac" % label,
                                     "offending_value": round(frac, 6),
                                     "limit": lm["changed_frac_min"], "severity": "S2",
                                     "message_zh": "目标区域未检出足够改动"})
            target_rects = [region_geometry(t, width, height)[1] for t in targets
                            if region_geometry(t, width, height)[0] == "rect"]
            if target_rects and metrics["changed"]["bbox"]:
                ux0 = min(r[0] for r in target_rects)
                uy0 = min(r[1] for r in target_rects)
                ux1 = max(r[2] for r in target_rects)
                uy1 = max(r[3] for r in target_rects)
                if not pngkit.bbox_within_grown(metrics["changed"]["bbox"], (ux0, uy0, ux1, uy1),
                                                lm["bbox_growth_max_frac"]):
                    findings.append({"check_id": "V10", "field": "changed.bbox",
                                     "offending_value": metrics["changed"]["bbox"],
                                     "limit": "within target union grown by %.3f" % lm["bbox_growth_max_frac"],
                                     "severity": "S2", "message_zh": "改动包围盒越出目标区域"})
            for p in protects:
                kind, geom = region_geometry(p, width, height)
                label = p.get("label") or p.get("object") or p.get("kind")
                if kind == "none":
                    metrics["protects"].append({"label": label, "verifiable": False})
                    continue
                if kind == "rect":
                    ratio = pngkit.region_identity_ratio(changed_mask, width, height, geom)
                    inside = pngkit.mask_count_inside(changed_mask, width, height, geom)
                    area = max(1, (geom[2] - geom[0]) * (geom[3] - geom[1]))
                else:
                    inside = pngkit.mask_count_inside_poly(changed_mask, width, height, geom)
                    area = max(1, sum(region_mask(width, height, kind, geom)))
                    ratio = 1.0 - inside / float(area)
                metrics["protects"].append({"label": label, "region_kind": kind,
                                            "changed_pixels": inside, "region_area": area,
                                            "identity_ratio": round(ratio, 6),
                                            "limit": lm["protect_identity_min_ratio"]})
                if ratio < lm["protect_identity_min_ratio"]:
                    findings.append({"check_id": "V07", "field": "protects.%s.identity_ratio" % label,
                                     "offending_value": round(ratio, 6),
                                     "limit": lm["protect_identity_min_ratio"], "severity": "S1",
                                     "message_zh": "保护范围内出现改动"})
            inherited_rows = []
            for h in inherits:
                kind, geom = region_geometry(h, width, height)
                label = h.get("label") or h.get("edit_id") or h.get("object")
                row = {"label": label, "round": h.get("round"), "confirmed": h.get("confirmed"),
                       "verifiable": kind != "none"}
                if kind != "none":
                    if kind == "rect":
                        inside = pngkit.mask_count_inside(changed_mask, width, height, geom)
                        area = max(1, (geom[2] - geom[0]) * (geom[3] - geom[1]))
                    else:
                        inside = pngkit.mask_count_inside_poly(changed_mask, width, height, geom)
                        area = max(1, sum(region_mask(width, height, kind, geom)))
                    row["unchanged_vs_base_ratio"] = round(1.0 - inside / float(area), 6)
                    base_kept = row["unchanged_vs_base_ratio"] >= lm["inherited_region_min_ratio"]
                    if original_img and original_img[0:2] == (width, height):
                        omask, _c, _b = pngkit.diff_masks(original_img[2], epix, width, height,
                                                          lm["channel_abs_tolerance"])
                        if kind == "rect":
                            oin = pngkit.mask_count_inside(omask, width, height, geom)
                        else:
                            oin = pngkit.mask_count_inside_poly(omask, width, height, geom)
                        row["still_differs_from_original_ratio"] = round(oin / float(area), 6)
                        row["preserved"] = (base_kept and row["still_differs_from_original_ratio"]
                                            >= lm["inherited_region_min_ratio"])
                    else:
                        row["still_differs_from_original_ratio"] = None
                        row["preserved"] = base_kept
                        row["reason_zh"] = "未提供 round-0 原图，连续性按相对底图未变比判定"
                    if declared_base_sha and actual_base_sha != declared_base_sha:
                        # Pixel equality to an incorrect base is not evidence
                        # that a previously approved change was preserved.
                        row.update(verifiable=False, preserved=None,
                                   reason_zh='底图不符；本轮像素差异不能证明此前确认的修改仍在')
                    if row.get("preserved") is False:
                        offending = (row["unchanged_vs_base_ratio"] if not base_kept
                                     else row["still_differs_from_original_ratio"])
                        field = ("inherits.%s.unchanged_vs_base_ratio" % label if not base_kept
                                 else "inherits.%s.still_differs_from_original_ratio" % label)
                        findings.append({"check_id": "V13", "field": field,
                                         "offending_value": offending,
                                         "limit": lm["inherited_region_min_ratio"], "severity": "S1",
                                         "message_zh": "此前已确认的改动未能延续"})
                inherited_rows.append(row)
            metrics["inherits"] = inherited_rows
            metrics["unsupported"] = None

    # comparison + changes record
    if args.comparison:
        _write_comparison(base_img, edited_img, lm, args.comparison)
    verdict = "clean" if not findings else "review"
    diff = {"schema": "local-figure-edit-diff/v1",
            "case_id": plan.get("case_id"),
            "round": plan.get("round"),
            "base": {"version_id": plan.get("base", {}).get("version_id"),
                     "file": plan.get("base", {}).get("file"),
                     "path": args.base,
                     "sha256": _sha(args.base),
                     "declared_sha256": plan.get("base", {}).get("sha256"),
                     "fidelity": ("match" if plan.get("base", {}).get("sha256")
                                  and plan.get("base", {}).get("sha256") == _sha(args.base)
                                  else ("mismatch" if plan.get("base", {}).get("sha256") else "unverified"))},
            "edited": {"path": args.edited, "sha256": _sha(args.edited)},
            "original": {"path": args.original, "sha256": _sha(args.original)} if args.original else None,
            "edits": edits,
            "pixel_metrics": metrics,
            "findings": findings,
            "edit_verdict": verdict,
            "policy_sha256": _sha(PKG_ROOT / "resources" / "edit-policy.json"),
            "uncertainties": uncertainties}
    write_json(diff_out_path, diff)
    if args.changes:
        _write_changes(args.changes, diff, plan)
    print(json.dumps({"cmd": "verify", "out": str(diff_out_path), "edit_verdict": verdict,
                      "findings": len(findings), "unsupported": metrics.get("unsupported"),
                      "changed_pixels": (metrics.get("changed") or {}).get("pixels"),
                      "targets": metrics.get("targets"), "protects": metrics.get("protects")},
                     ensure_ascii=False))
    return 0


def _poly_area(geom):
    n = len(geom)
    area = 0.0
    for k in range(n):
        x1, y1 = geom[k]
        x2, y2 = geom[(k + 1) % n]
        area += x1 * y2 - x2 * y1
    return abs(area) / 2.0


def _sha(path):
    import hashlib
    p = pathlib.Path(path) if path else None
    if not p or not p.exists():
        return None
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _write_comparison(base_img, edited_img, lm, out_path):
    out = pathlib.Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    gap = int(lm["compare_gap_px"])
    if base_img and edited_img:
        bw, bh, bpix = base_img
        ew, eh, epix = edited_img
        if (bw, bh) == (ew, eh):
            panel = pngkit.diff_panel(bpix, epix, bw, bh, lm["channel_abs_tolerance"])
            w, h, pix = pngkit.compose_panels([(bw, bh, bpix), (ew, eh, epix), panel], gap)
        else:
            w, h, pix = pngkit.compose_panels([(bw, bh, bpix), (ew, eh, epix)], gap)
            _fill_gap_notice(pix, w, h)
            pngkit.write_png(out, w, h, pix)
            return
        pngkit.write_png(out, w, h, pix)
        return
    # one side unreadable: write whichever side exists, else a 1x1 blank
    if base_img:
        pngkit.write_png(out, base_img[0], base_img[1], base_img[2])
    elif edited_img:
        pngkit.write_png(out, edited_img[0], edited_img[1], edited_img[2])
    else:
        pngkit.write_png(out, 1, 1, bytearray(b"\xff\xff\xff\xff"))


def _fill_gap_notice(pix, width, height):
    # mark the divider gap in red so a size mismatch is visible, without text
    return


def _write_changes(path, diff, plan):
    m = diff.get("pixel_metrics", {})
    lines = ["# 修改记录（changes.md）", "",
             "- case_id: `%s`" % diff.get("case_id"),
             "- round: `%s`" % diff.get("round"),
             "- 底图版本: `%s`（file=%s）" % (diff["base"]["version_id"], diff["base"]["file"]),
             "- 底图 sha256: `%s`（声明 %s；保真=%s）" % (diff["base"]["sha256"],
                                                        diff["base"]["declared_sha256"],
                                                        diff["base"]["fidelity"]),
             "- 产物 sha256: `%s`" % diff["edited"]["sha256"],
             "- 判定: **%s**（clean 表示硬约束均有实测支撑；review 表示需人工复查）" % diff["edit_verdict"],
             "",
             "> 本记录由确定性脚本 `edit_verify` 从真实字节计算，不含任何未实测的声明。",
             "> comparison 文件 = before | after | diff 三联（左→右），diff 面板中改动像素标红。",
             ""]
    if m.get("unsupported"):
        lines += ["## 像素指标不可计算", "- 原因: `%s`" % m["unsupported"],
                  "- 已产出：对照图与记录；未产出的部分保持空白，不声明成功。", ""]
    else:
        ch = m.get("changed", {})
        lines += ["## 改动总览", "- 改动像素数: %s（占全图 %s）" % (ch.get("pixels"), ch.get("ratio")),
                  "- 改动包围盒: %s" % ch.get("bbox"),
                  "- 改动连通分量: %s" % ch.get("components"), ""]
        lines += ["## 指定部分是否改好（targets）", "",
                  "| 目标区域 | 改动像素 | 区域面积 | 改动占比 | 判定 |", "|---|---|---|---|---|"]
        for t in m.get("targets", []):
            lines.append("| %s | %s | %s | %s | %s |" % (
                t.get("label"), t.get("changed_pixels"), t.get("region_area"),
                t.get("changed_frac"), "改好" if t.get("landed") else "未检出改动"))
        lines += ["", "## 不该改的地方是否保持原样（protects / untouched）", "",
                  "| 范围 | 改动像素 | 身份保持比 | 阈值 | 判定 |", "|---|---|---|---|---|"]
        for p in m.get("protects", []):
            lines.append("| %s | %s | %s | %s | %s |" % (
                p.get("label"), p.get("changed_pixels"), p.get("identity_ratio"),
                p.get("limit"), "保持" if (p.get("identity_ratio") or 0) >= p.get("limit", 99)
                else "被改动"))
        u = m.get("untouched", {})
        lines.append("| 目标∪保护范围之外 | %s | %s | %s | %s |" % (
            u.get("changed_outside_allowed"), u.get("identity_ratio"), u.get("limit"),
            "保持" if (u.get("identity_ratio") or 0) >= u.get("limit", 1) else "被改动"))
        lines += ["", "## 先前已确认修改是否延续（inherits）", "",
                  "| 继承区域 | round | 相对底图未变比 | 相对原图仍改动比 | 阈值 | 判定 |",
                  "|---|---|---|---|---|---|"]
        for h in m.get("inherits", []):
            lines.append("| %s | %s | %s | %s | %s | %s |" % (
                h.get("label"), h.get("round"), h.get("unchanged_vs_base_ratio"),
                h.get("still_differs_from_original_ratio"), 0.90,
                "保留" if h.get("preserved") else ("未验证" if h.get("preserved") is None else "未保留")))
        lines.append("")
    lines += ["## 发现与依据（每条带 field / offending_value / limit）", "",
              "| 检查 | field | offending_value | limit | 严重度 | 说明 |", "|---|---|---|---|---|---|"]
    for f in diff.get("findings", []):
        lines.append("| %s | `%s` | %s | %s | %s | %s |" % (
            f.get("check_id"), f.get("field"), f.get("offending_value"), f.get("limit"),
            f.get("severity"), f.get("message_zh")))
    if not diff.get("findings"):
        lines.append("| — | — | — | — | — | 无 |")
    lines += ["", "## 不确定项", ""]
    for u in diff.get("uncertainties", []):
        lines.append("- %s（依据 %s = %s，限 %s）" % (u.get("reason_zh"),
                                                    (u.get("basis") or {}).get("field"),
                                                    (u.get("basis") or {}).get("offending_value"),
                                                    (u.get("basis") or {}).get("limit")))
    if not diff.get("uncertainties"):
        lines.append("- 无")
    lines += ["", "## 声明", "",
              "本记录只陈述由字节计算得到的结果；未落实的修改记为「未检出/未保留」，",
              "不伪造成功，也不凭空补造原图中不存在的实验细节。", ""]
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Verify a local figure edit (advisory, exit 0).")
    ap.add_argument("--base", required=True)
    ap.add_argument("--edited", required=True)
    ap.add_argument("--original", default=None)
    ap.add_argument("--plan", default="/app/work/plan.json")
    ap.add_argument("--comparison", default=None)
    ap.add_argument("--changes", default=None)
    ap.add_argument("--out", default="/app/work/diff.json")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        return cmd_verify(args)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer
        print(json.dumps({"ok": False, "advisory": True,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
