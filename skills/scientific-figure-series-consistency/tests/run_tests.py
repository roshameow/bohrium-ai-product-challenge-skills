#!/usr/bin/env python3
"""Synthetic, self-contained tests for the figure-series Skill.

Every fixture is generated in a temporary directory.  No official input asset,
network service or external repository is used.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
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
  <use xlink:href="../assets/sample_tube.svg#tube" x="20" y="20"/>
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
    write(figure, read_text(figure).replace('  <use xlink:href="../assets/sample_tube.svg#tube" x="20" y="20"/>\n', ""))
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
    write(input_dir / "series" / "style.json", json.dumps({"font_family": "DejaVu Sans"}))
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
    input_dir = make_basic(temp)
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", renderer="none")
    assert_true(code == 0, f"partial run should complete: {log}")
    assert_true(result.get("status") == "partial", f"status should be partial: {result.get('status')}")
    assert_true(result.get("previews") == [], "renderer-unavailable run claimed previews")
    assert_true(not list((temp / "out").glob("*.png")), "renderer-unavailable run produced a PNG")
    assert_true(any("renderer" in item.lower() for item in result.get("limitations", [])),
                "limitation did not mention the missing renderer")


def test_malformed_svg_rejected(temp: Path) -> None:
    input_dir = make_basic(temp)
    write(input_dir / "series" / "series_b.svg", "<svg><g></svg>")
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code != 0 and result.get("status") == "failed", "malformed SVG was not rejected")


def test_reference_led_typography_and_style(temp: Path) -> None:
    input_dir = temp / "input"
    json_write(input_dir / "case.json", {
        "case_id": "REF-PRIORITY",
        "reference_figure": "series_ref",
    })
    write(input_dir / "task.md", "Match the declared reference figure style across the series.\n")
    write(input_dir / "series" / "series_ref.svg", """<svg xmlns="http://www.w3.org/2000/svg" width="180" height="100" viewBox="0 0 180 100">
 <g class="panel">
  <text class="panel-label" x="6" y="14" font-family="Helvetica Neue" font-size="11">A</text>
  <text x="20" y="24" font-family="Helvetica Neue" font-size="12" letter-spacing="0.5">Title</text>
  <text x="20" y="88" font-family="Helvetica Neue" font-size="9" letter-spacing="0.5">Body</text>
  <rect data-role="sample" x="20" y="35" width="40" height="25" fill="#009e73" stroke="#111111" stroke-width="1.2"/>
  <path data-role="sample" d="M 70 48 L 150 48" fill="none" stroke="#009e73" stroke-width="2.4" stroke-dasharray="2 2"/>
 </g>
</svg>""")
    for name, label in (("series_b.svg", "B"), ("series_c.svg", "C")):
        write(input_dir / "series" / name, f"""<svg xmlns="http://www.w3.org/2000/svg" width="180" height="100" viewBox="0 0 180 100">
 <g class="panel">
  <text class="panel-label" x="6" y="14" font-family="Times New Roman" font-size="10">{label}</text>
  <text x="20" y="24" font-family="Times New Roman" font-size="15" letter-spacing="0">Title</text>
  <text x="20" y="88" font-family="Times New Roman" font-size="10" letter-spacing="0">Body</text>
  <rect data-role="sample" x="20" y="35" width="40" height="25" fill="#cc0000" stroke="#222222" stroke-width="1.4"/>
  <path data-role="sample" d="M 70 48 L 150 48" fill="none" stroke="#cc0000" stroke-width="2.8" stroke-dasharray="6 2"/>
 </g>
</svg>""")
    code, result, log = run_cli(input_dir, temp / "out", temp / "work", "--no-preview")
    assert_true(code == 0 and result.get("status") == "success", f"reference run failed: {log}\n{result}")
    spec = json.loads(read_text(temp / "out" / "style_spec.json"))
    assert_true(spec["reference"]["figure"] == "series/series_ref.svg", f"stem reference missed: {spec['reference']}")
    assert_true(spec["typography"]["font_family"] == "Helvetica Neue",
                f"majority font beat reference font: {spec['typography']['font_family']}")
    assert_true(spec["typography"]["letter_spacing"] == "0.5",
                f"majority letter_spacing beat reference: {spec['typography']['letter_spacing']}")
    assert_true(spec["typography"]["size_tokens"] == [9.0, 11.0, 12.0],
                f"reference size hierarchy lost: {spec['typography']['size_tokens']}")
    assert_true(spec["typography"]["size_map"].get("15") == "12",
                f"non-reference title size did not map to reference title token: {spec['typography']['size_map']}")
    assert_true(spec["panel_labels"]["font_size"] == 11.0,
                f"reference panel label size not preferred: {spec['panel_labels']['font_size']}")
    assert_true(spec["strokes"]["width_tokens"] == ["1.2", "2.4"],
                f"reference stroke width tokens not preserved: {spec['strokes']['width_tokens']}")
    assert_true(spec["roles"]["sample"]["fill"] == "#009e73",
                f"reference role fill not preferred: {spec['roles']['sample']}")
    assert_true(spec["strokes"]["role_dash"].get("sample") == "2 2",
                f"reference role dash was overwritten by ladder: {spec['strokes']['role_dash']}")
    out_b = read_text(temp / "out" / "series_b.svg")
    assert_true('font-family="Helvetica Neue"' in out_b and 'fill="#009e73"' in out_b
                and 'stroke-dasharray="2 2"' in out_b,
                "reference typography/fill/dash not applied to series_b.svg")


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
    test_malformed_svg_rejected,
    test_reference_led_typography_and_style,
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
