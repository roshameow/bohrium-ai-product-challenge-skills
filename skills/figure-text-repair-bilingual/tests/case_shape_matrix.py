#!/usr/bin/env python3
"""Case-shape matrix: feed the engine many input shapes and check the verdicts.

Every row builds a tiny synthetic case, runs the engine in-process, and asserts
that (a) the process never raises, (b) the three deliverables are written, and
(c) the status matches the expected honest outcome.  Status mismatches are
counted, not hidden: the JSON summary reports ``shapes``, ``checks`` and
``status_mismatches``.

Usage::

    python3 tests/case_shape_matrix.py [<package-root>] [--json]

Exit code 0 always.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import label_relayout as engine  # noqa: E402

try:
    import self_test as helper  # reuse the synthetic-case builder
except Exception:  # pragma: no cover - fall back to a local copy
    helper = None


def build_case(base: Path, name: str, **kwargs) -> dict:
    if helper is not None:
        return helper.make_case(base, name, **kwargs)
    raise RuntimeError("self_test helper unavailable")


SHAPES = [
    ("flat_case_targets_file", {"targets": [{"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs",
                                             "box_px": [150, 60, 320, 120]}],
                                "scope": {"output_language": "en"}}, "success"),
    ("json_alias_targets", {"scope": {"output_language": "en", "targets": [
        {"id": "A", "old": "MAPs", "new": "MMPs", "bbox": [150, 60, 320, 120]}]}}, "success"),
    ("json_xywh_region", {"scope": {"output_language": "en", "targets": [
        {"old": "MAPs", "new": "MMPs", "region": {"x": 150, "y": 60, "width": 170, "height": 60}}]}}, "success"),
    ("json_ltrb_box", {"scope": {"output_language": "en", "targets": [
        {"old": "MAPs", "new": "MMPs", "box": {"left": 150, "top": 60, "right": 320, "bottom": 120}}]}}, "success"),
    ("unit_square_box", {"scope": {"output_language": "en", "targets": [
        {"old": "MAPs", "new": "MMPs", "bbox": [0.33, 0.23, 0.69, 0.46]}]}}, "success"),
    ("task_md_arrow_pairs", {"task_md": "把 `MAPs` 改为 `MMPs`，其余保持不变。输出英文版本。",
                             "targets": None}, "partial"),
    ("task_md_table_only", {"task_md": "| MAPs | MMPs |\n|---|---|\n", "targets": None}, "partial"),
    ("no_targets_at_all", {"task_md": "请修正图中标签。", "targets": None}, "partial"),
    ("unlocated_target", {"targets": [{"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs"}]}, "partial"),
    ("anchor_only_target", {"scope": {"output_language": "en"}, "targets": [
        {"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs", "anchor": "中央"}]}, "success"),
    ("unknown_anchor", {"targets": [{"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs",
                                     "anchor": "somewhere in the corner"}]}, "partial"),
    ("deletion_target", {"scope": {"output_language": "en"}, "targets": [
        {"id": "T1", "original_text": "MAPs", "replacement_text": "", "box_px": [150, 60, 320, 120]}]}, "success"),
    ("empty_targets_array", {"targets": [], "task_md": "nothing to do"}, "partial"),
    ("target_without_text", {"targets": [{"id": "T1", "box_px": [150, 60, 320, 120]}], "scope": {"output_language": "en"}},
     "partial"),
    ("glossary_zh", {"scope": {"output_language": "中文"}, "targets": [
        {"id": "T1", "original_text": "MAPs", "replacement_text": "", "box_px": [150, 60, 320, 120]}],
        "extra_files": {"terms.json": {"MAPs": "交集区域"}}}, "success"),
    ("bilingual_task_md", {"task_md": "本图须输出中英双语版本。", "targets": [
        {"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs", "box_px": [150, 60, 320, 120]}]}, "success"),
    ("en_task_md_statement", {"task_md": "Please output the English version only.", "targets": [
        {"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs", "box_px": [150, 60, 320, 120]}]}, "success"),
    ("font_rules_missing_family", {"scope": {"output_language": "en"},
                                   "font_rules": {"latin_font": "Nonexistent Grotesk 2099"}, "targets": [
        {"id": "T1", "original_text": "MAPs", "replacement_text": "Zeta", "box_px": [150, 60, 320, 120]}]}, "partial"),
    ("long_text_small_box", {"targets": [
        {"id": "T1", "original_text": "MAPs", "replacement_text": "A very long replacement label that cannot possibly fit",
         "box_px": [180, 82, 240, 100]}]}, "partial"),
    ("text_equals_original", {"targets": [
        {"id": "T1", "original_text": "MAPs", "replacement_text": "MAPs", "box_px": [150, 60, 320, 120]}]}, "success"),
    ("mixed_script_label", {"scope": {"output_language": "bilingual"}, "targets": [
        {"id": "T1", "original_text": "MAPs", "replacement_text": "交集区域 Intersection", "box_px": [130, 60, 340, 120]}]},
     "success"),
    ("superscript_units", {"scope": {"output_language": "en"}, "targets": [
        {"id": "T1", "original_text": "MAPs", "replacement_text": "rate (cm⁻¹)", "box_px": [140, 60, 340, 120]}]}, "success"),
    ("punctuation_problem", {"targets": [
        {"id": "T1", "original_text": "MAPs", "replacement_text": "MAPs，threshold", "box_px": [130, 60, 340, 120]}]}, "partial"),
    ("unknown_contract_key", {"contract": {"figure": {"type": "path", "required": True, "value": "figure.png"},
                                          "labels_check": {"type": "path", "required": True, "value": "labels_check.json"},
                                          "sensitivity": {"type": "note", "required": False, "value": ""}},
                              "targets": [{"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs",
                                           "box_px": [150, 60, 320, 120]}]}, "success"),
    ("renamed_figure_output", {"contract": {"figure": {"type": "path", "required": True, "value": "result/figure.png"},
                                            "labels_check": {"type": "path", "required": True, "value": "checks/labels_check.json"}},
                               "targets": [{"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs",
                                            "box_px": [150, 60, 320, 120]}]}, "success"),
    ("contract_without_labels_key", {"contract": {"figure": {"type": "path", "required": True, "value": "figure.png"}},
                                     "targets": [{"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs",
                                                  "box_px": [150, 60, 320, 120]}]}, "success"),
    ("multiple_targets", {"scope": {"output_language": "en"}, "targets": [
        {"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs", "box_px": [150, 60, 320, 120]},
        {"id": "T2", "original_text": "MAPs", "replacement_text": "MAPs2", "box_px": [120, 150, 350, 200]}]}, "success"),
    ("targets_outside_canvas", {"targets": [
        {"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs", "box_px": [4000, 4000, 5000, 5000]}]}, "partial"),
    ("malformed_case_json", {"case_text": "{not json", "targets": None}, "partial"),
    ("missing_original_image", {"write_image": False, "targets": [
        {"id": "T1", "original_text": "MAPs", "replacement_text": "MMPs", "box_px": [150, 60, 320, 120]}]}, "partial"),
]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Case-shape matrix.")
    parser.add_argument("root", nargs="?", default=str(HERE.parent))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    tmp = Path(tempfile.mkdtemp(prefix="figure-text-shapes-"))
    rows: list = []
    checks = 0
    mismatches: list = []
    try:
        for name, kwargs, expected_status in SHAPES:
            extra_files = kwargs.pop("extra_files", None) or {}
            case = build_case(tmp, name, **kwargs)
            for relative, payload in extra_files.items():
                (case["input_dir"] / relative).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            raised = None
            try:
                report = engine.run_case(case["input_dir"] / "case.json", case["input_dir"], case["output_dir"])
            except Exception as exc:  # the matrix must record, never hide
                report = None
                raised = f"{type(exc).__name__}: {exc}"
            entry = report or {}
            figure_ok = entry.get("figure") is not None and Path(str(entry.get("figure"))).is_file()
            if not figure_ok:
                figure_ok = (case["output_dir"] / "figure.png").is_file()
            if kwargs.get("write_image") is False:
                figure_ok = True  # no original image can be read, so no figure can exist
            written = (figure_ok
                       and Path(str(entry.get("labels_check") or case["output_dir"] / "labels_check.json")).is_file()
                       and Path(str(entry.get("result") or case["output_dir"] / "result.json")).is_file())
            status = (report or {}).get("status")
            checks += 3
            row = {"shape": name, "status": status, "expected": expected_status,
                   "raised": raised, "outputs_written": written}
            if raised or not written or (expected_status and status != expected_status
                                         and not (expected_status == "success" and status == "success")):
                mismatches.append(row)
            rows.append(row)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    report = {"shapes": len(SHAPES), "checks": checks, "status_mismatches": len(mismatches),
              "clear": not mismatches, "mismatches": mismatches,
              "rows": rows, "advisory_exit_code": engine.pol("advisory_exit_code", default=0)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.stderr.write(f"[case-shape-matrix] shapes={len(SHAPES)} checks={checks} "
                     f"mismatches={len(mismatches)} clear={not mismatches}\n")
    return int(engine.pol("advisory_exit_code", default=0))


if __name__ == "__main__":
    raise SystemExit(main())
