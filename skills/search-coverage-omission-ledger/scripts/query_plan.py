#!/usr/bin/env python3
"""Declared search-query plan with per-query provenance (advisory, exit 0).

For a supplied scope + concept list, build the query plan that the ledger's
coverage/omission analysis is measured against: one row per planned query with
source dialect, syntax template, fields, filters, date window, concept coverage
and the derivation of every variant.  Planned queries are **never** reported as
results (`executed=false`, `hits_pointer=null`).

    python3 /skills/weekly-skill/scripts/query_plan.py \
        --case /input/case.json --out /app/work/query-plan.json --markdown /app/work/query-plan.md
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

SCHEMA = "search-coverage-query-plan/v1"
DEFAULT_POLICY = "resources/coverage-policy.json"


def load_json(path):
    payload = _load_json(path)
    return payload if isinstance(payload, dict) else None


def _load_json(path):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:                                     # noqa: BLE001
        return None


def norm(text) -> str:
    text = "" if text is None else str(text)
    text = re.sub(r"&[a-zA-Z]{2,8};", " ", text)
    return re.sub(r"\s+", " ", text.lower()).strip()


STOP = {"the", "and", "for", "with", "from", "into", "that", "this", "are", "was", "of", "in", "on",
        "to", "a", "an", "与", "的", "在", "对", "和", "及"}


CJK_STOP = "的与在对和及为是了将用被把由以从并且或者其中后可前能会可以"


def question_tokens(question: str, limit: int = 8) -> list:
    """Published fallback: split the research question into content words (D6)."""
    text = norm(question)
    for ch in CJK_STOP:
        text = text.replace(ch, " ")
    out = []
    for token in re.split(r"[^\w\u4e00-\u9fff\-]+", text):
        if not token or token.isdigit() or token in STOP:
            continue
        if re.search(r"[\u4e00-\u9fff]", token):
            if len(token) <= 8:
                chunks = [token]
            else:
                chunks = [token[i:i + 4] for i in range(0, len(token), 3)][:3]
        else:
            chunks = [token] if len(token) >= 4 else []
        for chunk in chunks:
            if chunk and chunk not in out:
                out.append(chunk)
    return out[:limit]


def hyphen_variants(term: str) -> list:
    variants = []
    if "-" in term:
        variants.append(term.replace("-", " "))
        variants.append(term.replace("-", ""))
    elif " " in term:
        variants.append(term.replace(" ", "-"))
    return variants


def morphological_variants(term: str) -> list:
    variants = []
    words = term.split(" ")
    last = words[-1] if words else ""
    if last.endswith("y") and len(last) > 4:
        variants.append(" ".join(words[:-1] + [last[:-1] + "ies"]))
    if last.endswith("is"):
        variants.append(" ".join(words[:-1] + [last[:-2] + "es"]))
    if not last.endswith("s") and len(last) > 3:
        variants.append(" ".join(words[:-1] + [last + "s"]))
    if last.endswith("e"):
        variants.append(" ".join(words[:-1] + [last[:-1] + "ing"]))
    return variants


def abbreviation(term: str, min_words: int) -> str:
    words = [w for w in re.split(r"[\s\-]+", term) if w]
    if len(words) < min_words:
        return ""
    letters = "".join(w[0] for w in words if w and w[0].isalpha())
    return letters if len(letters) >= 2 else ""


def expand_concept(concept: dict, policy, index: int) -> dict:
    expansion = policy.get("concept_expansion", {}) or {}
    max_variants = int(expansion.get("max_variants_per_concept", 12))
    min_words = int(expansion.get("abbreviation_min_words", 2))
    label = str(concept.get("label") or concept.get("name") or concept.get("concept_id") or f"K{index}")
    declared = []
    for key in ("terms", "keywords", "keywords_en", "keywords_zh", "variants", "synonyms"):
        for item in (concept.get(key) or [] if isinstance(concept.get(key), (list, tuple)) else [concept.get(key)]):
            if item:
                declared.append(str(item))
    if not declared:
        declared = [label]
    rows = []
    for term in declared:
        rows.append({"term": term, "derivation": "declared"})
    for term in declared:
        for variant in hyphen_variants(term):
            rows.append({"term": variant, "derivation": "hyphenation"})
    for term in declared:
        for variant in morphological_variants(term):
            rows.append({"term": variant, "derivation": "morphology"})
    for term in declared:
        abbr = abbreviation(term, min_words)
        if abbr:
            rows.append({"term": abbr, "derivation": "abbreviation"})
    # translation pairs: a concept that declares both zh and en terms pairs them
    zh = [t for t in declared if re.search(r"[\u4e00-\u9fff]", t)]
    en = [t for t in declared if not re.search(r"[\u4e00-\u9fff]", t)]
    for left in zh:
        for right in en:
            rows.append({"term": f"{left}/{right}", "derivation": "translation_pair", "pair": [left, right]})
    seen, unique = set(), []
    for row in rows:
        key = norm(row["term"])
        if key and key not in seen:
            seen.add(key)
            unique.append(row)
    return {"concept_id": str(concept.get("concept_id") or concept.get("id") or f"K{index + 1}"),
            "label": label, "variants": unique[:max_variants],
            "variant_count": len(unique[:max_variants]),
            "variant_derivations": sorted({row["derivation"] for row in unique})}


def concepts_of(case: dict, policy) -> list:
    raw = None
    for key in ("concepts", "query_concepts", "concept_list"):
        if isinstance(case.get(key), list):
            raw = case[key]
            break
    if raw is None:
        found = walk_for(case, {"concepts", "query_concepts", "concept_list"})
        if found:
            raw = found
    if raw is None:
        tokens = question_tokens(str(case.get("research_question") or case.get("topic") or ""))
        raw = [{"concept_id": f"K{i + 1}", "label": t, "terms": [t]} for i, t in enumerate(tokens)]
        return {"concepts": raw, "source": "question_tokens"}
    out = []
    for index, item in enumerate(raw):
        if isinstance(item, str):
            out.append({"concept_id": f"K{index + 1}", "label": item, "terms": [item]})
        elif isinstance(item, dict):
            out.append(item)
    return {"concepts": out, "source": "case"}


def walk_for(node, wanted: set):
    if isinstance(node, dict):
        for key, value in node.items():
            if norm(key).replace(" ", "_") in wanted and isinstance(value, list):
                return value
        for value in node.values():
            hit = walk_for(value, wanted)
            if hit:
                return hit
    elif isinstance(node, list):
        for value in node:
            hit = walk_for(value, wanted)
            if hit:
                return hit
    return None


def build_plan(case: dict, policy) -> dict:
    scope = case.get("search_scope") if isinstance(case.get("search_scope"), dict) else {}
    sources = [str(s.get("name") if isinstance(s, dict) else s)
               for s in (scope.get("sources") or case.get("sources") or [])]
    if not sources:
        sources = ["unknown"]
    window = scope.get("window") or case.get("window") or {}
    if isinstance(window, str):
        window = {"from": window, "to": window}
    languages = [str(x) for x in (scope.get("languages") or case.get("languages") or [])]
    fields = [str(x) for x in (scope.get("fields") or case.get("fields") or [])] \
        or (policy.get("concept_expansion", {}) or {}).get("field_scope_default", ["title", "abstract"])
    expansion = concepts_of(case, policy)
    concepts = [expand_concept(c, policy, i) for i, c in enumerate(expansion["concepts"])]
    dialects = policy.get("source_dialects", {}) or {}
    defaults = policy.get("plan_defaults", {}) or {}
    max_queries = int(defaults.get("max_queries", 24))
    rows: list = []
    pair_index = 0
    for source in sources:
        dialect = dialects.get(source, dialects.get("unknown", {})) if isinstance(dialects, dict) else {}
        primary = concepts[0] if concepts else {"concept_id": "K0", "label": "unknown",
                                                 "variants": [{"term": "unknown"}]}
        secondary = concepts[1] if len(concepts) > 1 else primary
        primary.setdefault("concept_id", "K1")
        secondary.setdefault("concept_id", primary.get("concept_id", "K1"))
        c1 = primary["variants"][0]["term"] if primary.get("variants") else primary.get("label", "")
        c1v = " OR ".join(f'"{v["term"]}"' for v in primary.get("variants", [])[1:5]) or f'"{c1}"'
        c2 = secondary["variants"][0]["term"] if secondary.get("variants") else secondary.get("label", "")
        template = (dialect.get("template") or '"{c1}" AND "{c2}"') if isinstance(dialect, dict) else '"{c1}" AND "{c2}"'
        syntax = template.replace("{c1}", str(c1)).replace("{c1v}", c1v).replace("{c2}", str(c2))
        rows.append({
            "query_id": f"PL-{source}-1", "plan_index": len(rows) + 1,
            "source": source, "dialect": dialect.get("dialect", "generic") if isinstance(dialect, dict) else "generic",
            "syntax": syntax, "syntax_template": template,
            "fields": fields, "filters": {"language": languages, "window": window},
            "date_window": {"from": str(window.get("from", "")), "to": str(window.get("to", ""))},
            "executed": False, "hits_pointer": None, "hit_count": 0,
            "covers_concepts": [primary["concept_id"], secondary["concept_id"]],
            "field_syntax_zh": dialect.get("field_syntax_zh", "") if isinstance(dialect, dict) else "",
            "window_syntax_zh": dialect.get("window_syntax", "") if isinstance(dialect, dict) else "",
            "language_syntax_zh": dialect.get("language_syntax", "") if isinstance(dialect, dict) else "",
            "purpose": "按范围来源覆盖全部概念（字段/窗口/语言按范围声明）",
        })
        pair_index += 1
    # per-concept dedicated queries for concepts that the first pair does not cover
    if int(defaults.get("min_queries_per_source", 1)) >= 1 and len(concepts) > 2:
        source = sources[0]
        dialect = dialects.get(source, dialects.get("unknown", {})) if isinstance(dialects, dict) else {}
        for concept in concepts[2:]:
            if len(rows) >= max_queries:
                rows.append({"plan_index": len(rows) + 1, "query_id": "PL-TRUNCATED",
                             "source": source, "notice_zh": "达到 max_queries 上限：剩余概念未展开为独立查询",
                             "executed": False, "hits_pointer": None})
                break
            term = concept["variants"][0]["term"] if concept.get("variants") else concept.get("label", "")
            rows.append({
                "query_id": f"PL-{source}-{concept['concept_id']}", "plan_index": len(rows) + 1,
                "source": source, "dialect": dialect.get("dialect", "generic") if isinstance(dialect, dict) else "generic",
                "syntax": f'({term})', "syntax_template": "({c1})",
                "fields": fields, "filters": {"language": languages, "window": window},
                "date_window": {"from": str(window.get("from", "")), "to": str(window.get("to", ""))},
                "executed": False, "hits_pointer": None, "hit_count": 0,
                "covers_concepts": [concept["concept_id"]],
                "purpose": "为未被首条查询覆盖的概念单列一条字段限定查询",
            })
    covered = sorted({cid for row in rows for cid in row.get("covers_concepts", [])})
    all_ids = sorted(c["concept_id"] for c in concepts)
    checks = {
        "every_scope_source_has_a_query": sorted(set(sources)) == sorted({row["source"] for row in rows}),
        "every_concept_covered": all_ids == covered,
        "uncovered_concepts": sorted(set(all_ids) - set(covered)),
        "every_query_declares_fields": all(row.get("fields") for row in rows),
        "every_query_declares_window": all(row.get("date_window", {}).get("from") or
                                            row.get("date_window", {}).get("to") for row in rows),
        "never_claims_execution": all(row.get("executed") is False and row.get("hits_pointer") is None
                                      for row in rows),
    }
    return {
        "schema": SCHEMA,
        "case_id": str(case.get("case_id") or case.get("id") or ""),
        "policy_schema": policy.get("schema"),
        "scope": {"sources": sources, "window": window, "languages": languages, "fields": fields},
        "concept_source": expansion["source"],
        "concepts": concepts,
        "query_records": rows,
        "plan_checks": checks,
        "expansion_rules_zh": (policy.get("concept_expansion", {}) or {}).get("rules_zh", []),
        "note_zh": ("计划里的查询都是**待执行**：executed=false、无命中指针；它们不是结果，"
                    "也不能被当作覆盖率的分母。"),
    }


def render_markdown(plan: dict) -> str:
    lines = ["# 检索查询计划（declared query plan）", "",
             f"- schema: `{plan['schema']}` ｜ case_id: {plan['case_id']}",
             f"- 范围来源: {plan['scope']['sources']} ｜ 窗口: {plan['scope']['window']} "
             f"｜ 语言: {plan['scope']['languages']} ｜ 字段: {plan['scope']['fields']}",
             f"- 概念来源: {plan['concept_source']}", "",
             "## 概念与词形变体（每条变体都带 derivation）", "",
             "| concept | label | variants | derivations |", "|---|---|---|---|"]
    for concept in plan["concepts"]:
        variants = "; ".join(f"{v['term']}({v['derivation']})" for v in concept["variants"][:6])
        lines.append(f"| {concept['concept_id']} | {concept['label']} | {variants} | "
                     f"{', '.join(concept['variant_derivations'])} |")
    lines += ["", "## 查询记录（全部 executed=false）", "",
              "| query_id | source | dialect | syntax | fields | window | 覆盖概念 |", "|---|---|---|---|---|---|---|"]
    for row in plan["query_records"]:
        lines.append(f"| {row['query_id']} | {row['source']} | {row.get('dialect', '')} | "
                     f"{row.get('syntax', '')} | {', '.join(row.get('fields', []))} | "
                     f"{row.get('date_window', {}).get('from')}..{row.get('date_window', {}).get('to')} | "
                     f"{', '.join(row.get('covers_concepts', []))} |")
    lines += ["", "## 计划自检", ""]
    for key, value in plan["plan_checks"].items():
        lines.append(f"- {key}: {value}")
    lines += ["", "> " + plan["note_zh"]]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build a declared query plan (advisory, exit 0).")
    parser.add_argument("--case", required=True)
    parser.add_argument("--policy")
    parser.add_argument("--out")
    parser.add_argument("--markdown")
    parser.add_argument("--json-only", action="store_true")
    args = parser.parse_args(argv)
    root = pathlib.Path(__file__).resolve().parent.parent
    policy = load_json(args.policy or root / DEFAULT_POLICY) or {"schema": "search-coverage-policy/v1"}
    case = load_json(args.case) or {}
    plan = build_plan(case, policy)
    if args.out:
        target = pathlib.Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.markdown:
        target = pathlib.Path(args.markdown)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render_markdown(plan), encoding="utf-8")
    if not args.json_only:
        print(json.dumps({"case_id": plan["case_id"], "queries": len(plan["query_records"]),
                          "plan_checks": plan["plan_checks"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
