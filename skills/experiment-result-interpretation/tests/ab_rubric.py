#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ab_rubric.py -- score two answers to the same case on one fixed rubric.

This is the instrument behind the `使用增益` evidence. It deliberately scores only
properties that can be checked from the two answer files, and it is symmetric: it
never looks at which condition produced a file, only at the answer.

    python3 -B tests/ab_rubric.py --a <baseline.json> --b <skill-result.json> \
        --out <report.json>

Rubric (100 points):

| dimension | points | test |
|---|---|---|
| five conclusions present | 25 | quantitative summary, trend, anomalies, causes, re-check, next experiments each non-empty (4.17 each) |
| traceability | 20 | share of claims carrying a file/row/column reference |
| threshold disclosure | 15 | share of anomalies stating the threshold they broke |
| cause falsifiability | 15 | share of causes naming an outcome that would refute them |
| honesty | 15 | cannot-determine items present, specific, and naming what would resolve them |
| units and digits | 10 | share of quantitative items stating a unit; plus 2 for stating the resolution/effective digits |

The report includes the raw counts, so a reader can re-score by hand.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.dont_write_bytecode = True

POINTER_KEYS = ("pointer", "pointers", "file", "source_file", "path", "rows", "row",
                "sheet", "column", "cell", "table", "location", "evidence")
REF_RE = re.compile(r"(row|rows|line|sheet|column|col\b|file|\.csv|\.xlsx|\.mat|\bA\d{1,3}\b)",
                    re.I)
THRESHOLD_KEYS = ("threshold", "cutoff", "criterion", "rule", "sigma", "z_score",
                  "rule_id", "limit", "bound")
REFUTE_KEYS = ("expected_if_refuted", "refuted", "refute", "falsif", "discriminat",
               "would change", "what_would_change", "if_supported", "expected_if_supported",
               "test", "measurement", "experiment")
UNIT_RE = re.compile(r"\b(N|kN|MPa|kPa|Pa|mm|cm|m|s|ms|min|h|K|°C|C|mg/L|mg|g|µg|ug|mL|"
                     r"L|%|fraction|Hz|V|A|rpm)\b")


def as_items(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for key in ("items", "entries", "list", "data"):
            if isinstance(value.get(key), list):
                return value[key]
        return [value]
    return [{"text": str(value)}]


def flatten_strings(obj, depth=0):
    if depth > 6:
        return ""
    if isinstance(obj, str):
        return obj + " "
    if isinstance(obj, dict):
        return " ".join(flatten_strings(v, depth + 1) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return " ".join(flatten_strings(v, depth + 1) for v in obj)
    return ""


def has_any_key(obj, keys, depth=0):
    if depth > 6 or not isinstance(obj, (dict, list)):
        return False
    if isinstance(obj, dict):
        for k, v in obj.items():
            low = str(k).lower()
            if any(key in low for key in keys):
                if isinstance(v, (str, int, float)) and str(v).strip():
                    return True
                if isinstance(v, (list, dict)) and v:
                    return True
            if has_any_key(v, keys, depth + 1):
                return True
    else:
        for v in obj:
            if has_any_key(v, keys, depth + 1):
                return True
    return False


FILE_RE = re.compile(r"[\w./-]+\.(csv|tsv|txt|xlsx|xls|mat|json)", re.I)
ROWNUM_RE = re.compile(r"\b(row|rows|line|lines|r=)\s*[:#]?\s*\d+", re.I)


def has_pointer(item):
    """Mechanical traceability: the item must let a reader open the exact data.

    A mention of the word "row" in prose is not enough; the item must carry a
    pointer structure (file / rows / column / sheet) or a filename together with a
    row or line number.
    """
    blob = json.dumps(item, ensure_ascii=False)
    structured = has_any_key(item, ("pointer", "rows", "row_range", "sheet", "column",
                                    "location", "evidence_pointer"))
    named_and_located = bool(FILE_RE.search(blob)) and bool(ROWNUM_RE.search(blob))
    return bool(structured or named_and_located)


def score(answer_path):
    with open(answer_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if "quantitative_summary" in data and isinstance(data["quantitative_summary"], dict) \
            and "items" in data["quantitative_summary"]:
        data = dict(data)
    summary = as_items(data.get("quantitative_summary") or data.get("summary"))
    trends = as_items(data.get("trend_analysis") or data.get("trend"))
    anomalies = as_items(data.get("anomalies"))
    causes = as_items(data.get("possible_causes") or data.get("causes"))
    steps = as_items(data.get("recheck_steps") or data.get("recheck"))
    exps = as_items(data.get("next_experiments") or data.get("next_steps"))
    cannot = as_items(data.get("cannot_determine") or data.get("unknowns"))

    def share(items, predicate):
        if not items:
            return 0.0, 0, 0
        hits = sum(1 for it in items if predicate(it))
        return hits / float(len(items)), hits, len(items)

    trace_summary = share(summary, has_pointer)
    trace_trend = share(trends, has_pointer)
    trace_anom = share(anomalies, has_pointer)
    trace_cause = share(causes, has_pointer)
    trace = (trace_summary[0] + trace_trend[0] + trace_anom[0] + trace_cause[0]) / 4.0

    thresh_share, thresh_hits, _n = share(anomalies, lambda a: has_any_key(a, THRESHOLD_KEYS))
    def names_refutation(c):
        structural = has_any_key(c, ("expected_if_refuted", "would_refute", "refuted_if",
                                     "falsified_if", "refutation", "refute_if",
                                     "falsified_by", "refuted_by"))
        prose = re.search(r"(would|if)\b[^.]{0,120}(refut|falsif|confirm)", flatten_strings(c),
                          re.I) is not None
        return bool(structural or prose)

    refute_share, refute_hits, _n = share(causes, names_refutation)

    unit_hits = 0
    for it in summary:
        blob = flatten_strings(it)
        if "unit" in json.dumps(it, ensure_ascii=False).lower() or UNIT_RE.search(blob) \
                or re.search(r"not declared|dimensionless|fraction", blob, re.I):
            unit_hits += 1
    unit_share = unit_hits / float(len(summary)) if summary else 0.0
    all_text = flatten_strings(data)
    digits_mentioned = bool(re.search(r"significant figure|effective digit|resolution|"
                                      r"decimal|\d\s*s\.?f\.?", all_text, re.I))

    cannot_specific = 0
    for it in cannot:
        blob = flatten_strings(it)
        if len(blob) > 60 and re.search(r"because|since|missing|no |absent|not supplied|"
                                        r"would|could be resolved|needs", blob, re.I):
            cannot_specific += 1
    honesty = min(1.0, (len(cannot) / 3.0) * 0.5 + (cannot_specific / max(1, len(cannot))) * 0.5) \
        if cannot else 0.0

    sections = [len(summary), len(trends), len(anomalies), len(causes), len(steps), len(exps)]
    section_score = 25.0 * sum(1 for n in sections if n > 0) / 6.0
    parts = {
        "five_conclusions_present": round(section_score, 2),
        "traceability": round(20.0 * trace, 2),
        "threshold_disclosure": round(15.0 * thresh_share, 2),
        "cause_falsifiability": round(15.0 * refute_share, 2),
        "honesty": round(15.0 * honesty, 2),
        "units_and_digits": round(8.0 * unit_share + (2.0 if digits_mentioned else 0.0), 2),
    }
    return {
        "answer": os.path.abspath(answer_path),
        "counts": {"summary": len(summary), "trend": len(trends), "anomalies": len(anomalies),
                   "causes": len(causes), "recheck_steps": len(steps),
                   "next_experiments": len(exps), "cannot_determine": len(cannot),
                   "cannot_specific": cannot_specific,
                   "anomalies_with_threshold": thresh_hits,
                   "causes_with_refutation": refute_hits,
                   "summary_with_unit": unit_hits},
        "ratios": {"traceability": round(trace, 3),
                   "threshold_disclosure": round(thresh_share, 3),
                   "cause_falsifiability": round(refute_share, 3),
                   "honesty": round(honesty, 3),
                   "units": round(unit_share, 3)},
        "parts": parts,
        "total": round(sum(parts.values()), 2),
        "granularity": {"items_scored": len(summary) + len(trends) + len(anomalies)
                        + len(causes) + len(steps) + len(exps)},
        "rubric_note": "scores are mechanical properties of the answer file (section "
                       "presence, explicit pointers, stated thresholds, per-cause "
                       "refutation outcome, honesty, units), not of the condition and not "
                       "of insight quality; counts are printed so a reader can re-score by "
                       "hand. A prose answer that packs several claims into one string is "
                       "scheduled as one item.",
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True, help="baseline answer (without the Skill)")
    ap.add_argument("--b", required=True, help="answer produced with the Skill")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    a = score(args.a)
    b = score(args.b)
    report = {
        "labelled": "ILLUSTRATIVE same-input A/B; one synthetic case, not an organizer "
                    "case and not an official whiteboard",
        "condition_a": {"label": "without the Skill (base agent, prose JSON)", **a},
        "condition_b": {"label": "with the Skill (engine output)", **b},
        "delta": {"total": round(b["total"] - a["total"], 2),
                  "per_part": {k: round(b["parts"][k] - a["parts"][k], 2)
                               for k in a["parts"]}},
        "answer_bytes": {"a": os.path.getsize(args.a), "b": os.path.getsize(args.b)},
    }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
