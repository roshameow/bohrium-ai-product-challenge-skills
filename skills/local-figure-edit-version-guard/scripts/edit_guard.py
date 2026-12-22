#!/usr/bin/env python3
"""edit_guard — version-protected orchestration for a LOCAL figure edit (G03).

Subcommands (all ADVISORY: every path returns exit code 0, none can refuse a
legal task):

  inventory  register /input (files, sha256, dimensions, case contract, versions)
  plan       resolve the base version, normalise target/protect regions, emit
             plan.json + prompt.md + an optional highlighted overlay PNG
  commit     append an immutable entry to the version ledger (+ byte backup)
  rollback   restore a ledger version to a target path, always with a reason
  finalize   assemble /app/output/result.json against the case output_contract
  check      read the finished result back against the published rules

Thresholds, statuses, severities and budgets come from
`resources/edit-policy.json` (the single constant source).
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import pathlib
import re as _re
import shutil

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT / "scripts"))

import pngkit  # noqa: E402

_FALLBACK_POLICY = {
    "limits": {"channel_abs_tolerance": 8, "changed_frac_min": 0.005,
               "protect_identity_min_ratio": 0.99, "untouched_identity_min_ratio": 0.995,
               "bbox_growth_max_frac": 0.02, "object_count_tolerance": 0,
               "dimension_mismatch_tolerance_px": 0, "compare_gap_px": 6,
               "inherited_region_min_ratio": 0.90},
    "output_contract": {"status_values": ["answered", "partial", "not_applied", "input_error"],
                        "edit_verdict_values": ["clean", "review"],
                        "required_meta": ["case_id"],
                        "default_fields": [
                            {"name": "figure", "type": "path", "value": "figure.png"},
                            {"name": "comparison", "type": "path", "value": "before_after.png"},
                            {"name": "changes", "type": "path", "value": "changes.md"}]},
    "package_limits": {"max_files": 50, "max_file_bytes": 500000, "max_total_bytes": 2000000},
}


def policy():
    try:
        return json.loads((PKG_ROOT / "resources" / "edit-policy.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - advisory layer must survive a missing policy
        return dict(_FALLBACK_POLICY)


def limits():
    pol = policy()
    merged = dict(_FALLBACK_POLICY["limits"])
    merged.update(pol.get("limits", {}))
    merged.update({k: v for k, v in pol.get("limits_extra", {}).items()})
    return merged


def out_status_values():
    pol = policy()
    return pol.get("output_contract", {}).get("status_values",
                                             _FALLBACK_POLICY["output_contract"]["status_values"])


# --------------------------------------------------------------------- small helpers
def sha256_bytes(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def sha256_file(path) -> str:
    p = pathlib.Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else ""


def read_json(path):
    p = pathlib.Path(path)
    if not p.exists():
        return None, "absent"
    try:
        return json.loads(p.read_text(encoding="utf-8")), "ok"
    except Exception as exc:  # noqa: BLE001
        return None, "unparsable:%s" % type(exc).__name__


def write_json(path, payload):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                 encoding="utf-8")
    return p


def basis(field, value, limit):
    """Every decision carries an attributed basis: field / offending value / limit."""
    return {"field": field, "offending_value": value, "limit": limit}


def classify(path) -> str:
    fmt = pngkit.sniff_format(path)
    if fmt in ("png", "jpeg", "gif", "bmp", "tiff"):
        return "raster"
    if fmt == "svg":
        return "vector"
    if fmt == "pdf":
        return "pdf"
    name = pathlib.Path(path).name.lower()
    if name.endswith(".json"):
        return "json"
    if name.endswith(".md") or name.endswith(".txt"):
        return "text"
    return "other"


PATH_KEYS = ("file", "path", "filename", "src", "source_filename")
ID_KEYS = ("version_id", "id", "version", "name", "tag", "label", "key")
SHA_KEYS = ("sha256", "hash", "digest", "checksum", "sha")
CONFIRM_KEYS = ("confirmed", "approved", "is_confirmed", "current", "locked")
ROUND_KEYS = ("round", "index", "step", "seq", "order", "stage")
BASE_REQUEST_KEYS = ("base_version", "base", "base_id", "current_version", "required_base",
                     "selected_version", "use_version", "底图", "底图版本")


def _first(d, keys, default=None):
    for k in keys:
        if isinstance(d, dict) and k in d and d[k] not in (None, ""):
            return d[k]
    return default


def normalize_version_entry(entry, fallback_id):
    if isinstance(entry, str):
        entry = {"file": entry}
    if not isinstance(entry, dict):
        return None
    e = {
        "version_id": str(_first(entry, ID_KEYS, fallback_id)),
        "file": _first(entry, PATH_KEYS),
        "sha256": _first(entry, SHA_KEYS),
        "confirmed": bool(_first(entry, CONFIRM_KEYS, False)) or None,
        "round": _first(entry, ROUND_KEYS),
        "note": entry.get("note") or entry.get("description") or entry.get("comment"),
    }
    if isinstance(e["sha256"], str):
        e["sha256"] = e["sha256"].strip().lower()
        if not _re.fullmatch(r"[0-9a-f]{64}", e["sha256"]):
            e["sha256"] = None if len(e["sha256"]) == 0 else e["sha256"]
    try:
        e["round"] = int(e["round"]) if e["round"] is not None else None
    except (TypeError, ValueError):
        e["round"] = None
    return e


def parse_versions(data):
    """Tolerant parse of versions.json. Returns (entries, requested_base, form)."""
    if data is None:
        return [], None, "absent"
    if isinstance(data, list):
        entries = data
        form, requested = "list", None
    elif isinstance(data, dict):
        requested = _first(data, BASE_REQUEST_KEYS)
        entries = None
        for key in ("versions", "items", "entries", "list", "revisions", "history"):
            if isinstance(data.get(key), list):
                entries = data[key]
                form = "dict:%s" % key
                break
        if entries is None and data.get("rounds") and isinstance(data["rounds"], list):
            entries, form = data["rounds"], "dict:rounds"
            if requested is None and data["rounds"]:
                requested = _first(data["rounds"][-1], BASE_REQUEST_KEYS)
        if entries is None:
            reviews = data.get("files")
            if isinstance(reviews, list):
                entries, form = reviews, "dict:files"
        if entries is None:
            plain = {k: v for k, v in data.items()
                     if k not in BASE_REQUEST_KEYS and isinstance(v, (str, dict))}
            if plain:
                entries = [dict(v, version_id=k) if isinstance(v, dict) else {"file": v, "version_id": k}
                           for k, v in plain.items()]
                form = "dict:flat"
            else:
                entries, form = [], "dict:empty"
    else:
        return [], None, "unstructured"
    out = []
    for i, entry in enumerate(entries or []):
        norm = normalize_version_entry(entry, "v%d" % i)
        if norm:
            out.append(norm)
    return out, requested, form


def select_base(entries, requested, input_dir, files, spec_base):
    """Deterministic base-version selection with an attributed basis."""
    by_id = {}
    for e in entries:
        by_id.setdefault(str(e["version_id"]), e)
        if e.get("file"):
            by_id.setdefault(str(e["file"]), e)

    wanted = spec_base or requested
    if wanted is not None:
        match = by_id.get(str(wanted))
        if match:
            return (match, basis("base_version", str(wanted),
                                 "declared base must exist in versions.json"),
                    "declared")
        for e in entries:
            fname = str(e.get("file") or "")
            if fname and (str(wanted) in fname or fname.endswith(str(wanted))):
                return (e, basis("base_version", str(wanted), "declared base matched by filename"),
                        "declared-by-file")
        return (None, basis("base_version", str(wanted),
                            "declared base not found in versions.json"), "declared-unknown")

    confirmed = [e for e in entries if e.get("confirmed")]
    pool = confirmed or entries
    if pool:
        ranked = sorted(pool, key=lambda e: (e["round"] if e["round"] is not None else -1,
                                             str(e["version_id"])))
        chosen = ranked[-1]
        rule = ("newest confirmed entry" if confirmed else "newest entry (no confirmed flag present)")
        return (chosen, basis("versions.confirmed", chosen["version_id"], rule),
                "auto-confirmed" if confirmed else "auto-newest")

    rasters = sorted((f for f in files if f["kind"] == "raster"),
                     key=lambda f: (-f["bytes"], f["rel"]))
    if rasters:
        top = rasters[0]
        return ({"version_id": "auto:largest-raster", "file": top["rel"],
                 "sha256": top["sha256"], "confirmed": None, "round": None,
                 "note": "no versions.json: largest raster chosen deterministically"},
                basis("versions.json", "absent",
                      "largest-by-bytes then lexicographic"),
                "fallback-largest-raster")
    return (None, basis("versions.json", "absent", "no raster in input"), "none")


# --------------------------------------------------------------------- inventory
CONTRACT_KEYS = ("output_contract", "outputs", "deliverables", "expected_outputs",
                 "required_outputs")


def normalize_contract(case):
    if not isinstance(case, dict):
        return list(policy().get("output_contract", {}).get("default_fields", [])), "default"
    contract = None
    for key in CONTRACT_KEYS:
        if key in case:
            contract = case[key]
            break
    if contract is None:
        return list(policy().get("output_contract", {}).get("default_fields", [])), "default"
    fields = []
    if isinstance(contract, dict):
        for name, spec in sorted(contract.items()):
            if isinstance(spec, dict):
                fields.append({"name": name, "type": spec.get("type", "path"),
                               "required": bool(spec.get("required", False)),
                               "value": spec.get("value", spec.get("path"))})
            else:
                fields.append({"name": name, "type": "path", "required": True, "value": spec})
        return fields, "case:dict"
    if isinstance(contract, list):
        for spec in contract:
            if isinstance(spec, dict):
                fields.append({"name": spec.get("name") or spec.get("field") or spec.get("id"),
                               "type": spec.get("type", "path"),
                               "required": bool(spec.get("required", True)),
                               "value": spec.get("value", spec.get("path"))})
            elif isinstance(spec, str):
                fields.append({"name": spec, "type": "path", "required": True, "value": None})
        return [f for f in fields if f["name"]], "case:list"
    return list(policy().get("output_contract", {}).get("default_fields", [])), "default"


def cmd_inventory(args):
    input_dir = pathlib.Path(args.input_dir)
    findings, uncertainties = [], []
    files = []
    if input_dir.is_dir():
        for path in sorted(p for p in input_dir.rglob("*") if p.is_file()):
            rel = path.relative_to(input_dir).as_posix()
            entry = {"rel": rel, "path": str(path), "bytes": path.stat().st_size,
                     "sha256": sha256_file(path), "kind": classify(path)}
            if entry["kind"] == "raster":
                dims = pngkit.read_dimensions(path)
                entry["width"], entry["height"] = (dims if dims else (None, None))
                entry["format"] = pngkit.sniff_format(path)
            files.append(entry)
    else:
        uncertainties.append({"id": "U-input-dir", "reason_zh": "输入目录不存在或不可读",
                              "basis": basis("input_dir", str(input_dir), "directory must exist")})

    case, case_state = read_json(args.case) if args.case else (None, "not_requested")
    contract, contract_form = normalize_contract(case)
    if case_state not in ("ok", "not_requested"):
        uncertainties.append({"id": "U-case", "reason_zh": "case.json 缺失或不可解析",
                              "basis": basis("case.json", case_state, "must parse as JSON")})

    versions_path = input_dir / "versions.json"
    vdata, vstate = read_json(versions_path)
    entries, requested, form = parse_versions(vdata)
    if vstate != "ok":
        uncertainties.append({"id": "U-versions", "reason_zh": "versions.json 缺失或不可解析",
                              "basis": basis("versions.json", vstate, "must parse as JSON")})

    scope, scope_state = read_json(input_dir / "capability_scope.json")
    if scope_state == "unparsable":  # noqa: SIM108
        uncertainties.append({"id": "U-scope", "reason_zh": "capability_scope.json 不可解析",
                              "basis": basis("capability_scope.json", scope_state, "must parse as JSON")})
    for f in files:
        if f["kind"] == "unknown":
            findings.append({"check_id": "V01", "field": "input_files.%s" % f["rel"],
                             "offending_value": f["kind"], "limit": "known text/raster type",
                             "severity": "S3", "message_zh": "文件类型无法识别"})

    payload = {
        "schema": "local-figure-edit-inventory/v1",
        "case_id": (case or {}).get("case_id") if isinstance(case, dict) else None,
        "case_path": str(args.case) if args.case else None,
        "case_state": case_state,
        "task_md_present": (input_dir / "task.md").exists(),
        "output_contract": contract,
        "output_contract_form": contract_form,
        "output_root": (case or {}).get("output_root") if isinstance(case, dict) else None,
        "files": files,
        "versions": {"present": vstate == "ok", "path": str(versions_path), "state": vstate,
                     "form": form, "requested_base": requested, "entries": entries,
                     "sha256": sha256_file(versions_path)},
        "capability_scope": scope,
        "capability_scope_state": scope_state,
        "policy_sha256": sha256_file(PKG_ROOT / "resources" / "edit-policy.json"),
        "findings": findings,
        "uncertainties": uncertainties,
        "case_json": case if isinstance(case, dict) else None,
    }
    write_json(args.out, payload)
    print(json.dumps({"cmd": "inventory", "out": str(args.out), "files": len(files),
                      "versions_entries": len(entries), "contract_fields": len(contract),
                      "findings": len(findings), "uncertainties": len(uncertainties)},
                     ensure_ascii=False))
    return 0


def normalize_region(region, limit_map):
    """Normalise a target/protect region declaration; records validation issues."""
    issues = []
    if not isinstance(region, dict):
        return None, [basis("region", region, "region must be an object")]
    kind = (region.get("kind") or "").lower()
    if kind in ("", "rect", "bbox", "box", "rectangle"):
        coord = region.get("coord") or region.get("rect") or region.get("bbox")
        if not isinstance(coord, (list, tuple)) or len(coord) != 4:
            return None, [basis("region.coord", coord, "rect needs [x0,y0,x1,y1] normalised")]
        try:
            vals = [float(v) for v in coord]
        except (TypeError, ValueError):
            return None, [basis("region.coord", coord, "coordinates must be numeric")]
        for v in vals:
            if v < limit_map["region_coord_min"] or v > limit_map["region_coord_max"]:
                issues.append(basis("region.coord", v,
                                    "[%.2f, %.2f]" % (limit_map["region_coord_min"],
                                                      limit_map["region_coord_max"])))
        if vals[0] >= vals[2] or vals[1] >= vals[3]:
            issues.append(basis("region.coord", vals, "x0<x1 and y0<y1 required"))
        return {"kind": "rect", "coord": vals, "label": region.get("label"),
                "object": region.get("object")}, issues
    if kind in ("polygon", "poly"):
        pts = region.get("points") or region.get("polygon")
        if not isinstance(pts, (list, tuple)) or len(pts) < 3:
            return None, [basis("region.points", pts, "polygon needs >=3 points")]
        out = []
        for pt in pts:
            try:
                x, y = float(pt[0]), float(pt[1])
            except (TypeError, ValueError, IndexError):
                return None, [basis("region.points", pt, "each point is [x,y] normalised")]
            out.append([x, y])
        return {"kind": "polygon", "points": out, "label": region.get("label"),
                "object": region.get("object")}, issues
    if kind in ("object_id", "object", "id"):
        coord = region.get("coord") or region.get("bbox")
        base = {"kind": "object_id", "object": region.get("object") or region.get("object_id"),
                "label": region.get("label")}
        if isinstance(coord, (list, tuple)) and len(coord) == 4:
            base["coord"] = [float(v) for v in coord]
        elif coord is None:
            issues.append(basis("region.coord", None,
                                "object_id without bbox cannot be pixel-verified (V05)"))
        return base, issues
    return None, [basis("region.kind", kind, "rect|polygon|object_id")]


def region_px(region, width, height):
    if region["kind"] == "rect":
        return "rect", pngkit.norm_to_px(region["coord"], width, height)
    if region["kind"] == "polygon":
        pts = [pngkit.norm_to_px([p[0], p[1], p[0], p[1]], width, height)[:2] for p in region["points"]]
        return "polygon", pts
    coord = region.get("coord")
    if coord:
        return "rect", pngkit.norm_to_px(coord, width, height)
    return "none", None


def cmd_plan(args):
    pol = policy()
    lm = limits()
    inv, inv_state = read_json(args.inventory) if args.inventory else (None, "absent")
    case, case_state = read_json(args.case) if args.case else (
        (inv or {}).get("case_json"), "from-inventory" if inv else "absent")
    if case is None and inv:
        case = inv.get("case_json")
    spec, spec_state = read_json(args.spec) if args.spec else (None, "absent")

    input_dir = pathlib.Path(args.input_dir)
    files = inv.get("files", []) if inv else []
    if not files and input_dir.is_dir():
        files = [{"rel": p.relative_to(input_dir).as_posix(), "path": str(p),
                  "bytes": p.stat().st_size, "sha256": sha256_file(p), "kind": classify(p)}
                 for p in sorted(q for q in input_dir.rglob("*") if q.is_file())]
    versions = (inv or {}).get("versions", {}) or {}
    entries = versions.get("entries") or []
    if not versions.get("present"):
        uncertainties0 = [{"id": "U-versions",
                           "reason_zh": "versions.json 缺失或不可解析，底图按确定性回退规则选择",
                           "basis": basis("versions.json", versions.get("state", "absent"),
                                          "must parse as JSON")}]
    else:
        uncertainties0 = []
    requested = versions.get("requested_base")
    if not entries:
        vdata, _ = read_json(input_dir / "versions.json")
        entries, requested, _form = parse_versions(vdata)

    spec = spec if isinstance(spec, dict) else {}
    uncertainties = list(uncertainties0)
    findings = []
    replace_asset, asset_uncertainties = normalize_replace_asset(
        spec.get("replace_asset") or spec.get("asset"), input_dir, files)
    uncertainties.extend(asset_uncertainties)

    selected, sel_basis, sel_rule = select_base(entries, requested, input_dir, files,
                                                spec.get("base_version") or spec.get("base"))
    if selected is None:
        uncertainties.append({"id": "U-base", "reason_zh": "无法确定本轮底图", "basis": sel_basis})

    base = dict(selected or {"version_id": None, "file": None, "sha256": None})
    if base.get("file"):
        candidate = pathlib.Path(base["file"])
        base["path"] = str(candidate if candidate.is_absolute() else (input_dir / base["file"]))
    else:
        base["path"] = None
    if base.get("path") and pathlib.Path(base["path"]).exists():
        computed = sha256_file(base["path"])
        declared = base.get("sha256")
        base["computed_sha256"] = computed
        if declared:
            base["fidelity"] = "match" if declared == computed else "mismatch"
        else:
            base["fidelity"] = "unverified"
            uncertainties.append({"id": "U-base-sha", "reason_zh": "底图缺少声明 sha256",
                                  "basis": basis("versions.sha256", None, "fidelity_required")})
        dims = pngkit.read_dimensions(base["path"])
        base["width"], base["height"] = (dims if dims else (None, None))
    else:
        base["fidelity"] = "unverified"
        base["width"] = base["height"] = None
        if base.get("file"):
            uncertainties.append({"id": "U-base-file", "reason_zh": "底图文件不在输入目录中",
                                  "basis": basis("base.file", base.get("file"), "file must exist")})

    targets, protects, inherits = [], [], []
    for i, region in enumerate(spec.get("targets") or spec.get("target") or []):
        norm, issues = normalize_region(region, lm)
        if norm is None:
            findings.append({"check_id": "V05", "field": "targets[%d]" % i,
                             "offending_value": region, "limit": "normalisable region",
                             "severity": "S1", "message_zh": "目标区域无法定位，记 pending_recheck"})
            for b in issues:
                findings.append({"check_id": "V05", "severity": "S1", "message_zh": "目标区域坐标不合法",
                                 "field": b["field"] + ".target",
                                 "offending_value": b["offending_value"], "limit": b["limit"]})
            continue
        for b in issues:
            findings.append({"check_id": "V05", "severity": "S1",
                             "field": "targets[%d].%s" % (i, b["field"]),
                             "offending_value": b["offending_value"], "limit": b["limit"],
                             "message_zh": "目标区域坐标不合法（已按边界裁剪，需人工确认）"})
        norm["locator"] = region.get("locator") or region.get("source") or spec.get("locator")
        targets.append(norm)
    for j, region in enumerate(spec.get("protect") or spec.get("protected") or []):
        norm, issues = normalize_region(region, lm)
        if norm is None:
            findings.append({"check_id": "V06", "field": "protect[%d]" % j,
                             "offending_value": region, "limit": "normalisable region",
                             "severity": "S1", "message_zh": "保护范围无法定位"})
            continue
        for b in issues:
            findings.append({"check_id": "V06", "severity": "S1",
                             "field": "protect[%d].%s" % (j, b["field"]),
                             "offending_value": b["offending_value"], "limit": b["limit"],
                             "message_zh": "保护区域坐标不合法（已按边界裁剪，需人工确认）"})
        norm["locator"] = region.get("locator") or region.get("source")
        protects.append(norm)
    for k, item in enumerate(spec.get("inherit") or spec.get("inherited") or []):
        if not isinstance(item, dict):
            continue
        region = item.get("region") or item.get("target") or item
        norm, _issues = normalize_region(region, lm)
        if norm is None:
            findings.append({"check_id": "V13", "field": "inherit[%d]" % k,
                             "offending_value": item, "limit": "normalisable region",
                             "severity": "S1", "message_zh": "需继承的已确认区域无法定位"})
            continue
        norm["round"] = item.get("round") or item.get("index")
        norm["edit_id"] = item.get("edit_id") or item.get("id")
        norm["confirmed"] = bool(item.get("confirmed", True))
        inherits.append(norm)

    if not targets:
        findings.append({"check_id": "V05", "field": "targets", "offending_value": None,
                         "limit": "at least one target region (target_required=true)",
                         "severity": "S1", "message_zh": "未声明目标区域"})
    if not protects:
        findings.append({"check_id": "V06", "field": "protect", "offending_value": None,
                         "limit": "at least one protect region (protect_required=true)",
                         "severity": "S1", "message_zh": "未声明保护范围"})

    edits = []
    for i, edit in enumerate(spec.get("edits") or spec.get("edit") or []):
        if not isinstance(edit, dict):
            continue
        edits.append({"edit_id": edit.get("edit_id") or edit.get("id") or "E%d" % (i + 1),
                      "kind": (edit.get("kind") or "unknown").lower(),
                      "object": edit.get("object") or edit.get("target_object"),
                      "from": edit.get("from"), "to": edit.get("to"),
                      "instruction": edit.get("instruction") or edit.get("change"),
                      "locator": edit.get("locator"),
                      "region_index": edit.get("region_index", i)})
    if not edits:
        findings.append({"check_id": "V09", "field": "edits", "offending_value": None,
                         "limit": "at least one named edit", "severity": "S2",
                         "message_zh": "未声明具体修改内容"})

    width = base.get("width") or 0
    height = base.get("height") or 0
    base_regions = []
    if width and height:
        for t in targets:
            kind, geom = region_px(t, width, height)
            t["region_kind"], t["region_px"] = kind, geom
        for p in protects:
            kind, geom = region_px(p, width, height)
            p["region_kind"], p["region_px"] = kind, geom
        base_regions = [t.get("region_px") for t in targets if t.get("region_kind") == "rect"]

    inherited_note = None
    if inherits and not any(h.get("round") not in (None, spec.get("round")) for h in inherits):
        inherited_note = "inherit 项未带 round 字段，无法判定其轮次顺序"
        uncertainties.append({"id": "U-inherit-order", "reason_zh": inherited_note,
                              "basis": basis("inherit.round", None, "round recommended")})

    prompt = build_prompt(case, spec, base, edits, targets, protects, inherits, pol,
                          replace_asset)
    plan = {
        "schema": "local-figure-edit-plan/v1",
        "case_id": (case or {}).get("case_id") or spec.get("case_id"),
        "round": spec.get("round"),
        "base": base,
        "base_selection_basis": sel_basis,
        "base_selection_rule": sel_rule,
        "targets": targets,
        "protects": protects,
        "inherits": inherits,
        "edits": edits,
        "replace_asset": replace_asset,
        "output_contract": (inv or {}).get("output_contract") or normalize_contract(case)[0],
        "thresholds_used": {
            "channel_abs_tolerance": lm["channel_abs_tolerance"],
            "changed_frac_min": lm["changed_frac_min"],
            "protect_identity_min_ratio": lm["protect_identity_min_ratio"],
            "untouched_identity_min_ratio": lm["untouched_identity_min_ratio"],
            "bbox_growth_max_frac": lm["bbox_growth_max_frac"],
        },
        "prompt": prompt,
        "findings": findings,
        "uncertainties": uncertainties,
        "policy_sha256": sha256_file(PKG_ROOT / "resources" / "edit-policy.json"),
    }
    write_json(args.out, plan)
    if args.prompt_out:
        p = pathlib.Path(args.prompt_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(prompt, encoding="utf-8")
    if args.overlay and base.get("path") and pathlib.Path(base["path"]).exists():
        _write_overlay(base["path"], targets, protects, width, height, args.overlay)
    print(json.dumps({"cmd": "plan", "out": str(args.out), "base_version": base.get("version_id"),
                      "base_fidelity": base.get("fidelity"), "targets": len(targets),
                      "protects": len(protects), "inherits": len(inherits),
                      "rule": sel_rule, "base_selection_rule": sel_rule,
                      "findings": len(findings),
                      "overlay": args.overlay}, ensure_ascii=False))
    return 0


def normalize_replace_asset(raw, input_dir, files):
    """Resolve a supplied replacement asset (题面: 必要时随附替换素材).

    Additive and advisory: records the declared path, the sha256 recomputed from
    the REAL bytes, the declared sha256, fidelity (match / mismatch / unverified /
    absent) and the byte size. Missing files or mismatching hashes become
    uncertainties with an attributed basis; it never refuses or exits non-zero.
    """
    if not raw:
        return None, []
    uncertainties = []
    if isinstance(raw, str):
        rec = {"path": raw}
    elif isinstance(raw, dict):
        rec = dict(raw)
        if not rec.get("path"):
            rec["path"] = rec.get("file") or rec.get("rel") or rec.get("name")
    else:
        rec = {"path": None, "raw_value": raw}
    path_str = rec.get("path")
    declared = rec.get("sha256") or rec.get("declared_sha256")
    rec["declared_sha256"] = declared
    resolved = None
    if path_str:
        cand = pathlib.Path(str(path_str))
        if not cand.is_absolute():
            cand = pathlib.Path(input_dir) / str(path_str)
        if cand.is_file():
            resolved = cand
        else:
            base_name = pathlib.Path(str(path_str)).name
            for f in files or []:
                rel = f.get("rel") or ""
                if rel == path_str or pathlib.Path(rel).name == base_name:
                    cand2 = pathlib.Path(f.get("path") or "")
                    if cand2.is_file():
                        resolved = cand2
                    break
    if resolved is not None:
        data = resolved.read_bytes()
        rec["exists"] = True
        rec["bytes"] = len(data)
        rec["computed_sha256"] = sha256_bytes(data)
        if declared:
            rec["fidelity"] = "match" if declared == rec["computed_sha256"] else "mismatch"
        else:
            rec["fidelity"] = "unverified"
    else:
        rec["exists"] = False
        rec["bytes"] = None
        rec["computed_sha256"] = None
        rec["fidelity"] = "absent"
        uncertainties.append({"id": "U-asset-file",
                              "reason_zh": "声明了替换素材但输入目录中没有可读的该文件",
                              "basis": basis("replace_asset.path", path_str,
                                             "file must exist in input dir")})
    if rec.get("fidelity") == "mismatch":
        uncertainties.append({"id": "U-asset-sha",
                              "reason_zh": "替换素材实际字节 sha256 与声明不一致",
                              "basis": basis("replace_asset.sha256", declared,
                                             rec.get("computed_sha256"))})
    return rec, uncertainties


def build_prompt(case, spec, base, edits, targets, protects, inherits, pol,
                 replace_asset=None):
    title = (case or {}).get("title") or spec.get("title") or ""
    kind_map = {"colour": "颜色", "color": "颜色", "material": "材质", "shape": "形状",
                "asset_replace": "替换素材", "text_scope_out": "（超出本 Skill 范围）"}
    lines = [
        "# 局部修改指令（surgical local edit prompt）",
        "",
        "你是科研插图的局部修改执行者。**只改指定对象，其他区域必须逐像素保持原样。**",
        "Do NOT redraw the whole figure. Preserve canvas size, axes, ticks, legend, scale bar,",
        "panel letters and every object that is not named below.",
        "",
        "- figure_title: %s" % title,
        "- base_version: %s" % base.get("version_id"),
        "- base_file: %s" % (base.get("file") or "(none)"),
        "- base_sha256: %s" % (base.get("computed_sha256") or base.get("sha256") or "(unverified)"),
        "- round: %s" % spec.get("round"),
        "",
        "## 本轮修改（targeted edits）",
    ]
    if edits:
        for e in edits:
            lines.append("- [%s] 对象=%s｜类型=%s｜%s → %s｜说明=%s" % (
                e["edit_id"], e.get("object") or "(未命名对象)",
                kind_map.get(e["kind"], e["kind"]), e.get("from"), e.get("to"),
                e.get("instruction") or "(见任务描述)"))
    else:
        lines.append("- (未声明具体修改：请在编辑前补全 edit spec)")
    lines += ["", "## 必须保持原样（protected）"]
    if protects:
        for p in protects:
            lines.append("- 保护范围：%s" % (p.get("label") or p.get("object") or p.get("kind")))
    else:
        lines.append("- (未声明保护范围：默认“除目标区域外全部保持原样”)")
    lines += [
        "- 画布尺寸与纵横比、坐标轴与刻度、单位与标签、图例、比例尺、面板字母、其他数据对象",
        "",
        "## 允许改动的像素范围（allowed change region）",
    ]
    for t in targets:
        g = t.get("region_px")
        lines.append("- %s：%s（归一化坐标）" % (t.get("label") or t.get("object") or t["kind"],
                                               t.get("coord") or t.get("points")))
    if replace_asset:
        coords = [t.get("coord") or t.get("points") for t in targets
                  if t.get("coord") or t.get("points")]
        lines += [
            "",
            "## 替换素材（replace_asset）",
            "- 素材文件: %s" % (replace_asset.get("path") or "(未给出路径)"),
            "- 素材实际字节 sha256: %s" % (replace_asset.get("computed_sha256") or "(未找到文件)"),
            "- 声明 sha256: %s（保真=%s）" % (replace_asset.get("declared_sha256") or "(未声明)",
                                            replace_asset.get("fidelity")),
            "- 用法: 把命名目标对象替换为该素材，尺寸/位置对齐到目标区域 %s；"
            "素材只允许落在目标区域内，其他区域逐像素保持原样。" % (coords or "（见上）"),
        ]
    lines += [
        "",
        "## 连续版本保护（continuity）",
        "- 必须以上面声明的 base_version 为起点，不得使用其他版本，也不得回到未确认的旧版。",
        "- 以下此前已确认的修改必须原样保留：",
    ]
    if inherits:
        for h in inherits:
            lines.append("  - round=%s edit=%s region=%s（confirmed=%s）" % (
                h.get("round"), h.get("edit_id"), h.get("coord") or h.get("points"),
                h.get("confirmed")))
    else:
        lines.append("  - (本轮为第一轮，无需继承)")
    lines += [
        "",
        "## 硬性要求（hard constraints）",
        "1. 输出与底图**同尺寸**；2. 保护范围内像素尽量逐点相同；",
        "3. 目标改动必须落在允许改动范围内；4. 不新增/删除数据对象；",
        "5. 不凭空恢复或捏造原图中不存在的实验细节；5. 若无法完成，请保留原图并说明原因，不要伪造成已完成。",
        "",
        "## 输出",
        "- 生成修改后的图（figure.png）与（可选）被高亮标注的底图对照；由 Agent 随后运行",
        "  `edit_verify` 生成 before/after 对照、changes.md 与 result.json。",
        "",
        "## 公开阈值（与本包 edit-policy.json 一致）",
        "- channel_abs_tolerance=%s；changed_frac_min=%s；protect_identity_min_ratio=%s" % (
            pol.get("limits", {}).get("channel_abs_tolerance"),
            pol.get("limits", {}).get("changed_frac_min"),
            pol.get("limits", {}).get("protect_identity_min_ratio")),
    ]
    return "\n".join(lines) + "\n"


def _write_overlay(base_path, targets, protects, width, height, out_path):
    try:
        w, h, pix = pngkit.read_png(base_path)
    except pngkit.RasterError:
        return False
    overlay = bytearray(pix)
    for t in targets:
        kind, geom = region_px(t, w, h)
        if kind == "rect":
            pngkit.blend_fill_rect(overlay, w, h, geom, (255, 214, 0), 0.45)
            pngkit.draw_rect_outline(overlay, w, h, geom, (200, 140, 0), 2)
        elif kind == "polygon":
            pngkit.blend_fill_poly(overlay, w, h, geom, (255, 214, 0), 0.45)
    for p in protects:
        kind, geom = region_px(p, w, h)
        if kind == "rect":
            pngkit.draw_rect_outline(overlay, w, h, geom, (30, 90, 220), 2)
        elif kind == "polygon":
            for k in range(len(geom)):
                a, b = geom[k], geom[(k + 1) % len(geom)]
                _draw_line(overlay, w, h, a, b, (30, 90, 220))
    p = pathlib.Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    pngkit.write_png(p, w, h, overlay)
    return True


def _draw_line(pix, width, height, a, b, rgba, thickness=2):
    x0, y0 = int(a[0]), int(a[1])
    x1, y1 = int(b[0]), int(b[1])
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    steps = 0
    while steps < dx + dy + 2:
        pngkit.blend_fill_rect(pix, width, height,
                               (x0 - thickness // 2, y0 - thickness // 2,
                                x0 + thickness // 2 + 1, y0 + thickness // 2 + 1), rgba, 1.0)
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x0 += sx
        if e2 < dx:
            err += dx
            y0 += sy
        steps += 1


# --------------------------------------------------------------------- ledger
def ledger_path(work):
    return pathlib.Path(work) / "version-ledger.json"


def read_ledger(work):
    data, state = read_json(ledger_path(work))
    if not isinstance(data, dict):
        data = {"schema": "local-figure-edit-version-ledger/v1", "case_id": None, "entries": []}
    data.setdefault("entries", [])
    return data, state


def cmd_commit(args):
    work = pathlib.Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    ledger, _state = read_ledger(work)
    src = pathlib.Path(args.file)
    role = args.role or "candidate"
    notes = []
    if not src.exists():
        notes.append({"reason_zh": "源文件不存在，未登记", "basis": basis("file", str(src), "must exist")})
        entry = None
    else:
        digest = sha256_file(src)
        dims = pngkit.read_dimensions(src) if pngkit.is_raster(src) else None
        duplicates = [e for e in ledger["entries"] if e.get("sha256") == digest]
        backups = work / "versions"
        backups.mkdir(parents=True, exist_ok=True)
        vid = args.id or ("v%d" % (len(ledger["entries"]) + 1))
        dest = backups / ("%s%s" % (vid, src.suffix or ".png"))
        if not dest.exists() or sha256_file(dest) != digest:
            shutil.copyfile(src, dest)
        entry = {
            "version_id": vid, "seq": len(ledger["entries"]), "role": role,
            "file": str(src), "backup": str(dest), "sha256": digest,
            "bytes": src.stat().st_size,
            "width": dims[0] if dims else None, "height": dims[1] if dims else None,
            "base_version": args.base_version, "round": args.round,
            "note": args.note,
            "duplicate_of": duplicates[0]["version_id"] if duplicates else None,
        }
        ledger["entries"].append(entry)
        if not ledger.get("case_id") and args.case_id:
            ledger["case_id"] = args.case_id
    write_json(ledger_path(work), ledger)
    print(json.dumps({"cmd": "commit", "entry": entry, "entries": len(ledger["entries"]),
                      "notes_zh": notes}, ensure_ascii=False))
    return 0


def cmd_rollback(args):
    work = pathlib.Path(args.work)
    ledger, _state = read_ledger(work)
    target = pathlib.Path(args.target)
    record = {"to_version": args.to, "target": str(target), "reason": args.reason,
              "ok": False, "source": None, "sha256": None}
    match = None
    for e in ledger["entries"]:
        if str(e.get("version_id")) == str(args.to):
            match = e
            break
    if match is not None:
        for cand in (match.get("backup"), match.get("file")):
            if cand and pathlib.Path(cand).exists():
                record["source"] = cand
                break
    if match is None or not record["source"]:
        record["reason_zh"] = "台账中不存在该版本或其字节备份，未改动目标文件"
        record["basis"] = basis("version_id", args.to, "must exist in version-ledger.json")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(record["source"], target)
        record["ok"] = True
        record["sha256"] = sha256_file(target)
        record["reason_zh"] = "已从台账版本回滚（历史台账未被改写）"
    if not args.reason:
        record["basis"] = basis("reason", None, "rollback_requires_reason=true")
    rollbacks = []
    rb_path = work / "rollback.json"
    prev, _ = read_json(rb_path)
    if isinstance(prev, dict) and isinstance(prev.get("entries"), list):
        rollbacks = prev["entries"]
    rollbacks.append(record)
    write_json(rb_path, {"schema": "local-figure-edit-rollback/v1", "entries": rollbacks})
    print(json.dumps({"cmd": "rollback", "ok": record["ok"], "source": record["source"],
                      "target": str(target), "reason": args.reason}, ensure_ascii=False))
    return 0


# --------------------------------------------------------------------- finalize
def field_target(name, hint):
    n = (name or "").lower()
    if hint and isinstance(hint, str) and any(hint.lower().endswith(s) for s in
                                              (".png", ".jpg", ".jpeg", ".md", ".json", ".txt")):
        return hint
    if any(k in n for k in ("compar", "before", "after", "diff", "sxs", "side")):
        return "before_after.png"
    if any(k in n for k in ("change", "record", "log", "note", "report", "journal")):
        return "changes.md"
    if any(k in n for k in ("figure", "image", "edited", "output", "final", "artwork", "result_image")):
        return "figure.png"
    return "%s.png" % name if name else "figure.png"


def cmd_finalize(args):
    lm = limits()
    statuses = out_status_values()
    case, case_state = read_json(args.case) if args.case else (None, "absent")
    contract, contract_form = normalize_contract(case)
    work = pathlib.Path(args.work)
    out_dir = pathlib.Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    uncertainties, findings = [], []
    if case_state != "ok":
        uncertainties.append({"id": "U-case", "reason_zh": "case.json 缺失或不可解析，按契约形态产出诚实空记录",
                              "basis": basis("case.json", case_state, "must parse as JSON")})

    plan, _ = read_json(work / "plan.json")
    diff, _ = read_json(work / "diff.json")
    ledger, _ = read_ledger(work)
    rollback, _ = read_json(work / "rollback.json")

    # 1) honest placeholder for any contract field whose real artifact is absent
    produced = {}
    for field in contract:
        name = field["name"]
        tgt = field_target(name, field.get("value"))
        path = out_dir / tgt
        present = path.exists()
        materialized_from = None
        if not present and field.get("type", "path") == "path":
            canon = field_target(name, None)
            source = out_dir / canon
            if tgt != canon and source.exists():
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(source.read_bytes())
                    present = True
                    materialized_from = canon
                    uncertainties.append({"id": "U-contract-alias",
                                          "reason_zh": "契约字段要求的文件名与默认产物名不同，已按同一字节复制到契约文件名",
                                          "basis": basis("output_contract.%s" % name, tgt, canon)})
                except OSError:
                    present = False
        if not present and field.get("type", "path") == "path" and tgt == "changes.md":
            path.write_text("# changes.md\n\n> 本文件为 finalize 生成的诚实占位："
                            "verify 步骤未产出修改记录，故此处不声明任何修改。\n"
                            "> placeholder written by finalize; no edits are claimed here.\n",
                            encoding="utf-8")
            present = True
            uncertainties.append({"id": "U-changes-placeholder",
                                  "reason_zh": "修改记录由占位文件代替，未声明任何修改",
                                  "basis": basis("output." + name, tgt, "artifact must exist")})
        produced[name] = {"type": field.get("type", "path"), "value": tgt,
                          "path": str(path), "present": present,
                          "required": bool(field.get("required", False))}
        if materialized_from:
            produced[name]["materialized_from"] = materialized_from

    # 2) status
    figure = out_dir / "figure.png"
    metrics = (diff or {}).get("pixel_metrics") or {}
    verified = bool(metrics) and not metrics.get("unsupported")
    landed = any(t.get("landed") for t in metrics.get("targets", []))
    hard_fail = [f for f in (diff or {}).get("findings", []) if f.get("severity") in ("S1", "S2")]
    missing_required = [k for k, v in produced.items() if v["required"] and not v["present"]]

    if case_state != "ok":
        status = "input_error" if "input_error" in statuses else "partial"
    elif verified and landed and not hard_fail and not missing_required:
        status = "answered"
    elif verified and not landed:
        status = "not_applied"
        findings.append({"check_id": "V09", "field": "pixel_metrics.targets.landed",
                         "offending_value": False, "limit": lm["changed_frac_min"],
                         "severity": "S2",
                         "message_zh": "目标区域未检出声明类型的改动，诚实记为 not_applied"})
    else:
        status = "partial" if "partial" in statuses else "answered"
    if missing_required:
        for k in missing_required:
            findings.append({"check_id": "V14", "field": "result." + k, "offending_value": None,
                             "limit": "required contract field", "severity": "S1",
                             "message_zh": "output_contract 必填字段缺失"})

    case_id = (case or {}).get("case_id") or (plan or {}).get("case_id") or (ledger or {}).get("case_id")
    result_block = {}
    for name, info in produced.items():
        result_block[name] = info["value"] if info["type"] == "path" else _fill_non_path(
            name, info["type"], case_id, plan, diff, ledger)
    result_block["edit_summary"] = {
        "case_id": case_id,
        "round": (plan or {}).get("round"),
        "base_version": (plan or {}).get("base", {}).get("version_id"),
        "base_sha256": (plan or {}).get("base", {}).get("computed_sha256"),
        "edits": (plan or {}).get("edits", []),
        "targets": [{"label": t.get("label") or t.get("object") or t.get("kind"),
                     "coord": t.get("coord"), "landed": next(
                         (m.get("landed") for m in metrics.get("targets", [])
                          if m.get("label") == (t.get("label") or t.get("object") or t.get("kind"))),
                         None)} for t in (plan or {}).get("targets", [])],
        "protects": [p.get("label") or p.get("object") or p.get("kind")
                     for p in (plan or {}).get("protects", [])],
        "replace_asset": (plan or {}).get("replace_asset"),
    }
    result_block["pixel_metrics"] = metrics
    result_block["findings"] = (diff or {}).get("findings", []) + findings
    result_block["contract_conformance"] = {
        "form": contract_form, "required": [k for k, v in produced.items() if v["required"]],
        "present": [k for k, v in produced.items() if v["present"]],
        "missing": missing_required}

    payload = {
        "case_id": case_id,
        "status": status,
        "result": result_block,
        "changes": "changes.md",
        "contract_conformance": result_block["contract_conformance"],
        "version_ledger": ledger,
        "rollback": rollback or {"schema": "local-figure-edit-rollback/v1", "entries": []},
        "uncertainties": uncertainties + (plan or {}).get("uncertainties", []) + (diff or {}).get("uncertainties", []),
        "edit_verdict": (diff or {}).get("edit_verdict", "review"),
        "notes": "result.json 由 edit_guard finalize 依据案例 output_contract 组装；"
                 "未造任何未实测的改动；not_applied/partial 是诚实输出而非拒答。",
    }
    # Additive: mirror every output_contract field at the top level of result.json
    # (题面: result.json 包含 case_id，并满足本案例 output_contract 规定的全部输出字段),
    # while keeping the full mapping inside `result` unchanged.
    reserved = {"case_id", "status", "result", "notes", "uncertainties",
                "version_ledger", "rollback", "contract_conformance", "edit_verdict"}
    for name in produced:
        if name in reserved:
            continue
        if name == "changes":
            payload["changes"] = result_block[name]
        elif name not in payload:
            payload[name] = result_block[name]
    result_path = pathlib.Path(args.result) if args.result else (out_dir / "result.json")
    write_json(result_path, payload)
    print(json.dumps({"cmd": "finalize", "result": str(result_path), "status": status,
                      "contract_form": contract_form, "missing_required": missing_required,
                      "landed": landed, "verified": verified}, ensure_ascii=False))
    return 0


def _fill_non_path(name, typ, case_id, plan, diff, ledger):
    n = (name or "").lower()
    if typ == "string":
        if "case" in n or "id" in n:
            return case_id
        if "version" in n or "base" in n:
            return (plan or {}).get("base", {}).get("version_id")
        if "status" in n:
            return None  # filled by caller status; honest null otherwise
        return None
    if typ == "number":
        return (plan or {}).get("round")
    if typ == "array":
        if "change" in n or "edit" in n:
            return (plan or {}).get("edits", [])
        if "version" in n:
            return (ledger or {}).get("entries", [])
        return []
    if typ == "object":
        if "metric" in n or "pixel" in n:
            return (diff or {}).get("pixel_metrics", {})
        return {}
    return None


def cmd_check(args):
    case, case_state = read_json(args.case) if args.case else (None, "absent")
    contract, contract_form = normalize_contract(case)
    result, result_state = read_json(args.result)
    findings, lm = [], limits()
    if result_state != "ok":
        findings.append({"check_id": "V16", "field": "result.json", "offending_value": result_state,
                         "limit": "must parse as JSON", "severity": "S1",
                         "message_zh": "result.json 缺失或不可解析"})
        payload = {"schema": "local-figure-edit-readback/v1", "readback": "review",
                   "findings": findings, "contract_form": contract_form}
        write_json(args.out, payload)
        print(json.dumps({"cmd": "check", "readback": "review", "findings": 1}, ensure_ascii=False))
        return 0

    present = result.get("result", {}) if isinstance(result.get("result"), dict) else {}
    for field in contract:
        name = field["name"]
        if name not in present:
            findings.append({"check_id": "V14", "field": "result." + name, "offending_value": None,
                             "limit": "required contract field", "severity": "S1",
                             "message_zh": "契约字段缺失"})
    status = result.get("status")
    if status not in out_status_values():
        findings.append({"check_id": "V16", "field": "status", "offending_value": status,
                         "limit": out_status_values(), "severity": "S1",
                         "message_zh": "status 不在公开取值集合中"})
    if status == "answered" and not ((result.get("result", {}).get("pixel_metrics")) or {}).get("targets"):
        findings.append({"check_id": "V16", "field": "status", "offending_value": "answered",
                         "limit": "answered requires pixel metrics",
                         "severity": "S1", "message_zh": "无实测像素指标却声明 answered"})
    ledger = result.get("version_ledger", {}).get("entries", [])
    if len(ledger) < lm["version_ledger_min_entries"]:
        findings.append({"check_id": "V01", "field": "version_ledger.entries",
                         "offending_value": len(ledger), "limit": lm["version_ledger_min_entries"],
                         "severity": "S1", "message_zh": "版本台账为空"})
    for e in ledger:
        for key in ("backup", "file"):
            p = e.get(key)
            if p and pathlib.Path(p).exists() and sha256_file(p) != e.get("sha256"):
                findings.append({"check_id": "V02", "field": "version_ledger.%s.sha256" % key,
                                 "offending_value": sha256_file(p), "limit": e.get("sha256"),
                                 "severity": "S1", "message_zh": "台账哈希与字节不一致"})
    out_dir = pathlib.Path(args.output_dir) if args.output_dir else pathlib.Path(
        (result.get("result", {}) or {}).get("figure", "figure.png")).parent
    if not (out_dir / "figure.png").exists():
        findings.append({"check_id": "V14", "field": "output.figure.png", "offending_value": None,
                         "limit": "must exist", "severity": "S1", "message_zh": "产物图缺失"})
    ch_path = None
    for name, val in (result.get("result") or {}).items():
        if isinstance(val, str) and val.endswith(".md"):
            ch_path = out_dir / val
    if ch_path is None or not ch_path.exists():
        findings.append({"check_id": "V15", "field": "output.changes", "offending_value": None,
                         "limit": "comparison/record required", "severity": "S2",
                         "message_zh": "修改记录缺失"})
    readback = "clean" if not findings else "review"
    payload = {"schema": "local-figure-edit-readback/v1", "readback": readback,
               "status": status, "contract_form": contract_form,
               "findings": findings,
               "checks_run": ["V01", "V02", "V14", "V15", "V16"],
               "note_zh": "readback 是复查提示，不是拒答。"}
    write_json(args.out, payload)
    print(json.dumps({"cmd": "check", "readback": readback, "findings": len(findings),
                      "out": str(args.out)}, ensure_ascii=False))
    return 0


# --------------------------------------------------------------------- CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Local figure edit guard (advisory, exit 0).")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("inventory")
    p.add_argument("--input-dir", default="/input")
    p.add_argument("--case", default="/input/case.json")
    p.add_argument("--out", default="-")
    p.set_defaults(func=cmd_inventory)

    p = sub.add_parser("plan")
    p.add_argument("--input-dir", default="/input")
    p.add_argument("--case", default="/input/case.json")
    p.add_argument("--inventory", default=None)
    p.add_argument("--spec", default=None)
    p.add_argument("--work", default="/app/work")
    p.add_argument("--out", default=None)
    p.add_argument("--prompt-out", default=None)
    p.add_argument("--overlay", default=None)
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("commit")
    p.add_argument("--work", default="/app/work")
    p.add_argument("--file", required=True)
    p.add_argument("--id", default=None)
    p.add_argument("--role", default="candidate")
    p.add_argument("--base-version", default=None)
    p.add_argument("--round", default=None)
    p.add_argument("--note", default=None)
    p.add_argument("--case-id", default=None)
    p.set_defaults(func=cmd_commit)

    p = sub.add_parser("rollback")
    p.add_argument("--work", default="/app/work")
    p.add_argument("--to", required=True)
    p.add_argument("--target", default="/app/output/figure.png")
    p.add_argument("--reason", default=None)
    p.set_defaults(func=cmd_rollback)

    p = sub.add_parser("finalize")
    p.add_argument("--case", default="/input/case.json")
    p.add_argument("--work", default="/app/work")
    p.add_argument("--output-dir", default="/app/output")
    p.add_argument("--result", default=None)
    p.set_defaults(func=cmd_finalize)

    p = sub.add_parser("check")
    p.add_argument("--case", default="/input/case.json")
    p.add_argument("--result", default="/app/output/result.json")
    p.add_argument("--work", default="/app/work")
    p.add_argument("--output-dir", default="/app/output")
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_check)

    args = ap.parse_args(argv)
    if not getattr(args, "func", None):
        ap.print_help()
        return 0
    if args.cmd == "plan" and not args.out:
        args.out = str(pathlib.Path(args.work) / "plan.json")
    if args.cmd == "plan" and not args.prompt_out:
        args.prompt_out = str(pathlib.Path(args.work) / "prompt.md")
    if args.cmd == "inventory" and args.out == "-":
        args.out = str(pathlib.Path(args.input_dir) / "inventory.json") if args.input_dir != "/input" \
            else "/app/work/inventory.json"
    if args.cmd == "check" and not args.out:
        args.out = str(pathlib.Path(args.work) / "readback.json")
    return args.func(args)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"ok": False, "advisory": True,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        raise SystemExit(0)
