#!/usr/bin/env python3
"""Build a source-status ledger from a case's materials (advisory, never blocking).

Reads the case ``input.json``, resolves every declared material path relative to
``material_base``, and turns the material bytes into atomic ledger items with a
locator, the source text, a canonical source status, a licence, and the values
that must survive into the drafted discussion.

Exit code is always 0. Missing or unreadable materials are reported as notes, not
as failures: the agent then falls back to reading the material itself (SKILL.md
step 1) and states the gap in the body.

    python3 scripts/materials_ledger.py \\
        --case-json /app/work/case/input.json \\
        --out /app/work/ledger.json --markdown /app/work/ledger.md
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys

# Structural literals only. Every rule value, lexicon and threshold comes from
# resources/hedge-policy.json; nothing here hard-codes a published constant.
STATUS_DEFAULT = "background_attribution"
MAX_ITEM_CHARS = 600
NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_.])(?:"
    r"(?:\d+(?:\.\d+)?)\s*%|"
    r"(?:95|99|90)\s*%\s*(?:CI|置信区间)|"
    r"[pnN]\s*=\s*\d+(?:\.\d+)?|"
    r"\d+(?:\.\d+)?\s*(?:±|–|—|-|~)\s*\d+(?:\.\d+)?|"
    r"\d+(?:\.\d+)?)"
)
DECLARED_RE = re.compile(r"(?:（\s*(?P<paren>[^（）]{1,20})\s*）)|(?:\[\s*(?P<brack>[^\[\]]{1,20})\s*\])|(?P<kv>状态[:：]\s*[^\s，,。;；]{1,12})|(?P<en>status\s*[:=]\s*[^\s，,。;；]{1,12})")


def load_policy(skill_root: pathlib.Path) -> dict:
    path = skill_root / "resources" / "hedge-policy.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def next_id(case_id: str, counter: list[int]) -> str:
    counter[0] += 1
    return f"{case_id}-{counter[0]:03d}"


def normalize_num(raw: str) -> str:
    return re.sub(r"\s+", "", raw).replace("±", "").replace("–", "").replace("—", "")


SUB_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def extract_numbers(text: str) -> list[str]:
    """Return every numeric token, including the atomic numbers inside ranges/CIs,
    so a draft that cites 0.11 or 0.53 from '95% CI 0.11–0.53' is never flagged."""
    out: list[str] = []
    for match in NUMBER_RE.finditer(text or ""):
        token = normalize_num(match.group(0))
        for candidate in (token, *SUB_NUMBER_RE.findall(match.group(0))):
            if candidate and candidate not in out:
                out.append(candidate)
    return out


def declared_status(text: str, policy: dict) -> tuple[str | None, str | None]:
    table = policy.get("declared_status_map", {})
    for match in DECLARED_RE.finditer(text or ""):
        raw = next((g for g in match.groups() if g), "")
        raw = raw.strip()
        candidates = [k for k in table if k.lower() == raw.lower()]
        if candidates:
            return table[candidates[0]], raw
        for key, value in table.items():
            if re.search(rf"(?i)\b{re.escape(key)}\b", raw):
                return value, key
    return None, None


def infer_status(text: str, policy: dict) -> tuple[str, int]:
    keywords = policy.get("status_keywords", {})
    best = (STATUS_DEFAULT, 0)
    # precedence order: the first entry wins ties because it is visited first and
    # only strictly higher hit counts replace it.
    precedence = ["negative_result", "unresolved_question", "design_boundary", "limitation",
                  "future_proposal", "established_fact", "background_attribution"]
    for status in precedence:
        hits = 0
        for kw in keywords.get(status, []):
            if kw and kw in (text or ""):
                hits += 1
        if hits > best[1]:
            best = (status, hits)
    return best


def make_item(policy: dict, case_id: str, counter: list[int], material: str,
              locator: str, text: str, declared: str | None, declared_raw: str | None,
              hits: int) -> dict:
    if declared:
        status, source, confidence = declared, "declared", 1.0
    else:
        inferred, hits = infer_status(text, policy)
        status = inferred
        source = "inferred" if hits else "default"
        confidence = 0.6 if hits else 0.2
    spec = policy.get("statuses", {}).get(status, {})
    return {
        "item_id": next_id(case_id, counter),
        "material": material,
        "locator": locator,
        "text": text[:MAX_ITEM_CHARS],
        "declared_status": declared_raw,
        "status": status,
        "status_source": source,
        "confidence": confidence,
        "numbers": extract_numbers(text),
        "licence": {
            "allowed_zh": spec.get("licence_zh", ""),
            "forbidden_zh": spec.get("forbidden_zh", ""),
            "must_preserve_zh": spec.get("must_preserve_zh", ""),
        },
        "hedge": spec.get("hedge", "optional"),
    }


TEXT_KEYS = ("text", "note", "content", "record", "detail", "description", "summary", "claim", "item")
TEXT_KEYS_SKIP = ("id", "item_id", "case_id", "record_id", "key", "status", "type", "seq", "index", "name", "title")


STATUS_KEYS=('status','source_status','evidence_status','来源状态','状态')


def walk_json(node, pointer, out, declarations=None, inherited=()):
    """Bind explicit labels to the text records they govern, not sibling records."""
    def child(key):return pointer+'/'+str(key).replace('~','~0').replace('/','~1')
    if isinstance(node,dict):
        own=tuple(node[k].strip() for k in STATUS_KEYS if isinstance(node.get(k),str) and node[k].strip())
        labels=own or inherited
        text_keys=[k for k in TEXT_KEYS if isinstance(node.get(k),str) and node[k].strip()]
        if text_keys:
            for k in text_keys:
                ptr=child(k);out.append((ptr,node[k]))
                if declarations is not None:declarations[ptr]=labels
            # Preserve nested source records without turning metadata into claims.
            for k,value in node.items():
                if isinstance(value,(list,dict)) and k in ('records','items','children','evidence'):
                    walk_json(value,child(k),out,declarations,labels)
            return
        for k,value in node.items():
            if k not in STATUS_KEYS:walk_json(value,child(k),out,declarations,labels)
    elif isinstance(node,list):
        for i,value in enumerate(node):walk_json(value,child(i),out,declarations,inherited)
    elif node is not None and not isinstance(node,bool):
        if isinstance(node,str) and len(node)<=120 and pointer.rsplit('/',1)[-1] in TEXT_KEYS_SKIP:return
        out.append((pointer or '/',str(node)))
        if declarations is not None:declarations[pointer or '/']=inherited


def parse_json_material(path: pathlib.Path, rel: str, policy: dict, case_id: str,
                        counter: list[int], notes: list[str]) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        notes.append(f"{rel}: JSON 解析失败（{exc}）；请人工阅读该材料")
        return parse_text_material(path, rel, policy, case_id, counter, notes)
    leaves: list[tuple[str, str]] = []
    labels={}
    walk_json(data, "", leaves,labels)
    table={k.casefold():v for k,v in policy['declared_status_map'].items()}
    table.update({k.casefold():k for k in policy['statuses']})
    items = []
    for pointer, value in leaves:
        locator = f"{rel}#{pointer}"
        declared, raw = declared_status(value, policy)
        local = [(tag,table[tag.casefold()]) for tag in labels.get(pointer,()) if tag.casefold() in table]
        if local:
            choices={v for _,v in local}
            if declared:choices.add(declared)
            if len(choices)>1:
                declared='unresolved_question';raw=' / '.join(tag for tag,_ in local)+(' / '+raw if raw else '')
                notes.append(f'{locator}: 声明冲突（{raw}），暂列待核，勿写成观测结论。')
                item=make_item(policy,case_id,counter,rel,locator,value,declared,raw,0)
                item.update(status_source='conflicting_declarations',confidence=0.0);items.append(item);continue
            raw,declared=local[0]
        items.append(make_item(policy, case_id, counter, rel, locator, value, declared, raw, 0))
    if len(leaves) == 1 and isinstance(data, str):
        notes.append(f"{rel}: 整份材料是单个字符串，未做结构拆分")
    return items


HEADING_RE = re.compile(r"^\s*(#{1,6})\s*(.*)$")
BULLET_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)、]|\|)\s*")
SECTION_SEP_RE = re.compile(r"^\s*\|?[\s:\-|]*\|?\s*$")


def parse_text_material(path: pathlib.Path, rel: str, policy: dict, case_id: str,
                        counter: list[int], notes: list[str]) -> list[dict]:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        notes.append(f"{rel}: 非 UTF-8，无法解析；请人工阅读该材料")
        return []
    items: list[dict] = []
    section = ""
    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or SECTION_SEP_RE.match(stripped):
            continue
        heading = HEADING_RE.match(line)
        if heading:
            section = heading.group(2).strip()
            continue
        body = BULLET_RE.sub("", stripped).strip()
        if len(body) < 2:
            continue
        locator = f"{rel}:L{line_no}"
        declared, raw = declared_status(line, policy)
        item = make_item(policy, case_id, counter, rel, locator, body, declared, raw, 0)
        if section:
            item["section"] = section
        items.append(item)
    if not items:
        notes.append(f"{rel}: 未解析出条目（可能是不常见的材料格式）；请人工阅读")
    return items


def parse_material(path: pathlib.Path, rel: str, policy: dict, case_id: str,
                   counter: list[int], notes: list[str]) -> list[dict]:
    if not path.is_file():
        notes.append(f"{rel}: 材料文件缺失；不得据标题推断内容")
        return []
    suffix = path.suffix.lower()
    if suffix == ".json":
        return parse_json_material(path, rel, policy, case_id, counter, notes)
    return parse_text_material(path, rel, policy, case_id, counter, notes)


def resolve_material(base: pathlib.Path, declared: str) -> pathlib.Path:
    """Resolve a declared material path against material_base (the input.json dir)."""
    candidate = (base / declared).resolve()
    if candidate.is_file():
        return candidate
    # tolerant fallbacks: same name under base/materials, or basename under base
    name = pathlib.Path(declared).name
    for alt in (base / "materials" / name, base / name, base.parent / name):
        if alt.is_file():
            return alt.resolve()
    return candidate


def build(case_json: pathlib.Path, policy: dict, notes: list[str]) -> dict:
    try:
        case = json.loads(case_json.read_text(encoding="utf-8"))
    except Exception as exc:
        notes.append(f"{case_json}: 无法读取案例 input.json（{exc}）")
        case = {}
    case_id = str(case.get("case_id") or case_json.parent.name)
    base = case_json.parent
    declared = case.get("materials") or []
    if isinstance(declared, str):
        declared = [declared]
    counter = [0]
    material_reports = []
    items: list[dict] = []
    for rel in declared:
        path = resolve_material(base, rel)
        parsed = parse_material(path, rel, policy, case_id, counter, notes)
        try:
            resolved_rel = os.path.relpath(path, base)
        except ValueError:
            resolved_rel = path.name
        material_reports.append({
            "path": rel,
            "resolved": resolved_rel,
            "bytes": path.stat().st_size if path.is_file() else 0,
            "status": "read" if path.is_file() else "missing",
            "items": len(parsed),
        })
        items.extend(parsed)
    # sibling files that were not declared are surfaced, never silently parsed as facts
    for extra in sorted((base / "materials").glob("*")) if (base / "materials").is_dir() else []:
        if extra.is_file() and extra.name not in {pathlib.Path(d).name for d in declared}:
            notes.append(f"materials/{extra.name}: 存在于材料目录但未在 input.json 中声明")
    by_status: dict[str, int] = {}
    for item in items:
        by_status[item["status"]] = by_status.get(item["status"], 0) + 1
    numbers_index: list[str] = []
    for item in items:
        for number in item["numbers"]:
            if number not in numbers_index:
                numbers_index.append(number)
    return {
        "schema": "discussion-drafting-ledger/v1",
        "policy_version": policy.get("version", "unknown"),
        "policy_thresholds": policy.get("thresholds", {}),
        "case_id": case_id,
        "case_task": case.get("task", ""),
        "materials": material_reports,
        "items": items,
        "summary": {
            "items": len(items),
            "by_status": by_status,
            "numbers_index": numbers_index,
            "must_include_roles": policy.get("must_include_roles", {}),
        },
        "notes": notes,
    }


def to_markdown(ledger: dict) -> str:
    lines = [f"# 来源状态账本 — {ledger['case_id']}", ""]
    lines.append(f"策略版本：{ledger['policy_version']}；条目数：{ledger['summary']['items']}")
    lines.append("")
    lines.append("| 状态 | 条目数 |")
    lines.append("|---|---|")
    for status, count in sorted(ledger["summary"]["by_status"].items()):
        lines.append(f"| `{status}` | {count} |")
    lines.append("")
    for item in ledger["items"]:
        lines.append(f"## {item['item_id']} · `{item['status']}` ({item['status_source']})")
        lines.append(f"- 材料定位：`{item['locator']}`")
        lines.append(f"- 原文：{item['text']}")
        if item.get("declared_status"):
            lines.append(f"- 材料声明：{item['declared_status']}")
        lines.append(f"- 允许：{item['licence']['allowed_zh']}")
        lines.append(f"- 禁止：{item['licence']['forbidden_zh']}")
        lines.append(f"- 必须保留：{item['licence']['must_preserve_zh']}")
        if item["numbers"]:
            lines.append(f"- 数值：{', '.join(item['numbers'])}")
        lines.append("")
    if ledger["notes"]:
        lines.append("## 备注")
        for note in ledger["notes"]:
            lines.append(f"- {note}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build a source-status ledger (advisory).")
    ap.add_argument("--case-json", "--input-json", dest="case_json", required=True)
    ap.add_argument("--out", help="write ledger JSON here")
    ap.add_argument("--markdown", help="write a human-readable ledger here")
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json-only", action="store_true", help="print only the JSON summary")
    args = ap.parse_args(argv)

    policy = load_policy(pathlib.Path(args.skill_root))
    notes: list[str] = []
    if not policy:
        notes.append("hedge-policy.json 缺失或不可解析：按 SKILL.md 正文规则人工判定，照常交付。")
    ledger = build(pathlib.Path(args.case_json), policy, notes)

    if args.out:
        pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.out).write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.markdown:
        pathlib.Path(args.markdown).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.markdown).write_text(to_markdown(ledger), encoding="utf-8")

    if args.json_only:
        print(json.dumps({"status": "ok", "case_id": ledger["case_id"],
                          "items": ledger["summary"]["items"],
                          "by_status": ledger["summary"]["by_status"],
                          "notes": ledger["notes"]}, ensure_ascii=False, indent=2))
    else:
        print(f"ledger ok  case={ledger['case_id']}  items={ledger['summary']['items']}")
        for status, count in sorted(ledger["summary"]["by_status"].items()):
            print(f"  {status}: {count}")
        for note in ledger["notes"]:
            print(f"  note: {note}")
        print("下一步：按 resources/drafting-protocol.md §2 的 licence 矩阵起草正文。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
