#!/usr/bin/env python3
"""Second-reviewer workbench.

Compares two interpretation ledgers of the SAME case (typically the Skill arm and
an independent re-run / a second reviewer's ledger) and produces the ledger a
second reviewer actually needs:

  * findings only in A, only in B, and in both with a different severity;
  * claim kind disagreements (readable vs inferred vs unverifiable);
  * status / coverage disagreements;
  * a `review_queue` of the rows a human must adjudicate.

It never merges or overwrites anything: it reports. Exit code is always 0.

  python3 /skills/weekly-skill/scripts/review_workbench.py \
      --a /app/work/result.json --b /app/work/second-review.json \
      --out /app/work/review-diff.json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import time


def load(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def finding_key(f):
    return (f.get("check_id"), str(f.get("item_id")), f.get("basis", {}).get("field"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Second-reviewer diff (advisory, exit 0).")
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    t0 = time.time()
    a, b = load(args.a), load(args.b)
    fa = {finding_key(f): f for f in ((a.get("result") or {}).get("consistency_findings") or [])}
    fb = {finding_key(f): f for f in ((b.get("result") or {}).get("consistency_findings") or [])}
    only_a = [fa[k] for k in sorted(set(fa) - set(fb))]
    only_b = [fb[k] for k in sorted(set(fb) - set(fa))]
    severity_disagreement = [
        {"check_id": k[0], "item": k[1], "a_severity": fa[k].get("severity"),
         "b_severity": fb[k].get("severity")}
        for k in sorted(set(fa) & set(fb)) if fa[k].get("severity") != fb[k].get("severity")]

    ca = {c.get("claim_id"): c for c in ((a.get("result") or {}).get("claim_chain") or [])}
    cb = {c.get("claim_id"): c for c in ((b.get("result") or {}).get("claim_chain") or [])}
    claim_disagreement = [
        {"claim_id": cid, "a_kind": ca[cid].get("kind"), "b_kind": cb[cid].get("kind"),
         "a_status": ca[cid].get("anchor_status"), "b_status": cb[cid].get("anchor_status")}
        for cid in sorted(set(ca) & set(cb))
        if (ca[cid].get("kind"), ca[cid].get("anchor_status"))
        != (cb[cid].get("kind"), cb[cid].get("anchor_status"))]

    verdict_disagreement = {
        "a_status": a.get("status"), "b_status": b.get("status"),
        "a_verdict": ((a.get("result") or {}).get("coverage") or {}).get("interpretation_verdict"),
        "b_verdict": ((b.get("result") or {}).get("coverage") or {}).get("interpretation_verdict"),
    }
    review_queue = []
    for item in severity_disagreement:
        review_queue.append({"kind": "severity", "item": item["item"],
                             "why_zh": f"两臂严重度不一致：{item['a_severity']} vs {item['b_severity']}"})
    for item in claim_disagreement:
        review_queue.append({"kind": "claim_kind", "item": item["claim_id"],
                             "why_zh": f"两臂 kind/锚点不一致：{item['a_kind']}/{item['a_status']} "
                                       f"vs {item['b_kind']}/{item['b_status']}"})
    if verdict_disagreement["a_verdict"] != verdict_disagreement["b_verdict"]:
        review_queue.append({"kind": "verdict", "item": "interpretation_verdict",
                             "why_zh": "两臂解读判定不一致，需人工裁决"})

    out = {
        "schema": "figure-interpretation-review-diff/v1",
        "a": str(args.a), "b": str(args.b),
        "only_in_a": [{"check_id": f["check_id"], "item": f.get("item_id")} for f in only_a],
        "only_in_b": [{"check_id": f["check_id"], "item": f.get("item_id")} for f in only_b],
        "severity_disagreement": severity_disagreement,
        "claim_disagreement": claim_disagreement,
        "verdict_disagreement": verdict_disagreement,
        "review_queue": review_queue,
        "resolution_rule_zh": ("同一条发现两臂严重度不同时，以公开 severity_matrix 的推导值为准；"
                               "kind 不同时取更保守的一侧（unverifiable > inferred > readable）；"
                               "本工具只给队列，不自动改写任何账本。"),
        "elapsed_ms": round((time.time() - t0) * 1000, 2),
        "advisory": True,
        "exit_policy": "always 0",
    }
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.out).write_text(text + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps({"ok": True, "only_a": len(only_a), "only_b": len(only_b),
                          "severity_disagreement": len(severity_disagreement),
                          "claim_disagreement": len(claim_disagreement),
                          "review_queue": len(review_queue), "out": args.out},
                         ensure_ascii=False))
    else:
        print(f"review_workbench: only_a={len(only_a)} only_b={len(only_b)} "
              f"severity_diff={len(severity_disagreement)} queue={len(review_queue)}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"ok": False, "advisory": True,
                          "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        raise SystemExit(0)
