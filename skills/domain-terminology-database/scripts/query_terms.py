#!/usr/bin/env python3
"""Search a generated terminology database by ID, Chinese/English term or alias.

The lookup is deterministic: when `index.json` is present it is loaded first and
used as a verified shortlist, then the term records are returned. The CLI can
also surface the confusable-concept guards, the deprecation register and a
determinism check for the committed index.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def norm(value):
    return re.sub(r"[\s\-–—_()（）]+", "", str(value).casefold())


def load_index(result_dir):
    path = Path(result_dir) / "index.json"
    return load(path) if path.is_file() else None


def index_lookup(result_dir, query, exact=False):
    """Return candidate term IDs from index.json, or None when no index exists."""
    index = load_index(result_dir)
    if not index:
        return None
    needle = norm(query)
    candidates = set()
    for field in ["term_id", "zh", "en", "alias_zh", "alias_en", "topic"]:
        for key, ids in index.get(field, {}).items():
            hit = (norm(key) == needle) if exact else (needle in norm(key))
            if hit:
                candidates.update(ids)
    return candidates


def search(result_dir, query, exact=False):
    result_dir = Path(result_dir)
    terms = load(result_dir / "terms.json")["terms"]
    pending = load(result_dir / "pending.json").get("terms", [])
    needle = norm(query)
    candidates = index_lookup(result_dir, query, exact)
    matches = []
    for term in [*terms, *pending]:
        if candidates is not None and term.get("term_id") not in candidates:
            continue
        fields = [
            ("term_id", term.get("term_id", "")),
            ("zh", term.get("zh", "")),
            ("en", term.get("en", "")),
            ("topic", term.get("topic", "")),
            *[("alias_zh", value) for value in term.get("aliases", {}).get("zh", [])],
            *[("alias_en", value) for value in term.get("aliases", {}).get("en", [])],
        ]
        hit_fields = [name for name, value in fields if needle and ((norm(value) == needle) if exact else (needle in norm(value)))]
        if hit_fields:
            matches.append({**term, "matched_fields": hit_fields})
    return matches


def attach_evidence(result_dir, matches):
    result_dir = Path(result_dir)
    evidence = {item["evidence_id"]: item for item in load(result_dir / "evidence.json").get("evidence", [])}
    sources = {item["source_id"]: item for item in load(result_dir / "sources.json").get("sources", [])}
    enriched = []
    for term in matches:
        rows = []
        for evidence_id in term.get("evidence_ids", []):
            item = evidence.get(evidence_id)
            if not item:
                continue
            source = sources.get(item.get("source_id"), {})
            rows.append({
                **item,
                "source_title": source.get("title"),
                "source_year": source.get("year"),
            })
        enriched.append({**term, "evidence": rows})
    return enriched


def confusables(result_dir, query, exact=False):
    """Return the ambiguity guards whose concepts match the query."""
    matches = search(result_dir, query, exact)
    term_ids = {item["term_id"] for item in matches}
    guards = load(Path(result_dir) / "terms.json").get("ambiguities", [])
    return [guard for guard in guards if term_ids & set(guard["concepts"])]


def deprecations(result_dir, query, exact=False):
    """Return deprecation records whose form, legacy ID or redirect matches the query."""
    needle = norm(query)
    records = load(Path(result_dir) / "terms.json").get("deprecations", [])
    out = []
    for record in records:
        fields = [record.get("form", ""), record.get("legacy_term_id", ""), record.get("superseded_by", "")]
        if any(needle and ((norm(value) == needle) if exact else (needle in norm(value))) for value in fields):
            out.append(record)
    return out


def rebuild_index(result_dir):
    """Rebuild the deterministic index from the committed result files."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import terminology_pipeline
    result_dir = Path(result_dir)
    terms_doc = load(result_dir / "terms.json")
    evidence = load(result_dir / "evidence.json")["evidence"]
    return terminology_pipeline.build_index(
        terms_doc["run_id"], terms_doc["terms"], evidence,
        terms_doc.get("deprecations", []), terms_doc.get("ambiguities", []),
    )


def main():
    parser = argparse.ArgumentParser(description="Query a generated bilingual terminology database")
    parser.add_argument("query", nargs="?", help="term ID, Chinese/English expression, topic or alias")
    parser.add_argument("--result", default=str(ROOT / "results/C03"), help="result directory (default: results/C03)")
    parser.add_argument("--exact", action="store_true", help="require an exact normalized match")
    parser.add_argument("--evidence", action="store_true", help="include quotes, locators and source titles")
    parser.add_argument("--confusables", action="store_true", help="show ambiguity guards for the matched concepts")
    parser.add_argument("--deprecated", action="store_true", help="show deprecation records matching the query")
    parser.add_argument("--check-index", action="store_true", help="verify the committed index.json is reproducible")
    args = parser.parse_args()

    if args.check_index:
        committed = load_index(args.result)
        rebuilt = rebuild_index(args.result)
        ok = committed == rebuilt
        print(json.dumps({"result": args.result, "index_reproducible": ok}, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    if not args.query:
        parser.error("a query is required unless --check-index is used")

    payload = {"query": args.query}
    if args.deprecated:
        records = deprecations(args.result, args.query, args.exact)
        payload["deprecations"] = records
        payload["count"] = len(records)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if records else 1

    matches = search(args.result, args.query, args.exact)
    if args.evidence:
        matches = attach_evidence(args.result, matches)
    payload["count"] = len(matches)
    payload["matches"] = matches
    if args.confusables:
        payload["confusables"] = confusables(args.result, args.query, args.exact)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if matches else 1


if __name__ == "__main__":
    raise SystemExit(main())
