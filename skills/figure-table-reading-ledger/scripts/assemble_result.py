#!/usr/bin/env python3
"""assemble_result.py — turn readings.json + probe.json into the contracted result.json.

Inputs
  --case       /input/case.json                (case_id, output_contract, organizer scope)
  --input-dir  /input                          (materials; used to re-verify quotes/sha256)
  --work       /app/work                       (probe.json from figure_scan.py, readings.json)
  --readings   /app/work/readings.json         (agent-authored structured readings; optional)
  --result     /app/output/result.json         (required output contract shape)
  --notes      /app/output/interpretation-notes.md
  --skeleton                                   (also write readings.template.json for the agent)

Guarantees
  * always writes a valid JSON object with the contract fields (case_id, status, result,
    claims, uncertainties) even when no readings exist yet (status=partial/insufficient_evidence);
  * never invents a number: table cells / image readings come from readings.json or the
    verbatim probe extraction, claims are only marked `verified` when the quote is found
    verbatim in the indexed material;
  * status follows resources/reading-policy.json exactly:
      answered = every required image file and every required literal table id is parsed
      partial  = at least one required object is unparsed or missing
      unprovided figures never lower the status (they are gaps, not required objects);
  * deterministic: same inputs -> byte-identical result.json.
Advisory script: exits 0 on every input error.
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

try:
    import figure_scan as fs
except Exception as exc:  # pragma: no cover - advisory fallback
    fs = None
    _FS_IMPORT_ERROR = str(exc)

SCHEMA_RESULT = "figure-table-reading-result/v2"
DEFAULT_CONTRACT_KEYS = ["case_id", "status", "result", "claims", "uncertainties"]
VALID_STATUSES = ["answered", "partial", "insufficient_evidence", "input_error"]
VALID_CLAIM_KINDS = ["readable", "inferred", "unverifiable", "conflict"]
VALID_OBJECT_TYPES = ["photo", "schematic", "chart", "micrograph", "diagram", "table", "text", "other", "unknown"]


def load_json(path, default=None):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def norm_claim(raw, defaults, index, issues):
    """Normalise one agent-authored claim to the 7 required fields + anchor state."""
    if isinstance(raw, str):
        raw = {"text": raw}
    if not isinstance(raw, dict):
        raw = {}
    c = dict(raw)
    text = c.get("text") or c.get("claim") or c.get("statement") or c.get("summary") or ""
    kind = c.get("kind") or ""
    if kind not in VALID_CLAIM_KINDS:
        kind = ""
    quote = c.get("quote") or c.get("短引文") or ""
    evidence = c.get("evidence")
    if not evidence:
        evidence = quote or ""
    if isinstance(evidence, (int, float)):
        evidence = str(evidence)
    source_id = c.get("source_id") or defaults.get("source_id") or ""
    paragraph_id = c.get("paragraph_id") or c.get("paragraph") or defaults.get("paragraph_id") or ""
    condition = c.get("condition")
    if condition is None:
        condition = ""
    elif not isinstance(condition, str):
        condition = str(condition)
    # try to verify the quote
    matches = []
    if quote and fs is not None:
        matches = fs.quote_witness(index, quote, source_id, paragraph_id)
    if not quote and evidence and isinstance(evidence, str) and len(evidence.strip()) >= 4 and fs is not None:
        m2 = fs.quote_witness(index, evidence.strip(), source_id, paragraph_id)
        if m2:
            quote = evidence.strip()
            matches = m2
    if matches:
        anchor_status = "verified"
        if not paragraph_id:
            pids = sorted({m.get("paragraph_id") for m in matches if m.get("paragraph_id")})
            if len(pids) == 1:
                paragraph_id = pids[0]
        if not source_id:
            source_id = matches[0].get("source_id") or source_id
    elif quote:
        anchor_status = "not_found"
        issues.append({"item": text[:60] or paragraph_id or "claim", "kind": "claim_quote_not_found",
                       "reason_zh": f"引文无法在指定文件与段落唯一定位：{quote[:80]!r}；请核对原文或改为 unverifiable。"})
    else:
        anchor_status = "unchecked"
        issues.append({"item": text[:60] or paragraph_id or "claim", "kind": "claim_quote_missing",
                       "reason_zh": "该结论未附原文短引文 quote；请从材料逐字摘录。"})
    if not matches and kind == 'readable':
        kind = 'unverifiable'
    if not kind:
        kind = "readable" if anchor_status == "verified" else "inferred"
    if not paragraph_id:
        paragraph_id = defaults.get("paragraph_id") or ""
        if paragraph_id:
            pass
    if not source_id:
        source_id = defaults.get("source_id") or ""
    location = c.get("location") or ""
    if not location:
        location = f"{source_id}#{paragraph_id or defaults.get('object_id', '')}"
    if not condition:
        issues.append({"item": text[:60] or paragraph_id or "claim", "kind": "claim_condition_missing",
                       "reason_zh": "该结论未写条件 condition（比较对象/分组/温度/单位等）；请在 readings 中补齐。"})
    out = {
        "claim_id": c.get("claim_id") or "",
        "text": text,
        "kind": kind,
        "evidence": evidence,
        "source_id": source_id,
        "location": location,
        "paragraph_id": paragraph_id,
        "quote": quote,
        "condition": condition,
        "anchor_status": anchor_status,
        "quote_verified": bool(matches),
    }
    for extra in ("implication", "supports", "derived_from", "auto_generated", "confidence"):
        if extra in c:
            out[extra] = c[extra]
    return out


def auto_claim_for_object(obj_id, rec_index, index):
    """Derive one verbatim-anchored readable claim when the agent left none for a parsed object."""
    candidates = []
    if rec_index.get("kind") == "table":
        for cand in (rec_index.get("title"), rec_index.get("raw_text", "")):
            if isinstance(cand, str) and cand.strip():
                lines = [ln.strip() for ln in cand.strip().splitlines() if ln.strip()]
                if lines:
                    candidates.append(lines[0][:240])
        raw_obj = rec_index.get("raw_object")
        if raw_obj is not None and fs is not None:
            try:
                candidates.append(json.dumps(raw_obj, ensure_ascii=False, sort_keys=True)[:120])
            except Exception:
                pass
        for cand in candidates:
            if not cand or fs is None:
                continue
            m = fs.quote_witness(index, cand, rec_index.get("source"), obj_id)
            if m:
                pid = sorted({x.get("paragraph_id") for x in m if x.get("paragraph_id")})
                return norm_claim({
                    "text": f"原表 {obj_id} 原文可读（表题/首行逐字引用）。",
                    "kind": "readable",
                    "evidence": cand,
                    "quote": cand,
                    "source_id": m[0].get("source_id"),
                    "paragraph_id": pid[0] if len(pid) == 1 else obj_id,
                    "location": f"{m[0].get('source_id')}#{pid[0] if len(pid) == 1 else obj_id}",
                    "condition": rec_index.get("title") or "",
                    "auto_generated": True,
                }, {"object_id": obj_id}, index, [])
    else:
        for key in ("caption_quote", "summary"):
            cand = rec_index.get("_reading", {}).get(key)
            if isinstance(cand, str) and len(cand.strip()) >= 4 and fs is not None:
                m = fs.quote_witness(index, cand.strip(), paragraph_id=rec_index.get("caption_paragraph_id"))
                if m:
                    pid = sorted({x.get("paragraph_id") for x in m if x.get("paragraph_id")})
                    return norm_claim({
                        "text": rec_index.get("summary") or f"材料原文描述 {obj_id}。",
                        "kind": "readable",
                        "evidence": cand.strip(),
                        "quote": cand.strip(),
                        "source_id": m[0].get("source_id"),
                        "paragraph_id": pid[0] if len(pid) == 1 else "",
                        "condition": rec_index.get("_reading", {}).get("condition") or "",
                        "auto_generated": True,
                    }, {"object_id": obj_id}, index, [])
    return None


def norm_uncertainty(raw, default_item=""):
    if isinstance(raw, str):
        return {"item": default_item or "note", "kind": "note", "reason_zh": raw, "text": raw}
    if isinstance(raw, dict):
        out = dict(raw)
        reason = out.get("reason_zh") or out.get("reason") or out.get("text") or out.get("detail") or ""
        out["reason_zh"] = reason
        if "item" not in out:
            out["item"] = out.get("object_id") or default_item or "note"
        out.setdefault("kind", "note")
        return out
    return {"item": default_item or "note", "kind": "note", "reason_zh": str(raw), "text": str(raw)}


def build_template(index):
    tmpl = {"case_id": (index.get("case") or {}).get("case_id"), "objects": {}, "claims": [], "uncertainties": [], "changes": []}
    for rec in index.get("images", []):
        tmpl["objects"][rec["file"]] = {
            "object_type": "", "summary": "", "quantitative_applicable": None,
            "not_applicable_reason": "", "panels": [], "axes": [], "series": [],
            "data_points": [], "legend": [], "error_bars": None, "significance": None,
            "scale_bar": None, "visible_features": [], "caption_quote": "",
            "caption_paragraph_id": "", "claims": [], "uncertainties": [],
        }
    for t in index.get("tables", []):
        tmpl["objects"][t["table_id"]] = {
            "object_type": "table", "title": t.get("title", ""),
            "headers": t.get("headers", []), "rows": t.get("rows", []),
            "groups": [], "conditions": [], "verbatim_text": "",
            "notes": [], "claims": [], "uncertainties": [],
        }
    return tmpl


def find_reading(readings_objects, ids, kind):
    """Match a readings object entry by exact id, basename, or its own `file` field."""
    if not isinstance(readings_objects, dict):
        # allow list form
        lst = readings_objects if isinstance(readings_objects, list) else []
        tmp = {}
        for i, item in enumerate(lst):
            if isinstance(item, dict):
                key = item.get("object_id") or item.get("file") or item.get("table_id") or item.get("id") or f"item{i}"
                tmp[str(key)] = item
        readings_objects = tmp
    for key in ids:
        if not key:
            continue
        if key in readings_objects:
            return readings_objects[key]
    names = {pathlib.Path(i).name for i in ids if isinstance(i, str)}
    stems = {pathlib.Path(i).stem for i in ids if isinstance(i, str)}
    for k, v in readings_objects.items():
        if k in ids or pathlib.Path(str(k)).name in names or pathlib.Path(str(k)).stem in stems:
            return v
    for k, v in readings_objects.items():
        if not isinstance(v, dict):
            continue
        f = v.get("file") or v.get("object_id") or v.get("table_id") or v.get("id") or ""
        if f in ids or pathlib.Path(str(f)).name in names or pathlib.Path(str(f)).stem in stems:
            return v
    return None


def assemble(case_path: pathlib.Path, input_dir: pathlib.Path, work_dir: pathlib.Path,
             readings_path: pathlib.Path, result_path: pathlib.Path,
             notes_path: pathlib.Path, write_template: bool = False) -> dict:
    case = load_json(case_path, None)
    case_error = None
    if not isinstance(case, dict):
        case, case_error = {}, f"case.json 缺失或不可解析: {case_path}"
    readings = load_json(readings_path, None)
    readings_error = None
    if readings is None:
        readings_error = f"readings 文件缺失或不可解析: {readings_path}（尚未写读图结果）"
        readings = {}
    if not isinstance(readings, dict):
        readings_error = "readings.json 根不是对象"
        readings = {}

    if fs is None:
        index = {"schema": fs.__str__() if False else "figure-scan-probe/unavailable", "files": [],
                 "images": [], "image_analysis": [], "tables": [], "paragraphs": [],
                 "paragraph_texts": {}, "searchable": [], "unprovided_objects": [], "case": {},
                 "output_contract_keys": []}
    else:
        index, _how = fs.load_index(work_dir, input_dir, case_path)

    if write_template:
        try:
            (work_dir / "readings.template.json").write_text(
                json.dumps(build_template(index), ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                encoding="utf-8")
        except Exception:
            pass

    issues = []
    if case_error:
        issues.append({"item": "case.json", "kind": "input_error", "reason_zh": case_error})
    if readings_error:
        issues.append({"item": "readings.json", "kind": "readings_missing", "reason_zh": readings_error})
    if fs is None:
        issues.append({"item": "figure_scan.py", "kind": "tool_import_error",
                       "reason_zh": f"cannot import figure_scan: {_FS_IMPORT_ERROR}"})

    scope = case.get("organizer_supplied_scope") or {}
    case_id = case.get("case_id")
    if not case_id:
        case_id = readings.get("case_id") or (index.get("case") or {}).get("case_id")

    readings_objects = readings.get("objects") or {}
    objects_out, table_readings, image_readings = [], [], []
    table_claims, image_claims = [], []
    auto_uncertainties = list(issues)
    parsed_ids, unparsed_ids, missing_ids = [], [], []

    # ---------------------------------------------------------------- images
    for rec in index.get("images", []):
        file_id = rec["file"]
        analysis = next((a for a in index.get("image_analysis", [])
                         if a.get("file") == file_id), {})
        reading = find_reading(readings_objects, [file_id, rec.get("resolved_path") or "",
                                                  pathlib.Path(file_id).name], "image")
        reading = dict(reading) if isinstance(reading, dict) else {}
        exists = bool(rec.get("resolved_path"))
        obj = {
            "object_id": file_id,
            "kind": "image",
            "file": file_id,
            "resolved_path": rec.get("resolved_path"),
            "exists": exists,
            "sha256_declared": rec.get("sha256_declared") or "",
            "sha256_actual": rec.get("actual_sha256"),
            "sha256_match": bool(rec.get("sha256_match")),
            "width": rec.get("width"), "height": rec.get("height"),
            "scan": {
                "decode": analysis.get("decode"),
                "image_type_guess": analysis.get("image_type_guess"),
                "image_type_basis": analysis.get("image_type_basis"),
                "long_lines": analysis.get("long_lines"),
                "top_colors": analysis.get("top_colors"),
                "svg_texts": (analysis.get("svg") or {}).get("texts"),
                "note_zh": analysis.get("note_zh"),
            },
        }
        if not exists:
            obj["status"] = "missing"
            missing_ids.append(file_id)
            auto_uncertainties.append({"item": file_id, "kind": "required_image_missing",
                                       "reason_zh": "scope 声明的必做图片文件在输入目录中不存在；不推断其内容。"})
            objects_out.append(obj)
            image_readings.append(obj)
            continue
        object_type = str(reading.get("object_type") or "").strip().lower()
        if object_type not in VALID_OBJECT_TYPES or object_type == "table":
            if object_type not in ("", "unknown", "table"):
                pass
            object_type = object_type if object_type in VALID_OBJECT_TYPES else ""
        summary = reading.get("summary") or ""
        qa = reading.get("quantitative_applicable")
        na_reason = reading.get("not_applicable_reason") or ""
        structured_nonempty = any(
            isinstance(reading.get(k), list) and len(reading.get(k)) > 0
            for k in ("panels", "axes", "series", "data_points", "legend", "visible_features")
        ) or bool(reading.get("scale_bar")) or bool(reading.get("error_bars")) or bool(reading.get("significance"))
        parsed = bool(object_type) and object_type != "unknown" and bool(summary or na_reason or structured_nonempty)
        obj.update({
            "status": "parsed" if parsed else "unparsed",
            "object_type": object_type or "unknown",
            "quantitative_applicable": qa,
            "not_applicable_reason": na_reason,
            "summary": summary,
            "panels": reading.get("panels") or [],
            "axes": reading.get("axes") or [],
            "series": reading.get("series") or [],
            "data_points": reading.get("data_points") or [],
            "legend": reading.get("legend") or [],
            "error_bars": reading.get("error_bars"),
            "significance": reading.get("significance"),
            "scale_bar": reading.get("scale_bar"),
            "visible_features": reading.get("visible_features") or [],
            "caption_quote": reading.get("caption_quote") or "",
            "caption_paragraph_id": reading.get("caption_paragraph_id") or "",
            "notes": reading.get("notes") or [],
            "pixel_measurements": reading.get("pixel_measurements") or [],
            "claims": [], "uncertainties": [],
        })
        # per-object uncertainties from readings
        for u in (reading.get("uncertainties") or []):
            obj["uncertainties"].append(norm_uncertainty(u, file_id))
        # claims
        defaults = {"object_id": file_id, "source_id": "",
                    "paragraph_id": reading.get("caption_paragraph_id") or ""}
        for raw in (reading.get("claims") or []):
            c = norm_claim(raw, defaults, index, auto_uncertainties)
            obj["claims"].append(c)
            image_claims.append(c)
        if parsed and not obj["claims"]:
            auto = auto_claim_for_object(file_id, {**obj, "_reading": reading}, index)
            if auto:
                obj["claims"].append(auto)
                image_claims.append(auto)
            else:
                auto_uncertainties.append({
                    "item": file_id, "kind": "claims_missing",
                    "reason_zh": "该图片已解析但没有 claim；请补一条带 paragraph_id + 原文短引文 + 条件的结论。"})
        if parsed and not summary:
            auto_uncertainties.append({"item": file_id, "kind": "summary_missing",
                                       "reason_zh": "该图片 object_type 已给出但没有 summary 文本。"})
        if not parsed:
            unparsed_ids.append(file_id)
            auto_uncertainties.append({"item": file_id, "kind": "required_image_unparsed",
                                       "reason_zh": "必做图片尚未给出 object_type + summary/不适用理由；请补 readings 后重跑。"})
        if rec.get("sha256_declared") and not rec.get("sha256_match"):
            auto_uncertainties.append({"item": file_id, "kind": "sha256_mismatch",
                                       "reason_zh": "实际文件 sha256 与 scope 声明不一致（C19）；以实际文件为准并在 uncertainties 记录。"})
        objects_out.append(obj)
        image_readings.append(obj)

    # ---------------------------------------------------------------- tables
    for trec in index.get("tables", []):
        tid = trec["table_id"]
        reading = find_reading(readings_objects, [tid, trec.get("source") or ""], "table")
        reading = dict(reading) if isinstance(reading, dict) else {}
        if not trec.get('found') and reading:
            auto_uncertainties.append({'item':tid,'kind':'reading_without_material',
                'reason_zh':'没有对应原表，不以解读者输入替代原件。'})
            reading = {}
        if trec.get('is_tabular'):
            for field in ('headers','rows'):
                if reading.get(field) and trec.get(field) and reading[field]!=trec[field]:
                    auto_uncertainties.append({'item':tid, 'kind':'literal_table_mismatch',
                        'reason_zh':f'{field} 与原表不符；保留机器抽取原值，解释或换算请另列。'})
                    reading.pop(field)
        headers = reading.get("headers") or trec.get("headers") or []
        rows = reading.get("rows") or trec.get("rows") or []
        headers_source = "readings" if reading.get("headers") else ("probe_verbatim" if trec.get("headers") else "none")
        rows_source = "readings" if reading.get("rows") else ("probe_verbatim" if trec.get("rows") else "none")
        verbatim = reading.get("verbatim_text") or trec.get("raw_text") or ""
        if not isinstance(verbatim, str):
            verbatim = str(verbatim)
        title = reading.get("title") or trec.get("title") or ""
        parse_method = reading.get("parse_method") or trec.get("parse_method") or "none"
        found = bool(trec.get("found"))
        has_tabular = isinstance(headers, list) and len(headers) > 0 and isinstance(rows, list) and len(rows) > 0
        has_verbatim = bool(verbatim.strip())
        parsed = bool(reading) and (has_tabular or has_verbatim) and bool(title or has_verbatim)
        obj = {
            "object_id": tid,
            "kind": "table",
            "table_id": tid,
            "source": trec.get("source") or "",
            "paragraph_id": tid,
            "found_in_material": found,
            "status": "parsed" if parsed else ("missing" if not found and not reading else "unparsed"),
            "title": title,
            "headers": headers if isinstance(headers, list) else [],
            "rows": rows if isinstance(rows, list) else [],
            "rows_text": ([[str(c) for c in r] for r in rows] if isinstance(rows, list) and all(isinstance(r, list) for r in rows) else []),
            "groups": reading.get("groups") or [],
            "conditions": reading.get("conditions") or [],
            "parse_method": parse_method,
            "is_tabular": bool(has_tabular),
            "headers_source": headers_source,
            "rows_source": rows_source,
            "verbatim_text": verbatim[:8000],
            "verbatim_object": trec.get("raw_object") if isinstance(trec.get("raw_object"), (dict, list)) else None,
            "notes": reading.get("notes") or [],
            "claims": [], "uncertainties": [],
        }
        if not found and not reading:
            missing_ids.append(tid)
            auto_uncertainties.append({"item": tid, "kind": "required_table_missing",
                                       "reason_zh": "scope 声明的必做原表 id 在 material 中未找到；不构造其内容。"})
        for u in (reading.get("uncertainties") or []):
            obj["uncertainties"].append(norm_uncertainty(u, tid))
        defaults = {"object_id": tid, "source_id": trec.get("source") or tid, "paragraph_id": tid}
        for raw in (reading.get("claims") or []):
            c = norm_claim(raw, defaults, index, auto_uncertainties)
            obj["claims"].append(c)
            table_claims.append(c)
        if parsed and not obj["claims"]:
            auto = auto_claim_for_object(tid, {**obj, **trec}, index)
            if auto:
                obj["claims"].append(auto)
                table_claims.append(auto)
            else:
                auto_uncertainties.append({
                    "item": tid, "kind": "claims_missing",
                    "reason_zh": "该原表已解析但没有可验证的原文 claim；请补一条带 paragraph_id + 原文短引文 + 条件的结论。"})
        if parsed and not (obj["groups"] or obj["conditions"] or obj["notes"]):
            auto_uncertainties.append({
                "item": tid, "kind": "groups_conditions_unstated",
                "reason_zh": "该表未写 groups/conditions/notes；请注明分组、条件，或写明材料未报告。"})
        if not parsed:
            unparsed_ids.append(tid)
            if found:
                auto_uncertainties.append({"item": tid, "kind": "required_table_unparsed",
                                           "reason_zh": "必做原表已在 material 中找到，但 readings 尚未解析（表头/行或逐字文本）；请补。"})
        objects_out.append(obj)
        table_readings.append({
            "table_id": tid, "title": title, "headers": obj["headers"], "rows": obj["rows"],
            "groups": obj["groups"], "conditions": obj["conditions"],
            "parse_method": parse_method, "verbatim_text": obj["verbatim_text"],
            "source": obj["source"], "paragraph_id": tid,
        })

    # ---------------------------------------------------------- overall claims
    claims_out = []
    seen_claim_keys = set()
    for c in table_claims + image_claims:
        key = (c.get("paragraph_id"), c.get("quote"), c.get("text"))
        if key in seen_claim_keys:
            continue
        seen_claim_keys.add(key)
        claims_out.append(c)
    for raw in (readings.get("claims") or []):
        c = norm_claim(raw, {}, index, auto_uncertainties)
        key = (c.get("paragraph_id"), c.get("quote"), c.get("text"))
        if key not in seen_claim_keys:
            seen_claim_keys.add(key)
            claims_out.append(c)
    for i, c in enumerate(claims_out, start=1):
        if not c.get("claim_id"):
            c["claim_id"] = f"CL{i:02d}"
    # suggested claims for objects that have no claim even after auto attempt
    for obj in objects_out:
        if obj.get("status") == "parsed" and not obj.get("claims"):
            pass

    # --------------------------------------------------------- uncertainties
    uncertainties = []
    for u in (readings.get("uncertainties") or []):
        uncertainties.append(norm_uncertainty(u, "overall"))
    for obj in objects_out:
        for u in obj.get("uncertainties", []):
            uncertainties.append(u)
    for u in auto_uncertainties:
        uncertainties.append(norm_uncertainty(u, "auto"))
    for g in index.get("unprovided_objects", []):
        uncertainties.append({
            "item": g.get("paragraph_id") or "unprovided_objects",
            "kind": "unprovided_figure_gap",
            "reason_zh": "只在文字/图注中提及但未提供像素的对象：列为缺口，不属于必做对象，不构造其点/轴/误差线。",
            "excerpt": (g.get("text") or g.get("excerpt") or "")[:400],
        })
    # dedupe by (kind, item, reason)
    deduped, seen_u = [], set()
    for u in uncertainties:
        key = (str(u.get("kind")), str(u.get("item")), str(u.get("reason_zh"))[:120])
        if key in seen_u:
            continue
        seen_u.add(key)
        deduped.append(u)
    uncertainties = deduped

    # ---------------------------------------------------------------- status
    n_required = len(index.get("images", [])) + len(index.get("tables", []))
    n_parsed = sum(1 for o in objects_out if o.get("status") == "parsed")
    coverage = round(n_parsed / n_required, 4) if n_required else 0.0
    all_missing_on_disk = bool(index.get("images")) and all(
        not rec.get("resolved_path") for rec in index.get("images", [])) and not index.get("files")
    if case_error:
        status = "input_error"
    elif n_required == 0 or len(index.get("files", [])) == 0:
        status = "insufficient_evidence"
    elif all(rec.get("resolved_path") is None for rec in index.get("images", [])) and \
            all(not t.get("found") for t in index.get("tables", [])) and not readings_objects:
        status = "insufficient_evidence"
    elif (unparsed_ids or missing_ids or any(u.get('kind') in
          {'literal_table_mismatch','claim_quote_not_found','reading_without_material'} for u in auto_uncertainties)):

        status = "partial"
    else:
        status = "answered"

    contract_keys = case.get("output_contract") and list(case.get("output_contract").keys()) or DEFAULT_CONTRACT_KEYS
    gaps_required = [{"object_id": i, "kind": "unparsed_or_missing_required_object"}
                     for i in unparsed_ids + missing_ids]
    gaps_unprovided = [{"kind": g.get("kind"), "paragraph_id": g.get("paragraph_id"),
                        "text": g.get("text") or g.get("excerpt"),
                        "note_zh": "未提供像素/材料；不构造内容。"}
                       for g in index.get("unprovided_objects", [])]

    result_body = {
        "schema": SCHEMA_RESULT,
        "case_overview": index.get("case") or {},
        "required_objects": {
            "images": [{"file": r["file"], "exists": r["exists"],
                        "sha256_declared": r.get("sha256_declared"),
                        "sha256_actual": r.get("actual_sha256"),
                        "sha256_match": r.get("sha256_match"),
                        "width": r.get("width"), "height": r.get("height")}
                       for r in index.get("images", [])],
            "tables": [{"table_id": t["table_id"], "found": t.get("found"),
                        "source": t.get("source"), "title": t.get("title", ""),
                        "parse_method": t.get("parse_method"),
                        "is_tabular": t.get("is_tabular")}
                       for t in index.get("tables", [])],
            "scope_source": index.get("scope_source"),
        },
        "objects": objects_out,
        "image_readings": image_readings,
        "table_readings": table_readings,
        "unprovided_objects": gaps_unprovided,
        "gaps": {"required_object_gaps": gaps_required,
                 "unprovided_figure_gaps": gaps_unprovided,
                 "note_zh": "scope 内必做对象未解析 -> partial；只在文字里提及、未提供像素的图是缺口，不构造也不计入分母。"},
        "scope_check": {
            "required_images": [r["file"] for r in index.get("images", [])],
            "required_tables": [t["table_id"] for t in index.get("tables", [])],
            "parsed_objects": [o["object_id"] for o in objects_out if o.get("status") == "parsed"],
            "unparsed_objects": unparsed_ids,
            "missing_objects": missing_ids,
            "required_count": n_required,
            "parsed_count": n_parsed,
            "object_coverage": coverage,
            "sha256_checked": [{"file": r["file"], "match": r.get("sha256_match")}
                               for r in index.get("images", []) if r.get("sha256_declared")],
        },
        "method": {
            "skill": "figure-table-reading-ledger",
            "result_schema": SCHEMA_RESULT,
            "tools": ["scripts/figure_scan.py (probe + stdlib PNG decode + ASCII render + pixel calibration)",
                      "scripts/assemble_result.py", "scripts/result_check.py"],
            "policy": "resources/reading-policy.json",
            "raster_decoder": (index.get("assets") or {}).get("raster_decoder"),
            "paragraph_index_ids": [p["paragraph_id"] for p in index.get("paragraphs", [])],
            "note_zh": "所有读数来自 /input 内实际文件；像素读数为近似值并带 ±0.5 px 量化误差；未提供像素的对象不构造。",
        },
        "evidence_index": {
            "files": [{"path": f["path"], "bytes": f["bytes"], "sha256": f["sha256"], "kind": f["kind"]}
                      for f in index.get("files", [])],
            "tables_found": [{"table_id": t["table_id"], "source": t.get("source"),
                              "found": t.get("found")} for t in index.get("tables", [])],
            "paragraph_count": len(index.get("paragraphs", [])),
        },
    }

    identity = {'case': index.get('case_sha256'), 'files': {x['path']:x['sha256'] for x in index.get('files',[])}}
    result_body['evidence_index']['input_identity'] = identity
    result = {
        "case_id": case_id,
        "status": status,
        "status_zh": {"answered": "清单内必做对象均已解析",
                      "partial": "部分对象或引文、原表内容仍需复核",
                      "insufficient_evidence": "材料不足，无法解析",
                      "input_error": "输入契约缺失或不可解析"}[status],
        "result": result_body,
        "claims": claims_out,
        "uncertainties": uncertainties,
        "evidence": result_body["evidence_index"],
        "changes": readings.get("changes") or ["initial assemble from readings.json + probe.json"],
        "contract_conformance": {
            "contract_keys": contract_keys,
            "present": [k for k in contract_keys if k in ("case_id", "status", "result", "claims", "uncertainties")],
            "all_present": all(k in ("case_id", "status", "result", "claims", "uncertainties") for k in contract_keys),
        },
        "notes": [
            f"required objects: {n_required}, parsed: {n_parsed}, coverage: {coverage}",
            "未提供像素的图列在 gaps.unprovided_figure_gaps，不构造其数据。",
            "pixel readings are approximate with ±0.5 px quantisation error where applicable.",
        ],
    }

    # never clobber an already-answered result with a lower-status rerun
    # (e.g. the agent reruns assemble without readings after hand-fixing result.json)
    existing = load_json(result_path, None)
    protect = (isinstance(existing, dict) and bool(case_id) and existing.get("case_id") == case_id
               and existing.get("status") == "answered" and status != "answered"
               and bool(existing.get("claims")))
    if protect and ((existing.get('evidence') or {}).get('input_identity') != identity or not identity['case']):
        # A changed source cannot inherit an answered verdict. Keep the old
        # artifact in work, not in the new case's delivery directory.
        import hashlib
        raw = result_path.read_bytes()
        backup = work_dir / ('previous-' + hashlib.sha256(raw).hexdigest() + '.json')
        backup.parent.mkdir(parents=True, exist_ok=True)
        if not backup.exists():
            with backup.open('xb') as stream:
                stream.write(raw)
        if backup.read_bytes() != raw:
            raise ValueError('prior artifact backup mismatch')
        protect = False
    target = result_path
    if protect:
        target = result_path.with_name(result_path.stem + ".candidate.json")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                          encoding="utf-8")
    except Exception as exc:
        print(f"[assemble_result] could not write {target}: {exc}")
    if protect:
        print(f"[assemble_result] kept existing answered result at {result_path}; "
              f"wrote lower-status candidate to {target}")
        return existing
    try:
        notes_path.parent.mkdir(parents=True, exist_ok=True)
        notes_path.write_text(render_notes(result, index), encoding="utf-8")
    except Exception as exc:
        print(f"[assemble_result] could not write {notes_path}: {exc}")
    print(f"[assemble_result] status={status} objects={n_parsed}/{n_required} "
          f"claims={len(claims_out)} uncertainties={len(uncertainties)} -> {result_path}")
    return result


def render_notes(result: dict, index: dict) -> str:
    lines = ["# 解读记录 / interpretation-notes", ""]
    lines.append(f"- case_id: `{result.get('case_id')}`")
    lines.append(f"- status: **{result.get('status')}** — {result.get('status_zh')}")
    sc = (result.get("result") or {}).get("scope_check") or {}
    lines.append(f"- required objects: {sc.get('required_count')} | parsed: {sc.get('parsed_count')} | "
                 f"coverage: {sc.get('object_coverage')}")
    lines.append("")
    lines.append("## 必做对象一览")
    for obj in (result.get("result") or {}).get("objects", []):
        if obj.get("kind") == "image":
            lines.append(f"- IMAGE `{obj['object_id']}` — status={obj['status']} "
                         f"object_type={obj.get('object_type')} qa={obj.get('quantitative_applicable')} "
                         f"scan_guess={(obj.get('scan') or {}).get('image_type_guess')} "
                         f"sha256_match={obj.get('sha256_match')}")
            if obj.get("summary"):
                lines.append(f"  - summary: {obj['summary']}")
            if obj.get("not_applicable_reason"):
                lines.append(f"  - not_applicable_reason: {obj['not_applicable_reason']}")
            for ax in obj.get("axes") or []:
                lines.append(f"  - axis: {ax}")
            for dp in obj.get("data_points") or []:
                lines.append(f"  - point: {dp}")
            for vf in obj.get("visible_features") or []:
                lines.append(f"  - visible: {vf}")
        else:
            lines.append(f"- TABLE `{obj['object_id']}` — status={obj['status']} source={obj.get('source')} "
                         f"parse_method={obj.get('parse_method')} rows={len(obj.get('rows') or [])} "
                         f"title={obj.get('title','')[:80]}")
            if obj.get("headers"):
                lines.append(f"  - headers: {obj['headers']}")
                for r in (obj.get("rows") or [])[:12]:
                    lines.append(f"  - row: {r}")
            if obj.get("groups") or obj.get("conditions"):
                lines.append(f"  - groups: {obj.get('groups')} | conditions: {obj.get('conditions')}")
    lines.append("")
    lines.append("## 结论 claims（每条附 kind / evidence / source_id / location / paragraph_id / quote / condition）")
    for c in result.get("claims", []):
        lines.append(f"- [{c.get('kind')}] {c.get('text')}")
        lines.append(f"  - evidence: {c.get('evidence')!r} | source_id: {c.get('source_id')} | "
                     f"location: {c.get('location')} | paragraph_id: {c.get('paragraph_id')} | "
                     f"anchor: {c.get('anchor_status')}")
        lines.append(f"  - quote: {c.get('quote')!r} | condition: {c.get('condition')!r}")
    lines.append("")
    lines.append("## 不确定性与缺口 uncertainties")
    for u in result.get("uncertainties", []):
        lines.append(f"- [{u.get('kind')}] {u.get('item')}: {u.get('reason_zh')}")
    lines.append("")
    lines.append("## 未提供的对象（不构造）")
    for g in (result.get("result") or {}).get("unprovided_objects", []):
        lines.append(f"- {g.get('kind')}: {str(g.get('text'))[:240]}")
    lines.append("")
    lines.append("> 本记录只依据 /input 内实际材料；像素读数为近似值并带 ±0.5 px 量化误差；未报告的量不编造。")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    try:
        ap = argparse.ArgumentParser(description="assemble contracted result.json (advisory, exit 0).")
        ap.add_argument("--case", default="/input/case.json")
        ap.add_argument("--input-dir", default="/input")
        ap.add_argument("--work", default="/app/work")
        ap.add_argument("--readings", default=None)
        ap.add_argument("--result", default="/app/output/result.json")
        ap.add_argument("--notes", default=None)
        ap.add_argument("--skeleton", action="store_true")
        args = ap.parse_args(argv)
        work = pathlib.Path(args.work)
        readings_path = pathlib.Path(args.readings) if args.readings else work / "readings.json"
        result_path = pathlib.Path(args.result)
        notes_path = pathlib.Path(args.notes) if args.notes else result_path.parent / "interpretation-notes.md"
        assemble(pathlib.Path(args.case), pathlib.Path(args.input_dir), work,
                 readings_path, result_path, notes_path, args.skeleton)
    except SystemExit:
        return 0
    except Exception as exc:
        print(f"[assemble_result] advisory error: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
