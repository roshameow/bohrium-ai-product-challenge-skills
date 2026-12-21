#!/usr/bin/env python3
"""numeric_audit.py -- deterministic numeric / unit audit of the material and the plan.

  python3 scripts/numeric_audit.py --work /app/work
  python3 scripts/numeric_audit.py --text material.md --json
  python3 scripts/numeric_audit.py --spec /app/work/numeric-claims.json --work /app/work

D01..D15 each carry observed / recomputed / limit_key / limit / locator / context so a
second reviewer can repeat them. Only parseable numbers are judged; anything unparsable
abstains as 'unverifiable' (rule A07). Every threshold comes from
resources/deck-policy.json. Always exit 0.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import deck_common as dc                              # noqa: E402

NUMBER = r"[-+]?\d[\d,]*(?:\.\d+)?"
NUMBER_RE = re.compile(NUMBER)
UNIT_WORDS = ["mg/dL", "mmol/L", "g/dL", "g/L", "µmol/L", "umol/L", "mmHg", "kPa", "kg", "lb",
              "°C", "K", "Å", "nm", "mL", "µL", "uL", "mM", "µM", "uM", "J", "cal", "h", "min",
              "s", "km", "m", "kDa", "Da", "mi"]
_UNIT_ALT = "|".join(sorted((re.escape(u) for u in UNIT_WORDS), key=len, reverse=True))
_GAP = r"[^0-9%％]{0,44}"
AMBIGUOUS_UNITS = {"mg/dl", "mmol/l"}


def _rx(template: str, flags: int = 0) -> re.Pattern:
    """Token substitution instead of %-formatting, so a literal '%' stays literal."""
    body = (template.replace("{{N}}", NUMBER).replace("{{U}}", _UNIT_ALT)
            .replace("{{G}}", _GAP))
    return re.compile(body, flags)


def _to_float(token) -> float | None:
    try:
        return float(str(token).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _decimals(token: str) -> int:
    body = str(token).replace(",", "")
    return len(body.split(".")[-1]) if "." in body else 0


def half_last_digit(token: str) -> float:
    return 0.5 * (10.0 ** (-_decimals(token)))


def numbers(text: str) -> list[dict]:
    out = []
    for match in NUMBER_RE.finditer(text or ""):
        token = match.group(0)
        value = _to_float(token)
        if value is None:
            continue
        tail = text[match.end():match.end() + 12]
        unit_match = re.match(r"\s*([A-Za-zµÅ%/][A-Za-zµÅ0-9/]*|°C)", tail)
        out.append({"token": token, "value": value, "decimals": _decimals(token),
                    "unit": unit_match.group(1) if unit_match else "",
                    "start": match.start(), "end": match.end()})
    return out


def _context(text: str, index: int, window: int = 90) -> str:
    return re.sub(r"\s+", " ", (text or "")[max(0, index - window):index + window]).strip()


def _row(check_id: str, verdict: str, policy: dict, **extra) -> dict:
    limits = policy.get("thresholds", {})
    declared = policy.get("numeric_audit", {})
    spec = next((c for c in declared.get("checks", []) if c["check_id"] == check_id), None) \
        or next((c for c in declared.get("extra_arithmetic", []) if c["check_id"] == check_id), None) \
        or {"limit_key": "pct_tolerance_pp", "binds_to": "C2", "finding_type": "value_mismatch"}
    locator = str(extra.get("locator", ""))
    row = {"check_id": check_id, "name_zh": spec.get("name_zh", ""), "verdict": verdict,
           "limit_key": spec["limit_key"], "limit": limits.get(spec["limit_key"]),
           "binds_to": spec.get("binds_to", "C2"),
           "derived_finding_type": spec.get("finding_type", "value_mismatch"),
           "scope": "page" if locator.startswith("page:") else "material_source"}
    row.update(extra)
    return row


def _limit(policy: dict, key: str, default: float = 0.0) -> float:
    value = policy.get("thresholds", {}).get(key)
    return float(default if value is None else value)


# ----------------------------------------------------------------------------
# D01 percentage three-way agreement
# ----------------------------------------------------------------------------


def check_d01(text: str, locator: str, policy: dict) -> list[dict]:
    out = []
    pattern = _rx(r"({{N}})\s*/\s*({{N}})\s*(?:=|是|为|，|,|\s)?\s*(?:[（(]?\s*)?({{N}})\s*(?:%|％|percent)")
    for match in re.finditer(pattern, text or ""):
        k, n, pct = _to_float(match.group(1)), _to_float(match.group(2)), _to_float(match.group(3))
        if n in (None, 0):
            out.append(_row("D01", "unverifiable", policy, observed=match.group(0),
                            recomputed=None, reason="denominator missing or zero", locator=locator,
                            context=_context(text, match.start())))
            continue
        recomputed = k / n * 100.0
        delta = abs(recomputed - pct)
        out.append(_row("D01", "consistent" if delta <= _limit(policy, "pct_tolerance_pp") else "conflict",
                        policy, observed=match.group(0), recomputed=round(recomputed, 4),
                        delta=round(delta, 4), locator=locator,
                        context=_context(text, match.start())))
    return out


# ----------------------------------------------------------------------------
# D02 explicit arithmetic
# ----------------------------------------------------------------------------


def check_d02(text: str, locator: str, policy: dict) -> list[dict]:
    out = []
    limit = _limit(policy, "sum_abs_tolerance")
    pattern = _rx(r"({{N}})\s*(?:\+|＋|加)\s*({{N}})(?:\s*(?:\+|＋|加)\s*({{N}}))*\s*(?:=|为|等于|是)\s*({{N}})")
    for match in re.finditer(pattern, text or ""):
        statement = match.group(0)
        left, sep, right = statement.partition("=")
        if not sep:
            for marker in ("为", "等于", "是"):
                if marker in statement:
                    left, sep, right = statement.partition(marker)
                    break
        values = [_to_float(re.sub(r"[^0-9.\-]", "", part)) for part in re.split(r"\+|＋|加", left)]
        values = [v for v in values if v is not None]
        total = _to_float(re.sub(r"[^0-9.\-]", "", right))
        if len(values) < 2 or total is None:
            continue
        recomputed = sum(values)
        delta = abs(recomputed - total)
        out.append(_row("D02", "consistent" if delta <= limit else "conflict", policy,
                        observed=statement, recomputed=round(recomputed, 6), delta=round(delta, 6),
                        locator=locator, context=_context(text, match.start())))
    return out


# ----------------------------------------------------------------------------
# D03 percentage points vs percentage change
# ----------------------------------------------------------------------------


def check_d03(text: str, locator: str, policy: dict) -> list[dict]:
    out = []
    limit = _limit(policy, "pp_vs_pct_tolerance")
    patterns = [
        (_rx(r"从\s*({{N}})\s*(?:%|％){{G}}(?:上升|下降|提高|降低|增加|减少)(?:至|到)\s*({{N}})"
             r"\s*(?:%|％){{G}}(?:即|也就是|相当于)?{{G}}({{N}})\s*(?:%|％)"), "zh"),
        (_rx(r"from\s+({{N}})\s*%?{{G}}to\s+({{N}})\s*%?{{G}}(?:i\.e\.|that is|,){{G}}"
             r"({{N}})\s*%?{{G}}", re.I), "en"),
        (_rx(r"从\s*({{N}})\s*(?:%|％){{G}}到\s*({{N}})\s*(?:%|％){{G}}"
             r"(?:提高|下降|增加|减少|上升|降低)(?:了)?{{G}}({{N}})\s*(?:%|％|个百分点|percentage point)"),
         "zh_order"),
    ]
    seen = set()
    for pattern, lang in patterns:
        for match in pattern.finditer(text or ""):
            if match.group(0) in seen:
                continue
            seen.add(match.group(0))
            a, b, stated = (_to_float(match.group(1)), _to_float(match.group(2)),
                            _to_float(match.group(3)))
            if None in (a, b, stated):
                continue
            pp = abs(b - a)
            pct_change = abs(b - a) / a * 100.0 if a else None
            pp_wording = bool(re.search(r"percentage\s*point|百分点|\bpp\b",
                                        text[max(0, match.start() - 40):match.end() + 40], re.I))
            if (abs(stated - pp) <= limit and pct_change is not None
                    and pct_change > pp + limit and not pp_wording):
                verdict, recomputed = "conflict", {"percentage_points": round(pp, 4),
                                                  "relative_percent": round(pct_change, 4)}
                note = ("原文以百分点差值 %s 表达相对变化；相对变化应为 %.4f%%（D03）"
                        % (stated, pct_change))
            elif abs(stated - pp) <= limit:
                verdict, recomputed, note = "consistent", pp, "以百分点表达，写法一致"
            else:
                verdict = "unverifiable"
                recomputed = {"percentage_points": round(pp, 4),
                              "relative_percent": None if pct_change is None
                              else round(pct_change, 4)}
                note = "声明的变化量既不匹配百分点差值也不匹配相对变化：弃权（规则 A07）"
            out.append(_row("D03", verdict, policy, observed=match.group(0), recomputed=recomputed,
                            note_zh=note, lang=lang, locator=locator,
                            context=_context(text, match.start())))
    return out


# ----------------------------------------------------------------------------
# D04 rounding drift / impression rounding
# ----------------------------------------------------------------------------


def check_d04(text: str, locator: str, policy: dict) -> list[dict]:
    out = []
    extra = _limit(policy, "round_drift_tolerance")
    pattern = _rx(r"({{N}})\s*(?:%|％|{{U}})?\s*[（(]?\s*(?:约占|约|约为|大约|≈|~|about|"
                 r"approximately|approx\.|roughly)\s*({{N}})\s*(?:%|％|{{U}})?\s*[)）]?")
    for match in re.finditer(pattern, text or ""):
        printed, approximate = _to_float(match.group(1)), _to_float(match.group(2))
        if None in (printed, approximate):
            continue
        tolerance = half_last_digit(match.group(1)) + half_last_digit(match.group(2)) + extra
        delta = abs(printed - approximate)
        out.append(_row("D04", "consistent" if delta <= tolerance else "conflict", policy,
                        observed=match.group(0), recomputed=printed, delta=round(delta, 6),
                        tolerance=round(tolerance, 6), locator=locator,
                        context=_context(text, match.start())))
    return out


# ----------------------------------------------------------------------------
# D05 CI symmetry
# ----------------------------------------------------------------------------


def check_d05(text: str, locator: str, policy: dict) -> list[dict]:
    out = []
    extra = _limit(policy, "ci_symmetry_tolerance")
    patterns = [
        _rx(r"({{N}})\s*(?:[（(]|,)?\s*(?:95\s*%\s*CI|95%\s*置信区间|CI)[:：]?\s*({{N}})\s*"
            r"(?:–|-|—|至|to)\s*({{N}})", re.I),
        _rx(r"(?:95\s*%\s*CI|95%\s*置信区间|CI)\s*[:：]?\s*({{N}})\s*[（(]\s*({{N}})\s*"
            r"(?:–|-|—|至|to)\s*({{N}})\s*[)）]", re.I),
    ]
    matches = []
    for pattern in patterns:
        matches += [(pattern, m) for m in pattern.finditer(text or "")]
    for pattern, match in matches[:6]:
        point, low, high = (_to_float(match.group(1)), _to_float(match.group(2)),
                            _to_float(match.group(3)))
        if None in (point, low, high):
            continue
        tolerance = (half_last_digit(match.group(1)) + half_last_digit(match.group(2))
                     + half_last_digit(match.group(3)) + extra)
        delta = abs((point - low) - (high - point))
        out.append(_row("D05", "consistent" if delta <= tolerance else "conflict", policy,
                        observed=match.group(0),
                        recomputed={"lower_gap": round(point - low, 4),
                                    "upper_gap": round(high - point, 4)},
                        delta=round(delta, 6), tolerance=round(tolerance, 6), locator=locator,
                        context=_context(text, match.start())))
    return out


# ----------------------------------------------------------------------------
# D06 ratio
# ----------------------------------------------------------------------------


def check_d06(text: str, locator: str, policy: dict) -> list[dict]:
    out = []
    tolerance = _limit(policy, "ratio_rel_tolerance")
    pattern = _rx(r"({{N}})\s*/\s*({{N}})\s*(?:=|≈|is|=)\s*({{N}})\s*(?:%|％)?")
    for match in re.finditer(pattern, text or ""):
        a, b, stated = (_to_float(match.group(1)), _to_float(match.group(2)), _to_float(match.group(3)))
        percent = bool(re.search(r"%|％", match.group(0)))
        if None in (a, b, stated) or not b or not a:
            out.append(_row("D06", "unverifiable", policy, observed=match.group(0), recomputed=None,
                            reason="zero or unparsable operand", locator=locator,
                            context=_context(text, match.start())))
            continue
        recomputed = a / b * (100.0 if percent else 1.0)
        rel = abs(recomputed - stated) / abs(stated)
        out.append(_row("D06", "consistent" if rel <= tolerance else "conflict", policy,
                        observed=match.group(0), recomputed=round(recomputed, 6), rel=round(rel, 6),
                        locator=locator, context=_context(text, match.start())))
    return out


# ----------------------------------------------------------------------------
# D07 unit pairs
# ----------------------------------------------------------------------------


def check_d07(text: str, locator: str, policy: dict) -> list[dict]:
    out = []
    tolerance = _limit(policy, "unit_pair_rel_tolerance")
    pairs = policy.get("unit_pairs", {})
    pattern = _rx(r"({{N}})\s*({{U}})\s*[（(]\s*({{N}})\s*({{U}})\s*[)）]")
    for match in re.finditer(pattern, text or ""):
        value, unit_a, other, unit_b = (_to_float(match.group(1)), match.group(2),
                                        _to_float(match.group(3)), match.group(4))
        key_a, key_b = unit_a.lower(), unit_b.lower()
        if key_a in AMBIGUOUS_UNITS or key_b in AMBIGUOUS_UNITS:
            analyte = bool(re.search(r"glucose|血糖|cholesterol|胆固醇|肌酐|creatinine|hemoglobin|血红蛋白",
                                     text[max(0, match.start() - 80):match.start() + 40], re.I))
            if not analyte:
                out.append(_row("D07", "unverifiable", policy, observed=match.group(0),
                                recomputed=None, locator=locator,
                                reason=("unit pair mg/dL<->mmol/L is ambiguous without an analyte "
                                        "name; abstaining instead of guessing (rule A07)"),
                                context=_context(text, match.start())))
                continue
        spec = None
        for name, definition in pairs.items():
            if {key_a, key_b} == {definition["left"].lower(), definition["right"].lower()}:
                spec = (name, definition)
                break
        if spec is None:
            out.append(_row("D07", "unverifiable", policy, observed=match.group(0), recomputed=None,
                            reason="no published conversion factor for this unit pair",
                            locator=locator, context=_context(text, match.start())))
            continue
        name, definition = spec
        factor, which = definition["factor"], definition["which"]
        left_is_first = key_a == definition["left"].lower()
        if which == "multiply_left_by_factor":
            recomputed = value * factor if left_is_first else other * factor
        elif which == "divide_left_by_factor":
            recomputed = value / factor if left_is_first else other / factor
        else:
            recomputed = value + factor if left_is_first else value
        printed = other if left_is_first else value
        rel = abs(recomputed - printed) / abs(printed) if printed else float("inf")
        out.append(_row("D07", "consistent" if rel <= tolerance else "conflict", policy,
                        observed=match.group(0), recomputed=round(recomputed, 6),
                        rel=round(rel, 6) if rel != float("inf") else "inf", pair=name,
                        locator=locator, context=_context(text, match.start())))
    return out


# ----------------------------------------------------------------------------
# D08 SI prefixes
# ----------------------------------------------------------------------------


def check_d08(text: str, locator: str, policy: dict) -> list[dict]:
    out = []
    tolerance = _limit(policy, "scale_rel_tolerance")
    multipliers = {"k": 1e3, "M": 1e6, "G": 1e9, "m": 1e-3, "µ": 1e-6, "u": 1e-6,
                   "n": 1e-9, "p": 1e-12}
    pattern = _rx(r"({{N}})\s*([kMGmunpµ])([A-Za-zµ]+)\s*[（(=]?\s*({{N}})\s*\3")
    for match in re.finditer(pattern, text or ""):
        value, prefix, _unit, stated = (_to_float(match.group(1)), match.group(2),
                                        match.group(3), _to_float(match.group(4)))
        if None in (value, stated) or prefix not in multipliers:
            continue
        recomputed = value * multipliers[prefix]
        rel = abs(recomputed - stated) / abs(stated) if stated else float("inf")
        out.append(_row("D08", "consistent" if rel <= tolerance else "conflict", policy,
                        observed=match.group(0), recomputed=round(recomputed, 6),
                        rel=round(rel, 6) if rel != float("inf") else "inf", prefix=prefix,
                        locator=locator, context=_context(text, match.start())))
    return out


# ----------------------------------------------------------------------------
# D09 chart cached data vs page claim (data binding)
# ----------------------------------------------------------------------------


def check_d09(claims: dict, chart_objects: list[dict], policy: dict) -> list[dict]:
    out = []
    tolerance = _limit(policy, "chart_claim_rel_tolerance")
    for chart in chart_objects:
        if not chart.get("cached_data"):
            continue
        data = chart.get("cached_data") or {}
        values = [v for series in data.get("series", []) for v in series.get("values", [])
                  if isinstance(v, (int, float))]
        page = chart.get("page")
        claim = (claims.get(page) or {}).get("claim", "")
        stripped = re.sub(r"(?:figure|fig\.?|table|图|表)\s*\d+[a-z]?", " ", claim, flags=re.I)
        claim_numbers = [n["value"] for n in numbers(stripped) if n["value"] and abs(n["value"]) >= 2]
        if not values or not claim_numbers:
            out.append(_row("D09", "unverifiable", policy,
                            observed={"chart_values": values[:6], "claim_numbers": claim_numbers},
                            recomputed=None, page=page,
                            reason="claim carries no number to bind, or the chart has no cached data"))
            continue
        bound = None
        pool = values + [sum(values) / len(values)]
        for number in claim_numbers:
            for candidate in pool:
                if candidate and abs(candidate - number) / abs(number) <= tolerance:
                    bound = {"claim_number": number, "data_value": candidate}
                    break
            if bound:
                break
        out.append(_row("D09", "consistent" if bound else "unverifiable", policy,
                        observed={"claim_numbers": claim_numbers, "data_max": max(values),
                                  "data_values": values[:8]}, recomputed=bound, page=page,
                        note_zh="" if bound else "主张数值无法与图表缓存数据绑定：记不可判定，"
                                               "不判冲突（规则 A07）"))
    return out


# ----------------------------------------------------------------------------
# D11 mean / median
# ----------------------------------------------------------------------------


def check_d11(text: str, locator: str, policy: dict) -> list[dict]:
    """A stated mean/median must match the enumerated values that follow the keyword.

    The enumeration must be contiguous (', ' / '、' separated). Sentences that merely
    mention "median" next to unrelated numbers abstain instead of producing a false
    conflict (rule A07 + misjudgement table).
    """
    out = []
    tolerance = _limit(policy, "stat_rel_tolerance")
    keyword = re.compile(r"(平均|均值|中位|mean|median|average)", re.I)
    stated_marker = re.compile(r"\s*(?:为|是|is|of|=|:|≈|->|→|得到|给出)\s*(%s)" % NUMBER, re.I)
    for sentence in re.split(r"[。！？\n]|(?<=[.;])\s", text or ""):
        hit = keyword.search(sentence)
        if not hit:
            continue
        tail = sentence[hit.end():]
        enumeration = re.match(r"[^0-9]{0,16}(%s\s*(?:[、,]|and|和|，)\s*(?:%s\s*(?:[、,]|and|和|，)??\s*)*)"
                               % (NUMBER, NUMBER), tail)
        if not enumeration:
            continue
        listed_tokens = NUMBER_RE.findall(enumeration.group(1))
        if len(listed_tokens) < 2:
            continue
        listed = [_to_float(t) for t in listed_tokens]
        rest = tail[enumeration.end():]
        marker = stated_marker.match(rest)
        if not marker:
            continue
        stated = _to_float(marker.group(1))
        if stated is None or not listed or None in listed:
            continue
        claims_mean = bool(re.search(r"平均|均值|mean|average", hit.group(1), re.I))
        recomputed = sum(listed) / len(listed) if claims_mean else sorted(listed)[len(listed) // 2]
        rel = abs(recomputed - stated) / abs(stated) if stated else float("inf")
        out.append(_row("D11", "consistent" if rel <= tolerance else "conflict", policy,
                        observed=sentence.strip()[:160], recomputed=round(recomputed, 6),
                        rel=round(rel, 6) if rel != float("inf") else "inf",
                        statistic="mean" if claims_mean else "median", locator=locator,
                        context=_context(text, max(0, (text or "").find(sentence.strip()[:20])))))
    return out


# ----------------------------------------------------------------------------
# D12 subgroup counts vs N
# ----------------------------------------------------------------------------


def check_d12(text: str, locator: str, policy: dict) -> list[dict]:
    out = []
    tolerance = _limit(policy, "n_flow_abs_tolerance")
    total_pattern = _rx(r"(?:\bN\s*=|总(?:人数|样本|数)?\s*(?:=|为)?)\s*({{N}})")
    subgroup_pattern = _rx(r"(?:\bn\s*=|N\s*=)\s*({{N}})|({{N}})\s*(?:人|例|名)", re.I)
    for total_match in total_pattern.finditer(text or ""):
        window = (text or "")[max(0, total_match.start() - 200):total_match.end() + 260]
        total_span = (total_match.start() - max(0, total_match.start() - 200),
                      total_match.end() - max(0, total_match.start() - 200))
        values = []
        for found in subgroup_pattern.finditer(window):
            if found.start() <= total_span[1] and found.end() >= total_span[0]:
                continue                       # the total's own number is not a subgroup count
            value = _to_float(found.group(1) or found.group(2))
            if value is not None:
                values.append(value)
        total = _to_float(total_match.group(1))
        if len(values) < 2 or total is None:
            continue
        candidates = {_to_float(m.group(1)) for m in total_pattern.finditer(window)}
        candidates = {c for c in candidates if c is not None}
        if len(candidates) > 1:
            out.append(_row("D12", "unverifiable", policy,
                            observed={"total_candidates": sorted(candidates),
                                      "subgroup_values": values}, recomputed=None, locator=locator,
                            reason="more than one candidate total in scope: binding is ambiguous, "
                                   "abstaining instead of guessing (rule A07)"))
            break
        recomputed = sum(values)
        out.append(_row("D12", "consistent" if abs(recomputed - total) <= tolerance else "conflict",
                        policy, observed={"reported_total": total, "subgroup_values": values},
                        recomputed=round(recomputed, 6), delta=round(abs(recomputed - total), 6),
                        locator=locator, context=_context(text, total_match.start())))
    return out


# ----------------------------------------------------------------------------
# D13 relative change
# ----------------------------------------------------------------------------


def check_d13(text: str, locator: str, policy: dict) -> list[dict]:
    out = []
    tolerance = _limit(policy, "ratio_rel_tolerance")
    pattern = _rx(r"(?:由|从)?\s*({{N}})\s*(?:%|％|mg|units)?\s*(?:变为|下降到|上升到|降至|升至|to)\s*"
                 r"({{N}})\s*(?:%|％|mg|units)?\s*[，,（(]?\s*(?:下降|上升|降低|提高|减少|增加|"
                 r"decreased|increased)\s*(?:了)?\s*({{N}})\s*(?:%|％)", re.I)
    for match in re.finditer(pattern, text or ""):
        old, new, stated = (_to_float(match.group(1)), _to_float(match.group(2)),
                            _to_float(match.group(3)))
        if None in (old, new, stated) or not old:
            continue
        recomputed = abs(new - old) / old * 100.0
        rel = abs(recomputed - stated) / stated if stated else float("inf")
        out.append(_row("D13", "consistent" if rel <= tolerance else "conflict", policy,
                        observed=match.group(0), recomputed=round(recomputed, 6),
                        rel=round(rel, 6) if rel != float("inf") else "inf", locator=locator,
                        context=_context(text, match.start())))
    return out


# ----------------------------------------------------------------------------
# D14 table row totals
# ----------------------------------------------------------------------------


TOTAL_WORDS = ("total", "sum", "合计", "总计", "小计", "共", "combined")


def is_total_row(header: list[str] | None, cells: list[str]) -> bool:
    """Only judge a row as parts+total when the header says the last cell IS a total."""
    if not header or len(header) < 3:
        return False
    last = str(header[-1]).strip().lower()
    if not any(word in last for word in TOTAL_WORDS):
        return False
    if any(token in last for token in ("rate", "pct", "percent", "%", "比例", "率")):
        return False
    return True


def check_d14(cells: list[str], locator: str, policy: dict, header: list[str] | None = None) -> list[dict]:
    if header is not None and not is_total_row(header, cells):
        return []
    values = [_to_float(c) for c in cells]
    numbers_only = [v for v in values if v is not None]
    if len(numbers_only) < 3:
        return []
    total, parts = numbers_only[-1], numbers_only[:-1]
    limit = _limit(policy, "sum_abs_tolerance")
    delta = abs(sum(parts) - total)
    return [_row("D14", "consistent" if delta <= limit else "conflict", policy,
                 observed=cells, recomputed=round(sum(parts), 6), delta=round(delta, 6),
                 locator=locator, context="table row")]


# ----------------------------------------------------------------------------
# D15 time / length conversions
# ----------------------------------------------------------------------------


def check_d15(text: str, locator: str, policy: dict) -> list[dict]:
    out = []
    tolerance = _limit(policy, "unit_pair_rel_tolerance")
    patterns = [(_rx(r"({{N}})\s*(?:min|分钟)\s*[（(=]?\s*({{N}})\s*(?:s|秒)"), 60.0),
                (_rx(r"({{N}})\s*(?:h|小时)\s*[（(=]?\s*({{N}})\s*(?:min|分钟)"), 60.0),
                (_rx(r"({{N}})\s*(?:km|千米|公里)\s*[（(=]?\s*({{N}})\s*(?:m|米)"), 1000.0)]
    for pattern, factor in patterns:
        for match in re.finditer(pattern, text or ""):
            value, stated = _to_float(match.group(1)), _to_float(match.group(2))
            if None in (value, stated):
                continue
            recomputed = value * factor
            rel = abs(recomputed - stated) / stated if stated else float("inf")
            out.append(_row("D15", "consistent" if rel <= tolerance else "conflict", policy,
                            observed=match.group(0), recomputed=round(recomputed, 6),
                            rel=round(rel, 6) if rel != float("inf") else "inf", factor=factor,
                            locator=locator, context=_context(text, match.start())))
    return out


ALL_TEXT_CHECKS = [check_d01, check_d02, check_d03, check_d04, check_d05, check_d06, check_d07,
                   check_d08, check_d11, check_d12, check_d13, check_d15]


def audit_text(text: str, locator: str, policy: dict) -> list[dict]:
    results = []
    for check in ALL_TEXT_CHECKS:
        results += check(text, locator, policy)
    return results


# ----------------------------------------------------------------------------
# driver
# ----------------------------------------------------------------------------


def audit(work: pathlib.Path, policy: dict, spec_path: str | None = None) -> dict:
    material = dc.read_json(work / "material-index.json", {}) or {}
    plan = dc.read_json(work / "slide-plan.json", {}) or {}
    migration = dc.read_json(work / "figure-migration.json", {}) or {}
    spec = dc.read_json(spec_path, {}) if spec_path else {}
    results: list[dict] = []
    scanned = 0
    header_by_scope: dict = {}
    for unit in material.get("units") or []:
        scanned += 1
        results += audit_text(unit.get("text", ""), unit.get("locator", ""), policy)
        if unit.get("kind") == "table_header" and unit.get("cells"):
            header_by_scope[unit.get("scope")] = unit["cells"]
        if unit.get("kind") == "table_row" and unit.get("cells"):
            results += check_d14(unit["cells"], unit.get("locator", ""), policy,
                                 header=header_by_scope.get(unit.get("scope")))
    claims: dict = {}
    for slide in plan.get("slides", []):
        claims[slide.get("index")] = {"claim": slide.get("claim", "")}
        text = "\n".join([str(slide.get("claim") or ""),
                          " ".join(str(b.get("text") or "") for b in slide.get("bullets", [])),
                          " ".join(str(f.get("caption") or "") for f in slide.get("figure_refs", [])),
                          " ".join(str(s.get("quote") or "") for s in slide.get("sources", [])[:2])])
        scanned += 1
        results += audit_text(text, "page:%s" % slide.get("index"), policy)
    for index, declared in enumerate((spec or {}).get("claims", []) or [], start=1):
        kind = declared.get("kind")
        locator = declared.get("locator", "spec:%d" % index)
        text = str(declared.get("text") or "")
        dispatch = {"percent_change": check_d13, "unit_pair": check_d07, "ci": check_d05,
                    "ratio": check_d06, "mean_or_median": check_d11, "percent": check_d01,
                    "rounding": check_d04}.get(kind)
        if dispatch:
            results += dispatch(text, locator, policy)
        else:
            results.append(_row("D01", "unverifiable", policy, observed=text, recomputed=None,
                                locator=locator,
                                reason=("declared kind %r has no recomputation rule; abstaining "
                                        "(rule A07)" % kind)))
    results += check_d09(claims, (migration or {}).get("objects", []), policy)
    conflicts = [r for r in results if r["verdict"] == "conflict"]
    unverifiable = [r for r in results if r["verdict"] == "unverifiable"]
    others = [r for r in results if r["verdict"] not in ("conflict", "unverifiable")]
    payload = {"schema": "editable-academic-deck-numeric-audit/v1",
               "policy_sha256": dc.policy_sha256(), "claims_scanned": scanned,
               "checks_run": len(results), "results": results,
               "totals": {"consistent": len(others), "conflict": len(conflicts),
                          "unverifiable": len(unverifiable)},
               "conflicts": conflicts,
               "by_check": {cid: sum(1 for r in results if r["check_id"] == cid)
                            for cid in sorted({r["check_id"] for r in results})},
               "note_zh": ("只有能解析的数字才判 conflict；解析失败一律 unverifiable 并弃权（规则 A07）。"
                           "每条都带 observed / recomputed / limit_key / limit / locator / context。"),
               "limits_note_zh": ("它不判断数字在科学上是否正确，只检查同一材料内的自洽性与换算；"
                                 "无法解析或绑定不唯一的写法只会弃权，不会被误判为冲突。")}
    dc.write_json(work / "numeric-audit.json", payload)
    return payload


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Numeric / unit audit (advisory, exit 0).")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--text", default=None)
    ap.add_argument("--spec", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        policy = dc.load_policy()
        if args.text:
            text = pathlib.Path(args.text).read_text(encoding="utf-8", errors="replace")
            results = audit_text(text, args.text, policy)
            payload = {"source": args.text, "checks_run": len(results), "results": results,
                       "totals": {"conflict": sum(r["verdict"] == "conflict" for r in results),
                                  "unverifiable": sum(r["verdict"] == "unverifiable" for r in results),
                                  "consistent": sum(r["verdict"] not in ("conflict", "unverifiable")
                                                    for r in results)}}
        else:
            payload = audit(pathlib.Path(args.work), policy, args.spec)
    except Exception as exc:                              # noqa: BLE001
        payload = {"error": "%s: %s" % (type(exc).__name__, exc),
                   "note_zh": "诊断信息；脚本恒 exit 0，不拒答任何输入"}
    if args.text:
        print(json.dumps(payload, ensure_ascii=False, indent=1) if args.json else
              "numeric_audit: %s" % json.dumps(payload.get("totals"), ensure_ascii=False))
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=1) if args.json else
              "numeric_audit: %s" % json.dumps(payload.get("totals") or payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
