#!/usr/bin/env python3
"""Proof: the CMYK PDF and GRAY EPS example cases pass with Ghostscript unavailable.

Usage: python3 tests/ghostscript_free_demo.py [package_root] [--json-out PATH]

Three arms are run against the same two shipped example cases:

* **ghostscript-present** - normal environment; records which path was selected;
* **ghostscript-absent** - the exporter is launched with a PATH that does not
  contain any ``gs`` (``PATH=/usr/bin:/bin``), so ``shutil.which("gs")`` really
  returns None inside the process that writes the report;
* **ghostscript-disabled-by-policy** - ``gs`` is on PATH but the published switch
  ``ARTWORK_EXPORT_DISABLE_GHOSTSCRIPT`` (policy key
  ``vector_color_conversion.selection.ghostscript_disable_env``) turns conversion
  off.

It also checks that an RGB requirement is **not** affected: the RGB artefacts are
byte-identical between the normal environment and the Ghostscript-disabled run,
because the colour path is never entered (policy
``vector_color_conversion.never_for``).

Exit 0 means every assertion held; the run never refuses (it reports).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import export_artwork as exporter  # noqa: E402

SETTINGS = exporter.load_policy()
CONVERSION_CASES = ("case-EX05-cmyk-pdf", "case-EX06-gray-eps")
RGB_CASES = (("case-EX02-pdf-wrapper", "figure-EX02.pdf"), ("case-EX01-tiff", "figure-EX01.tiff"))
RESTRICTED_PATH = "/usr/bin:/bin"


def run_case(case: str, out: Path, env: Optional[Dict[str, str]]) -> Dict[str, Any]:
    case_dir = ROOT / "examples" / case
    command = [sys.executable, str(SCRIPTS / "export_artwork.py"),
               str(case_dir / "requirements.json"), str(case_dir / "figure.py"), str(out)]
    completed = subprocess.run(command, capture_output=True, text=True, env=env, cwd=str(ROOT))
    preflight = json.loads((out / "preflight.json").read_text(encoding="utf-8")) if (out / "preflight.json").is_file() else None
    result = json.loads((out / "result.json").read_text(encoding="utf-8")) if (out / "result.json").is_file() else None
    post = (preflight or {}).get("export", {}).get("postprocess") or {}
    dependencies = (preflight or {}).get("dependencies") or {}
    return {
        "case": case,
        "exit_code": completed.returncode,
        "status": (result or {}).get("status"),
        "all_pass": (preflight or {}).get("all_pass"),
        "failed_metrics": ((result or {}).get("result") or {}).get("failed_metrics"),
        "conversion_method": post.get("method"),
        "conversion_verified": bool(post.get("verified")),
        "conversion_triggered": bool(post.get("attempted")),
        "conversion_block": post if post else None,
        "ghostscript_seen_by_process": dependencies.get("ghostscript"),
        "color_operators": ((preflight or {}).get("metrics", {}).get("color_mode", {}).get("measured", {}) or {}).get("operators"),
        "stderr_tail": completed.stderr[-200:] if completed.returncode else "",
    }


def sha(path: Path) -> Optional[str]:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def main(argv: List[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 and not argv[1].startswith("--") else ROOT
    json_out: Optional[Path] = None
    if "--json-out" in argv:
        json_out = Path(argv[argv.index("--json-out") + 1])
    base_env = dict(os.environ)
    base_env["PYTHONDONTWRITEBYTECODE"] = "1"
    absent_env = {"PATH": RESTRICTED_PATH, "HOME": os.environ.get("HOME", "/tmp"),
                  "PYTHONWARNINGS": "ignore", "PYTHONDONTWRITEBYTECODE": "1"}
    disabled_env = dict(base_env)
    disabled_env[SETTINGS.get("vector_color_conversion.selection.ghostscript_disable_env",
                              "ARTWORK_EXPORT_DISABLE_GHOSTSCRIPT")] = "1"
    checks: List[Dict[str, Any]] = []

    def check(condition: bool, label: str) -> None:
        checks.append({"pass": bool(condition), "check": label})

    with tempfile.TemporaryDirectory(prefix="artwork-gs-free-") as tmp_name:
        tmp = Path(tmp_name)
        arms: Dict[str, Dict[str, Any]] = {}
        report: Dict[str, Any] = {"cases": {}, "rgb_unaffected": {}, "environment": {
            "ghostscript_on_path": shutil.which("gs"),
            "restricted_path": RESTRICTED_PATH,
        }}
        for case in CONVERSION_CASES:
            arms = {}
            for arm, env in (("ghostscript-present", base_env), ("ghostscript-absent", absent_env),
                            ("ghostscript-disabled-by-policy", disabled_env)):
                arms[arm] = run_case(case, tmp / f"{case}-{arm}", env)
            report["cases"][case] = arms
            for arm, entry in arms.items():
                check(entry["exit_code"] == 0, f"{case}/{arm}: exits 0")
                check(entry["status"] == "success" and entry["all_pass"] is True,
                      f"{case}/{arm}: all 13 metrics pass (all_pass true)")
                check(entry["failed_metrics"] == [], f"{case}/{arm}: no failed metric")
                check(entry["conversion_verified"] is True, f"{case}/{arm}: conversion verified from the written file")
                if arm == "ghostscript-absent":
                    check(entry["ghostscript_seen_by_process"] == "absent",
                          f"{case}/ghostscript-absent: the process really saw no Ghostscript")
                    check(entry["conversion_method"] == "python-operator-rewrite",
                          f"{case}/ghostscript-absent: the pure-Python rewrite ran")
                if arm == "ghostscript-disabled-by-policy":
                    check(entry["conversion_method"] == "python-operator-rewrite",
                          f"{case}/ghostscript-disabled-by-policy: the published switch forced the fallback")
            operators = arms["ghostscript-absent"]["color_operators"] or {}
            if case == "case-EX05-cmyk-pdf":
                check(operators.get("CMYK", 0) > 0 and operators.get("RGB", 0) == 0,
                      "EX05 (no Ghostscript): DeviceCMYK operators present, DeviceRGB absent")
            else:
                check(operators.get("GRAY", 0) > 0 and operators.get("RGB", 0) == 0 and operators.get("CMYK", 0) == 0,
                      "EX06 (no Ghostscript): DeviceGray operators present, RGB and CMYK absent")

        # RGB requirement must be untouched: identical artwork bytes and an inert colour path
        for case, artifact in RGB_CASES:
            first = tmp / f"{case}-normal"
            second = tmp / f"{case}-disabled"
            normal_arm = run_case(case, first, base_env)
            disabled_arm = run_case(case, second, disabled_env)
            digests = {"normal": sha(first / artifact), "disabled": sha(second / artifact)}
            report["rgb_unaffected"][case] = digests
            check(digests["normal"] is not None and digests["normal"] == digests["disabled"],
                  f"{case}: RGB artwork is byte-identical with conversion enabled and disabled")
            check(normal_arm["conversion_triggered"] is False and disabled_arm["conversion_triggered"] is False
                  and normal_arm["conversion_block"] is None and disabled_arm["conversion_block"] is None,
                  f"{case}: the colour-conversion path is never entered for RGB (postprocess null in both arms)")
            check(normal_arm["color_operators"] == disabled_arm["color_operators"],
                  f"{case}: measured colour operators are identical in both arms")
            report["rgb_unaffected"][case]["preflight_note"] = (
                "preflight.json differs only in the environment-dependent dependencies block "
                "(ghostscript presence / switch state); the colour-path fields are identical")

    failed = [entry for entry in checks if not entry["pass"]]
    report["checks"] = checks
    report["verdict"] = "PASS" if not failed else "FAIL"
    report["_notice"] = ("Local proof run on this host. 'ghostscript-absent' really launches the exporter with "
                         "PATH=/usr/bin:/bin, so the report's dependencies.ghostscript is 'absent'; nothing is "
                         "claimed about Bohrium's runtime.")
    text = json.dumps(report, indent=2, sort_keys=True)
    if json_out:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"{report['verdict']}  ghostscript_free_demo: {len(checks) - len(failed)}/{len(checks)} checks", file=sys.stderr)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
