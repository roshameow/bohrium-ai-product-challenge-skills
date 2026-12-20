#!/usr/bin/env python3
"""Deterministic consistency audit over the Agent-declared element inventory.

Turns the declared readings (axes, ticks, units, series, points, error bars,
significance markers, scale bars, table cells) into the 20 published checks of
`resources/figure-policy.json`, each with an attributed basis
{field, offending value, limit} so a second reviewer can reproduce the finding.

This script NEVER reads a value out of an image by itself and never invents one.
It only recomputes what the Agent declared and what the material really says, and
it reports "I could not check this" as `pending_recheck` / `not_checked` instead
of guessing. Exit code is always 0.

  python3 /skills/weekly-skill/scripts/consistency_audit.py \
      --spec /app/work/spec.json --probe /app/work/probe.json \
      --evidence /app/work/evidence.json --out /app/work/findings.json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import math
import pathlib
import re
import time

POLICY_REL = "resources/figure-policy.json"
NUM_RE = re.compile(r"[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?")
UNIT_RE = re.compile(r"\(([^()]{1,18})\)")
TOTAL_RE = re.compile(r"(?i)(total|合计|全部|总体|sum)")
SIG_WORD_RE = re.compile(r"(?i)(significant|显著|statistically different|差异有统计学意义)")
PANEL_LETTER_RE = re.compile(r"(?:^|[\s(（\[])([a-hA-H])[)）\]]")


def to_float(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if not isinstance(value, str):
        return None
    match = NUM_RE.search(value.replace(",", ""))
    if not match:
        return None
    try:
        return float(match.group(0).replace(",", ""))
    except ValueError:
        return None


def is_number(value) -> bool:
    return to_float(value) is not None


def close(a, b, rel_tol, abs_tol=0.0) -> bool:
    if a is None or b is None:
        return False
    return abs(a - b) <= max(abs_tol, rel_tol * max(abs(a), abs(b), 1e-12))


def norm_label(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def unit_in_label(label: str, unit: str) -> bool:
    """True only if `unit` appears as a whole unit token (so V does not match "mV")."""
    label = str(label or "")
    if not unit:
        return False
    pattern = r"(?<![A-Za-z\u00b5])" + re.escape(unit) + r"(?![A-Za-z])"
    try:
        return bool(re.search(pattern, label))
    except re.error:
        return unit in label


def label_unit_token(label: str) -> str:
    match = UNIT_RE.search(str(label or ""))
    if match:
        return match.group(1).strip()
    return ""


def unit_family(unit: str):
    return FAMILY_INDEX.get(unit), unit


def prefix_order(unit: str, family: str):
    """10^k of the metric prefix, relative to the family's base unit."""
    members = FAMILY_MEMBERS.get(family, [])
    base = family if family in members else None
    if base and unit.endswith(base):
        prefix = unit[: len(unit) - len(base)]
        return PREFIX_ORDER.get(prefix)
    candidates = [m for m in members if unit.endswith(m)]
    if not candidates:
        return None
    member = max(candidates, key=len)
    return PREFIX_ORDER.get(unit[: len(unit) - len(member)])


def geometric(values, rel_tol):
    ratios = [values[i + 1] / values[i] for i in range(len(values) - 1)
              if values[i] not in (0, None)]
    if len(ratios) < 2:
        return None
    mean = sum(ratios) / len(ratios)
    if all(abs(r - mean) <= rel_tol * mean for r in ratios):
        return mean
    return None


def arithmetic(values, rel_tol):
    diffs = [values[i + 1] - values[i] for i in range(len(values) - 1)]
    if len(diffs) < 2:
        return None
    mean = sum(diffs) / len(diffs)
    span = max(abs(mean), 1e-12)
    if all(abs(d - mean) <= rel_tol * span for d in diffs):
        return mean
    return None


def finding(check_id, ftype, crit, field, offending, limit, message, locator=None, item_id=None):
    return {"check_id": check_id, "finding_type": ftype, "criticality": crit,
            "basis": {"field": field, "offending_value": offending, "limit": limit},
            "message_zh": message, "locator": locator, "item_id": item_id}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic consistency audit (advisory, exit 0).")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--probe", required=True)
    ap.add_argument("--evidence", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    global FAMILY_INDEX, FAMILY_MEMBERS, PREFIX_ORDER
    t0 = time.time()
    skill_root = pathlib.Path(args.skill_root)
    policy = json.loads((skill_root / POLICY_REL).read_text(encoding="utf-8"))
    limits = policy["limits"]
    CHECKS = {c["id"]: c for c in policy["consistency_checks"]}
    SEV = policy["severity_matrix"]
    FAMILY_MEMBERS = {family: list(members) for family, members in policy["unit_families"].items()}
    FAMILY_INDEX = {}
    for family, members in FAMILY_MEMBERS.items():
        for member in members:
            FAMILY_INDEX.setdefault(member, family)
    PREFIX_ORDER = policy["unit_prefix_order"]
    CONV = policy["unit_conversions"]

    spec = json.loads(pathlib.Path(args.spec).read_text(encoding="utf-8"))
    probe = json.loads(pathlib.Path(args.probe).read_text(encoding="utf-8"))
    evidence = {}
    if args.evidence and pathlib.Path(args.evidence).exists():
        evidence = json.loads(pathlib.Path(args.evidence).read_text(encoding="utf-8"))
    anchor_status = {row["item_id"]: row["status"] for row in evidence.get("rows", [])}
    capped = set(evidence.get("capped", []))

    axes = {a.get("element_id"): a for a in spec.get("axes", []) or []}
    panels = {p.get("panel_id"): p for p in spec.get("panels", []) or []}
    captions = spec.get("captions", []) or []
    caption_text = "\n".join(norm_label(c.get("anchor") or c.get("text") or "") for c in captions)
    findings = []
    check_rows = []

    def add(check_id, ftype, field, offending, limit, message, locator=None, item_id=None):
        crit = CHECKS[check_id]["criticality"]
        findings.append(finding(check_id, ftype, crit, field, offending, limit, message,
                                locator, item_id))

    def axis_for(panel_id, letter):
        """Find the axis element for a panel + x/y letter."""
        candidates = [a for a in axes.values()
                      if (a.get("panel_id") == panel_id) and (a.get("axis") in (letter, letter.upper()))]
        if candidates:
            return candidates[0]
        candidates = [a for a in axes.values() if a.get("panel_id") in (None, panel_id)]
        for cand in candidates:
            if cand.get("axis") in (letter, letter.upper()):
                return cand
        return None

    # ---------------------------------------------------------------- C01/C02
    c01_findings = []
    for axis in spec.get("axes", []) or []:
        label = norm_label(axis.get("label"))
        unit = norm_label(axis.get("unit"))
        eid = axis.get("element_id")
        if not label:
            continue
        if unit and not unit_in_label(label, unit):
            token = label_unit_token(label)
            if token:
                fam_decl, _ = unit_family(unit)
                fam_label, _ = unit_family(token)
                if fam_decl and fam_label and fam_decl == fam_label:
                    p_decl = prefix_order(unit, fam_decl)
                    p_lab = prefix_order(token, fam_label)
                    if p_decl is not None and p_lab is not None and p_decl != p_lab:
                        magnitude = 10 ** abs(p_lab - p_decl)
                        direction = ("声明单位比标签大" if p_decl > p_lab
                                     else "声明单位比标签小")
                        c01_findings.append(finding(
                            "C02", "conflict", CHECKS["C02"]["criticality"],
                            "unit vs label unit", f"declared={unit}, label=({token})",
                            "same family, same order of magnitude",
                            f"单位量级不一致：声明 {unit}，标签写作 ({token})，"
                            f"相差 {magnitude:g} 倍（{direction}）。",
                            axis.get("locator"), eid))
                    else:
                        c01_findings.append(finding(
                            "C01", "inconsistency", CHECKS["C01"]["criticality"],
                            "unit vs label unit", f"declared={unit}, label=({token})",
                            "declared unit must appear in the label",
                            f"声明单位 {unit} 未出现在轴标签“{label}”中（标签单位为 {token}）。",
                            axis.get("locator"), eid))
                else:
                    c01_findings.append(finding(
                        "C02", "conflict", CHECKS["C02"]["criticality"],
                        "unit vs label unit", f"declared={unit}, label=({token})",
                        "declared unit must match the unit printed on the axis",
                        f"单位冲突：声明 {unit}，标签写作 ({token})。",
                        axis.get("locator"), eid))
            else:
                c01_findings.append(finding(
                    "C01", "missing_element", CHECKS["C01"]["criticality"],
                    "unit vs label unit", f"declared={unit}, label has no unit",
                    "axis label must carry the unit",
                    f"轴标签“{label}”没有任何单位，但声明了单位 {unit}。",
                    axis.get("locator"), eid))
    findings.extend(c01_findings)

    # ------------------------------------------------------- C03/C04/C05 axis
    c03_findings, c04_findings, c05_findings = [], [], []
    for axis in spec.get("axes", []) or []:
        eid = axis.get("element_id")
        ticks = [to_float(t) for t in (axis.get("ticks") or [])]
        ticks = [t for t in ticks if t is not None]
        scale = (axis.get("scale_type") or "unknown").lower()
        if len(ticks) >= limits["tick_min_count"] and all(
                ticks[i + 1] > ticks[i] for i in range(len(ticks) - 1)) or \
                (len(ticks) >= limits["tick_min_count"] and all(
                    ticks[i + 1] < ticks[i] for i in range(len(ticks) - 1))):
            ordered = ticks if ticks[-1] > ticks[0] else list(reversed(ticks))
            a_step = arithmetic(ordered, limits["tick_rel_tolerance"])
            g_step = geometric(ordered, limits["log_spacing_rel_tolerance"])
            direction = "increasing" if ticks[-1] > ticks[0] else "decreasing"
            declared_dir = str(axis.get("direction") or "increasing").lower()
            declared_dir = {"ascending": "increasing", "descending": "decreasing",
                            "升": "increasing", "降": "decreasing"}.get(declared_dir, declared_dir)
            if declared_dir in ("increasing", "decreasing") and declared_dir != direction:
                c05_findings.append(finding(
                    "C05", "inconsistency", CHECKS["C05"]["criticality"],
                    "axis.direction vs tick order",
                    f"declared={declared_dir}, ticks={ticks}", "declared direction must match the ticks",
                    f"轴方向声明为 {declared_dir}，但刻度序为 {direction}。",
                    axis.get("locator"), eid))
            if scale in policy["scale_types_log"]:
                if a_step is not None and g_step is None:
                    c04_findings.append(finding(
                        "C04", "conflict", CHECKS["C04"]["criticality"],
                        "scale_type vs tick spacing",
                        f"declared={scale}, ticks={ticks}, equal arithmetic step={a_step:g}",
                        "log axes have geometric spacing",
                        f"声明为对数轴（{scale}），但刻度是等差（步长 {a_step:g}）——读数很可能是线性轴。",
                        axis.get("locator"), eid))
                elif g_step is not None:
                    base = {"log10": 10.0, "log2": 2.0, "ln": math.e}.get(scale)
                    if base and not close(g_step, base, 0.25):
                        findings.append(finding(
                            "C04", "advisory", CHECKS["C04"]["criticality"],
                            "log base vs tick ratio", f"declared={scale}, ratio={g_step:g}",
                            f"ratio should be ~{base:g}",
                            f"对数轴声明为 {scale}，刻度比值为 {g_step:g}（常见应为 ~{base:g}）。",
                            axis.get("locator"), eid))
            elif scale == "linear":
                if g_step is not None and a_step is None:
                    c04_findings.append(finding(
                        "C04", "conflict", CHECKS["C04"]["criticality"],
                        "scale_type vs tick spacing",
                        f"declared=linear, ticks={ticks}, equal geometric ratio={g_step:g}",
                        "linear axes have arithmetic spacing",
                        f"声明为线性轴，但刻度是等比（比值 {g_step:g}）——这正是“把对数轴当线性轴”。",
                        axis.get("locator"), eid))
                elif a_step is None and g_step is None:
                    c03_findings.append(finding(
                        "C03", "inconsistency", CHECKS["C03"]["criticality"],
                        "axis.ticks spacing", f"ticks={ticks}",
                        f"equal arithmetic step within {limits['tick_rel_tolerance']:.0%}",
                        f"声明为线性轴，但刻度既不等差也不等比：{ticks}。",
                        axis.get("locator"), eid))
        elif len(ticks) >= 2 and scale in ("linear",) + tuple(policy["scale_types_log"]):
            check_rows.append({"check_id": "C03", "status": "pending_recheck",
                               "reason_zh": f"刻度数 {len(ticks)} 少于 {limits['tick_min_count']}，无法判定间隔规律"})
    findings.extend(c03_findings + c04_findings + c05_findings)

    # ------------------------------------------------------------------- C06
    c06 = []
    for point in spec.get("points", []) or []:
        pid = point.get("panel_id")
        for letter, key in (("x", "x"), ("y", "y")):
            value = to_float(point.get(key))
            if value is None:
                continue
            axis = axis_for(pid, (point.get("axis_" + letter) or letter))
            if not axis:
                continue
            ticks = [t for t in (to_float(t) for t in (axis.get("ticks") or [])) if t is not None]
            if len(ticks) < 2:
                continue
            lo, hi = min(ticks), max(ticks)
            step = (hi - lo) / max(len(ticks) - 1, 1)
            tol = limits["value_range_tolerance_frac"] * (hi - lo) + abs(step)
            if value < lo - tol or value > hi + tol:
                c06.append(finding(
                    "C06", "conflict", CHECKS["C06"]["criticality"],
                    f"point {letter} value vs axis range",
                    f"value={value}, axis=[{lo:g},{hi:g}]", f"[{lo - tol:g},{hi + tol:g}]",
                    f"数据点 {point.get('element_id')} 的 {letter}={value:g} 落在轴 {axis.get('element_id')} "
                    f"量程 [{lo:g},{hi:g}] 之外——只可能是误读或错配了轴。",
                    point.get("locator"), point.get("element_id")))
    findings.extend(c06)

    # ------------------------------------------------------------------- C07
    c07 = []
    declared_def = spec.get("notes", {}).get("errorbar_definition_declared") if isinstance(
        spec.get("notes"), dict) else None
    for eb in spec.get("error_bars", []) or []:
        definition = str(eb.get("definition") or "unknown").lower()
        if definition in ("unknown", ""):
            continue
        markers = policy["errorbar_caption_markers"]
        scoped = caption_text
        if not scoped and declared_def:
            scoped = str(declared_def)
        if not scoped:
            check_rows.append({"check_id": "C07", "status": "pending_recheck",
                               "reason_zh": "材料未提供图注文字，无法核对误差线语义"})
            continue
        matched = [name for name, tokens in markers.items()
                   if any(tok.lower() in scoped.lower() for tok in tokens)]
        if matched and definition not in matched:
            c07.append(finding(
                "C07", "conflict", CHECKS["C07"]["criticality"],
                "error_bar.definition vs caption",
                f"declared={definition}, caption says {matched}",
                "error bar definition must agree with the caption",
                f"误差线声明为 {definition}，但图注只写到 {matched}（图注：“{scoped[:80]}”）。",
                eb.get("locator"), eb.get("element_id")))
        elif not matched:
            check_rows.append({"check_id": "C07", "status": "pass",
                               "reason_zh": "图注未声明误差线语义；未强行给出定义（遵循 C07 规则）"})
    findings.extend(c07)

    # ------------------------------------------------------------------- C08
    for eb in spec.get("error_bars", []) or []:
        value = to_float(eb.get("value"))
        if value is not None and value <= limits["errorbar_min_value"]:
            add("C08", "inconsistency", "error_bar.value", f"value={value}", "> 0",
                f"误差线幅值为 {value:g}，必须为正。", eb.get("locator"), eb.get("element_id"))

    # ------------------------------------------------------------------- C09
    panel_letters = []
    for match in re.finditer(r"\(([a-hA-H])\)", caption_text):
        panel_letters.append(match.group(1).lower())
    declared_letters = []
    for panel in spec.get("panels", []) or []:
        letter = str(panel.get("label") or panel.get("panel_id") or "").strip("() ").lower()
        if letter:
            declared_letters.append(letter)
    if caption_text and (panel_letters or declared_letters):
        for letter in declared_letters:
            if panel_letters and letter not in panel_letters:
                add("C09", "missing_element", "panel.label vs caption letters",
                    f"declared panel '{letter}' not in caption letters {sorted(set(panel_letters))}",
                    "declared panel must appear in the caption",
                    f"清单声明了面板 ({letter})，但图注字母为 {sorted(set(panel_letters))}，找不到对应。",
                    locator=None, item_id=letter)
        for letter in sorted(set(panel_letters)):
            if declared_letters and letter not in declared_letters:
                add("C09", "missing_element", "caption letters vs panel inventory",
                    f"caption letter '{letter}' not in declared panels {declared_letters}",
                    "every caption letter must be accounted for",
                    f"图注出现面板 ({letter})，但元素清单里没有它——记为缺项，不构造其像素内容。",
                    locator=None, item_id=letter)

    # ------------------------------------------------------------------- C10
    legend_tokens = {}
    for entry in spec.get("legend_entries", []) or []:
        token = norm_label(entry.get("token") or entry.get("label"))
        if token:
            legend_tokens[token] = entry
    for series in spec.get("series", []) or []:
        token = norm_label(series.get("legend_token") or series.get("name"))
        if not token:
            add("C10", "missing_element", "series.legend_token", f"series={series.get('element_id')}",
                "series must map to a legend entry or be named in the caption",
                f"系列 {series.get('element_id')} 既没有图例条目也没有图注命名。",
                series.get("locator"), series.get("element_id"))
            continue
        if legend_tokens and token not in legend_tokens and token.lower() not in caption_text.lower():
            add("C10", "inconsistency", "series vs legend tokens",
                f"series='{token}' not in legend {sorted(legend_tokens)[:6]}",
                "series must map to a legend entry", series.get("locator"), series.get("element_id"))
    used = {norm_label(s.get("legend_token") or s.get("name")) for s in spec.get("series", []) or []}
    for token, entry in legend_tokens.items():
        if token and token not in used:
            add("C10", "missing_element", "legend entry without series",
                f"legend='{token}'", "every legend entry must map to a series",
                entry.get("locator"), entry.get("element_id"))

    # --------------------------------------------------------------- C11/C12
    for table in spec.get("tables", []) or []:
        tid = table.get("table_id")
        groups = table.get("groups") or []
        total_n = to_float(table.get("reported_total_n"))
        if groups and total_n is not None:
            values = [to_float(g.get("n")) for g in groups]
            if all(v is not None for v in values):
                total = sum(values)
                if abs(total - total_n) > limits["n_abs_tolerance"]:
                    add("C11", "conflict", f"{tid}.groups n", f"sum={total:g}", f"reported N={total_n:g}",
                        f"表 {tid} 分组 n 之和为 {total:g}，与报告的 N={total_n:g} 不一致。",
                        table.get("locator"), tid)
        rows = table.get("rows") or []
        header = table.get("header") or []
        units = table.get("column_units") or table.get("units") or []
        if rows and header:
            ncol = len(header)
            numeric_cols = []
            for col in range(ncol):
                vals = [to_float(r[col]) if col < len(r) else None for r in rows]
                if sum(1 for v in vals if v is not None) >= max(2, len(rows) - 1):
                    numeric_cols.append(col)
            for col in numeric_cols:
                vals = [to_float(r[col]) if col < len(r) else None for r in rows]
                total_idx = [i for i, r in enumerate(rows) if TOTAL_RE.search(str(r[0]))]
                unit = norm_label(units[col]) if col < len(units) else ""
                tol = limits["pct_tolerance_pp"] if unit == "%" else max(0.05, 1e-6)
                if total_idx:
                    i0 = total_idx[0]
                    parts = [v for j, v in enumerate(vals) if j != i0 and v is not None]
                    if vals[i0] is not None and parts:
                        expected = sum(parts)
                        if not close(vals[i0], expected, limits["pct_tolerance_pp"] / 100.0, tol):
                            add("C12", "conflict", f"{tid}.{header[col]}",
                                f"printed total={vals[i0]:g}", f"sum of parts={expected:g}",
                                f"表 {tid} 的“{header[col]}”合计印为 {vals[i0]:g}，但各行相加为 {expected:g}。",
                                table.get("locator"), tid)
                elif unit == "%":
                    parts = [v for v in vals if v is not None]
                    if len(parts) >= 3 and not close(sum(parts), 100.0, 0.0, limits["pct_tolerance_pp"]):
                        add("C12", "inconsistency", f"{tid}.{header[col]}",
                            f"sum={sum(parts):.2f}", "100 ± 0.5",
                            f"表 {tid} 的“{header[col]}”百分比合计为 {sum(parts):.2f}，不等于 100（容差 {limits['pct_tolerance_pp']}）。",
                            table.get("locator"), tid)

    # ------------------------------------------------------------------- C13
    for pair in spec.get("unit_pairs", []) or []:
        va = to_float(pair.get("value_a"))
        vb = to_float(pair.get("value_b"))
        ua = norm_label(pair.get("unit_a"))
        ub = norm_label(pair.get("unit_b"))
        key = f"{ua}->{ub}"
        factor = CONV.get(key)
        if factor is None:
            base = [k for k in CONV if k.split(":")[0] == key]
            if base:
                factor = CONV[base[0]]
        if factor is None:
            check_rows.append({"check_id": "C13", "status": "pending_recheck",
                               "reason_zh": f"换算表未收录 {ua}->{ub}，记 unverifiable 并弃权，不判冲突"})
            continue
        if va is not None and vb is not None:
            expected = va * factor
            if not close(vb, expected, limits["unit_pair_rel_tolerance"], 1e-9):
                add("C13", "conflict", f"{pair.get('pair_id') or key}",
                    f"{ua}={va:g} -> {ub}={vb:g}", f"expected {ub}={expected:g} (factor {factor:g})",
                    f"双单位不一致：{va:g} {ua} 按系数 {factor:g} 应为 {expected:.4g} {ub}，表中为 {vb:g} {ub}。",
                    pair.get("locator"), pair.get("pair_id"))

    # ------------------------------------------------------------------- C14
    for bar in spec.get("scale_bars", []) or []:
        bar_px = to_float(bar.get("bar_pixels"))
        obj_px = to_float(bar.get("object_pixels"))
        bar_val = to_float(bar.get("bar_value"))
        unit = norm_label(bar.get("bar_unit"))
        declared = to_float(bar.get("object_size"))
        if None in (bar_px, obj_px, bar_val) or bar_px == 0:
            check_rows.append({"check_id": "C14", "status": "pending_recheck",
                               "reason_zh": "比例尺缺少像素或标注长度，记未检查"})
            continue
        expected = obj_px / bar_px * bar_val
        if declared is None:
            add("C14", "inconsistency", "scale_bar.object_size", f"missing (computed {expected:g} {unit})",
                "declared size required for verification",
                f"比例尺换算可算出 {expected:.4g} {unit}，但清单没有声明目标实际尺寸。",
                bar.get("locator"), bar.get("element_id"))
        elif not close(declared, expected, limits["scale_bar_rel_tolerance"], 1e-9):
            add("C14", "conflict", "scale_bar conversion",
                f"declared={declared:g} {unit}, pixels {obj_px}/{bar_px} * {bar_val:g}",
                f"expected={expected:.4g} {unit}",
                f"比例尺换算不一致：声明 {declared:g} {unit}，按 {obj_px}/{bar_px}×{bar_val:g} 应为 {expected:.4g} {unit}。",
                bar.get("locator"), bar.get("element_id"))

    # --------------------------------------------------------------- C15/C16
    sig_supported_panels = set()
    sig_element_ids = set()
    for sig in spec.get("significance", []) or []:
        sig_supported_panels.add(sig.get("panel_id"))
        if sig.get("element_id"):
            sig_element_ids.add(sig.get("element_id"))
    for claim in spec.get("claims", []) or []:
        cid = claim.get("claim_id")
        text = norm_label(claim.get("text"))
        kind = str(claim.get("kind") or "").lower()
        missing_keys = [k for k in policy["output_contract"]["claim_required_keys"]
                        if not str(claim.get(k) or "").strip()]
        status = anchor_status.get(cid)
        if missing_keys:
            add("C16", "unsupported_claim", f"claim {cid} keys", f"missing {missing_keys}",
                "kind/evidence/source_id/location required",
                f"结论 {cid} 缺少契约要求的键：{missing_keys}。", claim.get("location"), cid)
        if status in ("not_found", "misplaced", "visual_unanchored"):
            add("C16", "unsupported_claim", f"claim {cid} anchor", f"anchor status={status}",
                "anchor must verify against the real material",
                f"结论 {cid} 的定位未通过独立复检（{status}），封顶为待复核。",
                claim.get("location"), cid)
        is_sig_claim = bool(claim.get("significance_claim")) or bool(SIG_WORD_RE.search(text))
        supports = set(claim.get("supports") or [])
        panel_id = claim.get("panel_id")
        if is_sig_claim and kind == "readable":
            supported = bool(supports & sig_element_ids or
                             (panel_id and panel_id in sig_supported_panels) or
                             re.search(r"(?i)(p\s*[<>=]\s*0?\.\d+|\*\*)", caption_text or ""))
            if not supported:
                add("C15", "unsupported_claim", f"claim {cid} significance",
                    f"kind=readable, no significance marker/p found", "marker or p-value required",
                    f"结论 {cid} 断言显著差异，但清单里没有对应的显著性标记、检验统计量或 p 值——必须降级为 inferred/unverifiable。",
                    claim.get("location"), cid)

    # ------------------------------------------------------------------- C17
    for axis in spec.get("axes", []) or []:
        cats = [norm_label(c) for c in (axis.get("categories") or [])]
        if len(cats) < 2 or not caption_text:
            continue
        positions = []
        for cat in cats:
            idx = caption_text.find(cat)
            positions.append((idx, cat))
        if all(idx >= 0 for idx, _ in positions):
            order = [cat for _, cat in sorted(positions)]
            if order != cats:
                add("C17", "inconsistency", f"axis.categories {axis.get('element_id')}",
                    f"declared={cats}", f"caption order={order}",
                    f"分类顺序与图注/表内呈现顺序不一致：声明 {cats}，材料中为 {order}。",
                    axis.get("locator"), axis.get("element_id"))

    # --------------------------------------------------------------- C18/C19
    parsed_images = set()
    parsed_tables = set()
    for obj in spec.get("objects", []) or []:
        if obj.get("file"):
            parsed_images.add(pathlib.PurePosixPath(str(obj["file"])).name.lower())
        if obj.get("table_id"):
            parsed_tables.add(str(obj["table_id"]))
    for table in spec.get("tables", []) or []:
        if table.get("table_id"):
            parsed_tables.add(str(table["table_id"]))
    for rec in probe.get("image_fidelity", []):
        name = pathlib.PurePosixPath(rec.get("declared_file") or "").name.lower()
        if not name:
            continue
        if not (rec.get("found") and name in parsed_images):
            add("C18", "missing_element", "required image", f"{rec.get('declared_file')} not parsed",
                "every supplied image in scope must be parsed",
                f"scope 要求的实际图片 {rec.get('declared_file')} 没有被解析成任何元素。",
                locator=None, item_id=rec.get("declared_file"))
        if rec.get("found") and not rec.get("match"):
            add("C19", "conflict", "image sha256", f"{rec.get('actual_sha256','')[:16]}…",
                f"declared {str(rec.get('declared_sha256') or '')[:16]}…",
                f"图片 {rec.get('declared_file')} 的实际 sha256 与 scope 声明不一致。",
                locator=None, item_id=rec.get("declared_file"))
        if not rec.get("found"):
            add("C19", "conflict", "image file", "missing from material",
                "file must be present to be read",
                f"scope 声明的图片 {rec.get('declared_file')} 在材料中不存在。",
                locator=None, item_id=rec.get("declared_file"))
    for rec in probe.get("table_fidelity", []):
        tid = str(rec.get("table_id"))
        if not rec.get("present") or tid not in parsed_tables:
            add("C18", "missing_element", "required table", f"{tid} not parsed",
                "every literal table id in scope must be parsed",
                f"scope 要求的字面表格 {tid} 没有被解析出任何表格元素。",
                locator=None, item_id=tid)

    # ------------------------------------------------------------------- C20
    for point in spec.get("points", []) or []:
        if point.get("decimals") is None and point.get("approximate") is None:
            add("C20", "advisory", "point.decimals",
                f"point={point.get('element_id')} has no stated precision",
                "state decimals or an approximate flag",
                f"读数 {point.get('element_id')} 没有说明小数位或“近似”标记。",
                point.get("locator"), point.get("element_id"))

    # ------------------------------------------------------- check bookkeeping
    by_check = {}
    for row in check_rows:
        by_check.setdefault(row["check_id"], []).append(row)
    produced = {}
    for f in findings:
        produced.setdefault(f["check_id"], []).append(f)
    rows = []
    for check in policy["consistency_checks"]:
        cid = check["id"]
        explicit = by_check.get(cid)
        if produced.get(cid):
            status = "finding"
        elif explicit:
            status = explicit[0]["status"]
        else:
            status = "pass"
        rows.append({"check_id": cid, "name_zh": check["name_zh"], "status": status,
                     "finding_type": check["finding_type"], "criticality": check["criticality"],
                     "reason_zh": (explicit[0]["reason_zh"] if explicit else
                                   ("已执行且未发现问题" if status == "pass" else ""))})
    for f in findings:
        crit = f["criticality"]
        f["severity"] = SEV[f["finding_type"]][crit]
        f["severity_confirmed"] = True
        f["severity_weight"] = policy["severity_weights"][f["severity"]]

    judged = [r for r in rows if r["status"] in ("pass", "finding")]
    pending = [r for r in rows if r["status"] == "pending_recheck"]
    not_checked = [r for r in rows if r["status"] == "not_checked"]
    coverage = len(judged) / max(len(judged) + len(pending) + len(not_checked), 1)
    out = {
        "schema": "figure-interpretation-findings/v1",
        "policy_schema": policy["schema_version"],
        "policy_sha256": hashlib.sha256((skill_root / POLICY_REL).read_bytes()).hexdigest(),
        "checks": rows,
        "findings": findings,
        "finding_count": len(findings),
        "severity_counts": {level: sum(1 for f in findings if f["severity"] == level)
                            for level in policy["severity_levels"]},
        "finding_index": sum(f["severity_weight"] for f in findings),
        "coverage": round(coverage, 4),
        "judged": len(judged), "pending": len(pending), "not_checked": len(not_checked),
        "not_applicable": [],
        "elapsed_ms": round((time.time() - t0) * 1000, 2),
        "advisory": True,
        "exit_policy": "always 0; abstention is a graded output, not a refusal",
    }
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.out).write_text(text + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps({"ok": True, "findings": len(findings),
                          "severity": out["severity_counts"], "coverage": out["coverage"],
                          "out": args.out, "elapsed_ms": out["elapsed_ms"]}, ensure_ascii=False))
    else:
        print(f"consistency_audit: {len(findings)} findings {out['severity_counts']} "
              f"coverage={out['coverage']:.3f} ({out['elapsed_ms']} ms)")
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
