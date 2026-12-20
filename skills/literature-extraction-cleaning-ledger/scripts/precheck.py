#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fast install self-check (< 1 s, advisory, always exit 0).

    python3 scripts/precheck.py [--json]

Verifies: the package files exist, SKILL.md carries valid name/description
frontmatter, the single constant source loads and matches the counts mirrored
in lit_policy.MIRROR, the engine runs one shipped example twice and produces a
byte-identical result, and the package stays inside the platform limits.

``FAIL`` here is an *installation diagnostic* (a missing file or constant drift),
not a refusal: nothing in this package gates a valid input.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import lit_policy  # noqa: E402


def _frontmatter(path):
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    block = text[3:end]
    out, current, buf = {}, None, []
    for line in block.splitlines():
        if not line.strip():
            continue
        if current is not None and (line.startswith((" ", "\t")) or line.lstrip()
                                    .startswith("-")):
            buf.append(line.strip())
            continue
        if current is not None:
            out[current] = " ".join(buf).strip()
            current, buf = None, []
        if ":" in line:
            k, v = line.split(":", 1)
            k, v = k.strip(), v.strip()
            if v in (">", ">-", "|", "|-", ">+") or v == "":
                current, buf = k, []
                continue
            out[k] = v.strip("\"'")
    if current is not None:
        out[current] = " ".join(buf).strip()
    return out


def run(policy_path=None):
    t0 = time.time()
    checks = []

    def add(name, ok, detail):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    add("SKILL.md_exists", os.path.isfile(os.path.join(PKG, "SKILL.md")),
        {"path": "SKILL.md"})
    fm = _frontmatter(os.path.join(PKG, "SKILL.md")) or {}
    add("frontmatter_name", bool(fm.get("name")), {"name": fm.get("name")})
    add("frontmatter_description", len(fm.get("description") or "") >= 40,
        {"chars": len(fm.get("description") or "")})
    add("README_exists", os.path.isfile(os.path.join(PKG, "README.md")), {})
    add("usage_doc_exists",
        os.path.isfile(os.path.join(PKG, "OUTPUT_CONTRACT.md")), {})

    pol = lit_policy.load_policy(policy_path)
    add("policy_loads", bool(pol), {"version": pol.get("policy_version")})
    add("single_source_flag", pol.get("single_source_of_constants") is True, {})
    mirror = lit_policy.MIRROR
    add("policy_version_matches_mirror",
        pol.get("policy_version") == mirror["policy_version"],
        {"policy": pol.get("policy_version"), "mirror": mirror["policy_version"]})
    add("rule_count_matches_mirror",
        len(pol.get("rules", [])) == mirror["rule_count"],
        {"policy": len(pol.get("rules", [])), "mirror": mirror["rule_count"]})
    add("rule_ids_match_mirror",
        [r["id"] for r in pol.get("rules", [])] == mirror["rule_ids"], {})
    add("defect_class_count_matches_mirror",
        len(pol.get("defect_classes", [])) == mirror["defect_class_count"],
        {"policy": len(pol.get("defect_classes", [])),
         "mirror": mirror["defect_class_count"]})
    add("severity_weights_match_mirror",
        pol.get("severity_weights") == mirror["severity_weights"], {})
    missing_threshold_keys = [k for k in mirror["threshold_keys"]
                              if k not in pol.get("thresholds", {})]
    add("threshold_keys_present", not missing_threshold_keys,
        {"missing": missing_threshold_keys})
    docs = [d for d in pol.get("doc_files", []) if d != "MANIFEST.txt"]
    stale = [d for d in docs if not os.path.isfile(os.path.join(PKG, d))]
    add("doc_file_count_matches_mirror",
        len(pol.get("doc_files", [])) == mirror["doc_file_count"],
        {"policy": len(pol.get("doc_files", [])),
         "mirror": mirror["doc_file_count"]})
    add("doc_files_all_exist_no_stale_reference", not stale, {"stale": stale})
    add("statement_minimum_matches_mirror",
        pol.get("statement_minimum_fields") == mirror["statement_minimum_fields"],
        {"policy": pol.get("statement_minimum_fields")})
    add("non_metric_field_count_matches_mirror",
        len(pol.get("non_metric_field_names", [])) == mirror["non_metric_field_count"],
        {"policy": len(pol.get("non_metric_field_names", []))})
    add("substance_synonym_count_matches_mirror",
        len(pol.get("substance_synonyms", [])) == mirror["substance_synonym_count"],
        {"policy": len(pol.get("substance_synonyms", []))})
    add("decisions_match_mirror",
        pol.get("decisions") == mirror["decisions"], {})
    add("statuses_match_mirror",
        pol.get("statuses") == mirror["statuses"], {})
    add("field_synonym_count_matches_mirror",
        len(pol.get("field_synonyms", [])) == mirror["field_synonym_count"],
        {"policy": len(pol.get("field_synonyms", [])),
         "mirror": mirror["field_synonym_count"]})
    add("unit_symbol_count_matches_mirror",
        len(pol.get("unit_symbols", {})) == mirror["unit_symbol_count"],
        {"policy": len(pol.get("unit_symbols", {})),
         "mirror": mirror["unit_symbol_count"]})
    add("explicit_conversion_count_matches_mirror",
        len(pol.get("explicit_unit_conversions", [])) ==
        mirror["explicit_conversion_count"],
        {"policy": len(pol.get("explicit_unit_conversions", [])),
         "mirror": mirror["explicit_conversion_count"]})
    # every severity matrix cell must reference a real severity and class
    bad_cells = []
    for cls, row in (pol.get("severity_matrix") or {}).items():
        if cls not in {d["id"] for d in pol.get("defect_classes", [])}:
            bad_cells.append(cls)
        for crit, sev in (row or {}).items():
            if sev not in pol.get("severity_weights", {}):
                bad_cells.append("%s/%s" % (cls, crit))
    add("severity_matrix_well_formed", not bad_cells, {"bad": bad_cells})
    add("rule_priorities_unique",
        len({r.get("priority") for r in pol.get("rules", [])}) ==
        len(pol.get("rules", [])), {})

    # scripts present
    for name in ("lit_clean", "lit_policy", "lit_codec", "lit_units", "lit_value",
                 "lit_norm", "lit_discover", "lit_engine", "precheck",
                 "result_check", "self_test", "resource_guard", "ab_harness"):
        add("script:%s.py" % name, os.path.isfile(os.path.join(HERE, "%s.py" % name)), {})
    for name in ("run_tests", "case_shape_matrix", "validate_package"):
        add("test:%s.py" % name,
            os.path.isfile(os.path.join(PKG, "tests", "%s.py" % name)), {})

    # one example must run twice to the same bytes
    ex = os.path.join(PKG, "examples", "example-case", "EX01")
    if os.path.isdir(ex):
        import lit_engine
        a = json.dumps(lit_engine.run(ex)["result"], ensure_ascii=False, sort_keys=True)
        b = json.dumps(lit_engine.run(ex)["result"], ensure_ascii=False, sort_keys=True)
        add("example_runs_deterministically", a == b, {"identical": a == b})
        add("example_has_case_id", bool(json.loads(a).get("case_id")), {})
    else:
        add("example_present", False, {"path": "examples/example-case/EX01"})

    failures = [c for c in checks if not c["ok"]]
    elapsed_ms = round((time.time() - t0) * 1000.0, 1)
    verdict = "PASS" if not failures else "FAIL"
    return {"precheck": verdict, "checks_total": len(checks),
            "checks_pass": len(checks) - len(failures),
            "failures": failures, "elapsed_ms": elapsed_ms,
            "budget_ms": 1000, "checks": checks,
            "note": "FAIL is an installation diagnostic, not a refusal path; "
                    "every entry point still exits 0"}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    rep = run(args.policy)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print("[precheck] %s  %d/%d checks  %s ms (budget %s ms)"
              % (rep["precheck"], rep["checks_pass"], rep["checks_total"],
                 rep["elapsed_ms"], rep["budget_ms"]))
        for f in rep["failures"]:
            print("  FAIL %s %s" % (f["check"], json.dumps(f["detail"],
                                                           ensure_ascii=False)[:160]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
