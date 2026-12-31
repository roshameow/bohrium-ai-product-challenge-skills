#!/usr/bin/env python3
"""Deterministic argument-integrity audit (L01-L14) for the logic review ledger.

Every check here uses only literal, parseable material from the supplied text:
numbers, quantifiers, discourse connectives, citation markers, term-sense cues,
table/figure numbers. Nothing is guessed:

  consistent   the recomputation agrees with what the material reports
  conflict     the recomputation contradicts what the material reports (a finding)
  note         the material does not contain the literals needed to decide
  unverifiable the literals exist but cannot be parsed

`conflict` is the only status that becomes a finding, and every conflict carries
observed / recomputed / limit_key / limit / locator / context so a second
reviewer can recompute it. A limit that fails to parse is `unverifiable` — never
a conflict (policy rule A07).

Advisory layer: `main()` always returns 0 and never refuses an input.

Usage:
  python3 scripts/argument_audit.py --text /app/work/material.md --json
  python3 scripts/argument_audit.py --text m.md --spec /app/work/claims.json --json
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
POLICY_PATH = HERE.parent / "resources" / "argument-review-policy.json"

# ------------------------------------------------------------------ helpers

def load_policy(path: pathlib.Path | str = POLICY_PATH) -> dict:
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:                                 # noqa: BLE001
        return {}


def _policy() -> dict:
    return load_policy()


def result(check_id: str, kind: str, status: str, *, observed, recomputed, limit_key: str,
           limit, locator: str = "", context: str = "", note: str = "") -> dict:
    return {"check_id": check_id, "kind": kind, "status": status, "observed": observed,
            "recomputed": recomputed, "limit_key": limit_key, "limit": limit,
            "locator": locator, "context": context, "note": note}


def _unverifiable(check_id: str, kind: str, reason: str, locator: str = "",
                  text: str = "") -> dict:
    return result(check_id, kind, "unverifiable", observed=None, recomputed=None,
                  limit_key="-", limit=None, locator=locator, context=text[:200], note=reason)


def _ctx(text: str, start: int, end: int, span: int = 0) -> str:
    """The enclosing sentence of a match — a verbatim slice narrow enough that the
    voice guard (A11) judges the *offending* sentence and not its neighbours."""
    return _sentence_at(text, start)[:300]


def _sentence_bounds(text: str, pos: int) -> tuple[int, int]:
    left = 0
    for i in range(pos, max(0, pos - 600), -1):
        if text[i - 1] in "。；！？;!?\n" or (text[i-1]=="." and text[i].isspace()):
            left = i
            break
    right = len(text)
    for i in range(pos, min(len(text), pos + 600)):
        if text[i] in "。；！？;!?" or (text[i]=="." and (i+1==len(text) or text[i+1].isspace())):
            right = i + 1
            break
        if text[i] == "\n":
            right = i
            break
    return left, right


def _sentence_at(text: str, pos: int) -> str:
    left, right = _sentence_bounds(text, pos)
    return text[left:right].strip()


def _toks(text: str) -> set[str]:
    """Content tokens: ASCII words >= 3 chars + CJK bigrams. Used only for the
    novelty/overlap checks, both of which are published thresholds."""
    out = set()
    for m in re.finditer(r"[A-Za-z][A-Za-z\-]{2,}", text or ""):
        out.add(m.group(0).lower())
    for m in re.finditer(r"[\u4e00-\u9fff]{2,}", text or ""):
        seg = m.group(0)
        for i in range(len(seg) - 1):
            out.add(seg[i:i + 2])
    return out


def sentence_voice(sentence: str, pol: dict) -> str:
    """Policy rule A11: only the author's own claim may be graded as the author's
    defect. The same cue table as `chain_extract` is used so both layers agree."""
    for v in (pol.get("voice_guard", {}) or {}).get("voices", []):
        for cue in v.get("cues", []):
            try:
                if re.search(cue, sentence or ""):
                    return v["voice_id"]
            except re.error:
                continue
    return "author_claim"


def guarded(status: str, sentence: str, pol: dict, check_id: str) -> tuple[str, str]:
    """Downgrade a deterministic finding to `note` when the offending sentence is
    not the author's own claim (cited view / assumed scenario / quoted material)."""
    voice = sentence_voice(sentence, pol)
    if status == "conflict" and voice != "author_claim":
        return "note", (f"（声音守卫 A11）该句为 {voice}，不构成作者缺陷；"
                        f"{check_id} 记 note 交人工复核，不计为冲突。")
    return status, ""

NEG_PREFIX = re.compile(
    r"(?:未|未见|未发现|未观察到|没有|并无|并未|并非|无明显|无显著|不显著|不能|不会|"
    r"\bnot\b|\bno\b|\bnever\b|\bwithout\b|\bdid not\b|\bfailed to\b|\babsence of\b)[^，。；,.;]{0,8}$", re.I)
CONDITIONAL = re.compile(
    r"(如果|假如|倘若|若是|若[^，。；\n]{0,12}(?:则|就|将|会|可能)|假设|假定|设想|思想实验|"
    r"在极端情形下|最坏情况|\bif\b.{0,24}\b(?:then|would|will|might|could)\b)", re.I)
HEDGE_BEFORE = re.compile(r"(可能|或许|也许|大约|would|might|could|may)\s*$", re.I)


def _negated(sentence: str, pos: int) -> bool:
    return bool(NEG_PREFIX.search(sentence[max(0, pos - 20):pos]))


def _first_unnegated(pattern: str, sentence: str):
    for m in re.finditer(pattern, sentence, re.I):
        if not _negated(sentence, m.start()):
            return m
    return None


def _conditional_or_hedged(sentence: str, pos: int) -> bool:
    return bool(CONDITIONAL.search(sentence) or
                HEDGE_BEFORE.search(sentence[max(0, pos - 10):pos]))


def _last_decimal(value: float) -> float:
    s = ("%g" % value)
    if "." in s:
        return 10 ** (-len(s.split(".")[1]))
    return 1.0


# ------------------------------------------------------- L01 percent / count
PCT_CNT = re.compile(r"(\d{1,6})\s*/\s*(\d{1,6})\s*[（(]\s*(\d{1,3}(?:\.\d+)?)\s*%")
PCT_CNT_REV = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%\s*[（(]\s*(\d{1,6})\s*/\s*(\d{1,6})")


def check_percent_of_count(text: str, locator: str = "", pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    tol = float(pol.get("thresholds", {}).get("pct_tolerance_pp", 0.55))
    out: list[dict] = []
    for m in PCT_CNT.finditer(text):
        k, n, pct = int(m.group(1)), int(m.group(2)), float(m.group(3))
        if n == 0 or k > n:
            continue
        calc = round(k / n * 100.0, 4)
        allowed = tol * (1 if _last_decimal(pct) >= 1 else 0.5)
        status = "conflict" if abs(calc - pct) > allowed else "consistent"
        out.append(result("L01", "percent_of_count", status,
                          observed={"k": k, "n": n, "percent": pct}, recomputed=calc,
                          limit_key="pct_tolerance_pp", limit=round(allowed, 4),
                          locator=locator, context=_ctx(text, m.start(), m.end())))
    for m in PCT_CNT_REV.finditer(text):
        pct, k, n = float(m.group(1)), int(m.group(2)), int(m.group(3))
        if n == 0 or k > n:
            continue
        calc = round(k / n * 100.0, 4)
        allowed = tol * (1 if _last_decimal(pct) >= 1 else 0.5)
        status = "conflict" if abs(calc - pct) > allowed else "consistent"
        out.append(result("L01", "percent_of_count", status,
                          observed={"k": k, "n": n, "percent": pct}, recomputed=calc,
                          limit_key="pct_tolerance_pp", limit=round(allowed, 4),
                          locator=locator, context=_ctx(text, m.start(), m.end())))
    return out


# ------------------------------------------------------- L02 direction / sign
POS_WORDS = r"(增加|升高|上升|提高|增长|改善|延长|正相关|higher|increased|longer)"
NEG_WORDS = r"(下降|降低|减少|缩短|恶化|负相关|lower|decreased|shorter)"
SIGNED_EST = re.compile(r"(?:差值|均数差|MD|β|beta|r|OR|RR|HR|风险比|比值比|回归系数|系数)\s*[=＝]\s*(-?\d+(?:\.\d+)?)")


def check_direction_conflict(text: str, locator: str = "", pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    limit = float(pol.get("thresholds", {}).get("quantifier_hit_min", 1))
    out: list[dict] = []
    for m in SIGNED_EST.finditer(text):
        val = float(m.group(1))
        sent = _sentence_at(text, m.start())
        if val == 0:
            continue
        pos_m = _first_unnegated(POS_WORDS, sent)
        neg_m = _first_unnegated(NEG_WORDS, sent)
        says_pos, says_neg = pos_m is not None, neg_m is not None
        if says_pos == says_neg:
            continue                      # neither, or both -> not decidable here
        conflict = (val < 0 and says_pos) or (val > 0 and says_neg)
        out.append(result("L02", "direction_conflict",
                          "conflict" if conflict else "consistent",
                          observed={"estimate": val, "direction_word":
                                    (pos_m if says_pos else neg_m).group(0)},
                          recomputed={"sign": "negative" if val < 0 else "positive"},
                          limit_key="direction_conflict_flag", limit=limit, locator=locator,
                          context=_ctx(text, m.start(), m.end())))
    if not out:
        return [result("L02", "direction_conflict", "note", observed=None, recomputed=None,
                       limit_key="direction_conflict_flag", limit=limit, locator=locator,
                       note="未找到可解析的带符号估计量（差值/β/r/OR/RR/HR）；L02 无法判定，弃权。")]
    return out


# ------------------------------------------------------- L03 cross-section n
TOTAL_PATTERNS = [
    re.compile(r"(?:共|总计|合计|纳入|招募|样本量(?:为)?)\s*(\d{1,6})\s*(?:例|名|人|份|个)?") ,
    re.compile(r"(?:a total of|we (?:enrolled|recruited|included))\s+(\d{1,6})", re.I),
]


FLOW_CUES = re.compile(r"(剔除|排除|脱落|失访|随访|完成|有效|最终|可用于|纳入分析|分析集)")
SITE_CUES = re.compile(r"(采样点|监测点|站点|样点|断面|样地|布设)")


def _count_quantity(text: str, m: re.Match) -> dict:
    sent = _sentence_at(text, m.start())
    raw = m.group(0)
    um = re.search(r"(例|名|人|份|个|块|组|孔|件|台|套)\s*$", raw)
    unit = um.group(1) if um else ""
    if SITE_CUES.search(sent):
        role = "site"
    elif FLOW_CUES.search(sent):
        role = "flow"
    else:
        role = "total"
    return {"unit": unit, "role": role}


def _totals_with_sections(text: str, sections: list[dict] | None) -> list[dict]:
    hits: list[dict] = []
    for pat in TOTAL_PATTERNS:
        for m in pat.finditer(text):
            q = _count_quantity(text, m)
            hits.append({"value": int(m.group(1)), "start": m.start(),
                         "section": _section_of(m.start(), sections),
                         "unit": q["unit"], "role": q["role"]})
    hits.sort(key=lambda h: h["start"])
    return hits


def _section_of(pos: int, sections: list[dict] | None) -> str:
    if not sections:
        return ""
    cur = ""
    for s in sections:
        if s["start"] <= pos:
            cur = s.get("heading") or s.get("locator") or ""
        else:
            break
    return cur


def check_cross_section(text: str, locator: str = "", sections: list[dict] | None = None,
                        pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    limit = float(pol.get("thresholds", {}).get("n_flow_abs_tolerance", 0.0))
    hits = _totals_with_sections(text, sections)
    if len(hits) < 2:
        return [result("L03", "cross_section_number", "note", observed=None, recomputed=None,
                       limit_key="n_flow_abs_tolerance", limit=limit, locator=locator,
                       note="材料中少于两个可解析的样本量表述；L03 无法判定，弃权。")]
    # only compare like-for-like counts (same unit and same numerator/denominator role)
    by_key: dict[tuple, dict[str, dict]] = {}
    for h in hits:
        if re.search(r"(参考文献|References|Bibliography)", h["section"] or "", re.I):
            continue
        by_key.setdefault((h["unit"], h["role"]), {}).setdefault(h["section"], h)
    comparable = {k: v for k, v in by_key.items() if len(v) >= 2}
    if not comparable:
        units = sorted({f"{h['unit'] or '?'}/{h['role']}" for h in hits})
        return [result("L03", "cross_section_number", "note", observed={"quantities": units},
                       recomputed=None, limit_key="n_flow_abs_tolerance", limit=limit,
                       locator=locator,
                       note="跨章节计数分属不同单位或口径（如采样点/完成检测/剔除后），不可直接比较；L03 弃权。")]
    key = sorted(comparable, key=lambda k: (-len(comparable[k]), str(k)))[0]
    by_section = comparable[key]
    values = {k: v["value"] for k, v in by_section.items()}
    ctx_hit = next(iter(by_section.values()))
    ctx_text = _sentence_at(text, ctx_hit["start"])
    distinct = sorted(set(values.values()))
    if len(distinct) == 1:
        return [result("L03", "cross_section_number", "consistent", observed=values,
                       recomputed=distinct[0], limit_key="n_flow_abs_tolerance", limit=limit,
                       locator=locator, context="")]
    biggest = max(values.values())
    smallest = min(values.values())
    diffs = [biggest - smallest]
    return [result("L03", "cross_section_number", "conflict", observed=values,
                   recomputed={"max_minus_min": diffs[0], "expected": 0},
                   limit_key="n_flow_abs_tolerance", limit=limit, locator=locator,
                   context=ctx_text,
                   note=("不同章节报告的同口径计数（单位=%s，口径=%s）不一致；请人工确认后定级。"
                         % (key[0] or "?", key[1])) if diffs[0] > 0 else "")]


# ------------------------------------------------------- L04 quantifier scope
def check_quantifier(text: str, locator: str = "", sections: list[dict] | None = None,
                     pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    lex = pol.get("argument_lexicons", {})
    limit = float(pol.get("thresholds", {}).get("quantifier_hit_min", 1))
    uni = re.compile(lex.get("universal_quantifiers", {}).get("regex_zh", r"$^"))
    uni_en = re.compile(lex.get("universal_quantifiers", {}).get("regex_en", r"$^"))
    narrow = re.compile(lex.get("scope_narrow_sample", {}).get("regex_zh", r"$^"))
    limited = re.compile("|".join(lex.get("limited_evidence", {}).get("zh", [])[:6] +
                                  lex.get("limited_evidence", {}).get("en", [])[:6]), re.I)
    n_univ = [m for m in uni.finditer(text)] + [m for m in uni_en.finditer(text)]
    n_narrow = [m for m in narrow.finditer(text)]
    n_limited = [m for m in limited.finditer(text)]
    if not n_univ:
        return [result("L04", "quantifier_scope", "note", observed=None, recomputed=None,
                       limit_key="quantifier_hit_min", limit=limit, locator=locator,
                       note="未检到普适量词；L04 无法判定，弃权。")]
    # a universal claim inside a conclusion-like sentence AND a narrow-sample descriptor elsewhere
    claim_like = re.compile(r"(表明|说明|证明|因此|综上|可见|提示|结论|本文|本研究|suggest|show|indicate|conclude)")
    claim_section = re.compile(r"(摘要|Abstract|结论|Conclusion|讨论|Discussion)", re.I)
    strong = None
    for m in n_univ:
        sent = _sentence_at(text, m.start())
        in_claim_section = bool(claim_section.search(_section_of(m.start(), sections) or ""))
        if claim_like.search(sent) or in_claim_section:
            strong = (m, sent)
            break
    if strong is None:
        return [result("L04", "quantifier_scope", "note",
                       observed={"universal_hits": len(n_univ)}, recomputed=None,
                       limit_key="quantifier_hit_min", limit=limit, locator=locator,
                       context=_ctx(text, n_univ[0].start(), n_univ[0].end()),
                       note="普适量词出现在非结论句；L04 弃权（避免把日常用语当作范围越界）。")]
    m, sent = strong
    u_prefix = sent[:sent.find(m.group(0))]
    scope = re.search(r"(?:在本|在本次|在该|在纳入的|在这些|within|in|among)"
                      r"[^。；\n]{0,30}(?:中|内|里|sample|study|cohort|dataset|"
                      r"experiment|sites|samples)[，,]?[^。；\n]{0,12}$", u_prefix, re.I)
    if scope:
        return [result("L04", "quantifier_scope", "note",
                       observed={"universal_claim": sent[:200]},
                       recomputed={"sentence_scoped": True, "scope_frame": scope.group(0).strip()},
                       limit_key="quantifier_hit_min", limit=limit, locator=locator,
                       context=_ctx(text, m.start(), m.end()),
                       note="普适量词处于句内显式范围限定（本研究/采集的…中），不构成范围越界；L04 弃权。")]
    if n_narrow:
        nm = n_narrow[0]
        return [result("L04", "quantifier_scope", "conflict",
                       observed={"universal_claim": sent[:200],
                                 "narrow_sample_cue": nm.group(0)},
                       recomputed={"narrow_sample_cues": len(n_narrow),
                                   "limited_evidence_cues": len(n_limited)},
                       limit_key="quantifier_hit_min", limit=limit, locator=locator,
                       context=_ctx(text, m.start(), m.end()),
                       note="结论句使用普适量词，而材料自述为窄样本（单中心/小样本/方便抽样等）；按 F04 判范围越界。")]
    if len(n_limited) >= 2:
        return [result("L04", "quantifier_scope", "note",
                       observed={"universal_claim": sent[:200]},
                       recomputed={"limited_evidence_cues": len(n_limited)},
                       limit_key="quantifier_hit_min", limit=limit, locator=locator,
                       context=_ctx(text, m.start(), m.end()),
                       note="普适量词与有限证据并现，但缺窄样本线索；按 note 记录，交人工判断是否降级量词。")]
    return [result("L04", "quantifier_scope", "note",
                   observed={"universal_claim": sent[:200]}, recomputed=None,
                   limit_key="quantifier_hit_min", limit=limit, locator=locator,
                   note="存在普适量词但未见窄样本或有限证据线索；L04 弃权。")]


# ------------------------------------------------------- L05 causal vs design
def check_causal(text: str, locator: str = "", pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    lex = pol.get("argument_lexicons", {})
    limit = float(pol.get("thresholds", {}).get("quantifier_hit_min", 1))
    causal = re.compile(lex.get("causal_verbs", {}).get("regex_zh", r"$^"))
    causal_en = re.compile(lex.get("causal_verbs", {}).get("regex_en", r"$^"), re.I)
    obs = re.compile(lex.get("observational_design", {}).get("regex_zh", r"$^"))
    obs_en = re.compile(lex.get("observational_design", {}).get("regex_en", r"$^"), re.I)
    rnd = re.compile(lex.get("randomization_design", {}).get("regex_zh", r"$^"))
    rnd_en = re.compile(lex.get("randomization_design", {}).get("regex_en", r"$^"), re.I)
    c = list(causal.finditer(text)) + list(causal_en.finditer(text))
    o = list(obs.finditer(text)) + list(obs_en.finditer(text))
    rec = re.compile(r"(仍需|需要|应当|建议|未来|应进一步|should be|future|is needed)")
    r = [m for m in (list(rnd.finditer(text)) + list(rnd_en.finditer(text)))
         if not rec.search(_sentence_at(text, m.start()))
         and not re.search(r'(?i)(?:非|未|未采用|未经|没有|并非|无|non[- ]?|not |without )\s*$',text[max(0,m.start()-14):m.start()])
         and not re.match(r'(?i)非|未|non[- ]?',m.group(0))]
    if not c:
        return [result("L05", "causal_from_observational", "note", observed=None, recomputed=None,
                       limit_key="causal_from_observational_flag", limit=limit,
                       locator=locator, note="未检到因果动词；L05 弃权。")]
    # judge each causal verb in its own sentence: counterfactual/conditional/hedged,
    # negated or reported-view sentences are not the author's unconditional claim.
    active = []
    for m in c:
        left, _ = _sentence_bounds(text, m.start())
        sent = text[left:_sentence_bounds(text, m.start())[1]]
        rel = m.start() - left
        if (_conditional_or_hedged(sent, rel) or _negated(sent, rel)
                or sentence_voice(sent, pol) != "author_claim"):
            continue
        active.append((m, sent))
    if not active:
        return [result("L05", "causal_from_observational", "note",
                       observed={"causal_hits": len(c), "active_causal_hits": 0},
                       recomputed={"design": "observational" if o else "unclassified"},
                       limit_key="causal_from_observational_flag", limit=limit, locator=locator,
                       context=_ctx(text, c[0].start(), c[0].end()),
                       note="因果动词仅出现在条件/反事实、否定或转述语境；不判作者因果越界，L05 弃权。")]
    am, _ = active[0]
    if not o:
        if r:
            return [result("L05", "causal_from_observational", "consistent",
                           observed={"causal_hits": len(active), "randomization_hits": len(r)},
                           recomputed={"design": "randomized"},
                           limit_key="causal_from_observational_flag", limit=limit,
                           locator=locator)]
        return [result("L05", "causal_from_observational", "note",
                       observed={"causal_hits": len(active)}, recomputed={"design": "unclassified"},
                       limit_key="causal_from_observational_flag", limit=limit, locator=locator,
                       context=_ctx(text, am.start(), am.end()),
                       note="因果动词存在但未识别到观察性设计线索；L05 弃权。")]
    if r:
        return [result("L05", "causal_from_observational", "note",
                       observed={"causal_hits": len(active), "design_hits": len(o),
                                 "randomization_hits": len(r)},
                       recomputed={"design": "mixed", "randomization_present": True},
                       limit_key="causal_from_observational_flag", limit=limit, locator=locator,
                       context=_ctx(text, am.start(), am.end()),
                       note="同时存在随机化与观察性设计线索；按现有设计线索无法判定因果越界，"
                            "交人工确认设计层级（L05 弃权，不判 error）。")]
    # observational cues present and no randomization -> causal verbs are over-reach
    return [result("L05", "causal_from_observational", "conflict",
                   observed={"causal_verb": am.group(0),
                             "design_cue": o[0].group(0),
                             "randomization_cues": len(r)},
                   recomputed={"design": "observational", "randomization_absent": len(r) == 0},
                   limit_key="causal_from_observational_flag", limit=limit, locator=locator,
                   context=_ctx(text, am.start(), am.end()),
                   note="因果动词出现在观察性设计语境且无随机化线索；按 F05 判相关当因果。")]


# ------------------------------------------------------- L06 citation resolve
def check_citations(text: str, locator: str = "", pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    gram = pol.get("argument_audit", {}).get("citation_grammar", {})
    limit = 1.0
    brackets = [int(x) for m in re.finditer(gram.get("bracket_regex", r"$^"), text)
                for x in re.findall(r"\d+", m.group(1))]
    author_year = [(m.group(1), m.group(2))
                   for m in re.finditer(gram.get("author_year_regex", r"$^"), text)]
    ref_heads = re.findall(gram.get("reference_head_regex", r"$^"), text, re.M)
    ref_numbers = sorted({int(x) for x in re.findall(r"^\s*\[(\d{1,3})\]", text, re.M)})
    ref_surnames = {m.group(1).lower() for m in re.finditer(gram.get("author_year_regex", r"$^"), text)}
    has_ref_section = bool(re.search(r"(参考文献|References|Bibliography)", text, re.I))
    out: list[dict] = []
    if not brackets and not author_year:
        return [result("L06", "citation_resolvable", "note", observed={"markers": 0},
                       recomputed=None, limit_key="citation_unresolved_flag", limit=limit,
                       locator=locator, note="材料中没有可解析的引用标记；L06 弃权。")]
    if not has_ref_section and not ref_heads:
        return [result("L06", "citation_resolvable", "note",
                       observed={"markers": len(brackets) + len(author_year)},
                       recomputed=None, limit_key="citation_unresolved_flag", limit=limit,
                       locator=locator,
                       note="材料未附参考文献表（可能为节选）；无法核验引用标记是否可解析，L06 弃权。")]
    if brackets and ref_numbers:
        missing = sorted(set(brackets) - set(ref_numbers))
        out.append(result("L06", "citation_resolvable", "conflict" if missing else "consistent",
                          observed={"markers": sorted(set(brackets))[:20],
                                    "reference_numbers": ref_numbers[:20]},
                          recomputed={"unresolved": missing},
                          limit_key="citation_unresolved_flag", limit=limit, locator=locator,
                          context=("正文引用标记 [%s] 在参考文献表中无对应条目" % missing[0]) if missing else ""))
    elif brackets and has_ref_section:
        out.append(result("L06", "citation_resolvable", "note",
                          observed={"markers": sorted(set(brackets))[:20]},
                          recomputed={"reference_numbers": 0},
                          limit_key="citation_unresolved_flag", limit=limit, locator=locator,
                          note="有参考文献章节但条目未编号；L06 弃权（不把排版差异判为缺陷）。"))
    if author_year:
        surnames = {a.lower() for a, _ in author_year}
        unresolved = sorted(s for s in surnames if s not in ref_surnames)
        if len(author_year) and not unresolved:
            out.append(result("L06", "citation_resolvable", "consistent",
                              observed={"author_year_markers": len(author_year)},
                              recomputed={"unresolved": []},
                              limit_key="citation_unresolved_flag", limit=limit, locator=locator))
    # second layer: universal citation claim with fewer than N neighbouring markers
    uni_re = re.compile(r"(多项研究|大量研究|若干研究|普遍(认为|表明)|一致(表明|认为|证实)|numerous studies|consistent(ly)? (show|report))")
    min_marks = int(round(float(pol.get("thresholds", {}).get("universal_citation_count_min", 2))))
    for m in uni_re.finditer(text):
        left, right = _sentence_bounds(text, m.start())
        window = text[left:right] if right > left else _ctx(text, m.start(), m.end())
        n_marks = len(re.findall(gram.get("bracket_regex", r"$^"), window)) + \
            len(re.findall(gram.get("author_year_regex", r"$^"), window))
        out.append(result("L06", "universal_citation_claim",
                          "note" if n_marks < min_marks else "consistent",
                          observed={"claim": window[:160], "citation_markers": n_marks},
                          recomputed={"required": min_marks},
                          limit_key="universal_citation_count_min", limit=min_marks,
                          locator=locator, context=window[:200],
                          note=("普适引用句的相邻引用标记少于阈值；按 Z2.4 记证据不足而非错误。"
                                if n_marks < min_marks else "")))
        if n_marks < min_marks:
            out[-1]["status"] = "conflict_note"     # signal to ledger: finding but lower type
            out[-1]["status"] = "note"
    return out or [result("L06", "citation_resolvable", "note", observed=None, recomputed=None,
                          limit_key="citation_unresolved_flag", limit=limit, locator=locator,
                          note="未找到可判定的引用结构；L06 弃权。")]


# ------------------------------------------------------- L07 significance
P_RE = re.compile(r'(?<![A-Za-z0-9_])[Pp]\s*(<=|>=|[<>≤≥⩽⩾=＝＜＞])\s*((?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?)(?![0-9eE])')


def check_significance(text: str, locator: str = "", pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    th = pol.get("thresholds", {})
    alpha = float(th.get("alpha_default", 0.05))
    p_tol = float(th.get("p_tolerance", 0.0015))
    lex = pol.get("argument_lexicons", {})
    sig = re.compile(lex.get("significance_claim", {}).get("regex_zh", r"$^"))
    sig_en = re.compile(lex.get("significance_claim", {}).get("regex_en", r"$^"), re.I)
    out: list[dict] = []
    for m in P_RE.finditer(text):
        op, raw = m.group(1), m.group(2).replace('−','-')
        op = {'<=':'≤','>=':'≥','⩽':'≤','⩾':'≥'}.get(op,op)
        try:
            val = float(raw)
        except ValueError:
            out.append(_unverifiable("L07", "significance_consistency", "P 值不可解析", locator,
                                     _ctx(text, m.start(), m.end())))
            continue
        left, right = _sentence_bounds(text, m.start())
        sent = text[left:right]
        claim = sig.search(sent) or sig_en.search(sent)
        if not claim:
            continue
        ctext = claim.group(0)
        says_sig = not re.search(r"(无|不|not\s+)(统计学(意义|显著)|significant|显著)", ctext)
        if not 0<=val<=1:
            out.append(_unverifiable('L07','significance_consistency','P 值超出概率范围',locator,_ctx(text,m.start(),m.end())))
            continue
        if abs(val - alpha) <= p_tol:
            out.append(result("L07", "significance_consistency", "note",
                              observed={"p_text": m.group(0), "claim": ctext},
                              recomputed={"alpha": alpha, "boundary": True},
                              limit_key="p_tolerance", limit=p_tol, locator=locator,
                              context=_ctx(text, m.start(), m.end()),
                              note="P 值落在 α 的容差带内；不判冲突，弃权。"))
            continue
        # A one-sided bound is not a point estimate: e.g. P<0.10 or P>0.01 can sit
        # on either side of alpha, so it cannot by itself contradict the claim.
        if op in {"<", "≤", "＜"}:
            decidable, significant = val <= alpha, True
        elif op in {">", "≥", "⩾", "＞"}:
            decidable, significant = val >= alpha, False
        else:
            decidable, significant = True, val < alpha
        if not decidable:
            out.append(result("L07", "significance_consistency", "note",
                              observed={"p_text": m.group(0), "claim": ctext,
                                        "claimed_significant": says_sig},
                              recomputed={"alpha": alpha, "bound_spans_alpha": True,
                                          "bound_operator": op},
                              limit_key="p_tolerance", limit=p_tol, locator=locator,
                              context=_ctx(text, m.start(), m.end()),
                              note="单侧 P 值界限横跨 α，无法据此判定是否显著；L07 弃权，不判冲突。"))
            continue
        conflict = significant != says_sig
        out.append(result("L07", "significance_consistency",
                          "conflict" if conflict else "consistent",
                          observed={"p_text": m.group(0), "claim": ctext,
                                    "claimed_significant": says_sig},
                          recomputed={"significant_by_alpha": significant, "alpha": alpha,
                                      "bound_operator": op},
                          limit_key="p_tolerance", limit=p_tol, locator=locator,
                          context=_ctx(text, m.start(), m.end())))
    if not out:
        return [result("L07", "significance_consistency", "note", observed=None, recomputed=None,
                       limit_key="p_tolerance", limit=p_tol, locator=locator,
                       note="未找到同句共现的 P 值与显著性表述；L07 弃权。")]
    return out


# ------------------------------------------------------- L08 promise / delivery
def check_promise_delivery(text: str, locator: str = "", sections: list[dict] | None = None,
                           pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    cfg = pol.get("argument_audit", {}).get("promise_delivery", {})
    limit = float(pol.get("thresholds", {}).get("promise_delivery_gap_abs", 0.0)) \
        if "promise_delivery_gap_abs" in pol.get("thresholds", {}) else 0.0
    pr = re.compile(cfg.get("promise_regex", r"$^"))
    enum = re.compile(cfg.get("enumerate_regex", r"$^"))
    deliv = re.compile(cfg.get("delivered_regex", r"$^"))
    m = pr.search(text)
    if not m:
        return [result("L08", "promise_delivery", "note", observed=None, recomputed=None,
                       limit_key="promise_delivery_gap_abs", limit=limit, locator=locator,
                       note="未检到显式的目标/问题承诺句；L08 弃权。")]
    left, right = _sentence_bounds(text, m.start())
    para = text[left:min(len(text), right + 400)]
    promised = len(enum.findall(para))
    d = len(deliv.findall(text))
    if promised < 2:
        return [result("L08", "promise_delivery", "note",
                       observed={"promise": para[:160], "enumerated_promises": promised},
                       recomputed={"delivered_markers": d},
                       limit_key="promise_delivery_gap_abs", limit=limit, locator=locator,
                       context=para[:200],
                       note="承诺句未显式编号；L08 弃权（不把文风差异当缺陷）。")]
    gap = promised - d
    return [result("L08", "promise_delivery", "conflict" if gap > limit else "consistent",
                   observed={"enumerated_promises": promised, "delivered_markers": d},
                   recomputed={"gap": gap}, limit_key="promise_delivery_gap_abs", limit=limit,
                   locator=locator, context=para[:200],
                   note=("引言显式列出 %d 条承诺，但结果章节只有 %d 处交付标记；请逐条核对是否全部交付。"
                         % (promised, d)) if gap > limit else "")]


# ------------------------------------------------------- L09 equivocation
def check_equivocation(text: str, locator: str = "", sections: list[dict] | None = None,
                       pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    terms = pol.get("argument_audit", {}).get("equivocation_terms", [])
    guard = re.compile(r"(不等同|不等于|不能等同|不同(于|于)|区分|区别|≠|distinct from|not the same as|应区分)")
    limit = float(pol.get("thresholds", {}).get("quantifier_hit_min", 1))
    out: list[dict] = []
    for t in terms:
        term = t["term_zh"]
        if term not in text:
            continue
        a = [m for m in re.finditer(t["cue_a"], text)]
        b = [m for m in re.finditer(t["cue_b"], text)]
        if not a or not b:
            out.append(result("L09", "equivocation", "note",
                              observed={"term": term, "sense_a_hits": len(a), "sense_b_hits": len(b)},
                              recomputed=None, limit_key="equivocation_pairs_min", limit=limit,
                              locator=locator, note="术语只命中单侧含义线索；L09 弃权。"))
            continue
        sa, sb = _section_of(a[0].start(), sections), _section_of(b[0].start(), sections)
        if guard.search(text):
            out.append(result("L09", "equivocation", "note",
                              observed={"term": term, "sense_a_section": sa, "sense_b_section": sb},
                              recomputed={"distinction_cue": True},
                              limit_key="equivocation_pairs_min", limit=limit, locator=locator,
                              note="材料显式区分了两种含义（不计为歧义）。"))
            continue
        if sa == sb and sa:
            out.append(result("L09", "equivocation", "note",
                              observed={"term": term, "section": sa},
                              recomputed=None, limit_key="equivocation_pairs_min", limit=limit,
                              locator=locator, note="两种含义线索位于同一章节；L09 弃权。"))
            continue
        out.append(result("L09", "equivocation", "conflict",
                          observed={"term": term, "sense_a": t["sense_a"],
                                    "sense_a_section": sa, "sense_b": t["sense_b"],
                                    "sense_b_section": sb},
                          recomputed={"pairs": 1}, limit_key="equivocation_pairs_min",
                          limit=limit, locator=locator,
                          context=_ctx(text, a[0].start(), a[0].end()),
                          note="同一术语在不同章节分别命中对立含义线索，且全文未见区分句。"))
    if not out:
        return [result("L09", "equivocation", "note", observed=None, recomputed=None,
                       limit_key="equivocation_pairs_min", limit=limit, locator=locator,
                       note="未命中任何术语歧义线索对；L09 弃权。")]
    return out


# ------------------------------------------------------- L10 unit pairs
def check_unit_pairs(text: str, locator: str = "", pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    limit = float(pol.get("thresholds", {}).get("unit_pair_rel_tolerance", 0.10))
    pairs = pol.get("argument_audit", {}).get("unit_pairs", [])
    out: list[dict] = []
    for p in pairs:
        u1, u2, factor = p["units"][0], p["units"][1], float(p["factor"])
        pat = re.compile(r"(\d+(?:\.\d+)?)\s*%s[^0-9。；\n]{0,40}(\d+(?:\.\d+)?)\s*%s\b"
                         % (re.escape(u1), re.escape(u2)))
        pat2 = re.compile(r"(\d+(?:\.\d+)?)\s*%s[^0-9。；\n]{0,40}(\d+(?:\.\d+)?)\s*%s\b"
                          % (re.escape(u2), re.escape(u1)))
        analyte = p.get("analyte_regex")
        for rx, first_is_u1 in ((pat, True), (pat2, False)):
            for m in rx.finditer(text):
                # the same unit pair is shared by different analytes (e.g. glucose and
                # cholesterol are both mg/dL <-> mmol/L): require the analyte to be named
                # in the enclosing sentence, otherwise this is not decidable here.
                if analyte:
                    sentence = _sentence_at(text, m.start())
                    if not re.search(analyte, sentence):
                        continue        # this analyte is not the one being printed
                v1, v2 = float(m.group(1)), float(m.group(2))
                if first_is_u1:
                    calc = v1 / factor
                    got = v2
                else:
                    calc = v1 * factor
                    got = v2
                if got == 0:
                    continue
                rel = abs(calc - got) / abs(got)
                out.append(result("L10", "unit_pair", "conflict" if rel > limit else "consistent",
                                  observed={u1: v1 if first_is_u1 else v2,
                                            u2: v2 if first_is_u1 else v1},
                                  recomputed=round(calc, 4), limit_key="unit_pair_rel_tolerance",
                                  limit=limit, locator=locator,
                                  context=_ctx(text, m.start(), m.end()),
                                  note="换算相对偏差 %.3f" % rel))
    if not out:
        return [result("L10", "unit_pair", "note", observed=None, recomputed=None,
                       limit_key="unit_pair_rel_tolerance", limit=limit, locator=locator,
                       note="材料未同时印出任何已知双单位量；L10 弃权。")]
    return out


# ------------------------------------------------------- L11 percent sum
SUM_HINT = re.compile(r"(分别|占比|构成|分布|合计|总计|共占|respectively|accounted for|of the total)")


def check_percent_sum(text: str, locator: str = "", pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    tol = float(pol.get("thresholds", {}).get("pct_tolerance_pp", 0.55))
    limit = tol * 2
    out: list[dict] = []
    for para in re.split(r"\n\s*\n", text):
        if not SUM_HINT.search(para):
            continue
        if re.search(r"[Pp]\s*[<≤=]|95\s*%\s*(CI|置信区间)", para):
            continue
        totals = list(re.finditer(r'(?i)(?:合计|总计|共占|共|total(?:ling|ing)?|in all)\s*(?:为|是|[:：=]|of|is)?\s*(\d{1,3}(?:\.\d+)?)\s*[%％]',para))
        if len(totals)>1:continue
        m_explicit=totals[0] if totals else None
        vals=[float(m[1]) for m in re.finditer(r'(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*[%％]',para)
              if not (m_explicit and m_explicit.start()<=m.start()<m_explicit.end())]
        if len(vals)<(2 if m_explicit else 3) or any(v>100 for v in vals):continue
        total = round(sum(vals), 4)
        expected = float(m_explicit.group(1)) if m_explicit else 100.0
        ok = abs(total - expected) <= limit
        out.append(result("L11", "percent_sum", "consistent" if ok else "conflict",
                          observed={"percentages": vals, "sum": total},
                          recomputed={"expected": expected}, limit_key="pct_tolerance_pp",
                          limit=round(limit, 4), locator=locator, context=para[:200]))
    if not out:
        return [result("L11", "percent_sum", "note", observed=None, recomputed=None,
                       limit_key="pct_tolerance_pp", limit=round(limit, 4), locator=locator,
                       note="未找到可解析的互斥分类百分比段；L11 弃权。")]
    return out


# ------------------------------------------------------- L12 n flow
GROUP_N = re.compile(r"(?:组|分组|类别|队列|中心)\s*(?:共|有|为)?\s*(\d{1,6})\s*(?:例|名|人|份)")
TOTAL_N = re.compile(r"(?:共|总计|合计|纳入|招募|总样本量(?:为)?)\s*(\d{1,6})\s*(?:例|名|人|份)|(?:总样本量|总例数|总体样本)(?:为)?\s*[=＝]?\s*(\d{1,6})")


def check_n_flow(text: str, locator: str = "", pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    limit = float(pol.get("thresholds", {}).get("n_flow_abs_tolerance", 0.0))
    groups = [int(m.group(1)) for m in GROUP_N.finditer(text)]
    totals = [int(m.group(1) or m.group(2)) for m in TOTAL_N.finditer(text)]
    if len(groups) < 2 or not totals:
        return [result("L12", "n_flow", "note", observed={"groups": groups, "totals": totals},
                       recomputed=None, limit_key="n_flow_abs_tolerance", limit=limit,
                       locator=locator, note="分组计数或总数不足；L12 弃权。")]
    total = max(totals)
    s = sum(groups)
    if s == total:
        return [result("L12", "n_flow", "consistent", observed={"groups": groups, "total": total},
                       recomputed=s, limit_key="n_flow_abs_tolerance", limit=limit, locator=locator)]
    # if the difference equals another reported group, the groups are not exhaustive
    gm = GROUP_N.search(text)
    return [result("L12", "n_flow", "conflict",
                   observed={"groups": groups, "total": total}, recomputed={"sum": s,
                   "difference": total - s}, limit_key="n_flow_abs_tolerance", limit=limit,
                   locator=locator,
                   context=_sentence_at(text, gm.start()) if gm else "",
                   note="分组计数之和不等于报告的总数（零容差）；若差异为删失/脱落，请在流程中写明。")]


# ------------------------------------------------------- L13 table references
def check_table_reference(text: str, locator: str = "", pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    cfg = pol.get("argument_audit", {}).get("table_reference", {})
    limit = 1.0
    refs = []
    for m in re.finditer(cfg.get("reference_regex", r"$^"), text):
        kind = "table" if re.search(r"(表|Table)", m.group(0), re.I) else "figure"
        num = next((g for g in m.groups()[1:] if g), None)
        if num:
            refs.append((kind, int(num), m.start(), m.group(0)))
    caps = set()
    for m in re.finditer(cfg.get("caption_regex", r"$^"), text, re.M):
        blob = m.group(0)
        kind = "table" if re.search(r"(表|Table|table)", blob, re.I) else "figure"
        num = re.search(r"(\d{1,2})", blob)
        if num:
            caps.add((kind, int(num.group(1))))
    if not refs:
        return [result("L13", "table_reference", "note", observed={"references": 0},
                       recomputed=None, limit_key="table_reference_missing_cap", limit=limit,
                       locator=locator, note="正文未引用任何表/图编号；L13 弃权。")]
    if not caps:
        return [result("L13", "table_reference", "note",
                       observed={"references": sorted({(k, n) for k, n, _, _ in refs})},
                       recomputed={"captions": 0},
                       limit_key="table_reference_missing_cap", limit=limit, locator=locator,
                       note="材料中没有任何表/图标题（可能为节选）；L13 弃权，不判为缺陷。")]
    missing = sorted({(k, n) for k, n, _, _ in refs if (k, n) not in caps})
    if not missing:
        return [result("L13", "table_reference", "consistent",
                       observed={"references": len(refs), "captions": sorted(caps)},
                       recomputed={"missing": []},
                       limit_key="table_reference_missing_cap", limit=limit, locator=locator)]
    first = next((r for r in refs if (r[0], r[1]) == missing[0]), None)
    return [result("L13", "table_reference", "conflict",
                   observed={"missing": [f"{k} {n}" for k, n in missing],
                             "captions": [f"{k} {n}" for k, n in sorted(caps)]},
                   recomputed={"missing_count": len(missing)},
                   limit_key="table_reference_missing_cap", limit=limit, locator=locator,
                   context=_ctx(text, first[2], first[2] + len(first[3])) if first else "",
                   note="正文引用的图表编号在材料中没有对应标题/图注。")]


# ------------------------------------------------------- L14 conclusion novelty
def check_conclusion_novelty(text: str, locator: str = "", sections: list[dict] | None = None,
                             pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    th = pol.get("thresholds", {})
    limit = float(th.get("claim_token_overlap_min", 0.34))
    concl, results = "", ""
    if sections:
        for s in sections:
            h = (s.get("heading") or "") + " " + (s.get("locator") or "")
            if re.search(r"(结论|Conclusion)", h, re.I):
                concl += s.get("text", "")
            if re.search(r"(结果|Results|发现|Findings)", h, re.I):
                results += s.get("text", "")
    if not concl:
        m = re.search(r"(##+\s*(结论|Conclusion)[\s\S]{0,4000})", text, re.I)
        concl = m.group(1) if m else ""
    if not results:
        m = re.search(r"(##+\s*(结果|Results)[\s\S]{0,8000})", text, re.I)
        results = m.group(1) if m else ""
    if not concl or not results:
        return [result("L14", "conclusion_novelty", "note", observed=None, recomputed=None,
                       limit_key="claim_token_overlap_min", limit=limit, locator=locator,
                       note="材料缺少可识别的结论段或结果段；L14 弃权。")]
    tc, tr = _toks(concl), _toks(results)
    if len(tc) < 8:
        return [result("L14", "conclusion_novelty", "note", observed={"conclusion_tokens": len(tc)},
                       recomputed=None, limit_key="claim_token_overlap_min", limit=limit,
                       locator=locator, note="结论段过短，无法评估新颖度；L14 弃权。")]
    overlap = len(tc & tr) / len(tc)
    status = "conflict" if overlap < limit else "consistent"
    return [result("L14", "conclusion_novelty", status,
                   observed={"conclusion_tokens": len(tc), "shared": len(tc & tr)},
                   recomputed={"overlap": round(overlap, 4)},
                   limit_key="claim_token_overlap_min", limit=limit, locator=locator,
                   context=concl[:200].replace("\n", " "),
                   note=("结论段实词在结果段中的覆盖率低于阈值，提示讨论/结论回填了结果未报告的主张。"
                         if status == "conflict" else ""))]


# ------------------------------------------------------------- orchestration
CHECK_FUNCS = {
    "L01": check_percent_of_count,
    "L02": check_direction_conflict,
    "L03": check_cross_section,
    "L04": check_quantifier,
    "L05": check_causal,
    "L06": check_citations,
    "L07": check_significance,
    "L08": check_promise_delivery,
    "L09": check_equivocation,
    "L10": check_unit_pairs,
    "L11": check_percent_sum,
    "L12": check_n_flow,
    "L13": check_table_reference,
    "L14": check_conclusion_novelty,
}
NEEDS_SECTIONS = {"L03", "L04", "L08", "L09", "L14"}


def audit_text(text: str, locator: str = "", sections: list[dict] | None = None,
               pol: dict | None = None) -> list[dict]:
    pol = pol or _policy()
    rows: list[dict] = []
    for cid, fn in CHECK_FUNCS.items():
        try:
            if cid in NEEDS_SECTIONS:
                got = fn(text, locator, sections, pol)
            else:
                got = fn(text, locator, pol)
        except Exception as exc:                      # noqa: BLE001 - never raise
            rows.append(_unverifiable(cid, fn.__name__, f"{type(exc).__name__}: {exc}", locator))
            continue
        for row in got:
            if row.get("status") == "conflict":
                status, note = guarded("conflict", row.get("context", "") or "", pol, cid)
                if status != "conflict":
                    row["status"] = status
                    row["guarded_by"] = "A11"
                    row["note"] = (row.get("note", "") + " " + note).strip()
            rows.append(row)
    return rows


def audit_spec(spec: dict) -> list[dict]:
    """The Agent may declare numbers it read from the material; these are merged
    into the same register so both layers are visible side by side."""
    rows: list[dict] = []
    if not isinstance(spec, dict):
        return rows
    for i, claim in enumerate(spec.get("quantitative_claims") or []):
        if not isinstance(claim, dict):
            continue
        try:
            k = int(claim.get("k"))
            n = int(claim.get("n"))
            pct = float(claim.get("percent"))
        except (TypeError, ValueError):
            rows.append(_unverifiable("L01", "percent_of_count", "spec 条目缺少数值字段"))
            continue
        calc = round(k / n * 100.0, 4) if n else None
        tol = float(_policy().get("thresholds", {}).get("pct_tolerance_pp", 0.55))
        status = "unverifiable" if calc is None else (
            "conflict" if abs(calc - pct) > tol else "consistent")
        rows.append(result("L01", "percent_of_count", status,
                           observed={"k": k, "n": n, "percent": pct}, recomputed=calc,
                           limit_key="pct_tolerance_pp", limit=tol,
                           locator=claim.get("locator", ""),
                           context=claim.get("context", "")[:200]))
    return rows


def summarise(rows: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for r in rows:
        counts[r.get("status", "?")] = counts.get(r.get("status", "?"), 0) + 1
    return {"checks": len(rows), "status_counts": counts,
            "conflicts": sum(1 for r in rows if r.get("status") == "conflict"),
            "by_check": {cid: sum(1 for r in rows if r.get("check_id") == cid)
                         for cid in CHECK_FUNCS}}


def split_sections(text: str) -> list[dict]:
    """Section table (heading / locator / start / text) used by the checks that
    compare across sections. Headings are the real markdown headings of the file."""
    out: list[dict] = []
    marks = [(m.start(), m.group(2).strip()) for m in
             re.finditer(r"^(#{1,6})\s+(.*)$", text, re.M)]
    page = [(m.end(), "p.%s" % m.group(1)) for m in
            re.finditer(r"<!--\s*page:\s*(\d+)\s*-->", text, re.I)]
    bounds = sorted([(p, h) for p, h in marks] + [(p, "") for p, _ in page])
    if not bounds:
        return [{"heading": "", "locator": "document", "start": 0, "text": text}]
    for i, (pos, head) in enumerate(bounds):
        end = bounds[i + 1][0] if i + 1 < len(bounds) else len(text)
        out.append({"heading": head, "locator": ("§%s" % head) if head else "document",
                    "start": pos, "text": text[pos:end]})
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic argument-integrity audit (advisory).")
    ap.add_argument("--text", required=True)
    ap.add_argument("--locator", default="")
    ap.add_argument("--spec", default="")
    ap.add_argument("--policy", default=str(POLICY_PATH))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    path = pathlib.Path(args.text)
    if not path.is_file():
        print(json.dumps({"text": str(path), "status": "unverifiable",
                          "note_zh": "文件不存在；无输出（advisory 层，不拒答）"}, ensure_ascii=False))
        return 0
    pol = load_policy(args.policy)
    text = path.read_text(encoding="utf-8", errors="replace")
    sections = split_sections(text)
    rows = audit_text(text, args.locator or path.name, sections, pol)
    if args.spec and pathlib.Path(args.spec).is_file():
        try:
            rows.extend(audit_spec(json.loads(pathlib.Path(args.spec).read_text(encoding="utf-8"))))
        except Exception as exc:                      # noqa: BLE001
            print(json.dumps({"spec": args.spec, "status": "unverifiable",
                              "note": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
                  file=sys.stderr)
    payload = {"text": str(path), "chars": len(text), "sections": len(sections),
               "rows": rows, "summary": summarise(rows)}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            print(f"{r['check_id']:4s} {r['status']:12s} {r['kind'][:28]:28s} "
                  f"{str(r.get('note', ''))[:60]}")
        print(json.dumps(payload["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
