#!/usr/bin/env python3
"""Same-input A/B scoring for the cross-document comparison matrix.

Two stored arms on the **same input** are compared:

  arm A (baseline) = the same workorder + corpus given to a base agent, whose one-pass
                     output is stored next to the example and labelled
                     ``_illustrative_notice``;
  arm B (skill)    = the ledger this Skill produces on that same input.

Nothing here is scored by prose.  Every sub-score is a property that can be recomputed
from the two stored arms **and from the real material**, using the statement's own
published sub-weights (``thresholds.ab_dimension_weights`` / ``*_subweights`` in
``resources/comparison-policy.json``):

* how much of the declared field matrix actually carries a value;
* how much of that can be re-located by a third party (the slice is searched in the
  named document, independently of the arm's own verdict);
* whether the arm publishes a comparability verdict per axis, a published pooling
  decision, a derived severity, and the closed vocabularies.

The totals are **illustrative values only**: they measure how much verifiable
comparison machinery each arm carries, not how good its science is and not a platform
score.  The platform's own base-arm comparison is the only binding one.

Advisory: ``main()`` always returns 0.

Usage:
  python3 scripts/ab_harness.py \
      --a evidence/ab/arm-A/EX01/result.json \
      --b examples/example-case/EX01/illustrative/result-skill.json --json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import evidence_check as ev  # noqa: E402

POLICY_PATH = ROOT / "resources" / "comparison-policy.json"
ILLUSTRATIVE_NOTE = (
    "ILLUSTRATIVE ONLY — these totals measure how much of the published comparison "
    "machinery each arm carries (declared-field coverage, third-party re-locatable "
    "evidence, published comparability/ pooling/severity records). They are not "
    "platform scores, not official case results and not an official whiteboard. On thin "
    "material the honest skill arm abstains, which counts as full credit for "
    "verifiability while the scientific verdict stays insufficient_evidence."
)
CELL_HINT_KEYS = ("field_id", "field", "field_name", "attribute", "dimension_field",
                  "cell_id", "key")
DOC_KEY = re.compile(r"^(?:D|DOC|S|P)?[0-9]{1,3}$")
GROUP_KEYS = ("cells", "by_document", "per_document", "values", "columns", "documents")
# A base agent names its own fields, so scoring completeness against our dictionary would
# be unfair without a synonym bridge.  This table maps common phrasings onto the canonical
# field ids before coverage is measured (both arms go through it).
FIELD_SYNONYMS = {
    "pollutant": "pollutant_identity", "pollutant_identity": "pollutant_identity",
    "dye": "pollutant_identity", "target": "pollutant_identity",
    "object": "object_class", "object_class": "object_class", "study_object": "object_class",
    "sample_size": "sample_size", "n": "sample_size", "replicates": "sample_size",
    "dataset": "dataset_id", "dataset_id": "dataset_id", "dataset_version": "dataset_version",
    "version": "dataset_version", "medium": "medium", "matrix": "medium",
    "method": "method_family", "method_family": "method_family", "process": "method_family",
    "catalyst": "catalyst_identity", "material": "catalyst_identity",
    "catalyst_identity": "catalyst_identity", "photocatalyst": "catalyst_identity",
    "comparator": "comparator", "baseline": "comparator", "control": "comparator",
    "analysis": "analysis_method", "analysis_method": "analysis_method",
    "measurement": "analysis_method", "quantification": "analysis_method",
    "concentration": "initial_concentration", "c0": "initial_concentration",
    "initial_concentration": "initial_concentration",
    "dosage": "catalyst_dosage", "loading": "catalyst_dosage",
    "catalyst_dosage": "catalyst_dosage", "dose": "catalyst_dosage",
    "ph": "ph", "temperature": "temperature", "temp": "temperature",
    "light": "light_source", "light_source": "light_source", "lamp": "light_source",
    "irradiance": "light_source", "illumination": "light_source",
    "time": "reaction_time", "duration": "reaction_time", "reaction_time": "reaction_time",
    "metric": "metric_name", "metric_name": "metric_name", "indicator": "metric_name",
    "metric_definition": "metric_definition", "estimand": "metric_definition",
    "value": "metric_value", "metric_value": "metric_value", "result": "metric_value",
    "unit": "metric_unit", "metric_unit": "metric_unit", "units": "metric_unit",
    "direction": "metric_direction", "metric_direction": "metric_direction",
    "conclusion": "claim_direction", "claim": "claim_direction",
    "claim_direction": "claim_direction", "outcome": "claim_direction",
    "claim_strength": "claim_strength", "strength": "claim_strength",
    "limitation": "stated_limitation", "limitations": "stated_limitation",
    "stated_limitation": "stated_limitation",
}


def canonical_field(name: str) -> str:
    key = str(name or "").strip().lower().replace("-", "_").replace(" ", "_")
    return FIELD_SYNONYMS.get(key, key)


def load_policy(path: pathlib.Path | str | None = None) -> dict:
    return json.loads(pathlib.Path(path or POLICY_PATH).read_text(encoding="utf-8"))


def _walk(node, path=""):
    yield path, node
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _walk(value, f"{path}.{key}" if path else key)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk(value, f"{path}[{index}]")


def extract_cells(payload: dict, document_ids: list[str] | None = None) -> list[dict]:
    """Tolerantly find the comparison cells in either arm's shape.

    Two shapes are recognised, so neither arm is charged for its layout:

    * **flat**: one dict per (field, document) with a value and a locator;
    * **grouped**: one dict per field carrying a mapping ``{document_id: {value, ...}}``,
      which is flattened into the same flat cell list before scoring.
    """
    known_docs = set(document_ids or [])
    best: list[dict] = []
    for _path, node in _walk(payload):
        if not isinstance(node, list) or len(node) < 4:
            continue
        dicts = [item for item in node if isinstance(item, dict)]
        if len(dicts) < 4:
            continue
        keys = set().union(*[set(item) for item in dicts])
        # grouped shape
        group_key = next((k for k in GROUP_KEYS if k in keys), None)
        if group_key:
            grouped: list[dict] = []
            for item in dicts:
                bucket = item.get(group_key)
                if not isinstance(bucket, dict):
                    continue
                for doc_id, inner in bucket.items():
                    if not isinstance(inner, dict):
                        continue
                    if known_docs and doc_id not in known_docs and not DOC_KEY.match(str(doc_id)):
                        continue
                    if not DOC_KEY.match(str(doc_id)) and not known_docs:
                        continue
                    flat = dict(inner)
                    flat.setdefault("source_document_id", doc_id)
                    for hint in CELL_HINT_KEYS:
                        if hint not in flat and item.get(hint) is not None:
                            flat[hint] = item[hint]
                    grouped.append(flat)
            if len(grouped) >= 4 and len(grouped) > len(best):
                best = grouped
            continue
        # flat shape
        if not (keys & set(CELL_HINT_KEYS)):
            continue
        if not any(("value" in item) or ("quote" in item) for item in dicts):
            continue
        if len(dicts) > len(best):
            best = dicts
    return best


def _doc_of(cell: dict) -> str:
    for key in ("source_document_id", "source_doc_id", "document_id", "doc_id", "document",
                "source_document", "doc"):
        value = cell.get(key)
        if isinstance(value, str) and value:
            return value
        if isinstance(value, dict) and isinstance(value.get("source_document_id"), str):
            return value["source_document_id"]
    return ""


def _field_of(cell: dict) -> str:
    for key in ("field_id", "field", "field_name", "attribute", "dimension_field"):
        value = cell.get(key)
        if isinstance(value, str) and value:
            return canonical_field(value)
    return ""


def _quote_of(cell: dict) -> str:
    for key in ("quote", "verbatim_quote", "verbatim", "snippet", "evidence_quote",
                "source_snippet", "text", "slice"):
        value = cell.get(key)
        if isinstance(value, str) and len(value) > 20:
            return value
        if isinstance(value, list) and value and isinstance(value[0], dict):
            inner = value[0].get("quote") or value[0].get("snippet") or ""
            if isinstance(inner, str) and len(inner) > 20:
                return inner
    return ""


def _is_reported(cell: dict) -> bool:
    status = str(cell.get("value_status") or cell.get("status") or "").lower()
    if status in ("not_reported", "unreadable", "not_applicable", "missing", "unreported"):
        return False
    for key in ("value", "cell_value", "reported_value", "answer"):
        if cell.get(key) not in (None, "", [], {}):
            return True
    return False


def _paragraph_of(cell: dict) -> str:
    for key in ("paragraph_id", "para_id", "paragraph", "locator", "location",
                "paragraph_ref"):
        value = cell.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def score_arm(payload: dict, policy: dict, indexes: dict | None,
              workorder: dict | None) -> dict:
    thresholds = policy["thresholds"]
    field_ids = {f["field_id"] for f in policy["fields"]}
    group_ids = {g["group_id"] for g in policy["field_groups"]}
    axis_ids = {a["axis_id"] for a in policy["comparability_axes"]}
    checkpoint_ids = {c["checkpoint_id"] for c in policy["core_checkpoints"]}
    documents: list[str] = []
    if workorder:
        documents = [d.get("source_document_id") for d in workorder.get("documents", [])]
    cells = extract_cells(payload, documents)
    n_fields = len(field_ids)
    n_docs = len(documents) or len({_doc_of(c) for c in cells if _doc_of(c)}) or 1
    reported = [c for c in cells if _is_reported(c)]
    fields_named = {_field_of(c) for c in reported if _field_of(c)}
    groups_covered = {f["group"] for f in policy["fields"] if f["field_id"] in fields_named}
    axes_covered = {f.get("axis") for f in policy["fields"]
                    if f["field_id"] in fields_named and f.get("axis")}
    located = [c for c in reported if _paragraph_of(c)]
    quoted = [c for c in reported if _quote_of(c)]
    verified = 0
    if indexes:
        for cell in quoted:
            index = indexes.get(_doc_of(cell))
            if not index:
                continue
            others = {k: v for k, v in indexes.items() if k != _doc_of(cell)}
            verdict = ev.check_quote(_quote_of(cell), index, _paragraph_of(cell), others,
                                     thresholds["quote_min_chars"])
            if verdict.get("status") in ("verified", "misplaced"):
                verified += 1
    elif quoted:
        verified = 0

    blob = json.dumps(payload, ensure_ascii=False)
    publishes_axes = any(token in blob for token in policy["comparability_verdict"]) and \
        any(f'"{axis}"' in blob or f"'axis': '{axis}'" in blob for axis in axis_ids)
    publishes_pooling = any(token in blob for token in policy["pooling_verdict"])
    publishes_agreement = any(token in blob for token in policy["agreement_verdict"])
    publishes_severity = "severity" in blob and any(level in blob
                                                    for level in policy["severity_levels"])
    publishes_recomputation = any(check["check_id"] in blob
                                  for check in policy["numeric_checks"])
    publishes_checkpoints = sum(1 for cid in checkpoint_ids if cid in blob)
    contract_required = payload.get("required_contract_fields") or \
        (workorder or {}).get("output_contract", {}).get("required") or \
        ["case_id", "status", "result", "evidence", "uncertainties", "changes"]
    contract_present = [f for f in contract_required if f in payload]
    states_published = sum(1 for state in ("pending_recheck", "not_checked",
                                           "not_applicable") if state in blob)

    def clamp01(value: float) -> float:
        return max(0.0, min(1.0, value))

    coverage = len(fields_named) / n_fields if n_fields else 0.0
    locatable = (verified / len(quoted)) if quoted else 0.0
    sub = thresholds
    effectiveness = {
        "task_completion": round(sub["effectiveness_subweights"]["task_completion"]
                                 * clamp01(coverage), 4),
        "correctness": round(sub["effectiveness_subweights"]["correctness"]
                             * clamp01(locatable), 4),
        "completeness": round(sub["effectiveness_subweights"]["completeness"]
                              * (0.5 * clamp01(len(groups_covered) / len(group_ids))
                                 + 0.5 * clamp01(len(axes_covered) / len(axis_ids))), 4),
        "verifiability": round(sub["effectiveness_subweights"]["verifiability"]
                               * clamp01((len(located) / len(reported) if reported else 0.0
                                          + locatable) / 2), 4),
    }
    innovation = {
        "new_capability": round(sub["innovation_subweights"]["new_capability"]
                                * (1.0 if (publishes_axes and publishes_pooling) else 0.0), 4),
        "method_improvement": round(sub["innovation_subweights"]["method_improvement"]
                                    * (0.5 * (1.0 if publishes_severity else 0.0)
                                       + 0.5 * (1.0 if publishes_recomputation else 0.0)), 4),
        "innovation_evidence": round(sub["innovation_subweights"]["innovation_evidence"]
                                     * clamp01(publishes_checkpoints / len(checkpoint_ids)), 4),
    }
    reliability = {
        "call_usability": round(sub["reliability_subweights"]["call_usability"]
                                * clamp01(len(contract_present) / max(1, len(contract_required))), 4),
        "stability": round(sub["reliability_subweights"]["stability"]
                           * (1.0 if (payload.get("determinism") or payload.get("schema")) else 0.0), 4),
        "exception_handling": round(sub["reliability_subweights"]["exception_handling"]
                                    * (states_published / 3.0), 4),
    }
    ecosystem = {
        "docs": round(sub["ecosystem_subweights"]["docs"]
                      * (1.0 if (payload.get("notes") or payload.get("limits")) else 0.0), 4),
        "reusability": round(sub["ecosystem_subweights"]["reusability"] * clamp01(coverage), 4),
        "sharing": round(sub["ecosystem_subweights"]["sharing"]
                         * (1.0 if (publishes_agreement and publishes_pooling) else 0.0), 4),
    }
    manual_recheck = max(0, len(reported) - verified)
    return {
        "effectiveness": effectiveness, "innovation": innovation, "reliability": reliability,
        "ecosystem": ecosystem,
        "raw": {
            "cells": len(cells), "reported_cells": len(reported),
            "fields_named": len(fields_named), "fields_declared": n_fields,
            "field_coverage": round(coverage, 4),
            "documents": n_docs,
            "located_cells": len(located), "quoted_cells": len(quoted),
            "verified_quotes": verified, "quote_locatability": round(locatable, 4),
            "groups_covered": sorted(groups_covered), "axes_covered": sorted(axes_covered),
            "publishes_axis_verdicts": publishes_axes,
            "publishes_pooling_decision": publishes_pooling,
            "publishes_agreement_verdicts": publishes_agreement,
            "publishes_severity": publishes_severity,
            "publishes_recomputation": publishes_recomputation,
            "checkpoints_named": publishes_checkpoints,
            "exception_states_published": states_published,
            "contract_fields_present": len(contract_present),
            "manual_recheck_rows": manual_recheck,
        },
    }


def score_pair(arm_a: dict, arm_b: dict, policy: dict, indexes: dict | None,
               workorder: dict | None) -> dict:
    a = score_arm(arm_a, policy, indexes, workorder)
    b = score_arm(arm_b, policy, indexes, workorder)
    weights = policy["thresholds"]["ab_dimension_weights"]
    sub = policy["thresholds"]
    effectiveness_a = round(sum(a["effectiveness"].values()), 4)
    effectiveness_b = round(sum(b["effectiveness"].values()), 4)
    quality_gain = round(sub["usage_gain_subweights"]["quality_gain"]
                         * max(0.0, min(1.0, (effectiveness_b - effectiveness_a)
                                        / weights["effectiveness"])), 4)
    recheck_ratio = (b["raw"]["manual_recheck_rows"]
                     / max(1, a["raw"]["manual_recheck_rows"])) \
        if a["raw"]["manual_recheck_rows"] else 0.0
    efficiency_gain = round(sub["usage_gain_subweights"]["efficiency_gain"]
                            * max(0.0, min(1.0, 1.0 - recheck_ratio)), 4)
    gain_verifiability = round(sub["usage_gain_subweights"]["gain_verifiability"]
                               * (1.0 if (arm_a.get("_illustrative_notice")
                                          and arm_b.get("_illustrative_notice")) else 0.0), 4)
    usage_a = {"quality_gain": 0.0, "efficiency_gain": 0.0, "gain_verifiability": 0.0}
    usage_b = {"quality_gain": quality_gain, "efficiency_gain": efficiency_gain,
               "gain_verifiability": gain_verifiability}

    def total(arm, usage):
        return round(sum(arm["effectiveness"].values()) + sum(usage.values())
                     + sum(arm["innovation"].values()) + sum(arm["reliability"].values())
                     + sum(arm["ecosystem"].values()), 4)

    return {
        "schema": "cross-document-comparison-ab/v1",
        "illustrative_only": True,
        "note_zh": ILLUSTRATIVE_NOTE,
        "weights_source": "comparison-policy.json thresholds.ab_dimension_weights / *_subweights",
        "breakdown": {
            "effectiveness": {"baseline": effectiveness_a, "skill": effectiveness_b,
                              "max": weights["effectiveness"]},
            "usage_gain": {"baseline": sum(usage_a.values()), "skill": sum(usage_b.values()),
                           "max": weights["usage_gain"]},
            "innovation": {"baseline": sum(a["innovation"].values()),
                           "skill": sum(b["innovation"].values()), "max": weights["innovation"]},
            "reliability": {"baseline": sum(a["reliability"].values()),
                            "skill": sum(b["reliability"].values()), "max": weights["reliability"]},
            "ecosystem": {"baseline": sum(a["ecosystem"].values()),
                          "skill": sum(b["ecosystem"].values()), "max": weights["ecosystem"]},
        },
        "subscore_baseline": a, "subscore_skill": b,
        "usage_baseline": usage_a, "usage_skill": usage_b,
        "total": {"baseline": total(a, usage_a), "skill": total(b, usage_b),
                  "max": sum(weights.values())},
        "manual_recheck_rows": {
            "baseline": a["raw"]["manual_recheck_rows"],
            "skill": b["raw"]["manual_recheck_rows"],
            "note_zh": ("需要人工回查原文的行数 = 报告值里片段无法被第三方重新定位的数量。"
                        "越小越好；基数越小越好。"),
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Score two stored arms on the same input (advisory).")
    ap.add_argument("--a", default="", help="baseline arm output")
    ap.add_argument("--b", default="", help="skill arm output")
    ap.add_argument("--example-dir", default="",
                    help="the example case directory used for quote re-verification")
    ap.add_argument("--policy", default=str(POLICY_PATH))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        policy = load_policy(args.policy)
    except Exception as exc:                                   # noqa: BLE001
        print(f"policy unreadable ({type(exc).__name__}); nothing to score "
              "(advisory layer, no refusal).")
        return 0
    if not args.a or not args.b:
        print("need --a and --b (two stored arm outputs); nothing to score "
              "(advisory layer, no refusal).")
        return 0
    arms = []
    for path_str in (args.a, args.b):
        path = pathlib.Path(path_str)
        if not path.is_file():
            print(f"{path_str}: file missing; nothing to score (advisory layer, no refusal).")
            return 0
        try:
            arms.append(json.loads(path.read_text(encoding="utf-8")))
        except Exception as exc:                               # noqa: BLE001
            print(f"{path_str}: unreadable ({type(exc).__name__}); nothing to score "
                  "(advisory layer, no refusal).")
            return 0

    case_id = arms[0].get("case_id") or arms[1].get("case_id") or ""
    example_dir = pathlib.Path(args.example_dir) if args.example_dir else \
        ROOT / "examples" / "example-case" / str(case_id)
    workorder = {}
    indexes = None
    if example_dir.is_dir():
        try:
            workorder = json.loads((example_dir / "input.json").read_text(encoding="utf-8"))
            specs = [{"source_document_id": d.get("source_document_id"),
                      "path": d.get("path"), "role": d.get("role")}
                     for d in workorder.get("documents", [])]
            indexes = ev.load_indexes(specs, example_dir) if specs else None
        except Exception:                                      # noqa: BLE001
            indexes = None
    payload = score_pair(arms[0], arms[1], policy, indexes, workorder or None)
    payload["example_dir"] = str(example_dir)
    payload["input_identity"] = {
        "case_id": case_id,
        "documents": [d.get("source_document_id")
                      for d in (workorder or {}).get("documents", [])],
        "note_zh": "两臂使用同一 workorder 与同一批材料；只有是否加载 Skill 不同。",
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for dimension, value in payload["breakdown"].items():
            print(f"  {dimension:14s} baseline {value['baseline']:<8} skill "
                  f"{value['skill']:<8} (max {value['max']})")
        print(f"  {'TOTAL':14s} baseline {payload['total']['baseline']:<8} "
              f"skill {payload['total']['skill']:<8} (max {payload['total']['max']})")
        print(f"  manual re-check rows: baseline {payload['manual_recheck_rows']['baseline']} -> "
              f"skill {payload['manual_recheck_rows']['skill']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
