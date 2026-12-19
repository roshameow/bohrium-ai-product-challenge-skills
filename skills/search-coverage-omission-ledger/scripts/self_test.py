#!/usr/bin/env python3
"""Behavioural self-test suite (deterministic, advisory, exit 0).

Covers: shipped-example conformance to the author's hand-declared expectations,
byte-level determinism, coverage invariants, boundary/degenerate case shapes,
the second-reviewer read-back and independent evidence anchoring, the A/B
comparison, the declared query plan, and the advisory-layer rule (no entry point
may reject a valid input).

    python3 /skills/weekly-skill/scripts/self_test.py          # human summary
    python3 /skills/weekly-skill/scripts/self_test.py --json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
CASES = ["EX01", "EX02", "EX03"]
LEDGER = ROOT / "scripts" / "coverage_ledger.py"
RESULT_CHECK = ROOT / "scripts" / "result_check.py"
EVIDENCE = ROOT / "scripts" / "evidence_check.py"
PLAN = ROOT / "scripts" / "query_plan.py"
AB = ROOT / "scripts" / "ab_harness.py"


def run(argv, timeout=60):
    import os
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)


def load(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


class Suite:
    def __init__(self):
        self.checks = []

    def check(self, name, ok, detail=""):
        self.checks.append({"check": name, "ok": bool(ok), "detail": str(detail)})

    @property
    def passed(self):
        return sum(1 for c in self.checks if c["ok"])

    @property
    def failed(self):
        return [c for c in self.checks if not c["ok"]]


def ledger_run(case: pathlib.Path, out: pathlib.Path, result: pathlib.Path | None = None,
               spec: pathlib.Path | None = None) -> subprocess.CompletedProcess:
    argv = [PY, "-B", str(LEDGER), "--case", str(case), "--out", str(out)]
    if result:
        argv += ["--result", str(result)]
    if spec:
        argv += ["--spec", str(spec)]
    argv += ["--json-only"]
    return run(argv)


def write_case(directory: pathlib.Path, name: str, payload) -> pathlib.Path:
    path = directory / f"{name}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def fixture_refset(count: int, matched: int, matched_by: str = "identifier",
                   declare_indexed: bool = True) -> dict:
    records = []
    for index in range(1, count + 1):
        record = {
            "ref_id": f"B{index:02d}", "title": f"Boundary fixture study number {index} on topic alpha",
            "year": 2016 + index, "authors": [f"Author{index} X"],
            "identifiers": {"doi": f"10.9000/b{index:02d}"},
            "keywords": ["alpha", "boundary fixture", f"keyword{index}"] if matched_by == "identifier"
            else ["epsilon", "zeta", f"keyword{index}"],
        }
        if declare_indexed:
            record["indexed_in"] = ["fixture_source"]
        records.append(record)
    hits = []
    for index in range(1, matched + 1):
        hit = {"hit_id": f"H{index:02d}", "title": records[index - 1]["title"],
               "year": records[index - 1]["year"], "authors": records[index - 1]["authors"]}
        if matched_by == "identifier":
            hit["identifiers"] = records[index - 1]["identifiers"]
        hits.append(hit)
    return {
        "case_id": "FIXTURE", "research_question": "boundary fixture question",
        "materials": [], "search_scope": {"sources": ["fixture_source"],
                                          "window": {"from": "2015", "to": "2030"},
                                          "languages": ["en"], "fields": ["title", "abstract"]},
        "reference_sources": [{"name": "fixture known set", "kind": "expert_list",
                               "inclusion_reason": "fixture", "records": records}],
        "queries": ([{"query_id": "F1", "source": "fixture_source", "round": "initial",
                      "syntax": 'alpha AND boundary', "fields": ["title"], "filters": {},
                      "date_window": {"from": "2015", "to": "2030"},
                      "concepts": [{"concept_id": "K1", "label": "alpha",
                                    "keywords_en": ["alpha", "boundary fixture"]}],
                      "executed": True, "hits": hits}] if hits or matched >= 0 else []),
        "output_contract": {"type": "object",
                            "required": ["case_id", "status", "result", "evidence", "uncertainties",
                                         "changes"],
                            "properties": {"case_id": {"type": "string"}, "status": {"type": "string"},
                                           "result": {"type": "object"}, "evidence": {"type": "object"},
                                           "uncertainties": {"type": "array"}, "changes": {"type": "array"}}},
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Self-test suite (advisory, exit 0).")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    suite = Suite()

    # ---- 1 shipped examples conform to the hand-declared expectations
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        for case in CASES:
            case_path = ROOT / "examples" / "example-case" / case / "input.json"
            out = tmp / f"{case}-ledger.json"
            res = tmp / f"{case}-result.json"
            proc = ledger_run(case_path, out, res)
            suite.check(f"{case}: ledger exit 0", proc.returncode == 0, proc.stderr[-200:])
            ledger = load(out)
            expected = load(ROOT / "examples" / "example-case" / case / "expected" / "expectations.json")
            supp = ledger.get("supplementary") or {}
            effective = ledger["coverage_after_supplementary"] if supp.get("iteration_count") \
                else ledger["coverage"]
            pairs = {
                "denominator": effective["denominator"], "matched": effective["matched"],
                "pending_recheck": effective["pending_recheck"], "omitted": effective["omitted"],
                "coverage": effective["coverage"], "omission_rate": effective["omission_rate"],
                "grade": (ledger.get("grade") or {}).get("grade"),
                "residual_omissions": supp.get("residual_omissions"),
                "improved_iterations": supp.get("improved_iterations"),
                "null_yield_iterations": supp.get("null_yield_iterations"),
                "unverified_reductions": supp.get("unverified_reductions"),
                "coverage_before_supplementary": ledger["coverage"]["coverage"],
            }
            for key, value in pairs.items():
                if key in expected:
                    suite.check(f"{case}: expectation {key}", expected[key] == value,
                                f"expected {expected[key]!r} got {value!r}")
            if "classes_exercised_final" in expected:
                suite.check(f"{case}: expectation classes",
                            sorted(expected["classes_exercised_final"])
                            == sorted((ledger.get("omission_ledger") or {}).get("classes_exercised", [])),
                            str((ledger.get("omission_ledger") or {}).get("classes_exercised")))
            if "expected_flags" in expected:
                suite.check(f"{case}: expectation flags",
                            sorted(expected["expected_flags"])
                            == sorted((ledger.get("run_status") or {}).get("flags", [])),
                            str((ledger.get("run_status") or {}).get("flags")))
            suite.check(f"{case}: policy hash recorded", bool(ledger.get("policy_sha256")))
            # invariants
            den = effective["denominator"]
            suite.check(f"{case}: coverage = matched/eligible",
                        (den == 0 and effective["coverage"] == 0.0)
                        or effective["coverage"] == round(effective["matched"] / den, 4),
                        f"{effective['coverage']} vs {effective['matched']}/{den}")
            adj = ledger["adjudication"]
            counts = {s: sum(1 for row in adj if row["status"] == s)
                      for s in ("matched", "pending_recheck", "omitted")}
            suite.check(f"{case}: eligible = matched+pending+omitted",
                        sum(counts.values()) == den, str(counts) + f" vs {den}")
            suite.check(f"{case}: omission rows = omitted",
                        len((ledger.get("omission_ledger") or {}).get("rows", [])) == counts["omitted"] or
                        supp.get("iteration_count"),
                        f"{len((ledger.get('omission_ledger') or {}).get('rows', []))} vs {counts['omitted']}")
            for it in supp.get("iterations", []):
                if it.get("verified_reduction") is None:
                    continue
                suite.check(f"{case}: iter {it['query_id']} delta = net_new_matches",
                            it["omission_delta"] == it["net_new_matches"],
                            f"{it['omission_delta']} vs {it['net_new_matches']}")
            for row in (ledger.get("omission_ledger") or {}).get("rows", []):
                suite.check(f"{case}: omission {row['ref_id']} has 4-part attribution",
                            all(str(row["attribution"].get(k, "")).strip() not in ("", "unknown")
                            if row["attribution"].get("query_id") != "unknown"
                            else str(row["attribution"].get(k, "")).strip() != "" for k in
                            ("query_id", "field", "source", "window")),
                            str(row["attribution"]))
                suite.check(f"{case}: omission {row['ref_id']} has concrete evidence",
                            all(str(row["evidence"].get(k, "")).strip() for k in
                                ("field", "offending_value", "limit")), str(row["evidence"]))

        # ---- 2 determinism (byte identical)
        a = tmp / "det-a.json"
        b = tmp / "det-b.json"
        ar = tmp / "det-a-result.json"
        br = tmp / "det-b-result.json"
        ex01 = ROOT / "examples" / "example-case" / "EX01" / "input.json"
        ledger_run(ex01, a, ar)
        ledger_run(ex01, b, br)
        suite.check("determinism: ledger byte-identical",
                    a.read_bytes() == b.read_bytes())
        suite.check("determinism: result byte-identical",
                    ar.read_bytes() == br.read_bytes())

        # ---- 3 read-back on both arms
        for case in CASES:
            lp = tmp / f"{case}-ledger.json"
            rp = tmp / f"{case}-result.json"
            check = run([PY, "-B", str(RESULT_CHECK), "--result", str(rp), "--ledger", str(lp),
                         "--case", str(ROOT / "examples" / "example-case" / case / "input.json"),
                         "--report", str(tmp / f"{case}-rc.json"), "--json-only"])
            suite.check(f"{case}: result_check exit 0", check.returncode == 0)
            report = load(tmp / f"{case}-rc.json")
            suite.check(f"{case}: read-back verdict clean/review", report["verdict"] in ("clean", "review"),
                        report["verdict"])
            base = run([PY, "-B", str(RESULT_CHECK),
                        "--result", str(ROOT / "examples" / "example-case" / case
                                        / "illustrative" / "result-baseline.json"),
                        "--case", str(ROOT / "examples" / "example-case" / case / "input.json"),
                        "--report", str(tmp / f"{case}-rcb.json"), "--json-only"])
            suite.check(f"{case}: baseline arm still exits 0 (advisory)", base.returncode == 0)
            suite.check(f"{case}: baseline arm is flagged",
                        load(tmp / f"{case}-rcb.json")["total_violations"] >= 3,
                        str(load(tmp / f"{case}-rcb.json")["total_violations"]))

        # ---- 4 A/B
        for case in CASES:
            ab = run([PY, "-B", str(AB), "--case", str(ROOT / "examples" / "example-case" / case / "input.json"),
                      "--skill-result", str(ROOT / "examples" / "example-case" / case / "illustrative"
                                            / "result-skill.json"),
                      "--baseline-result", str(ROOT / "examples" / "example-case" / case / "illustrative"
                                               / "result-baseline.json"),
                      "--out", str(tmp / f"{case}-ab.json"), "--json-only"])
            suite.check(f"{case}: A/B exit 0", ab.returncode == 0)
            payload = load(tmp / f"{case}-ab.json")
            suite.check(f"{case}: A/B skill ≥ baseline",
                        payload["scores"]["skill"]["total"] >= payload["scores"]["baseline"]["total"],
                        f"{payload['scores']['skill']['total']} vs {payload['scores']['baseline']['total']}")
            suite.check(f"{case}: A/B metric count 24", len(payload["metric_labels"]) == 24)
            suite.check(f"{case}: A/B weights published",
                        payload["scores"]["skill"]["max"] == 100.0
                        and payload["scores"]["skill"]["dimensions"]["effectiveness"]["weight"] == 40)

        # ---- 5 query plan never claims execution
        for case in CASES:
            proc = run([PY, "-B", str(PLAN),
                        "--case", str(ROOT / "examples" / "example-case" / case / "input.json"),
                        "--out", str(tmp / f"{case}-plan.json"), "--json-only"])
            suite.check(f"{case}: query plan exit 0", proc.returncode == 0)
            plan = load(tmp / f"{case}-plan.json")
            suite.check(f"{case}: plan queries not executed",
                        all(row.get("executed") is False and row.get("hits_pointer") is None
                            for row in plan["query_records"]))
            suite.check(f"{case}: plan covers every scope source",
                        plan["plan_checks"]["every_scope_source_has_a_query"])
            suite.check(f"{case}: every variant has a derivation",
                        all(v.get("derivation") for c in plan["concepts"] for v in c["variants"]))

        # ---- 6 evidence anchoring
        for case in CASES:
            ev = run([PY, "-B", str(EVIDENCE),
                      "--case", str(ROOT / "examples" / "example-case" / case / "input.json"),
                      "--ledger", str(tmp / f"{case}-ledger.json"),
                      "--report", str(tmp / f"{case}-ev.json"), "--json-only"])
            suite.check(f"{case}: evidence check exit 0", ev.returncode == 0)
            report = load(tmp / f"{case}-ev.json")
            suite.check(f"{case}: material hashes match",
                        report["counters"]["material_hash_mismatch"] == 0,
                        str(report["counters"]))

        # ---- 7 boundary fixtures
        fixtures = tmp / "fixtures"
        fixtures.mkdir(parents=True, exist_ok=True)

        spec_records = [{"ref_id": "S1", "title": "Agent declared record from the material",
                         "year": 2019, "identifiers": {"doi": "10.8000/s1"}, "keywords": ["alpha", "record"],
                         "quote": "# 已知集（冻结参考集）"}]
        spec_payload = {"reference_records": spec_records,
                        "omissions": [{"ref_id": "S2", "class": "lexical_gap",
                                       "note": "declared by the agent",
                                       "quote": "THIS QUOTE IS NOT IN ANY MATERIAL"}]}
        spec_path = fixtures / "spec.json"
        spec_path.write_text(json.dumps(spec_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        cases = {
            "no-refset": {"case_id": "B1"},
            "refset-no-queries": {k: v for k, v in fixture_refset(4, 0, declare_indexed=False).items()
                                if k != "queries"},
            "low-coverage": fixture_refset(5, 1, matched_by="title"),
            "duplicate-heavy": {
                "case_id": "B5", "research_question": "duplicate fixture",
                "reference_sources": [{"name": "fixture", "kind": "expert_list",
                                       "records": [
                                           {"ref_id": "D1", "title": "Dup fixture study", "year": 2018,
                                            "authors": ["Dup A"], "identifiers": {"doi": "10.7000/d1"}},
                                           {"ref_id": "D2", "title": "Dup fixture study", "year": 2018,
                                            "authors": ["Dup A"], "identifiers": {"doi": "10.7000/d1"}},
                                           {"ref_id": "D3", "title": "Dup fixture study", "year": 2018,
                                            "authors": ["Dup A"], "identifiers": {"doi": "10.7000/d9"}},
                                           {"ref_id": "D4", "title": "Retracted fixture record", "year": 2017,
                                            "authors": ["Dup B"], "identifiers": {"doi": "10.7000/d4"},
                                            "state": "retracted"},
                                       ]}],
                "output_contract": {"required": ["case_id", "status"]},
            },
            "malformed-identifiers": {
                "case_id": "B6", "research_question": "identifier fixture",
                "reference_sources": [{"name": "fixture", "kind": "expert_list",
                                       "records": [
                                           {"ref_id": "E1", "title": "Identifier fixture with conflict",
                                            "year": 2019, "authors": ["E A"],
                                            "identifiers": {"doi": ["10.6000/e1", "10.6000/e1x"]},
                                            "keywords": ["epsilon", "zeta"]},
                                           {"ref_id": "E2", "title": "Identifier fixture unparsable pmid",
                                            "year": 2019, "authors": ["F A"],
                                            "identifiers": {"pmid": "not-a-number"},
                                            "keywords": ["eta", "theta"]},
                                       ]}],
                "search_scope": {"sources": ["fixture_source"], "window": {"from": "2015", "to": "2030"}},
                "queries": [{"query_id": "G1", "source": "fixture_source", "round": "initial",
                             "syntax": "alpha", "fields": ["title"], "date_window": {"from": "2015", "to": "2030"},
                             "concepts": [{"concept_id": "K1", "label": "alpha", "keywords_en": ["alpha"]}],
                             "executed": True, "hits": []}],
            },
            "custom-contract": {
                "case_id": "B7", "research_question": "custom contract fixture",
                "reference_sources": [{"name": "fixture", "kind": "review", "records": [
                    {"ref_id": "C1", "title": "Custom contract fixture study one", "year": 2018,
                     "authors": ["C A"], "identifiers": {"doi": "10.5000/c1"}},
                    {"ref_id": "C2", "title": "Custom contract fixture study two", "year": 2019,
                     "authors": ["C B"], "identifiers": {"doi": "10.5000/c2"}},
                    {"ref_id": "C3", "title": "Custom contract fixture study three", "year": 2020,
                     "authors": ["C C"], "identifiers": {"doi": "10.5000/c3"}},
                ]}],
                "output_contract": {"required": ["case_id", "status", "result", "wow_unknown_field"]},
            },
            "missing-material": {
                "case_id": "B8", "research_question": "missing material fixture",
                "materials": ["materials/does-not-exist.md"],
                "reference_sources": [{"name": "fixture", "kind": "review", "records": [
                    {"ref_id": "M1", "title": "Missing material fixture study", "year": 2018,
                     "authors": ["M A"], "identifiers": {"doi": "10.4000/m1"}},
                    {"ref_id": "M2", "title": "Missing material fixture second", "year": 2019,
                     "authors": ["M B"], "identifiers": {"doi": "10.4000/m2"}},
                    {"ref_id": "M3", "title": "Missing material fixture third", "year": 2020,
                     "authors": ["M C"], "identifiers": {"doi": "10.4000/m3"}},
                ]}],
            },
        }
        for name, payload in cases.items():
            path = write_case(fixtures, name, payload)
            out = fixtures / f"{name}-ledger.json"
            res = fixtures / f"{name}-result.json"
            proc = ledger_run(path, out, res)
            suite.check(f"fixture {name}: exits 0", proc.returncode == 0, proc.stderr[-200:])
            if proc.returncode != 0:
                continue
            ledger = load(out)
            result = load(res)
            if name == "no-refset":
                suite.check("fixture no-refset: grade no_reference_set",
                            ledger["grade"]["grade"] == "no_reference_set", ledger["grade"]["grade"])
                suite.check("fixture no-refset: status unable_to_determine",
                            result["status"] == "unable_to_determine", result["status"])
            if name == "refset-no-queries":
                suite.check("fixture refset-no-queries: all omissions unclassified",
                            all(row["class"] == "unclassified_residual"
                                for row in ledger["omission_ledger"]["rows"]),
                            str([row["class"] for row in ledger["omission_ledger"]["rows"]]))
                suite.check("fixture refset-no-queries: attribution unknown is explicit",
                            all(row["attribution"]["query_id"] == "unknown"
                                for row in ledger["omission_ledger"]["rows"]),
                            str([row["attribution"] for row in ledger["omission_ledger"]["rows"]]))
                suite.check("fixture refset-no-queries: abstain reason present",
                            all(row["abstain_reason"] for row in ledger["omission_ledger"]["rows"]))
                suite.check("fixture refset-no-queries: grade insufficient_evidence",
                            ledger["grade"]["grade"] == "insufficient_evidence", ledger["grade"]["grade"])
            if name == "low-coverage":
                suite.check("fixture low-coverage: grade insufficient_evidence",
                            ledger["grade"]["grade"] == "insufficient_evidence", ledger["grade"]["grade"])
                suite.check("fixture low-coverage: coverage < sufficient floor",
                            ledger["coverage"]["coverage"] < 0.6, str(ledger["coverage"]["coverage"]))
            if name == "duplicate-heavy":
                suite.check("fixture duplicate-heavy: duplicates collapsed",
                            ledger["reference_set"]["freeze"]["duplicates_collapsed"] >= 1,
                            str(ledger["reference_set"]["freeze"]))
                suite.check("fixture duplicate-heavy: retracted leaves denominator",
                            ledger["reference_set"]["freeze"]["excluded"] == 1,
                            str(ledger["reference_set"]["freeze"]))
                suite.check("fixture duplicate-heavy: conflict not silently merged",
                            bool(ledger["reference_set"]["conflict_clusters"])
                            and len(ledger["reference_set"]["records"]) >= 2,
                            str(ledger["reference_set"]["conflict_clusters"]))
            if name == "malformed-identifiers":
                suite.check("fixture malformed-identifiers: id issues detected",
                            any(rec["identifier_issues"] for rec in ledger["reference_set"]["records"]))
                suite.check("fixture malformed-identifiers: identifier_anomaly class",
                            "identifier_anomaly" in ledger["omission_ledger"]["classes_exercised"],
                            str(ledger["omission_ledger"]["classes_exercised"]))
                suite.check("fixture malformed-identifiers: manual review queued",
                            bool(ledger["manual_review"]))
            if name == "custom-contract":
                suite.check("fixture custom-contract: unknown field listed as a gap",
                            "wow_unknown_field" in result["contract_conformance"]["missing"],
                            str(result["contract_conformance"]))
                suite.check("fixture custom-contract: status partial",
                            result["status"] == "partial", result["status"])
            if name == "missing-material":
                suite.check("fixture missing-material: flag material_missing",
                            "material_missing" in ledger["run_status"]["flags"],
                            str(ledger["run_status"]["flags"]))
                suite.check("fixture missing-material: result status partial",
                            result["status"] == "partial", result["status"])
            if name != "no-refset":
                suite.check(f"fixture {name}: coverage invariant",
                            ledger["coverage"]["denominator"] == 0
                            or ledger["coverage"]["coverage"] ==
                            round(ledger["coverage"]["matched"] / ledger["coverage"]["denominator"], 4))

        # spec-declared records: verified vs unverified anchors
        case_path = ROOT / "examples" / "example-case" / "EX01" / "input.json"
        out = fixtures / "spec-ledger.json"
        res = fixtures / "spec-result.json"
        proc = ledger_run(case_path, out, res, spec_path)
        suite.check("spec fixture: exits 0", proc.returncode == 0, proc.stderr[-200:])
        ledger = load(out)
        declared = [r for r in ledger["reference_set"]["records"] if r.get("declared_by_agent")]
        suite.check("spec fixture: declared record merged in", bool(declared))
        suite.check("spec fixture: verified anchor recorded",
                    any((r.get("anchor") or {}).get("status") == "verified" for r in declared),
                    str([r.get("anchor") for r in declared]))
        unlinked = ledger["omission_ledger"].get("unlinked_declarations", [])
        suite.check("spec fixture: unlinked declaration recorded",
                    any(item["ref_id"] == "S2" for item in unlinked), str(unlinked))
        suite.check("spec fixture: unverified omission anchor flagged",
                    any((item.get("anchor") or {}).get("status") == "not_found" for item in unlinked),
                    str([item.get("anchor") for item in unlinked]))
        suite.check("spec fixture: unlinked declaration reaches manual review",
                    any(row["kind"] == "unlinked_declaration" for row in ledger["manual_review"]),
                    str([row["kind"] for row in ledger["manual_review"]]))
        ev = run([PY, "-B", str(EVIDENCE), "--case", str(case_path), "--ledger", str(out),
                  "--report", str(fixtures / "spec-ev.json"), "--json-only"])
        suite.check("spec fixture: evidence check exit 0", ev.returncode == 0)
        suite.check("spec fixture: evidence check reports the missing quote",
                    load(fixtures / "spec-ev.json")["counters"]["anchors_not_found"] >= 1,
                    str(load(fixtures / "spec-ev.json")["counters"]))

        # ---- 8 advisory layer: unusable inputs never block any entry point
        for label, content in (("empty", ""), ("garbage", "not json at all"),
                               ("stub", '{"case_id": "X"}'), ("list", '[1, 2, 3]')):
            bad = fixtures / f"{label}.json"
            bad.write_text(content, encoding="utf-8")
            for script, extra in ((LEDGER, ["--case", str(bad), "--out", str(fixtures / f"{label}-l.json")]),
                                  (RESULT_CHECK, ["--result", str(bad), "--report",
                                                  str(fixtures / f"{label}-c.json")]),
                                  (PLAN, ["--case", str(bad), "--out", str(fixtures / f"{label}-p.json")]),
                                  (AB, ["--case", str(bad), "--skill-result", str(bad),
                                        "--baseline-result", str(bad), "--out",
                                        str(fixtures / f"{label}-a.json")]),
                                  (EVIDENCE, ["--case", str(bad), "--ledger", str(bad),
                                              "--report", str(fixtures / f"{label}-e.json")])):
                proc = run([PY, "-B", str(script)] + extra)
                suite.check(f"{script.name}: never blocks on {label} input", proc.returncode == 0,
                            f"exit {proc.returncode}: {proc.stderr.strip()[-120:]}")

    # ---- 9 packaging limits visible to the suite (full audit lives in tests/)
    files = sorted(p for p in ROOT.rglob("*") if p.is_file()
                   and "__pycache__" not in p.parts and p.suffix != ".pyc")
    total = sum(p.stat().st_size for p in files)
    suite.check("package ≤ 50 files", len(files) <= 50, str(len(files)))
    suite.check("package ≤ 2,000,000 bytes", total <= 2_000_000, str(total))
    suite.check("no file > 500,000 bytes", all(p.stat().st_size <= 500_000 for p in files),
                str(max((p.stat().st_size for p in files), default=0)))
    suite.check("no symlinks", not any(p.is_symlink() for p in ROOT.rglob("*")))
    suite.check("no forbidden resource suffixes",
                not any(p.suffix.lower() in (".jsonl", ".ndjson", ".sha256") for p in files))

    payload = {"schema": "search-coverage-self-test/v1",
               "self_test": "PASS" if not suite.failed else "FAIL",
               "passed": suite.passed, "total": len(suite.checks),
               "failures": suite.failed}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif not args.quiet:
        print(f"{payload['self_test']}  {suite.passed}/{len(suite.checks)} checks")
        for item in suite.failed:
            print(f"  FAIL {item['check']} — {item['detail']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
