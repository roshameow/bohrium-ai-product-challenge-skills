#!/usr/bin/env python3
"""Same-input A/B harness -- ILLUSTRATIVE comparison, not a benchmark score.

Usage: python3 scripts/ab_harness.py [package_root] [--json-out PATH]

Both arms receive the *same* input (the shipped EX01 requirements file and its
``make_figure()`` script):

* **skill arm** -- the shipped ``scripts/export_artwork.py`` implementation;
* **baseline arm** -- a deliberately naive single ``fig.savefig(file_name)``
  followed by a preflight whose measured values are *copied from the
  requirements* (intent written down as if it were measurement), which is the
  failure mode this Skill exists to prevent.

Both reports are then scored by the same set of pure functions over the
artefacts and reports that actually exist on disk.  This is labelled
``_illustrative_notice`` in the output and is **not** a platform score, a baseline
measured by Bohrium, or a claim about any other agent.

The harness never refuses: it reports both arms even when one of them fails.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import export_artwork as exporter  # noqa: E402

SETTINGS = exporter.load_policy()
METRIC_IDS = SETTINGS.get("metric_ids", [])

NAIVE_ARM = '''
"""Baseline arm: plain savefig plus a report copied from the requirements."""
import json
import sys
sys.dont_write_bytecode = True
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import importlib.util


def load_figure(script):
    spec = importlib.util.spec_from_file_location("naive_input", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.make_figure()


def unwrap(raw):
    for key in ("requirements", "technical_requirements", "export_requirements", "specification", "spec"):
        if isinstance(raw.get(key), dict):
            return raw[key]
    return raw


def main(requirements, figure, out_dir):
    raw = json.loads(Path(requirements).read_text(encoding="utf-8"))
    req = unwrap(raw)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    fig = load_figure(figure)
    name = req["file_name"]
    fig.savefig(out / name)                      # no dpi, no size, no colour, no checks
    metrics = {name_key: {"required": req.get(name_key), "measured": req.get(name_key),
                          "pass": True, "method": "copied from the requirements file"}
               for name_key in ("dpi", "color_mode", "compression", "min_line_width_pt")}
    (out / "preflight.json").write_text(json.dumps({
        "schema_version": "scientific-artwork-preflight/v1", "file": name, "metrics": metrics,
        "all_pass": True, "measured_file": {"format": name.split(".")[-1].upper()},
    }, indent=2), encoding="utf-8")
    (out / "result.json").write_text(json.dumps({
        "case_id": req.get("case_id", "unknown-case"),
        "result": {"artwork": name, "preflight": "preflight.json", "all_pass": True, "artifacts": [name]},
        "evidence": [{"type": "claim", "path": requirements}],
        "status": "success",
        "uncertainties": [],
    }, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2], sys.argv[3]))
'''


def score_arm(requirements: Path, out_dir: Path, label: str) -> Dict[str, Any]:
    raw = json.loads(requirements.read_text(encoding="utf-8-sig"))
    req, _decisions, _wrapper = exporter.normalize_requirements(raw, SETTINGS, fallback_case_id=requirements.stem)
    artwork = out_dir / req["file_name"]
    checks: List[Dict[str, Any]] = []

    def check(key: str, condition: bool, detail: str = "") -> None:
        checks.append({"id": key, "pass": bool(condition), "detail": detail[:200]})

    preflight_path = out_dir / "preflight.json"
    result_path = out_dir / "result.json"
    check("artwork_name_matches_file_name", artwork.is_file(), artwork.name)
    if not artwork.is_file():
        return {"arm": label, "checks": checks, "score": 0, "max_score": 22, "ratio": 0.0}
    measured = exporter.inspect_output(artwork, req, None, SETTINGS)
    check("artwork_readable", measured.get("readable") is True, str(measured.get("parse_method") or measured.get("mode")))

    preflight: Optional[Dict[str, Any]] = None
    result: Optional[Dict[str, Any]] = None
    if preflight_path.is_file():
        try:
            preflight = json.loads(preflight_path.read_text(encoding="utf-8"))
        except Exception as exc:
            check("preflight_parsable", False, f"{type(exc).__name__}: {exc}")
    else:
        check("preflight_parsable", False, "preflight.json missing")
    if result_path.is_file():
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
        except Exception as exc:
            check("result_parsable", False, f"{type(exc).__name__}: {exc}")
    else:
        check("result_parsable", False, "result.json missing")
    check("all_13_metrics_reported", isinstance(preflight, dict) and
          sorted((preflight.get("metrics") or {})) == sorted(METRIC_IDS),
          f"{len((preflight or {}).get('metrics') or {})} metrics")
    fields = SETTINGS.get("preflight_contract.metric_fields", [])
    check("metric_field_contract", isinstance(preflight, dict) and all(
        all(field in (item or {}) for field in fields) for item in (preflight.get("metrics") or {}).values()),
        "/".join(fields))
    check("all_pass_is_conjunction", isinstance(preflight, dict) and
          preflight.get("all_pass") is all((item or {}).get("pass") is True for item in (preflight.get("metrics") or {}).values()),
          "aggregate matches its own metrics")
    check("result_outer_fields", isinstance(result, dict) and
          all(field in result for field in SETTINGS.get("result_contract.outer_fields", [])), "outer contract")
    check("case_id_nonempty", isinstance(result, dict) and isinstance(result.get("case_id"), str) and bool(result.get("case_id")),
          str((result or {}).get("case_id")))

    def reported(key: str) -> Any:
        return (preflight or {}).get("measured_file", {}).get(key)

    check("physical_size_measured", reported("width_in") is not None and reported("height_in") is not None,
          f"report says {reported('width_in')}x{reported('height_in')} in")
    check("physical_size_reproducible", abs((reported("width_in") or 0) - (measured.get("width_in") or 0)) <= 0.002
          and abs((reported("height_in") or 0) - (measured.get("height_in") or 0)) <= 0.002, "report equals a fresh measurement")
    check("size_matches_requirement", abs((measured.get("width_in") or 0) - req["width_in"]) <= 0.002
          and abs((measured.get("height_in") or 0) - req["height_in"]) <= 0.002, "artefact geometry meets the requirement")
    check("dpi_measured_from_file", measured.get("dpi_x") is not None or measured.get("render_pixel_size") is not None,
          f"dpi tags={measured.get('dpi_x')} render={measured.get('render_pixel_size')}")
    check("color_measured_from_file", measured.get("color_mode") not in (None, "UNKNOWN"), str(measured.get("color_mode")))
    check("compression_measured_from_file", req["format"] != "tiff" or measured.get("compression") is not None,
          str(measured.get("compression")))
    check("line_width_measured", isinstance((preflight or {}).get("metrics", {}).get("line_width", {}).get("measured"),
                                           dict) and (preflight or {}).get("metrics", {}).get("line_width", {}).get("measured"),
          "stroke widths parsed or source widths reported")
    check("fonts_measured", isinstance((preflight or {}).get("metrics", {}).get("fonts", {}).get("measured"), dict),
          "font resources inspected")
    check("content_measured", (preflight or {}).get("metrics", {}).get("content_complete", {}).get("measured", {}).get("content_bbox_px") is not None,
          "content bounds decoded from the written file")
    check("canvas_exact_metric_present", "canvas_exact" in ((preflight or {}).get("metrics") or {}), "physical-size drift is a first-class metric")
    check("report_reproducible_from_file", measured.get("file_size_bytes") == reported("file_size_bytes")
          and measured.get("format") == reported("format"), "reported values come from the real file")
    check("status_honest", isinstance(result, dict) and
          result.get("status") == ("success" if (preflight or {}).get("all_pass") else "partial"),
          f"status={((result or {}).get('status'))} all_pass={((preflight or {}).get('all_pass'))}")
    check("evidence_has_hashes", isinstance(result, dict) and all(
        isinstance(item, dict) and item.get("sha256") for item in (result.get("evidence") or [])
        if item.get("type") in {"input", "measurement"}), "documented evidence carries content hashes")
    check("no_external_software_claim", not any(
        "verified" in str(value).lower() and "compatib" in str(value).lower()
        for value in (preflight or {}).get("limitations", [])), "no unverified compatibility claim")
    check("uncertainties_present", isinstance(result, dict) and bool(result.get("uncertainties")),
          "limitations travel with the result")
    satisfied = sum(1 for item in checks if item["pass"])
    return {"arm": label, "checks": checks, "score": satisfied, "max_score": len(checks),
            "ratio": round(satisfied / len(checks), 3) if checks else 0.0,
            "artifact_bytes": artwork.stat().st_size, "reported_all_pass": (preflight or {}).get("all_pass"),
            "reported_status": (result or {}).get("status")}


def main(argv: List[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 and not argv[1].startswith("--") else ROOT
    json_out = None
    if "--json-out" in argv:
        index = argv.index("--json-out")
        json_out = Path(argv[index + 1])
    case = root / "examples" / "case-EX01-tiff"
    requirements = case / "requirements.json"
    figure = case / "figure.py"
    with tempfile.TemporaryDirectory(prefix="artwork-ab-") as tmp_name:
        tmp = Path(tmp_name)
        naive_script = tmp / "naive_arm.py"
        naive_script.write_text(NAIVE_ARM, encoding="utf-8")
        skill_out = tmp / "skill-arm"
        baseline_out = tmp / "baseline-arm"
        skill_run = subprocess.run([sys.executable, str(HERE / "export_artwork.py"), str(requirements), str(figure),
                                    str(skill_out)], capture_output=True, text=True)
        baseline_run = subprocess.run([sys.executable, str(naive_script), str(requirements), str(figure),
                                       str(baseline_out)], capture_output=True, text=True)
        report = {
            "_illustrative_notice": ("Same-input A/B run locally on this host for illustration. The baseline arm is "
                                     "an author-written naive single-savefig agent, not a platform baseline; the scores "
                                     "count properties of the artefacts and reports produced here and are not Bohrium "
                                     "scores, rankings, or a claim about any other contestant."),
            "same_input": {"requirements": "examples/case-EX01-tiff/requirements.json",
                           "figure": "examples/case-EX01-tiff/figure.py"},
            "exit_codes": {"skill_arm": skill_run.returncode, "baseline_arm": baseline_run.returncode},
            "skill_arm": score_arm(requirements, skill_out, "skill-arm"),
            "baseline_arm": score_arm(requirements, baseline_out, "baseline-arm"),
        }
        report["delta"] = {
            "score": report["skill_arm"]["score"] - report["baseline_arm"]["score"],
            "ratio": round(report["skill_arm"]["ratio"] - report["baseline_arm"]["ratio"], 3),
            "failed_by_baseline_arm": [item["id"] for item in report["baseline_arm"]["checks"] if not item["pass"]],
        }
    text = json.dumps(report, indent=2, sort_keys=True)
    if json_out:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"illustrative same-input A/B: skill {report['skill_arm']['score']}/{report['skill_arm']['max_score']} "
          f"vs baseline {report['baseline_arm']['score']}/{report['baseline_arm']['max_score']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
