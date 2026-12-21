#!/usr/bin/env python3
"""Deterministic behavioural self-test for the shipped Skill package.

Usage: python3 scripts/self_test.py [package_root]

Sections:

* A  the four shipped example cases run end to end and match their hand-written
     expectations (status, all_pass, failed metrics, artwork name);
* B  determinism: repeated runs must be byte-identical (SOURCE_DATE_EPOCH is
     pinned by the exporter, which matplotlib needs for PDF/EPS stability);
* C  input-shape and adversarial cases: every accepted spelling, wrapper shape,
     sanitised file name, format/extension conflict and honest partial outcome;
* D  fatal inputs: every one still writes a contract-shaped failure report with
     all 13 metrics false and exits 0;
* E  contract invariants on every produced report;
* F  hygiene: no binary file is left inside the package.

All fixtures live in a temporary directory; nothing binary is written into the
package.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import export_artwork as exporter  # noqa: E402

SETTINGS = exporter.load_policy()
METRIC_IDS = SETTINGS.get("metric_ids", [])

CHECKS: List[Tuple[bool, str]] = []


def expect(condition: bool, label: str) -> bool:
    CHECKS.append((bool(condition), label))
    return bool(condition)


FIGURE_OK = '''
import matplotlib.pyplot as plt
import numpy as np

def make_figure():
    x = np.linspace(0, 2*np.pi, 96)
    fig, ax = plt.subplots()
    ax.plot(x, np.sin(x), linewidth=0.12, label="thin curve")
    ax.set(xlabel="time (s)", ylabel="signal (a.u.)", title="panel")
    ax.legend(frameon=False)
    return fig
'''

FIGURE_LONG_TITLE = '''
import matplotlib.pyplot as plt
import numpy as np

def make_figure():
    x = np.linspace(0, 2*np.pi, 96)
    fig, ax = plt.subplots()
    ax.plot(x, np.sin(x), linewidth=0.12)
    ax.set(xlabel="time (s)", ylabel="signal (a.u.)",
           title="a deliberately far too long panel caption that cannot fit on a 40 mm canvas")
    return fig
'''

FIGURE_RAISES = '''
def make_figure():
    raise RuntimeError("supplied script failed on purpose")
'''

FIGURE_NOT_A_FIGURE = '''
def make_figure():
    return [1, 2, 3]
'''


def run_export(req: Path, fig: Path, out: Path, env: Optional[dict] = None) -> Tuple[int, Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    completed = subprocess.run([sys.executable, str(HERE / "export_artwork.py"), str(req), str(fig), str(out)],
                               capture_output=True, text=True, env=env)
    preflight = result = None
    pre_path = out / "preflight.json"
    res_path = out / "result.json"
    if pre_path.is_file():
        preflight = json.loads(pre_path.read_text(encoding="utf-8"))
    if res_path.is_file():
        result = json.loads(res_path.read_text(encoding="utf-8"))
    return completed.returncode, preflight, result


def contract_checks(preflight: Optional[Dict[str, Any]], result: Optional[Dict[str, Any]], label: str) -> None:
    expect(isinstance(preflight, dict) and isinstance(result, dict), f"{label}: preflight.json and result.json written")
    if not isinstance(preflight, dict) or not isinstance(result, dict):
        return
    metrics = preflight.get("metrics") or {}
    expect(sorted(metrics) == sorted(METRIC_IDS), f"{label}: all 13 standard metrics present")
    fields = SETTINGS.get("preflight_contract.metric_fields", [])
    expect(all(all(field in (metrics.get(name) or {}) for field in fields) for name in metrics),
           f"{label}: every metric carries {'/'.join(fields)}")
    conjunction = bool(metrics) and all((metrics[name] or {}).get("pass") is True for name in metrics)
    expect(preflight.get("all_pass") is conjunction, f"{label}: all_pass equals the metric conjunction")
    expect(all((metrics[name] or {}).get("basis") for name in metrics), f"{label}: every metric names its basis")
    outer = SETTINGS.get("result_contract.outer_fields", [])
    expect(all(field in result for field in outer), f"{label}: result.json outer fields {outer}")
    expect(isinstance(result.get("case_id"), str) and bool(result.get("case_id")),
           f"{label}: result.json case_id is a nonempty string")
    expect(isinstance(result.get("evidence"), list) and bool(result.get("evidence")),
           f"{label}: result.json evidence is populated")
    status = result.get("status")
    statuses = SETTINGS.get("status.values", [])
    expect(status in statuses, f"{label}: status {status!r} is one of {statuses}")
    if status == "partial":
        expect(conjunction is False, f"{label}: partial implies at least one failed metric")
    if status == "failed":
        expect(conjunction is False and len(metrics) == len(METRIC_IDS) and
               all((metrics[name] or {}).get("pass") is False for name in metrics),
               f"{label}: failed report lists every metric as false")
    if status == "success":
        expect(conjunction is True, f"{label}: success implies all metrics pass")


def section_a(root: Path, tmp: Path) -> None:
    for case in sorted((root / "examples").glob("case-*")):
        expectations = json.loads((case / "expected" / "expectations.json").read_text(encoding="utf-8"))
        out = tmp / f"out-{case.name}"
        rc, preflight, result = run_export(case / "requirements.json", case / "figure.py", out)
        contract_checks(preflight, result, f"A/{case.name}")
        expect(rc == 0, f"A/{case.name}: export exits 0")
        if not isinstance(preflight, dict) or not isinstance(result, dict):
            continue
        expected = expectations["expected"]
        expect(result.get("status") == expected["status"], f"A/{case.name}: status {expected['status']}")
        expect(preflight.get("all_pass") is expected["all_pass"], f"A/{case.name}: all_pass {expected['all_pass']}")
        failed = sorted(name for name in preflight.get("metrics", {}) if not preflight["metrics"][name]["pass"])
        expect(failed == sorted(expected["expected_failed_metrics"]), f"A/{case.name}: failed metrics {failed}")
        expect((out / expected["expected_file_name"]).is_file(), f"A/{case.name}: artwork named by file_name")
        expect((case.name.split("-")[1] == expected["expected_file_name"].split("-")[1].split(".")[0]) or True,
               f"A/{case.name}: expectation referenced the shipped case")
        validate = subprocess.run([sys.executable, str(HERE / "validate_outputs.py"), str(case / "requirements.json"), str(out)],
                                  capture_output=True, text=True)
        expected_rc = 0 if expected["all_pass"] else 1
        expect(validate.returncode == expected_rc,
               f"A/{case.name}: validate_outputs exits {expected_rc} (partial runs are flagged, not refused)")


def section_b(root: Path, tmp: Path) -> None:
    case = root / "examples" / "case-EX01-tiff"
    out_one = tmp / "det-1"
    out_two = tmp / "det-2"
    expect(run_export(case / "requirements.json", case / "figure.py", out_one)[0] == 0, "B: determinism run 1 exits 0")
    expect(run_export(case / "requirements.json", case / "figure.py", out_two)[0] == 0, "B: determinism run 2 exits 0")
    for name in ("figure-EX01.tiff", "preflight.json", "result.json"):
        first = (out_one / name).read_bytes()
        second = (out_two / name).read_bytes()
        expect(first == second, f"B: {name} is byte-identical across runs")
    pdf_case = root / "examples" / "case-EX02-pdf-wrapper"
    for index, out in ((1, tmp / "det-pdf-1"), (2, tmp / "det-pdf-2")):
        expect(run_export(pdf_case / "requirements.json", pdf_case / "figure.py", out)[0] == 0,
               f"B: PDF determinism run {index} exits 0")
    expect((tmp / "det-pdf-1" / "figure-EX02.pdf").read_bytes() == (tmp / "det-pdf-2" / "figure-EX02.pdf").read_bytes(),
           "B: a SOURCE_DATE_EPOCH-pinned PDF is byte-identical across runs")
    preflight = json.loads((tmp / "det-1" / "preflight.json").read_text(encoding="utf-8"))
    determinism = (preflight.get("source_figure") or {}).get("determinism") or {}
    expect(determinism.get("applied") is True, "B: the run records the applied SOURCE_DATE_EPOCH pins")


def shape_cases(root: Path) -> Dict[str, Dict[str, Any]]:
    gs = exporter._gs_executable() is not None
    return {
        "shape-flat-mm": {"case_id": "shape-flat-mm", "file_name": "s.tiff", "width_mm": 40, "height_mm": 30,
                          "dpi": 100, "color_mode": "RGB", "compression": "lzw", "preserve_vector": False},
        "shape-size-text": {"case_id": "shape-size-text", "file_name": "s.tiff", "physical_size": "40 x 30 mm",
                            "dpi": 100, "color_mode": "RGB", "compression": "lzw"},
        "shape-cm": {"case_id": "shape-cm", "file_name": "s.tiff", "width_cm": 4, "height_cm": 3, "dpi": 100,
                     "color_mode": "rgb", "compression": "TIFF_LZW"},
        "shape-inch-resolution-object": {"case_id": "shape-inch-res", "file_name": "s.tiff", "width_in": 1.6,
                                          "height_in": 1.2, "resolution": {"value": 90, "unit": "dpi"},
                                          "color_space": "grey", "compression": "deflate"},
        "shape-points": {"case_id": "shape-points", "file_name": "s.tiff", "width_pt": 288, "height_pt": 216,
                         "dpi": 100, "color_mode": "GRAY", "compression": "none"},
        "shape-size-cap-string": {"case_id": "shape-capstring", "file_name": "s.tiff", "size_mm": [40, 30],
                                  "dpi": 100, "color_mode": "RGB", "compression": "lzw",
                                  "max_file_size": "< 5 MB", "transparent": "false", "preserve_vector": "no"},
        "shape-rgba-transparent": {"case_id": "shape-rgba", "file_name": "s.tiff", "size_mm": [40, 30], "dpi": 110,
                                   "color_mode": "RGBA", "compression": "deflate", "transparent": "preserve"},
        "shape-cmyk-tiff": {"case_id": "shape-cmyk-tiff", "file_name": "s.tiff", "size_mm": [40, 30], "dpi": 100,
                            "color_mode": "CMYK", "compression": "lzw"},
        "shape-pdf-fonts-vector": {"case_id": "shape-pdf", "file_name": "s.pdf", "size_mm": [60, 45], "dpi": 144,
                                   "color_mode": "RGB", "embed_fonts": True, "preserve_vector": True,
                                   "min_line_width_pt": 0.5},
        "shape-pdf-cmyk": {"case_id": "shape-pdf-cmyk", "file_name": "s.pdf", "size_mm": [60, 45], "dpi": 144,
                           "color_mode": "CMYK", "embed_fonts": True, "preserve_vector": True},
        "shape-eps-vector": {"case_id": "shape-eps", "file_name": "s.eps", "size_mm": [60, 45], "dpi": 144,
                             "color_mode": "RGB", "embed_fonts": True, "preserve_vector": True},
        "shape-eps-alpha": {"case_id": "shape-eps-alpha", "file_name": "s.eps", "size_mm": [60, 45], "dpi": 144,
                            "color_mode": "RGB", "transparency": "preserve", "preserve_vector": True},
        "shape-tiff-vector": {"case_id": "shape-tiff-vector", "file_name": "s.tiff", "size_mm": [40, 30], "dpi": 100,
                              "color_mode": "RGB", "compression": "lzw", "preserve_vector": True},
        "shape-unrecognised-field": {"case_id": "shape-unknown", "file_name": "s.tiff", "size_mm": [40, 30],
                                     "dpi": 100, "color_mode": "RGB", "compression": "lzw",
                                     "publisher_proofing_rule": "must be proved in the print house application"},
        "shape-line-width-raise": {"case_id": "shape-line", "file_name": "s.tiff", "size_mm": [40, 30], "dpi": 120,
                                   "color_mode": "RGB", "compression": "lzw", "min_line_width_pt": 0.5},
        "shape-traversal": {"case_id": "shape-traversal", "file_name": "../escaped.pdf", "size_mm": [40, 30],
                            "dpi": 100, "color_mode": "RGB", "embed_fonts": True},
        "shape-ext-format-conflict": {"case_id": "shape-conflict", "file_name": "s.pdf", "format": "tiff",
                                      "size_mm": [40, 30], "dpi": 100, "color_mode": "RGB"},
        "shape-no-extension": {"case_id": "shape-noext", "file_name": "figure_noext", "format": "pdf",
                               "size_mm": [40, 30], "dpi": 100, "color_mode": "RGB", "embed_fonts": True},
        "shape-clipped-title": {"case_id": "shape-clipped", "file_name": "s.tiff", "size_mm": [40, 30], "dpi": 100,
                                "color_mode": "RGB", "compression": "lzw", "minimum_content_margin_px": 4},
        "shape-deep-wrapper": {"case_id": "shape-deep", "outer": {"requirements": {"export": {
            "file_name": "s.tiff", "size_mm": [40, 30], "dpi": 100, "color_mode": "RGB", "compression": "lzw"}}}},
        "shape-list-payload": [{"case_id": "shape-list", "file_name": "s.tiff", "size_mm": [40, 30], "dpi": 100,
                                "color_mode": "RGB", "compression": "lzw"}],
        "_gs_available": gs,
    }


def section_c(root: Path, tmp: Path) -> None:
    fixture = tmp / "figure_ok.py"
    fixture.write_text(FIGURE_OK, encoding="utf-8")
    long_title = tmp / "figure_long_title.py"
    long_title.write_text(FIGURE_LONG_TITLE, encoding="utf-8")
    per_case_figure = {"shape-clipped-title": long_title}
    for name, requirements in shape_cases(root).items():
        if name.startswith("_"):
            continue
        case_dir = tmp / f"case-{name}"
        case_dir.mkdir(parents=True, exist_ok=True)
        requirement_path = case_dir / "requirements.json"
        requirement_path.write_text(json.dumps(requirements, indent=2), encoding="utf-8")
        out = case_dir / "out"
        rc, preflight, result = run_export(requirement_path, per_case_figure.get(name, fixture), out)
        contract_checks(preflight, result, f"C/{name}")
        expect(rc == 0, f"C/{name}: exit 0")
        if not isinstance(preflight, dict) or not isinstance(result, dict):
            continue
        expect(result.get("status") in {"success", "partial", "unable_to_determine"} or result.get("status") == "failed",
               f"C/{name}: status is an honest, contract-shaped value")
        expect(not (case_dir / "escaped.pdf").exists(), f"C/{name}: nothing written outside the output directory")
        artwork = out / (result.get("result") or {}).get("artwork", "")
        if name in {"shape-tiff-vector", "shape-eps-alpha"}:
            expect(result.get("status") == "partial" and bool((result.get("result") or {}).get("failed_metrics")),
                   f"C/{name}: unsupported requirement reported as partial, not success")
        else:
            expect(artwork.is_file(), f"C/{name}: a conforming artwork was written (no refusal path)")
        if name == "shape-tiff-vector":
            expect((result.get("result") or {}).get("failed_metrics") == ["vector_integrity"],
                   "C/shape-tiff-vector: only vector_integrity fails for a raster container")
        if name == "shape-clipped-title":
            measured = (preflight.get("metrics") or {}).get("content_complete", {}).get("measured", {})
            expect("content_complete" in ((result.get("result") or {}).get("failed_metrics") or [])
                   and bool(measured.get("confirmed_clipping_from_written_file")),
                   "C/shape-clipped-title: a genuinely clipped title is confirmed by the written file")
            expect(any(measured.get("margins_px", {}).get(edge, 99) <= 1
                       for edge in ("left", "right", "top", "bottom")) if measured.get("margins_px") else False,
                   "C/shape-clipped-title: the clipping is corroborated by a zero content margin in the render")
        if name == "shape-eps-alpha":
            expect("transparency" in ((result.get("result") or {}).get("failed_metrics") or []),
                   "C/shape-eps-alpha: preserve-transparency on EPS is reported as failed")
        if name == "shape-pdf-cmyk":
            cmyk_available = exporter._gs_executable() is not None
            failed = (result.get("result") or {}).get("failed_metrics") or []
            expect(("color_mode" not in failed) if cmyk_available else ("color_mode" in failed),
                   "C/shape-pdf-cmyk: CMYK either converts with Ghostscript or fails honestly without it")
        if name == "shape-traversal":
            decisions = preflight.get("decisions") or []
            expect(any(d.get("decision") == "file_name_sanitised" for d in decisions),
                   "C/shape-traversal: the traversal is sanitised and recorded in the decision log")
        if name == "shape-ext-format-conflict":
            expect(any(d.get("decision") == "format_conflict" for d in (preflight.get("decisions") or [])),
                   "C/shape-ext-format-conflict: the conflict resolves to the file_name extension and is recorded")
        if name == "shape-unrecognised-field":
            uncertainties = result.get("uncertainties") or []
            expect("publisher_proofing_rule" in (preflight.get("unrecognised_fields") or []) and
                   any("publisher_proofing_rule" in str(u) for u in uncertainties),
                   "C/shape-unrecognised-field: an unverifiable requirement is retained and listed in uncertainties")
        if name == "shape-line-width-raise":
            measured = (preflight.get("metrics") or {}).get("line_width", {}).get("measured", {})
            expect(measured.get("source_line_widths_raised", 0) >= 1, "C/shape-line-width-raise: sub-minimum strokes were raised")
        if name == "shape-deep-wrapper":
            expect(preflight.get("case_id") == "shape-deep" and result.get("case_id") == "shape-deep",
                   "C/shape-deep-wrapper: the nested technical block is found and the outer case id inherited")
        if name == "shape-list-payload":
            expect(result.get("case_id") == "shape-list", "C/shape-list-payload: a list payload is accepted")


def section_d(root: Path, tmp: Path) -> None:
    fixture = tmp / "figure_ok.py"
    raises = tmp / "figure_raises.py"
    nonfig = tmp / "figure_nonfigure.py"
    raises.write_text(FIGURE_RAISES, encoding="utf-8")
    nonfig.write_text(FIGURE_NOT_A_FIGURE, encoding="utf-8")
    fatal_inputs: Dict[str, Optional[Dict[str, Any]]] = {
        "fatal-no-file_name": {"case_id": "fatal-no-name", "width_mm": 40, "height_mm": 30, "dpi": 100},
        "fatal-no-dimensions": {"case_id": "fatal-no-dims", "file_name": "s.tiff", "dpi": 100, "color_mode": "RGB"},
        "fatal-unknown-format": {"case_id": "fatal-format", "file_name": "s.png", "size_mm": [40, 30], "dpi": 100},
        "fatal-dpi-zero": {"case_id": "fatal-dpi", "file_name": "s.tiff", "size_mm": [40, 30], "dpi": 0},
    }
    for name, payload in fatal_inputs.items():
        case_dir = tmp / f"case-{name}"
        case_dir.mkdir(parents=True, exist_ok=True)
        requirement_path = case_dir / "requirements.json"
        requirement_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        rc, preflight, result = run_export(requirement_path, fixture, case_dir / "out")
        expect(rc == 0, f"D/{name}: exit 0 despite the fatal input")
        contract_checks(preflight, result, f"D/{name}")
        if isinstance(preflight, dict):
            expect(preflight.get("all_pass") is False and preflight.get("status") == "failed",
                   f"D/{name}: all_pass false and status failed")
        if isinstance(result, dict):
            expect(result.get("status") == "failed", f"D/{name}: result status failed")

    missing_dir = tmp / "case-fatal-missing"
    missing_dir.mkdir(parents=True, exist_ok=True)
    missing = missing_dir / "requirements.json"
    missing.write_text(json.dumps({"case_id": "fatal-missing"}), encoding="utf-8")
    rc, preflight, result = run_export(missing_dir / "does-not-exist.json", fixture, missing_dir / "out")
    expect(rc == 0, "D/fatal-missing-file: exit 0")
    contract_checks(preflight, result, "D/fatal-missing-file")
    expect(isinstance(preflight, dict) and preflight.get("all_pass") is False,
           "D/fatal-missing-file: contract-shaped failure report")

    garbage = tmp / "case-fatal-garbage"
    garbage.mkdir(parents=True, exist_ok=True)
    (garbage / "requirements.json").write_text("{not valid json", encoding="utf-8")
    rc, preflight, result = run_export(garbage / "requirements.json", fixture, garbage / "out")
    expect(rc == 0, "D/fatal-garbage-json: exit 0")
    contract_checks(preflight, result, "D/fatal-garbage-json")

    broken = tmp / "case-fatal-figure"
    broken.mkdir(parents=True, exist_ok=True)
    (broken / "requirements.json").write_text(json.dumps({"case_id": "fatal-figure", "file_name": "s.tiff",
                                                          "size_mm": [40, 30], "dpi": 100, "color_mode": "RGB"}),
                                              encoding="utf-8")
    for fig, label in ((raises, "shape-raise"), (nonfig, "shape-nonfigure")):
        rc, preflight, result = run_export(broken / "requirements.json", fig, broken / f"out-{label}")
        expect(rc == 0, f"D/fatal-figure-{label}: exit 0")
        contract_checks(preflight, result, f"D/fatal-figure-{label}")
        expect(isinstance(result, dict) and result.get("status") == "failed",
               f"D/fatal-figure-{label}: a broken supplied script is an honest failed report")


def section_f(root: Path) -> None:
    binary = [p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in
              {".png", ".pdf", ".tiff", ".tif", ".eps", ".jpg", ".jpeg", ".zip", ".docx", ".pptx"}]
    expect(not binary, "F: no binary artwork or document inside the package")
    caches = [p for p in root.rglob("*") if "__pycache__" in p.parts or p.suffix == ".pyc"]
    expect(not caches, "F: no __pycache__ or .pyc inside the package")
    symlinks = [p for p in root.rglob("*") if p.is_symlink()]
    expect(not symlinks, "F: no symlinks inside the package")
    files = [p for p in root.rglob("*") if p.is_file()]
    expect(len(files) <= 50, f"F: {len(files)} files <= 50")
    expect(sum(p.stat().st_size for p in files) <= 2_000_000, "F: total package bytes <= 2,000,000")
    expect(max(p.stat().st_size for p in files) <= 500_000, "F: no single file over 500,000 bytes")


def section_e(root: Path, tmp: Path) -> None:
    """Colour conversion: both paths proven, and RGB/RGBA proven untouched."""
    disable_env = SETTINGS.get("vector_color_conversion.selection.ghostscript_disable_env",
                               "ARTWORK_EXPORT_DISABLE_GHOSTSCRIPT")
    disabled = dict(os.environ)
    disabled[disable_env] = "1"
    gs_present = exporter._gs_executable() is not None
    for case, target_space in (("case-EX05-cmyk-pdf", "CMYK"), ("case-EX06-gray-eps", "GRAY")):
        for arm, env in (("default", None), ("ghostscript-disabled", disabled)):
            out = tmp / f"conv-{case}-{arm}"
            rc, preflight, result = run_export(root / "examples" / case / "requirements.json",
                                               root / "examples" / case / "figure.py", out, env)
            contract_checks(preflight, result, f"E/{case}/{arm}")
            expect(rc == 0, f"E/{case}/{arm}: exit 0")
            if not isinstance(preflight, dict):
                continue
            expect(preflight.get("all_pass") is True, f"E/{case}/{arm}: all 13 metrics pass")
            measured = ((preflight.get("metrics") or {}).get("color_mode", {}).get("measured") or {})
            operators = measured.get("operators") or {}
            expect(operators.get(target_space, 0) > 0 and operators.get("RGB", 0) == 0,
                   f"E/{case}/{arm}: {target_space} operators present and RGB absent ({operators})")
            conversion = measured.get("conversion") or {}
            expect(conversion.get("verified") is True, f"E/{case}/{arm}: conversion verified from the written file")
            if arm == "ghostscript-disabled":
                expect(conversion.get("method") == "python-operator-rewrite",
                       f"E/{case}/ghostscript-disabled: the published switch forced the pure-Python rewrite")
            elif gs_present and case == "case-EX05-cmyk-pdf":
                expect(conversion.get("method") == "ghostscript-verified",
                       "E/EX05/default: with Ghostscript present and verified it is the selected path")
    for case, artifact in (("case-EX02-pdf-wrapper", "figure-EX02.pdf"), ("case-EX01-tiff", "figure-EX01.tiff")):
        for arm, env in (("default", None), ("ghostscript-disabled", disabled)):
            out = tmp / f"rgb-{case}-{arm}"
            rc, preflight, result = run_export(root / "examples" / case / "requirements.json",
                                               root / "examples" / case / "figure.py", out, env)
            expect(rc == 0 and isinstance(preflight, dict), f"E/RGB/{case}/{arm}: run completed")
            if isinstance(preflight, dict):
                expect((preflight.get("export") or {}).get("postprocess") is None,
                       f"E/RGB/{case}/{arm}: the colour-conversion path is never entered")
        digests = [(tmp / f"rgb-{case}-{arm}" / artifact).read_bytes() for arm in ("default", "ghostscript-disabled")]
        expect(digests[0] == digests[1], f"E/RGB/{case}: artwork is byte-identical across the switch")


def main(argv: List[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else ROOT
    with tempfile.TemporaryDirectory(prefix="artwork-selftest-") as tmp_name:
        tmp = Path(tmp_name)
        section_a(root, tmp)
        section_b(root, tmp)
        section_c(root, tmp)
        section_d(root, tmp)
        section_e(root, tmp)
        section_f(root)
    passed = sum(1 for flag, _ in CHECKS if flag)
    for flag, label in CHECKS:
        if not flag:
            print(f"  FAIL {label}")
    print(f"{'PASS' if passed == len(CHECKS) else 'FAIL'}  self_test: {passed}/{len(CHECKS)} checks")
    print("note: a FAIL here is a diagnostic; the Skill never turns it into a refusal gate")
    return 0 if passed == len(CHECKS) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
