#!/usr/bin/env python3
"""Read a revised manuscript back against the deletion boundary ledger (advisory).

This script never rejects a deliverable. It reports findings and exits 0.

It answers three questions, in this order:
1. 删除边界: did the spans graded ``redundant`` actually lose their redundant cue,
   and did the spans graded ``necessary`` / ``locked`` / ``mixed`` survive?
2. 事实反转守卫: does the revision still entail every proposition in the original
   manuscript's register (numbers, negation, direction, baseline, conditions and
   exceptions, research status, design boundaries, attribution, recommendations)?
3. 交付与账本: is the deliverable the execution contract's JSON object, is every
   ``changes`` row justified by a declared semantic function plus a material basis,
   and is the revision a complete manuscript rather than a change list?

    python3 scripts/revision_check.py \\
        --revision /app/output/result.json --ledger /app/work/span-ledger.json \\
        --case-id C03 --report /app/work/revision-report.json
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import re
import sys

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
NUM_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_.])\d+(?:\.\d+)?")
HEADER_RE = re.compile(r"^\s*(#{1,6}\s|\*\*|-\s|\d+[.、)]\s|\|\s)")
ILLUSTRATIVE_KEYS = ("_illustrative", "_example", "_note")


def load_json(path: pathlib.Path | None) -> dict:
    if path is None:
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def norm(text: str) -> str:
    return re.sub(r"[\s，,。、；;：:（）()\[\]【】\"'“”‘’]", "", text or "")


def cjk_count(text: str) -> int:
    return len(CJK_RE.findall(text or ""))


def bigrams(text: str) -> set[str]:
    clean = norm(text)
    return {clean[i:i + 2] for i in range(len(clean) - 1)} if len(clean) > 1 else set()


def number_tokens(text: str) -> set[str]:
    return {n for n in NUM_TOKEN_RE.findall(text or "")}


def count_cues(text: str, cues: list[str]) -> list[str]:
    return [c for c in cues if c and c in (text or "")]


def marker_count(text: str, cues: list[str]) -> int:
    return sum(len(re.findall(re.escape(c), text or "")) for c in cues if c)


class Report:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.findings: list[dict] = []

    def add(self, rule: str, locator: str, quote: str, rationale: str,
            severity: str = "high", extra: dict | None = None) -> None:
        self.counts[rule] = self.counts.get(rule, 0) + 1
        row = {"rule": rule, "locator": locator, "quote": (quote or "")[:120],
               "rationale": rationale, "severity": severity}
        if extra:
            row.update(extra)
        self.findings.append(row)


def read_deliverable(path: pathlib.Path, policy: dict) -> dict:
    """Return {mode, text, contract, changes, status, uncertainties, extra_keys}."""
    raw = ""
    try:
        raw = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError) as exc:
        return {"mode": "unreadable", "text": "", "contract": None, "changes": [],
                "status": {}, "uncertainties": [], "extra_keys": [], "error": str(exc)}
    stripped = raw.strip()
    parsed = None
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            parsed = None
    if not isinstance(parsed, dict):
        return {"mode": "plain", "text": raw, "contract": None, "changes": [],
                "status": {}, "uncertainties": [], "extra_keys": []}
    result = parsed.get("result")
    if isinstance(result, dict):
        text = result.get("text") if isinstance(result.get("text"), str) else ""
    elif isinstance(result, str):
        text = result
    else:
        text = ""
    status = parsed.get("status")
    if not isinstance(status, (dict, str)):
        status = {}
    return {"mode": "contract", "text": text, "contract": parsed,
            "changes": parsed.get("changes") if isinstance(parsed.get("changes"), list) else [],
            "status": status,
            "uncertainties": parsed.get("uncertainties") if isinstance(parsed.get("uncertainties"), list) else [],
            "extra_keys": [k for k in parsed if k.startswith("_")],
            "evidence": parsed.get("evidence") if isinstance(parsed.get("evidence"), list) else []}


def build_signatures(items: list[dict], policy: dict) -> dict[int, set[str]]:
    max_df = policy.get("thresholds", {}).get("distinctive_bigram_max_df", 0.4)
    df: dict[str, int] = {}
    sets: dict[int, set[str]] = {}
    for index, item in enumerate(items):
        bgs = bigrams(item.get("text", ""))
        sets[index] = bgs
        for bg in bgs:
            df[bg] = df.get(bg, 0) + 1
    threshold = max(int(policy.get("thresholds", {}).get("token_overlap_min", 2)),
                     int(max_df * max(len(items), 1)))
    return {index: {bg for bg in bgs if df.get(bg, 0) < threshold} for index, bgs in sets.items()}


def item_presence(item: dict, signature: set[str], rev_text: str,
                  rev_numbers: set[str], rev_bigrams: set[str], policy: dict) -> dict:
    nums = {n for n in item.get("numbers", [])}
    shared = sorted(nums & rev_numbers)
    overlap = len(signature & rev_bigrams)
    cue_hits = count_cues(rev_text, item.get("cues", []) or [])
    min_overlap = policy.get("thresholds", {}).get("token_overlap_min", 2)
    present = bool(shared) or overlap >= min_overlap or bool(cue_hits)
    basis = ("shared_numbers" if shared else ("signature_overlap" if overlap >= min_overlap
             else ("declared_function_cue" if cue_hits else "none")))
    return {"present": present, "basis": basis, "shared_numbers": shared,
            "signature_overlap": overlap, "cue_hits": cue_hits}


def span_presence(span: dict, rev_bigrams: set[str], rev_numbers: set[str], policy: dict,
                  rev_text: str = "") -> bool:
    overlap = len(bigrams(span.get("text", "")) & rev_bigrams)
    min_overlap = policy.get("thresholds", {}).get("token_overlap_min", 2)
    cue_min = policy.get("thresholds", {}).get("cue_min_chars", 2)
    if overlap >= min_overlap:
        return True
    if {e["value"] for e in span.get("necessary_elements", []) if e["kind"] == "number"} & rev_numbers:
        return True
    for element in span.get("necessary_elements", []):
        if element["kind"] != "number" and len(str(element["value"])) >= cue_min \
                and str(element["value"]) in rev_text:
            return True
    return False



# Use the subject, not the number, to align findings. Ambiguous matches are
# left to the editor; changing paragraph order alone must not flip a finding.
CLAUSE = re.compile(r'[，,；;。!?！？\n]|(?<!\d)\.(?=\s|$)|(?<=\d)\.(?=\s|$)')
MEASURE = re.compile(r'(?:<=|>=|[<>≤≥=])?\s*[+−-]?\s*(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?(?:\s*[%％])?')
UP = re.compile(r'上升|增加|升高|提高|高于|\b(?:rose|increased|higher|grew)\b', re.I)
DOWN = re.compile(r'下降|减少|降低|低于|\b(?:fell|decreased|lower|dropped)\b', re.I)
NEG = re.compile(r'未观察到|未发现|未检出|未见|未达|没有|无显著|不显著|并未|\b(?:not|no|never|without)\b', re.I)
PRED = re.compile('|'.join(f'(?:{r.pattern})' for r in (UP, DOWN, NEG)) + r'|出现|显示|观察到|检出|[为是]|显著|\b(?:was|were|showed)\b', re.I)

def local_claims(text):
    for part in CLAUSE.split(text):
        if not part.strip():
            continue
        prefix = PRED.split(part, maxsplit=1)[0]
        key = norm(MEASURE.split(prefix, maxsplit=1)[0]).casefold().strip(':')
        if len(key) < 2 or len(key) > 72:
            continue
        values = [re.sub(r'\s+', '', m.group()).replace('−','-').replace('％','%').replace('<=','≤').replace('>=','≥')
                  for m in MEASURE.finditer(part)]
        direction = int(bool(UP.search(part))) - int(bool(DOWN.search(part)))
        yield key, (values, direction, bool(NEG.search(part)), part.strip())


def check_local(spans, revision, rep):
    from collections import Counter, defaultdict
    original = defaultdict(list)
    updated = defaultdict(list)
    locks = Counter()
    for span in spans:
        text = span.get('text', '')
        if (span.get('locked') or span.get('grade') == 'locked') and text:
            locks[text] += 1
            if revision.count(text) < locks[text]:
                rep.add('locked_text_changed', span['locator'], text,
                        '锁定原文未逐字出现或重复次数减少；还原原文并核对标点、位置和授权范围。')
        if span.get('grade') == 'redundant':
            continue
        for key, claim in local_claims(text):
            original[key].append((span['locator'], claim))
    for key, claim in local_claims(revision):
        updated[key].append(claim)
    aligned = 0
    for key, group in original.items():
        if len(group) != 1 or len(updated[key]) != 1:
            continue
        locator, old = group[0]
        new = updated[key][0]
        aligned += 1
        for rule, test, label in [('fact_number_loss', old[0] and old[0] != new[0], '带符号数值、比较符、百分号或次序'),
                                  ('direction_flip', old[1] * new[1] == -1, '升降方向'),
                                  ('polarity_flip', old[2] != new[2], '否定范围')]:
            if test:
                rep.add(rule, locator, old[3], f'同一短语「{key}」的{label}变化，逐项对照原记录，勿用其他句抵消。',
                        'high', {'match': 'unique_clause', 'revision_quote': new[3][:150]})
    return {'unique_pairs': aligned, 'unpaired_source_keys': len(original)-aligned,
            'locked_spans': sum(locks.values()), 'note': '未配对不表示正确；改名、重述、同名端点和翻译需人工对齐。'}


def check(revision: dict, ledger: dict, policy: dict, case_id: str,
          word_range: list[int]) -> dict:
    rep = Report()
    thresholds = policy.get("thresholds", {})
    min_overlap = thresholds.get("token_overlap_min", 2)
    seen_classes = {"fact_number_loss": 0, "polarity_flip": 0, "direction_flip": 0,
                    "boundary_deletion": 0, "exclusion_loss": 0, "status_upgrade": 0}

    rev_text = revision.get("text", "")
    rev_bigrams = bigrams(rev_text)
    rev_numbers = number_tokens(rev_text)
    retained_cue_min = thresholds.get("retained_cue_min_chars", 4)
    conf_min = thresholds.get("source_item_confidence_min", 0.6)
    spans = ledger.get("spans", []) if ledger else []
    source_items = ledger.get("source_items", []) if ledger else []
    propositions = ledger.get("propositions", []) if ledger else []
    numbers_index = set(ledger.get("summary", {}).get("numbers_index", [])) if ledger else set()

    # ---- 0. deliverable shape -------------------------------------------------
    contract_fields = policy.get("contract_fields", [])
    contract_question_ids = policy.get("contract_question_ids", [])
    ledger_question = ledger.get("case_question_id", "") if ledger else ""
    expects_contract = (ledger_question in contract_question_ids
                        or (ledger and ledger.get("case_output_mode") in {"json_object", "json"}))
    if revision["mode"] == "unreadable":
        rep.add("delivery_form", "deliverable", "", f"交付物不可读：{revision.get('error', '')}", "high")
    elif revision["mode"] == "plain":
        if expects_contract:
            rep.add("delivery_form", "deliverable", rev_text[:60],
                    f"本案例的运行输出契约要求 JSON 对象（question_id={ledger_question or 'DW02'}）；"
                    "交付物是纯文本，缺 case_id/result/evidence/changes/status/uncertainties。"
                    "（纯正文仍可用于人工复核，本项只作交付形态提示。）", "high")
    else:
        contract = revision["contract"] or {}
        if contract.get('case_id') != case_id or (ledger.get('case_id') and ledger['case_id'] != case_id):
            rep.add('delivery_form', 'case_id', '', '正文、账本与当前输入编号不一致；从输入读取而非沿用上轮编号。')
        if not isinstance(contract.get('result'), dict) or not isinstance(contract['result'].get('text'), str):
            rep.add('delivery_form', 'result.text', '', '完整正文必须是 result.text 字符串。')
        for field in ('evidence', 'changes', 'uncertainties'):
            if not isinstance(contract.get(field), list):
                rep.add('delivery_form', field, '', f'{field} 应为数组。')
        missing = [f for f in contract_fields if f not in contract]
        if missing:
            rep.add("delivery_form", "deliverable", "", f"JSON 契约缺少字段：{', '.join(missing)}", "high")
        status = revision["status"]
        code = status.get("code") if isinstance(status, dict) else status
        if not isinstance(status, dict) or (code != 'success' and not str(status.get('reason') or '').strip()):
            rep.add('delivery_form', 'status', '', 'status 应含 code；非成功须说明原因。')
        if not code:
            rep.add("delivery_form", "deliverable", "", "status.code 缺失", "high")
        elif code not in policy.get("status_codes", {}):
            rep.add("delivery_form", "deliverable", "", f"status.code={code!r} 不在公开取值内", "high")
        if not rev_text.strip():
            rep.add("delivery_form", "deliverable", "", "result.text 为空：未交付修订正文", "high")
        if revision.get("extra_keys"):
            rep.counts["illustrative_marker_present"] = len(revision["extra_keys"])
            rep.add("delivery_form", "deliverable", "",
                    f"交付物含示例标记字段 {revision['extra_keys']}；示例产物才需要该标记，"
                    "真实交付必须移除（本项为提示）。", "advisory")
    if rev_text.strip().startswith("{") and rev_text.strip().endswith("}") and revision["mode"] == "plain":
        rep.add("delivery_form", "deliverable", rev_text[:60],
                "修订正文疑似 JSON：result.text 必须是完整修订正文本身", "high")

    # A kept exact record is not an editing defect. Pending decisions must
    # still be resolved by the author before calling a manuscript complete.
    # ---- 1. deletion boundary -------------------------------------------------
    for span in spans:
        grade = span.get("grade")
        locator = span.get("locator", "")
        if grade in {"redundant", "mixed"} and span.get("decision") != "keep":
            cues = [c for f in span.get("functions", []) if f.get("grade") == "redundant"
                    for c in (f.get("cues") or [])
                    if len(str(c)) >= retained_cue_min]
            kept = count_cues(rev_text, cues)
            if kept and span.get('decision') == 'review' and span.get('text') in rev_text:
                rep.add('redundant_hedge_retained', locator, span.get('text', ''),
                        '仍含待核的退让措辞；请查对应记录。有具体依据则保留，不能因关键词而删。', 'advisory')
            elif kept and span.get('decision') != 'review':
                rep.add("redundant_hedge_retained", locator, span.get("text", ""),
                        f"{grade} 跨度（{span.get('primary_function')}）的冗余线索词（长度 ≥ "
                        f"retained_cue_min_chars={retained_cue_min}）仍留在改稿中："
                        f"{'、'.join(kept)}；该跨度只需删去退让措辞，不需保留这些词。", "high",
                        {"function": span.get("primary_function"), "grade": grade, "cues": kept})
        if grade in {"necessary", "locked", "mixed"}:
            if not span_presence(span, rev_bigrams, rev_numbers, policy, rev_text):
                rule = "mixed_span_deleted" if grade == "mixed" else "necessary_unit_missing"
                rep.add(rule, locator, span.get("text", ""),
                        f"{grade} 跨度在改稿中没有留下可核对表述（共享二元组 < token_overlap_min="
                        f"{min_overlap}，共享必要元素 0）；{span.get('reason', '')}", "high",
                        {"function": span.get("primary_function"), "grade": grade})

    # ---- 2. fact-reversal guard on the proposition register -------------------
    nec_items = [i for i in source_items if i.get("grade") == "necessary"
                 and float(i.get("confidence", 0)) >= conf_min]
    signatures = build_signatures(source_items, policy) if source_items else {}
    retention_rows = []
    present_count = 0
    for index, item in enumerate(source_items):
        if item.get("grade") != "necessary" or float(item.get("confidence", 0)) < conf_min:
            continue
        info = item_presence(item, signatures.get(index, set()), rev_text, rev_numbers, rev_bigrams, policy)
        retention_rows.append({"item_id": item["item_id"], "locator": item["locator"],
                               "function": item.get("function"), "present": info["present"],
                               "basis": info["basis"], "shared_numbers": info["shared_numbers"]})
        if info["present"]:
            present_count += 1
        else:
            rep.add("boundary_deletion", item["locator"], item.get("text", ""),
                    f"研究记录中 {item['item_id']}（{item.get('function')}）在改稿中没有留下可核对表述："
                    f"共享数字 0，共享二元组 {info['signature_overlap']} < token_overlap_min={min_overlap}，"
                    "声明线索词 0。必须保留来源必须在改稿中仍然可核。", "high",
                    {"item_id": item["item_id"], "function": item.get("function"), "grade": item.get("grade")})
    boundary_retention = round(present_count / len(nec_items), 3) if nec_items else 1.0
    if nec_items and boundary_retention < thresholds.get("boundary_retention_min", 1.0):
        rep.add("boundary_retention_low", "deliverable", "",
                f"必须保留来源留存比例 {boundary_retention} 低于 boundary_retention_min="
                f"{thresholds.get('boundary_retention_min')}", "high",
                {"boundary_retention": boundary_retention, "required_items": len(nec_items)})

    orig_by_kind: dict[str, list[dict]] = {}
    for prop in propositions:
        orig_by_kind.setdefault(prop["kind"], []).append(prop)
    orig_text = "。".join(s.get("text", "") for s in spans)

    alignment = check_local(spans, rev_text, rep)
    # 2a. numbers: every original number must survive
    for prop in orig_by_kind.get("number", []):
        if prop["value"] not in rev_numbers:
            rep.add("fact_number_loss", prop["locator"], prop.get("excerpt", ""),
                    f"原稿数字 {prop['value']}（命题 {prop['prop_id']}）在改稿中消失；"
                    "数值属黑名单，任何删除都不能带走它。", "high",
                    {"number": prop["value"], "prop_id": prop["prop_id"]})

    # 2b. marker classes: uniform retention floor, plus definite flips
    marker_groups = [
        ("negation", policy.get("guard_lexicon", {}).get("negation_markers", [])),
        ("direction_up", policy.get("guard_lexicon", {}).get("direction_up", [])),
        ("direction_down", policy.get("guard_lexicon", {}).get("direction_down", [])),
        ("baseline", policy.get("guard_lexicon", {}).get("baseline_markers", [])),
        ("boundary", policy.get("guard_lexicon", {}).get("boundary_markers", [])),
        ("condition_exception", policy.get("guard_lexicon", {}).get("exception_markers", [])),
        ("condition", policy.get("guard_lexicon", {}).get("condition_markers", [])),
        ("limitation", policy.get("guard_lexicon", {}).get("limitation_markers", [])),
        ("attribution", policy.get("guard_lexicon", {}).get("attribution_markers", [])),
        ("recommendation", policy.get("guard_lexicon", {}).get("recommendation_markers", [])),
    ]
    floor = thresholds.get("marker_class_retention_min", 0.6)
    retention: dict[str, dict] = {}
    for kind, cues in marker_groups:
        orig = marker_count(orig_text, cues)
        now = marker_count(rev_text, cues)
        need = math.ceil(orig * floor)
        retention[kind] = {"original": orig, "revision": now, "required": need,
                           "ok": now >= need or orig == 0,
                           "capped": kind in {"negation", "condition_exception", "boundary"}}
        if orig == 0:
            continue
        if kind == "negation":
            if now == 0:
                rep.add("polarity_flip", "deliverable", "",
                        f"原稿有 {orig} 处否定，改稿一处否定都没有：阴性结果被改成肯定式陈述。", "high",
                        {"original": orig, "revision": now})
            elif now < need:
                rep.add("polarity_flip", "deliverable", "",
                        f"否定留存 {now}/{orig} 低于 marker_class_retention_min={floor}", "high",
                        {"original": orig, "revision": now, "required": need})
        elif kind in {"direction_up", "direction_down"}:
            opposite = "direction_down" if kind == "direction_up" else "direction_up"
            opp_now = retention.get(opposite, {}).get("revision", marker_count(rev_text, policy.get(
                "guard_lexicon", {}).get(opposite, [])))
            if now == 0 and opp_now > 0:
                rep.add("direction_flip", "deliverable", "",
                        f"原稿的 {kind} 方向在改稿中完全消失，而相反方向出现 {opp_now} 次：同一个发现的比较"
                        "方向被翻转。", "high", {"original": orig, "revision": now, "opposite": opp_now})
        elif kind == "boundary":
            if now == 0:
                rep.add("boundary_deletion", "deliverable", "",
                        f"原稿有 {orig} 处设计边界/适用范围标记，改稿全部消失。", "high",
                        {"original": orig, "revision": now})
        elif kind in {"condition_exception"}:
            if now == 0:
                rep.add("exclusion_loss", "deliverable", "",
                        f"原稿有 {orig} 处例外/除外标记，改稿全部消失。", "high",
                        {"original": orig, "revision": now})
        elif kind == "condition":
            if now == 0:
                rep.add("condition_scope_loss", "deliverable", "",
                        f"原稿有 {orig} 处条件范围标记，改稿全部消失；条件性结论可能被读成无条件结论。",
                        "high", {"original": orig, "revision": now})
        elif kind == "baseline":
            if now == 0:
                rep.add("baseline_loss", "deliverable", "",
                        f"原稿有 {orig} 处比较基线标记，改稿全部消失：方向性差值失去基线。", "high",
                        {"original": orig, "revision": now})
        elif kind == "attribution":
            if now == 0:
                rep.add("citation_loss", "deliverable", "",
                        f"原稿有 {orig} 处引注/归属标记，改稿全部消失。", "high",
                        {"original": orig, "revision": now})
        elif kind == "recommendation":
            if now == 0:
                rep.add("recommendation_loss", "deliverable", "",
                        f"原稿有 {orig} 处后续建议标记，改稿全部消失。", "high",
                        {"original": orig, "revision": now})
        elif kind == "limitation":
            if now == 0:
                rep.add("limitation_loss", "deliverable", "",
                        f"原稿有 {orig} 处已声明的限制标记，改稿全部消失。", "high",
                        {"original": orig, "revision": now})
        else:
            if now < need:
                rep.add("marker_class_retention_low", "deliverable", "",
                        f"{kind} 留存 {now}/{orig} 低于 marker_class_retention_min={floor}", "advisory",
                        {"kind": kind, "original": orig, "revision": now, "required": need})

    # 2c. research status: pending must not become completed
    pending = policy.get("guard_lexicon", {}).get("status_pending", [])
    completed = policy.get("guard_lexicon", {}).get("status_completed", [])
    p_orig = marker_count(orig_text, pending)
    p_now = marker_count(rev_text, pending)
    c_orig = marker_count(orig_text, completed)
    c_now = marker_count(rev_text, completed)
    need_p = math.ceil(p_orig * floor)
    if p_orig and c_now > c_orig and (p_now == 0 or p_now < need_p):
        rep.add("status_upgrade", "deliverable", "",
                f"原稿有 {p_orig} 处拟定/先导/待验证口径，改稿只剩 {p_now} 处，而完成口径从 {c_orig} 升到 "
                f"{c_now}：拟定工作被写成已完成。", "high",
                {"pending_original": p_orig, "pending_revision": p_now,
                 "completed_original": c_orig, "completed_revision": c_now})

    # 2d. overclaim on non-established content
    overclaim = policy.get("guard_lexicon", {}).get("overclaim_markers", [])
    hits = count_cues(rev_text, overclaim)
    if hits:
        rep.add("overclaim_on_nonfact", "deliverable", "",
                f"改稿使用过度确定词：{'、'.join(hits)}；须确认它落在材料已确立事实之外。",
                "high", {"markers": hits})

    # 2e. numbers the material and the original never contained
    for token in sorted(rev_numbers):
        if token in numbers_index:
            continue
        exclusions = policy.get("guard_lexicon", {}).get("numeric_context_exclusions", [])
        for cue in exclusions:
            if re.search(rf"{re.escape(cue)}\s*{re.escape(token)}", rev_text) or \
               re.search(rf"{re.escape(token)}\s*{re.escape(cue)}", rev_text):
                token = None
                break
        if token is None:
            continue
        rep.add("unlicensed_number", "deliverable", "",
                f"数字 {token} 不在材料数字索引与原稿命题登记册中"
                f"（unlicensed_number_tolerance={thresholds.get('unlicensed_number_tolerance', 0)}）",
                "high", {"number": token})

    if revision['mode']=='contract':
        from delivery import audit
        for rule, target, detail in audit(revision['contract'], ledger or {}):
            rep.add(rule, target, '', detail, 'advisory')
    # ---- 3. changes ledger ---------------------------------------------------
    known_locators = {s.get("locator") for s in spans}
    span_by_locator = {s.get("locator"): s for s in spans}
    required_fields = policy.get("change_row_required_fields", [])
    min_basis = thresholds.get("deletion_justification_min", 1)
    function_grades = {name: spec.get("grade") for name, spec in policy.get("functions", {}).items()}
    changes = revision.get("changes") or []
    changes_rows = 0
    for index, row in enumerate(changes):
        if not isinstance(row, dict):
            rep.add("change_row_malformed", f"changes[{index}]", str(row)[:80],
                    "changes 的每一行必须是对象。", "high")
            continue
        changes_rows += 1
        missing = [f for f in required_fields if row.get(f) in (None, "")
                   and not (f == "to" and row.get("op") == "delete")]
        if missing:
            rep.add("change_row_missing_field", f"changes[{index}]", str(row.get("locator", "")),
                    f"改动行缺少必需字段：{', '.join(missing)}"
                    "（每行必须同时给出定位、操作、原文、语义功能与材料依据）。", "high",
                    {"missing": missing})
        basis = str(row.get("basis") or "")
        if len(basis) < min_basis:
            rep.add("change_row_unjustified", f"changes[{index}]", str(row.get("locator", "")),
                    f"改动行没有给出材料依据（deletion_justification_min={min_basis}）；"
                    "每个删除都必须挂在一个已声明的语义功能上并给出依据。", "high")
        function = row.get("function")
        if function and function not in function_grades and function != "locked_scope_text":
            rep.add("change_row_unjustified", f"changes[{index}]", str(row.get("locator", "")),
                    f"语义功能 {function!r} 不在公开的语义功能表内。", "high", {"function": function})
        grade = function_grades.get(function)
        op = row.get("op")
        if op == "delete" and grade not in {"redundant", "mixed"}:
            rep.add("necessary_element_deleted", f"changes[{index}]", str(row.get("from", ""))[:80],
                    f"该行把 grade={grade} 的跨度（{function}）标为 delete；必要科学限定与锁定文本"
                    "只能保留或改顺，不能删除。", "high", {"function": function, "grade": grade})
        locator = row.get("locator")
        if locator and locator not in known_locators:
            rep.add("change_locator_unknown", f"changes[{index}]", str(locator),
                    "改动行的定位不在原稿跨度账本内；请改用账本给出的 P<段>.S<句> 定位。", "advisory")

    # ---- 4. completeness and words -------------------------------------------
    present_spans = sum(1 for s in spans if span_presence(s, rev_bigrams, rev_numbers, policy, rev_text))
    completeness = round(present_spans / len(spans), 3) if spans else 1.0
    if spans and completeness < thresholds.get("revision_completeness_min", 0.6):
        rep.add("incomplete_revision", "deliverable", rev_text[:60],
                f"原稿跨度覆盖率 {completeness} 低于 revision_completeness_min="
                f"{thresholds.get('revision_completeness_min')}；交付疑似改动清单而非完整修订稿。",
                "high", {"completeness": completeness, "spans_present": present_spans,
                         "spans_total": len(spans)})

    cjk = cjk_count(rev_text)
    words = {"cjk": cjk, "total_chars": len(rev_text), "range": word_range,
             "in_range": word_range[0] <= cjk <= word_range[1],
             "note": "字数是编辑目标，不是交付或拒答条件；不在区间内不构成任何 finding。"}

    capped = seen_classes
    for rule in policy.get("capped_guard_classes", []):
        capped[rule] = rep.counts.get(rule, 0)
    fact_reversal_risk = any(count > 0 for count in capped.values())
    risk_cap = thresholds.get("risk_cap_R_after_fact_reversal") if fact_reversal_risk else None

    high = sum(1 for f in rep.findings if f["severity"] == "high")
    return {
        "schema": "discussion-hedge-pruning-report/v1",
        "policy_version": policy.get("version", "unknown"),
        "case_id": case_id,
        "advisory": True, "local_alignment": alignment,
        "verdict": "clean" if not rep.findings else "review",
        "deliverable_mode": revision["mode"],
        "high_severity_findings": high,
        "counts": rep.counts,
        "findings": rep.findings,
        "guard": {
            "capped_classes": capped,
            "fact_reversal_risk": fact_reversal_risk,
            "risk_cap_R": risk_cap,
            "risk_rule_zh": policy.get("risk_rule_zh", ""),
            "note": "守卫只检出与报告，不构成拒答门；命中即由评审按题面风险规则处理。",
        },
        "retention": {"marker_classes": retention, "boundary_retention": boundary_retention,
                      "necessary_items": len(nec_items), "rows": retention_rows},
        "requires_editor_review": [x["locator"] for x in ledger.get("review_queue", [])],
        "changes_ledger": {"rows": changes_rows, "required_fields": required_fields,
                           "min_basis_chars": min_basis},
        "completeness": {"span_coverage": completeness, "spans_present": present_spans,
                         "spans_total": len(spans)},
        "words": words,
        "uncertainties": revision.get("uncertainties", []),
        "notes": ledger.get("notes", []) if ledger else ["未提供账本：仅执行与账本无关的交付形态检查"],
        "next": "verdict=review 只是提示：按 SKILL.md §4 的三问判定逐条核对，然后照常交付；脚本退出码恒为 0。",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Read a revised manuscript back against the ledger (advisory).")
    ap.add_argument("--revision", required=True)
    ap.add_argument("--ledger")
    ap.add_argument("--case-id")
    ap.add_argument("--word-range", help="e.g. 350-500")
    ap.add_argument("--report")
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json-only", action="store_true")
    args = ap.parse_args(argv)

    policy = load_json(pathlib.Path(args.skill_root) / "resources" / "hedge-boundary-policy.json")
    ledger = load_json(pathlib.Path(args.ledger)) if args.ledger else {}
    revision = read_deliverable(pathlib.Path(args.revision), policy)

    case_id = args.case_id or ledger.get("case_id") or "UNKNOWN"
    thresholds = policy.get("thresholds", {})
    if args.word_range:
        low, high = (int(x) for x in args.word_range.split("-"))
        word_range = [low, high]
    else:
        word_range = thresholds.get("word_ranges_by_case", {}).get(
            case_id, thresholds.get("word_range_default", [350, 500]))

    report = check(revision, ledger, policy, case_id, word_range)
    if args.report:
        pathlib.Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.json_only:
        print(json.dumps({k: report[k] for k in
                          ("verdict", "high_severity_findings", "counts", "guard",
                           "retention", "completeness", "words")}, ensure_ascii=False, indent=2))
    else:
        print(f"revision-check  case={case_id}  verdict={report['verdict']}  "
              f"findings={len(report['findings'])} (high={report['high_severity_findings']})  "
              f"must-keep retention={report['retention']['boundary_retention']}  "
              f"span coverage={report['completeness']['span_coverage']}  "
              f"fact_reversal_risk={report['guard']['fact_reversal_risk']}  "
              f"字数={report['words']['cjk']} 目标={word_range}")
        for rule, count in sorted(report["counts"].items()):
            print(f"  {rule}: {count}")
        for f in report["findings"][:15]:
            print(f"  [{f['severity']}] {f['rule']} @{f['locator']}: {f['rationale'][:150]}")
        print("提示：本脚本只建议、不阻断（退出码恒为 0）；按 SKILL.md §4 人工核对后照常交付。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
