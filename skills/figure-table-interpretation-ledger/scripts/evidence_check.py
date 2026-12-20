#!/usr/bin/env python3
"""Independent anchor re-verification.

For every anchor the Agent declared (element locator, claim evidence, table
reading), this script goes back to the REAL file and asks one question: does
this anchor actually exist where it says it does?

  verified            the quoted slice is present in the cited source
  misplaced           present in the material, but in a different file than cited
  not_found           not present anywhere in the supplied material
  visual_anchored     a pixel anchor whose image exists and whose sha256 matches
                      the case scope, with a valid normalised bounding box
  visual_unanchored   a pixel anchor with no usable image / sha / bbox
  absence_recorded    an "material did not report it" row, backed by an
                      executable probe list (absence_check)

Nothing here refuses anything: not_found / misplaced / unanchored only cap the
affected row at `pending_recheck`. Exit code is always 0.

  python3 /skills/weekly-skill/scripts/evidence_check.py \
      --spec /app/work/spec.json --probe /app/work/probe.json \
      --out /app/work/evidence.json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import pathlib
import re
import time

POLICY_REL = "resources/figure-policy.json"
VISUAL_KINDS = {"figure_axis", "figure_panel", "figure_point", "figure_bar", "figure_curve",
                "figure_legend", "figure_scalebar", "figure_annotation", "figure_star",
                "in_figure_text", "point_or_bar_or_cell_visual"}
CAPTION_KINDS = {"caption_text", "table_note", "figure_caption"}
BODY_KINDS = {"body_sentence", "body_paragraph", "text_sentence"}
CROSSREF_KINDS = {"cross_reference", "supplementary_reference"}
RASTER_KINDS = ("png", "jpeg", "gif", "bmp", "tiff")
WS_RE = re.compile(r"\s+")


def normalize(text: str) -> str:
    return WS_RE.sub(" ", text or "").strip()


def find_offset(hay: str, needle: str):
    """Whitespace-tolerant search on a length-preserving flattening."""
    if not hay or not needle:
        return None
    flat_needle = normalize(needle)
    if len(flat_needle) < 1:
        return None
    # direct
    idx = hay.find(needle)
    if idx >= 0:
        return idx
    # whitespace-normalised scan preserving offsets
    flat = WS_RE.sub(" ", hay)
    idx = flat.find(flat_needle)
    if idx >= 0:
        return idx
    # token window: first 8 non-space tokens
    tokens = flat_needle.split(" ")[:8]
    if tokens:
        pattern = re.compile(r"\s*".join(re.escape(t) for t in tokens))
        match = pattern.search(hay)
        if match:
            return match.start()
    return None


def classify_tier(anchor_kind: str, source_kind: str, rel: str) -> int:
    if source_kind in RASTER_KINDS:
        return 1
    if anchor_kind in VISUAL_KINDS:
        return 1
    if anchor_kind in CAPTION_KINDS:
        return 2
    if anchor_kind in BODY_KINDS or source_kind in ("markdown", "text", "latex", "html"):
        return 3
    if anchor_kind in CROSSREF_KINDS:
        return 5
    if source_kind in ("json", "csv", "tsv", "svg"):
        return 1
    if source_kind in ("yaml", "xml"):
        return 4
    return 3


def valid_bbox(bbox) -> bool:
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return False
    try:
        x0, y0, x1, y1 = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return False
    if not all(0.0 <= v <= 1.0 for v in (x0, y0, x1, y1)):
        return False
    return (x1 - x0) > 1e-4 and (y1 - y0) > 1e-4


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Verify declared anchors (advisory, exit 0).")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--probe", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    t0 = time.time()
    skill_root = pathlib.Path(args.skill_root)
    policy = json.loads((skill_root / POLICY_REL).read_text(encoding="utf-8"))
    quote_min = policy["limits"].get("quote_min_chars", 4)
    quote_max = policy["limits"].get("quote_max_chars", 400)

    spec = json.loads(pathlib.Path(args.spec).read_text(encoding="utf-8"))
    probe = json.loads(pathlib.Path(args.probe).read_text(encoding="utf-8"))

    # rebuild the text corpus from the real files (probe.json holds no raw text)
    corpus = {}
    input_dir = pathlib.Path(probe["input_dir"])
    for mat in probe.get("materials", []):
        rel = mat["path"]
        path = input_dir / rel
        if mat["kind"] in ("png", "jpeg", "gif", "bmp", "tiff", "pdf"):
            continue
        if not path.exists():
            continue
        try:
            raw = path.read_bytes()
            text = raw.decode("utf-8", errors="replace")
        except OSError:
            continue
        if mat["kind"] == "json":
            try:
                obj = json.loads(text)
                flat = []

                def walk(o, prefix=""):
                    if isinstance(o, dict):
                        for k, v in o.items():
                            p = f"{prefix}.{k}" if prefix else str(k)
                            flat.append(str(k))
                            walk(v, p)
                    elif isinstance(o, list):
                        for i, v in enumerate(o):
                            walk(v, f"{prefix}[{i}]")
                    elif o is not None:
                        flat.append(str(o))

                walk(obj)
                text = "\n".join(flat)
            except Exception:  # noqa: BLE001
                pass
        corpus[rel] = text

    declared_images = {}
    for rec in probe.get("image_fidelity", []):
        if rec.get("found"):
            declared_images[rec["actual_path"]] = rec.get("declared_sha256") or ""

    rows = []
    items = []
    for group in ("elements", "axes", "series", "legend_entries", "points", "error_bars",
                  "significance", "scale_bars", "panels", "tables", "table_readings",
                  "unit_pairs", "captions", "claims", "inventory"):
        for item in spec.get(group, []) or []:
            if isinstance(item, dict):
                items.append((group, item))

    counts = {}
    for group, item in items:
        anchor = item.get("locator") or item.get("evidence_anchor") or {}
        if not anchor and group == "claims":
            anchor = {"source_id": item.get("source_id"), "kind": "body_sentence",
                      "anchor": item.get("evidence")}
        source_id = anchor.get("source_id") or item.get("source_id") or ""
        kind = anchor.get("kind") or item.get("anchor_kind") or ""
        quote = anchor.get("anchor") or anchor.get("quote") or ""
        row = {"group": group, "item_id": item.get("element_id") or item.get("claim_id")
               or item.get("table_id") or item.get("panel_id") or "?",
               "source_id": source_id, "anchor_kind": kind, "quote": quote[:quote_max]}

        if item.get("absence_check") or item.get("kind") == "unverifiable":
            probes = item.get("absence_check") or []
            result = check_absence_text(corpus, source_id, probes, policy)
            row["status"] = result["status"]
            row.update(result)
            row["tier"] = 5
        elif source_id and probe["source_kinds"].get(source_id) in RASTER_KINDS:
            sha_ok = False
            declared = declared_images.get(source_id)
            actual = next((m for m in probe["materials"] if m["path"] == source_id), None)
            if actual and declared:
                sha_ok = actual["sha256"].lower() == declared.lower()
            bbox_ok = valid_bbox(anchor.get("bbox") or item.get("bbox"))
            if actual and sha_ok and bbox_ok:
                row["status"] = "visual_anchored"
                row["tier"] = 1
                row["note_zh"] = "像素锚点：图像真实存在、sha256 与 scope 一致、包围盒有效；像素语义由数值一致性检查交叉复核。"
            else:
                row["status"] = "visual_unanchored"
                row["tier"] = 1
                reasons = []
                if not actual:
                    reasons.append("图像不在材料中")
                if actual and not declared:
                    reasons.append("scope 未声明该图 sha256")
                if actual and declared and actual["sha256"].lower() != declared.lower():
                    reasons.append("sha256 与 scope 不一致")
                if not bbox_ok:
                    reasons.append("缺少有效归一化包围盒")
                row["reason_zh"] = "；".join(reasons)
            row["image_present"] = bool(actual)
            row["sha256_match"] = sha_ok
            row["bbox_valid"] = bbox_ok
        else:
            if not quote or len(normalize(quote)) < quote_min:
                row["status"] = "not_found"
                row["tier"] = 5
                row["reason_zh"] = f"引文缺失或短于 {quote_min} 字符"
            else:
                offset = find_offset(corpus.get(source_id, ""), quote)
                if offset is not None:
                    row["status"] = "verified"
                    row["offset"] = offset
                else:
                    hit_elsewhere = [rel for rel, text in corpus.items()
                                     if rel != source_id and find_offset(text, quote) is not None]
                    if hit_elsewhere:
                        row["status"] = "misplaced"
                        row["found_in"] = hit_elsewhere
                    else:
                        row["status"] = "not_found"
                row["tier"] = classify_tier(kind, probe["source_kinds"].get(source_id, "other"),
                                            source_id)
        rows.append(row)
        counts[row["status"]] = counts.get(row["status"], 0) + 1

    summary = {
        "schema": "figure-interpretation-evidence/v1",
        "policy_schema": policy["schema_version"],
        "policy_sha256": hashlib.sha256((skill_root / POLICY_REL).read_bytes()).hexdigest(),
        "spec": str(args.spec),
        "probe": str(args.probe),
        "rows": rows,
        "counts": counts,
        "verified_total": sum(1 for r in rows if r["status"] in ("verified", "visual_anchored")),
        "capped": [r["item_id"] for r in rows if r["status"] in ("not_found", "misplaced", "visual_unanchored")],
        "elapsed_ms": round((time.time() - t0) * 1000, 2),
        "advisory": True,
        "exit_policy": "always 0; a failed anchor caps ONE row at pending_recheck, it blocks nothing",
    }
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out:
        pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.out).write_text(text + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps({"ok": True, "rows": len(rows), "counts": counts,
                          "capped": len(summary["capped"]), "out": args.out,
                          "elapsed_ms": summary["elapsed_ms"]}, ensure_ascii=False))
    else:
        print(f"evidence_check: {len(rows)} anchors -> {counts} ({summary['elapsed_ms']} ms)")
    return 0


def check_absence_text(corpus: dict, source_id: str, probes, policy) -> dict:
    text = corpus.get(source_id, "")
    if not probes:
        return {"status": "absence_unverifiable", "probes": [],
                "reason_zh": "未提供 absence_check 探针清单，无法复核“未报告”判断"}
    results = []
    hits_total = 0
    for entry in probes:
        if isinstance(entry, str):
            pid, pattern = entry, policy["absence_probe_library"].get(entry, [])
            patterns = pattern if isinstance(pattern, list) else [pattern]
        else:
            pid = entry.get("id") or entry.get("probe") or "?"
            pat = entry.get("regex") or entry.get("pattern")
            patterns = [pat] if pat else policy["absence_probe_library"].get(pid, [])
        hits = 0
        for pattern in patterns:
            try:
                hits += len(re.findall(pattern, text))
            except re.error:
                results.append({"probe": pid, "regex": pattern, "status": "invalid_regex"})
        results.append({"probe": pid, "patterns": patterns, "hits": hits})
        hits_total += hits
    return {"status": "absence_recorded", "probes": results, "probe_hits_total": hits_total,
            "source_text_available": bool(text)}


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"ok": False, "advisory": True,
                          "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        raise SystemExit(0)
