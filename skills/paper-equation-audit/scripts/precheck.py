#!/usr/bin/env python3
"""precheck.py - fast public pre-check (< 1 s budget, advisory exit 0).

Verifies package hygiene, SKILL.md frontmatter, the single constant source
(resources/equation-policy.json) against the published mirror table, banned
switch words, manifest freshness and a tiny in-memory parser smoke test.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True

SKILL_ROOT = Path(__file__).resolve().parent.parent

# Mirror of the constants published in SKILL.md (checked against the single
# source resources/equation-policy.json; drift is reported as a failure).
PUBLISHED = {
    "skill_name": "paper-equation-audit",
    "skill_version": "1.0.0",
    "limits.max_ast_nodes_per_equation": 2000,
    "limits.max_equations_per_case": 200,
    "limits.max_symbols_per_case": 500,
    "limits.max_derivation_steps": 100,
    "limits.max_findings": 200,
    "limits.max_uncertainty": 200,
    "limits.max_input_files_scanned": 200,
    "limits.max_input_file_bytes": 5000000,
    "limits.max_text_scan_chars": 400000,
    "tolerances.numeric_abs_tol": 1e-9,
    "tolerances.numeric_rel_tol": 1e-7,
    "tolerances.algebraic_min_pass_ratio": 1.0,
    "tolerances.algebraic_min_defined_points": 2,
    "tolerances.numeric_substitution_rel_tol": 1e-6,
    "tolerances.explicit_metric_rel_tol": 1e-9,
    "tolerances.unit_rounding_decimals": 9,
    "sample_grid.seed": 20261223,
    "precheck.budget_ms": 1000,
    "precheck.max_package_files": 50,
    "precheck.max_package_bytes": 2000000,
    "precheck.max_file_bytes": 500000,
    "resource_guard.example_multiplier": 3.0,
    "resource_guard.min_measured_multiplier": 2.5,
    "resource_guard.max_measured_multiplier": 4.5,
    "resource_guard.budget_seconds": 60.0,
    "resource_guard.budget_peak_mib": 512.0,
    "statuses": ["answered", "partial", "insufficient_evidence", "unable_to_judge"],
    "verdicts": ["pass", "fail", "skipped"],
    "symbol_bases": ["original_definition", "context_inference", "common_sense_supplement", "unresolved"],
    "derivation_bases": ["original_text", "verified_transform", "assumption", "unresolved"],
}

REQUIRED_FILES = [
    "SKILL.md", "SUBMISSION.md", "README.md", "METHOD.md", "OUTPUT_CONTRACT.md",
    "VALIDATION.md", "GITHUB_URL.txt", "MANIFEST.txt",
    "resources/equation-policy.json", "resources/protocol.md",
    "resources/failure-policy.md", "resources/symbol-basis-rules.md",
    "scripts/eqcore.py", "scripts/eq_parse.py", "scripts/eq_symbols.py",
    "scripts/eq_dimension.py", "scripts/eq_algebra.py", "scripts/eq_explain.py",
    "scripts/eq_pipeline.py", "scripts/result_check.py", "scripts/precheck.py",
    "scripts/self_test.py", "scripts/resource_guard.py", "scripts/ab_harness.py",
    "tests/run_tests.py", "tests/case_shape_matrix.py", "tests/validate_package.py",
    "tests/gap_matrix.py", "tests/fixtures.py",
    "examples/README.md", "examples/minimal-example.md",
]


def _get_path(obj, dotted):
    cur = obj
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None, False
    return cur, True


def _parse_frontmatter(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    out = {}
    key = None
    block = None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if block is not None:
            if line.startswith((" ", "\t")):
                block.append(line.strip())
                continue
            out[key] = " ".join(block).strip()
            block = None
            key = None
        if ":" in line:
            k, v = line.split(":", 1)
            k = k.strip()
            v = v.strip()
            if v in (">", "|", ">-", "|-"):
                key = k
                block = []
            else:
                out[k] = v
    if block is not None and key:
        out[key] = " ".join(block).strip()
    return out


def _scan_banned(text, banned):
    hits = []
    for w in banned:
        if w and w in text:
            hits.append(w)
    return hits


def _secret_patterns():
    import re
    return [
        re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"][^'\"]{8,}"),
        re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
        re.compile(r"\bcpk_[A-Za-z0-9_\-]{16,}"),
        re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
        re.compile("/" + "Users/[A-Za-z0-9_.\\-]+"),
    ]


def run_precheck(root=None):
    t0 = time.perf_counter()
    root = Path(root) if root else SKILL_ROOT
    checks = 0
    failures = []

    def ok(cond, msg):
        nonlocal checks
        checks += 1
        if not cond:
            failures.append(msg)
        return cond

    # 1. policy single source
    policy = None
    try:
        policy = json.loads((root / "resources" / "equation-policy.json").read_text(encoding="utf-8"))
        ok(True, "")
    except Exception as exc:
        ok(False, "policy json unreadable: %s" % exc)
    if policy is None:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {"status": "FAIL", "checks": checks + 1, "failures": failures + ["policy missing"],
                "elapsed_ms": round(elapsed_ms, 3), "budget_ms": 1000, "within_budget": elapsed_ms < 1000.0}
    ok(policy.get("single_source_of_constants") is True, "policy.single_source_of_constants is not true")
    # 2. mirror drift check
    for dotted, expected in PUBLISHED.items():
        val, found = _get_path(policy, dotted)
        ok(found and val == expected, "mirror drift: policy[%s]=%r expected %r" % (dotted, val, expected))

    # 3. required files
    for rel in REQUIRED_FILES:
        ok((root / rel).is_file(), "required file missing: %s" % rel)

    # 4. SKILL.md frontmatter + constants table
    skill_md = ""
    try:
        skill_md = (root / "SKILL.md").read_text(encoding="utf-8")
    except Exception as exc:
        failures.append("SKILL.md unreadable: %s" % exc)
        checks += 1
    fm = _parse_frontmatter(skill_md) or {}
    name = str(fm.get("name", "")).strip()
    desc = str(fm.get("description", "")).strip()
    import re
    ok(bool(name) and re.match(r"^[a-z0-9][a-z0-9-]*$", name) is not None, "SKILL.md frontmatter name invalid: %r" % name)
    ok(name == policy.get("skill_name"), "SKILL.md name != policy.skill_name")
    ok(len(desc) >= 40, "SKILL.md frontmatter description too short (%d chars)" % len(desc))
    for dotted, expected in PUBLISHED.items():
        marker_key = dotted
        exp_str = json.dumps(expected, ensure_ascii=False)
        line_found = False
        for line in skill_md.splitlines():
            if marker_key in line and (exp_str in line or str(expected) in line):
                line_found = True
                break
        ok(line_found, "SKILL.md constants table missing published row for %s = %s" % (marker_key, exp_str))

    # 5. GITHUB_URL first line
    github_line = ""
    try:
        github_line = (root / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()[0].strip()
    except Exception:
        pass
    expected_url = "https://github.com/roshameow/bohrium-ai-product-challenge-skills/tree/main/skills/" + str(policy.get("skill_name"))
    ok(github_line == expected_url, "GITHUB_URL.txt first line mismatch: %r" % github_line)

    # 6. package hygiene
    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    symlinks = [p for p in root.rglob("*") if p.is_symlink()]
    ok(len(symlinks) == 0, "symlinks present: %s" % [str(p) for p in symlinks[:3]])
    max_files = int(policy["precheck"]["max_package_files"])
    max_total = int(policy["precheck"]["max_package_bytes"])
    max_file = int(policy["precheck"]["max_file_bytes"])
    ok(len(files) <= max_files, "file count %d > %d" % (len(files), max_files))
    total = sum(p.stat().st_size for p in files)
    ok(total <= max_total, "total bytes %d > %d" % (total, max_total))
    forbidden_suffixes = set(policy["precheck"]["forbidden_suffixes"])
    forbidden_dirs = set(policy["precheck"]["forbidden_dirs"])
    banned = policy["precheck"]["banned_switch_words"]
    secrets = _secret_patterns()
    banned_files = ["SKILL.md", "SUBMISSION.md", "README.md", "METHOD.md", "OUTPUT_CONTRACT.md", "VALIDATION.md"]
    for p in files:
        rel = p.relative_to(root).as_posix()
        ok(p.stat().st_size <= max_file, "file too large: %s (%d > %d)" % (rel, p.stat().st_size, max_file))
        parts = set(p.relative_to(root).parts)
        ok(not (parts & forbidden_dirs), "forbidden dir/bytecode in package: %s" % rel)
        ok(p.suffix.lower() not in forbidden_suffixes, "forbidden resource suffix: %s" % rel)
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            ok(False, "not UTF-8: %s" % rel)
            continue
        except Exception as exc:
            ok(False, "unreadable text: %s (%s)" % (rel, exc))
            continue
        if rel != "resources/equation-policy.json" and rel != "GITHUB_URL.txt":
            hits = _scan_banned(text, banned)
            ok(not hits, "banned switch word(s) %s in %s" % (hits, rel))
        for pat in secrets:
            if pat.search(text):
                ok(False, "possible private data pattern %s in %s" % (pat.pattern[:24], rel))
                break
        else:
            ok(True, "")
        if p.suffix == ".py":
            try:
                compile(text, rel, "exec")
                ok(True, "")
            except SyntaxError as exc:
                ok(False, "python syntax error in %s: %s" % (rel, exc))
    # 7. manifest freshness
    manifest_path = root / "MANIFEST.txt"
    if manifest_path.is_file():
        import hashlib
        manifest = {}
        for line in manifest_path.read_text(encoding="utf-8").splitlines():
            parts = line.strip().split(None, 2)
            if len(parts) == 3 and parts[0].isdigit():
                manifest[parts[2]] = (int(parts[0]), parts[1])
        expected_files = {p.relative_to(root).as_posix(): p for p in files if p.name != "MANIFEST.txt"}
        for rel, p in expected_files.items():
            ok(rel in manifest, "MANIFEST missing entry: %s" % rel)
            if rel in manifest:
                size, digest = manifest[rel]
                data = p.read_bytes()
                ok(size == len(data), "MANIFEST size stale for %s" % rel)
                ok(digest == hashlib.sha256(data).hexdigest()[:16], "MANIFEST digest stale for %s" % rel)
        for rel in manifest:
            ok(rel in expected_files, "MANIFEST lists non-existent file: %s" % rel)

    # 8. in-memory parser smoke test
    try:
        sys.path.insert(0, str(root / "scripts"))
        import eqcore as E
        pol = E.load_policy(str(root))
        mml = '<math xmlns="http://www.w3.org/1998/Math/MathML"><mfrac><mn>1</mn><mn>2</mn></mfrac><msup><mi>x</mi><mn>2</mn></msup></math>'
        res = E.parse_mathml_text(mml, "inline.xml", pol)
        ok(len(res.get("formulas", [])) == 1, "smoke: MathML formula not parsed")
        ast = res["formulas"][0]["ast"] if res.get("formulas") else {}
        m = E.ast_metrics(ast)
        ok(m.get("fractions") == 1 and m.get("superscripts") == 1, "smoke: fraction/superscript lost")
        lat = E.to_latex(ast, pol)
        ok("\\frac" in lat and "^{2}" in lat, "smoke: canonical LaTeX missing fraction/superscript")
        ok(E.structure_signature(E.parse_latex(lat, pol)) == E.structure_signature(ast), "smoke: LaTeX roundtrip mismatch")
    except Exception as exc:
        ok(False, "smoke test exception: %s" % exc)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    budget = float(policy["precheck"]["budget_ms"])
    ok(elapsed_ms < budget, "precheck elapsed %.1f ms exceeds budget %.0f ms" % (elapsed_ms, budget))
    return {
        "status": "PASS" if not failures else "FAIL",
        "checks": checks,
        "failures": failures[:40],
        "failure_count": len(failures),
        "elapsed_ms": round(elapsed_ms, 3),
        "budget_ms": budget,
        "within_budget": elapsed_ms < budget,
        "package_files": len(files),
        "package_bytes": total,
    }


def main(argv=None):
    root = None
    out = None
    args = list(sys.argv[1:] if argv is None else argv)
    i = 0
    while i < len(args):
        if args[i] == "--root" and i + 1 < len(args):
            root = args[i + 1]
            i += 2
        elif args[i] == "--out" and i + 1 < len(args):
            out = args[i + 1]
            i += 2
        else:
            i += 1
    try:
        res = run_precheck(root)
    except Exception as exc:
        res = {"status": "FAIL", "checks": 0, "failures": ["precheck_exception: %s" % exc],
               "failure_count": 1, "elapsed_ms": 0.0, "budget_ms": 1000, "within_budget": True}
    if out:
        try:
            p = Path(out)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except Exception:
            pass
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
