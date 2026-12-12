#!/usr/bin/env python3
"""Report reproducible coverage metrics for generated terminology results.

These metrics describe the package's own emitted records (evidence fidelity,
bilingual definitions, deprecations, ambiguity guards and index reproducibility).
They are not a model benchmark and are not a substitute for scholarly review.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import query_terms  # noqa: E402
import terminology_pipeline  # noqa: E402

SPECIFIC_KINDS = {"page", "section", "table", "figure", "abstract", "paragraph", "sentence", "caption"}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def case_metrics(result_dir):
    result_dir = Path(result_dir)
    terms_doc = load(result_dir / "terms.json")
    evidence = load(result_dir / "evidence.json")["evidence"]
    terms = terms_doc["terms"]
    deprecations = terms_doc.get("deprecations", [])
    ambiguities = terms_doc.get("ambiguities", [])
    bilingual = sum(1 for t in terms if str(t.get("definition_zh", "")).strip() and str(t.get("definition_en", "")).strip())
    with_version = sum(1 for e in evidence if str(e.get("source_version", "")).strip()
                       and str(e.get("source_retrieved_at", "")).strip() and str(e.get("source_domain", "")).strip())
    specific = sum(1 for e in evidence
                   if (e.get("locator_kind") or terminology_pipeline.locator_kind(e.get("locator", ""))) in SPECIFIC_KINDS)
    redirects = sum(1 for d in deprecations if d.get("superseded_by") and d["superseded_by"] != d.get("legacy_term_id"))
    guard_coverage = sum(1 for t in terms if t.get("ambiguity_guard_ids"))
    reproducible = None
    if (result_dir / "index.json").is_file():
        reproducible = load(result_dir / "index.json") == query_terms.rebuild_index(result_dir)
    return {
        "result": str(result_dir),
        "collected": len(terms),
        "bilingual_definitions": f"{bilingual}/{len(terms)}",
        "evidence_rows": len(evidence),
        "evidence_with_source_fidelity": f"{with_version}/{len(evidence)}",
        "evidence_with_specific_anchor": f"{specific}/{len(evidence)}",
        "deprecations": len(deprecations),
        "deprecation_redirects": redirects,
        "ambiguity_guards": len(ambiguities),
        "terms_with_guard_coverage": f"{guard_coverage}/{len(terms)}",
        "index_reproducible": reproducible,
    }


def package_metrics(package_root):
    package_root = Path(package_root)
    results = {}
    for case_dir in sorted((package_root / "results").glob("C*")):
        if (case_dir / "terms.json").is_file():
            results[case_dir.name] = case_metrics(case_dir)
    return {"package": str(package_root), "cases": results}


def main():
    parser = argparse.ArgumentParser(description="Reproducible coverage metrics for generated results")
    parser.add_argument("--result", help="one case result directory")
    parser.add_argument("--package", help="a package root containing results/C01..C03")
    args = parser.parse_args()
    if args.result:
        print(json.dumps(case_metrics(args.result), ensure_ascii=False, indent=2))
    elif args.package:
        print(json.dumps(package_metrics(args.package), ensure_ascii=False, indent=2))
    else:
        parser.error("pass --result DIR or --package ROOT")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
