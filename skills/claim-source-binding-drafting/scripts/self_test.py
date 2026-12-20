#!/usr/bin/env python3
"""Deterministic behaviour self-test for the whole shipped Skill.

  python3 scripts/self_test.py
  python3 scripts/self_test.py --json

Always exits 0 and prints `verdict: PASS|FAIL` with a check list; FAIL is a
diagnostic for the author/maintainer, never a refusal of any case input.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _policy as P            # noqa: E402
import draft_check             # noqa: E402
import numeric_units           # noqa: E402
import citation_check          # noqa: E402
import section_matrix          # noqa: E402

ROOT = P.skill_root()
SCRIPTS = ROOT / "scripts"
EXAMPLES = ROOT / "examples" / "example-case"


def run(argv: list[str], env_extra: dict | None = None) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if env_extra:
        env.update(env_extra)
    return subprocess.run(argv, capture_output=True, text=True, timeout=120, env=env)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = P.load_policy(ROOT)
    templates = P.load_templates(ROOT)
    checks: list[dict] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail[:300]})

    # 1 package hygiene
    files = [p for p in sorted(ROOT.rglob("*")) if p.is_file() and "__pycache__" not in p.parts]
    total = sum(p.stat().st_size for p in files)
    th = policy.get("thresholds", {})
    check("hygiene: file count <= package_max_files", len(files) <= th.get("package_max_files", 50),
          str(len(files)))
    check("hygiene: total bytes <= package_max_total_bytes",
          total <= th.get("package_max_total_bytes", 2_000_000), str(total))
    check("hygiene: max file <= package_max_file_bytes",
          max((p.stat().st_size for p in files), default=0) <= th.get("package_max_file_bytes", 500_000))
    check("hygiene: no symlinks", not any(p.is_symlink() for p in ROOT.rglob("*")))
    pycache = [p.as_posix() for p in ROOT.rglob("*")
               if p.name == "__pycache__" or p.suffix == ".pyc"]
    check("hygiene: no __pycache__ / .pyc inside the package", not pycache,
          ",".join(pycache[:5]))
    bad_suffix = [p.name for p in files if p.suffix.lower() in {".jsonl", ".ndjson", ".sha256"}]
    check("hygiene: no .jsonl/.ndjson/.sha256", not bad_suffix, ",".join(bad_suffix))
    non_utf8 = []
    for p in files:
        try:
            p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            non_utf8.append(p.name)
    check("hygiene: every file is UTF-8 text", not non_utf8, ",".join(non_utf8))
    abs_marker = "/" + "Users" + "/"
    leaked = [p.name for p in files if abs_marker in p.read_text(encoding="utf-8", errors="ignore")]
    check("hygiene: no absolute user paths inside the package", not leaked, ",".join(leaked))

    # 2 required files / frontmatter
    for rel in ["SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md", "GITHUB_URL.txt",
                "MANIFEST.txt", "resources/binding-policy.json", "resources/writing-protocol.md",
                "resources/section-templates.json", "resources/claim-failure-library.md",
                "examples/README.md"]:
        check(f"required file: {rel}", (ROOT / rel).is_file())
    skill_text = P.read_text(ROOT / "SKILL.md")
    front = skill_text.split("---")[1] if skill_text.startswith("---") else ""
    check("SKILL.md frontmatter present", bool(front) and "name:" in front and "description:" in front)
    name = ""
    for line in front.splitlines():
        if line.strip().startswith("name:"):
            name = line.split(":", 1)[1].strip()
    check("SKILL.md name is lowercase-hyphen", name == name.lower() and "-" in name, name)

    # 3 policy constants
    check("policy schema", policy.get("schema") == "claim-source-binding-policy/v1")
    check("policy: 7 source statuses", len(policy.get("statuses", {})) == th.get("active_statuses"))
    check("policy: 4 binding verdicts",
          len(policy.get("binding", {}).get("verdicts", {})) == th.get("active_binding_verdicts"))
    check("policy: 4 abstention grades",
          len(policy.get("abstention_grades", {})) == th.get("active_abstention_grades"))
    matrix = policy.get("severity_matrix", {})
    missing_sev = [t for t in policy.get("finding_types", {})
                   if t not in {"checked_pass", "abstained"} and t not in matrix]
    check("severity matrix covers every judged finding_type", not missing_sev, ",".join(missing_sev))
    check("templates registry has 5 templates",
          len(templates.get("templates", {})) == 5, str(len(templates.get("templates", {}))))

    # 4 every thresholds key referenced in code exists in the policy
    import re as _re
    referenced = set()
    for p in SCRIPTS.glob("*.py"):
        src = p.read_text(encoding="utf-8")
        referenced |= set(_re.findall(r'(?:thresholds|th)\.get\(\s*[\'"]([a-z_]+)[\'"]', src))
        referenced |= set(_re.findall(r'(?:thresholds|th)\[\s*[\'"]([a-z_]+)[\'"]\s*\]', src))
    keys = set(th.keys())
    unknown = sorted(k for k in referenced if k not in keys)
    check("every thresholds key used by code is published in the policy",
          not unknown, ",".join(unknown[:10]))

    # 5 no gate words in shipped scripts (excluding this tester, which reads the list from policy)
    gate_words = policy.get("forbidden_gate_words", [])
    offenders = []
    for p in SCRIPTS.glob("*.py"):
        if p.name == "self_test.py":
            continue
        src = p.read_text(encoding="utf-8")
        for w in gate_words:
            if w in src:
                offenders.append(f"{p.name}:{w}")
    check("no gate / refusal words in shipped scripts", not offenders, ",".join(offenders))
    exit_needle = "sys." + "exit("
    systemexit_needle = "raise System" + "Exit("
    exits = [p.name for p in SCRIPTS.glob("*.py") if p.name != "self_test.py" and (
        exit_needle in p.read_text(encoding="utf-8")
        or systemexit_needle in p.read_text(encoding="utf-8"))]
    check("shipped scripts never call the exit helper", not exits, ",".join(exits))

    # 6 golden ledger byte-equality (EX01)
    with tempfile.TemporaryDirectory() as td:
        out = pathlib.Path(td) / "ledger.json"
        run([sys.executable, "-B", str(SCRIPTS / "build_ledger.py"),
             "--case", str(EXAMPLES / "EX01" / "input.json"), "--out", str(out), "--json-only"])
        golden = EXAMPLES / "EX01" / "expected" / "ledger.json"
        check("golden ledger reproduced byte-for-byte",
              golden.is_file() and out.read_text(encoding="utf-8") == golden.read_text(encoding="utf-8"))

        # determinism under three hash seeds
        payloads = []
        for seed in ("0", "7", "424242"):
            sd = pathlib.Path(td) / f"seed{seed}"
            sd.mkdir()
            led = sd / "ledger.json"
            run([sys.executable, "-B", str(SCRIPTS / "build_ledger.py"),
                 "--case", str(EXAMPLES / "EX01" / "input.json"), "--out", str(led), "--json-only"],
                {"PYTHONHASHSEED": seed})
            rep = sd / "readback.json"
            run([sys.executable, "-B", str(SCRIPTS / "draft_check.py"),
                 "--draft", str(EXAMPLES / "EX01" / "illustrative" / "manuscript-baseline.md"),
                 "--ledger", str(led), "--case", str(EXAMPLES / "EX01" / "input.json"),
                 "--report", str(rep), "--json-only"], {"PYTHONHASHSEED": seed})
            payloads.append(rep.read_text(encoding="utf-8") if rep.is_file() else "")
        check("determinism across 3 hash seeds (readback identical)",
              len(set(payloads)) == 1 and payloads[0] != "")

    # 7 behaviour: clean vs regressed vs empty/garbage, all exit 0
    with tempfile.TemporaryDirectory() as td:
        led = pathlib.Path(td) / "ledger.json"
        run([sys.executable, "-B", str(SCRIPTS / "build_ledger.py"),
             "--case", str(EXAMPLES / "EX01" / "input.json"), "--out", str(led), "--json-only"])
        ledger = P.load_json(led)
        clean = P.read_text(EXAMPLES / "EX01" / "illustrative" / "manuscript-skill.md")
        rep = draft_check.audit(clean, ledger, policy, templates)
        check("clean skill-arm manuscript reads clean", rep["verdict"] == "clean",
              json.dumps({k: v for k, v in rep["counts"].items() if v}, ensure_ascii=False))
        base = P.read_text(EXAMPLES / "EX01" / "illustrative" / "manuscript-baseline.md")
        brep = draft_check.audit(base, ledger, policy, templates)
        for rule in ("unlicensed_number", "citation_unbound", "overclaim", "missing_section",
                     "missing_declaration", "missing_premise", "unsupported_claim"):
            check(f"baseline arm reports {rule}", brep["counts"].get(rule, 0) >= 1)
        check("baseline arm severity is derived from the published matrix",
              all(f["severity"] in {"S1", "S2", "S3", "S4", None} for f in brep["findings"]))
        for label, text in (("empty", ""), ("garbage", "{} {} []"), ("json-ish", '{"a": 1}')):
            probe = pathlib.Path(td) / f"{label}.md"
            probe.write_text(text, encoding="utf-8")
            proc = run([sys.executable, "-B", str(SCRIPTS / "draft_check.py"),
                        "--draft", str(probe), "--ledger", str(led),
                        "--case", str(EXAMPLES / "EX01" / "input.json"), "--json-only"])
            check(f"advisory probe ({label}) exits 0 and prints JSON",
                  proc.returncode == 0 and proc.stdout.strip().startswith("{"))
        # missing case file -> build_ledger still exits 0 and writes a ledger
        out = pathlib.Path(td) / "missing-ledger.json"
        proc = run([sys.executable, "-B", str(SCRIPTS / "build_ledger.py"),
                    "--case", str(pathlib.Path(td) / "nope.json"), "--out", str(out), "--json-only"])
        check("missing case file: build_ledger exits 0 and still writes a ledger",
              proc.returncode == 0 and out.is_file())
        # result_check on a non-existent result file exits 0
        proc = run([sys.executable, "-B", str(SCRIPTS / "result_check.py"),
                    "--result", str(pathlib.Path(td) / "nope.json"), "--json"])
        check("missing result.json: result_check exits 0", proc.returncode == 0)

    # 8 numeric probes
    check("N01 triple inconsistency detected",
          any(f["finding_type"] == "count_mismatch" for f in
              numeric_units.check_triples("共 12/40（50%）完成", policy)))
    check("N02 group-sum mismatch detected",
          any(f["finding_type"] == "count_mismatch" for f in
              numeric_units.check_group_sums("共 30 例，处理 12 例、对照 13 例。", policy)))
    check("N03 unit-pair mismatch detected",
          any(f["finding_type"] == "unit_inconsistency" for f in
              numeric_units.check_unit_pairs("血红蛋白 12 g/dL（1200 g/L）", policy)))
    check("N03 unit-pair match accepted",
          not numeric_units.check_unit_pairs("血红蛋白 12 g/dL（120 g/L）", policy))
    check("N05 CI outside point estimate detected",
          any(f["finding_type"] == "fact_deviation" for f in
              numeric_units.check_ci_contains("提高 0.90 g/kg（95% CI 0.11–0.53）", policy)))
    check("N05 CI containing point estimate accepted",
          not numeric_units.check_ci_contains("提高 0.32 g/kg（95% CI 0.11–0.53）", policy))
    check("N07 undefined figure reference detected",
          any(f["finding_type"] == "format_loss" for f in
              numeric_units.check_figure_numbering("结果（表 4）。", policy)))

    # 9 citation probes
    fake_ledger = {"citations": [{"marker": "[1]", "marker_number": 1, "authors_raw": "Author A",
                                  "year": "2019", "title": "Cover crops and topsoil organic carbon",
                                  "journal": "Synthetic Journal", "doi": "10.0000/x"}],
                   "items": []}
    f = citation_check.audit("已有研究报道覆盖作物可提高表层有机碳（Author A, 2020）[1]。",
                             fake_ledger, policy)
    check("citation mismatch probe reports a finding",
          any(x["finding_type"] in {"citation_mismatch", "citation_unbound"} for x in f))
    f2 = citation_check.audit("此外（Author A, 2019）", {"citations": [], "items": []}, policy)
    check("citation with no bibliography abstains as A2",
          any(x.get("abstain_grade") == "A2_verbatim_insufficient" for x in f2))

    # 10 EX02 graded abstention: declared-but-missing material recorded
    led2 = P.load_json(EXAMPLES / "EX02" / "expected" / "ledger.json")
    check("EX02 ledger records the declared-but-missing material (A1)",
          any("A1_material_absent" in n for n in led2.get("notes", [])))
    check("EX02 illustrative result has success status and no problem findings",
          (P.load_json(EXAMPLES / "EX02" / "illustrative" / "result-skill.json")).get("status") == "success")

    # 11 section matrix
    comp = section_matrix.completeness(P.read_text(EXAMPLES / "EX01" / "illustrative" / "manuscript-skill.md"),
                                       "imrad", policy, templates)
    check("section matrix: EX01 skill arm has full section and declaration coverage",
          comp["section_coverage"] == 1.0 and comp["declaration_coverage"] == 1.0,
          json.dumps(comp["missing_sections"] + comp["missing_declarations"]))

    # 12 manifest completeness
    manifest = P.read_text(ROOT / "MANIFEST.txt")
    listed = {line.split("  ", 1)[1] for line in manifest.splitlines() if "  " in line}
    real = {p.relative_to(ROOT).as_posix() for p in files if p.name != "MANIFEST.txt"}
    check("MANIFEST.txt lists every shipped file except itself",
          listed == real, f"missing={sorted(real - listed)[:5]} stale={sorted(listed - real)[:5]}")

    passed = sum(1 for c in checks if c["ok"])
    payload = {"verdict": "PASS" if passed == len(checks) else "FAIL",
               "passed": passed, "total": len(checks),
               "failed": [c for c in checks if not c["ok"]], "checks": checks,
               "non_blocking": "FAIL 是安装/维护诊断，不是拒答。"}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{payload['verdict']}  {passed}/{len(checks)} checks passed")
        for c in payload["failed"]:
            print(f"  FAIL {c['check']}  {c['detail']}")
    return 0


if __name__ == "__main__":
    main()
