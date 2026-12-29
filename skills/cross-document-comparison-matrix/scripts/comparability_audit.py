#!/usr/bin/env python3
"""Two-level comparability and pooling audit for a cross-document comparison matrix.

Before any number is put into a shared cell, the six axes the organizer declares -
**task, metric, units, material, pollutant, budget** - are compared document by
document.  Two levels are kept strictly apart:

* **level 1 (identity / unit normalisation)** must hold before level 2 is allowed
  to run at all (policy rule A02): a field is only compared once both documents
  carry the same canonical identity and a convertible unit;
* **level 2 (numeric comparison / pooling)** is what produces a shared number.

Every verdict carries an *attributed basis*: ``{axis, field_id, rule, values,
limit}`` so a second reviewer can see exactly which field at which value caused the
verdict (policy rule A06).  A field that is simply not reported yields
``undetermined`` - never a silent pass.

Pooling follows one published rule (A09): a member set may be pooled only when all
six decisive axes agree; if a comparable subset of at least
``min_members_for_pooling`` exists the answer is ``subset_only`` with the subset
listed; otherwise ``must_not_pool`` with the blocking axes listed.  Non-comparable
members are **retained** in the output, never dropped (rule A08).

Advisory: ``main()`` always returns 0.

Usage:
  python3 scripts/comparability_audit.py --cells cells.json --targets targets.json --json
"""
from __future__ import annotations

import math
import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import numeric_compare as nc  # noqa: E402

POLICY_PATH = HERE.parent / "resources" / "comparison-policy.json"


# --------------------------------------------------------------------------- #
# axis vectors
# --------------------------------------------------------------------------- #
def field_specs(policy: dict) -> dict:
    return {f["field_id"]: f for f in policy["fields"]}


def axis_vectors(policy: dict, cells: list[dict], document_ids: list[str]) -> dict:
    """One row per (axis, document): the canonical value used for comparison plus the
    cell it came from.  Nothing is inferred that is not in the matrix."""
    specs = field_specs(policy)
    by_key = {c.get("cell_id"): c for c in cells}
    vectors: dict[str, dict] = {}
    for axis in policy["comparability_axes"]:
        axis_id = axis["axis_id"]
        decisive = [f for f in axis["fields"]
                    if specs.get(f, {}).get("must_match_for_pooling")]
        moderators = [f for f in axis["fields"] if f not in decisive]
        entry = {
            "axis_id": axis_id,
            "name_zh": axis["name_zh"],
            "name_en": axis["name_en"],
            "rule": axis["rule"],
            "criticality": axis["criticality"],
            "must_match_for_pooling": axis["must_match_for_pooling"],
            "statement_zh": axis["statement_zh"],
            "decisive_fields": decisive,
            "moderator_fields": moderators,
            "per_document": {},
        }
        for document_id in document_ids:
            values: dict[str, dict] = {}
            missing: list[str] = []
            for field_id in axis["fields"]:
                cell = by_key.get(f"cell:{field_id}@{document_id}")
                if cell is None or cell.get("value_status") in (None, "", "not_reported",
                                                                 "unreadable", "not_applicable"):
                    if field_id in decisive:
                        missing.append(field_id)
                    continue
                values[field_id] = {
                    "field_id": field_id,
                    "value": cell.get("value"),
                    "unit": cell.get("unit", ""),
                    "value_status": cell.get("value_status"),
                    "cell_id": cell.get("cell_id"),
                    "locator": cell.get("locator", ""),
                    "paragraph_id": cell.get("paragraph_id", ""),
                    "anchor_status": (cell.get("quote_check") or {}).get("status", ""),
                }
            canonical = _canonical_for_axis(policy, axis, values)
            entry["per_document"][document_id] = {
                "values": values,
                "decisive_missing": missing,
                "canonical": canonical,
                "status": ("not_reported" if missing and not canonical else
                           ("reported" if canonical else "not_applicable")),
            }
        vectors[axis_id] = entry
    return vectors


def _canonical_for_axis(policy: dict, axis: dict, values: dict):
    """A single comparable token for the axis (or a quantity in a canonical unit)."""
    decisive = [f for f in axis["fields"]
                if field_specs(policy).get(f, {}).get("must_match_for_pooling")]
    parts = []
    for field_id in decisive:
        item = values.get(field_id)
        if not item:
            continue
        if field_id == "reaction_time":
            converted, pair_id = nc.convert(float(item["value"]), item.get("unit", "min"),
                                            "min", policy)
            parts.append({"field_id": field_id,
                          "value": round(converted, 6) if converted is not None else None,
                          "unit": "min", "pair_id": pair_id,
                          "raw": [item["value"], item.get("unit", "")]})
        elif field_id == "metric_unit":
            parts.append({"field_id": field_id,
                          "value": nc.norm_unit(item.get("unit") or "", policy),
                          "raw": item.get("unit", "")})
        else:
            parts.append({"field_id": field_id, "value": item.get("value"),
                          "raw": item.get("value")})
    if not parts:
        return None
    if len(parts) == 1:
        return parts[0]
    return {"fields": parts}


def _flat(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def compare_pair(policy: dict, vectors: dict, left: str, right: str) -> dict:
    """Compare two documents on all six axes, level 1 first."""
    thresholds = policy["thresholds"]
    axes: dict[str, dict] = {}
    for axis_id, axis in vectors.items():
        a = axis["per_document"].get(left, {})
        b = axis["per_document"].get(right, {})
        basis: list[dict] = []
        status = "comparable"
        if not a.get("canonical") or not b.get("canonical"):
            status = "undetermined"
            basis.append({"axis": axis_id, "field_id": None, "rule": axis["rule"],
                          "values": {left: a.get("canonical"), right: b.get("canonical")},
                          "limit": None,
                          "note_zh": "至少一侧该轴的决定性字段未报告，无法判定（不当作通过）。"})
        else:
            for field_id in axis["decisive_fields"]:
                spec = field_specs(policy).get(field_id, {})
                item_a = a["values"].get(field_id)
                item_b = b["values"].get(field_id)
                if not item_a or not item_b:
                    status = "undetermined" if status == "comparable" else status
                    basis.append({"axis": axis_id, "field_id": field_id,
                                  "rule": "identity",
                                  "values": {left: (item_a or {}).get("value"),
                                             right: (item_b or {}).get("value")},
                                  "limit": None,
                                  "note_zh": "一侧缺失该字段。"})
                    continue
                if field_id == "reaction_time":
                    ca, _pa = nc.convert(float(item_a["value"]), item_a.get("unit", "min"), "min", policy)
                    cb, _pb = nc.convert(float(item_b["value"]), item_b.get("unit", "min"), "min", policy)
                    if ca is None or cb is None:
                        status = ("not_comparable" if status != "not_comparable" else status)
                        basis.append({"axis": axis_id, "field_id": field_id,
                                      "rule": "numeric_tolerance",
                                      "values": {left: [item_a["value"], item_a.get("unit")],
                                                 right: [item_b["value"], item_b.get("unit")]},
                                      "limit": thresholds["budget_ratio_tolerance"],
                                      "note_zh": "时间单位无法按公开换算表归一。"})
                        continue
                    if min(ca, cb)<=0 or not all(map(math.isfinite,(ca,cb))):
                        status='undetermined' if status=='comparable' else status
                        basis.append(dict(axis=axis_id,field_id=field_id,rule='numeric_tolerance',
                            values={left:ca,right:cb},limit=None,note_zh='时长比需要两侧有效正时长。'))
                        continue
                    ratio = max(ca, cb) / min(ca, cb)
                    limit = 1.0 + float(thresholds["budget_ratio_tolerance"])
                    if ratio > limit:
                        status = "not_comparable"
                        basis.append({"axis": axis_id, "field_id": field_id,
                                      "rule": "numeric_tolerance",
                                      "values": {left: ca, right: cb}, "unit": "min",
                                      "ratio": round(ratio, 6), "limit": limit,
                                      "note_zh": f"反应时间预算比 {round(ratio, 3)} 超出 {limit}。"})
                    continue
                if field_id == "metric_unit":
                    ua, ub = item_a.get("unit") or "", item_b.get("unit") or ""
                    if nc.norm_unit(ua, policy) == nc.norm_unit(ub, policy):
                        continue
                    converted, pair_id = nc.convert(1.0, ua, ub, policy)
                    if converted is None:
                        status = "not_comparable"
                        basis.append({"axis": axis_id, "field_id": field_id,
                                      "rule": "converted_unit",
                                      "values": {left: ua, right: ub},
                                      "limit": thresholds["unit_pair_rel_tolerance"],
                                      "note_zh": "公开换算表没有这对单位，不能同格比较（A17）。"})
                    continue
                if _flat(item_a.get("value")) == _flat(item_b.get("value")):
                    # 'other' means the identity could not be normalised.  Two
                    # unresolved identities are not evidence of being the same
                    # object/metric (e.g. two homonym 'efficiency' metrics); do not
                    # turn unknown==unknown into a pass.
                    if str(item_a.get("value")) == "other":
                        status = "undetermined" if status == "comparable" else status
                        basis.append({"axis": axis_id, "field_id": field_id,
                                      "rule": "identity",
                                      "values": {left: item_a.get("value"),
                                                 right: item_b.get("value")},
                                      "limit": None,
                                      "note_zh": f"{field_id} 两侧都未归一（other），不能证明同一口径；不当作通过。"})
                else:
                    status = "not_comparable"
                    basis.append({"axis": axis_id, "field_id": field_id,
                                  "rule": "identity",
                                  "values": {left: item_a.get("value"),
                                             right: item_b.get("value")},
                                  "limit": None,
                                  "note_zh": f"{field_id} 的规范 id 不同，同一格比较没有意义。"})
            # moderators are recorded whenever they differ, but never block
            for field_id in axis["moderator_fields"]:
                item_a = a["values"].get(field_id)
                item_b = b["values"].get(field_id)
                if item_a and item_b and _flat(item_a.get("value")) != _flat(item_b.get("value")):
                    basis.append({"axis": axis_id, "field_id": field_id,
                                  "rule": "identity", "moderator": True,
                                  "values": {left: item_a.get("value"),
                                             right: item_b.get("value")},
                                  "limit": None,
                                  "note_zh": f"{field_id} 不同，但与合并判定无关，只作为差异解释的候选。"})
        axes[axis_id] = {"axis_id": axis_id, "status": status, "basis": basis,
                         "name_zh": axis["name_zh"]}
    blocking = [a for a, v in axes.items() if v["status"] == "not_comparable"]
    undetermined = [a for a, v in axes.items() if v["status"] == "undetermined"]
    if blocking:
        verdict = "not_comparable"
    elif undetermined:
        verdict = "undetermined"
    else:
        verdict = "comparable"
    return {"left": left, "right": right, "verdict": verdict,
            "blocking_axes": blocking, "undetermined_axes": undetermined, "axes": axes}


def comparability_for_set(policy: dict, vectors: dict, members: list[str]) -> dict:
    pairs = []
    for i, left in enumerate(members):
        for right in members[i + 1:]:
            pairs.append(compare_pair(policy, vectors, left, right))
    if not pairs:
        return {"members": members, "verdict": "undetermined", "pairs": [],
                "blocking_axes": [], "reason_zh": "成员少于两个，不构成多文档比较（A12）。"}
    if all(p["verdict"] == "comparable" for p in pairs):
        verdict = "comparable"
        blocking: list[str] = []
    elif any(p["verdict"] == "not_comparable" for p in pairs):
        verdict = "not_comparable"
        blocking = sorted({a for p in pairs for a in p["blocking_axes"]})
    else:
        verdict = "undetermined"
        blocking = []
    return {"members": members, "verdict": verdict, "pairs": pairs,
            "blocking_axes": blocking,
            "reason_zh": ("全部两两可比。" if verdict == "comparable" else
                          (f"存在不可比轴：{blocking}。" if verdict == "not_comparable" else
                           "决定性字段未报告，无法判定。"))}


def largest_comparable_subset(policy: dict, vectors: dict, members: list[str]) -> list[str]:
    """Largest subset in which every pair is comparable (brute force; member counts in
    this task are small)."""
    best: list[str] = []
    n = len(members)
    for mask in range(1, 1 << n):
        subset = [members[i] for i in range(n) if mask & (1 << i)]
        if len(subset) <= len(best):
            continue
        if comparability_for_set(policy, vectors, subset)["verdict"] == "comparable":
            if len(subset) > len(best):
                best = subset
    return best


# --------------------------------------------------------------------------- #
# pooling
# --------------------------------------------------------------------------- #
def pooling_decisions(policy: dict, targets: list[dict], cells: list[dict],
                      vectors_by_target: dict) -> list[dict]:
    thresholds = policy["thresholds"]
    minimum = int(thresholds["min_members_for_pooling"])
    by_key = {c.get("cell_id"): c for c in cells}
    decisions = []
    for target in targets:
        members = list(dict.fromkeys(target.get('member_document_ids',[])))
        vectors = vectors_by_target[target['target_id']]
        available=[];rejected={}
        for d in members:
            cell=by_key.get(f'cell:metric_value@{d}') or {}
            value=cell.get('value');unit=nc.norm_unit(cell.get('unit') or '',policy)
            axis=vectors.get('units',{}).get('per_document',{}).get(d,{}).get('values',{}).get('metric_unit',{})
            if type(value) not in (int,float) or not math.isfinite(value):
                rejected[d]='缺失或非有限指标值'
            elif not unit or nc.norm_unit(axis.get('unit') or '',policy)!=unit:
                rejected[d]='指标值单位缺失或与单位轴不符'
            elif (cell.get('quote_check') or {}).get('status','verified')!='verified':
                rejected[d]='原文位置有待核验'
            else:
                available.append(d)
        set_verdict = comparability_for_set(policy, vectors, members)
        if len(available) < minimum:
            decision, pooled = "not_attempted", []
            reason = f"报告的成员取值少于 {minimum} 个，没有可合并的目标。"
        elif set_verdict["verdict"] == "comparable" and len(available)==len(members):
            decision, pooled = "poolable", members
            reason = "全部成员在六个决定性轴上一致。"
        else:
            subset = (available if comparability_for_set(policy,vectors,available)['verdict']=='comparable'
                      else largest_comparable_subset(policy, vectors, available) if len(available)<=14 else [])
            if len(subset) >= minimum:
                decision, pooled = "subset_only", sorted(subset)
                reason = ("整组不可比，但存在可比子集；只在子集内合并。")
            else:
                decision, pooled = "must_not_pool", []
                reason = "不存在规模达到下限的可比子集，不得合并。"
        excluded = [d for d in members if d not in pooled]
        values = [(d, (by_key.get(f"cell:metric_value@{d}") or {}).get("value"),
                   (by_key.get(f"cell:metric_value@{d}") or {}).get("unit", ""))
                  for d in pooled]
        # Preserve the originals; do arithmetic only in the first included unit.
        numeric=[];conversions=[]
        for d,v,u in values:
            converted,pair=nc.convert(v,u,values[0][2],policy)
            if converted is None or not math.isfinite(converted):
                decision='must_not_pool';pooled=[];values=[];numeric=[];conversions=[];excluded=members
                reason='缺少已公布的共同单位换算。';break
            numeric.append(converted)
            conversions.append(dict(source_document_id=d,original=v,unit=u,converted=converted,
                                    target_unit=values[0][2],pair_id=pair))
        if rejected:
            reason+=' 排除：'+'；'.join(f'{d} {why}' for d,why in rejected.items())
        if len(available)>14 and not pooled:
            reason='规模超出穷举上限，未证明存在或不存在可比子集。';decision='not_attempted'

        decisions.append({
            "target_id": target["target_id"],
            "question": target.get("question", ""),
            "quantity": target.get("quantity", ""),
            "member_document_ids": members,
            "available_document_ids": available,
            "decision": decision,
            "pooled_document_ids": pooled,
            "excluded_document_ids": excluded,
            "comparable_subset": sorted(pooled) if decision == "subset_only" else [],
            "conversion_log": conversions,
            "member_values": [{"source_document_id": d, "value": v, "unit": u}
                              for d, v, u in values],
            "pooled_value": (round(sum(numeric) / len(numeric), 6) if numeric else None),
            "pooled_unit": values[0][2] if values else "",
            "set_verdict": set_verdict["verdict"],
            "blocking_axes": set_verdict["blocking_axes"],
            "exclusion_reasons": _exclusion_reasons(policy, vectors, members, pooled),
            "basis_zh": reason,
            "value_domain_note_zh": ("合并只对同一指标、同一单位、同一条件域成立；"
                                     "成员以外的条件仍保留在矩阵中（A08）。"),
        })
    return decisions


def _attribution_id(policy: dict, field_id) -> str:
    for item in policy["attributions"]:
        if field_id and field_id in item.get("fields", []):
            return item["attribution_id"]
    return "unattributed"


def _exclusion_reasons(policy: dict, vectors: dict, members: list[str],
                       pooled: list[str]) -> list[dict]:
    reasons = []
    for document_id in members:
        if document_id in pooled:
            continue
        blocking: list[dict] = []
        for reference in pooled or members:
            if reference == document_id:
                continue
            comparison = compare_pair(policy, vectors, reference, document_id)
            for axis_id, axis in comparison["axes"].items():
                if axis["status"] in ("not_comparable", "undetermined"):
                    for item in axis["basis"]:
                        if item.get("moderator") or item.get("axis") != axis_id:
                            continue
                        if not item.get("field_id"):
                            continue
                        blocking.append({"axis": axis_id, "field_id": item.get("field_id"),
                                         "values": item.get("values"),
                                         "limit": item.get("limit"),
                                         "against": reference,
                                         "attribution_id": _attribution_id(policy, item.get("field_id")),
                                         "note_zh": item.get("note_zh", "")})
        seen = set()
        unique = []
        for item in blocking:
            key = (item["axis"], item["field_id"], json.dumps(item["values"], sort_keys=True))
            if key in seen:
                continue
            seen.add(key)
            unique.append(item)
        reasons.append({"source_document_id": document_id, "blocking": unique,
                        "reason_zh": "该成员因上述差异被排除在合并之外，但仍保留在矩阵中。"})
    return reasons


# --------------------------------------------------------------------------- #
# M07-M11 : the pooling claims are policed by the same published requirements
# --------------------------------------------------------------------------- #
def _claim_rows(policy: dict, decisions: list[dict], cells: list[dict]) -> list[dict]:
    thresholds = policy["thresholds"]
    by_key = {c.get("cell_id"): c for c in cells}
    rows: list[dict] = []

    def cell(document_id: str, field_id: str):
        return by_key.get(f"cell:{field_id}@{document_id}") or {}

    def value(document_id: str, field_id: str):
        item = cell(document_id, field_id)
        return item.get("value") if item.get("value_status") not in (None, "", "not_reported",
                                                                     "unreadable",
                                                                     "not_applicable") else None

    specs = field_specs(policy)
    for decision in decisions:
        pooled = decision["pooled_document_ids"]
        # the requirement is evaluated over the REQUESTED member set (so the row shows
        # *why* a pooling request was refused); it becomes a conflict only when a
        # pooling claim is actually made.
        requested = [d for d in decision["member_document_ids"] if value(d, "dataset_id") is not None]
        requested = requested or list(decision["member_document_ids"])
        claiming = decision["decision"] in ("poolable", "subset_only") and len(pooled) >= 2
        # when a pooling claim IS made, the requirement is policed over the members that
        # were actually pooled; when no claim is made, it is shown over the requested set
        # so the row explains *why* the request was refused.
        subject = list(pooled) if (claiming and pooled) else requested

        def status_for(holder: list) -> tuple[str, str]:
            if holder:
                return ("conflict" if claiming else "note"), \
                    ("已声明合并但要求不成立" if claiming else "要求不成立；本次没有声明合并，只作为信息保留")
            return "consistent", "要求成立。"

        # M07 dataset identity
        datasets = {d: (value(d, "dataset_id"), value(d, "dataset_version")) for d in subject}
        distinct = {json.dumps(v, sort_keys=True) for v in datasets.values() if v[0]}
        status, note = status_for([d for d, v in datasets.items() if v[0]] if len(distinct) > 1 else [])
        rows.append(nc._row(policy, "M07", status,
                            {"target_id": decision["target_id"], "requested_members": subject,
                             "datasets": datasets, "distinct": sorted(distinct)},
                            {"distinct_count": len(distinct)},
                            thresholds["numeric_rel_tolerance"],
                            target_id=decision["target_id"],
                            finding_type="unsupported_pooling",
                            context_zh=f"数据集/版本：{datasets}。{note}"))

        # M08 pollutant identity
        pollutants = {d: value(d, "pollutant_identity") for d in subject}
        distinct_p = {v for v in pollutants.values() if v}
        status, note = status_for(list(pollutants) if len(distinct_p) > 1 else [])
        rows.append(nc._row(policy, "M08", status,
                            {"target_id": decision["target_id"], "requested_members": subject,
                             "pollutants": pollutants},
                            {"distinct_count": len(distinct_p)},
                            thresholds["numeric_rel_tolerance"],
                            target_id=decision["target_id"],
                            finding_type="unsupported_pooling",
                            context_zh=f"目标污染物：{pollutants}。{note}"))

        # M09 metric family
        metrics = {d: (value(d, "metric_name"), cell(d, "metric_unit").get("unit")) for d in subject}
        families = {nc.unit_family(unit or "", policy) for _name, unit in metrics.values()}
        names = {name for name, _unit in metrics.values() if name}
        status, note = status_for(list(metrics) if (len(families) > 1 or len(names) > 1) else [])
        rows.append(nc._row(policy, "M09", status,
                            {"target_id": decision["target_id"], "requested_members": subject,
                             "metrics": metrics, "unit_families": sorted(families)},
                            {"metric_identities": sorted(names)},
                            thresholds["numeric_rel_tolerance"],
                            target_id=decision["target_id"],
                            finding_type="metric_mismatch",
                            context_zh=f"指标与单位族：{metrics}。{note}"))

        # M10 budget ratio
        minutes = {}
        for d in subject:
            item = cell(d, "reaction_time")
            if item.get("value") is None:
                continue
            converted, _pair = nc.convert(float(item["value"]), item.get("unit", "min"), "min", policy)
            if converted:
                minutes[d] = round(converted, 6)
        ratio = (max(minutes.values()) / min(minutes.values())) if len(minutes) >= 2 and min(minutes.values()) else 1.0
        limit = 1.0 + float(thresholds["budget_ratio_tolerance"])
        status, note = status_for(list(minutes) if ratio > limit else [])
        rows.append(nc._row(policy, "M10", status,
                            {"target_id": decision["target_id"], "requested_members": subject,
                             "reaction_time_min": minutes, "ratio": round(ratio, 6)},
                            {"limit_ratio": limit}, thresholds["budget_ratio_tolerance"],
                            target_id=decision["target_id"],
                            finding_type="unsupported_pooling",
                            context_zh=f"反应时间预算（min）：{minutes}，比 {round(ratio, 6)}。{note}"))

        # M11 subset membership
        subset = sorted(decision["comparable_subset"]) if decision["decision"] == "subset_only" else []
        if decision["decision"] == "poolable":
            ok = len(pooled) >= int(thresholds["min_members_for_pooling"])
        elif decision["decision"] == "subset_only":
            ok = len(subset) >= int(thresholds["min_members_for_pooling"])
        else:
            ok = pooled == []
        status = "consistent" if ok else "conflict"
        if decision["decision"] == "must_not_pool":
            context = (f"不存在规模达到 min_members_for_pooling={thresholds['min_members_for_pooling']} "
                       f"的可比子集，因此不合并；全部成员 "
                       f"{decision['member_document_ids']} 保留在矩阵中。")
        elif decision["decision"] == "subset_only":
            context = (f"子集 {subset} 规模达到下限并两两可比；被排除成员 "
                       f"{decision['excluded_document_ids']} 保留在矩阵中。")
        else:
            context = f"成员 {pooled} 两两可比，可合并。"
        rows.append(nc._row(policy, "M11", status,
                            {"target_id": decision["target_id"], "decision": decision["decision"],
                             "comparable_subset": subset,
                             "excluded": decision["excluded_document_ids"]},
                            {"subset_size": len(subset)},
                            float(thresholds["min_members_for_pooling"]),
                            target_id=decision["target_id"],
                            finding_type="unsupported_pooling",
                            context_zh=context))
    return rows


def run_group_checks(policy: dict, cells: list[dict], targets: list[dict],
                     document_ids: list[str]) -> tuple[dict, list[dict], list[dict]]:
    vectors = axis_vectors(policy, cells, document_ids)
    vectors_by_target = {t["target_id"]: vectors for t in targets}
    decisions = pooling_decisions(policy, targets, cells, vectors_by_target)
    rows = _claim_rows(policy, decisions, cells)
    return vectors, decisions, rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Comparability + pooling audit (advisory).")
    ap.add_argument("--cells", required=False, default="")
    ap.add_argument("--targets", default="")
    ap.add_argument("--documents", default="")
    ap.add_argument("--policy", default=str(POLICY_PATH))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = nc.load_policy(args.policy)
    if not args.cells:
        print(json.dumps({"status": "no_input",
                          "axes": [a["axis_id"] for a in policy["comparability_axes"]]}))
        return 0
    cells = json.loads(pathlib.Path(args.cells).read_text(encoding="utf-8"))
    targets = json.loads(pathlib.Path(args.targets).read_text(encoding="utf-8")) if args.targets else []
    document_ids = sorted({c.get("source_document_id") for c in cells if c.get("source_document_id")})
    vectors, decisions, rows = run_group_checks(policy, cells, targets, document_ids)
    payload = {"axes": vectors, "pooling": decisions, "rows": rows,
               "summary": nc.summarise(policy, rows)}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for decision in decisions:
            print(f"{decision['target_id']:6s} {decision['decision']:14s} "
                  f"pooled={decision['pooled_document_ids']} blocking={decision['blocking_axes']}")
        for row in rows:
            print(f"{row['check_id']:4s} {row['status']:12s} {row.get('context_zh', '')[:90]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
