#!/usr/bin/env python3
"""evidence_check.py -- independently re-verify every quoted slice and derive its tier.

  python3 scripts/evidence_check.py --work /app/work --output /app/output

The plan's own cached quote_check is ignored: this script re-reads the material
text and re-locates each slice (rule A03/A05). The evidence tier comes from where
the slice actually occurs in the material, not from what the plan claimed (rule A04).
Always exit 0.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import deck_common as dc                              # noqa: E402


def tier_from_location(material: dict, quote: str) -> dict:
    """Tier = the location class that actually contains the slice."""
    hits = []
    for unit in material.get("units") or []:
        if dc.locate_quote(unit.get("text", ""), quote)["state"] == "verified":
            hits.append(unit)
    if not hits:
        return {"tier": None, "location_class": "none", "units": []}
    best = min(hits, key=lambda u: (u.get("tier", 9), u.get("unit_id", "")))
    return {"tier": best.get("tier"), "location_class": {"1": "table_figure_appendix",
                                                         "2": "body_sentence",
                                                         "3": "abstract",
                                                         "4": "metadata_or_label",
                                                         "5": "filename_only"}.get(str(best.get("tier")),
                                                                                   "body_sentence"),
            "units": [u.get("unit_id") for u in hits[:4]], "kinds": sorted({u.get("kind") for u in hits})}


def check(work: pathlib.Path, output: pathlib.Path, policy: dict) -> dict:
    plan = dc.read_json(work / "slide-plan.json", {}) or {}
    material = dc.read_json(work / "material-index.json", {}) or {}
    limits = policy.get("thresholds", {})
    met_tier_max = int(limits.get("met_tier_max", 2))
    scopes = material.get("scopes") or {}
    full_text = material.get("full_text", "")
    structured_units = dc.structured_quote_texts(material, policy)
    pages = []
    verified = misplaced = not_found = unverifiable = 0
    for slide in plan.get("slides", []):
        refs = []
        for ref in slide.get("sources", []):
            locator = str(ref.get("locator") or "")
            scope_key = locator.split("¶")[0]
            scope_body = scopes.get(scope_key, "")
            if not scope_body:
                scope_body = _best_scope(scopes, locator)
            quote = str(ref.get("quote") or "")
            primary = dc.quote_check(quote, scope_body, full_text, policy,
                                     structured_texts=structured_units)
            # independent second pass: containment against the whole material
            anywhere = dc.locate_quote(full_text, quote)
            located = tier_from_location(material, quote)
            tier = located["tier"] if located["tier"] is not None else ref.get("tier", 4)
            tier_ok = isinstance(tier, int) and tier <= met_tier_max
            if primary["state"] == "verified" and not tier_ok:
                state = "pending_recheck"
                reason = ("tier %s > met_tier_max %d: the slice is real but too shallow to carry "
                          "the claim (rule A04)" % (tier, met_tier_max))
            elif primary["state"] == "verified":
                state, reason = "verified", primary["reason"]
            elif primary["state"] == "misplaced":
                state, reason = "misplaced", primary["reason"]
            elif primary["state"] in ("not_found", "unverifiable"):
                state, reason = primary["state"], primary["reason"]
            else:
                state, reason = "unverifiable", primary["reason"]
            verified += state == "verified"
            misplaced += state == "misplaced"
            not_found += state == "not_found"
            unverifiable += state == "unverifiable"
            refs.append({"id": ref.get("id"), "locator": locator, "quote": quote,
                         "quote_chars": len(dc.normalise_ws(quote)),
                         "unit_id": ref.get("unit_id"),
                         "claimed_tier": ref.get("tier"),
                         "computed_tier": tier, "tier_location_class": located["location_class"],
                         "tier_ok": tier_ok, "state": state, "reason": reason,
                         "found_anywhere": anywhere["state"] == "verified",
                         "independent": True})
        page_state = "verified"
        states = [r["state"] for r in refs]
        if not refs:
            page_state = "no_locator"
        elif "not_found" in states or "unverifiable" in states:
            page_state = "pending_recheck"
        elif "misplaced" in states:
            page_state = "pending_recheck"
        elif "pending_recheck" in states:
            page_state = "pending_recheck"
        pages.append({"page": slide.get("index"), "slide_type": slide.get("slide_type"),
                      "claim": slide.get("claim"), "role": slide.get("role"),
                      "locator_kinds": sorted({r["locator"].split("#")[0] for r in refs}),
                      "page_state": page_state, "references": refs})
    payload = {"schema": "editable-academic-deck-evidence-map/v1",
               "policy_sha256": dc.policy_sha256(),
               "met_tier_max": met_tier_max,
               "quote_min_chars": limits.get("quote_min_chars"),
               "totals": {"verified": verified, "misplaced": misplaced, "not_found": not_found,
                          "unverifiable": unverifiable, "references": verified + misplaced + not_found + unverifiable},
               "pages": pages,
               "note_zh": ("切片复检在引用范围内进行；misplaced/not_found/层级过低一律封顶为待复核，"
                           "编造的片段无法通过（规则 A04/A05）。"),
               "independence": {"recomputed_from": str(work / "material-index.json"),
                                "ignores_plan_cache": True}}
    dc.write_json(work / "evidence-map.json", payload)
    dc.write_json(output / "evidence-map.json", payload)
    return payload


def _best_scope(scopes: dict, locator: str) -> str:
    key = locator.split("#")[-1].split("¶")[0]
    for scope, body in scopes.items():
        if scope.endswith(key):
            return body
    for scope, body in scopes.items():
        if key and key in scope:
            return body
    return ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Independent slice re-verification (advisory, exit 0).")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = dc.load_policy()
    payload = check(pathlib.Path(args.work), pathlib.Path(args.output), policy)
    print(json.dumps(payload["totals"], ensure_ascii=False) if args.json else
          "evidence_check: %s" % json.dumps(payload["totals"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
