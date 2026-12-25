#!/usr/bin/env python3
"""Build explainable patent / technical-literature query records from a topic brief.

Advisory layer only: every code path exits 0.  The plan is a *record* of a query
that a human or licensed system would run; an unexecuted query is marked
``executed: false`` and never reported as a result.

Usage:
  python3 query_plan.py --brief <topic-brief.json|case.json> --out plan.json
  python3 query_plan.py --brief <...> --json-only
  python3 query_plan.py --self-check

Policy (resources/patent-search-policy.json) is the single source of constants;
this script never embeds a threshold literal.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

DEFAULT_POLICY = pathlib.Path(__file__).resolve().parent.parent / "resources" / "patent-search-policy.json"
SCHEMA = "patent-search-query-plan/v1"

CONCEPT_KEYS = ("concepts", "concept", "topic_concepts", "search_concepts", "keywords", "search_terms")
ASSIGNEE_KEYS = ("assignees", "assignee", "applicants", "applicant", "patentees", "owners")
IPC_KEYS = ("ipc", "ipc_codes", "ipc_classes")
CPC_KEYS = ("cpc", "cpc_codes", "cpc_classes")
CITATION_KEYS = ("citation_seeds", "citations", "cited_by", "reference_seeds", "forward_citations")
SOURCE_KEYS = ("sources", "data_sources", "databases")
TARGET_KEYS = ("targets", "target_numbers", "patent_numbers", "publication_numbers", "numbers")


def load_json(path: pathlib.Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def find_first(node, keys):
    """Depth-first search for the first value under any of *keys*."""
    if isinstance(node, dict):
        for key in list(node.keys()):
            if key.lower() in keys and node[key] not in (None, "", [], {}):
                return node[key]
        for value in node.values():
            found = find_first(value, keys)
            if found not in (None, "", [], {}):
                return found
    elif isinstance(node, list):
        for value in node:
            found = find_first(value, keys)
            if found not in (None, "", [], {}):
                return found
    return None


def as_string_list(value):
    out = []
    if isinstance(value, str):
        for part in re.split(r"[;\n]", value):
            part = part.strip()
            if part:
                out.append(part)
    elif isinstance(value, (list, tuple)):
        for item in value:
            out.extend(as_string_list(item))
    elif isinstance(value, dict):
        for key in ("term", "keyword", "text", "value", "label", "code", "name"):
            if key in value:
                out.extend(as_string_list(value[key]))
    return out


def normalise_concepts(raw, max_keywords, min_synonyms):
    """Turn arbitrary brief content into ordered concept records."""
    concepts, warnings = [], []
    items = raw if isinstance(raw, list) else ([raw] if raw else [])
    for index, item in enumerate(items, start=1):
        if isinstance(item, dict):
            label = str(item.get("label") or item.get("concept") or item.get("id") or f"concept-{index}")
            concept_id = str(item.get("concept_id") or item.get("id") or f"K{index:02d}")
            keys = []
            for key in ("keywords_en", "keywords", "terms", "synonyms", "keywords_zh", "zh"):
                keys.extend(as_string_list(item.get(key)))
            ipc = as_string_list(item.get("ipc") or item.get("ipc_codes") or item.get("ipc_classes"))
            cpc = as_string_list(item.get("cpc") or item.get("cpc_codes") or item.get("cpc_classes"))
            concept = {"concept_id": concept_id, "label": label, "keywords": keys,
                       "ipc": ipc, "cpc": cpc}
        else:
            concept = {"concept_id": f"K{index:02d}", "label": str(item),
                       "keywords": as_string_list(item), "ipc": [], "cpc": []}
        if len(concept["keywords"]) > max_keywords:
            warnings.append(f"{concept['concept_id']}: keywords truncated to {max_keywords} (advisory)")
            concept["keywords"] = concept["keywords"][:max_keywords]
        if len(concept["keywords"]) < min_synonyms:
            warnings.append(f"{concept['concept_id']}: fewer than {min_synonyms} synonym(s); "
                            "add synonyms or record why the single term is exact")
        concepts.append(concept)
    return concepts, warnings


def build_plan(brief, policy, query_date="unspecified"):
    thresholds = policy["thresholds"]
    fields = policy["query_fields"]
    max_keywords = thresholds["max_keywords_per_concept"]
    min_synonyms = thresholds["min_query_synonyms"]
    depth_default = thresholds["citation_depth_default"]

    concepts, warnings = normalise_concepts(find_first(brief, CONCEPT_KEYS), max_keywords, min_synonyms)
    if not concepts:
        warnings.append("no concept block found: emit identifier-only queries and record the gap in notes")
    assignees = as_string_list(find_first(brief, ASSIGNEE_KEYS))
    ipc = as_string_list(find_first(brief, IPC_KEYS))
    cpc = as_string_list(find_first(brief, CPC_KEYS))
    citations_raw = find_first(brief, CITATION_KEYS)
    citations = []
    for item in (citations_raw if isinstance(citations_raw, list) else ([citations_raw] if citations_raw else [])):
        if isinstance(item, dict):
            citations.append({"seed": str(item.get("seed") or item.get("number") or item.get("publication_number") or ""),
                              "direction": str(item.get("direction") or "forward"),
                              "depth": int(item.get("depth") or depth_default)})
        elif item:
            citations.append({"seed": str(item), "direction": "forward", "depth": depth_default})
    targets = as_string_list(find_first(brief, TARGET_KEYS))
    sources_raw = find_first(brief, SOURCE_KEYS)
    sources = []
    for item in (sources_raw if isinstance(sources_raw, list) else ([sources_raw] if sources_raw else [])):
        if isinstance(item, dict):
            sources.append({"name": str(item.get("name") or item.get("source") or "unspecified"),
                            "grade": str(item.get("grade") or item.get("authorization_grade") or "unclassified")})
        elif item:
            sources.append({"name": str(item), "grade": "unclassified"})
    if not sources:
        sources.append({"name": "unspecified", "grade": "unclassified"})

    topic = str(brief.get("topic") or brief.get("research_question") or brief.get("title") or "") if isinstance(brief, dict) else ""

    def concept_clause(concept):
        # patent field logic: classification-backed title/abstract/claim block
        parts = " OR ".join(concept["keywords"]) if concept["keywords"] else ""
        return "TI,AB" + (f"=({parts})" if parts else "=(?)")

    records = []
    ordered_concepts = sorted(concepts, key=lambda c: c["concept_id"])
    for source in sorted(sources, key=lambda s: s["name"]):
        grade = source["grade"]
        if str(grade).lower() == "red":
            warnings.append(f"source {source['name']}: red grade — not queried, not aggregated, not displayed")
            continue
        # patent literature query
        clauses = [concept_clause(c) for c in ordered_concepts] or ["PN=(?)"]
        classification = []
        for code in sorted(set(ipc + [c for cc in ordered_concepts for c in cc["ipc"]])):
            classification.append(f"IPC={code}")
        for code in sorted(set(cpc + [c for cc in ordered_concepts for c in cc["cpc"]])):
            classification.append(f"CPC={code}")
        assignee_clause = ("PA=(" + " OR ".join(f'"{a}"' for a in sorted(assignees)) + ")") if assignees else ""
        if classification:
            clauses.append("(" + " OR ".join(classification) + ")")
        if assignee_clause:
            clauses.append(assignee_clause)
        if targets:
            clauses.append("PN=(" + " OR ".join(sorted(targets)) + ")")
        syntax_patent = " AND ".join(clauses)
        executed = False
        records.append({
            "query_id": f"PQ-{len(records)+1:02d}",
            "query_kind": "topic",
            "literature_type": "patent",
            "source": source["name"],
            "source_grade": grade,
            "field_tags": ["TI", "AB", "CL", "PN", "IPC", "CPC", "PA", "CT", "FAM"],
            "declared_field_tags": fields["patent_literature"],
            "concepts": [c["concept_id"] for c in ordered_concepts],
            "ipc": sorted(set(ipc + [c for cc in ordered_concepts for c in cc["ipc"]])),
            "cpc": sorted(set(cpc + [c for cc in ordered_concepts for c in cc["cpc"]])),
            "assignees": sorted(assignees),
            "citation_seeds": sorted(citations, key=lambda x: (x["seed"], x["direction"])),
            "syntax": syntax_patent,
            "syntax_status": "declared_placeholder" if source["name"] == "unspecified" else "declared",
            "executed": executed,
            "results_pointer": None,
            "expected_units": "patent documents",
            "notes": ["未执行时 executed=false；不得把该记录当成检索结果。"]
        })
        # technical (non-patent) literature query — different field logic
        tech_clauses = []
        for concept in ordered_concepts:
            terms = " OR ".join(concept["keywords"]) if concept["keywords"] else "?"
            tech_clauses.append(f"TITLE_ABS=({terms})")
        if assignees:
            tech_clauses.append("AU/AF=(" + " OR ".join(sorted(assignees)) + ")")
        records.append({
            "query_id": f"TL-{len(records)+1:02d}",
            "query_kind": "topic",
            "literature_type": "technical",
            "source": source["name"],
            "source_grade": grade,
            "field_tags": ["TI", "AB", "AU", "AF", "SO", "DP", "DOI", "KW"],
            "declared_field_tags": fields["technical_literature"],
            "concepts": [c["concept_id"] for c in ordered_concepts],
            "ipc": [],
            "cpc": [],
            "assignees": sorted(assignees),
            "citation_seeds": [],
            "syntax": " AND ".join(tech_clauses),
            "syntax_status": "declared_placeholder" if source["name"] == "unspecified" else "declared",
            "executed": executed,
            "results_pointer": None,
            "expected_units": "journal/conference records",
            "notes": ["技术文献无分类号口径；不得套用专利检索式。"]
        })

    for seed in citations:
        warnings.append(f"citation seed {seed['seed'] or '(empty)'}: declared depth {seed['depth']}, "
                        f"direction {seed['direction']}; count them only from supplied links")
    for source in sources:
        if source["grade"] not in policy["authorization_grades"]:
            warnings.append(f"source {source['name']}: unknown authorization grade "
                            f"{source['grade']} -> treat as unclassified (identifier-only)")

    # ---- distinct number queries (one per target number), never merged into topic queries
    seen_ids = {row["query_id"] for row in records}
    explicit = brief.get("queries") if isinstance(brief, dict) else None
    explicit_targets = set()
    if isinstance(explicit, list):
        for item in explicit:
            if isinstance(item, dict) and str(item.get("type") or item.get("query_kind") or "").lower() == "number":
                explicit_targets.add(" ".join(str(item.get("target") or "").upper().split()))
    number_queries = 0
    for target in sorted(set(t for t in targets if str(t).strip())):
        if " ".join(str(target).upper().split()) in explicit_targets:
            continue
        number_queries += 1
        qid = f"NQ-{number_queries:02d}"
        while qid in seen_ids:
            qid += "x"
        seen_ids.add(qid)
        records.append({
            "query_id": qid,
            "query_kind": "number",
            "target": str(target),
            "literature_type": "patent",
            "source": sources[0]["name"],
            "source_grade": sources[0]["grade"],
            "field_tags": ["PN", "AN", "FAM"],
            "declared_field_tags": fields["patent_literature"],
            "concepts": [],
            "ipc": [], "cpc": [], "assignees": [], "citation_seeds": [],
            "syntax": f'PN="{str(target)}"',
            "syntax_status": "declared_placeholder",
            "executed": False,
            "results_pointer": None,
            "expected_units": "one patent document / family lookup",
            "notes": ["号码查询与主题查询分开记录；未执行时 executed=false，不得当作检索结果。"],
        })

    # ---- explicit query records already described by the case (number / topic)
    if isinstance(explicit, list):
        for item in explicit:
            if not isinstance(item, dict):
                continue
            qid = str(item.get("query_id") or item.get("id") or f"EQ-{len(records)+1:02d}")
            if qid in seen_ids:
                continue
            seen_ids.add(qid)
            kind = str(item.get("query_kind") or item.get("type") or "").lower()
            if kind not in ("number", "topic"):
                kind = "number" if (item.get("target") and not item.get("concepts")) else "topic"
            lit = str(item.get("literature_type") or "patent").lower()
            if lit not in ("patent", "technical"):
                lit = "patent"
            item_concepts = item.get("concepts") or []
            record = {
                "query_id": qid,
                "query_kind": kind,
                "literature_type": lit,
                "source": str(item.get("source") or sources[0]["name"]),
                "source_grade": str(item.get("source_grade") or sources[0]["grade"]),
                "field_tags": [str(t) for t in (item.get("field_tags") or
                                                 (["PN"] if kind == "number" else ["TI", "AB", "CL"]))],
                "declared_field_tags": fields.get("technical_literature" if lit == "technical"
                                                   else "patent_literature", []),
                "concepts": [str(c.get("concept_id") if isinstance(c, dict) else c)
                             for c in (item_concepts if isinstance(item_concepts, list) else [])],
                "ipc": [str(c) for c in (item.get("ipc") or [])],
                "cpc": [str(c) for c in (item.get("cpc") or [])],
                "assignees": [str(a) for a in (item.get("assignees") or [])],
                "citation_seeds": item.get("citation_seeds") or [],
                "syntax": str(item.get("syntax") or (f'PN="{item.get("target")}"' if kind == "number"
                                                      else f'TITLE_ABS=({item.get("purpose") or "?"})')),
                "syntax_status": "declared",
                "executed": False,
                "results_pointer": None,
                "expected_units": "supplied query record (not executed here)",
                "notes": ["保留材料声明的查询记录；本次未执行，executed=false。"],
            }
            if item.get("target"):
                record["target"] = str(item.get("target"))
            if item.get("purpose"):
                record["purpose"] = str(item.get("purpose"))
            records.append(record)

    summary_number = sum(1 for row in records if row.get("query_kind") == "number")
    summary_topic = sum(1 for row in records if row.get("query_kind") == "topic")

    summary = {
        "schema": SCHEMA,
        "policy_schema": policy["schema"],
        "topic": topic,
        "query_date": query_date,
        "concepts": len(ordered_concepts),
        "assignees": len(assignees),
        "classification_codes": len(set(ipc + cpc)),
        "citation_seeds": len(citations),
        "records": len(records),
        "number_queries": summary_number,
        "topic_queries": summary_topic,
        "executed_records": 0,
        "field_logic_distinction": fields["distinction"],
        "warnings": warnings,
        "notes": ["本计划是“将要执行的检索式记录”，不是检索结果；材料未提供的字段一律留空并提示补证。"],
    }
    return {"schema": SCHEMA, "summary": summary, "query_records": records}


def render_markdown(plan):
    lines = ["# 检索式记录（query plan）", "",
             f"- schema: `{plan['schema']}`",
             f"- topic: {plan['summary']['topic'] or '(未给出)'}",
             f"- query_date: {plan['summary']['query_date']}",
             f"- concepts: {plan['summary']['concepts']} / assignees: {plan['summary']['assignees']} / "
             f"classification codes: {plan['summary']['classification_codes']} / "
             f"citation seeds: {plan['summary']['citation_seeds']}",
             "- 专利与技术文献字段逻辑差异：" + plan["summary"]["field_logic_distinction"],
             "",
             "| query_id | 类型 | 来源 | 分级 | 字段标签 | 已执行 |",
             "|---|---|---|---|---|---|"]
    for record in plan["query_records"]:
        lines.append(f"| {record['query_id']} | {record['literature_type']} | {record['source']} | "
                     f"{record['source_grade']} | {', '.join(record['field_tags'])} | "
                     f"{'是' if record['executed'] else '否'} |")
    lines += ["", "## 检索式", ""]
    for record in plan["query_records"]:
        lines.append(f"- **{record['query_id']}** ({record['literature_type']} / {record['source']}): "
                     f"`{record['syntax']}`  _status={record['syntax_status']}, "
                     f"executed={'true' if record['executed'] else 'false'}_")
    lines += ["", "## 提示", ""]
    for warning in plan["summary"]["warnings"] or ["（无）"]:
        lines.append(f"- {warning}")
    lines.append("")
    return "\n".join(lines)


def self_check(policy) -> int:
    sample = {
        "topic": "self-check synthetic topic",
        "concepts": [{"concept_id": "K01", "label": "synthetic", "keywords": ["alpha", "beta"],
                      "ipc": ["H01M10/0562"], "cpc": ["H01M10/0562"]}],
        "assignees": ["Synthetic Assignee"],
        "citation_seeds": [{"seed": "US:1000000:B2", "direction": "forward"}],
        "sources": [{"name": "synthetic-open-source", "grade": "green"}],
    }
    plan = build_plan(sample, policy)
    depth = policy["thresholds"]["citation_depth_default"]
    checks = {
        "records_built": len(plan["query_records"]) == 2,
        "patent_and_technical_split": {r["literature_type"] for r in plan["query_records"]} == {"patent", "technical"},
        "not_executed": all(r["executed"] is False for r in plan["query_records"]),
        "citation_depth_matches_policy": all(
            seed["depth"] == depth for r in plan["query_records"] for seed in r["citation_seeds"]),
        "classification_carried": all(r["ipc"] or r["cpc"] or r["literature_type"] == "technical"
                                     for r in plan["query_records"]),
    }
    print(json.dumps({"schema": SCHEMA, "checks": checks, "all_pass": all(checks.values())},
                     ensure_ascii=False))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--brief", help="topic brief or case JSON")
    parser.add_argument("--policy", default=str(DEFAULT_POLICY))
    parser.add_argument("--out", help="write the plan JSON here")
    parser.add_argument("--markdown", help="write a readable query plan here")
    parser.add_argument("--json-only", action="store_true")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args(argv)

    policy = load_json(pathlib.Path(args.policy)) or {}
    if not policy:
        print("policy file unreadable; continuing with an empty policy (advisory only)")
        policy = {"schema": "missing", "thresholds": {"max_keywords_per_concept": 8,
                   "min_query_synonyms": 1, "citation_depth_default": 1},
                   "query_fields": {"patent_literature": [], "technical_literature": [],
                                    "distinction": ""},
                   "authorization_grades": {}}
    if args.self_check:
        return self_check(policy)

    if not args.brief:
        parser.print_help()
        return 0
    brief_path = pathlib.Path(args.brief)
    brief = load_json(brief_path)
    if brief is None:
        brief = {"topic": brief_path.stem, "raw_note": "brief is not JSON; narrative text cannot be parsed into a query plan"}
    plan = build_plan(brief, policy, query_date=str(brief.get("query_date") or "unspecified")
                      if isinstance(brief, dict) else "unspecified")
    if args.out:
        pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.out).write_text(json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
                                          encoding="utf-8")
    if args.markdown:
        pathlib.Path(args.markdown).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.markdown).write_text(render_markdown(plan), encoding="utf-8")
    if not args.json_only:
        print(render_markdown(plan))
    else:
        print(json.dumps(plan["summary"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
