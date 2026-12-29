#!/usr/bin/env python3
"""Read the finished draft back against the ledger and write `result.json`.

  python3 scripts/draft_check.py --draft /app/work/draft.md --ledger /app/work/ledger.json \
      --case-id EX01 --report /app/work/readback.json --result /app/output/result.json

Emitted findings, all with a `(field, offending value, limit)` basis and a severity
derived from the published matrix (never assigned freely):

* `unlicensed_number`, `count_mismatch`, `unit_inconsistency`, `fact_deviation` (from
  `numeric_units.py`)
* `citation_unbound`, `citation_mismatch`, `pending_recheck` (from `citation_check.py`)
* `overclaim` (certainty or causal cue used on a non-established source status),
  `hedge_on_established`, `unsupported_claim`
* `missing_premise` (claim -> premise -> evidence order)
* `missing_section`, `missing_declaration` (against `section-templates.json`)
* `format_loss` (delivery form: headings, citation format, self-assessment blocks)
* `abstained` rows with the graded reason A0–A3

Advisory only: always exits 0, no gate and no manual-threshold switch. `verdict` is
`clean` / `review` / `insufficient_evidence`.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _policy as P            # noqa: E402
import numeric_units           # noqa: E402
import citation_check          # noqa: E402
import section_matrix          # noqa: E402

REPORT_SCHEMA = "claim-source-binding-readback/v1"
RESULT_EXTRA_KEYS = ["status", "sources", "uncertainties", "changes", "result", "evidence"]
SELF_ASSESS_CUES = ["本 skill", "已启用本", "自评表", "自评分数", "评分标准", "自查报告",
                    "【动作】", "本轮模式", "self-assessment", "confidence:", "<score>"]
CAUSAL_MATERIAL_CUES = ["导致", "致使", "因果", "because of", "caused", "due to", "attributable to"]
QUESTION_AS_DEFECT_CUES = ["本研究的不足", "本研究的缺陷", "存在设计上的不足", "存在设计缺陷",
                           "未能排除", "遗漏", "研究局限是", "sample size was insufficient"]
FUTURE_AS_DONE_CUES = ["已完成", "已实施", "已验证", "已开展", "已经证实", "验证了",
                       "has been completed", "was implemented", "has been validated"]


def draft_lines(draft: str) -> list[str]:
    return draft.splitlines()


def line_of(draft: str, pos: int) -> int:
    return draft[:pos].count("\n") + 1


def new_finding(fid: str, ftype: str, claim_role: str | None, quote: str, basis: dict,
                reason: str, repair: str, policy: dict, status: str = "problem",
                abstain_grade: str | None = None, locator: dict | None = None) -> dict:
    sev = P.severity_of(ftype, claim_role, policy) if ftype else None
    return {
        "finding_id": fid,
        "finding_type": ftype,
        "severity": sev,
        "severity_confirmed": True,
        "criticality": P.criticality_for(claim_role, policy),
        "criticality_basis": f"claim_role={claim_role or 'none'}",
        "quote": quote[:220],
        "basis": basis,
        "reason_zh": reason,
        "repair_zh": repair,
        "status": status,
        "abstain_grade": abstain_grade,
        "locator": locator or {},
        "weight": P.severity_weight(sev, policy),
    }


def statuses_of(sentence: str, ledger: dict, policy: dict) -> list[str]:
    return [it.get("status") for it in P.matched_items(sentence, ledger)]


def check_overclaim(draft: str, ledger: dict, policy: dict) -> list[dict]:
    findings = []
    cues = policy.get("cues", {})
    risky = {"negative_result", "unresolved_question", "future_proposal", "design_boundary",
             "limitation", "background_attribution"}
    i = 0
    for start, end, sent in section_matrix.iter_sentences(draft):
        i += 1
        if not sent:
            continue
        role = P.claim_role_of(sent, ledger)
        st = statuses_of(sent, ledger, policy)
        cert = P.has_any(sent, cues.get("certainty_cues", []))
        causal = P.has_any(sent, cues.get("causal_cues", []))
        if cert and any(s in risky for s in st):
            findings.append(new_finding(
                f"OC{i}", "overclaim", role, sent,
                {"field": "draft.certainty_cue", "value": "过度确定词命中",
                 "limit": f"该句绑定的来源状态 {st} 不允许确定性口径"},
                "在阴性结果/待核实/未来建议/背景归属的句子上使用了过度确定词",
                "改用与来源状态匹配的动词：观测写「差异为/提高」，建议写「拟开展」，待核实写「尚待核实」",
                policy, locator={"line": line_of(draft, start)}))
        elif causal and any(s in risky for s in st):
            findings.append(new_finding(
                f"OC{i}", "overclaim", role, sent,
                {"field": "draft.causal_cue", "value": "因果线索词命中",
                 "limit": f"该句绑定的来源状态 {st} 不支持因果解释"},
                "把关联写成了因果；来源状态不支持因果解释",
                "改成关联口径（「与……相关」「伴随……变化」），或在材料确有因果设计时补设计依据",
                policy, locator={"line": line_of(draft, start)}))
        elif causal and "established_fact" in st:
            items = P.matched_items(sent, ledger)
            material_causal = any(P.has_any(it.get("text", ""), CAUSAL_MATERIAL_CUES) for it in items)
            if items and not material_causal:
                findings.append(new_finding(
                    f"OC{i}c", "overclaim", role, sent,
                    {"field": "draft.causal_cue", "value": "因果线索词命中",
                     "limit": "材料条目未作因果表述（已确立事实只能是关联口径）"},
                    "材料只给出关联或组间差异，稿件把它写成了因果",
                    "改成关联口径（「与……相关」「伴随……变化」）；材料无因果设计时不得写因果",
                    policy, locator={"line": line_of(draft, start)}))
    for start, end, sent in section_matrix.iter_sentences(draft):
        if P.has_any(sent, QUESTION_AS_DEFECT_CUES):
            open_items = [it for it in ledger.get("items", [])
                          if it.get("status") == "unresolved_question"]
            if open_items:
                item = max(open_items, key=lambda it: len(
                    P.tokens_for_overlap(sent) & P.tokens_for_overlap(it.get("text", ""))))
                findings.append(new_finding(
                    f"QD{start}", "overclaim", item.get("claim_role") or "primary_result", sent,
                    {"field": "draft.question_as_defect",
                     "value": "把待核实问题写成研究缺陷",
                     "limit": f"账本条目 {item.get('item_id')} 状态 = unresolved_question"},
                    "材料只是未测量/未报告，写成研究缺陷等于替作者造事实",
                    "改用开放口径：「……材料尚未核实；本研究未针对该问题设置对照，因此不下结论」",
                    policy, locator={"line": line_of(draft, start)}))
        if P.has_any(sent, FUTURE_AS_DONE_CUES) and any(
                s == "future_proposal" for s in statuses_of(sent, ledger, policy)):
            findings.append(new_finding(
                f"FD{start}", "overclaim", P.claim_role_of(sent, ledger), sent,
                {"field": "draft.future_as_done", "value": "未来建议写成已完成",
                 "limit": "future_proposal 只允许拟做口径"},
                "未来建议被写成已完成/已实施/已验证",
                "改为拟做口径，并与本章结论显式衔接", policy,
                locator={"line": line_of(draft, start)}))
    return findings


def _direction_flags(text: str, policy: dict) -> tuple[bool, bool]:
    cues = policy.get("cues", {})
    return (P.has_any(text, cues.get("direction_up_cues", [])),
            P.has_any(text, cues.get("direction_down_cues", [])))


def _is_negated(text: str, policy: dict) -> bool:
    return P.has_any(text, policy.get("cues", {}).get("negation_cues", []))


def _shared_numbers(sentence: str, item: dict) -> int:
    count = 0
    sent_nums = P.extract_numbers(sentence)
    for n in sent_nums:
        if n["raw"] in {"95", "99"} and n.get("unit") == "%":
            continue
        hit = False
        for ln in item.get("numbers", []):
            if ln.get("raw") == n["raw"] and (ln.get("unit") or "") == (n.get("unit") or ""):
                hit = True
                break
            try:
                if ((ln.get("unit") or "") == (n.get("unit") or "")
                        and abs(float(ln.get("value")) - n["value"]) <= 1e-9):
                    hit = True
                    break
            except (TypeError, ValueError):
                continue
        if hit:
            count += 1
    return count


def _subject_terms(text, policy):
    # Neither a repeated percentage nor a reporting verb identifies an outcome.
    cues = policy['cues']
    stripped = text.lower()
    ignored = {term.lower() for key in ('direction_up_cues','direction_down_cues',
               'negation_cues','negative_presence_cues','attribution_cues',
               'own_study_cues','report_verb_cues') for term in cues.get(key, [])}
    for term in sorted(ignored, key=lambda t:(-len(t),t)):
        stripped = stripped.replace(term, ' ')
    stripped=re.sub(r'\b(?:the|and|with|from|than|that|this|was|were|not|significantly|significant|significantly|but|did|has|for)\b|较基线|较对照|结果|相比|组间|显示|明显|主要|差异|变化|显著|检测|观测|约为', ' ', stripped)
    return set().union(*(P.tokens_for_overlap(w) for w in re.findall(r'[a-z]{3,}|[\u4e00-\u9fff]{2,}',stripped)))


def _best_matched_items(sentence, ledger, policy, indexed):
    terms = _subject_terms(sentence,policy)
    scored=[]
    for it,topic in indexed:
        shared=terms & topic
        if not shared:continue
        # Lexical identity first; use a shared number only to break ties.
        scored.append(((len(shared), _shared_numbers(sentence,it)),it))
    if not scored:return []
    best=max(score for score,it in scored)
    winners=[it for score,it in scored if score==best]
    return winners if len(winners)==1 else []


def _clauses(text):
    # Keep decimal/group separators and parentheses (CI, p, n) intact.
    depth=0;start=0
    for i,c in enumerate(text):
        if c in '(（[【':depth+=1
        elif c in ')）]】':depth=max(0,depth-1)
        elif c in '\n。！？!?' or (not depth and (c in '，；;' or
              (c==',' and not text[i-1:i].isdigit() and not text[i+1:i+2].isdigit()) or
              (c=='.' and text[i+1:i+2].isspace()))):
            left=start;start=i+1
            part=text[left:i].strip()
            if part:yield left+text[left:i].index(part),i,part
    part=text[start:].strip()
    if part:yield start+text[start:].index(part),len(text),part


def check_direction_negation_attribution(draft: str, ledger: dict, policy: dict) -> list[dict]:
    """Check direction/negation parity and background-work misattribution.

    Deterministic cue-based checks against the matched ledger item:
    * negative_result: dropping the negation (e.g. 未观察到 -> 显著增加);
    * established_fact: reversing direction (升高 -> 降低) or adding negation;
    * background_attribution: writing another study's result as 本研究 without attribution.
    """
    findings = []
    cues = policy.get("cues", {})
    presence = cues.get("negative_presence_cues", [])
    attribution = cues.get("attribution_cues", [])
    own = cues.get("own_study_cues", [])
    report_verbs = cues.get("report_verb_cues", [])
    indexed = [(it,_subject_terms(it.get('text',''),policy)) for it in ledger.get('items',[])]
    for start,end,sent in _clauses(draft):
        matched = _best_matched_items(sent, ledger, policy, indexed)
        if not matched:
            continue
        neg = _is_negated(sent, policy)
        up, down = _direction_flags(sent, policy)
        role = P.claim_role_of(sent, ledger)
        emitted = set()
        for it in matched:
            status = it.get("status")
            item_text = it.get("text", "")
            role = it.get("claim_role") or role
            i_up, i_down = _direction_flags(item_text, policy)
            i_neg = _is_negated(item_text, policy)
            if status == "negative_result" and not neg and (
                    up or down or P.has_any(sent, presence)):
                key = (start, "negation")
                if key not in emitted:
                    emitted.add(key)
                    findings.append(new_finding(
                        f"DN{start}n", "fact_deviation", role, sent,
                        {"field": "draft.negation", "value": "否定词缺失并改写为肯定/变化",
                         "limit": f"账本条目 {it.get('item_id')} 状态 = negative_result（必须保留否定词）"},
                        "材料明确为阴性结果，稿件丢掉了否定关系（把未观察到显著变化写成显著变化）",
                        "按材料原句恢复否定词、检验、统计量与区间，不得把阴性结果改写成趋势或阳性结果",
                        policy, locator={"line": line_of(draft, start)}))
            if status == "established_fact":
                if i_up and not i_down and down and not up and not neg:
                    key = (start, "direction")
                    if key not in emitted:
                        emitted.add(key)
                        findings.append(new_finding(
                            f"DN{start}d", "fact_deviation", role, sent,
                            {"field": "draft.direction", "value": "方向与材料相反（材料升高、稿件降低）",
                             "limit": f"账本条目 {it.get('item_id')} 方向 = 升高"},
                            "材料给出升高/增加，稿件写成降低/减少，方向写反",
                            "按材料原样重写方向、比较基线与数值", policy,
                            locator={"line": line_of(draft, start)}))
                elif i_down and not i_up and up and not down and not neg:
                    key = (start, "direction")
                    if key not in emitted:
                        emitted.add(key)
                        findings.append(new_finding(
                            f"DN{start}d", "fact_deviation", role, sent,
                            {"field": "draft.direction", "value": "方向与材料相反（材料降低、稿件升高）",
                             "limit": f"账本条目 {it.get('item_id')} 方向 = 降低"},
                            "材料给出降低/减少，稿件写成升高/增加，方向写反",
                            "按材料原样重写方向、比较基线与数值", policy,
                            locator={"line": line_of(draft, start)}))
                elif neg and not i_neg and (
                        i_up or i_down or P.has_any(sent, presence)):
                    key = (start, "neg_added")
                    if key not in emitted:
                        emitted.add(key)
                        findings.append(new_finding(
                            f"DN{start}a", "fact_deviation", role, sent,
                            {"field": "draft.negation", "value": "给已确立事实添加否定",
                             "limit": f"账本条目 {it.get('item_id')} 状态 = established_fact（非阴性）"},
                            "材料为已确立的正向观测，稿件加上了否定措辞，改变结论方向",
                            "删除材料未声明的否定限定，按材料原值直陈",
                            policy, locator={"line": line_of(draft, start)}))
            if (status == "background_attribution" and P.has_any(sent, own)
                    and not P.has_any(sent, attribution)):
                asserted = (_shared_numbers(sent, it) > 0 or P.has_any(sent, report_verbs))
                if asserted and not P.has_any(sent, cues.get("future_cues", [])):
                    key = (start, "misattribution")
                    if key not in emitted:
                        emitted.add(key)
                        findings.append(new_finding(
                            f"DN{start}b", "overclaim", role, sent,
                            {"field": "draft.attribution", "value": "把他人工作写成本研究结果",
                             "limit": f"账本条目 {it.get('item_id')} 状态 = background_attribution（必须保留归属与引注）"},
                            "材料明确为已有研究/文献背景，稿件以本研究口径陈述且未保留归属，属错误归属",
                            "改回背景归属口径并保留原引注标记，不得把他人结果写成本研究结果",
                            policy, locator={"line": line_of(draft, start)}))
    return findings


def check_hedge(draft: str, ledger: dict, policy: dict) -> list[dict]:
    findings = []
    cues = policy.get("cues", {}).get("hedge_cues", [])
    for start, end, sent in section_matrix.iter_sentences(draft):
        if not P.has_any(sent, cues):
            continue
        st = statuses_of(sent, ledger, policy)
        if "established_fact" in st and not any(s in {"unresolved_question", "design_boundary",
                                                      "limitation", "negative_result"} for s in st):
            findings.append(new_finding(
                f"HG{start}", "hedge_on_established", P.claim_role_of(sent, ledger), sent,
                {"field": "draft.hedge_cue", "value": "削弱性限定命中",
                 "limit": "established_fact 直陈（不得加削弱性限定）"},
                "已确立事实上出现削弱性限定，使有依据的发现显得含糊",
                "既成事实直陈；真正的限定必须指向账本中声明的不确定来源",
                policy, locator={"line": line_of(draft, start)}))
    return findings


def check_argument_order(draft: str, policy: dict) -> list[dict]:
    findings = []
    cues = policy.get("cues", {})
    claim_c = cues.get("claim_cues", [])
    premise_c = cues.get("premise_cues", [])
    evid_c = cues.get("evidence_cues", [])
    min_cues = policy.get("thresholds", {}).get("argument_order_min_cues", 1)
    for pstart, pend, para in section_matrix.iter_paragraphs(draft):
        sentences = [(s, e, t) for s, e, t in section_matrix.iter_sentences(para)]
        if not sentences:
            continue
        claim_pos = next((i for i, (s, e, t) in enumerate(sentences) if P.has_any(t, claim_c)), None)
        premise_pos = next((i for i, (s, e, t) in enumerate(sentences) if P.has_any(t, premise_c)), None)
        evid_pos = next((i for i, (s, e, t) in enumerate(sentences)
                         if P.has_any(t, evid_c) or P.citation_markers(t, policy)), None)
        if claim_pos is None:
            continue
        if premise_pos is None and evid_pos is None:
            if sum(1 for c in (claim_c + premise_c + evid_c) if c in para) >= min_cues:
                findings.append(new_finding(
                    f"AO{pstart}", "missing_premise", None, sentences[claim_pos][2],
                    {"field": "argument.order", "value": "论断段既无前提也无证据",
                     "limit": f"argument_order_min_cues={min_cues}"},
                    "论断缺少前提与证据，形成论证跳跃",
                    "补前提前置，并把证据（表号/图号/n/引用）紧贴论断",
                    policy, locator={"line": line_of(draft, pstart)}))
        elif premise_pos is not None and premise_pos > claim_pos:
            findings.append(new_finding(
                f"AO{pstart}", "missing_premise", None, sentences[claim_pos][2],
                {"field": "argument.order", "value": f"前提句位置 {premise_pos} > 论断句位置 {claim_pos}",
                 "limit": "顺序必须为 前提 -> 论断 -> 证据"},
                "前提出现在论断之后（claim -> premise 倒置）",
                "把前提移到论断之前", policy, locator={"line": line_of(draft, pstart)}))
        if evid_pos is not None and evid_pos - claim_pos >= 3:
            findings.append(new_finding(
                f"AO{pstart}b", "missing_premise", None, sentences[claim_pos][2],
                {"field": "argument.order", "value": f"证据句距论断 {evid_pos - claim_pos} 句",
                 "limit": "证据须紧跟论断（< 3 句）"},
                "证据与论断相隔过远，读者无法把证据挂到论断上",
                "把证据（表号/图号/n/引用）并入或紧跟论断句",
                policy, locator={"line": line_of(draft, pstart)}))
    return findings


def check_sections(draft: str, ledger: dict, templates: dict, policy: dict) -> tuple[list[dict], dict, dict]:
    template = templates.get("templates", {}).get(ledger.get("template", {}).get("id", "imrad"), {})
    present, headings = section_matrix.detect_sections(draft, template, policy)
    findings = []
    for sec in template.get("sections", []):
        if not sec.get("required"):
            continue
        if sec["id"] in present.get("sections", []):
            continue
        crit_role = "primary_result" if sec.get("critical") else None
        findings.append(new_finding(
            f"MS-{sec['id']}", "missing_section", crit_role, f"（稿件缺少「{sec['label_zh']}」章节）",
            {"field": "draft.section", "value": sec["id"], "limit": f"required=true（模板 {template.get('label_zh')}）"},
            f"模板要求的章节「{sec['label_zh']}」在稿件中缺失",
            "补出该章节标题与内容；内容必须来自材料，材料不足则在该节如实写明缺口，不补造",
            policy, locator={"line": None}))
    for dec in template.get("declarations", []):
        if not dec.get("required"):
            continue
        if dec["id"] in present.get("declarations", []) or section_matrix.declaration_present(draft, dec, policy):
            continue
        findings.append(new_finding(
            f"MD-{dec['id']}", "missing_declaration", None, f"（缺少「{dec['label_zh']}」）",
            {"field": "draft.declaration", "value": dec["id"],
             "limit": f"required=true（模板 {template.get('label_zh')}）"},
            f"模板要求的声明字段「{dec['label_zh']}」缺失",
            "补齐字段名；材料未给内容时写「材料未提供，待作者确认」，不写具体结论",
            policy, locator={"line": None}))
    return findings, present, template


def check_delivery_form(draft: str, ledger: dict, policy: dict) -> list[dict]:
    findings = []
    if P.has_any(draft, SELF_ASSESS_CUES) or re.search(r"(?m)^\s*```json|^\s*\{\s*$", draft):
        findings.append(new_finding(
            "DF1", "format_loss", None, P.norm_ws(draft[:160]),
            {"field": "draft.form", "value": "出现自评/JSON/动作标签", "limit": "交付形态为纯正文"},
            "正文里出现了 JSON、自评表或动作标签，破坏「改得动」的交付形态",
            "把机器记录移到 /app/work/；正文只留可编辑章节稿", policy))
    bracket = len(re.findall(policy.get("patterns", {}).get("citation_bracket", r"\[\d+\]"), draft))
    author = len(re.findall(policy.get("patterns", {}).get("citation_author_year", r"\("), draft))
    if bracket >= 2 and author >= 2:
        findings.append(new_finding(
            "DF2", "format_loss", None, "（引用格式混用）",
            {"field": "draft.citation_format", "value": f"bracket={bracket} author-year={author}",
             "limit": "同一稿件内使用同一种引用格式"},
            "同一稿件混用了顺序编码与著者-年份两套引用格式，破坏作者继续编辑的一致性",
            "统一为一种格式（以材料/任务声明的格式为准）", policy))
    if not re.search(r"(?m)^\s*#{1,6}\s|\*\*.*\*\*", draft) and len(draft) > 400:
        findings.append(new_finding(
            "DF3", "format_loss", None, P.norm_ws(draft[:120]),
            {"field": "draft.heading", "value": "无章节标题层级", "limit": "模板要求保留章节层级"},
            "长稿没有章节标题层级，作者无法按章节继续编辑",
            "按模板补回章节标题层级（# / ##），结构骨架与内容都要保留", policy))
    return findings


def check_unsupported(draft: str, ledger: dict, policy: dict) -> list[dict]:
    findings = []
    cues = policy.get("cues", {})
    i = 0
    for start, end, sent in section_matrix.iter_sentences(draft):
        i += 1
        if not P.has_any(sent, cues.get("claim_cues", [])):
            continue
        if P.extract_numbers(sent) or P.citation_markers(sent, policy):
            continue
        best = 0
        for item in ledger.get("items", []):
            best = max(best, len(P.tokens_for_overlap(sent) & P.tokens_for_overlap(item.get("text", ""))))
        if best >= 3:
            continue
        role = "primary_result" if P.has_any(sent, cues.get("certainty_cues", [])) else None
        findings.append(new_finding(
            f"UC{i}", "unsupported_claim", role, sent,
            {"field": "draft.claim", "value": f"与账本条目最大词元重叠 {best}",
             "limit": "论断必须指向账本条目（重叠 >= 3）或带可绑定引用"},
            "该论断在账本中找不到支撑条目，也没有可绑定的引用",
            "补材料依据（定位 + 数值），或降级为待核实口径，或删除", policy,
            locator={"line": line_of(draft, start)}))
    return findings


def audit(draft: str, ledger: dict, policy: dict, templates: dict) -> dict:
    findings: list[dict] = []
    for f in numeric_units.audit(draft, ledger, policy):
        ftype = f["finding_type"]
        role = P.claim_role_of(f.get("quote", ""), ledger)
        findings.append(new_finding(
            "NUM" + f.get("check", ""), ftype, role, f.get("quote", ""), f.get("basis", {}),
            f.get("reason_zh", ""), "按材料原值重写并补定位；解析失败的行按弃权处理",
            policy, status=("abstained" if ftype == "pending_recheck" else "problem"),
            abstain_grade=("A2_verbatim_insufficient" if ftype == "pending_recheck" else None)))
    for f in citation_check.audit(draft, ledger, policy):
        if f.get("finding_type") == "checked_pass":
            continue
        findings.append(new_finding(
            "CIT", f["finding_type"], None, f.get("quote", ""), f.get("basis", {}),
            f.get("reason_zh", ""), "以材料条目为准修正正文标记或删掉不支撑的引用",
            policy,
            status=("abstained" if f.get("finding_type") == "pending_recheck" else "problem"),
            abstain_grade=f.get("abstain_grade")))
    findings += check_overclaim(draft, ledger, policy)
    findings += check_direction_negation_attribution(draft, ledger, policy)
    findings += check_hedge(draft, ledger, policy)
    findings += check_argument_order(draft, policy)
    sec_findings, present, template = check_sections(draft, ledger, templates, policy)
    findings += sec_findings
    findings += check_delivery_form(draft, ledger, policy)
    findings += check_unsupported(draft, ledger, policy)

    # coverage over ledger items that carry a must_preserve licence
    required_items = [it for it in ledger.get("items", []) if it.get("licence", {}).get("must_preserve")]
    present_items = 0
    for it in required_items:
        hit = False
        for n in it.get("numbers", []):
            if re.search(r"(?<![\d.])" + re.escape(str(n.get("raw"))) + r"(?![\d])", draft):
                hit = True
                break
        if not hit and len(P.tokens_for_overlap(it.get("text", "")) & P.tokens_for_overlap(draft)) >= 3:
            hit = True
        present_items += 1 if hit else 0
    required_cov = (present_items / len(required_items)) if required_items else 1.0

    negative = [it for it in ledger.get("items", []) if it.get("status") == "negative_result"]
    negative_present = 0
    for it in negative:
        if len(P.tokens_for_overlap(it.get("text", "")) & P.tokens_for_overlap(draft)) >= 3:
            negative_present += 1
    negative_cov = (negative_present / len(negative)) if negative else 1.0

    judged = [f for f in findings if f["status"] == "problem"]
    abstained = [f for f in findings if f["status"] == "abstained"]
    denom = len(judged) + len(abstained)
    coverage = (len(judged) / denom) if denom else 1.0
    sev_counts = {lv: 0 for lv in policy.get("severity_levels", {})}
    for f in judged:
        if f["severity"]:
            sev_counts[f["severity"]] = sev_counts.get(f["severity"], 0) + 1
    finding_index = sum(f["weight"] for f in judged)

    th = policy.get("thresholds", {})
    if coverage < th.get("overall_coverage_min", 0.5):
        manuscript_verdict = "insufficient_evidence"
    elif sev_counts.get("S1"):
        manuscript_verdict = "unsound"
    elif sev_counts.get("S2"):
        manuscript_verdict = "major_revision"
    elif sev_counts.get("S3") or sev_counts.get("S4"):
        manuscript_verdict = "minor_revision"
    else:
        manuscript_verdict = "no_findings"

    report = {
        "schema": REPORT_SCHEMA,
        "case_id": ledger.get("case_id", "UNKNOWN"),
        "verdict": "clean" if not judged else "review",
        "manuscript_verdict": manuscript_verdict,
        "coverage": {"required_item_coverage": round(required_cov, 4),
                     "negative_result_coverage": round(negative_cov, 4),
                     "finding_coverage": round(coverage, 4)},
        "severity_counts": sev_counts,
        "finding_index": finding_index,
        "counts": {f["finding_type"]: 0 for f in findings},
        "sections": {"template": ledger.get("template", {}),
                     "present_sections": present.get("sections", []),
                     "present_declarations": present.get("declarations", [])},
        "words": len(re.findall(r"[\u4e00-\u9fff]|[A-Za-z]+", draft)),
        "findings": findings,
        "notes": ["verdict=review 是复查提示，不是拒答；弃权行按 A0–A3 分级记录。"],
    }
    for f in findings:
        report["counts"][f["finding_type"]] = report["counts"].get(f["finding_type"], 0) + 1
    return report


CONTRACT_KEYWORDS: list[tuple[tuple[str, ...], str]] = [
    (("case_id", "caseid", "案例"), "case_id"),
    (("deliverable", "manuscript", "draft", "产物", "稿件", "文稿", "正文", "target"), "deliverable"),
    (("preserved", "fact", "数字", "术语", "来源", "material", "条件"), "preserved_facts"),
    (("evidence", "map", "citation", "引用", "证据", "论断", "映射", "source"), "evidence_map"),
    (("change", "修改", "差异", "log", "diff", "record", "动作"), "change_log"),
    (("boundary", "边界", "缺口", "limit", "human", "人工", "待确认"), "change_log"),
    (("status", "状态", "run"), "status"),
    (("uncertain", "不确定", "异常", "exception"), "uncertainties"),
    (("section", "章节", "声明", "declaration"), "sections"),
    (("source", "来源列表", "sources"), "sources"),
]


def map_contract(report: dict, ledger: dict, draft: str, case: dict, policy: dict) -> dict:
    contract = ledger.get("output_contract") or {}
    if not isinstance(contract, dict) or not contract:
        contract = case.get("output_contract") if isinstance(case.get("output_contract"), dict) else {}
    deliverable = {
        "path": ledger.get("draft_path") or "manuscript.md",
        "format": "markdown",
        "editable": True,
        "word_count": report["words"],
        "sections": report["sections"]["present_sections"],
        "template": ledger.get("template", {}).get("id"),
        "citation_format": "bracket" if len(re.findall(policy.get("patterns", {}).get("citation_bracket", r"\[\d+\]"), draft)) >= 2 else "author-year/other",
    }
    evidence_map = []
    for it in ledger.get("items", []):
        attached = [f["finding_id"] for f in report["findings"]
                    if len(P.tokens_for_overlap(f.get("quote", ""))
                           & P.tokens_for_overlap(it.get("text", ""))) >= 3]
        evidence_map.append({
            "claim_id": it["item_id"],
            "claim_role": it.get("claim_role"),
            "source_status": it.get("status"),
            "statement": it["text"][:240],
            "source_locator": it.get("locator", {}),
            "preserved_numbers": [n.get("raw") for n in it.get("numbers", [])],
            "binding": {
                "verdict": ("bound" if not attached else "check"),
                "findings": attached,
            },
        })
    for f in report["findings"]:
        evidence_map.append({
            "claim_id": "FINDING:" + f["finding_id"],
            "claim_role": None,
            "source_status": f["status"],
            "statement": f["quote"],
            "source_locator": f.get("locator", {}),
            "preserved_numbers": [],
            "binding": {"verdict": f["finding_type"], "severity": f["severity"],
                        "criticality_basis": f["criticality_basis"], "basis": f["basis"]},
        })
    preserved = [{"item_id": it["item_id"], "status": it["status"], "claim_role": it.get("claim_role"),
                  "value": it["text"][:240], "locator": it["locator"],
                  "must_preserve": it["licence"]["must_preserve"]} for it in ledger.get("items", [])]
    projections = {
        "case_id": ledger.get("case_id"),
        "deliverable": deliverable,
        "preserved_facts": preserved,
        "evidence_map": evidence_map,
        "change_log": [
            {"action": "build_source_ledger", "reason_zh": "先建账本再动笔（E02）",
             "target": "ledger.json", "human_confirmation_required": False},
            {"action": "readback_against_ledger", "reason_zh": "成稿回读，按公开规则逐条核对（E03–E08）",
             "target": "readback.json", "human_confirmation_required": False},
        ] + [{"action": "human_confirmation_required", "reason_zh": f["reason_zh"],
              "target": f["finding_id"], "human_confirmation_required": True}
             for f in report["findings"] if f["status"] == "abstained"],
        "status": None, "sources": ledger.get("materials", []),
        "uncertainties": [f["reason_zh"] for f in report["findings"] if f["status"] == "abstained"],
        "changes": evidence_map,
        "sections": report["sections"],
    }
    mapped_keys, unmapped_keys, result_body = [], [], {}
    for key in contract:
        lowered = str(key).lower()
        target = None
        for words, proj in CONTRACT_KEYWORDS:
            if any(w in lowered for w in words):
                target = proj
                break
        if target is None:
            for proj, value in projections.items():
                if proj in lowered:
                    target = proj
                    break
        if target is None:
            result_body[key] = None
            unmapped_keys.append(key)
        else:
            result_body[key] = projections.get(target)
            mapped_keys.append(key)
    # always include the canonical outer fields
    result_body.setdefault("status", None)
    return {"body": result_body, "mapped_keys": mapped_keys, "unmapped_keys": unmapped_keys,
            "required_keys": list(contract.keys())}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Read the finished draft back against the ledger (advisory).")
    ap.add_argument("--draft", required=True)
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--case-id", default=None)
    ap.add_argument("--report", default=None)
    ap.add_argument("--result", default=None)
    ap.add_argument("--skill-root", default=None)
    ap.add_argument("--json-only", action="store_true")
    args = ap.parse_args(argv)
    root = pathlib.Path(args.skill_root) if args.skill_root else P.skill_root()
    policy = P.load_policy(root)
    templates = P.load_templates(root)
    ledger = P.load_json(pathlib.Path(args.ledger))
    draft = P.read_text(pathlib.Path(args.draft))
    if args.case_id:
        ledger["case_id"] = args.case_id
    ledger["draft_path"] = str(args.draft)
    case = P.load_json(pathlib.Path(args.case))

    report = audit(draft, ledger, policy, templates)
    if args.report:
        pathlib.Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.result:
        mapped = map_contract(report, ledger, draft, case, policy)
        status = "success" if not mapped["unmapped_keys"] and report["verdict"] == "clean" else "partial"
        if report["manuscript_verdict"] == "insufficient_evidence":
            status = "unable_to_determine"
        if not ledger.get("items"):
            status = "unable_to_determine"
        result = {
            "case_id": ledger.get("case_id"),
            "status": status,
            "result": mapped["body"],
            "evidence": {
                "policy_schema": policy.get("schema"),
                "ledger_schema": ledger.get("schema"),
                "readback_schema": report["schema"],
                "template": ledger.get("template", {}),
                "materials": ledger.get("materials", []),
                "citation_entries": ledger.get("citations", []),
                "numbers_licensed": len(ledger.get("numbers", [])),
                "coverage": report["coverage"],
                "severity_counts": report["severity_counts"],
                "finding_index": report["finding_index"],
                "counts": report["counts"],
            },
            "uncertainties": mapped["body"].get("uncertainties", []),
            "changes": mapped["body"].get("change_log", []),
            "contract_conformance": {
                "required_keys": mapped["required_keys"],
                "mapped_keys": mapped["mapped_keys"],
                "unmapped_keys": mapped["unmapped_keys"],
                "note_zh": "无法映射的自定义字段写进 unmapped_keys，绝不为填字段而编造科学内容。",
            },
            "notes": ("readback verdict=%s, manuscript_verdict=%s; 弃权行按 A0–A3 记录，"
                      "不因此把整次运行降级。" % (report["verdict"], report["manuscript_verdict"])),
        }
        pathlib.Path(args.result).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.result).write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                             encoding="utf-8")

    print(json.dumps({"case_id": report["case_id"], "verdict": report["verdict"],
                          "manuscript_verdict": report["manuscript_verdict"],
                          "counts": report["counts"], "coverage": report["coverage"],
                          "severity_counts": report["severity_counts"],
                      "finding_index": report["finding_index"],
                      "words": report["words"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    main()
