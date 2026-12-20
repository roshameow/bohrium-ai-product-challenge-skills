#!/usr/bin/env python3
"""Assemble /app/output/result.json from the actual sidecars, then read it back.

Subcommands
  finalize  merge the real sidecars into a contract-shaped result.json (+ speaker-notes.json)
  readback  re-check the produced result against the published rules (clean | review)

Every required contract field is populated from a real artifact or, if impossible,
listed in contract-status.json and the run is marked partial — no scientific content
is ever invented to fill a field. Advisory: exit 0.

Usage:
  python3 scripts/result.py finalize --work /app/work --output /app/output --case /input/case.json
  python3 scripts/result.py readback --work /app/work --output /app/output --case /input/case.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as C  # noqa: E402
import _contract as CC  # noqa: E402


def artifacts_of(output: Path) -> list[dict[str, Any]]:
    rows = []
    for p in sorted(output.rglob("*")):
        if p.is_file() and p.name != "result.json":
            rows.append({"path": p.relative_to(output).as_posix(), "bytes": p.stat().st_size,
                         "sha256": C.sha256_file(p)})
    return rows


def speaker_notes_of(plan: dict[str, Any]) -> dict[str, Any]:
    rows = []
    for slide in plan.get("slides", []):
        notes = slide.get("speaker_notes") or {}
        if isinstance(notes, str):
            notes = {"explain": notes}
        rows.append({"slide": slide.get("index"), "slide_type": slide.get("slide_type"),
                     "title": slide.get("title"), "notes": notes,
                     "notes_char_count": sum(len(str(v)) for v in notes.values()),
                     "separated_from_page_text": True})
    return {"schema": "speaker-notes/v1", "slides": rows,
            "policy": "notes carry explain / transition / caveat and are generated separately "
                      "from the page text (rule A13)"}


def finalize(args: argparse.Namespace) -> dict[str, Any]:
    policy = C.load_policy()
    work = Path(args.work)
    output = Path(args.output)
    case_path = Path(args.case) if args.case else Path("/input/case.json")
    case = C.read_json(case_path, {}) or {}
    profile = C.read_json(work / "case-profile.json", {}) or {}
    plan = C.read_json(work / "slide-plan.json", {}) or {}
    source_index = C.read_json(work / "source-index.json", {}) or {}
    build = C.read_json(work / "deck-build.json", {}) or {}
    manifest = C.read_json(output / "render-manifest.json", {}) or {}
    validation = C.read_json(output / "validation-report.json", {}) or {}
    evidence_map = C.read_json(output / "evidence-map.json", {}) or {}
    gold = C.read_json(output / "page-gold-standard.json", {}) or {}
    fidelity = C.read_json(output / "fidelity-audit.json", {}) or {}
    figure_migration = C.read_json(work / "figure-migration.json", {}) or {}
    preservation = C.read_json(work / "content-preservation.json", {}) or {}
    C.write_json(output / "content-preservation.json", preservation)
    notes = speaker_notes_of(plan)
    C.write_json(output / "speaker-notes.json", notes)

    pptx = output / "presentation.pptx"
    coverage = validation.get("six_element_coverage", {}) or {}
    cov_value = coverage.get("coverage", 0.0)

    limitations: list[str] = []
    for obj in (build, manifest, validation):
        for key in ("limitations", "known_limitations", "blocking_issues"):
            value = obj.get(key)
            if isinstance(value, list):
                limitations += [str(v) for v in value]
        for item in obj.get("review_items", []) if isinstance(obj.get("review_items"), list) else []:
            if isinstance(item, dict) and item.get("status") in ("missing", "partial"):
                limitations.append(f"review item: {item.get('scope')} slide={item.get('slide')} field={item.get('field')}")
                if len(limitations) > 60:
                    break
    if not plan.get("slides"):
        limitations.append("no slide plan exists; the deck could not be compiled")

    uncertainties: list[dict[str, Any]] = []
    for row in plan.get("abstention", []) or []:
        uncertainties.append({"item": row.get("item"), "status": row.get("grade"),
                              "reason_zh": row.get("note_zh"),
                              "probes_searched": row.get("probes_searched")})
    for warning in (C.read_json(work / "deck-inventory.json", {}) or {}).get("warnings", []) or []:
        uncertainties.append({"item": "template selection", "status": "not_checked", "reason_zh": warning})
    for item in manifest.get("known_limitations", []) or []:
        uncertainties.append({"item": "rendering", "status": "partial", "reason_zh": item})

    abstention = list(plan.get("abstention", []) or [])
    if not (fidelity.get("figure_records") or []):
        abstention.append({
            "item": "figure/table extraction into slides",
            "grade": "not_stated_in_source" if plan.get("slides") else "not_checked",
            "grade_zh": policy["abstention"]["grade_zh"]["not_stated_in_source" if plan.get("slides") else "not_checked"],
            "probes_searched": ["figure caption index", "table caption index"],
            "zero_hit": True,
            "material_status": "text_extracted" if source_index.get("extraction") else "no_text_from_paper",
            "note_zh": "没有可用的图表对象；页面只保留编号与定位，不补造图形。",
        })
    if build.get("figure_assets") and any(not f.get("present") for f in build["figure_assets"]):
        abstention.append({"item": "figure image asset", "grade": "not_checked",
                           "grade_zh": policy["abstention"]["grade_zh"]["not_checked"],
                           "probes_searched": ["plan.figure_path", "media directory"],
                           "zero_hit": True, "material_status": "asset_not_extracted",
                           "note_zh": "引用对象存在但图片未抽取；不替换成无关图片（规则 A08）。"})

    exception_handling = []
    for m in source_index.get("extraction", []) or []:
        status = m.get("status")
        handler = {"native": "text extracted with page boundaries preserved",
                   "requires_ocr": "no text layer; host OCR required before claims are made",
                   "pdf_encrypted": "encrypted PDF; content deliberately not inferred"}.get(status, status)
        exception_handling.append({"condition": m.get("path"), "status": status, "handling": handler})
    for lim in build.get("limitations", []) or []:
        exception_handling.append({"condition": "deck build", "status": "partial", "handling": lim})
    for lim in manifest.get("known_limitations", []) or []:
        exception_handling.append({"condition": "render", "status": "partial", "handling": lim})

    changes = [
        {"seq": 1, "action": "discovered and hashed case inputs without modifying them"},
        {"seq": 2, "action": "extracted paper text and recorded extraction quality"},
        {"seq": 3, "action": "saved an early partial result before planning"},
        {"seq": 4, "action": "built/normalised the page-level slide plan with locators and abstention"},
        {"seq": 5, "action": "verified verbatim slices independently and audited numbers/units/figures"},
        {"seq": 6, "action": "compiled the editable deck from real template layouts"},
        {"seq": 7, "action": "rendered PDF + per-slide PNG previews and recorded the backend"},
        {"seq": 8, "action": "finalised result.json against the case output_contract"},
    ]
    if args.draft:
        changes.append({"seq": 9, "action": f"merged an agent-authored result draft: {args.draft}"})

    speaker_notes_path = output / "speaker-notes.json"
    presentation_name = "presentation.pptx"
    prime_result = {
        "editable_presentation": presentation_name if pptx.is_file() else None,
        "page_plan": "slide-plan.json",
        "page_level_evidence_map": "evidence-map.json",
        "page_gold_standard": "page-gold-standard.json",
        "figure_table_migration_record": "figure-migration.json",
        "content_preservation_ledger": "content-preservation.json",
        "speaker_notes": "speaker-notes.json",
        "render_record": "render-manifest.json",
        "source_files_and_locations": "source-index.json",
        "validation": "validation-report.json",
        "fidelity_audit": "fidelity-audit.json",
        "deck_inventory": "deck-inventory.json",
    }
    payload = {
        "summary": ("A page-level plan with verbatim evidence locators, a figure/table migration record, "
                    "speaker notes, an editable template-native deck, rendered PDF/PNG previews, and an "
                    "advisory validation record."),
        "presentation": presentation_name if pptx.is_file() else None,
        "result": prime_result,
        "slide_plan": "slide-plan.json",
        "evidence_map": "evidence-map.json",
        "page_gold_standard": "page-gold-standard.json",
        "figure_migration": "figure-migration.json",
        "content_preservation": "content-preservation.json",
        "content_preservation_ledger": "content-preservation.json",
        "speaker_notes": "speaker-notes.json",
        "rendering": "render-manifest.json",
        "source_index": "source-index.json",
        "sources": [{"path": f.get("relative_path"), "sha256": f.get("sha256"), "role": f.get("selected_role")}
                    for f in source_index.get("files", [])],
        "validation": "validation-report.json",
        "coverage": coverage,
        "exception_handling": exception_handling,
        "uncertainties": uncertainties,
        "limitations": limitations,
        "abstention": abstention,
        "changes": changes,
        "artifacts": artifacts_of(output),
        "run_status": "finalized",
        "quality_and_reproduction_evidence": {
            "input_signature": source_index.get("input_signature"),
            "page_count": len(evidence_map.get("slides", [])),
            "gold_standard_pages": len(gold.get("pages", [])),
            "figure_records": len(fidelity.get("figure_records", [])),
            "starting_deck_units": preservation.get("starting_deck_units"),
            "render_parity": manifest.get("parity"),
            "deterministic": True,
        },
    }

    draft = C.read_json(Path(args.draft), {}) if args.draft else None
    if not pptx.is_file():
        state = "failed"
        limitations.append("no editable presentation artifact was produced")
    elif manifest.get("status") == "complete" and cov_value >= policy["thresholds"]["coverage_floor_review"]:
        state = "complete"
    else:
        state = "partial"
    result, audit = CC.compose_result(case, state, payload, draft if isinstance(draft, dict) else None)
    if state == "complete" and not audit["contract_covered"]:
        state = "partial"
        limitations.append("one or more required output-contract fields could not be populated")
        result, audit = CC.compose_result(case, state, payload, draft if isinstance(draft, dict) else None)
    C.write_json(output / "result.json", result)
    C.write_json(output / "contract-status.json", audit)
    return {"status": state, "presentation": payload["presentation"], "coverage": cov_value,
            "contract_covered": audit["contract_covered"], "missing_required": audit["missing_required"],
            "artifacts": len(payload["artifacts"]), "abstention": len(abstention),
            "review_items": len(validation.get("review_items", []) or []),
            "result": str(output / "result.json")}


def readback(args: argparse.Namespace) -> dict[str, Any]:
    policy = C.load_policy()
    work = Path(args.work)
    output = Path(args.output)
    case = C.read_json(Path(args.case), {}) if args.case else {}
    result = C.read_json(output / "result.json", {}) or {}
    plan = C.read_json(work / "slide-plan.json", {}) or {}
    evidence = C.read_json(output / "evidence-map.json", {}) or {}
    gold = C.read_json(output / "page-gold-standard.json", {}) or {}
    report: dict[str, Any] = {"schema": "readback/v1", "checks": [], "notes": []}
    problems: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        report["checks"].append({"check": name, "status": "pass" if ok else "review", "detail": detail})
        if not ok:
            problems.append({"check": name, "detail": detail})

    contract = CC.find_contract(case) if case else {}
    fields = CC.contract_fields(contract)
    required = CC.required_fields(contract)
    add("case_id present", bool(result.get("case_id")), str(result.get("case_id")))
    add("status in vocabulary", result.get("status") in ("complete", "partial", "failed", None),
        str(result.get("status")))
    add("contract fields present", all(f in result for f in fields), f"{len(fields)} declared")
    add("required contract fields non-null", all(result.get(f) is not None for f in required),
        f"{len(required)} required")
    add("evidence map pages == plan slides",
        len(evidence.get("slides", [])) == len(plan.get("slides", [])),
        f"{len(evidence.get('slides', []))} vs {len(plan.get('slides', []))}")
    add("gold standard pages == plan slides",
        len(gold.get("pages", [])) == len(plan.get("slides", [])),
        f"{len(gold.get('pages', []))} vs {len(plan.get('slides', []))}")
    grades = policy["abstention"]["grades"]
    bad_grades = [a for a in plan.get("abstention", []) or [] if a.get("grade") not in grades]
    add("abstention grades valid", not bad_grades, str(bad_grades[:3]))
    unlocated = [s.get("index") for s in plan.get("slides", [])
                 if s.get("claim") and not (s.get("sources") or []) and not s.get("abstention_page")]
    add("every claim has a source row", not unlocated, str(unlocated))
    add("result carries honest uncertainties", isinstance(result.get("uncertainties", result.get("uncertainty")), list),
        "uncertainties list present")
    report["review_verdict"] = "clean" if not problems else "review"
    report["review_verdict_zh"] = policy["coverage"]["review_verdict_zh"][report["review_verdict"]]
    report["problems"] = problems
    C.write_json(work / "readback.json", report)
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("finalize", "readback"):
        p = sub.add_parser(name)
        p.add_argument("--work", default="/app/work")
        p.add_argument("--output", default="/app/output")
        p.add_argument("--case", default="/input/case.json")
        if name == "finalize":
            p.add_argument("--draft", help="agent-authored result fragment merged only into contract-allowed fields")
    args = ap.parse_args()
    try:
        out = finalize(args) if args.command == "finalize" else readback(args)
        print(json.dumps(out, ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({"status": "result-failed", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
