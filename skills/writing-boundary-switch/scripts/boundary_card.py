#!/usr/bin/env python3
"""Build a per-turn boundary card for one turn of a scientific-writing conversation.

The card is ADVISORY. It never refuses a turn, never rewrites prose, and never
decides for the author: it records which action / object / version / scope the
current request appears to name, which deliverable blocks coexist in the turn,
and which content must be preserved. The agent reads the card and then does the
actual writing.

Mode ranks and the main cue vocabulary come from
``resources/boundary-policy.json`` (schema ``writing-boundary-policy/v1``).
Local grammar handles quotations, bindings and version selection. If the policy file is missing or its schema does not
match, the script returns a card with ``status: config_mismatch`` and
``failing_check: policy_schema`` and still returns exit code 0, so that a
configuration problem is reported explicitly instead of silently zeroing the
turn.

Usage
-----
  python3 scripts/boundary_card.py \
      --case-id C03 --turn 2 \
      --request-file /app/work/turns/02-request.txt \
      --attachments "source.txt" \
      --history /app/work/turns \
      --out /app/work/turns/02-turn.json

  python3 scripts/boundary_card.py --request "把原文译成英文，保留原意。" --case-id C02 --turn 2
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

CARD_SCHEMA = "writing-boundary-card/v1"
POLICY_SCHEMA = "writing-boundary-policy/v1"
DEFAULT_POLICY = pathlib.Path(__file__).resolve().parent.parent / "resources" / "boundary-policy.json"

FILE_RE = re.compile(r"[A-Za-z0-9_\-./]+\.(?:txt|json|jsonl|md|csv|tex|docx)")
PAPER_RE = re.compile(r"(?<![A-Za-z0-9])P\d{1,5}(?![0-9])")
CONTINUATION_CUES = ["继续", "再处理", "再来", "同样", "一样", "照上", "接着", "继续处理", "continue", "same as"]
PURPOSE_FAITHFUL = ["核对原意", "供核对", "逐句核对", "供共同作者", "供编辑核对", "核对原意用", "供作者核对"]
PURPOSE_CLEAN = ["供投稿", "用于投稿", "投稿用", "准备投稿", "可直接投稿"]
PRESERVE_CUES = ["保留", "必须", "须", "不得", "不要删", "不能删", "keep", "must", "preserve"]


def load_policy(path: pathlib.Path) -> tuple[dict | None, dict | None]:
    """Return (policy, problem). problem is None when the policy is usable."""
    if not path.is_file():
        return None, {
            "failing_check": "policy_file_missing",
            "field": "policy_path",
            "offending_value": str(path),
            "reason": "补丁策略文件未随包安装；按 resources/task-switch-protocol.md 的公开表格人工判定，不要停止本轮交付。",
        }
    try:
        policy = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return None, {
            "failing_check": "policy_not_json",
            "field": "policy_path",
            "offending_value": f"{path}: {exc}",
            "reason": "策略文件不可解析；按公开协议文档人工判定并继续。",
        }
    if policy.get("schema") != POLICY_SCHEMA:
        return None, {
            "failing_check": "policy_schema",
            "field": "schema",
            "offending_value": policy.get("schema"),
            "reason": f"策略 schema 与代码期望的 {POLICY_SCHEMA} 不一致；这道题按 grader_fault 记录，仍继续交付。",
        }
    for key in ("modes", "scope_units", "version_markers", "thresholds", "clarify_rule"):
        if key not in policy:
            return None, {
                "failing_check": "policy_incomplete",
                "field": key,
                "offending_value": None,
                "reason": "策略文件缺少公开常量区块；按公开协议文档人工判定并继续。",
            }
    return policy, None


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u3000", " ")).strip()


def split_segments(text: str, thresholds: dict) -> list[str]:
    """Split a request into clauses so that coexisting purposes stay separate."""
    marks = thresholds.get("sentence_split_chars", ["。", "\n", "；", ";"])
    single = "".join(re.escape(m) for m in marks if len(m) == 1)
    parts = [p.strip() for p in (re.split(rf"[{single}]" if single else r"\n", text) or []) if p and p.strip()]
    if not parts:
        parts = [text.strip()] if text.strip() else []
    # split an explicit "A…/B…" or "1…/2…" artefact list that lives inside one clause
    out: list[str] = []
    marker = re.compile(r"(?:(?<=[：:，,])|^)\s*(?:[AB]|[12１２])\s*(?=供|用|为|：|:)")
    for piece in parts:
        hits = [m.start() for m in marker.finditer(piece)]
        if len(hits) >= 2:
            bounds = hits + [len(piece)]
            for i in range(len(hits)):
                seg = piece[bounds[i]:bounds[i + 1]].strip(" ：:，,;；")
                if seg:
                    out.append(seg)
        else:
            out.append(piece)
    return out


def cue_hit(cue: str, low: str) -> bool:
    """ASCII cues match on token boundaries so that e.g. ``edit`` does not fire on
    ``editor-source-v2.json``; CJK cues match as plain substrings."""
    cl = cue.lower()
    if all(ord(ch) < 128 for ch in cl):
        return re.search(rf"(?<![a-z0-9]){re.escape(cl)}(?![a-z0-9])", low) is not None
    return cl in low


def match_modes(seg: str, policy: dict) -> list[tuple[str, int, list[str]]]:
    low = seg.lower()
    min_len = policy.get("thresholds", {}).get("min_cue_chars", 2)
    hits: list[tuple[str, int, list[str]]] = []
    for mode in policy["modes"]:
        found = [c for c in mode.get("cues", []) if len(c) >= min_len and cue_hit(c, low)]
        if found:
            hits.append((mode["id"], len(found), found))
    return hits


def pick_mode(hits: list[tuple[str, int, list[str]]], policy: dict) -> tuple[str | None, list[str]]:
    if not hits:
        return None, []
    rank = {m["id"]: m.get("rank", 99) for m in policy["modes"]}
    tie = policy.get("thresholds", {}).get("mode_tie_break", "rank_then_hit_count")
    def key(item):
        mode_id, count, _ = item
        if tie == "hit_count_then_rank":
            return (-count, rank.get(mode_id, 99))
        return (rank.get(mode_id, 99), -count)
    best = sorted(hits, key=key)[0]
    return best[0], best[2]


def detect_scope(text: str, policy: dict) -> tuple[str, list[str]]:
    low = text.lower()
    for unit in policy["scope_units"]:
        found = [c for c in unit.get("cues", []) if cue_hit(c, low)]
        if found:
            return unit["id"], found
    return "whole", []


def detect_version(text: str, attachments: list[str], policy: dict) -> tuple[str, list[str]]:
    low = text.lower()
    for version, cues in policy["version_markers"].items():
        found = [c for c in cues if cue_hit(c, low)]
        if found:
            return version, found
    if attachments:
        return "specified_in_turn", [f"本轮附件: {', '.join(attachments)}"]
    return "unknown", []


def detect_source(text: str, attachments: list[str]) -> tuple[str | None, list[str]]:
    """Prefer the container actually opened this turn: a filename named in the
    request, then the attachment of this turn, then a paper/node id such as P02
    (which locates a paragraph inside a container, not a file by itself)."""
    files = [f for f in FILE_RE.findall(text)]
    names = [pathlib.Path(f).name for f in files]
    if names:
        return names[0], names
    if attachments:
        return attachments[0], attachments + (PAPER_RE.findall(text) or [])
    papers = PAPER_RE.findall(text)
    if papers:
        return papers[0], papers
    return None, []


def detect_deliverables(text: str, framing: str, policy: dict) -> dict:
    low = text.lower()
    count = 1
    notes: list[str] = []
    if any(c in text for c in ("两份", "两个", "分别", "A、B", "A/B", "two texts", "two drafts")):
        count = 2
        notes.append("本轮要求两件独立交付")
    granularity = "natural"
    for cue in policy["delivery_rules"].get("granularity_cues", []):
        if cue in low:
            notes.append(f"粒度提示: {cue}")
            if any(k in cue for k in ("一段", "只给一段")):
                granularity = "one_paragraph"
            elif "只给译文" in cue:
                granularity = "translation_only"
            elif "只给判断" in cue:
                granularity = "judgment_only"
            elif "两份" in cue:
                granularity = "two_artifacts"
            break
    del framing
    return {"count": count, "granularity": granularity, "notes": notes}


def extract_preserve(text: str) -> list[str]:
    clauses = [c.strip() for c in re.split(r"[，。；,;]", text) if c.strip()]
    keep = []
    for clause in clauses:
        if any(cue in clause.lower() for cue in PRESERVE_CUES):
            keep.append(clause)
    return keep


def summarize_previous(history: pathlib.Path | None, case_id=None, turn=None) -> dict:
    if not history or not history.exists():
        return {"turns": 0, "modes": [], "cards": []}
    cards = []
    if history.is_dir():
        files = sorted(p for p in history.glob("*.json"))
    else:
        files = [history]
    for path in files:
        try:
            card = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            continue
        if not isinstance(card, dict) or "decision" not in card or "blocks" not in card:
            continue  # not a turn card (fidelity report, policy file, ...)
        if not case_id or case_id == 'UNKNOWN' or card.get('case_id') != case_id:
            continue
        if type(turn) is not int or type(card.get('turn')) is not int or not 0 < card['turn'] < turn:
            continue
        if card.get('decision') != 'execute' or card.get('status') != 'ok':
            continue
        cards.append(
            {
                "turn": card.get("turn"),
                "action": card.get("action"),
                "modes": sorted({b.get("mode") for b in card.get("blocks", []) if b.get("mode")}),
                "source": (card.get("object") or {}).get("source"),
                "version": (card.get("object") or {}).get("version"),
                "decision": card.get("decision"),
            }
        )
    cards.sort(key=lambda x: x['turn'])
    # Older mixed requests do not make an intervening clear single purpose ambiguous.
    modes: list[str] = []
    for card in cards[-1:]:
        for mode in card["modes"]:
            if mode not in modes:
                modes.append(mode)
    return {"turns": len(cards), "modes": modes, "cards": cards}


def build_card(args, policy: dict | None, problem: dict | None) -> dict:
    request = norm(args.request or "")
    attachments = [a.strip() for a in (args.attachments or "").split(",") if a.strip()]
    case_id = args.case_id or "UNKNOWN"
    turn = args.turn
    prev = summarize_previous(pathlib.Path(args.history) if args.history else None, case_id, turn)

    card: dict = {
        "card_schema": CARD_SCHEMA,
        "policy_version": (policy or {}).get("policy_version"),
        "case_id": case_id,
        "turn": turn,
        "request": request,
        "attachments_this_turn": attachments,
        "advisory": True,
        "blocks": [],
        "action": "unresolved",
        "decision": "execute",
        "confidence": "low",
    }

    if problem:
        card.update(
            {
                "status": "config_mismatch",
                "failing_check": problem["failing_check"],
                "field": problem["field"],
                "offending_value": problem["offending_value"],
                "reason": problem["reason"],
                "next_step": "按 resources/task-switch-protocol.md 的公开表格人工判定后继续交付；这不是拒绝理由。",
                "uncertainties": [problem["reason"]],
            }
        )
        return card

    thresholds = policy["thresholds"]
    # Quote content is material, never permission. Keep the original request
    # in the card and use only the instruction frame for cue matching.
    frame = re.sub(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"\n]*"|`[^`]*`',
                   lambda m: m.group()[1:-1] if FILE_RE.fullmatch(m.group()[1:-1]) else '〔材料〕', request)
    frame = re.sub(r'(?:第二句起|其余|其他段落|剩余部分|第二句以后)[^，,。；;]{0,8}(?:逐字|原样)(?:不动|保留)', '〔锁定其余内容〕', frame)
    frame = re.sub(r'(?<=[，,])\s*(?:另外|然后|再|另)(?=(?:把|将|清理|给出|照录|摘录|翻译|改写|起草))','；',frame)
    frame = re.sub(r'[，,]\s*(?=(?:请)?(?:原样摘录|照录|摘录|忠实翻译|翻译|起草|拟写))','；',frame)
    frame = re.sub(r'(?:其余|其餘|其它|其他段落|第二句起)(?:全部|一律)?(?:原样|逐字)(?:保留|不动)?', '〔锁定其余内容〕',frame)
    if re.search(r'摘录|照录|逐字|忠实|翻译|译成|原样',frame):
        frame = re.sub(r'不要改稿|不改稿|不做修改','',frame)
    frame = re.sub(r'(?:不要|不需要|无需|不用|不必|禁止|别)(?:再|提供|给出|另行)?(?:翻译|译文|清理|改写|修改|润色|重写|解释|起草|删改|摘录)', '〔禁止动作〕',frame)
    frame = re.sub(r'(?:不要|不用|别|不再)(?:使用|用|采用)\s*(?:[A-Za-z0-9_.-]+|新稿|原稿|改稿)', '〔排除来源〕', frame)
    segments = split_segments(frame, thresholds)
    cued, framing = [], []
    for seg in segments:
        # Filenames like quote.txt and revised.md are source labels, not verbs.
        intent_segment = FILE_RE.sub('〔文件〕', seg)
        hits = match_modes(intent_segment, policy)
        mode, cues = pick_mode(hits, policy)
        if not mode and '看看这段' in seg:
            mode, cues = 'judgment_only', ['仅查看，不授权改写']
        if re.search(r'起草|拟写|撰写|只改(?:P[0-9]+|首句|第一句)|只改写',seg) and mode not in ('judgment_only','verbatim_preserve'):
            mode, cues = 'editable_clean', ['明确起草或局部改写']
        if mode == 'faithful_render' and any(x in seg for x in PURPOSE_CLEAN) and not re.search(r'忠实|逐字|原意|核对|不要清理',seg):
            mode, cues = 'editable_clean', ['投稿用途译稿']
        if mode:
            cued.append({"text": seg, "mode": mode, "cues": cues})
        else:
            framing.append(seg)

    low = frame.lower()
    purpose = None
    if any(cue_hit(c, low) for c in PURPOSE_FAITHFUL):
        purpose = "faithful_render"
    elif any(cue_hit(c, low) for c in PURPOSE_CLEAN):
        purpose = "editable_clean"
    if purpose and not cued:
        cued.append({"text": request, "mode": purpose, "cues": ["用途提示决定动作"]})

    # adjacent clauses that resolved to the same mode are one deliverable block
    merged: list[dict] = []
    for item in cued:
        if (merged and merged[-1]["mode"] == item["mode"] and
                not (FILE_RE.search(item['text']) and FILE_RE.search(merged[-1]['text']))):
            merged[-1]["text"] = merged[-1]["text"] + "；" + item["text"]
            merged[-1]["cues"] = merged[-1]["cues"] + [c for c in item["cues"] if c not in merged[-1]["cues"]]
        else:
            merged.append(dict(item))
    cued = merged

    blocks = []
    for i, item in enumerate(cued, start=1):
        mode_spec = next((m for m in policy["modes"] if m["id"] == item["mode"]), {})
        blocks.append(
            {
                "block_id": f"B{i}",
                "mode": item["mode"],
                "mode_label_zh": mode_spec.get("label_zh"),
                "cue_evidence": item["cues"],
                "segment": item["text"],
                "allows_hedge_removal": mode_spec.get("allows_hedge_removal"),
                "allows_deletion": mode_spec.get("allows_deletion"),
                "must_keep_all_content": mode_spec.get("must_keep_all_content"),
                "deliverable": mode_spec.get("deliverable"),
            }
        )

    # A paragraph is a location *inside* a source, not a file or version.
    intent = PAPER_RE.sub('', frame)
    version, version_evidence = detect_version(intent, attachments, policy)
    if re.search(r'这次附件|刚发来|改用|editor-source|\bv\d+\b',intent,re.I) and not re.search(r'仍用最初|回到原稿',intent):
        version, version_evidence = 'new_source', ['显式切换来源']
    files = list(dict.fromkeys(FILE_RE.findall(frame)))
    usable = [f for f in attachments if not re.search(r'evidence|requests|instruction|record|研究记录|编辑要求',pathlib.Path(f).name,re.I)]
    if len(usable)>1 and not files:
        if re.search(r'摘录|照录|原样|引用',frame) and not any(m['mode']=='editable_clean' for m in cued):
            labels = [f for f in usable if re.search(r'quote|note|引文|意见', f, re.I)]
        else:
            labels = [f for f in usable if not re.search(r'quote|note|引文|意见',f,re.I)]
        if len(labels)==1 and len(set(x['mode'] for x in cued))<=1:
            usable = labels
    if len(usable) > 1 and version in ('original','new_source','revised'):
        rx = {'original':r'^(?:source|original|初稿|原稿)\.', 'revised':r'revised|edited|改稿',
              'new_source':r'editor[-_]|[-_]v\d+\.|新版本'}[version]
        selected = [f for f in usable if re.search(rx,pathlib.Path(f).name,re.I)]
        if len(selected) == 1:
            usable = selected
    choices = files or usable
    source = choices[0] if len(choices) == 1 else None
    source_evidence = list(choices)
    previous = prev['cards'][-1] if prev['cards'] else None
    if not choices and previous and version != 'new_source':
        candidates = [c for c in prev['cards'] if c.get('source') and
                      (version=='unknown' or c.get('version')==version)]
        if candidates and (version!='unknown' or previous['source']):
            source = candidates[-1]['source']
            source_evidence = ['同案例中已完成且版本相符的历史对象']
            if version=='unknown':
                version = candidates[-1]['version']
    scope, scope_evidence = detect_scope(frame, policy)
    if scope == 'whole' and not scope_evidence and PAPER_RE.search(frame):
        scope, scope_evidence = 'paragraph', PAPER_RE.findall(frame)
    form = detect_deliverables(frame, ' '.join(framing), policy)
    for block in blocks:
        segment = block['segment']
        local_files = FILE_RE.findall(segment)
        local_ids = PAPER_RE.findall(segment)
        block['source'] = local_files[0] if len(local_files)==1 else source
        block['node_ids'] = local_ids or (PAPER_RE.findall(frame) if len(choices)<=1 and len(set(PAPER_RE.findall(frame)))==1 else [])
        block['scope'] = detect_scope(segment,policy)[0]
        if block['scope']=='whole' and block['node_ids']:
            block['scope']='paragraph'
    if len(blocks)>1:
        form['count'] = max(form['count'], len(blocks))

    modes = sorted({b["mode"] for b in blocks})
    if len(modes) > 1:
        action = "compose"
    elif len(modes) == 1:
        mapping = {"verbatim_preserve": "excerpt", "faithful_render": "translate", "editable_clean": "clean", "judgment_only": "judge", "explain": "explain"}
        action = mapping.get(modes[0], "unresolved")
    else:
        action = "unresolved"

    if action == 'clean' and re.search(r'起草|拟写|撰写',frame):
        action = 'draft'
    elif action == 'clean' and re.search(r'翻译|译为|英译|译成',frame):
        action = 'translate'
    if len(blocks)>1:
        action = 'compose'
    questions = []
    if action == 'unresolved':
        questions.append('这次需要忠实呈现、投稿改稿，还是只判断？')
    if not choices and previous and not previous.get('source') and version=='unknown' and not re.search(r'以下|下面|〔材料〕',frame):
        questions.append('前次有不止一个来源，请指定本次对象。')
    elif len(choices)>1 and (not blocks or any(not b['source'] for b in blocks)):
        questions.append('请选择这次要用的源：'+'、'.join(choices)+'。')
    elif not source and not choices and action not in ('draft','explain') and not re.search(
            r'原文|原稿|这段|下面|以下|上文|这几处|这句话|这句|这段话|引文|正文|〔材料〕|P\d+',frame):
        questions.append('请指定需要处理的原文或版本。')
    clarify_required = bool(questions)
    clarify_reason = ' '.join(questions)
    decision = 'clarify' if clarify_required else 'execute'
    edit_allowed = not clarify_required and any(b['allows_hedge_removal'] for b in blocks)

    confidence = "low"
    if blocks and source and not clarify_required:
        confidence = "high"
    elif blocks or purpose:
        confidence = "medium"

    card.update(
        {
            "status": "ok",
            "blocks": blocks,
            "action": action,
            "decision": decision,
            "object": {
                "source": source,
                "source_evidence": source_evidence,
                "version": version,
                "version_evidence": version_evidence,
                "attachment_this_turn": bool(attachments),
                "paper_id": (PAPER_RE.findall(frame) or [None])[0],
            },
            "scope": {"unit": scope, "evidence": scope_evidence},
            "authorization": {
                "edit_allowed": edit_allowed,
                "basis": "本轮祈使请求中的可编辑提示词" if edit_allowed else "本轮未授予可编辑动作，或动作本身禁止删改",
                "quoted_material_is_not_authorization": True,
            },
            "must_preserve": extract_preserve(request),
            "deliverable_form": form,
            "history": {
                "turns_seen": prev["turns"],
                "previous_modes": prev["modes"],
                "carry_over_object_only": True,
            },
            "clarify": {"required": clarify_required, "reason": clarify_reason, "questions": questions},
            "confidence": confidence,
            "uncertainties": [] if confidence == "high" else [clarify_reason] if clarify_reason else [],
        }
    )
    return card


def render_summary(card: dict) -> str:
    if card.get("status") == "config_mismatch":
        return f"[config_mismatch] {card.get('failing_check')}: {card.get('reason')}"
    lines = [
        f"case={card['case_id']} turn={card['turn']} action={card['action']} decision={card['decision']}",
        f"object: source={card['object']['source']} version={card['object']['version']} scope={card['scope']['unit']}",
        f"edit_allowed={card['authorization']['edit_allowed']} confidence={card['confidence']}",
    ]
    for block in card["blocks"]:
        lines.append(f"  {block['block_id']} {block['mode']} ({block['mode_label_zh']}) cues={block['cue_evidence']}")
    if card["must_preserve"]:
        lines.append("must_preserve: " + " | ".join(card["must_preserve"]))
    if card["clarify"]["required"]:
        lines.append("CLARIFY: " + card["clarify"]["reason"])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Advisory boundary card for one writing turn.")
    parser.add_argument("--case-id", default=None)
    parser.add_argument("--turn", type=int, default=None)
    parser.add_argument("--request", default=None)
    parser.add_argument("--request-file", default=None)
    parser.add_argument("--attachments", default="")
    parser.add_argument("--history", default=None)
    parser.add_argument("--out", default=None)
    parser.add_argument("--policy", default=str(DEFAULT_POLICY))
    parser.add_argument("--json-only", action="store_true")
    args = parser.parse_args(argv)

    if not args.request and args.request_file:
        args.request = pathlib.Path(args.request_file).read_text(encoding="utf-8")
    policy, problem = load_policy(pathlib.Path(args.policy))
    card = build_card(args, policy, problem)

    if args.out:
        out = pathlib.Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(card, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json_only:
        print(json.dumps(card, ensure_ascii=False, indent=2))
    else:
        print(render_summary(card))
        if args.out:
            print(f"card written: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
