#!/usr/bin/env python3
"""Deterministic dedup candidate hints from an assertion draft (HINTS ONLY).

This tool produces lexical/structural candidate clusters so the reading Agent
can review them and author `dedup_decisions` (kept / merged / rejected) in the
draft. It NEVER treats similarity as semantic equivalence, NEVER auto-merges,
and NEVER deletes assertions. Binding-aware caution signals (for example
`one_side_unlocated`) are added by `review_export.py`.

Usage:
  python3 -B scripts/dedup_candidates.py --draft work/assertions.json
  python3 -B scripts/dedup_candidates.py --draft work/assertions.json --out work/dedup_candidates.json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
PKG_ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import review_export  # noqa: E402


def build_payload(draft, threshold=0.72):
    assertions = draft.get("assertions") if isinstance(draft, dict) else []
    if not isinstance(assertions, list):
        assertions = []
    clusters = review_export.generate_dedup_candidates(assertions, threshold=threshold)
    for cluster in clusters:
        cluster["binding_status_checked"] = False
        cluster["note"] = (
            "Lexical/structural hint only (not semantic equivalence). "
            "Review the pair(s), then record kept/merged/rejected with rationale and "
            "located evidence in the draft's dedup_decisions before review_export.py."
        )
    return {
        "candidate_only": True,
        "auto_merge_applied": False,
        "requires_agent_review": True,
        "binding_status_checked": False,
        "lexical_similarity_threshold": threshold,
        "draft_case_id": draft.get("case_id") if isinstance(draft, dict) else None,
        "synthetic_notice": ("Candidate hints are deterministic lexical/structural signals only; "
                             "similarity is never treated as equivalence."),
        "candidate_clusters": clusters,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--draft", required=True)
    ap.add_argument("--out", default=None, help="Optional JSON output path; stdout if omitted")
    ap.add_argument("--threshold", type=float, default=0.72)
    args = ap.parse_args()
    draft = json.loads(pathlib.Path(args.draft).read_text(encoding="utf-8"))
    payload = build_payload(draft, threshold=args.threshold)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        out = pathlib.Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    clusters = payload["candidate_clusters"]
    print(f"dedup_candidates: clusters={len(clusters)} pairs={sum(len(c['pairwise']) for c in clusters)} "
          f"auto_merge_applied=false requires_agent_review=true", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
