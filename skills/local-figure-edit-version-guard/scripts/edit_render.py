#!/usr/bin/env python3
"""edit_render — deterministic LOCAL figure edit renderer (G03).

Reads the plan produced by ``edit_guard.py plan`` and writes the edited figure
declared by the case output_contract, touching ONLY pixels inside the declared
target regions (and never pixels inside a declared protect region).  It is the
bundled default executor for the declared ``figure.png`` artefact; an external
image model may still be used instead when available.

Supported deterministic edits (from the plan's edit list):

* ``colour`` / ``color`` (and ``material`` / ``shape`` when a destination colour
  is given): replace the source object colour inside the target region with the
  declared destination colour (``to_rgb`` or ``to`` hex); the source colour is
  ``from_rgb`` / ``from`` hex, or the dominant colour inside the target region.
* ``asset_replace``: copy the declared replacement asset (for example
  ``reference.png``) into the target region. An asset declared as a patch, or matching the box in pixels, is fitted whole;
  a differently-sized full-canvas reference is aligned by the target's
  normalised box.

All paths are resolved relative to the plan's base image directory when needed.
The tool is advisory: it always exits 0 and reports honestly what it applied.

  python3 scripts/edit_render.py --plan /app/work/plan.json --out /app/output/figure.png --json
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

MATCH_TOLERANCE = 32


def read_json(path):
    p = pathlib.Path(path)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def to_rgb(value):
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        try:
            return tuple(max(0, min(255, int(round(float(v))))) for v in value[:3])
        except (TypeError, ValueError):
            return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    low = text.lower()
    if low.startswith("rgb(") and low.endswith(")"):
        parts = low[4:-1].split(",")
        if len(parts) == 3:
            try:
                return tuple(max(0, min(255, int(round(float(v))))) for v in parts)
            except ValueError:
                return None
    if text.startswith("#"):
        text = text[1:]
    if len(text) == 3 and all(c in "0123456789abcdefABCDEF" for c in text):
        text = "".join(c * 2 for c in text)
    if len(text) == 6 and all(c in "0123456789abcdefABCDEF" for c in text):
        try:
            return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
        except ValueError:
            return None
    return None


def region_mask(region, width, height) -> bytearray:
    mask = bytearray(width * height)
    if not isinstance(region, dict):
        return mask
    kind = region.get("region_kind") or region.get("kind") or "rect"
    geom = region.get("region_px")
    if kind == "rect":
        rect = geom
        if not isinstance(rect, (list, tuple)) or len(rect) != 4:
            coord = region.get("coord")
            if not isinstance(coord, (list, tuple)) or len(coord) != 4:
                return mask
            rect = pngkit.norm_to_px(coord, width, height)
        x0, y0, x1, y1 = (int(v) for v in rect)
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(width, x1), min(height, y1)
        if x1 <= x0 or y1 <= y0:
            return mask
        row_bytes = b"\x01" * (x1 - x0)
        for y in range(y0, y1):
            start = y * width + x0
            mask[start:start + (x1 - x0)] = row_bytes
        return mask
    if kind == "polygon":
        pts = geom
        if not isinstance(pts, (list, tuple)) or len(pts) < 3:
            points = region.get("points") or []
            pts = [list(pngkit.norm_point(p, width, height)) for p in points]
        if not isinstance(pts, (list, tuple)) or len(pts) < 3:
            return mask
        ys = [p[1] for p in pts]
        y0, y1 = max(0, int(min(ys))), min(height, int(max(ys)) + 1)
        for y in range(y0, y1):
            yc = y + 0.5
            xs = []
            n = len(pts)
            for k in range(n):
                ax, ay = pts[k]
                bx, by = pts[(k + 1) % n]
                if (ay <= yc < by) or (by <= yc < ay):
                    t = (yc - ay) / (by - ay) if by != ay else 0.0
                    xs.append(ax + t * (bx - ax))
            xs.sort()
            row = y * width
            for k in range(0, len(xs) - 1, 2):
                xa = max(0, int(round(xs[k])))
                xb = min(width, int(round(xs[k + 1])))
                if xb > xa:
                    mask[row + xa:row + xb] = b"\x01" * (xb - xa)
        return mask
    return mask


def mask_bbox(mask, width, height):
    x0, y0, x1, y1 = width, height, -1, -1
    for y in range(height):
        row = y * width
        for x in range(width):
            if mask[row + x]:
                if x < x0:
                    x0 = x
                if y < y0:
                    y0 = y
                if x > x1:
                    x1 = x
                if y > y1:
                    y1 = y
    if x1 < x0:
        return None
    return x0, y0, x1 + 1, y1 + 1


def dominant_rgb(pix, mask, width):
    counts = {}
    for i in range(len(mask)):
        if not mask[i]:
            continue
        j = 4 * i
        key = (pix[j], pix[j + 1], pix[j + 2])
        counts[key] = counts.get(key, 0) + 1
    if not counts:
        return None
    best = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[0]
    return best[0]


def resolve_asset(plan, edit, base_dir):
    raw = None
    for key in ("asset", "asset_path", "replace_asset", "source_asset", "source"):
        if isinstance(edit, dict) and edit.get(key):
            raw = edit.get(key)
            break
    if raw is None:
        raw = plan.get("replace_asset")
    if isinstance(raw, dict):
        for key in ("path", "file", "source", "src", "filename", "value"):
            if raw.get(key):
                raw = raw.get(key)
                break
    if not isinstance(raw, str) or not raw.strip():
        if str(edit.get("kind", "")).lower() == "asset_replace":
            raw = "reference.png"
        else:
            return None
    candidate_names = [raw.strip()]
    candidates = []
    for name in candidate_names:
        path = pathlib.Path(name)
        if path.is_absolute():
            candidates.append(path)
        else:
            candidates.extend([
                pathlib.Path(name),
                base_dir / name,
                base_dir.parent / name,
                base_dir / path.name,
                base_dir.parent / path.name,
            ])
    for path in candidates:
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


def apply_colour(pix, target_mask, protect_mask, width, height, edit):
    dest = to_rgb(edit.get("to_rgb")) or to_rgb(edit.get("to"))
    if dest is None:
        return 0, "no destination colour (to_rgb/to)"
    allowed = bytearray(width * height)
    for i in range(width * height):
        if target_mask[i] and not protect_mask[i]:
            allowed[i] = 1
    src = to_rgb(edit.get("from_rgb")) or to_rgb(edit.get("from"))
    if src is None:
        src = dominant_rgb(pix, allowed, width)
    changed = 0
    for i in range(width * height):
        if not allowed[i]:
            continue
        j = 4 * i
        cur = (pix[j], pix[j + 1], pix[j + 2])
        if src is not None:
            delta = max(abs(cur[0] - src[0]), abs(cur[1] - src[1]), abs(cur[2] - src[2]))
            if delta > MATCH_TOLERANCE:
                continue
        if cur == dest:
            continue
        pix[j], pix[j + 1], pix[j + 2] = dest
        changed += 1
    return changed, None


def apply_asset(pix, base_w, base_h, target, target_mask, protect_mask, width, height, asset_path, layout="auto"):
    try:
        aw, ah, apix = pngkit.read_png(asset_path)
    except pngkit.RasterError as exc:
        return 0, "replacement asset unreadable: %s" % exc
    if aw <= 0 or ah <= 0:
        return 0, "replacement asset has empty dimensions"
    bbox = mask_bbox(target_mask, width, height)
    if bbox is None:
        return 0, "target region is empty"
    tx0, ty0, tx1, ty1 = bbox
    tw = max(1, tx1 - tx0)
    th = max(1, ty1 - ty0)
    if layout not in ('auto', 'canvas', 'patch'):
        return 0, 'asset_layout must be auto, canvas or patch'
    if layout=='patch' or (layout=='auto' and (aw,ah)==(tw,th)):
        sx0, sy0, sx1, sy1 = 0, 0, aw, ah
    elif (aw, ah) == (base_w, base_h):
        sx0, sy0, sx1, sy1 = tx0, ty0, tx1, ty1
    else:
        coord = target.get("coord") if isinstance(target, dict) else None
        # A scaled canvas can have the same aspect ratio as the target.
        if isinstance(coord, (list, tuple)) and len(coord) == 4:
            sx0, sy0, sx1, sy1 = pngkit.norm_to_px(coord, aw, ah)
        else:
            sx0 = int(round(tx0 / float(base_w) * aw))
            sy0 = int(round(ty0 / float(base_h) * ah))
            sx1 = max(sx0 + 1, int(round(tx1 / float(base_w) * aw)))
            sy1 = max(sy0 + 1, int(round(ty1 / float(base_h) * ah)))
    sw = max(1, sx1 - sx0)
    sh = max(1, sy1 - sy0)
    changed = 0
    for y in range(ty0, ty1):
        sy = sy0 + min(sh - 1, int((y - ty0) * sh / th))
        sy = max(0, min(ah - 1, sy))
        for x in range(tx0, tx1):
            i = y * width + x
            if not target_mask[i] or protect_mask[i]:
                continue
            sx = sx0 + min(sw - 1, int((x - tx0) * sw / tw))
            sx = max(0, min(aw - 1, sx))
            sj = 4 * (sy * aw + sx)
            j = 4 * i
            cur = (pix[j], pix[j + 1], pix[j + 2])
            new = (apix[sj], apix[sj + 1], apix[sj + 2])
            if cur == new:
                continue
            pix[j], pix[j + 1], pix[j + 2] = new
            changed += 1
    return changed, None


def pick_targets(plan, edit):
    targets = plan.get("targets") or []
    if not targets:
        return []
    idx = edit.get("region_index")
    if isinstance(idx, str) and idx.strip().isdigit():
        idx = int(idx.strip())
    if isinstance(idx, int) and 0 <= idx < len(targets):
        return [targets[idx]]
    keys = []
    for key in ("object_id", "object"):
        value = edit.get(key)
        if isinstance(value, str) and value.strip():
            keys.append(value.strip())
    if keys:
        matched = []
        for target in targets:
            labels = [str(target.get(k) or "").strip() for k in ("label", "object", "object_id")]
            if any(key == label or key in label or label in key for key in keys for label in labels if label):
                matched.append(target)
        if matched:
            return matched
    if len(targets) == 1:
        return targets[:]
    return []


def render(plan, out_path):
    report = {"cmd": "render", "out": str(out_path), "applied": [], "skipped": [],
              "changed_pixels": 0, "base_version": None, "base_file": None}
    if not isinstance(plan, dict):
        report["error"] = "plan.json missing or unparsable"
        return report
    base = plan.get("base") or {}
    report["base_version"] = base.get("version_id")
    report["base_file"] = base.get("path") or base.get("file")
    base_path = pathlib.Path(base.get("path") or "")
    if not base_path.is_file():
        report["error"] = "base raster not found: %s" % base.get("path")
        return report
    try:
        width, height, base_pix = pngkit.read_png(base_path)
    except pngkit.RasterError as exc:
        report["error"] = "base raster unsupported: %s" % exc
        return report
    pix = bytearray(base_pix)
    protect_mask = bytearray(width * height)
    for region in plan.get("protects") or []:
        pm = region_mask(region, width, height)
        for i in range(width * height):
            if pm[i]:
                protect_mask[i] = 1
    base_dir = base_path.parent
    for edit in plan.get("edits") or []:
        if not isinstance(edit, dict):
            continue
        kind = str(edit.get("kind") or "").lower()
        chosen = pick_targets(plan, edit)
        if not chosen:
            report["skipped"].append({"edit_id": edit.get("edit_id"), "reason": "no matching target region"})
            continue
        if kind in ("text_scope_out",):
            report["skipped"].append({"edit_id": edit.get("edit_id"), "reason": "out of scope for G03"})
            continue
        for target in chosen:
            target_mask = region_mask(target, width, height)
            if kind == "asset_replace":
                asset_path = resolve_asset(plan, edit, base_dir)
                if asset_path is None:
                    report["skipped"].append({"edit_id": edit.get("edit_id"),
                                              "reason": "replacement asset not found"})
                    continue
                changed, reason = apply_asset(pix, width, height, target, target_mask, protect_mask,
                                              width, height, asset_path, edit.get("asset_layout", "auto"))
                if reason:
                    report["skipped"].append({"edit_id": edit.get("edit_id"), "reason": reason})
                else:
                    report["applied"].append({"edit_id": edit.get("edit_id"), "kind": kind,
                                              "target": target.get("label") or target.get("kind"),
                                              "asset": str(asset_path), "changed_pixels": changed})
                continue
            if kind in ("colour", "color", "material", "shape") or to_rgb(edit.get("to_rgb")) or to_rgb(edit.get("to")):
                changed, reason = apply_colour(pix, target_mask, protect_mask, width, height, edit)
                if reason:
                    report["skipped"].append({"edit_id": edit.get("edit_id"), "reason": reason})
                else:
                    report["applied"].append({"edit_id": edit.get("edit_id"), "kind": kind,
                                              "target": target.get("label") or target.get("kind"),
                                              "changed_pixels": changed})
            else:
                report["skipped"].append({"edit_id": edit.get("edit_id"),
                                          "reason": "edit kind has no deterministic renderer"})
    _mask, changed_count, bbox = pngkit.diff_masks(base_pix, pix, width, height, 0)
    report["changed_pixels"] = changed_count
    report["changed_bbox"] = list(bbox) if bbox else None
    report["size"] = [width, height]
    out = pathlib.Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    pngkit.write_png(out, width, height, pix)
    report["written_bytes"] = out.stat().st_size
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic local figure edit renderer (advisory, exit 0).")
    ap.add_argument("--plan", default="/app/work/plan.json")
    ap.add_argument("--out", default="/app/output/figure.png")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        plan = read_json(args.plan)
        report = render(plan, args.out)
    except Exception as exc:  # noqa: BLE001 - advisory layer
        report = {"cmd": "render", "out": str(args.out), "applied": [], "skipped": [],
                  "error": "%s: %s" % (type(exc).__name__, exc)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
