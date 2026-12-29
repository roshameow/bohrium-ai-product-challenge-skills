#!/usr/bin/env python3
"""Deterministic number / unit / count audit.

  python3 scripts/numeric_units.py --ledger /app/work/ledger.json --draft /app/work/draft.md
  python3 scripts/numeric_units.py --text <material or draft file>       # probes one file

Checks (all limits read from resources/binding-policy.json thresholds):

* N01  `k/n (pct%)` triple consistency          -> count_mismatch
* N02  group n sum == reported total N          -> count_mismatch
* N03  printed dual-unit pair honours the published factor -> unit_inconsistency
* N04  every draft number is licensed by the ledger (exemptions published) -> unlicensed_number
* N05  95% CI contains the point estimate       -> fact_deviation
* N06  printed p values are licensed by the ledger ; unparsable -> unverifiable
* N07  figure/table numbering defined and referenced consistently -> format_loss

Advisory only: always exits 0. Only numbers that can be parsed are judged; a parse
failure is `unverifiable` (honest abstention), never a conflict.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _policy as P  # noqa: E402

TRIPLE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*[（(]?\s*(\d+(?:\.\d+)?)\s*%\s*[)）]?")
TOTAL_RE = re.compile(r"(?:共|总计|total)\s*(?:N\s*=\s*|n\s*=\s*)?(\d+(?:\.\d+)?)")
GROUP_RE = re.compile(r"([A-Za-z\u4e00-\u9fff]{1,12})\s*[=为:：]?\s*(\d+(?:\.\d+)?)\s*(?:例|个|人|小区|只|份|组|plots|participants|cases)")
CI_RE = re.compile(
    r"(?:Δ\s*=\s*)?([-+\u2212]?\d+(?:\.\d+)?)\s*([A-Za-zµ%/·^]{0,10})?\s*[（(]\s*95\s*%?\s*"
    r"(?:CI|置信区间)[^\d\-+\u2212]{0,6}([-+\u2212]?\d+(?:\.\d+)?)\s*[–\-—~至]\s*([-+\u2212]?\d+(?:\.\d+)?)[^\n]{0,30}?[)）]"
)
UNIT_PAIR_RE = re.compile(
    r"([-+\u2212]?\d+(?:\.\d+)?)\s*([A-Za-zµμ%/·^]{1,10})\s*[（(](?:≈|约|等于|即)?\s*"
    r"([-+\u2212]?\d+(?:\.\d+)?)\s*([A-Za-zµμ%/·^]{1,10})\s*[)）]"
)
CAPTION_RE = re.compile(r"(?:^|\n)\s*(?:表|图|Table|Figure|Fig\.)\s*(\d+)")
REF_RE = re.compile(r"(?:见表|见图|表|图|Table|Figure|Fig\.)\s*(\d+)")


def unit_family(unit: str, policy: dict) -> tuple[str | None, float | None]:
    for family, factors in policy.get("unit_factors", {}).items():
        if unit in factors:
            return family, factors[unit]
    return None, None


def check_triples(text: str, policy: dict) -> list[dict]:
    findings = []
    tol = policy.get("thresholds", {}).get("pct_tolerance_pp", 0.5)
    for m in TRIPLE_RE.finditer(text or ""):
        k, n, pct = float(m.group(1)), float(m.group(2)), float(m.group(3))
        if n == 0:
            findings.append({"check": "N01", "finding_type": "pending_recheck",
                             "quote": m.group(0),
                             "basis": {"field": "count.pct", "value": m.group(0), "limit": "n == 0"},
                             "reason_zh": "分母为 0，无法复算百分比"})
            continue
        recomputed = 100.0 * k / n
        if abs(recomputed - pct) > tol:
            findings.append({"check": "N01", "finding_type": "count_mismatch", "quote": m.group(0),
                             "observed": pct, "recomputed": round(recomputed, 4),
                             "basis": {"field": "count.pct", "value": pct, "limit": f"pct_tolerance_pp={tol}"},
                             "reason_zh": f"{k}/{n} 对应 {recomputed:.2f}%，与印出的 {pct}% 超过容差 {tol}"})
    return findings


def check_group_sums(text: str, policy: dict) -> list[dict]:
    findings = []
    tol = policy.get("thresholds", {}).get("n_sum_abs_tolerance", 0)
    for para in P.paragraphs(text or ""):
        tm = TOTAL_RE.search(para)
        if not tm:
            continue
        total = float(tm.group(1))
        groups = [(m.group(1), float(m.group(2))) for m in GROUP_RE.finditer(para)]
        groups = [(g, v) for g, v in groups if v != total]
        if len(groups) < 2:
            continue
        s = sum(v for _, v in groups)
        if abs(s - total) > tol:
            findings.append({"check": "N02", "finding_type": "count_mismatch",
                             "quote": P.norm_ws(para[:160]),
                             "observed": s, "recomputed": total,
                             "basis": {"field": "count.n_sum", "value": s, "limit": f"n_sum_abs_tolerance={tol} (total={total})"},
                             "reason_zh": f"分组 n 之和 {s} 与报告总 N {total} 不符（零容差）"})
    return findings


def check_ci_contains(text: str, policy: dict) -> list[dict]:
    findings = []
    for m in CI_RE.finditer(text or ""):
        point = float(m.group(1).replace("\u2212", "-"))
        lo = float(m.group(3).replace("\u2212", "-"))
        hi = float(m.group(4).replace("\u2212", "-"))
        if not (lo <= point <= hi):
            findings.append({"check": "N05", "finding_type": "fact_deviation", "quote": m.group(0),
                             "observed": {"point": point, "lo": lo, "hi": hi},
                             "basis": {"field": "estimate.ci", "value": point,
                                       "limit": f"[{lo}, {hi}]（下限 ≤ 点估计 ≤ 上限）"},
                             "reason_zh": "点估计落在其 95% CI 之外，区间与点估计矛盾"})
    return findings


def check_unit_pairs(text: str, policy: dict) -> list[dict]:
    findings = []
    tol = policy.get("thresholds", {}).get("unit_pair_rel_tolerance", 0.10)
    for m in UNIT_PAIR_RE.finditer(text or ""):
        v1, u1 = float(m.group(1).replace("\u2212", "-")), m.group(2)
        v2, u2 = float(m.group(3).replace("\u2212", "-")), m.group(4)
        # Intersect the two unit families. A symbol can occur in multiple
        # tables; the first family containing the first unit alone is not enough.
        u1,u2=u1.replace('μ','µ'),u2.replace('μ','µ')
        paths=[(family,table[u1],table[u2]) for family,table in policy['unit_factors'].items()
               if u1 in table and u2 in table and u1!='note_zh' and u2!='note_zh']
        if len(paths)!=1:
            continue
        f1,k1,k2=paths[0]
        recomputed=v1*k2/k1
        if v2==0 and recomputed==0:
            continue
        rel=abs(recomputed-v2)/abs(v2 if v2 else recomputed)
        if rel > tol:
            findings.append({"check": "N03", "finding_type": "unit_inconsistency", "quote": m.group(0),
                             "observed": v2, "recomputed": round(recomputed, 6), "family": f1,
                             "basis": {"field": "unit_pair", "value": f"{v1} {u1} -> {u2}",
                                       "limit": f"unit_pair_rel_tolerance={tol}"},
                             "reason_zh": (f"{u1}->{u2} 换算得 {recomputed:.4g}，印出为零，核实舍入精度和单位。" if not v2 else f"{u1}->{u2} 换算得 {recomputed:.4g}，与印出的 {v2} 相对偏差 {rel:.4f}")})
    return findings


def _match_spans(text: str, patterns: list[str]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for pat in patterns:
        if not pat:
            continue
        try:
            for m in re.finditer(pat, text or "", re.IGNORECASE):
                spans.append((m.start(), m.end()))
        except re.error:
            continue
    return spans


def exemption_checked(tokens: list[dict], text: str, policy: dict) -> list[dict]:
    """Return the draft numbers that are NOT covered by a published exemption.

    Exemptions are span-exact (a number inside a citation marker or a DOI string),
    value-exact (a year 1900-2099) or cue-adjacent (a figure/table/equation number).
    """
    ex = policy.get("number_exemptions", {})
    pats = policy.get("patterns", {})
    lo, hi = ex.get("year_range", [1900, 2099])
    spans = _match_spans(text, [pats.get(k, "") for k in ex.get("citation_pattern_keys", [])]
                         + [pats.get(ex.get("doi_pattern_key", "doi"), "")])
    keep = []
    for tok in tokens:
        value = tok["value"]
        start = tok.get("start", 0)
        if int(value) == value and lo <= value <= hi and not tok["unit"]:
            continue                                   # year
        if any(a <= start < b for a, b in spans):
            continue                                   # inside a citation marker or DOI
        before = text[max(0, start - 6):start]
        if any(cue in before for cue in ex.get("figure_number_cues", [])):
            continue                                   # figure/table/equation number
        keep.append(tok)
    return keep


def licensed(tok: dict, ledger: dict, policy: dict) -> bool:
    raw, value, unit = tok["raw"], tok["value"], tok["unit"]
    for entry in ledger.get("numbers", []):
        if entry.get("raw") == raw and (entry.get("unit") or "") == (unit or ""):
            return True
        try:
            if entry.get("unit") == unit and abs(float(entry.get("value")) - value) <= 1e-9:
                return True
        except (TypeError, ValueError):
            continue
        if not unit and entry.get("raw") == raw:
            return True
    return False


def check_figure_numbering(text: str, policy: dict) -> list[dict]:
    findings = []
    defined = [int(m.group(1)) for m in CAPTION_RE.finditer(text or "")]
    refs = [int(m.group(1)) for m in REF_RE.finditer(text or "")]
    for n in sorted(set(refs) - set(defined)):
        findings.append({"check": "N07", "finding_type": "format_loss",
                         "quote": f"引用 表/图 {n}",
                         "basis": {"field": "figure.ref", "value": n,
                                   "limit": f"已定义编号 {sorted(set(defined))}"},
                         "reason_zh": f"正文引用了 表/图 {n}，但稿件内没有对应编号的图表或图注"})
    for n in sorted({x for x in defined if defined.count(x) > 1}):
        findings.append({"check": "N07", "finding_type": "format_loss",
                         "quote": f"图注 编号 {n} 重复",
                         "basis": {"field": "figure.def", "value": n, "limit": "编号必须唯一"},
                         "reason_zh": f"图表编号 {n} 出现多次，编号不唯一"})
    return findings


def audit(draft_text: str, ledger: dict, policy: dict) -> list[dict]:
    findings: list[dict] = []
    tokens = P.extract_numbers(draft_text or "")
    for tok in exemption_checked(tokens, draft_text or "", policy):
        if not licensed(tok, ledger, policy):
            findings.append({"check": "N04", "finding_type": "unlicensed_number",
                             "quote": (tok["raw"] + (" " + tok["unit"] if tok["unit"] else "")),
                             "observed": tok["raw"], "context": tok["context"],
                             "basis": {"field": "draft.number", "value": tok["raw"],
                                       "limit": (f"账本许可数值集合（容差 "
                                                 f"{policy.get('thresholds', {}).get('unlicensed_number_tolerance', 0)}）")},
                             "reason_zh": "该数值在材料账本中找不到来源（已应用公开豁免：年份、DOI、引用标记、图表编号）"})
    findings += check_triples(draft_text or "", policy)
    findings += check_group_sums(draft_text or "", policy)
    findings += check_ci_contains(draft_text or "", policy)
    findings += check_unit_pairs(draft_text or "", policy)
    findings += check_figure_numbering(draft_text or "", policy)

    ledger_p = set()
    for entry in ledger.get("numbers", []):
        for m in re.finditer(policy.get("patterns", {}).get("p_value", r"\b[pP]\s*[=<>]\s*0?\.\d+"), entry.get("context", "")):
            ledger_p.add(m.group(0))
    for m in re.finditer(policy.get("patterns", {}).get("p_value", r"\b[pP]\s*[=<>]\s*0?\.\d+"), draft_text or ""):
        if m.group(0) not in ledger_p:
            findings.append({"check": "N06", "finding_type": "pending_recheck",
                             "quote": m.group(0),
                             "basis": {"field": "draft.p", "value": m.group(0),
                                       "limit": f"p_tolerance={policy.get('thresholds', {}).get('p_tolerance')}"},
                             "reason_zh": "材料没有印出同一个 p 值，无法复算检验；按弃权处理，不判错"})
    return findings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic numeric/unit audit (advisory).")
    ap.add_argument("--ledger")
    ap.add_argument("--draft")
    ap.add_argument("--text")
    ap.add_argument("--skill-root", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root) if args.skill_root else P.skill_root()
    policy = P.load_policy(root)
    payload = {"schema": "numeric-units-report/v1", "checks": ["N01", "N02", "N03", "N04", "N05", "N06", "N07"]}
    if args.text and not args.draft:
        text = P.read_text(pathlib.Path(args.text))
        payload["findings"] = (check_triples(text, policy) + check_group_sums(text, policy)
                               + check_ci_contains(text, policy) + check_unit_pairs(text, policy)
                               + check_figure_numbering(text, policy))
    else:
        ledger = P.load_json(pathlib.Path(args.ledger)) if args.ledger else {}
        draft = P.read_text(pathlib.Path(args.draft)) if args.draft else ""
        if not ledger:
            payload["notes"] = ["ledger 不可读：只做不依赖账本的检查（N01/N02/N03/N05/N07）"]
            payload["findings"] = (check_triples(draft, policy) + check_group_sums(draft, policy)
                                   + check_ci_contains(draft, policy) + check_unit_pairs(draft, policy)
                                   + check_figure_numbering(draft, policy))
        else:
            payload["findings"] = audit(draft, ledger, policy)
    counts: dict[str, int] = {}
    for f in payload["findings"]:
        counts[f["finding_type"]] = counts.get(f["finding_type"], 0) + 1
    payload["counts"] = counts
    payload["verdict"] = "review" if any(f["finding_type"] not in {"pending_recheck"} for f in payload["findings"]) else "clean"
    payload["advisory_note_zh"] = "本报告是建议层，退出码恒 0；unverifiable/pending_recheck 是诚实弃权，不是错误。"
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"numeric_units: {len(payload['findings'])} findings {counts}")
    return 0


if __name__ == "__main__":
    main()
