#!/usr/bin/env python3
"""Advisory read-back of a search result against the published rules.

Checks the *result* (and, when supplied, the ledger it was built from) for the
failure modes the challenge statement names: mixed/unnormalised numbers, an
unstated family rule, a repost page used as a registry basis, a query claimed to
have run, missing authorization grades, evidence-free candidates, and a
contract that lost its fields.

Every code path exits 0.  `verdict` is only `clean` or `review`; `review` means
"re-check against the policy by hand", never "refuse to deliver".

Usage:
  python3 result_check.py --result result.json [--ledger ledger.json] [--case case.json] --report report.json
  python3 result_check.py --result result.json --json-only
  python3 result_check.py --self-check
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import unicodedata

HERE = pathlib.Path(__file__).resolve().parent
DEFAULT_POLICY = HERE.parent / "resources" / "patent-search-policy.json"
SCHEMA = "patent-literature-result-check/v1"

IDENTIFIER_NAME_KEYS = ("identifiers", "identifier_ledger", "patents", "patent_records", "records")
IDENTIFIER_ITEM_KEYS = ("identifier", "normalized", "office", "doc_kind", "kind_code",
                        "number", "publication_number", "grant_number", "patent_number",
                        "fingerprint")
STATUS_NAME_KEYS = ("legal_status", "legalStatus", "status_ledger", "status", "statuses",
                    "legal_status_entries")
STATUS_ITEM_KEYS = ("status", "registry_basis", "source_class", "query_date", "source",
                    "source_name")
FAMILY_NAME_KEYS = ("families", "family_ledger", "family", "patent_families")
FAMILY_ITEM_KEYS = ("member_rule", "simple_members", "extended_members", "members",
                    "exhaustiveness", "simple_family_key")
CANDIDATE_NAME_KEYS = ("candidates", "candidate_ledger", "screened", "search_results",
                       "results")
CANDIDATE_ITEM_KEYS = ("decision", "role", "evidence", "evidence_locators", "rank_key",
                       "relevance", "locator")
QUERY_NAME_KEYS = ("queries", "query_ledger", "query_records", "search_queries")
QUERY_ITEM_KEYS = ("query_id", "syntax", "field_tags", "executed", "concepts")
AUTHORIZATION_NAME_KEYS = ("authorization", "authorization_ledger", "sources", "licences",
                           "licenses")
AUTHORIZATION_ITEM_KEYS = ("grade", "allowed", "forbidden", "degradation", "authorization")

CONTAINER_MARKERS = ("ledger", "_ledger", "simple_families", "extended_families", "member_rule")

MISSING_SECTION_RULES = ("identifiers_missing_section", "status_missing_section",
                         "families_missing_section", "candidates_missing_section",
                         "queries_missing_section", "authorization_missing_section")


def clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def mask(text) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(text))).strip()


def load_json(path):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None


def iter_nodes(node, path=""):
    yield path, node
    if isinstance(node, dict):
        for key in sorted(node):
            yield from iter_nodes(node[key], f"{path}/{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from iter_nodes(value, f"{path}/{index}")


def collect_rows(root, name_keys: tuple, item_keys: tuple):
    """Prefer a list of entry dicts, then a ledger-shaped container, then leaf dicts."""
    lower_names = tuple(str(k).lower() for k in name_keys)
    list_match, nested_match, leaf_hits = None, None, []
    for path, node in iter_nodes(root, ""):
        if not isinstance(node, dict):
            continue
        for key in sorted(node):
            if key.lower() not in lower_names:
                continue
            value = node[key]
            here = (path + "/" + key) if path else key
            if isinstance(value, list):
                rows = [v for v in value if isinstance(v, dict)]
                if rows and any(any(k in v for k in item_keys) for v in rows) and list_match is None:
                    list_match = (rows, here)
            elif isinstance(value, dict):
                nested = []
                for sub_key in sorted(value):
                    sub = value[sub_key]
                    if isinstance(sub, list):
                        nested.extend(v for v in sub if isinstance(v, dict))
                if nested and any(any(k in v for k in item_keys) for v in nested):
                    if nested_match is None:
                        nested_match = (nested, here)
                elif any(k in value for k in item_keys):
                    leaf_hits.append((value, here))
    if list_match:
        return list_match
    if nested_match:
        return nested_match
    if leaf_hits:
        return ([value for value, _ in leaf_hits], leaf_hits[0][1])
    return [], None


def looks_repost(text: str) -> bool:
    lowered = mask(text).lower()
    return any(token in lowered for token in ("repost", "mirror", "aggregat", "third-party",
                                              "blog", "转载", "聚合", "二手", "scrape"))


def check_result(result, ledger, case, policy):
    counts = {name: 0 for name in (
        "missing_case_id", "missing_contract_field", "coverage_gap",
        "identifiers_missing_section", "unnormalized_identifier",
        "status_missing_section", "status_without_source", "status_without_query_date",
        "status_repost_as_registry", "status_unknown_without_flag",
        "families_missing_section", "family_without_member_rule", "family_without_exhaustiveness",
        "family_simple_extended_unstated",
        "candidates_missing_section", "candidate_without_evidence", "candidate_decision_invalid",
        "queries_missing_section", "query_executed_falsely", "query_without_field_tags",
        "authorization_missing_section", "source_without_grade",
        "claim_versions_missing_locator", "ocr_boundary_missing", "five_questions_missing")}
    findings = []

    def fire(name, detail):
        counts[name] += 1
        findings.append({"rule": name, "detail": detail})

    # ---- contract
    contract = (case or {}).get("output_contract") or (case or {}).get("outputContract") or {}
    required = []
    if isinstance(contract, dict):
        required = [str(n) for n in (contract.get("required") or [])]
        if not required and isinstance(contract.get("properties"), dict):
            required = [str(n) for n in sorted(contract["properties"])]
    elif isinstance(contract, list):
        required = [str(n) for n in contract]
    if required:
        for name in required:
            if name not in result:
                fire("missing_contract_field", f"result lacks required contract field {name!r}")
    case_id = (case or {}).get("case_id")
    if case_id is not None and str(result.get("case_id")) != str(case_id):
        fire("missing_case_id", f"case_id {result.get('case_id')!r} != case {case_id!r}")

    coverage = None
    for path, node in iter_nodes(result, ""):
        if path.endswith("/coverage") and isinstance(node, dict):
            coverage = node
            break
    if coverage and isinstance(coverage.get("facets"), list):
        for facet in coverage["facets"]:
            if isinstance(facet, dict) and facet.get("present") is False:
                fire("coverage_gap", f"facet {facet.get('facet')} not present")
    elif coverage is None:
        fire("coverage_gap", "result has no coverage block listing the required facets")

    # ---- identifiers
    source = ledger or result
    id_rows, id_path = collect_rows(source, IDENTIFIER_NAME_KEYS, IDENTIFIER_ITEM_KEYS)
    if not id_rows:
        fire("identifiers_missing_section", "no identifier rows found")
    for row in id_rows:
        ident = row.get("identifier") if isinstance(row.get("identifier"), dict) else None
        has_number = any(row.get(k) for k in ("number", "publication_number", "grant_number",
                                              "patent_number", "raw"))
        row_normalized = bool(row.get("normalized") or row.get("fingerprint"))
        if ident is not None:
            if not ident.get("normalized") and ident.get("format") in ("unparsable", "suspect") \
                    and not any(str(i).startswith(("office_unknown", "doc_kind_unknown"))
                                for i in ident.get("issues", [])):
                fire("unnormalized_identifier",
                     f"{row.get('record_id')}: {ident.get('issues')} (kept as suspect, needs confirmation)")
        elif has_number and not row_normalized:
            fire("unnormalized_identifier", f"{row.get('record_id')}: raw number without normalisation")

    # ---- legal status
    status_rows, _ = collect_rows(source, STATUS_NAME_KEYS, STATUS_ITEM_KEYS)
    status_rows = [row for row in status_rows if "status" in row or "registry_basis" in row]
    # attach the enclosing record identity to status rows that carry a legal-status dict
    for path, node in iter_nodes(source, ""):
        if not isinstance(node, dict):
            continue
        for key in ("legal_status", "legalStatus"):
            value = node.get(key)
            if isinstance(value, dict):
                for row in status_rows:
                    if row is value:
                        row.setdefault("record_id", node.get("record_id") or node.get("id"))
                        row.setdefault("query_date", node.get("query_date"))
    if not status_rows:
        # fall back to any record that declares a legal-status field inline
        for path, node in iter_nodes(source, ""):
            if not isinstance(node, dict):
                continue
            key = "legal_status" if "legal_status" in node else (
                "legalStatus" if "legalStatus" in node else None)
            if key is None:
                continue
            value = node[key]
            if isinstance(value, dict):
                row = dict(value)
                row.setdefault("source", node.get("source"))
                row.setdefault("source_name", node.get("source"))
                row.setdefault("query_date", node.get("query_date"))
                row.setdefault("record_id", node.get("record_id") or node.get("id"))
            else:
                row = {"status": value, "source": node.get("source"),
                       "source_name": node.get("source"), "query_date": node.get("query_date"),
                       "record_id": node.get("record_id") or node.get("id"),
                       "registry_basis": False}
            status_rows.append(row)
        status_rows = [row for row in status_rows if "status" in row or "registry_basis" in row]
    if not status_rows:
        fire("status_missing_section", "no legal-status rows found")
    for row in status_rows:
        status_text = mask(row.get("status") or "")
        src = mask(row.get("source_name") or row.get("source") or "")
        has_class = bool(row.get("source_class"))
        registry_basis = bool(row.get("registry_basis"))
        if status_text and status_text.lower() != "unknown" and not src and not row.get("basis"):
            fire("status_without_source", f"{row.get('record_id')}: status {status_text} without source")
        if not row.get("query_date") and not row.get("as_of"):
            fire("status_without_query_date", f"{row.get('record_id')}: status row without query_date")
        if registry_basis and (has_class and str(row.get("source_class")) in
                               ("repost_page", "supplied_record", "unsourced")):
            fire("status_repost_as_registry",
                 f"{row.get('record_id')}: {row.get('source_class')} used as registry basis")
        elif not has_class and registry_basis is False and src and looks_repost(src) \
                and status_text and status_text.lower() != "unknown":
            fire("status_repost_as_registry",
                 f"{row.get('record_id')}: repost-like source {src!r} carries status {status_text}")
        elif not has_class and src and looks_repost(src) and status_text.lower() != "unknown" \
                and not row.get("registry_check_required"):
            fire("status_repost_as_registry",
                 f"{row.get('record_id')}: repost-like source {src!r} without a registry-check flag")
        if status_text.lower() == "unknown":
            if row.get("registry_check_required") is False:
                fire("status_unknown_without_flag",
                     f"{row.get('record_id')}: unknown status without registry_check_required")

    # ---- families
    family_rows, family_path = collect_rows(source, FAMILY_NAME_KEYS, FAMILY_ITEM_KEYS)
    member_rule_text = ""
    for path, node in iter_nodes(source, ""):
        if path.endswith("/member_rule") and isinstance(node, (str, dict)):
            member_rule_text = json.dumps(node, ensure_ascii=False)
        if isinstance(node, dict) and "member_rule" in node and not member_rule_text:
            member_rule_text = json.dumps(node["member_rule"], ensure_ascii=False)
    if family_path:
        container = source.get("family_ledger") if isinstance(source.get("family_ledger"), dict) else None
        if container is None:
            for path, node in iter_nodes(source, ""):
                if path.endswith("/family_ledger") and isinstance(node, dict):
                    container = node
                    break
        if isinstance(container, dict) and "member_rule" in container:
            member_rule_text = json.dumps(container["member_rule"], ensure_ascii=False)
    if not family_rows:
        fire("families_missing_section", "no family rows found")
    if not member_rule_text:
        fire("family_without_member_rule",
             "no member_rule / simple-vs-extended rule published in the result")
    elif not ("simple" in member_rule_text.lower() and "extende" in member_rule_text.lower()):
        fire("family_simple_extended_unstated",
             "member rule does not state both simple and extended members")
    if family_rows and not any("exhaustiveness" in row for row in family_rows) \
            and "observed_only" not in json.dumps(source, ensure_ascii=False):
        fire("family_without_exhaustiveness", "no exhaustiveness (observed_only) declared")

    # ---- candidates
    candidate_rows, _ = collect_rows(source, CANDIDATE_NAME_KEYS, CANDIDATE_ITEM_KEYS)
    candidate_rows = [row for row in candidate_rows
                      if any(k in row for k in ("decision", "role", "relevance"))]
    if not candidate_rows:
        fire("candidates_missing_section", "no screened candidate rows found")
    decisions = set(policy.get("decision_levels", ["include", "pending", "exclude"]))
    for row in candidate_rows:
        if row.get("decision") and str(row["decision"]) not in decisions:
            fire("candidate_decision_invalid", f"{row.get('candidate_id')}: decision {row['decision']!r}")
        locators = row.get("evidence_locators") or row.get("evidence") or row.get("locator") \
            or row.get("source_locator")
        if not locators:
            fire("candidate_without_evidence", f"{row.get('candidate_id') or row.get('record_id')}: no evidence locator")

    # ---- queries
    query_rows, _ = collect_rows(source, QUERY_NAME_KEYS, QUERY_ITEM_KEYS)
    if not query_rows:
        fire("queries_missing_section", "no query records found")
    for row in query_rows:
        if row.get("executed") is True:
            pointer = row.get("results_pointer") or row.get("results")
            if not pointer:
                fire("query_executed_falsely",
                     f"{row.get('query_id')}: executed=true without a results pointer")
        if not (row.get("field_tags") or row.get("syntax") or row.get("query_string")):
            fire("query_without_field_tags", f"{row.get('query_id')}: no field tags or query syntax")

    # ---- authorization
    auth_rows, _ = collect_rows(source, AUTHORIZATION_NAME_KEYS, AUTHORIZATION_ITEM_KEYS)
    if not auth_rows:
        fire("authorization_missing_section", "no authorization/grade rows found")
    grades = set(policy.get("authorization_grades", {}))
    for row in auth_rows:
        grade = mask(row.get("grade") or "")
        if not grade or (grades and grade not in grades):
            fire("source_without_grade", f"{row.get('source_name') or '(unnamed)'}: grade {grade!r}")

    # ---- claim versions / OCR boundaries / five questions (ledger-aware, advisory)
    def first_list(root, key):
        if not isinstance(root, dict):
            return None
        for path, node in iter_nodes(root, ""):
            if isinstance(node, dict) and isinstance(node.get(key), list):
                return node[key]
        return None

    result_body = result.get("result") if isinstance(result, dict) and isinstance(result.get("result"), dict) else None
    if result_body is not None and "claim_versions" in result_body:
        claim_rows = result_body.get("claim_versions") or []
    else:
        claim_source = ledger if isinstance(ledger, dict) else result
        claim_rows = first_list(claim_source, "claim_version_ledger") or first_list(claim_source, "claim_versions")
    for row in claim_rows or []:
        if not isinstance(row, dict):
            continue
        if not (row.get("source_locator") or row.get("locator")):
            fire("claim_versions_missing_locator",
                 f"{row.get('claim_id') or row.get('record_id')}: claim version without source_locator")

    ocr_source = ledger if isinstance(ledger, dict) else result
    if result_body is not None:
        ocr_rows = result_body.get("ocr_boundaries") or []
    else:
        ocr_rows = first_list(ocr_source, "ocr_boundary_ledger") or first_list(ocr_source, "ocr_boundaries")
    materials = (ledger or {}).get("materials") if isinstance(ledger, dict) else None
    if isinstance(materials, list):
        ocr_materials = [m for m in materials if isinstance(m, dict) and (
            m.get("kind") == "pdf_facsimile" or m.get("extraction_quality") == "ocr")]
        if ocr_materials:
            retained = [row for row in (ocr_rows or [])
                        if isinstance(row, dict) and row.get("boundary_retained") is True]
            if len(retained) < len(ocr_materials) and len(ocr_rows or []) < len(ocr_materials):
                fire("ocr_boundary_missing",
                     f"{len(ocr_materials)} OCR/PDF material(s) but {len(ocr_rows or [])} OCR boundary row(s)")
        for row in ocr_rows or []:
            if isinstance(row, dict) and row.get("merged_ocr_boundary") is True \
                    and row.get("boundary_retained") is not True:
                fire("ocr_boundary_missing",
                     f"{row.get('path')}: merged OCR boundary not retained")

    if result_body is not None:
        questions = result_body.get("five_questions")
    else:
        questions = first_list(ocr_source, "five_questions")
    if isinstance(ledger, dict) and ledger.get("records"):
        answered = [q for q in (questions or [])
                    if isinstance(q, dict) and str(q.get("answer") or "").strip()]
        if len(answered) < 5:
            fire("five_questions_missing",
                 f"only {len(answered)}/5 of the five questions have an answer")

    # ---- published scoring shape (rule-compliance, not an official score)
    subs = policy.get("thresholds", {}).get("effectiveness_subweights",
                                            {"task_completion": 15, "correctness": 15,
                                             "completeness": 5, "verifiability": 5})
    facet_total = len(policy.get("required_facets") or []) or 1
    covered = 0
    if coverage and isinstance(coverage.get("facets"), list):
        covered = sum(1 for f in coverage["facets"] if isinstance(f, dict) and f.get("present"))
    missing_sections = sum(1 for rule in MISSING_SECTION_RULES if counts[rule])
    contract_ok = not (counts["missing_contract_field"] or counts["missing_case_id"])
    present_units = (6 - missing_sections) + (1 if contract_ok else 0)
    task_completion = subs["task_completion"] * clamp(present_units / 7.0)

    rows_committed = max(1, len(id_rows) + len(status_rows))
    correctness_defects = (counts["status_repost_as_registry"] + counts["status_without_source"]
                           + counts["unnormalized_identifier"] + counts["query_executed_falsely"])
    correctness = subs["correctness"] * clamp(1 - correctness_defects / rows_committed)

    completeness = subs["completeness"] * (covered / facet_total)

    provenance_rows = max(1, len(candidate_rows) + len(family_rows) + len(status_rows))
    verifiability_defects = (counts["candidate_without_evidence"] + counts["family_without_member_rule"]
                             + counts["family_without_exhaustiveness"]
                             + counts["status_without_query_date"]
                             + counts["claim_versions_missing_locator"]
                             + counts["ocr_boundary_missing"]
                             + counts["five_questions_missing"])
    verifiability = subs["verifiability"] * clamp(1 - verifiability_defects / provenance_rows)
    total = round(task_completion + correctness + completeness + verifiability, 2)

    verdict = "clean" if not any(counts.values()) else "review"
    report = {
        "schema": SCHEMA,
        "case_id": (case or {}).get("case_id") or result.get("case_id"),
        "verdict": verdict,
        "counts": counts,
        "effectiveness_shaped": {
            "task_completion": round(task_completion, 2),
            "correctness": round(correctness, 2),
            "completeness": round(completeness, 2),
            "verifiability": round(verifiability, 2),
            "effectiveness_total": total,
            "subweights": subs,
            "note": "按题面「实际效果 40 分」的四个子项形状计算，衡量的是公开规则的可执行性，不是官方成绩",
        },
        "coverage": {"covered_facets": covered, "facet_total": facet_total,
                     "ratio": round(covered / facet_total, 4)},
        "score_inputs": {
            "contract_ok": contract_ok,
            "missing_sections": missing_sections,
            "present_units_of_7": present_units,
            "rows_committed": rows_committed,
            "correctness_defects": correctness_defects,
            "provenance_rows": provenance_rows,
            "verifiability_defects": verifiability_defects,
            "formula": ("task=15*clamp(present_units/7); correctness=15*clamp(1-defects/rows); "
                        "completeness=5*coverage_ratio; verifiability=5*clamp(1-defects/provenance_rows)"),
        },
        "findings": findings,
        "note": "verdict=review 只是提示：请按 SKILL.md 的规则逐条人工核对后照常交付",
    }
    return report


def self_check(policy) -> int:
    good = {
        "case_id": "SELF-CHECK",
        "result": {
            "identifiers": [{"record_id": "A", "identifier": {"normalized": "US-11234567-B2",
                                                               "format": "canonical"}}],
            "families": {"member_rule": {"simple": "s", "extended": "e"}, "simple_families": [],
                         "extended_families": [{"members": ["A"], "exhaustiveness": "observed_only"}]},
            "legal_status": [{"record_id": "A", "status": "granted", "source_name": "USPTO Patent Center",
                              "source_class": "registry", "registry_basis": True,
                              "query_date": "2026-11-30", "registry_check_required": False}],
            "candidates": [{"candidate_id": "A", "decision": "include", "role": "core_direct",
                            "evidence_locators": ["materials/x.json#patents[0]"]}],
            "queries": [{"query_id": "PQ-01", "field_tags": ["TI"], "executed": False}],
            "authorization": [{"source_name": "corpus", "grade": "green"}],
            "coverage": {"facets": [{"facet": f["facet"], "present": True}
                                    for f in policy.get("required_facets", [])]},
        },
        "status": "success", "evidence": {}, "uncertainties": [], "changes": [],
    }
    naive = {
        "case_id": "SELF-CHECK",
        "result": {"patents": [{"number": "US 2022/0123456 A1 and US 11,456,789 B2",
                                "family": "one US family",
                                "legal_status": "granted",
                                "source": "patent aggregation mirror page"}]},
        "status": "success", "evidence": {}, "uncertainties": [], "changes": [],
    }
    case = {"case_id": "SELF-CHECK",
            "output_contract": {"required": ["case_id", "status", "result", "evidence",
                                             "uncertainties", "changes"]},
            "topics": []}
    clean = check_result(good, None, case, policy)
    dirty = check_result(naive, None, case, policy)
    checks = {
        "clean_verdict": clean["verdict"] == "clean",
        "clean_total_bounded": 0 <= clean["effectiveness_shaped"]["effectiveness_total"] <= 40,
        "naive_not_clean": dirty["verdict"] == "review",
        "naive_missing_sections_flagged": dirty["counts"]["queries_missing_section"] >= 1,
        "naive_repost_flagged": dirty["counts"]["status_repost_as_registry"] >= 1,
        "naive_status_flagged": dirty["counts"]["status_missing_section"] >= 1
                                or dirty["counts"]["status_repost_as_registry"] >= 1,
        "naive_family_rule_flagged": dirty["counts"]["family_without_member_rule"] >= 1,
        "never_raises": True,
    }
    print(json.dumps({"schema": SCHEMA, "checks": checks, "all_pass": all(checks.values()),
                      "shaped": {"clean": clean["effectiveness_shaped"]["effectiveness_total"],
                                 "naive": dirty["effectiveness_shaped"]["effectiveness_total"]}},
                     ensure_ascii=False, indent=2))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--result")
    parser.add_argument("--ledger")
    parser.add_argument("--case")
    parser.add_argument("--policy", default=str(DEFAULT_POLICY))
    parser.add_argument("--report")
    parser.add_argument("--json-only", action="store_true")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args(argv)

    policy = load_json(args.policy) or {}
    if not policy:
        policy = {"schema": "missing", "decision_levels": ["include", "pending", "exclude"],
                  "authorization_grades": {}, "required_facets": [],
                  "thresholds": {"effectiveness_subweights": {"task_completion": 15, "correctness": 15,
                                                               "completeness": 5, "verifiability": 5}}}
        print("policy unreadable; continuing with an empty policy (advisory only)")
    if args.self_check:
        return self_check(policy)
    if not args.result:
        parser.print_help()
        return 0
    result = load_json(args.result)
    if result is None:
        print("result file unreadable; emitting an advisory review with the missing-section findings")
        result = {}
    ledger = load_json(args.ledger) if args.ledger else None
    case = load_json(args.case) if args.case else None
    report = check_result(result, ledger, case, policy)
    if args.report:
        pathlib.Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                             encoding="utf-8")
    if args.json_only:
        print(json.dumps({"verdict": report["verdict"],
                          "effectiveness_shaped": report["effectiveness_shaped"],
                          "counts": report["counts"]}, ensure_ascii=False, indent=2))
    else:
        print(f"verdict: {report['verdict']}   effectiveness_shaped: "
              f"{report['effectiveness_shaped']['effectiveness_total']}/40")
        for name, value in report["counts"].items():
            if value:
                print(f"  {name}: {value}")
        for finding in report["findings"][:40]:
            print(f"  - {finding['rule']}: {finding['detail']}")
        if not report["findings"]:
            print("  (no advisory findings)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
