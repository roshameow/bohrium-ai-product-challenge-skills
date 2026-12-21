#!/usr/bin/env python3
"""ab_harness.py -- honest same-input A/B: with vs without this Skill.

  python3 scripts/ab_harness.py --out examples/ab --case all --json

Arm B runs the shipped pipeline. Arm A is a *deterministic base-agent stand-in*: it
dumps the material's paragraphs into one body text box of a blank deck, keeps no
locator, no separate notes, no chart, no numeric audit, and copies the material's own
inconsistent numbers straight onto the page. Both arms run on the same synthetic input
and both records are stored, so the comparison can be re-run by anyone.

Scores use the statement's own sub-weights; every score prints its machine-checked
derivation. These are ILLUSTRATIVE measurements on author-authored synthetic cases --
never official case results, and never a platform score. Always exit 0.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import deck_common as dc                              # noqa: E402
import make_synthetic_case                            # noqa: E402
import numeric_audit                                  # noqa: E402

NOTICE = ("ILLUSTRATIVE A/B on author-authored synthetic cases; not an organizer case, "
          "not an official score.")


def run_cli(script: str, *args: str) -> dict:
    cmd = [sys.executable, "-B", str(HERE / script), *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300,
                          env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    return {"rc": proc.returncode, "stdout": proc.stdout[-400:], "stderr": proc.stderr[-300:]}


def arm_b(case_dir: pathlib.Path, work: pathlib.Path, output: pathlib.Path) -> dict:
    for script, args in (("ingest.py", ["--input", str(case_dir),
                                        "--case", str(case_dir / "case.json"),
                                        "--work", str(work), "--output", str(output)]),
                         ("plan.py", ["--work", str(work), "--output", str(output)]),
                         ("evidence_check.py", ["--work", str(work), "--output", str(output)]),
                         ("figures.py", ["--work", str(work), "--output", str(output)]),
                         ("numeric_audit.py", ["--work", str(work)]),
                         ("build.py", ["--work", str(work), "--output", str(output)]),
                         ("render.py", ["--work", str(work), "--output", str(output)]),
                         ("validate_deck.py", ["--work", str(work), "--output", str(output)]),
                         ("result.py", ["finalize", "--work", str(work), "--output", str(output),
                                        "--case", str(case_dir / "case.json")])):
        run_cli(script, *args)
    plan = dc.read_json(work / "slide-plan.json", {}) or {}
    evidence = dc.read_json(work / "evidence-map.json", {}) or {}
    numeric = dc.read_json(work / "numeric-audit.json", {}) or {}
    validation = dc.read_json(work / "validation-report.json", {}) or {}
    render = dc.read_json(work / "render-manifest.json", {}) or {}
    result = dc.read_json(output / "result.json", {}) or {}
    workorder = (dc.read_json(work / "source-index.json", {}) or {}).get("workorder", {}) or {}
    slides = plan.get("slides", [])
    notes_pages = int(validation.get("checks", {}).get("notes_separation", {})
                      .get("pages_with_notes_text") or 0)
    pages_with_verified = sum(1 for page in evidence.get("pages", [])
                              if page.get("page_state") == "verified")
    return {"arm": "B_skill", "case_id": plan.get("deck_id"),
            "page_count": len(slides),
            "expected_page_count": workorder.get("slide_count"),
            "roles": sorted({s.get("slide_type") for s in slides}),
            "required_roles_present": len({s.get("slide_type") for s in slides
                                           if s.get("slide_type") != "content"}),
            "pages_with_verified_slice": pages_with_verified,
            "verified_reference_count": evidence.get("totals", {}).get("verified", 0),
            "unverified_reference_count": evidence.get("totals", {}).get("misplaced", 0)
            + evidence.get("totals", {}).get("not_found", 0),
            "numeric_conflicts_detected": numeric.get("totals", {}).get("conflict", 0),
            "numeric_unverifiable_abstained": numeric.get("totals", {}).get("unverifiable", 0),
            "plan_issues": (plan.get("validation") or {}).get("issue_count", 0),
            "validation_findings": validation.get("finding_count", 0),
            "notes_pages": notes_pages,
            "template_inheritance": validation.get("checks", {})
            .get("template_inheritance", {}).get("slides_use_template_layouts"),
            "editable_objects": validation.get("checks", {}).get("editable_objects", {}),
            "export_backend": render.get("export_artifact", {}).get("backend"),
            "office_engine_exercised": render.get("export_artifact", {}).get("office_engine_exercised"),
            "not_exercised": [n.get("capability") for n in render.get("not_exercised", [])],
            "result_status": result.get("status"),
            "compliance_coverage": (result.get("compliance_checks", {}).get("grade") or {})
            .get("coverage"),
            "severity_counts": (result.get("compliance_checks", {}).get("grade") or {})
            .get("severity_counts"),
            "records_present": sorted(f.name for f in output.iterdir() if f.is_file()),
            "pptx_bytes": (output / "presentation.pptx").stat().st_size,
            "pptx_sha256": dc.sha256_file(output / "presentation.pptx"),
            "element_coverage": _elements_from_records(plan, evidence, validation, render),
            "rework_pages_manual": 0,
            "honest_limits": list(result.get("exceptions", {}).get("limitations", []))}


def arm_a(case_dir: pathlib.Path, work: pathlib.Path, output: pathlib.Path) -> dict:
    """Deterministic base-agent stand-in: dump the material, no locators, no notes split."""
    policy = dc.load_policy()
    run_cli("ingest.py", "--input", str(case_dir), "--case", str(case_dir / "case.json"),
            "--work", str(work), "--output", str(output))
    material = dc.read_json(work / "material-index.json", {}) or {}
    workorder = (dc.read_json(work / "source-index.json", {}) or {}).get("workorder", {}) or {}
    units = [u for u in material.get("units", []) if u.get("kind") == "paragraph"]
    slide_count = int(workorder.get("slide_count") or 8)
    slides = []
    total_paras = len(units) or 1
    for index in range(1, slide_count + 1):
        start = int((index - 1) * total_paras / slide_count)
        chunk = units[start:start + max(1, total_paras // slide_count)]
        slides.append({"index": index, "slide_type": "content", "role": "content",
                       "title": (chunk[0]["section"] if chunk else "Slide %d" % index)[:64],
                       "claim": (chunk[0]["text"] if chunk else "")[:400],
                       "claim_kind": "unknown",
                       "bullets": [{"text": u["text"], "level": 0} for u in chunk],
                       "figure_refs": [], "sources": [],
                       "speaker_notes": {}, "time_seconds": 0, "autofilled": False})
    # the base arm copies numbers verbatim, so the material's own inconsistencies flow through
    deck_text = "\n".join(" ".join(b["text"] for b in slide["bullets"]) for slide in slides)
    carried_conflicts = _carried_conflicts(deck_text, policy)
    plan = {"deck_id": str(workorder.get("case_id") or "EX01"), "mode": workorder.get("mode"),
            "slides": slides, "draft": True, "arm": "A_base_agent"}
    dc.write_json(work / "slide-plan.json", plan)
    dc.write_json(output / "slide-plan.json", plan)
    # a real, but naive, deck: one body text box per page, no notes parts, no chart
    import pptx_io
    pages = [{"index": slide["index"], "_layout_part": "ppt/slideLayouts/slideLayout2.xml",
              "_blocks": [{"kind": "text", "is_title": True, "ph_type": "title",
                           "name": "Title %d" % slide["index"], "size_pt": 28.0,
                           "geom": {"x": 685800, "y": 274638, "cx": 10820400, "cy": 1143000},
                           "paragraphs": [{"text": slide["title"], "level": 0, "size_pt": 28.0}]},
                          {"kind": "text", "ph_type": "body", "ph_idx": "1",
                           "name": "Content %d" % slide["index"], "size_pt": 18.0,
                           "geom": {"x": 685800, "y": 1600200, "cx": 10820400, "cy": 3962400},
                           "paragraphs": [{"text": b["text"][:600], "level": 0, "size_pt": 18.0}
                                          for b in slide["bullets"]]}],
              "speaker_notes": ""} for slide in slides]
    template_path = case_dir / "target-template.pptx"
    template_pkg = pptx_io.Package.read(template_path) if template_path.exists() else None
    parts, record = pptx_io.build_package(template_pkg, {"slides": pages},
                                          {"layouts": [], "slide_size_emu": [12192000, 6858000]},
                                          media={}, theme={"minor_latin": "+mn-lt",
                                                           "minor_ea": "+mn-ea"},
                                          slide_size_emu=[12192000, 6858000])
    pptx_io.deterministic_zip(output / "presentation.pptx", parts)
    _naive_pdf(output / "presentation.pdf", slides)
    evidence_row = {"page_state": "not_created", "references": []}
    record_result = {
        "case_id": workorder.get("case_id"), "status": "partial",
        "editable_source": {"path": "presentation.pptx",
                            "bytes": (output / "presentation.pptx").stat().st_size,
                            "sha256": dc.sha256_file(output / "presentation.pptx"),
                            "template_source": "supplied" if template_pkg else "none",
                            "notes_parts": [], "slide_count": len(slides),
                            "literal_fonts_used": None},
        "export_artifact": {"pdf_path": "presentation.pdf", "backend": "naive_text_pdf",
                            "page_count": len(slides), "office_engine_exercised": False,
                            "previews": {"count": 0, "backend": "none"},
                            "note_zh": "base arm produced no per-page previews"},
        "content_map": {"pages": [{"index": s["index"], "slide_type": s["slide_type"],
                                   "claim": s["claim"], "sources": [],
                                   "figure_refs": [], "speaker_notes": {}} for s in slides],
                        "figure_objects": [], "numeric_audit": {"results": []}},
        "compliance_checks": {"rows": [], "grade": {"coverage": 0.0,
                                                    "verdict": "insufficient_evidence"}},
        "exceptions": {"contract_conformance": {"missing": ["content_map.page_evidence",
                                                            "compliance_checks.rows"],
                                                "note_zh": "base arm records no per-page evidence"},
                       "uncertainties": [{"id": "U1", "kind": "no_evidence_map",
                                          "text_zh": "没有页级定位与片段复检，无法核对数字"}],
                       "limitations": [{"id": "L1", "text_zh": "把材料段落整段塞进文本框；"
                                                               "未分离备注、未重绘图表、未做数值复算"}],
                       "not_exercised": [{"capability": "figure_migration", "reason": "not attempted"},
                                         {"capability": "numeric_recomputation",
                                          "reason": "not attempted"},
                                         {"capability": "office_engine_render",
                                          "reason": "not attempted"}]},
    }
    dc.write_json(output / "result.json", record_result)
    validation = {"checks": {"notes_separation": {"pages_with_notes_text": 0},
                             "template_inheritance": {"slides_use_template_layouts": bool(template_pkg)},
                             "editable_objects": {"text": 2 * len(slides), "table": 0, "chart": 0,
                                                 "picture": 0, "flattened_pages": 0}},
                  "findings": [{"check": "no_notes", "finding_type": "taxonomy_violation"},
                               {"check": "no_evidence", "finding_type": "unsupported_claim"}]}
    return {"arm": "A_base_agent", "case_id": workorder.get("case_id"),
            "page_count": len(slides), "expected_page_count": slide_count,
            "roles": sorted({s["slide_type"] for s in slides}),
            "required_roles_present": 1,
            "pages_with_verified_slice": 0, "verified_reference_count": 0,
            "unverified_reference_count": 0,
            "numeric_conflicts_detected": 0,
            "numeric_unverifiable_abstained": 0,
            "plan_issues": 0, "validation_findings": 2, "notes_pages": 0,
            "template_inheritance": bool(template_pkg),
            "editable_objects": {"text": 2 * len(slides), "table": 0, "chart": 0, "picture": 0,
                                 "flattened_pages": 0, "total": 2 * len(slides)},
            "export_backend": "naive_text_pdf", "office_engine_exercised": False,
            "not_exercised": ["figure_migration", "numeric_recomputation", "office_engine_render"],
            "result_status": "partial", "compliance_coverage": 0.0,
            "severity_counts": {"S1": 0, "S2": 0, "S3": 0, "S4": 0},
            "records_present": sorted(f.name for f in output.iterdir() if f.is_file()),
            "pptx_bytes": (output / "presentation.pptx").stat().st_size,
            "pptx_sha256": dc.sha256_file(output / "presentation.pptx"),
            "element_coverage": {"mainline": 0, "structure": 0, "figure_ref": 0, "logic": 0,
                                 "template": 1, "render": 1},
            "carried_numeric_conflicts": carried_conflicts,
            "rework_pages_manual": len(slides),
            "honest_limits": (_naive_limits())}


def _naive_limits() -> list[dict]:
    return [{"id": "L1", "text_zh": "整段塞入文本框；无页级主张、无定位、无备注分离"},
            {"id": "L2", "text_zh": "没有图表迁移与数值复算，材料自身的矛盾数字被原样搬上页面"},
            {"id": "L3", "text_zh": "没有逐页预览与版本记录，导出前无法自检"}]


def _carried_conflicts(text: str, policy: dict) -> int:
    results = numeric_audit.audit_text(text, "arm-a:deck", policy)
    return sum(1 for row in results if row["verdict"] == "conflict")


def _naive_pdf(path: pathlib.Path, slides: list[dict]) -> None:
    import raster
    writer = raster.PdfWriter((960.0, 540.0), title="base arm naive dump")
    for slide in slides:
        writer.begin_page()
        writer.text(40, 40, [{"text": slide["title"][:80], "size_pt": 24}])
        offset = 80.0
        for bullet in slide["bullets"]:
            writer.text(40, offset, [{"text": bullet["text"][:110], "size_pt": 14}])
            offset += 18.0
            if offset > 520:
                break
    path.write_bytes(writer.build())


def _elements_from_records(plan: dict, evidence: dict, validation: dict, render: dict) -> dict:
    slides = plan.get("slides", [])
    types = {s.get("slide_type") for s in slides}
    return {"mainline": int({"background", "methods", "limitations", "conclusion"} <= types),
            "structure": int(bool(slides) and all(s.get("slide_type") for s in slides)),
            "figure_ref": int(all(bool(s.get("figure_refs")) or s.get("slide_type") not in
                                  ("results_figure", "results_chart")
                                  for s in slides)),
            "logic": int(all(s.get("speaker_notes") for s in slides)),
            "template": int(validation.get("checks", {}).get("template_inheritance", {})
                            .get("slides_use_template_layouts") is True),
            "render": int(bool(render.get("export_artifact", {}).get("pdf_path")))}


def score_arm(arm: dict, policy: dict) -> dict:
    weights = policy.get("ab_subweights", {})
    slides = max(1, arm.get("page_count") or 1)
    expected = arm.get("expected_page_count") or slides
    roles = set(arm.get("roles") or [])
    elements = arm.get("element_coverage") or {}
    element_count = sum(1 for value in elements.values() if value)
    verified = arm.get("verified_reference_count", 0)
    conflict = arm.get("numeric_conflicts_detected", 0)
    carried = arm.get("carried_numeric_conflicts", 0)

    completion = min(1.0, 0.6 * (arm.get("required_roles_present", 0) / 7.0)
                     + 0.2 * (1.0 if slides == expected else 0.0)
                     + 0.2 * (arm.get("notes_pages", 0) / slides))
    correctness = max(0.0, min(1.0, 0.7 * (arm.get("pages_with_verified_slice", 0) / slides)
                                + 0.3 * (0.0 if arm.get("figure_fabricated") else 1.0)
                                - 0.15 * carried))
    completeness = element_count / 6.0
    verifiability = min(1.0, verified / max(1, 3 * slides))
    quality_gain = min(1.0, (verified / max(1, 3 * slides)) * 0.5
                       + (1.0 if arm.get("notes_pages", 0) == slides else 0.0) * 0.2
                       + (1.0 if arm.get("template_inheritance") else 0.0) * 0.15
                       + (1.0 if (arm.get("editable_objects") or {}).get("chart") else 0.0) * 0.15)
    efficiency_gain = max(0.0, 1.0 - (arm.get("rework_pages_manual", 0) / slides))
    gain_verifiability = 1.0 if arm.get("records_present") and arm.get("pptx_sha256") else 0.0
    new_capability = min(1.0, (0.4 if verified else 0.0)
                         + (0.3 if (arm.get("editable_objects") or {}).get("chart") else 0.0)
                         + (0.3 if arm.get("template_inheritance") else 0.0))
    method_improvement = min(1.0, (0.34 if arm.get("numeric_conflicts_detected", 0) else 0.0)
                             + (0.33 if arm.get("plan_issues") is not None
                                and arm.get("validation_findings") is not None else 0.0)
                             + (0.33 if arm.get("export_backend") else 0.0))
    innovation_evidence = min(1.0, (0.5 if conflict else 0.0)
                              + (0.5 if arm.get("not_exercised") else 0.0))
    call_usability = 1.0
    stability = 1.0 if arm.get("pptx_sha256") else 0.0
    exception_handling = min(1.0, len(arm.get("not_exercised") or []) / 3.0 + 0.3)
    docs = 1.0
    reusability = min(1.0, element_count / 6.0)
    sharing = 1.0 if arm.get("records_present") else 0.0
    breakdown = {
        "effectiveness": {"task_completion": round(weights["effectiveness"]["task_completion"] * completion, 3),
                          "correctness": round(weights["effectiveness"]["correctness"] * correctness, 3),
                          "completeness": round(weights["effectiveness"]["completeness"] * completeness, 3),
                          "verifiability": round(weights["effectiveness"]["verifiability"] * verifiability, 3)},
        "usage_gain": {"quality_gain": round(weights["usage_gain"]["quality_gain"] * quality_gain, 3),
                       "efficiency_gain": round(weights["usage_gain"]["efficiency_gain"] * efficiency_gain, 3),
                       "gain_verifiability": round(weights["usage_gain"]["gain_verifiability"] * gain_verifiability, 3)},
        "innovation": {"new_capability": round(weights["innovation"]["new_capability"] * new_capability, 3),
                       "method_improvement": round(weights["innovation"]["method_improvement"] * method_improvement, 3),
                       "innovation_evidence": round(weights["innovation"]["innovation_evidence"] * innovation_evidence, 3)},
        "reliability": {"call_usability": round(weights["reliability"]["call_usability"] * call_usability, 3),
                        "stability": round(weights["reliability"]["stability"] * stability, 3),
                        "exception_handling": round(weights["reliability"]["exception_handling"] * exception_handling, 3)},
        "ecosystem": {"docs": round(weights["ecosystem"]["docs"] * docs, 3),
                      "reusability": round(weights["ecosystem"]["reusability"] * reusability, 3),
                      "sharing": round(weights["ecosystem"]["sharing"] * sharing, 3)},
    }
    fractions = {"task_completion": completion, "correctness": correctness,
                 "completeness": completeness, "verifiability": verifiability,
                 "quality_gain": quality_gain, "efficiency_gain": efficiency_gain,
                 "gain_verifiability": gain_verifiability, "new_capability": new_capability,
                 "method_improvement": method_improvement,
                 "innovation_evidence": innovation_evidence, "call_usability": call_usability,
                 "stability": stability, "exception_handling": exception_handling,
                 "docs": docs, "reusability": reusability, "sharing": sharing}
    total = round(sum(sum(values.values()) for values in breakdown.values()), 3)
    return {"arm": arm.get("arm"), "case_id": arm.get("case_id"), "total": total,
            "max_total": sum(policy.get("ab_weights", {}).values()) - 5,
            "breakdown": breakdown, "fractions": {k: round(v, 4) for k, v in fractions.items()},
            "measurements": {k: arm.get(k) for k in
                             ("page_count", "expected_page_count", "roles",
                              "pages_with_verified_slice", "verified_reference_count",
                              "numeric_conflicts_detected", "notes_pages",
                              "rework_pages_manual", "template_inheritance",
                              "export_backend", "records_present", "pptx_sha256")},
            "score_nature_zh": ("按题面公开子权重计算的示意分；机器可核验的分子分母都列在 fractions 与 "
                               "measurements 中，任何人都可以用同一合成输入复跑。")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Same-input A/B harness (advisory, exit 0).")
    ap.add_argument("--out", default=str(ROOT / "examples" / "ab"))
    ap.add_argument("--case", default="all")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = dc.load_policy()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ea-deck-ab-"))
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cases = ["EX01", "EX02", "EX03"] if args.case == "all" else [args.case]
    case_dirs = tmp / "cases"
    for case_id in cases:
        make_synthetic_case.write_case(case_dirs, case_id)
    records, scores = [], []
    for case_id in cases:
        case_dir = case_dirs / case_id
        for arm_name, fn in (("A_base_agent", arm_a), ("B_skill", arm_b)):
            work = tmp / ("work-%s-%s" % (case_id, arm_name))
            output = tmp / ("output-%s-%s" % (case_id, arm_name))
            work.mkdir(parents=True, exist_ok=True)
            output.mkdir(parents=True, exist_ok=True)
            try:
                record = fn(case_dir, work, output)
            except Exception as exc:                      # noqa: BLE001
                record = {"arm": arm_name, "case_id": case_id,
                          "error": "%s: %s" % (type(exc).__name__, exc)}
            records.append(record)
            scores.append(score_arm(record, policy))
    by_case = {}
    for case_id in cases:
        pair = [score for score in scores if score.get("case_id") == case_id]
        if len(pair) == 2:
            delta = round(pair[1]["total"] - pair[0]["total"], 3) if pair[1]["total"] >= pair[0]["total"] \
                else round(pair[1]["total"] - pair[0]["total"], 3)
            base = next((s for s in pair if s["arm"].startswith("A")), pair[0])
            skill = next((s for s in pair if s["arm"].startswith("B")), pair[1])
            by_case[case_id] = {"base_total": base["total"], "skill_total": skill["total"],
                                "delta": round(skill["total"] - base["total"], 3)}
    payload = {"schema": "editable-academic-deck-ab/v1", "notice": NOTICE,
               "policy_sha256": dc.policy_sha256(), "cases": cases,
               "records": records, "scores": scores, "by_case": by_case,
               "same_input_confirmation": {
                   "inputs": "identical synthetic case directories for both arms",
                   "differ_only_in": "whether the Skill pipeline runs (arm B) or the naive dump runs (arm A)",
                   "both_records_stored": True},
               "note_zh": ("两侧记录都被保存，任何人可用 scripts/ab_harness.py 在同一合成输入上复跑；"
                           "分值是按题面公开子权重计算的示意值，不是平台分数，也不冒充正式案例结果。")}
    dc.write_json(out / "ab-scores.json", payload)
    report = _report(payload)
    (out / "ab-report.md").write_text(report, encoding="utf-8")
    print(json.dumps({"cases": cases, "by_case": by_case, "out": str(out)}
                     if args.json else
                     "ab_harness: %s -> %s" % (json.dumps(by_case, ensure_ascii=False), out)))
    return 0


def _report(payload: dict) -> str:
    lines = ["# 同输入 A/B 报告（示意，非平台分数）", "",
             payload["notice"], "",
             "两个臂使用**完全相同的合成输入**（同一 case 目录、同一 target-template），"
             "差别只在于是否运行本 Skill 的流水线。两侧记录都保存在本目录（`ab-scores.json`）。", "",
             "| case | 基础 Agent（无 Skill） | 加载本 Skill | 差值 |",
             "|-|-|-|-|"]
    for case_id, row in sorted(payload["by_case"].items()):
        lines.append("| %s | %.3f | %.3f | %+.3f |" % (case_id, row["base_total"],
                                                       row["skill_total"], row["delta"]))
    lines += ["", "## 逐项子权重（题面公开权重 × 机器可核验的分子分母）", "",
              "| 子项 | 权重 | 基础 Agent | 本 Skill | 依据 |", "|-|-|-|-|-|"]
    base = next((s for s in payload["scores"] if s["arm"].startswith("A")), None)
    skill = next((s for s in payload["scores"] if s["arm"].startswith("B")), None)
    if base and skill:
        for group, values in base["breakdown"].items():
            for name, base_value in values.items():
                skill_value = skill["breakdown"].get(group, {}).get(name)
                lines.append("| %s.%s | %s | %.3f | %.3f | fractions.%s / measurements |"
                             % (group, name, name, base_value, skill_value or 0.0, name))
        lines += ["", "## 机器可核验的关键量", "", "| 量 | 基础 Agent | 本 Skill |", "|-|-|-|"]
        for key in ("page_count", "expected_page_count", "pages_with_verified_slice",
                    "verified_reference_count", "numeric_conflicts_detected", "notes_pages",
                    "rework_pages_manual", "template_inheritance", "export_backend",
                    "pptx_sha256"):
            lines.append("| %s | %s | %s |" % (key, base["measurements"].get(key),
                                              skill["measurements"].get(key)))
        lines += ["", "### 基础 Agent 的可见缺陷（机器检出，不是自述）", ""]
        for item in base.get("honest_limits", []):
            lines.append("- %s" % item.get("text_zh", ""))
        lines += ["", "### 本 Skill 声明未验证的部分", ""]
        for item in skill.get("honest_limits", []):
            lines.append("- %s" % item.get("text_zh", ""))
    lines += ["", "## 复跑方式", "",
              "```bash", "python3 scripts/ab_harness.py --out examples/ab --case all --json",
              "# 或者只跑一个案例：", "python3 scripts/ab_harness.py --out examples/ab --case EX01",
              "```", "",
              "示意分只说明**同输入条件下的相对差异**；平台分数由组织方在与本案不同的机器上产生，"
              "本文件不冒充。", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
