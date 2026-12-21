#!/usr/bin/env python3
"""Case-shape matrix: 31 input shapes x universal contract invariants.

Usage: python3 tests/case_shape_matrix.py [package_root] [--json-out PATH]

The matrix is the robustness argument behind the Skill: whatever the case
wrapper looks like, the runtime must still write the artwork named by
``file_name``, ``preflight.json`` and a contract-shaped ``result.json``, and it
must exit 0.  Shapes marked ``fatal`` must still produce the failure shape with
all 13 metrics false.

Invariants checked for every shape (8 checks for a normal shape, plus 2 extra for
fatal shapes):

1. exit status is 0 (never a refusal);
2. ``preflight.json`` and ``result.json`` both exist;
3. all 13 standard metrics are present with required/measured/pass/method/basis;
4. ``all_pass`` equals the conjunction of the metric passes;
5. ``result.json`` carries the five outer fields and a nonempty ``case_id``;
6. ``status`` is one of the unified status values and matches ``all_pass``;
7. when the shape is expected to produce an artefact, the file named by
   ``file_name`` exists (basename only) inside the output directory;
8. nothing is written outside the output directory;
9. (fatal) every metric is false;
10. (fatal) the result status is ``failed`` and no artwork is claimed.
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
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import export_artwork as exporter  # noqa: E402

SETTINGS = exporter.load_policy()
METRIC_IDS = SETTINGS.get("metric_ids", [])
STATUSES = SETTINGS.get("status.values", [])

FIGURE = """
import matplotlib.pyplot as plt
import numpy as np

def make_figure():
    x = np.linspace(0, 2*np.pi, 64)
    fig, ax = plt.subplots()
    ax.plot(x, np.sin(x), linewidth=0.12, label="curve")
    ax.set(xlabel="t", ylabel="s", title="shape matrix")
    ax.legend(frameon=False)
    return fig
"""


def shape_specs() -> List[Dict[str, Any]]:
    base = {"file_name": "out.tiff", "size_mm": [40, 30], "dpi": 100, "color_mode": "RGB", "compression": "lzw"}
    flat = dict(base)
    return [
        {"shape": "flat-mm", "requirements": dict(base), "expect": "success"},
        {"shape": "unit-suffixed-mixed", "requirements": {"file_name": "out.tiff", "width_mm": 40, "height_in": 1.2,
                                                          "dpi": 100, "color_mode": "RGB", "compression": "lzw"},
         "expect": "success"},
        {"shape": "unit-suffixed-incomplete", "requirements": {"file_name": "out.tiff", "width_mm": 40,
                                                              "dpi": 100, "color_mode": "RGB"}, "expect": "failed"},
        {"shape": "size-string", "requirements": {"file_name": "out.tiff", "physical_size": "40 x 30 millimetres",
                                                   "dpi": 100, "color_mode": "RGB", "compression": "lzw"},
         "expect": "success"},
        {"shape": "size-string-unsupported-unit", "requirements": {"file_name": "out.tiff",
                                                                   "physical_size": "40 x 30 furlongs",
                                                                   "dpi": 100, "color_mode": "RGB"},
         "expect": "failed"},
        {"shape": "size-list-mm", "requirements": {"file_name": "out.tiff", "size_mm": [40, 30], "dpi": 100,
                                                   "color_mode": "RGB", "compression": "lzw"}, "expect": "success"},
        {"shape": "size-centimetre", "requirements": {"file_name": "out.tiff", "physical_size": {"width": 4, "height": 3,
                                                                                                 "unit": "centimeter"},
                                                      "dpi": 100, "color_mode": "RGB"}, "expect": "success"},
        {"shape": "width-height-plain-inches", "requirements": {"file_name": "out.tiff", "width": 1.6, "height": 1.2,
                                                                 "unit": "in", "dpi": 100, "color_mode": "RGB"},
         "expect": "success"},
        {"shape": "points", "requirements": {"file_name": "out.tiff", "width_pt": 288, "height_pt": 216, "dpi": 100,
                                             "color_mode": "GRAY", "compression": "none"}, "expect": "success"},
        {"shape": "dpi-alias-ppi", "requirements": {"file_name": "out.tiff", "size_mm": [40, 30], "ppi": 120,
                                                    "color_mode": "RGB", "compression": "lzw"}, "expect": "success"},
        {"shape": "dpi-object", "requirements": {"file_name": "out.tiff", "size_mm": [40, 30],
                                                 "resolution_dpi": {"x": 120, "y": 120}, "color_mode": "RGB"},
         "expect": "success"},
        {"shape": "colour-lowercase", "requirements": {"file_name": "out.tiff", "size_mm": [40, 30], "dpi": 100,
                                                       "color_space": "rgb", "compression": "TIFF_LZW"},
         "expect": "success"},
        {"shape": "colour-devicegrey", "requirements": {"file_name": "out.tiff", "size_mm": [40, 30], "dpi": 100,
                                                        "colorspace": "DeviceGrey"}, "expect": "success"},
        {"shape": "colour-unsupported", "requirements": {"file_name": "out.tiff", "size_mm": [40, 30], "dpi": 100,
                                                         "color_mode": "PANTONE 485"}, "expect": "partial"},
        {"shape": "compression-uncompressed", "requirements": {"file_name": "out.tiff", "size_mm": [40, 30], "dpi": 100,
                                                               "color_mode": "RGB", "compression": "uncompressed"},
         "expect": "success"},
        {"shape": "transparent-boolean-string", "requirements": {"file_name": "out.tiff", "size_mm": [40, 30],
                                                                 "dpi": 110, "color_mode": "RGBA",
                                                                 "compression": "deflate", "transparent": "true"},
         "expect": "success"},
        {"shape": "size-cap-string", "requirements": {"file_name": "out.tiff", "size_mm": [40, 30], "dpi": 100,
                                                      "color_mode": "RGB", "compression": "lzw",
                                                      "file_size_limit": "< 5 MB"}, "expect": "success"},
        {"shape": "size-cap-dict", "requirements": {"file_name": "out.tiff", "size_mm": [40, 30], "dpi": 100,
                                                    "color_mode": "RGB", "compression": "lzw",
                                                    "max_file_size": {"max": 0.001, "unit": "mb"}, },
         "expect": "partial"},
        {"shape": "alias-output-file", "requirements": {"output_file": "out.tiff", "size_mm": [40, 30], "dpi": 100,
                                                        "color_mode": "RGB", "compression": "lzw"},
         "expect": "success"},
        {"shape": "font-family-list", "requirements": {"file_name": "out.pdf", "size_mm": [60, 45], "dpi": 144,
                                                       "color_mode": "RGB", "font_family": ["DejaVu Sans", "Helvetica"],
                                                       "embed_fonts": "true", "preserve_vector": "yes"},
         "expect": "success"},
        {"shape": "wrapper-technical", "requirements": {"case_id": "wrapper-cases",
                                                        "technical_requirements": {"file_name": "out.pdf",
                                                                                   "size_mm": [60, 45], "dpi": 144,
                                                                                   "color_mode": "RGB",
                                                                                   "embed_fonts": "true"}},
         "expect": "success"},
        {"shape": "wrapper-specification", "requirements": {"specification": {"file_name": "out.eps", "size_mm": [60, 45],
                                                                              "dpi": 144, "color_mode": "RGB",
                                                                              "preserve_vector": "yes"}},
         "expect": "success"},
        {"shape": "wrapper-list-root", "requirements": [{"case_id": "list-root", "file_name": "out.tiff",
                                                         "size_mm": [40, 30], "dpi": 100, "color_mode": "RGB"}],
         "expect": "success"},
        {"shape": "extension-format-conflict", "requirements": {"case_id": "conflict", "file_name": "out.pdf",
                                                                "format": "tiff", "size_mm": [40, 30], "dpi": 100,
                                                                "color_mode": "RGB"}, "expect": "success"},
        {"shape": "colour-conversion-cmyk-pdf", "requirements": {"case_id": "shape-cmyk-pdf", "file_name": "out.pdf",
                                                              "size_mm": [60, 45], "dpi": 144, "color_mode": "CMYK",
                                                              "embed_fonts": True, "preserve_vector": True},
         "switch": True, "expect": "success"},
        {"shape": "colour-conversion-gray-eps", "requirements": {"case_id": "shape-gray-eps", "file_name": "out.eps",
                                                              "size_mm": [60, 45], "dpi": 144, "color_mode": "GRAY",
                                                              "embed_fonts": True, "preserve_vector": True},
         "switch": True, "expect": "success"},
        {"shape": "colour-rgb-never-rewritten", "requirements": {"case_id": "shape-rgb-noop", "file_name": "out.pdf",
                                                                "size_mm": [60, 45], "dpi": 144, "color_mode": "RGB",
                                                                "embed_fonts": True, "preserve_vector": True},
         "switch": True, "expect": "success"},
        {"shape": "fatal-no-dimensions", "requirements": {"case_id": "fatal-dims", "file_name": "out.tiff", "dpi": 100},
         "expect": "failed"},
        {"shape": "fatal-unknown-format", "requirements": {"case_id": "fatal-fmt", "file_name": "out.png",
                                                            "size_mm": [40, 30], "dpi": 100}, "expect": "failed"},
        {"shape": "fatal-empty-object", "requirements": {}, "expect": "failed"},
        {"shape": "fatal-no-figure", "requirements": dict(base), "figure": "missing", "expect": "failed"},
    ]


def run_one(shape: Dict[str, Any], tmp: Path) -> Dict[str, Any]:
    case = tmp / shape["shape"]
    case.mkdir(parents=True, exist_ok=True)
    requirements = case / "requirements.json"
    requirements.write_text(json.dumps(shape["requirements"], indent=2, ensure_ascii=False), encoding="utf-8")
    figure = tmp / "figure.py"
    if not figure.is_file():
        figure.write_text(FIGURE, encoding="utf-8")
    used_figure = tmp / "does-not-exist.py" if shape.get("figure") == "missing" else figure
    env = None
    if shape.get("switch"):
        env = dict(os.environ)
        env[SETTINGS.get("vector_color_conversion.selection.ghostscript_disable_env",
                        "ARTWORK_EXPORT_DISABLE_GHOSTSCRIPT")] = "1"
    out = case / "out"
    completed = subprocess.run([sys.executable, str(ROOT / "scripts" / "export_artwork.py"),
                                str(requirements), str(used_figure), str(out)], capture_output=True, text=True, env=env)
    preflight = json.loads((out / "preflight.json").read_text(encoding="utf-8")) if (out / "preflight.json").is_file() else None
    result = json.loads((out / "result.json").read_text(encoding="utf-8")) if (out / "result.json").is_file() else None
    expected_artwork = None
    try:
        raw = json.loads(requirements.read_text(encoding="utf-8"))
        normalized, _d, _w = exporter.normalize_requirements(raw, SETTINGS, fallback_case_id="shape")
        expected_artwork = normalized["file_name"]
    except Exception:
        expected_artwork = shape["requirements"].get("file_name") if isinstance(shape["requirements"], dict) else None
    escaped = [p for p in tmp.rglob("*") if p.is_file() and "out" not in p.parts and p.name.endswith((".pdf", ".tiff", ".eps"))]

    checks: List[Tuple[bool, str]] = []
    checks.append((completed.returncode == 0, "exit 0"))
    checks.append((preflight is not None and result is not None, "preflight.json and result.json written"))
    metrics = (preflight or {}).get("metrics") or {}
    fields = SETTINGS.get("preflight_contract.metric_fields", [])
    checks.append((sorted(metrics) == sorted(METRIC_IDS), "13 standard metrics present"))
    checks.append((all(all(field in (metrics.get(name) or {}) for field in fields) for name in metrics), "metric field contract"))
    conjunction = bool(metrics) and all((metrics[name] or {}).get("pass") is True for name in metrics)
    checks.append(((preflight or {}).get("all_pass") is conjunction, "all_pass is the conjunction"))
    outer = SETTINGS.get("result_contract.outer_fields", [])
    checks.append((all(field in (result or {}) for field in outer) and isinstance((result or {}).get("case_id"), str)
                   and bool((result or {}).get("case_id")), "result outer contract with nonempty case_id"))
    status = (result or {}).get("status")
    checks.append((status in STATUSES and (status == "success") == bool(conjunction) or status == "failed",
                   f"status {status!r} consistent"))
    artifact = out / expected_artwork if expected_artwork else None
    if shape["expect"] == "failed":
        checks.append((not (artifact and artifact.is_file()) or status == "failed", "no conforming artefact claimed"))
        checks.append((bool(metrics) and all((metrics[name] or {}).get("pass") is False for name in metrics),
                       "fatal shape reports every metric false"))
        checks.append((status == "failed", "fatal shape reports status failed"))
    else:
        checks.append((bool(artifact and artifact.is_file()), f"artefact {expected_artwork} written (no refusal path)"))
        if shape["shape"] == "colour-conversion-cmyk-pdf":
            measured = (preflight.get("metrics") or {}).get("color_mode", {}).get("measured", {})
            operators = measured.get("operators") or {}
            checks.append((operators.get("CMYK", 0) > 0 and operators.get("RGB", 0) == 0,
                           "device CMYK operators present and device RGB absent"))
            checks.append((measured.get("conversion", {}).get("verified") is True
                           and measured.get("conversion", {}).get("method") == "python-operator-rewrite",
                           "the Ghostscript switch forced the verified pure-Python rewrite"))
        if shape["shape"] == "colour-conversion-gray-eps":
            measured = (preflight.get("metrics") or {}).get("color_mode", {}).get("measured", {})
            operators = measured.get("operators") or {}
            checks.append((operators.get("GRAY", 0) > 0 and operators.get("RGB", 0) == 0
                           and operators.get("CMYK", 0) == 0,
                           "device gray operators present, RGB and CMYK absent"))
        if shape["shape"] == "colour-rgb-never-rewritten":
            checks.append(((preflight.get("export") or {}).get("postprocess") is None,
                           "an RGB requirement never enters the colour-conversion path"))
        checks.append((not escaped, "nothing written outside the output directory"))
    return {"shape": shape["shape"], "expect": shape["expect"], "status": status,
            "all_pass": (preflight or {}).get("all_pass"),
            "failed_metrics": sorted(name for name in metrics if not (metrics[name] or {}).get("pass")),
            "exit_code": completed.returncode,
            "checks": [{"pass": flag, "check": label} for flag, label in checks]}


def main(argv: List[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 and not argv[1].startswith("--") else ROOT
    json_out: Optional[Path] = None
    if "--json-out" in argv:
        json_out = Path(argv[argv.index("--json-out") + 1])
    rows: List[Dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="artwork-shapes-") as tmp_name:
        for shape in shape_specs():
            rows.append(run_one(shape, Path(tmp_name)))
    total = sum(len(row["checks"]) for row in rows)
    passed = sum(1 for row in rows for check in row["checks"] if check["pass"])
    mismatched = [row["shape"] for row in rows if row["status"] != row["expect"]]
    report = {"shapes": rows, "total_checks": total, "passed_checks": passed,
              "status_mismatches": mismatched,
              "verdict": "PASS" if passed == total and not mismatched else "FAIL"}
    text = json.dumps(report, indent=2, sort_keys=True)
    if json_out:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"{report['verdict']}  case_shape_matrix: {passed}/{total} checks over {len(rows)} shapes; "
          f"status mismatches: {mismatched or 'none'}", file=sys.stderr)
    return 0 if report["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
