#!/usr/bin/env python3
"""precheck.py — fast install diagnostic for the skill package (advisory, exit 0).

Verifies the package layout, the YAML frontmatter, that reading-policy.json parses
and carries the required keys, that every shipped script compiles, and that the
core functions can be imported.  Prints `PRECHECK PASS n/n` or the failing checks.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
REQUIRED_FILES = [
    "SKILL.md", "README.md", "SUBMISSION.md", "GITHUB_URL.txt",
    "resources/reading-policy.json", "resources/figure-protocol.md",
    "scripts/figure_scan.py", "scripts/assemble_result.py", "scripts/result_check.py",
    "scripts/precheck.py", "scripts/self_test.py",
    "tests/validate_package.py", "tests/run_tests.py",
]
SCRIPTS = ["scripts/figure_scan.py", "scripts/assemble_result.py", "scripts/result_check.py",
           "scripts/precheck.py", "scripts/self_test.py", "tests/validate_package.py",
           "tests/run_tests.py"]
POLICY_KEYS = ["statuses", "claim_kinds", "claim_required_fields", "object_types",
               "raster_reading", "limits", "result_schema"]


def run() -> int:
    passed = 0
    failed = []

    def chk(name, cond, detail=""):
        nonlocal passed
        if cond:
            passed += 1
        else:
            failed.append(f"{name}: {detail}")

    for rel in REQUIRED_FILES:
        p = ROOT / rel
        chk(f"exists:{rel}", p.is_file() and p.stat().st_size > 0, "missing or empty")

    # frontmatter
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8") if (ROOT / "SKILL.md").is_file() else ""
    m = re.match(r"^---\n(.*?)\n---\n", skill, flags=re.S)
    chk("skill.frontmatter", bool(m), "SKILL.md must start with YAML frontmatter")
    if m:
        fm = m.group(1)
        chk("skill.name", bool(re.search(r"^name:\s*\S+", fm, flags=re.M)), "name missing")
        chk("skill.description", bool(re.search(r"^description:\s*\S+", fm, flags=re.M)), "description missing")
    chk("skill.sections", all(k in skill for k in ["调用方式", "输入", "输出", "异常", "限制"]),
        "SKILL.md should document 调用方式/输入/输出/异常处理/限制")

    # policy
    try:
        pol = json.loads((ROOT / "resources/reading-policy.json").read_text(encoding="utf-8"))
        for k in POLICY_KEYS:
            chk(f"policy.{k}", k in pol, "missing key")
        chk("policy.statuses", pol.get("statuses", {}).get("allowed") ==
            ["answered", "partial", "insufficient_evidence", "input_error"])
        chk("policy.claim_fields", all(k in pol.get("claim_required_fields", []) for k in
                                       ["kind", "evidence", "source_id", "location", "paragraph_id", "quote", "condition"]))
    except Exception as exc:
        chk("policy.parse", False, str(exc))

    # scripts compile
    for rel in SCRIPTS:
        p = ROOT / rel
        if not p.is_file():
            continue
        try:
            compile(p.read_text(encoding="utf-8"), str(p), "exec")
            passed += 1
        except Exception as exc:
            failed.append(f"compile:{rel}: {exc}")

    # core imports
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import figure_scan  # noqa: F401
        import assemble_result  # noqa: F401
        import result_check  # noqa: F401
        passed += 1
    except Exception as exc:
        failed.append(f"import: {exc}")

    # example assets are labelled synthetic
    ex_readme = ROOT / "examples" / "README.md"
    chk("examples.label", ex_readme.is_file() and "synthetic" in ex_readme.read_text(encoding="utf-8").lower(),
        "examples/README.md must label the fixtures as synthetic/illustrative")

    total = passed + len(failed)
    if failed:
        print(f"PRECHECK FAIL {passed}/{total}")
        for f in failed:
            print("  FAIL " + f)
        return 1
    print(f"PRECHECK PASS {passed}/{total}")
    return 0


def main() -> int:
    try:
        return run()
    except Exception as exc:
        print(f"PRECHECK FAIL crashed: {exc}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
