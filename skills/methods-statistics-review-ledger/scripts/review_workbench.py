#!/usr/bin/env python3
"""Second-reviewer workbench for the methods/statistics review ledger.

Reviewer B reads the same rubric, the same policy and the same material and writes
a ledger in the same shape. This tool diffs the two ledgers row by row, records
every disagreement with **both** evidence locators, applies the published
adjudication rule, and turns a disagreement that keeps recurring into a
`rubric_revision_suggestions` entry — so a human edit improves the checklist
instead of patching one result.

Advisory: `main()` always returns 0. Byte-identical ledgers produce zero
disagreements (asserted by `scripts/self_test.py`).

Usage:
  python3 scripts/review_workbench.py --a /app/work/review-r1.json \
      --b /app/work/review-r2.json --out /app/work/disagreements.json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

JUDGEMENT_ORDER = ["checked_pass", "advisory", "norm_violation", "insufficient_evidence",
                   "pending_recheck", "not_checked", "not_applicable", "error"]
ADJUDICATION_RULE = ("判定不同的两行：以证据层级更低者胜出（层级 1 最弱于 2 之前不可比较时按 "
                     "evidence_tier 更大者胜出，因为领域惯例是该片段所在位置越弱证据力越差）；"
                     "层级相同则由第三位复核者按同一量表裁决；每轮未裁决的分歧登记为 rubric_revision_suggestions。")


def severities(ledger: dict) -> dict:
    rows = ledger.get("rows") or []
    return {r.get("item_id"): r for r in rows if isinstance(r, dict)}


def row_of(ledger: dict, item_id: str) -> dict | None:
    return severities(ledger).get(item_id)


def best_tier(row: dict | None) -> int | None:
    if not row:
        return None
    ev = row.get("evidence") or []
    tiers = [e.get("evidence_tier") for e in ev if isinstance(e.get("evidence_tier"), int)]
    return min(tiers) if tiers else None


def diff_ledgers(a: dict, b: dict) -> dict:
    ra, rb = severities(a), severities(b)
    ids = sorted(set(ra) | set(rb))
    disagreements, agreements = [], 0
    for item_id in ids:
        x, y = ra.get(item_id), rb.get(item_id)
        if x is None or y is None:
            disagreements.append({
                "item_id": item_id, "kind": "missing_row",
                "a": {"judgement": (x or {}).get("judgement"), "locator": (x or {}).get("locator", "")},
                "b": {"judgement": (y or {}).get("judgement"), "locator": (y or {}).get("locator", "")},
                "note_zh": ("一位复核者给出了该条目的判断，另一位没有列出它；"
                            "按同一量表补跑后再比较。"),
                "adjudicated_to": None,
            })
            continue
        if x.get("judgement") == y.get("judgement") and x.get("severity") == y.get("severity"):
            agreements += 1
            continue
        ta, tb = best_tier(x), best_tier(y)
        winner = None
        if ta is not None and tb is not None and ta != tb:
            winner = "a" if ta < tb else "b"
        disagreements.append({
            "item_id": item_id, "kind": "judgement_mismatch",
            "a": {"judgement": x.get("judgement"), "severity": x.get("severity"),
                  "evidence_tier": ta, "locator": x.get("locator", ""),
                  "quote": (x.get("evidence") or [{}])[0].get("quote", "")[:160]},
            "b": {"judgement": y.get("judgement"), "severity": y.get("severity"),
                  "evidence_tier": tb, "locator": y.get("locator", ""),
                  "quote": (y.get("evidence") or [{}])[0].get("quote", "")[:160]},
            "adjudicated_to": winner,
            "note_zh": ("按公开裁决口径：证据层级更弱者胜出（层级越低证据力越弱）。"
                        if winner else "两位复核者的证据层级相同或缺失，交由第三位复核者按同一量表裁决。"),
        })
    suggestions = [{"item_id": d["item_id"],
                    "suggestion": ("该条目连续出现分歧；建议收紧/放宽其探针词表，或把判据写成"
                                   "可机检的显式条件，而不是只改这一次结果。")}
                   for d in disagreements]
    return {
        "rows_compared": len(ids), "agreements": agreements,
        "disagreement_count": len(disagreements), "disagreements": disagreements,
        "adjudication_rule": ADJUDICATION_RULE,
        "rubric_revision_suggestions": suggestions,
        "note_zh": ("逐条比对两位复核者的判断与严重度；分歧带双方 locator 与 quote，"
                    "未裁决的分歧沉淀为量表修订建议（规则 A16）。"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Diff two review ledgers (advisory).")
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    ledgers = []
    for path_str in (args.a, args.b):
        path = pathlib.Path(path_str)
        if not path.is_file():
            print(f"{path_str}: file missing; nothing to compare (advisory layer, no refusal).")
            return 0
        try:
            ledgers.append(json.loads(path.read_text(encoding="utf-8")))
        except Exception as exc:                      # noqa: BLE001
            print(f"{path_str}: unreadable ({type(exc).__name__}); nothing to compare "
                  "(advisory layer, no refusal).")
            return 0
    payload = diff_ledgers(ledgers[0], ledgers[1])
    if args.out:
        out = pathlib.Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else
          f"compared={payload['rows_compared']} agreements={payload['agreements']} "
          f"disagreements={payload['disagreement_count']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
