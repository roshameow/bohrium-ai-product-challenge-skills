#!/usr/bin/env python3
"""Discover a slide case, save an early partial result, and finalize its output contract."""
from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from pptx import Presentation

SCHEMA_KEYS = {"type", "required", "properties", "additionalProperties", "$schema", "title", "description", "fields"}
PRESENTATION_EXTS = {".pptx", ".pptm", ".potx", ".potm"}
SOURCE_EXTS = PRESENTATION_EXTS | {".pdf", ".docx", ".xlsx", ".csv", ".tsv", ".json", ".jsonl", ".md", ".txt", ".png", ".jpg", ".jpeg", ".svg", ".tif", ".tiff"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")


def contract_fields(contract: Any) -> list[str]:
    out: list[str] = []
    if not isinstance(contract, dict):
        return out
    required = contract.get("required")
    if isinstance(required, list):
        out.extend(str(x) for x in required if isinstance(x, (str, int)))
    props = contract.get("properties")
    if isinstance(props, dict):
        out.extend(str(x) for x in props)
    fields = contract.get("fields")
    if isinstance(fields, dict):
        out.extend(str(x) for x in fields)
    elif isinstance(fields, list):
        for row in fields:
            if isinstance(row, str):
                out.append(row)
            elif isinstance(row, dict) and row.get("name"):
                out.append(str(row["name"]))
    if not out and not (set(contract) & SCHEMA_KEYS):
        out.extend(str(x) for x in contract)
    return list(dict.fromkeys(out))


def required_fields(contract: Any) -> list[str]:
    if not isinstance(contract, dict):
        return []
    req = contract.get("required")
    if isinstance(req, list):
        return [str(x) for x in req]
    return contract_fields(contract)


def schema_for(contract: Any, field: str) -> Any:
    if not isinstance(contract, dict):
        return None
    props = contract.get("properties")
    if isinstance(props, dict) and field in props:
        return props[field]
    fields = contract.get("fields")
    if isinstance(fields, dict):
        return fields.get(field)
    if isinstance(fields, list):
        for row in fields:
            if isinstance(row, dict) and str(row.get("name")) == field:
                return row
    return contract.get(field)


def schema_default(schema: Any) -> Any:
    if not isinstance(schema, dict):
        return None
    for key in ("const", "default"):
        if key in schema:
            return schema[key]
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        for wanted in ("partial", "incomplete", "failed", "complete", "success"):
            if wanted in enum:
                return wanted
        return enum[0]
    kind = schema.get("type")
    if isinstance(kind, list):
        if "null" in kind: return None
        kind = next((x for x in kind if isinstance(x, str)), None)
    return {"array": [], "object": {}, "string": "", "integer": 0, "number": 0, "boolean": False}.get(kind)


def walk_strings(value: Any, prefix: str = "") -> Iterable[tuple[str, str]]:
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            yield from walk_strings(child, path)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from walk_strings(child, f"{prefix}[{i}]")
    elif isinstance(value, str):
        yield prefix, value


def resolve_reference(value: str, case_dir: Path, input_dir: Path) -> Path | None:
    raw = value.strip().replace("file://", "")
    if not raw or len(raw) > 1000:
        return None
    candidates = [Path(raw)] if Path(raw).is_absolute() else [case_dir / raw, input_dir / raw]
    for p in candidates:
        if p.is_file():
            return p.resolve()
    name = Path(raw).name
    if name and "." in name:
        hits = sorted(p for p in input_dir.rglob(name) if p.is_file())
        if len(hits) == 1:
            return hits[0].resolve()
    return None


def pptx_profile(path: Path) -> dict[str, Any]:
    row: dict[str, Any] = {"readable": False}
    try:
        prs = Presentation(str(path))
        visible = notes = placeholders = 0
        for slide in prs.slides:
            try:
                if slide.notes_slide.notes_text_frame.text.strip():
                    notes += 1
            except Exception:
                pass
            for shape in slide.shapes:
                if getattr(shape, "is_placeholder", False):
                    placeholders += 1
                text = ""
                if getattr(shape, "has_text_frame", False):
                    text = "\n".join(p.text for p in shape.text_frame.paragraphs).strip()
                if text or getattr(shape, "has_table", False) or getattr(shape, "has_chart", False) or str(shape.shape_type).startswith("PICTURE"):
                    visible += 1
        layouts = sum(len(master.slide_layouts) for master in prs.slide_masters)
        row.update({"readable": True, "slides": len(prs.slides), "masters": len(prs.slide_masters),
                    "layouts": layouts, "visible_units": visible, "notes_slides": notes,
                    "placeholders": placeholders, "slide_size_emu": [int(prs.slide_width), int(prs.slide_height)]})
    except Exception as exc:
        row["error"] = f"{type(exc).__name__}: {exc}"
    return row


def hint_scores(path: Path, reference_keys: list[str], profile: dict[str, Any]) -> tuple[float, float, list[str]]:
    tokens = " ".join([path.name, *reference_keys]).casefold()
    reasons: list[str] = []
    target = source = 0.0
    for pattern, weight in ((r"template|master|theme|layout|target|模板|母版|版式", 45),
                            (r"potx|potm", 25)):
        if re.search(pattern, tokens):
            target += weight; reasons.append(f"target-hint:{pattern}")
    for pattern, weight in ((r"starting|existing|original|source|input|deck|presentation|slides|原始|源|已有", 35),
                            (r"paper|article|report|论文|材料", 8)):
        if re.search(pattern, tokens):
            source += weight; reasons.append(f"source-hint:{pattern}")
    target += 4 * float(profile.get("masters", 0)) + 1.5 * float(profile.get("layouts", 0))
    source += 2 * float(profile.get("slides", 0)) + .8 * float(profile.get("visible_units", 0)) + 3 * float(profile.get("notes_slides", 0))
    if profile.get("slides", 0) <= 2 and profile.get("layouts", 0) >= 5:
        target += 18; reasons.append("template-like-low-slide-high-layout")
    if profile.get("visible_units", 0) >= 4:
        source += 10; reasons.append("content-bearing")
    return round(target, 2), round(source, 2), reasons


def discover_case(input_dir: Path, case_path: Path | None, task_path: Path | None) -> tuple[Path | None, Path | None, dict[str, Any], list[dict[str, Any]]]:
    if case_path is None:
        cases = sorted(input_dir.rglob("case.json"))
        case_path = cases[0] if cases else None
    case = read_json(case_path, {}) if case_path else {}
    if not isinstance(case, dict):
        case = {"_case_parse_error": "case.json root is not an object"}
    if task_path is None:
        tasks = sorted(input_dir.rglob("task.md"))
        task_path = tasks[0] if tasks else None
    refs: dict[Path, list[str]] = {}
    for key, value in walk_strings(case):
        resolved = resolve_reference(value, case_path.parent if case_path else input_dir, input_dir)
        if resolved:
            refs.setdefault(resolved, []).append(key)
    files = sorted(p for p in input_dir.rglob("*") if p.is_file())
    rows: list[dict[str, Any]] = []
    for p in files:
        ext = p.suffix.casefold()
        if ext not in SOURCE_EXTS and p not in {case_path, task_path}:
            continue
        rel = p.relative_to(input_dir).as_posix()
        row: dict[str, Any] = {"path": str(p.resolve()), "relative_path": rel, "bytes": p.stat().st_size,
                               "sha256": sha256(p), "media_type": mimetypes.guess_type(p.name)[0] or "application/octet-stream",
                               "case_reference_keys": refs.get(p.resolve(), [])}
        if ext in PRESENTATION_EXTS:
            profile = pptx_profile(p)
            target, source, reasons = hint_scores(p, row["case_reference_keys"], profile)
            row.update({"kind": "presentation", "presentation": profile, "target_score": target,
                        "source_deck_score": source, "classification_reasons": reasons})
        elif ext in {".png", ".jpg", ".jpeg", ".svg", ".tif", ".tiff"}:
            row["kind"] = "image"
        elif ext == ".pdf":
            row["kind"] = "pdf"
        elif p == case_path:
            row["kind"] = "case"
        elif p == task_path:
            row["kind"] = "task"
        else:
            row["kind"] = "source"
        rows.append(row)
    return case_path, task_path, case, rows


def select_decks(rows: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any] | None, list[str]]:
    decks = [x for x in rows if x.get("kind") == "presentation" and x.get("presentation", {}).get("readable")]
    if not decks:
        return None, None, ["No readable PPTX/PPTM/POTX input was discovered."]
    target = max(decks, key=lambda x: (x.get("target_score", 0), x.get("presentation", {}).get("layouts", 0), -x.get("presentation", {}).get("slides", 0)))
    source_pool = [x for x in decks if x is not target]
    source = max(source_pool, key=lambda x: (x.get("source_deck_score", 0), x.get("presentation", {}).get("visible_units", 0)), default=None)
    warnings: list[str] = []
    if len(decks) == 1:
        warnings.append("Only one presentation was found; staged as target template with no starting deck.")
    if source and source.get("source_deck_score", 0) < 20:
        warnings.append("Starting-deck classification is low-confidence; inspect case-discovery.json before adaptation.")
    if target.get("target_score", 0) < 20:
        warnings.append("Target-template classification is low-confidence; inspect case-discovery.json before adaptation.")
    return target, source, warnings


def artifact_records(output: Path) -> list[dict[str, Any]]:
    rows = []
    for p in sorted(output.rglob("*")):
        if not p.is_file() or p.name in {"result.json", "contract-status.json"}:
            continue
        rows.append({"path": p.relative_to(output).as_posix(), "bytes": p.stat().st_size, "sha256": sha256(p),
                     "media_type": mimetypes.guess_type(p.name)[0] or "application/octet-stream"})
    return rows


def status_value(schema: Any, state: str) -> Any:
    if isinstance(schema, dict):
        enum = schema.get("enum")
        if isinstance(enum, list) and state not in enum:
            aliases = {"complete": ["success", "completed", "ok"], "partial": ["incomplete", "warning"], "failed": ["error", "failure"]}
            for candidate in aliases.get(state, []):
                if candidate in enum:
                    return candidate
            return schema_default(schema)
        if schema.get("type") == "object":
            return {"state": state, "message": "See limitations and validation artifacts."}
    return state


def compose_result(case: dict[str, Any], state: str, payload: dict[str, Any], draft: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    contract = case.get("output_contract") or case.get("outputContract") or {}
    fields = contract_fields(contract)
    required = required_fields(contract)
    case_id = case.get("case_id") or case.get("id") or "unknown-case"
    standard = {
        "case_id": case_id, "status": state, "summary": payload.get("summary"),
        "presentation": payload.get("presentation"), "editable_presentation": payload.get("presentation"),
        "primary_result": payload.get("presentation"), "artifacts": payload.get("artifacts", []),
        "sources": payload.get("sources", []), "source_index": payload.get("source_index"),
        "evidence": payload.get("evidence", []), "evidence_map": payload.get("evidence_map"),
        "speaker_notes": payload.get("speaker_notes"), "rendering": payload.get("rendering"),
        "validation": payload.get("validation"), "changes": payload.get("changes", []),
        "change_log": payload.get("changes", []), "uncertainty": payload.get("uncertainties", []),
        "uncertainties": payload.get("uncertainties", []), "limitations": payload.get("limitations", []),
        "exceptions": payload.get("limitations", []), "run_status": state,
        "quality_and_reproduction_evidence": {"validation": payload.get("validation"), "rendering": payload.get("rendering"), "source_index": payload.get("source_index")},
        "analysis_result": payload.get("presentation"), "result": payload.get("presentation"),
    }
    aliases = {norm(k): v for k, v in standard.items()}
    restrict = isinstance(contract, dict) and contract.get("additionalProperties") is False and bool(fields)
    result: dict[str, Any] = {} if restrict else {k: v for k, v in standard.items() if v is not None}
    unresolved=[]
    for field in fields:
        if draft and field in draft:
            result[field] = draft[field]
            continue
        value = standard.get(field, aliases.get(norm(field)))
        if value is None:
            if field in required:unresolved.append(field)
            value = schema_default(schema_for(contract, field))
        result[field] = value
    if draft:
        for key, value in draft.items():
            if not restrict or key in fields:
                result[key] = value
    for key in ('run_status','limitations','exceptions','artifacts','rendering','validation','presentation','editable_presentation'):
        if key in result:result[key]=standard[key]
    if "case_id" in result:
        result["case_id"] = case_id
    if "status" in result:
        result["status"] = status_value(schema_for(contract, "status"), state)
    missing = [f for f in required if f not in result]
    null_required = [f for f in required if result.get(f) is None]
    audit = {"contract_fields": fields, "required_fields": required, "additional_properties_false": restrict,
             "missing_required": missing, "null_required": null_required, "state": state,
             "unresolved_required":unresolved, "contract_covered": not missing and not null_required and not unresolved}
    return result, audit


def prepare(args: argparse.Namespace) -> int:
    input_dir, work, output = Path(args.input).resolve(), Path(args.work).resolve(), Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=True); output.mkdir(parents=True, exist_ok=True)
    case_path = Path(args.case).resolve() if args.case else None
    task_path = Path(args.task).resolve() if args.task else None
    case_path, task_path, case, rows = discover_case(input_dir, case_path, task_path)
    target, source, warnings = select_decks(rows)
    staged: dict[str, str | None] = {"target": None, "source_deck": None}
    stage = work / "staged"; stage.mkdir(parents=True, exist_ok=True)
    if target:
        destination = stage / "target.pptx"; shutil.copy2(target["path"], destination); staged["target"] = str(destination)
    if source:
        destination = stage / "starting.pptx"; shutil.copy2(source["path"], destination); staged["source_deck"] = str(destination)
    for row in rows:
        if target and row["path"] == target["path"]: row["selected_role"] = "target_template"
        elif source and row["path"] == source["path"]: row["selected_role"] = "starting_deck"
        else: row["selected_role"] = "supporting_source"
    source_index = {"schema": "academic-deck-source-index/v3", "case_id": case.get("case_id") or case.get("id"),
                    "input_root": str(input_dir), "case_path": str(case_path) if case_path else None,
                    "task_path": str(task_path) if task_path else None, "generated_at": now(), "files": rows}
    discovery = {"schema": "academic-deck-discovery/v3", "selected": staged,
                 "target_original": target["path"] if target else None, "source_deck_original": source["path"] if source else None,
                 "warnings": warnings, "candidate_presentations": [x for x in rows if x.get("kind") == "presentation"]}
    write_json(work / "source-index.json", source_index); write_json(work / "case-discovery.json", discovery)
    shutil.copy2(work / "source-index.json", output / "source-index.json")
    shutil.copy2(work / "case-discovery.json", output / "case-discovery.json")
    limitations = list(warnings)
    if not target: limitations.append("No target template is staged; adaptation cannot yet claim template compliance.")
    payload = {"summary": "Inputs were discovered and hashed; an early partial result was saved before deck adaptation.",
               "sources": [{"path": x["relative_path"], "sha256": x["sha256"], "role": x["selected_role"]} for x in rows],
               "source_index": "source-index.json", "artifacts": artifact_records(output),
               "uncertainties": warnings, "limitations": limitations,
               "changes": [{"time": now(), "action": "discovered and hashed actual case files without modifying inputs"},
                           {"time": now(), "action": "saved early partial result"}]}
    result, audit = compose_result(case, "partial", payload)
    write_json(output / "result.json", result); write_json(output / "contract-status.json", audit)
    print(json.dumps({"status": "prepared", "case": str(case_path) if case_path else None, "target": staged["target"],
                      "source_deck": staged["source_deck"], "files": len(rows), "early_result": str(output / "result.json")}, ensure_ascii=False))
    return 0 if target else 2


def consistent_export(output,run,render,validation):
    """Reject a previous run's reports even when the slide count is unchanged."""
    deck=output/'presentation.pptx';pdf=output/'presentation.pdf'
    if not deck.is_file() or not pdf.is_file():return False
    try:
        if not sha256(deck)==run['pptx_sha256']==render['input']['sha256']==validation['pptx']['sha256']:return False
        if not sha256(pdf)==render['pdf']['sha256']==validation['pdf']['sha256']:return False
        count=run['slide_count']
        if not count or count!=validation['pptx']['slide_count'] or count!=validation['pdf']['page_count']:return False
        pages=sorted((output/'previews').glob('*.png'))
        if len(pages)!=count:return False
        expected={f'slide-{i:02d}.png':sha256(output/'previews'/f'slide-{i:02d}.png') for i in range(1,count+1)}
        for records in (render['previews'],validation['png_previews']):
            if len(records)!=count or {Path(x['path']).name:x['sha256'] for x in records}!=expected:return False
        return True
    except (KeyError,TypeError,ValueError,OSError):return False


def finalize(args: argparse.Namespace) -> int:
    output = Path(args.output).resolve(); output.mkdir(parents=True, exist_ok=True)
    case_path = Path(args.case).resolve(); case = read_json(case_path, {}) or {}
    draft = read_json(Path(args.draft), {}) if args.draft else None
    run = read_json(output / "run-report.json", {}) or {}
    render = read_json(output / "render-manifest.json", {}) or {}
    validation = read_json(output / "validation-report.json", {}) or {}
    source_index = read_json(output / "source-index.json", {}) or {}
    presentation = "presentation.pptx" if (output / "presentation.pptx").is_file() else None
    limitations: list[Any] = []
    for obj in (run, render, validation):
        if isinstance(obj, dict):
            limitations.extend(obj.get("limitations", []) if isinstance(obj.get("limitations"), list) else [])
    if isinstance(validation, dict):
        limitations.extend(validation.get("blocking_issues", []) if isinstance(validation.get("blocking_issues"), list) else [])
    if not presentation:
        state = "failed"
        limitations.append("Editable presentation is missing.")
    elif run.get("status") == "complete" and render.get("status") == "complete" and validation.get("status") == "pass":
        if consistent_export(output,run,render,validation):
            state='complete'
        else:
            state='partial'
            limitations.append('Export files or hashes do not match the current deck; rerun export and validation in a clean directory.')
    else:
        state = "partial"
    if not source_index.get('files') or source_index.get('case_id')!=(case.get('case_id') or case.get('id')):
        limitations.append('Source index is missing or belongs to another case.')
        if state=='complete':state='partial'
    changes = read_json(output / "change-log.json", []) or []
    sources = [{"path": x.get("relative_path"), "sha256": x.get("sha256"), "role": x.get("selected_role")}
               for x in source_index.get("files", [])] if isinstance(source_index, dict) else []
    payload = {"summary": "Template-native editable academic presentation compiled with source, preservation, render, and validation records.",
               "presentation": presentation, "artifacts": artifact_records(output), "sources": sources,
               "source_index": "source-index.json" if (output / "source-index.json").is_file() else None,
               "evidence": read_json(output / "evidence-map.json", {}).get("slides", []) if (output / "evidence-map.json").is_file() else [],
               "evidence_map": "evidence-map.json" if (output / "evidence-map.json").is_file() else None,
               "speaker_notes": "speaker-notes.json" if (output / "speaker-notes.json").is_file() else None,
               "rendering": "render-manifest.json" if (output / "render-manifest.json").is_file() else None,
               "validation": "validation-report.json" if (output / "validation-report.json").is_file() else None,
               "changes": changes if isinstance(changes, list) else [],
               "uncertainties": [{'slide':row.get('slide'),'uncertainty':row.get('uncertainty')} for row in read_json(output/'evidence-map.json',{}).get('slides',[]) if row.get('uncertainty')], "limitations": limitations}
    result, audit = compose_result(case, state, payload, draft if isinstance(draft, dict) else None)
    if not audit["contract_covered"] and state == "complete":
        limitations.append("One or more required output-contract fields could not be populated.")
        state = "partial"; result, audit = compose_result(case, state, payload, draft if isinstance(draft, dict) else None)
    write_json(output / "result.json", result); write_json(output / "contract-status.json", audit)
    print(json.dumps({"status": state, "presentation": presentation, "contract_covered": audit["contract_covered"],
                      "artifacts": len(payload["artifacts"]), "result": str(output / "result.json")}, ensure_ascii=False))
    return 0 if state == "complete" and audit["contract_covered"] else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare", help="discover inputs, stage decks, hash sources, and save an early partial result")
    p.add_argument("--input", default="/input"); p.add_argument("--case"); p.add_argument("--task")
    p.add_argument("--work", default="/app/work"); p.add_argument("--output", default="/app/output"); p.set_defaults(func=prepare)
    f = sub.add_parser("finalize", help="assemble result.json from actual sidecars while preserving the case contract")
    f.add_argument("--case", default="/input/case.json"); f.add_argument("--output", default="/app/output")
    f.add_argument("--draft", help="optional Agent-authored JSON merged only into contract-allowed fields")
    f.set_defaults(func=finalize)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        return args.func(args)
    except Exception as exc:
        output = Path(getattr(args, "output", "/app/output")); output.mkdir(parents=True, exist_ok=True)
        write_json(output / "result.json", {"case_id": None, "status": "failed",
                   "summary": "Deck workflow failed before a usable final bundle was completed.",
                   "error": {"type": type(exc).__name__, "message": str(exc)},
                   "limitations": ["No completion claim is made; inspect the error and retained partial artifacts."],
                   "changes": [{"time": now(), "action": "failure recorded"}]})
        raise


if __name__ == "__main__":
    raise SystemExit(main())
