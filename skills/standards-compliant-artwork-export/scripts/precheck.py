#!/usr/bin/env python3
"""Fast public pre-check for this Skill package (< 1 second, no matplotlib import).

Usage: python3 scripts/precheck.py [package_root]

It is an install diagnostic only: FAIL here never becomes a refusal gate in the
export path.  The Skill tells the agent to keep following its procedure and to
report the failure.  Checks performed:

* package layout and required files;
* ``SKILL.md`` YAML frontmatter with a valid ``name`` and a trigger-word-rich ``description``;
* ``SUBMISSION.md`` with the three required headings in order;
* ``GITHUB_URL.txt`` first line;
* policy constants: the exporter's embedded mirror must equal
  ``resources/export-policy.json`` on every mirrored path (single constant source);
* the 13-metric contract and its five per-metric fields;
* the four shipped example cases with hand-written expectations;
* text-only legality, resource limits, no symlinks, no caches, no forbidden suffixes;
* Python syntax of every shipped script;
* absence of a fail-closed/refusal marker in the runtime path.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

BUDGET_MS = 1000
ALLOWED_SUFFIXES = {".md", ".txt", ".json", ".py", ".yaml", ".yml", ".toml", ".csv", ".tex", ".sh",
                    ".js", ".html", ".css", ".svg", ""}
FORBIDDEN_SUFFIXES = {".jsonl", ".ndjson", ".sha256", ".png", ".pdf", ".tiff", ".tif", ".eps",
                      ".jpg", ".jpeg", ".docx", ".pptx", ".xlsx", ".zip", ".pyc"}
CREDENTIAL_PATTERNS = [re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"][^'\"]{8,}"),
                       re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
                       re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")]
REFUSAL_MARKERS = ("fail-closed", "refusal gate", "hard stop", "do not continue", "abort the task")


def check_frontmatter(text: str) -> Tuple[bool, str]:
    if not text.startswith("---\n"):
        return False, "SKILL.md must start with YAML frontmatter"
    end = text.find("\n---", 4)
    if end < 0:
        return False, "SKILL.md frontmatter is not terminated"
    block = text[4:end]
    name = re.search(r"(?m)^name:\s*([A-Za-z0-9_.-]+)\s*$", block)
    description = re.search(r"(?ms)^description:\s*(.+?)(?=\n[a-zA-Z_]+:\s|\Z)", block)
    if not name:
        return False, "SKILL.md frontmatter needs a valid name"
    if not description or len(description.group(1).strip()) < 60:
        return False, "SKILL.md frontmatter needs a descriptive description"
    words = description.group(1).lower()
    needed = [("export", "export"), ("tiff", "tiff"), ("pdf", "pdf"), ("preflight", "preflight")]
    missing = [label for label, needle in needed if needle not in words]
    if missing:
        return False, f"SKILL.md description is missing trigger words: {missing}"
    return True, name.group(1)


def main(argv: List[str]) -> int:
    package = Path(argv[1]).resolve() if len(argv) > 1 else ROOT
    started = time.time()
    checks: List[Tuple[bool, str]] = []

    def ok(condition: bool, label: str) -> bool:
        checks.append((bool(condition), label))
        return bool(condition)

    policy_path = package / "resources" / "export-policy.json"
    exporter_path = package / "scripts" / "export_artwork.py"
    ok(policy_path.is_file(), "resources/export-policy.json present")
    ok(exporter_path.is_file(), "scripts/export_artwork.py present")
    if not (policy_path.is_file() and exporter_path.is_file()):
        for flag, label in checks:
            print(("  ok   " if flag else "  FAIL ") + label)
        print(f"FAIL  ({(time.time() - started) * 1000:.0f} ms)")
        return 1

    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    source = exporter_path.read_text(encoding="utf-8")
    mirror_match = re.search(r"POLICY_MIRROR: Dict\[str, Any\] = \{(.*?)\n\}\n", source, re.S)
    ok(mirror_match is not None, "exporter exposes POLICY_MIRROR")
    if mirror_match:
        sys.path.insert(0, str(exporter_path.parent))
        import export_artwork as exporter  # noqa: E402

        def resolve(node: Any, dotted: str) -> Any:
            for part in dotted.split("."):
                node = node[part]
            return node

        drift: List[str] = []
        for dotted, value in exporter.POLICY_MIRROR.items():
            try:
                actual = resolve(policy, dotted)
            except (KeyError, TypeError):
                drift.append(f"{dotted} missing from policy")
                continue
            if actual != value:
                drift.append(f"{dotted}: mirror={value!r} policy={actual!r}")
        ok(not drift, "embedded POLICY_MIRROR equals resources/export-policy.json" +
           ("" if not drift else " -> " + "; ".join(drift[:4])))
        for group in exporter.MIRRORED_ALIAS_KEYS:
            present_alias = group in (policy.get("aliases") or {})
            ok(present_alias, f"policy aliases.{group} published")
        ok(set(exporter.MIRRORED_METRIC_FIELDS) <=
           set(list((policy.get("metrics") or [{}])[0].keys())),
           "policy metric objects publish id/title/required_from/measured_from/method/basis")

    metrics = policy.get("metrics") or []
    ok(len(metrics) == len(policy.get("metric_ids", [])) == 13, "policy publishes 13 metrics")
    fields = policy.get("preflight_contract", {}).get("metric_fields", [])
    ok(fields == ["required", "measured", "pass", "method", "basis"], "preflight metric field contract")
    ok(policy.get("runtime_contract", {}).get("exit_code_on_input_failure") == 0,
       "runtime contract exits 0 on input failures")
    ok(policy.get("formats", {}).get("eps_preserves_live_alpha") is False, "EPS alpha rule published")
    ok(all(entry.get("basis") for entry in metrics), "every metric carries an attributed basis")

    for rel in ("SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md", "GITHUB_URL.txt",
                "scripts/validate_outputs.py", "scripts/self_test.py", "scripts/resource_guard.py",
                "scripts/ab_harness.py", "resources/export-protocol.md", "resources/metric-catalog.md",
                "tests/run_tests.py", "tests/case_shape_matrix.py", "tests/gap_matrix.py",
                "tests/validate_package.py", "examples/README.md"):
        ok((package / rel).is_file(), f"present: {rel}")

    skill = (package / "SKILL.md")
    if skill.is_file():
        valid, detail = check_frontmatter(skill.read_text(encoding="utf-8"))
        ok(valid, f"SKILL.md frontmatter (name={detail})")
    submission = package / "SUBMISSION.md"
    if submission.is_file():
        text = submission.read_text(encoding="utf-8")
        positions = [text.find("好任务"), text.find("好作品"), text.find("好效果")]
        ok(all(p >= 0 for p in positions) and positions == sorted(positions),
           "SUBMISSION.md headings 好任务/好作品/好效果 in order")
    github = package / "GITHUB_URL.txt"
    if github.is_file():
        first = github.read_text(encoding="utf-8").splitlines()[0].strip()
        ok(first == "https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/standards-compliant-artwork-export",
           "GITHUB_URL.txt first line is the published directory link")

    cases = sorted(p for p in (package / "examples").glob("case-*") if p.is_dir())
    ok(len(cases) == 6, f"exactly six example cases (found {len(cases)})")
    for case in cases:
        ok((case / "requirements.json").is_file() and (case / "figure.py").is_file()
           and (case / "expected" / "expectations.json").is_file(), f"example complete: {case.name}")
        expectations = json.loads((case / "expected" / "expectations.json").read_text(encoding="utf-8"))
        ok(expectations.get("illustrative_notice") and expectations.get("derived_by_hand_before_running"),
           f"example expectation is hand-written and labelled: {case.name}")
    figure_sources = [p.read_text(encoding="utf-8") for p in (package / "examples").glob("case-*/figure.py")]
    ok(all("def make_figure()" in text for text in figure_sources),
       "every example figure exposes make_figure()")

    files = [p for p in package.rglob("*") if p.is_file()]
    symlinks = [p for p in package.rglob("*") if p.is_symlink()]
    ok(not symlinks, "no symlinks")
    ok(len(files) <= 50, f"file count {len(files)} <= 50")
    skill_files = [p for p in package.rglob("*") if p.is_file()]
    total = sum(p.stat().st_size for p in skill_files)
    ok(total <= 2_000_000, f"total bytes {total} <= 2,000,000")
    biggest = max(skill_files, key=lambda p: p.stat().st_size)
    ok(biggest.stat().st_size <= 500_000, f"largest file {biggest.relative_to(package)} {biggest.stat().st_size} <= 500,000")
    bad_suffix = [p for p in files if p.suffix.lower() in FORBIDDEN_SUFFIXES]
    ok(not bad_suffix, "no binary or unsupported resource types" + (f" -> {[p.name for p in bad_suffix]}" if bad_suffix else ""))
    unknown_suffix = [p for p in files if p.suffix.lower() not in ALLOWED_SUFFIXES]
    ok(not unknown_suffix, "every file type is in the accepted text list")
    caches = [p for p in files if "__pycache__" in p.parts or p.suffix == ".pyc"]
    ok(not caches, "no __pycache__ / .pyc in the package")
    leaks = []
    for path in files:
        if path.name == "MANIFEST.txt":
            continue  # machine-generated SHA-256 / byte-size table, not author-facing content
        text = path.read_text(encoding="utf-8") if path.suffix.lower() in ALLOWED_SUFFIXES - {""} else ""
        for pattern in CREDENTIAL_PATTERNS:
            if pattern.search(text):
                leaks.append(f"{path.relative_to(package)}: {pattern.pattern[:20]}")
                break
    ok(not leaks, "no credential-shaped strings" + (f" -> {leaks[:3]}" if leaks else ""))

    compile_failures = []
    import py_compile
    for path in files:
        if path.suffix == ".py":
            try:
                py_compile.compile(str(path), cfile=str(path) + ".pyc-check", doraise=True)
            except py_compile.PyCompileError as exc:
                compile_failures.append(f"{path.name}: {exc.msg}")
            finally:
                stale = Path(str(path) + ".pyc-check")
                if stale.exists():
                    stale.unlink()
    ok(not compile_failures, "every shipped Python file compiles")

    ok(not any(marker in source.lower() for marker in REFUSAL_MARKERS), "runtime path has no fail-closed marker")
    ok('return 1 if strict_exit else 0' in source, "input failures return 0 unless a CI opts into --exit-code-on-failure")
    ok('"bbox_inches": None' in source and "tight" not in re.findall(r"bbox_inches\s*=\s*['\"]tight['\"]", source),
       "exporter pins bbox_inches=None and never requests a tight bounding box")

    elapsed = (time.time() - started) * 1000
    for flag, label in checks:
        print(("  ok   " if flag else "  FAIL ") + label)
    passed = sum(1 for flag, _ in checks if flag)
    verdict = "PASS" if passed == len(checks) else "FAIL"
    print(f"{verdict}  ({elapsed:.0f} ms / {BUDGET_MS} ms budget, {passed}/{len(checks)} checks)")
    print("note: FAIL is an install diagnostic, never a refusal; keep running the exporter and the validator per SKILL.md")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
