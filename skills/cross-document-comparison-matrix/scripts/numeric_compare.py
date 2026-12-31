#!/usr/bin/env python3
"""Deterministic recomputation of the numbers a comparison matrix puts in a cell.

Twelve checks (M01-M12) are declared in
``resources/comparison-policy.json → numeric_checks``.  Seven of them live here
(the value-level ones); M07-M11 are group-level and live in
``comparability_audit.py``.  They are one engine split across two files only to keep
each file readable.

Design rules that make the engine trustworthy:

* **Only parseable numbers are judged.**  Anything that cannot be parsed becomes
  ``unverifiable`` and abstains (policy rule A07) - never a conflict.
* **Rounding propagation.**  A value printed to 3 decimals is compared with an
  interval of half its last printed digit, so a correctly rounded number is never
  reported as a conflict.
* **Every row carries observed / recomputed / limit_key / limit / locator**, so a
  second reviewer can re-run the arithmetic by hand.

Advisory: ``main()`` always returns 0.

Usage:
  python3 scripts/numeric_compare.py --documents docs.json --base-dir . --json
  python3 scripts/numeric_compare.py --cells cells.json --documents docs.json --json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import evidence_check as ev  # noqa: E402

POLICY_PATH = HERE.parent / "resources" / "comparison-policy.json"


def load_policy(path: pathlib.Path | str | None = None) -> dict:
    return json.loads(pathlib.Path(path or POLICY_PATH).read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# unit handling - only the published table is ever used (rule A17)
# --------------------------------------------------------------------------- #
def unit_alternation(policy: dict) -> str:
    aliases: list[str] = []
    for values in policy.get("unit_aliases", {}).values():
        for alias in values:
            if len(alias) >= 2 or alias == "%":
                aliases.append(alias)
    for conv in policy.get("unit_conversions", []):
        aliases.extend([conv["from"], conv["to"]])
    aliases = sorted({a for a in aliases if a}, key=len, reverse=True)
    return "(?:" + "|".join(re.escape(a) for a in aliases) + ")"


def norm_unit(unit: str, policy: dict) -> str:
    if not unit:
        return ""
    token = unit.strip()
    for canonical, aliases in policy.get("unit_aliases", {}).items():
        for alias in aliases:
            if token.casefold() == alias.casefold():
                return canonical
    return token


def unit_family(unit: str, policy: dict) -> str:
    canonical = norm_unit(unit, policy)
    for conv in policy.get("unit_conversions", []):
        if canonical in (conv["from"], conv["to"]):
            return conv["family"]
    return "unknown"


def convert(value: float, from_unit: str, to_unit: str, policy: dict):
    """Return (converted, pair_id) or (None, None) when no published path exists."""
    source = norm_unit(from_unit, policy)
    target = norm_unit(to_unit, policy)
    if not source or not target:
        return None, None
    if source == target:
        return value, "identity"
    for conv in policy.get("unit_conversions", []):
        if conv["from"] == source and conv["to"] == target:
            if conv.get("kind") == "offset":
                return (value + float(conv.get("offset", 0.0))) * float(conv["factor"]), conv["pair_id"]
            return value * float(conv["factor"]), conv["pair_id"]
        if conv["from"] == target and conv["to"] == source:
            factor = float(conv["factor"])
            if conv.get("kind") == "offset":
                return (value / factor) - float(conv.get("offset", 0.0)), conv["pair_id"] + "/reverse"
            return value / factor, conv["pair_id"] + "/reverse"
    return None, None


def metric_value_in(value, unit: str, canonical: str, policy: dict):
    """Convert a reported metric value to the canonical unit; None if not convertible."""
    if value is None or isinstance(value,bool):
        return None
    try:
        value = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    if not (-float('inf') < value < float('inf')):
        return None
    if not (unit or "") and not (canonical or ""):
        return float(value)
    if not (unit or "") or not (canonical or ""):
        return None
    converted, _pair = convert(float(value), unit, canonical, policy)
    return converted


def _cond_num(token: str) -> str:
    try:
        return f"{float(token):.12g}"
    except (TypeError, ValueError):
        return str(token).strip()


def condition_key(policy: dict, quote: str) -> str:
    """A compact measurement-condition key from the sentence itself.

    Every reported condition field that can be parsed from the sentence belongs in
    the key: two printed values are only a same-condition contradiction when the
    time, medium, pH, temperature, initial concentration, catalyst dosage and light
    source also match.  Otherwise a paper that reports pH-dependent (or otherwise
    condition-dependent) efficiencies is wrongly flagged as printing two
    irreconcilable values for one condition.
    """
    flat = quote.replace("\n", " ").replace("−", "-")
    parts: list[str] = []

    def add(part: str) -> None:
        if part not in parts:
            parts.append(part)

    time_match = re.search(r"(?i)\b(?:at|after|over)\s*([0-9]+(?:\.[0-9]+)?)\s*"
                           r"(min|minutes|minute|h|hours|hour)\b", flat)
    if not time_match:
        time_match = re.search(r"(?i)\breaction\s+time(?:\s+budget)?\s*"
                               r"(?:was|of|=|:)?\s*([0-9]+(?:\.[0-9]+)?)\s*"
                               r"(min|minutes|minute|h|hours|hour)\b", flat)
    if time_match:
        unit = "min" if time_match.group(2).lower().startswith("min") else "h"
        converted, _pair = convert(float(time_match.group(1)), unit, "min", policy)
        add(f"t={round(converted, 3) if converted is not None else time_match.group(0).lower()}")

    for match in re.finditer(r"(?i)\bpH\s*(?:of|was|is|=|:)?\s*"
                             r"([0-9]+(?:\.[0-9]+)?)", flat):
        add(f"ph={_cond_num(match.group(1))}")

    for match in re.finditer(r"(?<![A-Za-z0-9.+-])([+-]?[0-9]+(?:\.[0-9]+)?)\s*"
                             r"(degC|°C|℃|C|K)\b", flat):
        unit = "K" if match.group(2) == "K" else "degC"
        converted, _pair = convert(float(match.group(1)), unit, "K", policy)
        if converted is not None:
            add(f"tempK={converted:.12g}")

    conc = re.search(r"(?i)initial\s+concentration[^0-9\n]{0,45}?"
                     r"([0-9]+(?:\.[0-9]+)?)\s*"
                     r"(mg/L|ppm|g/L|µg/L|ug/L|mg\s*L-1|g\s*L-1)", flat)
    if conc:
        converted, _pair = convert(float(conc.group(1)), conc.group(2), "mg/L", policy)
        add(f"conc_mgL={round(converted, 6):g}" if converted is not None
            else f"conc={_cond_num(conc.group(1))}{conc.group(2)}")

    dosage = re.search(r"(?i)(?:catalyst\s+)?dosage[^0-9\n]{0,45}?"
                       r"([0-9]+(?:\.[0-9]+)?)\s*(g/L|mg/L|g\s*L-1)", flat)
    if dosage:
        converted, _pair = convert(float(dosage.group(1)), dosage.group(2), "mg/L", policy)
        add(f"dosage_mgL={round(converted, 6):g}" if converted is not None
            else f"dosage={_cond_num(dosage.group(1))}{dosage.group(2)}")

    light = re.search(r"(?i)\b([0-9]{2,4})\s*W\s+"
                      r"(xenon|mercury|halogen|tungsten)\b", flat)
    if light:
        add(f"light={int(light.group(1))}W-{light.group(2).lower()}")

    if re.search(r"(?i)real\s+(?:textile\s+)?(?:wastewater|effluent)|textile\s+effluent|"
                 r"真实(?:印染)?废水|真实尾水", flat):
        add("medium=real")
    elif re.search(r"(?i)laborator(?:y|ies)|synthetic\s+wastewater|deionis|deioniz|"
                   r"ultrapure|实验室|合成废水|去离子水", flat):
        add("medium=lab")
    return "|".join(sorted(parts))


def rounding_tolerance(value: float, printed: str) -> float:
    """Half of the last printed decimal digit: the uncertainty the authors already
    introduced by rounding, which must not be reported as a defect."""
    if "." in printed:
        decimals = len(printed.split(".", 1)[1])
        return 0.5 * (10.0 ** (-decimals))
    return 0.5


# --------------------------------------------------------------------------- #
# row helpers
# --------------------------------------------------------------------------- #
def _row(policy: dict, check_id: str, status: str, observed: dict, recomputed: dict,
         limit: float, **extra) -> dict:
    spec = next((c for c in policy["numeric_checks"] if c["check_id"] == check_id), {})
    row = {
        "check_id": check_id,
        "kind": spec.get("kind", ""),
        "binds_to": spec.get("binds_to", ""),
        "status": status,
        "observed": observed,
        "recomputed": recomputed,
        "limit_key": spec.get("limit_key", ""),
        "limit": limit,
    }
    row.update(extra)
    if status == "conflict":
        row.setdefault("finding_type", "wrong_cell_value")
    return row


def _dual_unit_rows(policy: dict, indexes: dict) -> list[dict]:
    """M01: a quantity printed twice with two units in one document must satisfy the
    published conversion table."""
    unit_alt = unit_alternation(policy)
    patterns = [
        re.compile(rf"(?P<a>[0-9]+(?:\.[0-9]+)?)\s*(?P<ua>{unit_alt})\s*\(\s*"
                   rf"(?P<b>[0-9]+(?:\.[0-9]+)?)\s*(?P<ub>{unit_alt})\s*\)"),
        re.compile(rf"(?P<a>[0-9]+(?:\.[0-9]+)?)\s*(?P<ua>{unit_alt})\s*\(\s*"
                   rf"(?P<ub>{unit_alt})\s*(?P<b>[0-9]+(?:\.[0-9]+)?)\s*\)"),
    ]
    rows: list[dict] = []
    limit = float(policy["thresholds"]["unit_pair_rel_tolerance"])
    for source_id, index in indexes.items():
        for paragraph in index["paragraphs"]:
            flat = paragraph["text"].replace("\n", " ")
            for pattern in patterns:
                for match in pattern.finditer(flat):
                    a, ua = float(match.group("a")), match.group("ua")
                    b, ub = float(match.group("b")), match.group("ub")
                    converted, pair_id = convert(a, ua, ub, policy)
                    if converted is None:
                        rows.append(_row(policy, "M01", "note",
                                         {"value": a, "unit": ua, "second_value": b,
                                          "second_unit": ub, "pair_id": None},
                                         {"converted": None},
                                         limit, source_document_id=source_id,
                                         paragraph_id=paragraph["paragraph_id"],
                                         locator=paragraph["locator"],
                                         quote=match.group(0),
                                         reason_zh="公开换算表没有这对单位，按 A17 只记为候选，不判错。"))
                        continue
                    tol = max(limit * abs(b), rounding_tolerance(b, match.group("b")))
                    delta = abs(converted - b)
                    status = "consistent" if delta <= tol else "conflict"
                    rows.append(_row(policy, "M01", status,
                                     {"value": a, "unit": ua, "second_value": b,
                                      "second_unit": ub, "pair_id": pair_id},
                                     {"converted": round(converted, 6)},
                                     limit, source_document_id=source_id,
                                     paragraph_id=paragraph["paragraph_id"],
                                     locator=paragraph["locator"],
                                     quote=match.group(0),
                                     finding_type="unit_mismatch",
                                     context_zh=f"{a} {ua} 按公开换算应等于 {round(converted, 6)} {ub}，"
                                                f"原文印的是 {b} {ub}（差 {round(delta, 6)} > 容差 {round(tol, 6)}）。"
                                     if status == "conflict" else
                                     f"{a} {ua} 与 {b} {ub} 在容差内一致。"))
    return rows


def _canonical_unit_rows(policy: dict, cells: list[dict], targets: list[dict]) -> list[dict]:
    """M02: every cell unit must resolve through the published alias table and, for a
    cross-document target, have a published path to the target's canonical unit."""
    rows: list[dict] = []
    limit = float(policy["thresholds"]["numeric_rel_tolerance"])
    by_id = {c.get("cell_id"): c for c in cells}
    for target in targets:
        member_ids = target.get("member_document_ids", [])
        members = [by_id.get(f"cell:metric_unit@{d}") for d in member_ids]
        members = [m for m in members if m]
        units = [(m["source_document_id"], m.get("value"), m.get("unit")) for m in members]
        resolved = {sid: norm_unit(unit or "", policy) for sid, _value, unit in units}
        unknown = [sid for sid, canonical in resolved.items()
                   if canonical and canonical not in policy.get("unit_aliases", {})]
        canonical = target.get("canonical_unit") or (next(iter(resolved.values())) if resolved else "")
        pairs = []
        for sid, _value, unit in units:
            converted, pair_id = convert(1.0, unit or "", canonical, policy) if unit else (None, None)
            pairs.append({"source_document_id": sid, "unit": unit, "canonical": canonical,
                          "pair_id": pair_id, "reachable": converted is not None})
        if unknown:
            status, reason = "note", f"单位不在公开别名表中：{unknown}（按 A17 记为候选）"
            finding = "unit_mismatch"
        elif any(not p["reachable"] for p in pairs):
            status, reason = "note", "存在无法按公开换算表落到规范单位的成员（按 A17 记为候选）"
            finding = "unit_mismatch"
        else:
            status, reason = "consistent", "全部成员单位都能按公开换算表落到同一规范单位。"
            finding = ""
        rows.append(_row(policy, "M02", status,
                         {"target_id": target.get("target_id"), "units": units,
                          "canonical_unit": canonical},
                         {"pairs": pairs}, limit, target_id=target.get("target_id"),
                         finding_type=finding, context_zh=reason))
    return rows


def _duplicate_metric_rows(policy: dict, cells: list[dict], indexes: dict) -> list[dict]:
    """M03: two printed values of the same ratio-family metric in one document must
    agree.  Rate-family metrics legitimately vary with the condition, and sentences
    that carry an explicit from-X-to-Y change are condition contrasts, so both are
    excluded (guard G5)."""
    rows: list[dict] = []
    limit = float(policy["thresholds"]["pct_tolerance_pp"])
    rate_limit = float(policy["thresholds"]["rate_rel_tolerance"])
    change_cue = re.compile(r"(?i)\bfrom\b[^.\n]{0,60}\bto\b|doubling|doubled|raised|rose|"
                            r"reduced|decreased|lowered|increased|enhanced")
    for cell in cells:
        if cell.get("field_id") != "metric_value" or cell.get("value") is None:
            continue
        family = cell.get("unit_family") or unit_family(cell.get("unit") or "", policy)
        identity = cell.get("metric_identity") or cell.get("metric_name") or ""
        index = indexes.get(cell["source_document_id"])
        if not index:
            continue
        occurrences = _occurrences(policy, index, identity, cell.get("unit") or "")
        occurrences = [o for o in occurrences if not change_cue.search(o["quote"])]
        values = sorted({o["value"] for o in occurrences})
        if len(values) < 2:
            rows.append(_row(policy, "M03", "unverifiable",
                             {"metric_identity": identity,
                              "values": [round(v, 6) for v in values]},
                             {"distinct_values": len(values)}, limit,
                             source_document_id=cell["source_document_id"],
                             metric_identity=identity,
                             reason_zh="同一文档内该指标只解析出一个取值，无需一致性判断。"))
            continue
        by_condition: dict[str, set[float]] = {}
        for occurrence in occurrences:
            by_condition.setdefault(occurrence.get("condition", ""), set()).add(occurrence["value"])
        groups = [sorted(group) for group in by_condition.values() if len(group) > 1]
        spread = max((max(g) - min(g) for g in groups), default=0.0)
        if not groups:
            rows.append(_row(policy, "M03", "consistent",
                             {"metric_identity": identity,
                              "values": [round(v, 6) for v in values],
                              "conditions": sorted(by_condition)},
                             {"distinct_values": len(values),
                              "distinct_conditions": len(by_condition)},
                             limit, source_document_id=cell["source_document_id"],
                             metric_identity=identity,
                             paragraphs=[o["paragraph_id"] for o in occurrences],
                             context_zh=(f"同一文档该指标的 {len(values)} 个取值分属不同测量条件"
                                         f"（{sorted(by_condition)}），不构成同一条件下的重复印值。")))
            continue
        if family == "rate":
            conflict = any((max(g) - min(g)) / max(max(abs(v) for v in g), 1e-12) > rate_limit
                           for g in groups)
            used_limit, tol = rate_limit, rate_limit
        else:
            conflict = any(max(g) - min(g) > limit for g in groups)
            used_limit, tol = limit, limit
        status = "conflict" if conflict else "consistent"
        rows.append(_row(policy, "M03", status,
                         {"metric_identity": identity,
                          "values": [round(v, 6) for v in values],
                          "conditions": sorted(by_condition),
                          "spread": round(spread, 6)},
                         {"recomputed": None, "distinct_values": len(values)},
                         used_limit, source_document_id=cell["source_document_id"],
                         metric_identity=identity,
                         paragraphs=[o["paragraph_id"] for o in occurrences],
                         context_zh=(f"同一条件下印出的取值互不一致"
                                     f"（条件组极差 {round(spread, 6)} > 容差 {tol}）。"
                                     if status == "conflict" else
                                     f"同条件组内取值在容差内一致（极差 {round(spread, 6)}）。"),
                         finding_type="wrong_cell_value"))
    return rows


def _occurrences(policy: dict, index: dict, metric_identity: str, unit_hint: str) -> list[dict]:
    spec = next((m for m in policy["identity_tables"]["metric"]
                 if m["metric_id"] == metric_identity), None)
    if not spec:
        return []
    hits = ev.find_in_paragraphs(index, spec["value_probe"],
                                 policy["thresholds"]["quote_max_chars"],
                                 policy["thresholds"]["quote_min_chars"])
    out = []
    for hit in hits:
        match = re.search(spec["value_probe"], hit["quote"].replace("\n", " "))
        if not match:
            match = re.search(spec["value_probe"], hit["groups"][0] if hit["groups"] else "")
        value_text = None
        for group in (hit.get("groups") or []):
            if group and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", group.strip()):
                value_text = group.strip()
                break
        if value_text is None:
            continue
        try:
            value = float(value_text)
        except ValueError:
            continue
        unit = unit_hint
        out.append({"value": value, "printed": value_text, "unit": unit,
                    "paragraph_id": hit["paragraph_id"], "locator": hit["locator"],
                    "quote": hit["quote"], "condition": condition_key(policy, hit["quote"])})
    return out


def _rate_half_life_rows(policy: dict, indexes: dict) -> list[dict]:
    """M04: k = ln2 / t_half for an apparent first-order process."""
    rows: list[dict] = []
    limit = float(policy["thresholds"]["rate_rel_tolerance"])
    ln2 = float(policy["thresholds"]["ln2"])
    for source_id, index in indexes.items():
        rates = _occurrences(policy, index, "rate_constant", "min-1")
        halves = _occurrences(policy, index, "half_life", "min")
        if not rates or not halves:
            rows.append(_row(policy, "M04", "unverifiable",
                             {"rate_values": [r["value"] for r in rates],
                              "half_life_values": [h["value"] for h in halves]},
                             {"recomputed": None}, limit,
                             source_document_id=source_id,
                             reason_zh="速率常数或半衰期未同时报告，按 A07 弃权。"))
            continue
        candidates = []
        for half in halves:
            if half["value"] <= 0:
                continue
            candidates.append((half, ln2 / half["value"]))
        best = None
        for rate in rates:
            for half, expected in candidates:
                rel = abs(rate["value"] - expected) / expected if expected else 0.0
                if best is None or rel < best["relative_difference"]:
                    best = {"rate": rate, "half": half, "expected": expected,
                            "relative_difference": rel}
        matched = any(
            abs(rate["value"] - expected) / expected <= limit
            for rate in rates for _half, expected in candidates if expected)
        status = "consistent" if matched else "conflict"
        rows.append(_row(policy, "M04", status,
                         {"rate_values": [r["value"] for r in rates],
                          "half_life_values": [h["value"] for h in halves]},
                         {"ln2_over_t_half": round(best["expected"], 6)} if best else {},
                         limit, source_document_id=source_id,
                         paragraph_id=best["half"]["paragraph_id"] if best else "",
                         locator=best["half"]["locator"] if best else "",
                         context_zh=(f"由半衰期 {best['half']['value']} min 复算 k = ln2/t_half = "
                                     f"{round(best['expected'], 6)}；报告的 k = "
                                     f"{[r['value'] for r in rates]}。"
                                     if best else "")))
    return rows


def _direction_rows(policy: dict, indexes: dict) -> list[dict]:
    """M05: the direction word and the numeric change in the same sentence must have
    the same sign."""
    rows: list[dict] = []
    limit = float(policy["thresholds"]["direction_sign_tolerance"])
    unit_alt = unit_alternation(policy)
    pair = re.compile(rf"(?P<a>[0-9]+(?:\.[0-9]+)?)\s*(?P<ua>{unit_alt})?\s*\bto\b\s*"
                      rf"(?P<b>[0-9]+(?:\.[0-9]+)?)\s*(?P<ub>{unit_alt})?")
    up = re.compile(r"(?i)\b(raised|increased|enhanced|higher|rose|rises|grew)\b")
    down = re.compile(r"(?i)\b(reduced|decreased|lowered|lower|fell|declined|dropped)\b")
    for source_id, index in indexes.items():
        for paragraph in index["paragraphs"]:
            flat = paragraph["text"].replace("\n", " ")
            for match in pair.finditer(flat):
                start = max(0, match.start() - 200)
                window = flat[start:match.end() + 10]
                if not (up.search(window) or down.search(window)):
                    continue
                a, b = float(match.group("a")), float(match.group("b"))
                word_up = bool(up.search(window))
                delta_up = b > a
                status = "consistent" if word_up == delta_up else "conflict"
                rows.append(_row(policy, "M05", status,
                                 {"from": a, "to": b, "direction_word": "increase" if word_up else "decrease"},
                                 {"numeric_direction": "increase" if delta_up else "decrease"},
                                 limit, source_document_id=source_id,
                                 paragraph_id=paragraph["paragraph_id"],
                                 locator=paragraph["locator"],
                                 quote=window.strip(),
                                 finding_type="direction_error",
                                 context_zh=(f"句子说 {'上升' if word_up else '下降'}，而数值从 {a} 到 {b} "
                                             f"是{'上升' if delta_up else '下降'}，方向相反。"
                                             if status == "conflict" else
                                             "方向词与数值同号。")))
    if not rows:
        rows.append(_row(policy, "M05", "unverifiable", {}, {"checked": 0}, limit,
                         reason_zh="材料中没有同时出现方向词与 from-X-to-Y 数值差的句子；按 A07 弃权。"))
    return rows


def _pooled_range_rows(policy: dict, cells: list[dict], targets: list[dict],
                       indexes: dict) -> list[dict]:
    """M06: a declared aggregate must lie inside the [min,max] of its members."""
    rows: list[dict] = []
    limit = float(policy["thresholds"]["pooled_range_tolerance"])
    aggregate = re.compile(r"(?i)\b(?:pooled mean|mean|average|combined)\b[^0-9%\n]{0,60}?"
                           r"([0-9]+(?:\.[0-9]+)?)\s*%")
    by_id = {c.get("cell_id"): c for c in cells}
    for target in targets:
        members = [by_id.get(f"cell:metric_value@{d}") for d in target.get("member_document_ids", [])]
        reported = [m for m in members if m and m.get("value") is not None]
        canonical = target.get("canonical_unit") or next(
            (m.get("unit", "") for m in reported if m.get("unit")), "")
        values = [metric_value_in(m["value"], m.get("unit", ""), canonical, policy) for m in reported]
        if any(v is None for v in values) or len(values) < 2:
            rows.append(_row(policy, "M06", "unverifiable",
                             {"members": [m["source_document_id"] for m in reported],
                              "values": values, "unit": canonical}, {"recomputed": None}, limit,
                             target_id=target.get("target_id"),
                             reason_zh="报告的成员取值少于 2 个，无法做区间包含检查，按 A07 弃权。"))
            continue
        low, high = min(values), max(values)
        declared = []
        for member in members:
            if not member:
                continue
            index = indexes.get(member["source_document_id"])
            if not index:
                continue
            for paragraph in index["paragraphs"]:
                flat = paragraph["text"].replace("\n", " ")
                for match in aggregate.finditer(flat):
                    declared_value = metric_value_in(float(match.group(1)), "%", canonical, policy)
                    if declared_value is None:
                        continue
                    declared.append({"source_document_id": member["source_document_id"],
                                     "paragraph_id": paragraph["paragraph_id"],
                                     "locator": paragraph["locator"],
                                     "value": float(match.group(1)),
                                     "canonical_value": declared_value,
                                     "quote": match.group(0)})
        computed_mean = round(sum(values) / len(values), 6)
        if not declared:
            rows.append(_row(policy, "M06", "consistent",
                             {"members": list(target.get("member_document_ids", [])),
                              "member_values": values, "range": [low, high]},
                             {"engine_mean": computed_mean, "declared_aggregate": None},
                             limit, target_id=target.get("target_id"),
                             context_zh="材料没有印出汇总值；引擎算出的均值按构造必落在成员区间内。"))
            continue
        for item in declared:
            inside = low - limit <= item["canonical_value"] <= high + limit
            status = "consistent" if inside else "conflict"
            rows.append(_row(policy, "M06", status,
                             {"declared_aggregate": item["value"], "range": [low, high],
                              "member_values": values},
                             {"engine_mean": computed_mean}, limit,
                             target_id=target.get("target_id"),
                             source_document_id=item["source_document_id"],
                             paragraph_id=item["paragraph_id"], locator=item["locator"],
                             quote=item["quote"], finding_type="unsupported_pooling",
                             context_zh=(f"印出的汇总值 {item['value']} 落在成员取值区间 "
                                         f"[{low}, {high}] 之外。"
                                         if status == "conflict" else
                                         f"印出的汇总值 {item['value']} 落在成员区间 [{low}, {high}] 内。")))
    return rows


def _synthesis_ref_rows(policy: dict, synthesis: list[dict],
                        cell_ids: set[str], difference_ids: set[str],
                        target_ids: set[str], extra_ids: set[str] | None = None) -> list[dict]:
    """M12: every synthesis statement must be derivable from matrix objects."""
    rows: list[dict] = []
    limit = float(policy["thresholds"]["min_members_for_agreement"])
    known = cell_ids | difference_ids | target_ids | (extra_ids or set())
    for statement in synthesis:
        refs = [r for r in statement.get("derived_from", []) if isinstance(r, str)]
        unresolved = [r for r in refs if r not in known]
        if not refs:
            status, reason = "conflict", "综合陈述没有 derived_from，属自由漂浮结论。"
        elif unresolved:
            status, reason = "conflict", f"引用无法解析：{unresolved}"
        else:
            status, reason = "consistent", "引用全部解析到矩阵对象。"
        rows.append(_row(policy, "M12", status,
                         {"statement_id": statement.get("statement_id"),
                          "derived_from": refs},
                         {"unresolved": unresolved, "known_objects": len(known)},
                         limit, statement_id=statement.get("statement_id"),
                         finding_type="unsupported_synthesis", context_zh=reason))
    return rows


def run_value_checks(policy: dict, cells: list[dict], targets: list[dict],
                     indexes: dict, synthesis: list[dict] | None = None,
                     extra_ids: set[str] | None = None) -> list[dict]:
    rows: list[dict] = []
    rows += _dual_unit_rows(policy, indexes)
    rows += _canonical_unit_rows(policy, cells, targets)
    rows += _duplicate_metric_rows(policy, cells, indexes)
    rows += _rate_half_life_rows(policy, indexes)
    rows += _direction_rows(policy, indexes)
    rows += _pooled_range_rows(policy, cells, targets, indexes)
    cell_ids = {c.get("cell_id") for c in cells if c.get("cell_id")}
    difference_ids = {f"diff:{q.get('question_id')}" for q in targets if q.get("question_id")}
    target_ids = {f"target:{t.get('target_id')}" for t in targets if t.get("target_id")}
    rows += _synthesis_ref_rows(policy, synthesis or [], cell_ids, difference_ids,
                                target_ids, extra_ids)
    return rows


def summarise(policy: dict, rows: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {
        "checks": len(rows),
        "status_counts": counts,
        "conflicts": [row["check_id"] for row in rows if row["status"] == "conflict"],
        "notes": [row["check_id"] for row in rows if row["status"] == "note"],
        "declared_checks": [c["check_id"] for c in policy["numeric_checks"]],
        "note_zh": ("consistent=复算通过；conflict=复算不一致（可判错）；note=无法按公开表归一，"
                    "只记候选不判错；unverifiable=数字无法解析或输入不足，按 A07 弃权。"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic numeric recomputation (advisory).")
    ap.add_argument("--documents", default="", help="JSON: [{source_document_id, path, role}]")
    ap.add_argument("--base-dir", default=".")
    ap.add_argument("--cells", default="", help="JSON: [{cell_id, field_id, source_document_id, value, unit}]")
    ap.add_argument("--targets", default="", help="JSON: [{target_id, member_document_ids}]")
    ap.add_argument("--policy", default=str(POLICY_PATH))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = load_policy(args.policy)
    if not args.documents:
        print(json.dumps({"status": "no_input", "note": "pass --documents",
                          "declared_checks": [c["check_id"] for c in policy["numeric_checks"]]}))
        return 0
    specs = json.loads(pathlib.Path(args.documents).read_text(encoding="utf-8"))
    indexes = ev.load_indexes(specs, pathlib.Path(args.base_dir))
    cells = json.loads(pathlib.Path(args.cells).read_text(encoding="utf-8")) if args.cells else []
    targets = json.loads(pathlib.Path(args.targets).read_text(encoding="utf-8")) if args.targets else []
    rows = run_value_checks(policy, cells, targets, indexes)
    payload = {"rows": rows, "summary": summarise(policy, rows)}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            print(f"{row['check_id']:4s} {row['status']:12s} {row.get('context_zh', '')[:90]}")
        print(json.dumps(payload["summary"]["status_counts"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
