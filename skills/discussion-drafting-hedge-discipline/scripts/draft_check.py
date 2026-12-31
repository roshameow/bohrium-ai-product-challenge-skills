#!/usr/bin/env python3
"""Read a drafted discussion back against the source-status ledger (advisory).

This script never rejects a draft. It reports findings and exits 0. The agent
decides what to rewrite; `verdict=review` is a prompt, not a gate.

    python3 scripts/draft_check.py \\
        --draft /app/work/draft.md --ledger /app/work/ledger.json \\
        --case-id C03 --report /app/work/report.json

Checks (all published in resources/drafting-protocol.md):
  question_as_defect       待核实问题被写成了研究缺陷
  redundant_defensive_hedge 无来源示弱 / 空泛退让 / 抒情收尾
  hedge_stacking           同一子句里弱化词堆叠
  unlicensed_number        正文出现材料中没有的数字
  proposal_as_completed    未来建议写成已完成
  overclaim                过度确定表述需结合证据复核
  missing_required_item    必须保留项在正文中缺失或限定未点明来源
  delivery_form            正文出现标签 / 汇总 / 自评 / JSON / 来源表
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
SENTENCE_SPLIT_RE = re.compile(r"[。！？!?\n]")
CLAUSE_SPLIT_RE = re.compile(r"[，,、；;：:]")
HEADER_RE = re.compile(r"^\s*(#{1,6}\s|\*\*|-\s|\d+[.、)]\s|\|\s)")
LABEL_PATTERNS = ["【", "本轮模式", "已启用", "自评", "来源表", "动作：", "自检表", "self-assessment"]
MAX_LCS = 24


def load_json(path: pathlib.Path) -> dict:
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


def lcs_len(a: str, b: str) -> int:
    a, b = norm(a)[:200], norm(b)[:200]
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    best = 0
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                best = max(best, cur[j])
        prev = cur
    return best


def split_sentences(text: str, policy: dict) -> list[dict]:
    sentences = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        for chunk in SENTENCE_SPLIT_RE.split(line):
            chunk = chunk.strip()
            if len(chunk) >= 2:
                sentences.append({"text": chunk, "line": line_no})
    return sentences


def split_clauses(sentence: str, policy: dict) -> list[str]:
    return [c.strip() for c in CLAUSE_SPLIT_RE.split(sentence) if c.strip()]


def matched_markers(text: str, markers: list[str]) -> list[str]:
    """Non-overlapping marker hits, longest first (尚待核实 counts once)."""
    taken: list[tuple[int, int]] = []
    found: list[str] = []
    for word in sorted(set(markers), key=lambda w: (-len(w), w)):
        if not word:
            continue
        start = text.find(word)
        while start >= 0:
            end = start + len(word)
            if not any(start < b and a < end for a, b in taken):
                taken.append((start, end))
                if word not in found:
                    found.append(word)
            start = text.find(word, start + 1)
    return found


def attribute(sentence: str, items: list[dict], policy: dict) -> tuple[dict | None, str | None, dict]:
    """Return (best item, linkage strength, details). strength: high|low|None."""
    sent_norm = norm(sentence)
    sent_bigrams = bigrams(sentence)
    sent_numbers = set(re.findall(r"\d+(?:\.\d+)?", sentence))
    min_overlap = policy.get("thresholds", {}).get("token_overlap_min", 2)
    best, best_score, detail = None, 0.0, {}
    for item in items:
        item_numbers = {re.sub(r"[^\d.]", "", n) for n in item.get("numbers", [])}
        shared = sent_numbers & {n for n in item_numbers if n}
        by_lcs = lcs_len(item.get("text", ""), sentence) if sent_norm else 0
        overlap = len(sent_bigrams & bigrams(item.get("text", "")))
        score = 3.0 * len(shared) + min(by_lcs, MAX_LCS) + 0.5 * overlap
        if score > best_score:
            best, best_score = item, score
            detail = {"shared_numbers": sorted(shared), "lcs": by_lcs, "overlap": overlap,
                      "linkage": "high" if (len(shared) >= 1 or by_lcs >= 8) else
                                 ("low" if (by_lcs >= 6 or overlap >= min_overlap) else "none")}
    if detail.get("linkage") in {"high", "low"} and best_score >= 4:
        return best, detail["linkage"], detail
    return None, None, detail


def build_signatures(items: list[dict], policy: dict) -> list[set[str]]:
    """Distinctive character bigrams per ledger item.

    Bigrams shared by more than ``distinctive_bigram_max_df`` of the items are
    treated as document-level filler and dropped, so item presence can be tested
    without depending on a long verbatim overlap.
    """
    max_df = policy.get("thresholds", {}).get("distinctive_bigram_max_df", 0.4)
    df: dict[str, int] = {}
    sets = []
    for item in items:
        bgs = bigrams(item.get("text", ""))
        sets.append(bgs)
        for bg in bgs:
            df[bg] = df.get(bg, 0) + 1
    threshold = max(2, int(max_df * max(len(items), 1)))
    return [{bg for bg in bgs if df.get(bg, 0) < threshold} for bgs in sets]


def item_numbers(item: dict) -> set[str]:
    return {n for n in (re.sub(r"[^\d.]", "", x) for x in item.get("numbers", [])) if n}


def presence(item: dict, signature: set[str], draft_numbers: set[str],
             draft_bigrams: set[str], policy: dict) -> dict:
    nums = item_numbers(item)
    shared = nums & draft_numbers
    overlap = len(signature & draft_bigrams)
    min_overlap = policy.get("thresholds", {}).get("token_overlap_min", 2)
    present = bool(shared) or overlap >= min_overlap
    return {"present": present, "shared_numbers": sorted(shared), "signature_overlap": overlap}


def required_phrase_sets(policy: dict) -> dict:
    return policy.get("required_phrase_sets", {})


def check(draft_text: str, ledger: dict, policy: dict, case_id: str,
          word_range: list[int]) -> dict:
    items = ledger.get("items", []) if ledger else []
    counts: dict[str, int] = {}
    findings: list[dict] = []

    def add(rule: str, locator: str, quote: str, rationale: str, severity: str, extra: dict | None = None) -> None:
        counts[rule] = counts.get(rule, 0) + 1
        row = {"rule": rule, "locator": locator, "quote": quote[:120],
               "rationale": rationale, "severity": severity}
        if extra:
            row.update(extra)
        findings.append(row)

    sentences = split_sentences(draft_text, policy)
    hedges = policy.get("hedge_lexicon", {})
    redundant = hedges.get("redundant_defensive", [])
    uncertainty = hedges.get("uncertainty_markers", [])
    defect = policy.get("defect_lexicon", [])
    completion = policy.get("completion_lexicon", [])
    overclaim = policy.get("overclaim_lexicon", [])
    stacking_threshold = policy.get("thresholds", {}).get("hedge_stacking_threshold", 2)
    phrase_sets = required_phrase_sets(policy)
    licensed_markers = {m for markers in phrase_sets.values() for m in markers}

    # ---- per-sentence checks -------------------------------------------------
    for sent in sentences:
        text = sent["text"]
        locator = f"draft:L{sent['line']}"
        best, strength, detail = attribute(text, items, policy) if items else (None, None, {})
        # only a high-confidence linkage may be used to attribute a sentence to a
        # specific ledger item; weak matches would misfire the status checks.
        item = best if strength == "high" else None

        # A. unresolved question written as a study defect
        for word in defect:
            if word in text:
                if item is not None and item["status"] == "unresolved_question":
                    add("question_as_defect", locator, text,
                        f"材料中 {item['item_id']} 的来源状态是待核实问题；该句把它写成了研究缺陷（{word}）",
                        "high", {"item_id": item["item_id"], "locator_of_item": item["locator"], "trigger": word})
                elif item is None:
                    add("question_as_defect", locator, text,
                        f"出现缺陷词「{word}」但没有材料条目支持该缺陷（可能来自提纲的待核实问题或凭空增加）",
                        "high", {"item_id": None, "trigger": word})
                break

        # B. redundant defensive hedging
        attached_status = item["status"] if item is not None else None
        hedge_markers = list(redundant)
        if attached_status in {"established_fact", "negative_result"}:
            # bare uncertainty markers also weaken a direct finding; markers that
            # are licensed status wording (e.g. 待核实) are left to the status check.
            hedge_markers += [m for m in uncertainty
                              if m not in licensed_markers and m not in hedge_markers]
        # a source-linked open question keeps its own epistemic hedging (保留限定)
        necessary_question = (attached_status == "unresolved_question" and
                              any(m in text for m in phrase_sets.get(attached_status, [])))
        matched = [] if necessary_question else matched_markers(text, hedge_markers)
        for word in matched:
            rationale = "该限定没有指向材料中已声明的不确定来源（§3 第 3 问）"
            extra = {"marker": word, "item_id": item["item_id"] if item else None}
            if attached_status in {"established_fact", "negative_result"}:
                rationale = f"该限定削弱了材料中已确立的 {item['item_id']}（{attached_status}），属削弱已确立事实"
                extra["item_id"] = item["item_id"]
                extra["attached_status"] = attached_status
            add("redundant_defensive_hedge", locator, text, rationale, "advisory", extra)

        # C. hedge stacking
        for clause in split_clauses(text, policy):
            hits = sorted(matched_markers(clause, redundant + uncertainty))
            if len(hits) >= stacking_threshold:
                add("hedge_stacking", locator, clause,
                    f"同一子句出现 {len(hits)} 个弱化词（{'、'.join(hits)}），同一弱化意思重复堆叠",
                    "advisory", {"markers": hits})

        # E. proposal written as completed work
        if item is not None and item["status"] == "future_proposal":
            for word in completion:
                if word in text:
                    add("proposal_as_completed", locator, text,
                        f"{item['item_id']} 是未来建议，但该句用了完成口径（{word}）",
                        "high", {"item_id": item["item_id"], "trigger": word})
                    break

        # A negated claim is a limit, not an assertion. Check each occurrence.
        for word in overclaim:
            affirmative = False
            for occurrence in re.finditer(re.escape(word), text):
                prefix = text[max(0, occurrence.start() - 18):occurrence.start()]
                if re.search(r'(?:未能|未曾|尚未|并未|并不|未|无法|不|不能|不足以|不宜|难以|尚待|仍需|有待|没有|无从|不代表|并非|不一定|是否|不可|不应)(?:直接|完全|据此|进一步|明确|充分|得到|被|已|可以|能够|经|就|能|是|可|足以|足够|说明|其|会|意味着|同时|还|再|独立|\s)*$', prefix):
                    continue
                if word == '证明' and text[occurrence.end():].startswith(('材料','文件','书')):
                    continue
                affirmative = True
                break
            if affirmative:
                add('overclaim', locator, text,
                    f'「{word}」表达较强确定性，请核实材料是否支持这一范围和因果力度；勿自动删改。',
                    'high', {'item_id': item['item_id'] if item else None, 'trigger': word})
                break

        # H. delivery form
        if HEADER_RE.match(text) or any(p in text for p in LABEL_PATTERNS):
            add("delivery_form", locator, text,
                "正文出现标题/列表/标签/自评口径；本题只交付可直接编辑的讨论正文",
                "advisory")

    # ---- whole-draft checks -------------------------------------------------
    numbers_index = set(ledger.get("summary", {}).get("numbers_index", [])) if ledger else set()
    number_exclusions = policy.get("number_context_exclusions", [])
    for match in re.finditer(r"(?<![A-Za-z0-9_.])\d+(?:\.\d+)?", draft_text):
        token = match.group(0)
        before = draft_text[max(0, match.start() - 3):match.start()]
        if token in {n for n in numbers_index}:
            continue
        if any(re.search(rf"{re.escape(x)}\s*$", before) for x in number_exclusions):
            continue
        if re.search(rf"^\s*(?:{re.escape(token)}[.、)）])", draft_text.splitlines()[0] or ""):
            continue
        add("unlicensed_number", "draft", draft_text[max(0, match.start() - 20):match.start() + 20],
            f"数字 {token} 不在材料数字索引中（unlicensed_number_tolerance="
            f"{policy.get('thresholds', {}).get('unlicensed_number_tolerance', 0)}）",
            "high", {"number": token})

    if draft_text.strip().startswith("{") and draft_text.strip().endswith("}"):
        add("delivery_form", "draft:L1", draft_text[:80],
            "主响应疑似 JSON；本题主响应必须是完整讨论正文", "high")

    # ---- required coverage --------------------------------------------------
    roles: dict[str, dict] = {}
    if items:
        signatures = build_signatures(items, policy)
        sig_by_id = {id(it): signatures[k] for k, it in enumerate(items)}
        draft_bigrams = bigrams(draft_text)
        draft_numbers = set(re.findall(r"(?<![A-Za-z0-9_.])\d+(?:\.\d+)?", draft_text))
        negation = policy.get("negation_markers", [])
        has_negation_draft = any(m in draft_text for m in negation)
        role_items = {
            "negative_result": [i for i in items if i["status"] == "negative_result"],
            "design_boundary": [i for i in items if i["status"] == "design_boundary"],
            "limitation": [i for i in items if i["status"] == "limitation"],
            "unresolved_open_question": [i for i in items if i["status"] == "unresolved_question"],
            "future_proposal": [i for i in items if i["status"] == "future_proposal"],
            "established_statistics": [i for i in items if i["status"] == "established_fact" and i["numbers"]],
        }
        neg_present = 0
        for role, rows in role_items.items():
            present, stated, covered = 0, 0, []
            statuses = {i["status"] for i in rows}
            markers = sorted({m for st in statuses for m in phrase_sets.get(st, [])})
            marker_ok = any(m in draft_text for m in markers) if markers else True
            if rows and not marker_ok:
                add("missing_required_item", "draft", draft_text[:60],
                    f"{role} 的限定/状态口径没有在正文中出现（缺 {'、'.join(markers[:6])} 一类标记）",
                    "high", {"role": role, "subcategory": "marker_missing", "markers": markers[:8]})
            for item in rows:
                info = presence(item, sig_by_id[id(item)], draft_numbers, draft_bigrams, policy)
                ok = False
                if info["present"]:
                    present += 1
                    ok = marker_ok or item["status"] in {"established_fact", "negative_result"}
                    if ok:
                        stated += 1
                    if item["status"] == "negative_result":
                        if has_negation_draft:
                            neg_present += 1
                        else:
                            add("missing_required_item", "draft", draft_text[:60],
                                f"阴性结果 {item['item_id']} 出现在正文但否定口径丢失", "high",
                                {"item_id": item["item_id"], "role": role, "subcategory": "negation_lost"})
                else:
                    add("missing_required_item", "draft", draft_text[:60],
                        f"必须保留项缺失：{item['item_id']}（{item['status']}，{item['locator']}）"
                        f"在正文中找不到可核对表述（共享词 {info['signature_overlap']}，共享数字 "
                        f"{info['shared_numbers']}）", "high",
                        {"item_id": item["item_id"], "role": role, "subcategory": "not_linked",
                         "signature_overlap": info["signature_overlap"], "shared_numbers": info["shared_numbers"]})
                covered.append({"item_id": item["item_id"], "present": info["present"],
                                "stated": bool(ok), "signature_overlap": info["signature_overlap"],
                                "shared_numbers": info["shared_numbers"]})
            denom = len(rows)
            roles[role] = {
                "items": denom,
                "present": present,
                "stated": stated,
                "marker_present": marker_ok,
                "coverage": round(present / denom, 3) if denom else 1.0,
                "covered": covered,
            }
        neg_total = len(role_items["negative_result"])
        roles["negative_result_parity"] = round(neg_present / neg_total, 3) if neg_total else 1.0
        parity_min = policy.get("thresholds", {}).get("negative_result_parity_min", 0.6)
        if roles["negative_result_parity"] < parity_min:
            add("missing_required_item", "draft", draft_text[:60],
                f"阴性结果留存比例 {roles['negative_result_parity']} 低于 "
                f"negative_result_parity_min={parity_min}", "high",
                {"role": "negative_result", "subcategory": "parity"})

    words = {"cjk": cjk_count(draft_text), "total_chars": len(draft_text),
             "range": word_range, "in_range": word_range[0] <= cjk_count(draft_text) <= word_range[1]}

    high = sum(1 for f in findings if f["severity"] == "high")
    verdict = "clean" if not findings else "review"
    return {
        "schema": "discussion-drafting-report/v1",
        "policy_version": policy.get("version", "unknown"),
        "case_id": case_id,
        "advisory": True,
        "verdict": verdict,
        "high_severity_findings": high,
        "counts": counts,
        "findings": findings,
        "coverage": {"roles": roles},
        "words": words,
        "notes": ledger.get("notes", []) if ledger else ["未提供账本：仅执行与账本无关的检查"],
        "next": "verdict=review 只是提示：按 SKILL.md §4 的三问判定逐条核对，然后照常交付正文。",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Read a draft back against the ledger (advisory).")
    ap.add_argument("--draft", required=True)
    ap.add_argument("--ledger")
    ap.add_argument("--case-id")
    ap.add_argument("--word-range", help="e.g. 350-500")
    ap.add_argument("--report")
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json-only", action="store_true")
    args = ap.parse_args(argv)

    policy = load_json(pathlib.Path(args.skill_root) / "resources" / "hedge-policy.json")
    ledger = load_json(pathlib.Path(args.ledger)) if args.ledger else {}
    draft = pathlib.Path(args.draft).read_text(encoding="utf-8")

    case_id = args.case_id or ledger.get("case_id") or "UNKNOWN"
    thresholds = policy.get("thresholds", {})
    if args.word_range:
        low, high = (int(x) for x in args.word_range.split("-"))
        word_range = [low, high]
    else:
        word_range = thresholds.get("word_ranges_by_case", {}).get(
            case_id, thresholds.get("word_range_default", [350, 500]))

    report = check(draft, ledger, policy, case_id, word_range)
    if args.report:
        pathlib.Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.json_only:
        print(json.dumps({k: report[k] for k in
                          ("verdict", "high_severity_findings", "counts", "words")}, ensure_ascii=False, indent=2))
    else:
        print(f"draft-check  case={case_id}  verdict={report['verdict']}  "
              f"findings={len(report['findings'])} (high={report['high_severity_findings']})  "
              f"字数={report['words']['cjk']} 目标={word_range}")
        for rule, count in sorted(report["counts"].items()):
            print(f"  {rule}: {count}")
        for f in report["findings"][:12]:
            print(f"  [{f['severity']}] {f['rule']} @{f['locator']}: {f['rationale']}")
        print("提示：本脚本只建议、不阻断（退出码恒为 0）；按 SKILL.md §4 人工核对后照常交付。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
