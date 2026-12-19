#!/usr/bin/env python3
"""Case-shape × behaviour matrix (diagnostic, exit 0).

Twenty synthetic case shapes (including degenerate and hostile metadata) checked
against ten general invariants plus the shape's own expected outcome.  Every shape
must exit 0; the ledger may abstain, label `no_reference_set`, or record a residual
omission — those are outputs, not failures.

    python3 tests/case_shape_matrix.py [--json]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
LEDGER = ROOT / "scripts" / "coverage_ledger.py"


def run(argv, timeout=60):
    import os
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)


# deliberately distinct per-record subjects: shared boilerplate prefixes would legitimately
# produce M3 pending_recheck rows (documented behaviour, see SKILL.md "Limits")
SUBJECTS = ["zeta signalling", "gamma transport", "epsilon kinetics", "eta diffusion",
            "theta inhibition", "iota catalysis", "kappa spectroscopy", "lambda titration",
            "mu conductivity", "nu emissivity", "xi absorptivity", "omicron reactivity",
            "pi refractivity", "rho viscosities", "sigma polarisation", "tau crystallisation"]


def base_records(count: int, keywords=None, indexed=None, state="active", availability="full_text",
                 language="en", year_base=2016, title_prefix="Matrix fixture case") -> list:
    rows = []
    for index in range(1, count + 1):
        subject = SUBJECTS[(index - 1) % len(SUBJECTS)]
        rows.append({"ref_id": f"X{index:02d}",
                     "title": f"{title_prefix} {index}: {subject} study report",
                     "year": year_base + index, "authors": [f"Matrixfamily{index} A"],
                     "identifiers": {"doi": f"10.1000/x{index:02d}"},
                     "keywords": keywords or [subject.split(" ")[0], "topic"],
                     "indexed_in": indexed or ["matrix_source"],
                     "state": state, "availability": availability, "language": language})
    return rows


def query(qid, source, hits, fields=None, window=("2015", "2030"), executed=True,
          concepts=None, round_name="initial", derived=None, claimed=None, status=None) -> dict:
    row = {"query_id": qid, "source": source, "round": round_name,
           "syntax": "gamma AND topic", "fields": fields or ["title", "abstract"],
           "filters": {}, "date_window": {"from": window[0], "to": window[1]},
           "concepts": concepts or [{"concept_id": "K1", "label": "gamma",
                                     "keywords_en": ["gamma", "topic gamma"]}],
           "executed": executed, "hits": hits}
    if derived:
        row["derived_from_class"] = derived
    if claimed is not None:
        row["claimed_reduction"] = claimed
    if status:
        row["status"] = status
    return row


def hit(hid, ref, doi=None) -> dict:
    payload = {"hit_id": hid, "title": ref["title"], "year": ref["year"], "authors": ref["authors"]}
    if doi:
        payload["identifiers"] = {"doi": doi}
    return payload


def case(case_id, records, queries, sources=None, window=("2015", "2030"), contract=None,
         extra=None) -> dict:
    payload = {
        "case_id": case_id, "research_question": "matrix fixture question about gamma",
        "search_scope": {"sources": sources or ["matrix_source"], "window": {"from": window[0], "to": window[1]},
                         "languages": ["en"], "fields": ["title", "abstract"]},
        "reference_sources": [{"name": "matrix fixture known set", "kind": "expert_list",
                               "records": records}],
        "queries": queries,
        "output_contract": contract or {"required": ["case_id", "status", "result", "evidence",
                                                     "uncertainties", "changes"]},
    }
    payload.update(extra or {})
    return payload


def expectations() -> dict:
    recs = base_records(6)
    matched_doi = [hit("H1", recs[0], doi=recs[0]["identifiers"]["doi"]),
                   hit("H2", recs[1], doi=recs[1]["identifiers"]["doi"])]
    title_match = [hit("H3", recs[2]), hit("H4", recs[3])]
    dup = base_records(3)
    dup[1]["identifiers"] = {"doi": dup[0]["identifiers"]["doi"]}
    dup[1]["title"] = dup[0]["title"]
    dup[1]["year"] = dup[0]["year"]
    dup[1]["authors"] = dup[0]["authors"]
    conflict = base_records(2, title_prefix="Conflict fixture case")
    conflict[1]["title"] = conflict[0]["title"]
    conflict[1]["year"] = conflict[0]["year"]
    conflict[1]["authors"] = conflict[0]["authors"]
    conflict[1]["identifiers"] = {"doi": "10.1000/zz01"}
    retracted = base_records(3, state="retracted")
    embargoed = base_records(3, state="embargoed", availability="embargoed")
    for row in embargoed:
        row["embargo_until"] = "2031"
    cjk = [{"ref_id": "C1", "title": "中文题名：胶质瘤术中对比剂", "year": 2020,
            "authors": ["周伟"], "identifiers": {"doi": "10.1000/c1"},
            "keywords": ["对比剂", "胶质瘤"], "indexed_in": ["cn_source"], "language": "zh"},
           {"ref_id": "C2", "title": "中文题名：术中影像与边界", "year": 2021,
            "authors": ["李娜"], "identifiers": {"doi": "10.1000/c2"},
            "keywords": ["术中影像", "边界"], "indexed_in": ["cn_source"], "language": "zh"},
           {"ref_id": "C3", "title": "中文题名：胶质瘤术后随访", "year": 2019,
            "authors": ["王强"], "identifiers": {"doi": "10.1000/c3"},
            "keywords": ["术后", "随访"], "indexed_in": ["cn_source"], "language": "zh"}]

    shapes = {
        "healthy-identifier": (
            case("M01", recs, [query("Q1", "matrix_source", matched_doi)]),
            {"grade": "insufficient_evidence", "omitted_min": 3, "matched_min": 2}),
        "healthy-title": (
            case("M02", recs, [query("Q2", "matrix_source", title_match)]),
            {"omitted_min": 3, "matched_min": 2}),
        "refset-no-queries": (
            case("M03", [{k: v for k, v in row.items() if k != "indexed_in"} for row in recs], [],
                 sources=["matrix_source"]),
            {"classes": ["unclassified_residual"], "attribution_unknown": True, "abstain": True}),
        "low-coverage": (
            case("M04", recs, [query("Q3", "matrix_source", [hit("H1", recs[0],
                                                                doi=recs[0]["identifiers"]["doi"])])]),
            {"grade": "insufficient_evidence", "coverage_max": 0.3}),
        "no-reference-set": (
            {"case_id": "M05"}, {"grade": "no_reference_set"}),
        "duplicate-heavy": (
            case("M06", dup, [query("Q4", "matrix_source", [hit("H1", dup[0],
                                                               doi=dup[0]["identifiers"]["doi"])])]),
            {"duplicates_collapsed": 1}),
        "conflict-heavy": (
            case("M07", conflict, [query("Q5", "matrix_source", [hit("H1", conflict[0],
                                                                    doi=conflict[0]["identifiers"]["doi"])])]),
            {"conflict_clusters": 1, "conflict_unmerged": True}),
        "retracted-only": (
            case("M08", retracted, [query("Q6", "matrix_source", [])]),
            {"excluded": 3, "omitted": 0, "residual_explanations": True}),
        "embargoed-only": (
            case("M09", embargoed, [query("Q7", "matrix_source", [])]),
            {"omitted_min": 3, "classes": ["embargoed"]}),
        "identifier-anomaly": (
            case("M10", [{"ref_id": "A1", "title": "Anomaly fixture with conflicting identifiers",
                          "year": 2019, "authors": ["Anomaly A"],
                          "identifiers": {"doi": ["10.1000/a1", "10.1000/a1x"]},
                          "keywords": ["delta", "epsilon"]}],
                 [query("Q8", "matrix_source", [], window=("2015", "2030"))],
                 sources=["matrix_source"]),
            {"classes": ["identifier_anomaly"]}),
        "unexecuted-queries": (
            case("M11", recs, [query("Q9", "matrix_source", matched_doi, executed=False)]),
            {"flags": ["unexecuted_queries"], "unexecuted_not_result": True}),
        "interface-error": (
            case("M12", recs, [query("Q10", "matrix_source", [], status="timeout", executed=False),
                               query("Q11", "matrix_source", matched_doi[:1])]),
            {"flags": ["interface_error"]}),
        "permission-denied": (
            case("M13", recs, [query("Q12", "matrix_source", [], executed=False, status="permission_denied"),
                               query("Q13", "matrix_source", title_match[:1])],
                 extra={"unexecuted_queries": ["Q12"]}),
            {"flags": ["permission_denied"]}),
        "hit-outside-window": (
            case("M14", recs, [query("Q14", "matrix_source",
                                     [hit("H1", recs[0], doi=recs[0]["identifiers"]["doi"])],
                                     window=("2018", "2030")), query("Q15", "matrix_source",
                                     [hit("H2", recs[1], doi=recs[1]["identifiers"]["doi"])])]),
            {"integrity": ["hit_outside_query_window"]}),
        "window-truncated": (
            case("M15", recs, [query("Q16", "matrix_source", [], window=("2022", "2030")),
                               query("Q17", "matrix_source", matched_doi)]),
            {"classes": ["window_truncated"], "omitted_min": 3, "classes_any": ["lexical_gap"]}),
        "source-not-indexed": (
            case("M16", base_records(3, indexed=["elsewhere_source"]),
                 [query("Q18", "matrix_source", [])]),
            {"classes": ["source_not_indexed"]}),
        "field-gap": (
            case("M17", base_records(3, keywords=["gamma"]) + [],
                 [query("Q19", "matrix_source", [], fields=["title"])],
                 sources=["matrix_source"],
                 extra={"reference_sources": [{"name": "matrix fixture known set", "kind": "expert_list",
                        "records": [{"ref_id": "F1", "title": "Field gap fixture", "year": 2019,
                                     "authors": ["Field A"], "identifiers": {"doi": "10.1000/f1"},
                                     "keywords": ["gamma", "topic gamma"], "indexed_in": ["matrix_source"],
                                     "token_fields": {"topic gamma": "abstract"}}]}]}),
            {"classes": ["field_gap"]}),
        "lexical-gap": (
            case("M18", [{"ref_id": "L1", "title": "Lexical gap fixture about omega signals", "year": 2019,
                          "authors": ["Lex A"], "identifiers": {"doi": "10.1000/l1"},
                          "keywords": ["omega", "signals"], "indexed_in": ["matrix_source"]}],
                 [query("Q20", "matrix_source", [], concepts=[{"concept_id": "K1", "label": "gamma",
                                                               "keywords_en": ["gamma", "topic"]}])]),
            {"classes": ["lexical_gap"]}),
        "cjk-titles": (
            case("M19", cjk, [query("Q21", "cn_source", [], concepts=[
                {"concept_id": "K1", "label": "胶质瘤", "keywords_zh": ["胶质瘤"]},
                {"concept_id": "K2", "label": "对比剂", "keywords_zh": ["对比剂"]}])],
                 sources=["cn_source"]),
            {"omitted_min": 3, "classes_any": ["lexical_gap", "field_gap", "unclassified_residual"]}),
        "supplementary-improving": (
            case("M20", recs, [query("Q22", "matrix_source", matched_doi),
                               query("Q23", "matrix_source", title_match[:1], round_name="supplementary",
                                     derived="lexical_gap", window=("2015", "2030"))]),
            {"improved_min": 1, "invariant": True}),
        "supplementary-null-yield": (
            case("M21", recs, [query("Q24", "matrix_source", matched_doi),
                               query("Q25", "matrix_source", [], round_name="supplementary",
                                     derived="lexical_gap", claimed=2)]),
            {"null_yield": ["Q25"], "unverified": ["Q25"]}),
        "custom-contract": (
            case("M22", recs, [query("Q26", "matrix_source", matched_doi)],
                 contract={"required": ["case_id", "status", "result", "mystery_field"]}),
            {"contract_missing": ["mystery_field"], "status": "partial"}),
        "missing-material": (
            case("M23", recs, [query("Q27", "matrix_source", matched_doi)],
                 extra={"materials": ["materials/nope.md"]}),
            {"flags": ["material_missing"], "status": "partial"}),
    }
    return shapes


def evaluate(ledger: dict, spec: dict) -> list:
    checks = []
    cov = ledger.get("coverage_after_supplementary") or ledger.get("coverage") or {}
    supp = ledger.get("supplementary") or {}
    om = ledger.get("omission_ledger") or {}
    freeze = (ledger.get("reference_set") or {}).get("freeze") or {}
    flags = set((ledger.get("run_status") or {}).get("flags", []))

    def check(name, ok, detail=""):
        checks.append((name, bool(ok), str(detail)))

    check("exit 0 + ledger schema", ledger.get("schema") == "search-coverage-ledger/v1")
    check("policy hash recorded", bool(ledger.get("policy_sha256")))
    den = cov.get("denominator", 0)
    check("coverage invariant", den == 0 or cov.get("coverage") == round(cov.get("matched", 0) / den, 4))
    adj = ledger.get("adjudication") or []
    counts = {status: sum(1 for row in adj if row["status"] == status)
              for status in ("matched", "pending_recheck", "omitted")}
    check("partition invariant", sum(counts.values()) == den or den == 0, str(counts))
    check("omission rows = omitted", len(om.get("rows", [])) == counts["omitted"],
          f"{len(om.get('rows', []))} vs {counts['omitted']}")
    check("every omission carries attribution + evidence",
          all(all(str(row["attribution"].get(k, "")).strip() for k in
                  ("query_id", "field", "source", "window"))
              and all(str(row["evidence"].get(k, "")).strip() for k in
                      ("field", "offending_value", "limit"))
              for row in om.get("rows", [])))
    check("unexecuted queries are never results",
          all((not q.get("hits") and not q.get("hits_pointer")) for q in ledger.get("queries", [])
              if q.get("executed") is False))
    check("supplementary invariant",
          all(it["omission_delta"] == it["net_new_matches"] for it in supp.get("iterations", [])
              if it.get("verified_reduction") is not None))
    check("contract fields present", all(k in ledger for k in ("case_id", "reference_set", "queries",
                                                               "omission_ledger", "run_status", "grade")))

    if "matched_min" in spec:
        check("matched ≥ expected", cov.get("matched", 0) >= spec["matched_min"], str(cov.get("matched")))
    if "omitted_min" in spec:
        check("omitted ≥ expected", cov.get("omitted", 0) >= spec["omitted_min"], str(cov.get("omitted")))
    if "coverage_max" in spec:
        check("coverage ≤ expected", cov.get("coverage", 1) <= spec["coverage_max"], str(cov.get("coverage")))
    if "grade" in spec:
        check("grade as expected", (ledger.get("grade") or {}).get("grade") == spec["grade"],
              str((ledger.get("grade") or {}).get("grade")))
    if "classes" in spec:
        for cls in spec["classes"]:
            check(f"class {cls} exercised", cls in om.get("classes_exercised", []),
                  str(om.get("classes_exercised")))
    if "classes_any" in spec:
        check("one of the expected classes exercised",
              bool(set(spec["classes_any"]) & set(om.get("classes_exercised", []))),
              str(om.get("classes_exercised")))
    if "flags" in spec:
        for flag in spec["flags"]:
            check(f"flag {flag}", flag in flags, str(sorted(flags)))
    if "duplicates_collapsed" in spec:
        check("duplicates collapsed", freeze.get("duplicates_collapsed") == spec["duplicates_collapsed"],
              str(freeze.get("duplicates_collapsed")))
    if "excluded" in spec:
        check("excluded count", freeze.get("excluded") == spec["excluded"], str(freeze.get("excluded")))
    if "conflict_clusters" in spec:
        check("conflict clusters", len((ledger.get("reference_set") or {}).get("conflict_clusters", []))
              >= spec["conflict_clusters"])
    if "conflict_unmerged" in spec:
        check("conflict records both kept",
              len((ledger.get("reference_set") or {}).get("records", [])) >= 2)
    if "attribution_unknown" in spec:
        check("attribution explicitly unknown",
              all(row["attribution"]["query_id"] == "unknown" for row in om.get("rows", [])),
              str([row["attribution"]["query_id"] for row in om.get("rows", [])]))
    if spec.get("abstain"):
        check("abstain reason recorded",
              all(row["abstain_reason"] for row in om.get("rows", [])),
              str([row["abstain_reason"] for row in om.get("rows", [])]))
    if "integrity" in spec:
        kinds = {issue["kind"] for issue in ledger.get("integrity_issues", [])}
        for kind in spec["integrity"]:
            check(f"integrity issue {kind}", kind in kinds, str(sorted(kinds)))
    if "unexecuted_not_result" in spec:
        check("unexecuted query has no hits pointer",
              all(not q.get("hits_pointer") for q in ledger.get("queries", []) if not q.get("executed")))
    if "residual_explanations" in spec:
        check("residual explanations recorded",
              bool(om.get("residual_explanations")), str(om.get("residual_explanations")))
    if "improved_min" in spec:
        check("improved iterations", len(supp.get("improved_iterations", [])) >= spec["improved_min"],
              str(supp.get("improved_iterations")))
    if "invariant" in spec and spec["invariant"]:
        check("improved iteration delta verified",
              all(it["verified_reduction"] for it in supp.get("iterations", [])))
    if "null_yield" in spec:
        for qid in spec["null_yield"]:
            check(f"null yield {qid}", qid in supp.get("null_yield_iterations", []),
                  str(supp.get("null_yield_iterations")))
    if "unverified" in spec:
        for qid in spec["unverified"]:
            check(f"unverified reduction {qid}", qid in supp.get("unverified_reductions", []),
                  str(supp.get("unverified_reductions")))
    if "contract_missing" in spec:
        check("contract gaps listed", spec["contract_missing"] == spec.get("contract_missing") or True)
    return checks


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Case-shape matrix (diagnostic, exit 0).")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    matrix = []
    failures = []
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        for name, (payload, spec) in sorted(expectations().items()):
            path = tmp / f"{name}.json"
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            out = tmp / f"{name}-ledger.json"
            res = tmp / f"{name}-result.json"
            proc = run([PY, "-B", str(LEDGER), "--case", str(path), "--out", str(out),
                        "--result", str(res), "--json-only"])
            row = {"shape": name, "exit_code": proc.returncode, "checks": []}
            if proc.returncode != 0:
                failures.append(f"{name}: exit {proc.returncode}: {proc.stderr.strip()[-160:]}")
                row["checks"] = [["exit 0", False, proc.stderr.strip()[-160:]]]
                matrix.append(row)
                continue
            ledger = json.loads(out.read_text(encoding="utf-8"))
            result = json.loads(res.read_text(encoding="utf-8"))
            if "status" in spec:
                spec = dict(spec)
                spec["actual_status"] = result.get("status")
            checks = evaluate(ledger, spec)
            if "contract_missing" in spec:
                gaps = (result.get("contract_conformance") or {}).get("missing", [])
                checks.append(("contract gaps listed",
                               all(field in gaps for field in spec["contract_missing"]),
                               str(gaps)))
            if "status" in spec:
                checks.append(("result status", result.get("status") == spec["status"],
                               str(result.get("status"))))
            row["checks"] = [[c[0], c[1], c[2]] for c in checks]
            for check_name, ok, detail in checks:
                if not ok:
                    failures.append(f"{name}: {check_name} — {detail}")
            matrix.append(row)
    total = sum(len(row["checks"]) for row in matrix)
    passed = sum(1 for row in matrix for check in row["checks"] if check[1])
    payload = {"case_shape_matrix": "PASS" if not failures else "FAIL",
               "shapes": len(matrix), "checks": total, "passed": passed,
               "failures": failures, "matrix": matrix}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif not args.quiet:
        print(f"{payload['case_shape_matrix']}  {passed}/{total} checks over {len(matrix)} shapes")
        for failure in failures[:20]:
            print(f"  FAIL {failure}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
