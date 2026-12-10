#!/usr/bin/env python3
"""Synthetic, self-contained tests for the figure-series Skill.

Every fixture is generated in a temporary directory.  No official input asset,
network service or external repository is used.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import traceback
import zlib
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import series  # noqa: E402
import svgkit  # noqa: E402

SERIES_A = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="200" height="120" viewBox="0 0 200 120">
 <g id="panel-a" class="panel">
  <text class="panel-label" x="6" y="16" font-family="Times New Roman" font-size="9">a)</text>
  <rect id="sample-box" data-role="sample" x="20" y="30" width="40" height="30" fill="#ff0000" stroke="#000000" stroke-width="1.2"/>
  <rect id="control-box" data-role="control" x="80" y="30" width="40" height="30" fill="#0000ff" stroke="#000000" stroke-width="1.2"/>
  <path d="M 20 80 L 180 80" stroke="#111111" stroke-width="0.8" fill="none" stroke-dasharray="4,2"/>
  <text x="20" y="100" font-family="Times New Roman" font-size="9">Sample</text>
 </g>
</svg>
"""

SERIES_B = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="200" height="120" viewBox="0 0 200 120">
 <g id="panel-b" class="panel">
  <text class="panel-label" x="6" y="16" font-family="Arial" font-size="10">b)</text>
  <rect id="sample-box" data-role="sample" x="20" y="30" width="40" height="30" fill="#cc0000" stroke="#222222" stroke-width="1.8"/>
  <rect id="control-box" data-role="control" x="80" y="30" width="40" height="30" fill="#000080" stroke="#222222" stroke-width="1.8"/>
  <path d="M 20 80 L 180 80" stroke="#222222" stroke-width="1.1" fill="none" stroke-dasharray="5 3"/>
  <text x="20" y="100" font-family="Arial" font-size="10">Sample</text>
 </g>
</svg>
"""

STYLE = {
    "palette": {"sample": "#D55E00", "control": "#0072B2"},
    "font_family": "DejaVu Sans",
    "strokes": {"widths": [0.75, 1.5]},
    "panel_labels": {"case": "upper", "format": "letter"},
    "export": {"preview_required": False},
}

ASSET_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="40" height="80" viewBox="0 0 40 80">
 <g id="tube" data-role="sample">
  <rect x="10" y="10" width="20" height="55" rx="6" fill="crimson" stroke="black" stroke-width="1"/>
  <path d="M10 20 L30 20" stroke="black" stroke-width="0.5"/>
 </g>
</svg>
"""

ASSET_FIGURE = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="200" height="120" viewBox="0 0 200 120">
 <g id="panel-a" class="panel">
  <text class="panel-label" x="6" y="16" font-family="Times" font-size="9">a)</text>
  <use id="sample-prep" xlink:href="../assets/sample_tube.svg#tube" x="20" y="20"/>
  <rect id="control-box" data-role="control" x="100" y="30" width="40" height="30" style="fill:navy;stroke:#222;stroke-width:1.8"/>
  <text x="20" y="100" font-family="Times" font-size="9">sample tube</text>
 </g>
</svg>
"""


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def json_write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def make_basic(root: Path, case_extra: Optional[Dict[str, Any]] = None) -> Path:
    input_dir = root / "input"
    case = {"case_id": "TEST-01"}
    if case_extra:
        case.update(case_extra)
    json_write(input_dir / "case.json", case)
    write(input_dir / "task.md", "Unify the style of the series and preserve scientific geometry.\n")
    write(input_dir / "series" / "style.json", json.dumps(STYLE))
    write(input_dir / "series" / "series_a.svg", SERIES_A)
    write(input_dir / "series" / "series_b.svg", SERIES_B)
    return input_dir


def make_asset_case(root: Path, broken: Optional[str] = None) -> Path:
    input_dir = root / "input"
    json_write(input_dir / "case.json", {
        "case_id": "TEST-ASSET",
        "output_contract": {
            "type": "object",
            "properties": {
                "figures": {"type": "array"},
                "style_spec": {"type": "string"},
                "asset_map": {"type": "string"},
                "status": {"type": "string"},
            },
            "required": ["figures", "style_spec", "asset_map", "status"],
        },
    })
    write(input_dir / "task.md", "Use the supplied sample tube asset without substitution.\n")
    write(input_dir / "series" / "style.json", json.dumps({
        "colors": {"sample": "#D55E00", "control": "#0072B2"},
        "typography": {"font_family": "DejaVu Sans", "font_sizes": [8, 10]},
        "role_map": {"#tube": "sample"},
        "export": {"preview_required": False},
    }))
    write(input_dir / "series" / "terms.csv", "term,role\n核磁管,sample\nsample tube,sample\n")
    json_write(input_dir / "series" / "assets_map.json", {
        "objects": [{
            "object_id": "sample_tube", "object_name": "NMR sample tube",
            "asset": "assets/sample_tube.svg", "role": "sample",
            "figure": "series_a.svg", "stage": "sample-prep", "required": True,
        }]
    })
    write(input_dir / "assets" / "sample_tube.svg", ASSET_SVG)
    write(input_dir / "series" / "series_a.svg", ASSET_FIGURE)
    write(input_dir / "series" / "series_b.svg", """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="200" height="120" viewBox="0 0 200 120">
 <g id="panel-b" class="panel">
  <text class="panel-label" x="6" y="16" font-family="Arial" font-size="10">b)</text>
  <rect id="control-box" data-role="control" x="100" y="30" width="40" height="30" fill="#000080" stroke="#222222" stroke-width="1.8"/>
  <text x="20" y="100" font-family="Arial" font-size="10">sample tube</text>
 </g>
</svg>
""")
    if broken == "missing":
        (input_dir / "assets" / "sample_tube.svg").unlink()
    return input_dir


def run_cli(input_dir: Path, out: Path, work: Path, *extra: str,
            renderer: str = "auto") -> Tuple[int, Dict[str, Any], str]:
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [sys.executable, str(SCRIPTS / "series.py"), "run",
               "--input-dir", str(input_dir), "--output", str(out), "--work", str(work),
               "--renderer", renderer, *extra]
    completed = subprocess.run(command, capture_output=True, text=True, env=env)
    result_path = out / "result.json"
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else {}
    return completed.returncode, result, completed.stdout + completed.stderr


def assert_true(condition: Any, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Tests


def test_two_figure_style_unification(temp: Path) -> None:
    input_dir = make_basic(temp)
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "success", f"run failed: {log}\n{result}")
    a = read_text(temp / "out" / "series_a.svg")
    b = read_text(temp / "out" / "series_b.svg")
    for colour in ('fill="#d55e00"', 'fill="#0072b2"', 'font-family="DejaVu Sans"'):
        assert_true(colour in a and colour in b, f"missing unified token {colour}")
    assert_true('fill="#d55e00"' in a and 'fill="#0072b2"' in a, "semantic fills missing")
    assert_true('stroke-dasharray="4 3"' in a and 'stroke-dasharray="4 3"' in b,
                "dash patterns were not unified")
    spec = json.loads(read_text(temp / "out" / "style_spec.json"))
    assert_true(spec["roles"]["sample"]["fill"] != spec["roles"]["control"]["fill"],
                "semantic roles collapsed to one colour")


def test_inherited_and_style_attribute(temp: Path) -> None:
    input_dir = temp / "input"
    json_write(input_dir / "case.json", {"case_id": "TEST-INHERIT"})
    write(input_dir / "series" / "style.json", json.dumps({
        "palette": {"sample": "#D55E00", "control": "#0072B2"},
        "font_family": "DejaVu Sans", "strokes": {"widths": [1]},
        "export": {"preview_required": False},
    }))
    write(input_dir / "series" / "series_a.svg", """<svg xmlns="http://www.w3.org/2000/svg" width="160" height="100" viewBox="0 0 160 100">
 <g id="p" class="panel"><text class="panel-label" x="4" y="14">a)</text>
  <g id="sample-group" data-role="sample" style="fill:#ff0000;stroke:#000;stroke-width:1.2">
   <rect x="10" y="20" width="40" height="30"/><circle cx="80" cy="35" r="16"/>
  </g>
  <g id="control-group" data-role="control" style="fill:#0000ff"><rect x="110" y="20" width="30" height="30"/></g>
 </g></svg>""")
    write(input_dir / "series" / "series_b.svg", """<svg xmlns="http://www.w3.org/2000/svg" width="160" height="100" viewBox="0 0 160 100">
 <g id="q" class="panel"><text class="panel-label" x="4" y="14">b)</text>
  <g id="sample-group" data-role="sample" style="fill:#cc0000;stroke:#222;stroke-width:1.8">
   <rect x="10" y="20" width="40" height="30"/><circle cx="80" cy="35" r="16"/>
  </g>
  <g id="control-group" data-role="control" style="fill:#000080"><rect x="110" y="20" width="30" height="30"/></g>
 </g></svg>""")
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result["status"] == "success", f"run failed: {log}")
    a = read_text(temp / "out" / "series_a.svg")
    assert_true("fill:#d55e00" in a, "style-attribute fill was not rewritten")
    assert_true('fill="#d55e00"' in a, "inherited fill was not made explicit on the child")
    assert_true("stroke-width:1" in a or 'stroke-width="1"' in a, "inherited stroke width not normalised")


def test_stylesheet_rule_normalization(temp: Path) -> None:
    input_dir = temp / "input"
    json_write(input_dir / "case.json", {"case_id": "TEST-CSS"})
    write(input_dir / "series" / "style.json", json.dumps({
        "palette": {"sample": "#D55E00", "control": "#0072B2"},
        "font_family": "DejaVu Sans",
    }))
    fixture = """<svg xmlns="http://www.w3.org/2000/svg" width="160" height="100" viewBox="0 0 160 100">
 <style>.sample{fill:#ff0000;stroke:#000;stroke-width:1.2}.control{fill:#0000ff}.label{font-family:Times;font-size:9}</style>
 <g id="p" class="panel"><text class="panel-label label" x="4" y="14">a)</text>
  <rect class="sample" data-role="sample" x="10" y="20" width="40" height="30"/>
  <rect class="control" data-role="control" x="70" y="20" width="40" height="30"/>
 </g></svg>"""
    write(input_dir / "series" / "series_a.svg", fixture)
    write(input_dir / "series" / "series_b.svg", fixture.replace(">a)</text>", ">b)</text>"))
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0, log)
    out = read_text(temp / "out" / "series_a.svg")
    assert_true("fill:#d55e00 !important" in out, "stylesheet fill was not overridden in place")
    assert_true('font-family="DejaVu Sans" !important' in out or "font-family:DejaVu Sans !important" in out,
                "stylesheet font family was not overridden")
    assert_true("#ff0000" in out, "original stylesheet rule was not preserved for unrelated properties")


def test_structure_frozen(temp: Path) -> None:
    input_dir = make_basic(temp)
    source = svgkit.parse_svg(input_dir / "series" / "series_a.svg")
    before = svgkit.fingerprint(source.root)
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0, log)
    output = svgkit.parse_svg(temp / "out" / "series_a.svg")
    after = svgkit.fingerprint(output.root)
    for key in ("element_count", "structure_sha256", "geometry_sha256", "text_sha256", "tag_counts"):
        assert_true(str(before[key]) == str(after[key]), f"protected fingerprint changed: {key}")
    assert_true(source.root.get("viewBox") == output.root.get("viewBox"), "viewBox changed")


def test_panel_label_normalization(temp: Path) -> None:
    input_dir = make_basic(temp)
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0, log)
    for name, expected in (("series_a.svg", "A"), ("series_b.svg", "B")):
        doc = svgkit.parse_svg(temp / "out" / name)
        labels = [svgkit.panel_label_text(e) for e in svgkit.text_elements(doc.root)
                  if svgkit._is_panel_label(e)]
        assert_true(labels == [expected], f"{name} panel labels: {labels}")


def test_asset_map_validation(temp: Path) -> None:
    input_dir = make_asset_case(temp)
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result["status"] == "success", f"asset case failed: {log}\n{result}")
    assert_true((temp / "out" / "sample_tube.svg").exists(), "normalised asset missing")
    asset_text = read_text(temp / "out" / "sample_tube.svg")
    assert_true("#d55e00" in asset_text, "asset role colour was not applied")
    figure = read_text(temp / "out" / "series_a.svg")
    assert_true('href="sample_tube.svg#tube"' in figure, "asset href was not safely flattened")
    asset_map = json.loads(read_text(temp / "out" / "asset_map.json"))
    assert_true(asset_map["objects"][0]["role"] == "sample", "organiser role lost")
    assert_true(asset_map["objects"][0]["asset_sha256"], "asset provenance hash missing")
    assert_true(asset_map["objects"][0].get("usage_verified") is True, "required asset use was not verified")
    assert_true(asset_map["objects"][0].get("stage_verified") is True, "declared asset stage was not verified")


def test_missing_required_asset_fails(temp: Path) -> None:
    input_dir = make_asset_case(temp, broken="missing")
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code != 0, "missing asset did not fail")
    assert_true(result.get("status") == "failed", f"expected failed: {result}")
    assert_true(not result.get("figures"), "failed run claimed figures")
    assert_true(not (temp / "out" / "series_a.svg").exists(), "failed run left a claimed normalized figure")


def test_doctype_rejected(temp: Path) -> None:
    input_dir = make_basic(temp)
    text = read_text(input_dir / "series" / "series_a.svg")
    write(input_dir / "series" / "series_a.svg", '<!DOCTYPE svg [<!ENTITY x "y">]>\n' + text)
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code != 0 and result.get("status") == "failed", "DOCTYPE was not rejected")
    assert_true("DOCTYPE" in json.dumps(result), "failure did not explain the DTD rejection")


def test_external_reference_rejected(temp: Path) -> None:
    input_dir = make_asset_case(temp)
    text = read_text(input_dir / "series" / "series_a.svg")
    write(input_dir / "series" / "series_a.svg", text.replace("../assets/sample_tube.svg#tube",
                                                              "https://example.com/tube.svg#tube"))
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code != 0 and result.get("status") == "failed", "external href was not rejected")
    assert_true("external" in json.dumps(result).lower(), "failure did not explain external reference")


def test_deterministic_repeated_output(temp: Path) -> None:
    input_dir = make_basic(temp)
    code1, result1, log1 = run_cli(input_dir, temp / "out1", temp / "work1", "--no-preview")
    code2, result2, log2 = run_cli(input_dir, temp / "out2", temp / "work2", "--no-preview")
    assert_true(code1 == 0 and code2 == 0, f"runs failed: {log1}\n{log2}")
    for name in ("series_a.svg", "series_b.svg", "style_spec.json", "asset_map.json"):
        assert_true(read_text(temp / "out1" / name) == read_text(temp / "out2" / name),
                    f"non-deterministic output: {name}")


def test_case_id_and_contract(temp: Path) -> None:
    input_dir = make_basic(temp, {
        "case_id": "CASE-X-42",
        "output_contract": {
            "type": "object",
            "properties": {
                "figures": {"type": "array"},
                "style_spec": {"type": "string"},
                "asset_map": {"type": "string"},
                "status": {"type": "string"},
                "run_id": {"type": "string"},
            },
            "required": ["figures", "style_spec", "asset_map", "status", "run_id"],
        },
    })
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0, log)
    assert_true(result["case_id"] == "CASE-X-42", f"case_id changed: {result.get('case_id')}")
    for field, expected_type in (("figures", list), ("style_spec", str),
                                 ("asset_map", str), ("status", str), ("run_id", str)):
        assert_true(field in result, f"contract field missing: {field}")
        assert_true(isinstance(result[field], expected_type), f"contract type wrong: {field}")
    assert_true(result["status"] == "success", f"expected success, got {result['status']}")


def test_wrapped_case_and_contract(temp: Path) -> None:
    input_dir = make_basic(temp)
    json_write(input_dir / "case.json", {
        "payload": {
            "case": {
                "case_id": "WRAPPED-CASE-07",
                "output_contract": {
                    "type": "object",
                    "properties": {
                        "normalized_figures": {"type": "array"},
                        "style_config": {"type": "string"},
                        "asset_mapping": {"type": "string"},
                        "status": {"type": "string"},
                    },
                    "required": ["normalized_figures", "style_config", "asset_mapping", "status"],
                },
            }
        }
    })
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0, log)
    assert_true(result.get("case_id") == "WRAPPED-CASE-07", f"wrapped case_id lost: {result}")
    assert_true(result.get("normalized_figures") == result.get("figures"), "wrapped figure contract not mapped")
    assert_true(result.get("style_config") == "style_spec.json", "wrapped style contract not mapped")
    assert_true(result.get("asset_mapping") == "asset_map.json", "wrapped asset contract not mapped")
    assert_true(result.get("status") == "success", f"wrapped contract run not successful: {result}")


def test_conflicting_wrapped_case_rejected(temp: Path) -> None:
    input_dir = make_basic(temp)
    json_write(input_dir / "case.json", {
        "payload": {"case_id": "CASE-A"},
        "metadata": {"case_id": "CASE-B"},
    })
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code != 0 and result.get("status") == "failed", "conflicting wrapped case IDs were guessed")
    assert_true("conflicting wrapped values" in (log + json.dumps(result)).lower(), "conflict not explained")


def test_table_style_contract(temp: Path) -> None:
    input_dir = make_basic(temp, {
        "case_id": "TABLE-CONTRACT",
        "output_contract": {
            "fields": [
                {"name": "figure_files", "type": "array", "required": True},
                {"field": "style_config_path", "type": "string", "required": True},
                {"key": "asset_map_path", "type": "string", "required": True},
                {"name": "status", "type": "string", "required": True},
            ]
        },
    })
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "success", f"table contract failed: {log}\n{result}")
    assert_true(result.get("figure_files") == result.get("figures"), "table contract figures not mapped")
    assert_true(result.get("style_config_path") == "style_spec.json", "table contract style not mapped")
    assert_true(result.get("asset_map_path") == "asset_map.json", "table contract assets not mapped")


def test_zero_case_id_preserved(temp: Path) -> None:
    input_dir = make_basic(temp, {"case_id": 0})
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0, log)
    assert_true(result.get("case_id") == 0 and isinstance(result.get("case_id"), int),
                f"falsy case_id changed: {result.get('case_id')!r}")


def test_nested_object_contract(temp: Path) -> None:
    input_dir = make_basic(temp, {
        "case_id": "NESTED-CONTRACT",
        "output_contract": {
            "type": "object",
            "properties": {
                "payload": {
                    "type": "object",
                    "properties": {
                        "run_status": {"type": "string"},
                        "normalized_figures": {"type": "array"},
                        "style_config_path": {"type": "string"},
                        "asset_map_path": {"type": "string"},
                    },
                    "required": ["run_status", "normalized_figures", "style_config_path", "asset_map_path"],
                }
            },
            "required": ["payload"],
        },
    })
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "success", f"nested contract failed: {log}\n{result}")
    payload = result.get("payload")
    assert_true(isinstance(payload, dict), "nested payload missing")
    assert_true(payload.get("run_status") == "success", f"nested status wrong: {payload}")
    assert_true(payload.get("normalized_figures") == result.get("figures"), "nested figures not mapped")
    assert_true(payload.get("style_config_path") == "style_spec.json", "nested style path not mapped")
    assert_true(payload.get("asset_map_path") == "asset_map.json", "nested asset path not mapped")


def test_required_asset_must_be_used(temp: Path) -> None:
    input_dir = make_asset_case(temp)
    figure = input_dir / "series" / "series_a.svg"
    write(figure, read_text(figure).replace('  <use id="sample-prep" xlink:href="../assets/sample_tube.svg#tube" x="20" y="20"/>\n', ""))
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code != 0 and result.get("status") == "failed", "unused required asset was claimed as used")
    assert_true("not referenced" in (log + json.dumps(result)).lower(), "unused asset failure not explained")


def test_javascript_url_rejected(temp: Path) -> None:
    input_dir = make_basic(temp)
    figure = input_dir / "series" / "series_a.svg"
    write(figure, read_text(figure).replace('fill="#ff0000"', 'fill="url(javascript:alert(1))"', 1))
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code != 0 and result.get("status") == "failed", "javascript url() was accepted")
    assert_true("url()" in (log + json.dumps(result)).lower(), "unsafe CSS failure not explained")


def test_declared_basename_figures(temp: Path) -> None:
    input_dir = temp / "input"
    json_write(input_dir / "case.json", {"case_id": "DECLARED-FIGURES", "figures": ["alpha.svg", "beta.svg"]})
    write(input_dir / "task.md", "Unify the two declared figures without changing geometry.\n")
    write(input_dir / "style.json", json.dumps({"font_family": "DejaVu Sans"}))
    for name, label in (("alpha.svg", "A"), ("beta.svg", "B")):
        write(input_dir / "inputs" / name, f'''<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60" viewBox="0 0 80 60">
 <g id="panel-{label.lower()}" class="panel"><text class="panel-label" x="3" y="10">{label}</text>
 <rect x="10" y="20" width="30" height="20" fill="#888"/></g></svg>''')
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and len(result.get("figures", [])) == 2, f"declared basename figures missed: {log}\n{result}")


def test_partial_status_alias_and_validate_preserved(temp: Path) -> None:
    input_dir = make_basic(temp, {
        "case_id": "STATUS-ALIAS",
        "output_contract": {
            "type": "object",
            "properties": {"run_status": {"type": "string"}},
            "required": ["run_status"],
        },
    })
    json_write(input_dir / "series" / "style.json", {
        "palette": {"sample": "#D55E00", "control": "#D55E00"},
        "font_family": "DejaVu Sans",
        "export": {"preview_required": False},
    })
    out, work = temp / "out", temp / "work"
    code, result, log = run_cli(input_dir, out, work, "--no-preview")
    assert_true(code == 0 and result.get("status") == "partial", f"expected ambiguity partial: {log}\n{result}")
    assert_true(result.get("run_status") == "partial", "status alias contradicted top-level status")
    env = dict(os.environ); env["PYTHONDONTWRITEBYTECODE"] = "1"
    completed = subprocess.run([sys.executable, str(SCRIPTS / "series.py"), "validate",
                                "--input-dir", str(input_dir), "--output", str(out)],
                               capture_output=True, text=True, env=env)
    validated = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert_true(completed.returncode == 0, completed.stdout + completed.stderr)
    assert_true(validated.get("status") == "partial" and validated.get("run_status") == "partial",
                f"validate upgraded honest partial: {validated}")


def test_validation_downgrade_refreshes_status_alias(temp: Path) -> None:
    input_dir = make_basic(temp, {
        "case_id": "STATUS-DOWNGRADE",
        "output_contract": {
            "type": "object",
            "properties": {
                "run_status": {"type": "string"},
                "payload": {
                    "type": "object",
                    "properties": {
                        "status": {"type": "string"},
                        "result_status": {"type": "string"},
                    },
                    "required": ["status", "result_status"],
                },
            },
            "required": ["run_status", "payload"],
        },
    })
    out, work = temp / "out", temp / "work"
    code, result, log = run_cli(input_dir, out, work, "--no-preview")
    assert_true(code == 0 and result.get("status") == result.get("run_status") == "success", log)
    assert_true(result.get("payload", {}).get("status") == "success" and
                result.get("payload", {}).get("result_status") == "success", "initial nested status aliases wrong")
    svg = out / "series_a.svg"
    write(svg, read_text(svg).replace('x="20"', 'x="21"', 1))
    env = dict(os.environ); env["PYTHONDONTWRITEBYTECODE"] = "1"
    completed = subprocess.run([sys.executable, str(SCRIPTS / "series.py"), "validate",
                                "--input-dir", str(input_dir), "--output", str(out)],
                               capture_output=True, text=True, env=env)
    validated = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert_true(completed.returncode == 2, completed.stdout + completed.stderr)
    assert_true(validated.get("status") == "partial" and validated.get("run_status") == "partial",
                f"validation downgrade left stale top-level alias: {validated}")
    assert_true(validated.get("payload", {}).get("status") == "partial" and
                validated.get("payload", {}).get("result_status") == "partial",
                f"validation downgrade left stale nested alias: {validated}")


def test_raster_href_rewritten_to_copied_output(temp: Path) -> None:
    input_dir = temp / "input"
    json_write(input_dir / "case.json", {"case_id": "RASTER-REF"})
    write(input_dir / "task.md", "Preserve the supplied raster asset reference.\n")
    write(input_dir / "series" / "style.json", json.dumps({"font_family": "DejaVu Sans", "export": {"preview_required": False}}))
    fixture = '''<svg xmlns="http://www.w3.org/2000/svg" width="100" height="70" viewBox="0 0 100 70">
 <g class="panel"><text class="panel-label" x="3" y="10">A</text><text x="5" y="65">Raster</text>
 <image id="scan" href="../assets/x.png" x="10" y="15" width="60" height="40"/></g></svg>'''
    write(input_dir / "series" / "series_a.svg", fixture)
    write(input_dir / "series" / "series_b.svg", fixture.replace(">A</text>", ">B</text>"))
    png = input_dir / "assets" / "x.png"; png.parent.mkdir(parents=True, exist_ok=True)
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 24)
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "partial", f"raster run failed dishonestly: {log}\n{result}")
    assert_true((temp / "out" / "x.png").read_bytes() == png.read_bytes(), "raster was not copied byte-identically")
    output_svg = read_text(temp / "out" / "series_a.svg")
    assert_true('href="x.png"' in output_svg and "../assets/x.png" not in output_svg,
                f"raster href not rewritten: {output_svg}")
    validation = json.loads(read_text(temp / "out" / "evidence" / "validation_report.json"))
    assert_true(validation.get("all_pass"), f"rewritten raster failed validation: {validation}")


def test_renderer_unavailable_partial(temp: Path) -> None:
    input_dir = make_basic(temp, {"export": {"preview_required": True}})
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", renderer="none")
    assert_true(code == 0, f"partial run should complete: {log}")
    assert_true(result.get("status") == "partial", f"status should be partial: {result.get('status')}")
    assert_true(result.get("previews") == [], "renderer-unavailable run claimed previews")
    assert_true(not list((temp / "out").glob("*.png")), "renderer-unavailable run produced a PNG")
    assert_true(any("renderer" in item.lower() for item in result.get("limitations", [])),
                "limitation did not mention the missing renderer")


def test_css_variables_nested_svg_and_unset(temp: Path) -> None:
    input_dir = temp / "input"
    json_write(input_dir / "case.json", {"case_id": "CSS-VARS"})
    json_write(input_dir / "style.json", {
        "palette": {"sample": "#D55E00"}, "font_family": "DejaVu Sans",
        "export": {"preview_required": False},
    })
    fixture = '''<svg xmlns="http://www.w3.org/2000/svg" width="120" height="80" viewBox="0 0 120 80">
<style>:root{--sample:#ff0000;--family:Times}.panel > .sample{fill:var(--sample);font-family:var(--family);stroke:#222}</style>
<svg x="0" y="0" width="120" height="80"><g class="panel" fill="#008000"><text class="panel-label" x="3" y="10">(a)</text>
<rect class="sample" data-role="sample" x="10" y="20" width="30" height="20"/><path fill="unset" d="M50 20h20v20h-20z"/></g></svg></svg>'''
    write(input_dir / "series_a.svg", fixture)
    write(input_dir / "series_b.svg", fixture.replace("#ff0000", "#cc0000").replace("(a)", "(b)"))
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "success", f"CSS variable run failed: {log}\n{result}")
    doc = svgkit.parse_svg(temp / "out" / "series_a.svg")
    resolver = svgkit.StyleResolver(doc)
    sample = next(e for e in doc.root.iter() if isinstance(e.tag, str) and e.get("class") == "sample")
    inherited = next(e for e in doc.root.iter() if isinstance(e.tag, str) and e.get("fill") == "unset")
    assert_true(svgkit.color_to_hex(svgkit.parse_color(resolver.get(sample, "fill")), False) == "#d55e00",
                "CSS variable role fill not normalized")
    assert_true(resolver.get(inherited, "fill") == "#008000", "CSS unset did not inherit")


def test_css_raster_reference_provenance(temp: Path) -> None:
    input_dir = temp / "input"
    json_write(input_dir / "case.json", {"case_id": "CSS-RASTER"})
    json_write(input_dir / "style.json", {"export": {"preview_required": False}})
    fixture = '''<svg xmlns="http://www.w3.org/2000/svg" width="100" height="70" viewBox="0 0 100 70">
<style>.scan{fill:url("assets/texture.png")}</style><g class="panel"><text class="panel-label" x="3" y="10">A</text><text x="5" y="65">scan</text>
<rect class="scan" x="10" y="15" width="60" height="40"/></g></svg>'''
    write(input_dir / "series_a.svg", fixture)
    write(input_dir / "series_b.svg", fixture.replace(">A</text>", ">B</text>"))
    asset = input_dir / "assets" / "texture.png"; asset.parent.mkdir(parents=True, exist_ok=True)
    asset.write_bytes(b"synthetic-raster-bytes")
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "partial", f"CSS raster run wrong: {log}\n{result}")
    assert_true('url("texture.png")' in read_text(temp / "out" / "series_a.svg"), "CSS URL was not rewritten")
    changes = json.loads(read_text(temp / "out" / "evidence" / "change_log.json"))
    assert_true(any(item.get("reference_type") == "css-url" for item in changes["href_rewrites"]),
                "CSS URL rewrite lacks evidence")
    copies = changes["raster_assets"]
    assert_true(copies and copies[0]["byte_preserved"] and copies[0]["referenced_by"],
                "raster provenance incomplete")


def test_embedded_raster_provenance(temp: Path) -> None:
    input_dir = temp / "input"
    json_write(input_dir / "case.json", {"case_id": "EMBEDDED-RASTER"})
    json_write(input_dir / "style.json", {"export": {"preview_required": False}})
    raw = b"embedded-pixel-payload"
    uri = "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
    fixture = f'''<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60" viewBox="0 0 80 60"><g class="panel">
<text class="panel-label" x="2" y="9">A</text><text x="5" y="55">image</text><image href="{uri}" x="10" y="15" width="30" height="20"/></g></svg>'''
    write(input_dir / "series_a.svg", fixture); write(input_dir / "series_b.svg", fixture.replace(">A</text>", ">B</text>"))
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "partial", f"embedded raster not partial: {log}\n{result}")
    asset_map = json.loads(read_text(temp / "out" / "asset_map.json"))
    embedded = asset_map.get("embedded_assets", [])
    assert_true(embedded and embedded[0]["sha256"] == hashlib.sha256(raw).hexdigest() and embedded[0]["bytes"] == len(raw),
                "embedded raster provenance missing")


def test_use_role_propagates_to_internal_fragment(temp: Path) -> None:
    input_dir = temp / "input"
    json_write(input_dir / "case.json", {"case_id": "USE-ROLE"})
    json_write(input_dir / "style.json", {"palette": {"sample": "#D55E00"}, "export": {"preview_required": False}})
    fixture = '''<svg xmlns="http://www.w3.org/2000/svg" width="100" height="70" viewBox="0 0 100 70"><defs><g id="tube"><rect x="0" y="0" width="15" height="30" fill="#ff0000"/></g></defs>
<g class="panel"><text class="panel-label" x="2" y="9">A</text><text x="5" y="65">tube</text><use data-role="sample" href="#tube" x="20" y="20"/></g></svg>'''
    write(input_dir / "series_a.svg", fixture); write(input_dir / "series_b.svg", fixture.replace(">A</text>", ">B</text>"))
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "success", f"use propagation failed: {log}\n{result}")
    doc = svgkit.parse_svg(temp / "out" / "series_a.svg"); resolver = svgkit.StyleResolver(doc)
    rect = next(e for e in doc.root.iter() if svgkit.local_name(e.tag) == "rect")
    assert_true(svgkit.color_to_hex(svgkit.parse_color(resolver.get(rect, "fill")), False) == "#d55e00",
                "referenced fragment kept stale paint")


def test_external_asset_role_propagation(temp: Path) -> None:
    input_dir = temp / "input"
    json_write(input_dir / "case.json", {"case_id": "EXTERNAL-ASSET"})
    json_write(input_dir / "style.json", {"palette": {"sample": "#D55E00"}, "export": {"preview_required": False}})
    json_write(input_dir / "assets_map.json", {"objects": [{"object_id": "tube", "asset": "assets/tube.svg",
                                                               "role": "sample", "figure": "series_a.svg", "required": True}]})
    write(input_dir / "assets" / "tube.svg", '''<svg xmlns="http://www.w3.org/2000/svg" width="20" height="40" viewBox="0 0 20 40"><g id="tube"><rect x="2" y="2" width="16" height="36" fill="#ff0000"/></g></svg>''')
    a = '''<svg xmlns="http://www.w3.org/2000/svg" width="100" height="70" viewBox="0 0 100 70"><g class="panel"><text class="panel-label" x="2" y="9">A</text><text x="5" y="65">tube</text><use href="assets/tube.svg#tube" x="20" y="20"/></g></svg>'''
    write(input_dir / "series_a.svg", a)
    write(input_dir / "series_b.svg", a.replace(">A</text>", ">B</text>").replace("<use href=\"assets/tube.svg#tube\" x=\"20\" y=\"20\"/>", ""))
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "success", f"external asset role failed: {log}\n{result}")
    doc = svgkit.parse_svg(temp / "out" / "tube.svg"); resolver = svgkit.StyleResolver(doc)
    rect = next(e for e in doc.root.iter() if svgkit.local_name(e.tag) == "rect")
    assert_true(svgkit.color_to_hex(svgkit.parse_color(resolver.get(rect, "fill")), False) == "#d55e00",
                "external mapped asset subtree kept stale paint")


def test_reference_typography_and_absolute_units(temp: Path) -> None:
    input_dir = temp / "input"
    json_write(input_dir / "case.json", {"case_id": "TYPE-REF", "reference_figure": "ref.svg",
                                         "figures": ["ref.svg", "other.svg"]})
    json_write(input_dir / "style.json", {"font_sizes": [8, 10], "export": {"preview_required": False}})
    write(input_dir / "ref.svg", '''<svg xmlns="http://www.w3.org/2000/svg" width="100" height="60" viewBox="0 0 100 60"><g class="panel"><text class="panel-label" x="2" y="9">A</text><text x="10" y="30" font-family="Times" font-size="9pt">Reference</text></g></svg>''')
    write(input_dir / "other.svg", '''<svg xmlns="http://www.w3.org/2000/svg" width="100" height="60" viewBox="0 0 100 60"><g class="panel"><text class="panel-label" x="2" y="9">B</text><text x="10" y="30" font-family="Arial" font-size="11px">Other</text></g></svg>''')
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "success", f"typography run failed: {log}\n{result}")
    spec = json.loads(read_text(temp / "out" / "style_spec.json"))
    assert_true(spec["typography"]["font_family"] == "Times", "declared reference family was ignored")
    text = read_text(temp / "out" / "ref.svg") + read_text(temp / "out" / "other.svg")
    assert_true("font-size=\"10px\"" in text and "9pt" not in text and "11px" not in text,
                "absolute font units were not mapped to explicit tokens")


def test_declared_figure_order_and_missing_coverage(temp: Path) -> None:
    input_dir = temp / "input"
    json_write(input_dir / "case.json", {"case_id": "FIG-COVERAGE", "figures": ["z.svg", "missing.svg", "a.svg"]})
    json_write(input_dir / "style.json", {"export": {"preview_required": False}})
    for name, label in (("a.svg", "A"), ("z.svg", "Z")):
        write(input_dir / name, f'''<svg xmlns="http://www.w3.org/2000/svg" width="60" height="40" viewBox="0 0 60 40"><g class="panel"><text class="panel-label" x="2" y="8">{label}</text><text x="5" y="30">{name}</text></g></svg>''')
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "partial", f"missing figure not partial: {log}\n{result}")
    assert_true(result.get("figures") == ["z.svg", "a.svg"], f"declared order lost: {result.get('figures')}")
    assert_true(result.get("coverage", {}).get("figures", {}).get("missing") == ["missing.svg"],
                "missing figure coverage absent")


def test_wrong_asset_stage_is_partial(temp: Path) -> None:
    input_dir = make_asset_case(temp)
    figure = input_dir / "series" / "series_a.svg"
    write(figure, read_text(figure).replace('id="sample-prep"', 'id="incubation"'))
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "partial", f"wrong stage overclaimed: {log}\n{result}")
    assert_true(any("stage" in str(item.get("reason", "")).lower() for item in result.get("manual_review", [])),
                "wrong stage lacks review evidence")


def test_object_construction_inconsistency_is_partial(temp: Path) -> None:
    input_dir = temp / "input"
    json_write(input_dir / "case.json", {"case_id": "OBJECT-SHAPE"})
    json_write(input_dir / "style.json", {"palette": {"sample": "#D55E00"}, "export": {"preview_required": False}})
    write(input_dir / "series_a.svg", '''<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60" viewBox="0 0 80 60"><g class="panel"><text class="panel-label" x="2" y="9">A</text><text x="5" y="55">sample</text><rect data-role="sample" x="20" y="20" width="20" height="20" fill="red"/></g></svg>''')
    write(input_dir / "series_b.svg", '''<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60" viewBox="0 0 80 60"><g class="panel"><text class="panel-label" x="2" y="9">B</text><text x="5" y="55">sample</text><circle data-role="sample" cx="30" cy="30" r="10" fill="red"/></g></svg>''')
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "partial", f"shape mismatch overclaimed: {log}\n{result}")
    assert_true(any("construction" in str(item.get("reason", "")) for item in result.get("manual_review", [])),
                "shape mismatch not recorded")


def test_preview_contract_cannot_be_disabled(temp: Path) -> None:
    input_dir = make_basic(temp, {
        "case_id": "PREVIEW-CONTRACT", "export": {"preview_required": True},
        "output_contract": {"type": "object", "properties": {"previews": {"type": "array", "minItems": 1}},
                            "required": ["previews"]},
    })
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "partial" and result.get("previews") == [],
                f"required previews were falsely disabled: {log}\n{result}")
    validation = json.loads(read_text(temp / "out" / "evidence" / "validation_report.json"))
    constraint = next(item for item in validation["checks"] if item["check"] == "contract_constraints")
    assert_true(not constraint["pass"] and any(i.get("constraint") == "minItems" for i in constraint["detail"]),
                "preview minItems was not enforced")


def _png(path: Path, rows: List[List[Tuple[int, int, int, int]]]) -> None:
    height, width = len(rows), len(rows[0])
    raw = b"".join(b"\x00" + b"".join(bytes(pixel) for pixel in row) for row in rows)
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def test_decoded_preview_visual_qa(temp: Path) -> None:
    solid = temp / "solid.png"; varied = temp / "varied.png"
    _png(solid, [[(255, 255, 255, 255)] * 2 for _ in range(2)])
    _png(varied, [[(255, 255, 255, 255), (0, 0, 0, 255)], [(255, 255, 255, 255), (255, 0, 0, 255)]])
    assert_true(series.png_visual_metrics(solid).get("visual_ok") is False, "uniform preview passed visual QA")
    metrics = series.png_visual_metrics(varied)
    assert_true(metrics.get("visual_ok") is True and metrics.get("content_bbox") is not None,
                f"nonblank preview failed visual QA: {metrics}")


def test_malformed_svg_rejected(temp: Path) -> None:
    input_dir = make_basic(temp)
    write(input_dir / "series" / "series_b.svg", "<svg><g></svg>")
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code != 0 and result.get("status") == "failed", "malformed SVG was not rejected")


def test_package_validator(temp: Path) -> None:
    validator = SCRIPTS / "validate_package.py"
    package = temp / "package"
    write(package / "SKILL.md", """---
name: synthetic-figure-series
description: A synthetic package used only by the validator self-test.
---
# Skill
""")
    write(package / "README.md", "readme\n")
    write(package / "SUBMISSION.md", "# 好任务\n# 好作品\n# 好效果\n")
    write(package / "GITHUB_URL.txt",
          "https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/scientific-figure-series-consistency\nSKILL.md\n")
    json_write(package / "schemas" / "x.json", {"type": "object"})
    write(package / "scripts" / "x.py", "print('ok')\n")
    command = [sys.executable, str(validator), "--root", str(package)]
    env = dict(os.environ); env["PYTHONDONTWRITEBYTECODE"] = "1"
    completed = subprocess.run(command, capture_output=True, text=True, env=env)
    report = json.loads(completed.stdout)
    assert_true(completed.returncode == 0 and report["all_pass"], f"valid package failed: {completed.stdout}")
    write(package / "figure.png", "not really a png")
    completed = subprocess.run(command, capture_output=True, text=True, env=env)
    report = json.loads(completed.stdout)
    assert_true(completed.returncode != 0 and not report["all_pass"], "binary file was not rejected")
    assert_true("text_only" in report["errors"], "binary rejection not reported as text_only")
    (package / "figure.png").unlink()
    write(package / "README.md", "api_" + "key: '" + "abcdefgh12345678" + "'\n")
    completed = subprocess.run(command, capture_output=True, text=True, env=env)
    report = json.loads(completed.stdout)
    assert_true(completed.returncode != 0 and "no_secrets" in report["errors"],
                "assigned secret was not detected")


TESTS = [
    test_two_figure_style_unification,
    test_inherited_and_style_attribute,
    test_stylesheet_rule_normalization,
    test_structure_frozen,
    test_panel_label_normalization,
    test_asset_map_validation,
    test_missing_required_asset_fails,
    test_doctype_rejected,
    test_external_reference_rejected,
    test_deterministic_repeated_output,
    test_case_id_and_contract,
    test_wrapped_case_and_contract,
    test_conflicting_wrapped_case_rejected,
    test_table_style_contract,
    test_zero_case_id_preserved,
    test_nested_object_contract,
    test_required_asset_must_be_used,
    test_javascript_url_rejected,
    test_declared_basename_figures,
    test_partial_status_alias_and_validate_preserved,
    test_validation_downgrade_refreshes_status_alias,
    test_raster_href_rewritten_to_copied_output,
    test_renderer_unavailable_partial,
    test_css_variables_nested_svg_and_unset,
    test_css_raster_reference_provenance,
    test_embedded_raster_provenance,
    test_use_role_propagates_to_internal_fragment,
    test_external_asset_role_propagation,
    test_reference_typography_and_absolute_units,
    test_declared_figure_order_and_missing_coverage,
    test_wrong_asset_stage_is_partial,
    test_object_construction_inconsistency_is_partial,
    test_preview_contract_cannot_be_disabled,
    test_decoded_preview_visual_qa,
    test_malformed_svg_rejected,
    test_package_validator,
]


def main() -> int:
    failures = 0
    root = Path(tempfile.mkdtemp(prefix="figure-series-tests-"))
    try:
        for test in TESTS:
            case_dir = root / test.__name__
            case_dir.mkdir()
            try:
                test(case_dir)
                print(f"PASS {test.__name__}")
            except Exception as exc:
                failures += 1
                print(f"FAIL {test.__name__}: {exc}")
                traceback.print_exc()
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print(f"\n{len(TESTS) - failures}/{len(TESTS)} tests passed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
