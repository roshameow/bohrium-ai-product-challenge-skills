#!/usr/bin/env python3
"""Search a generated terminology database by ID, Chinese/English term or alias."""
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


def search(result_dir, query, exact=False):
    result_dir = Path(result_dir)
    terms = load(result_dir / "terms.json")["terms"]
    pending = load(result_dir / "pending.json").get("terms", [])
    needle = norm(query)
    matches = []
    for term in [*terms, *pending]:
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


def main():
    parser = argparse.ArgumentParser(description="Query a generated bilingual terminology database")
    parser.add_argument("query", help="term ID, Chinese/English expression, topic or alias")
    parser.add_argument("--result", default=str(ROOT / "results/C03"), help="result directory (default: results/C03)")
    parser.add_argument("--exact", action="store_true", help="require an exact normalized match")
    parser.add_argument("--evidence", action="store_true", help="include quotes, locators and source titles")
    args = parser.parse_args()
    matches = search(args.result, args.query, args.exact)
    if args.evidence:
        matches = attach_evidence(args.result, matches)
    print(json.dumps({"query": args.query, "count": len(matches), "matches": matches}, ensure_ascii=False, indent=2))
    return 0 if matches else 1


if __name__ == "__main__":
    raise SystemExit(main())
