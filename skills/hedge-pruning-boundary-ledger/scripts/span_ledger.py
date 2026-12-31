#!/usr/bin/env python3
"""Build the semantic-function deletion boundary ledger (advisory, never blocking).

Reads the case ``input.json``, resolves every declared material relative to the
input file, and produces three linked structures:

``source_items``
    研究记录 side: every declared material item with a locator, a semantic
    function, its grade (``redundant`` / ``necessary`` / ``locked``) and the
    values that must survive into the revised manuscript.
``spans``
    原稿 side: every sentence-level span of the finished manuscript with the
    semantic function(s) it serves, a suggested decision and the material basis
    for that decision. A span that carries BOTH a redundant cue and a necessary
    element gets grade ``mixed`` and may only be rewritten, never deleted.
``propositions``
    原稿命题登记册: the atomic facts in the original (numbers, negation,
    direction, baseline, conditions/exceptions, research status, design
    boundaries, attribution, recommendations) that the revision must still
    entail. This is what the fact-reversal guard reads.

Exit code is always 0. Missing or unreadable material is reported as a note, not
as a failure.

    python3 scripts/span_ledger.py \\
        --case-json /app/work/case/input.json \\
        --out /app/work/span-ledger.json --markdown /app/work/span-ledger.md
"""
from __future__ import annotations

import argparse
from contrast import build_index, hedge_marker_hits, reconcile
import json
import os
import pathlib
import re
import sys

# Structural literals only. Every rule value, lexicon and threshold comes from
# resources/hedge-boundary-policy.json; nothing here hard-codes a published constant.
# Structural defaults; every effective limit is read from
# resources/hedge-boundary-policy.json thresholds (item_text_max_chars,
# span_text_max_chars, sentence_min_chars, cue_min_chars, linkage_score_min).

NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_.])(?:"
    r"(?:\d+(?:\.\d+)?)\s*%|"
    r"(?:95|99|90)\s*%\s*(?:CI|置信区间)|"
    r"[pnN]\s*=\s*\d+(?:\.\d+)?|"
    r"\d+(?:\.\d+)?\s*(?:±|–|—|-|~)\s*\d+(?:\.\d+)?|"
    r"\d+(?:\.\d+)?)"
)
SUB_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
ATOM_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_.])\d+(?:\.\d+)?")

DECLARED_RE = re.compile(
    r"(?:（\s*(?P<paren>[^（）]{1,20})\s*）)|(?:\[\s*(?P<brack>[^\[\]]{1,20})\s*\])|"
    r"(?:<!--\s*(?P<comment>[^>]{1,20})\s*-->)|(?P<kv>状态[:：]\s*[^\s，,。;；]{1,12})|"
    r"(?P<en>status\s*[:=]\s*[^\s，,。;；]{1,12})"
)

HEADING_RE = re.compile(r"^\s*(#{1,6})\s*(.*)$")
BULLET_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)、]|\|)\s*")

_POLICY_LIMITS: dict = {}


def _limits() -> tuple[int, int]:
    return (_POLICY_LIMITS.get("json_text_field_min_chars", 8),
            _POLICY_LIMITS.get("json_skip_field_max_chars", 120))
SECTION_SEP_RE = re.compile(r"^\s*\|?[\s:\-|]*\|?\s*$")
SENTENCE_SPLIT_RE = re.compile(r"[。！？!?\n]")
CLAUSE_SPLIT_RE = re.compile(r"[，,、；;：:]")
LOCK_RE = re.compile(r"(?:<!--\s*(?:locked|锁定)\s*-->)|(?:【\s*锁定\s*】)|(?:（\s*(?:锁定|范围外)\s*）)")

RECORD_CUES = ("evidence", "record", "log", "notes", "note", "研究记录", "实验记录", "数据",
               "结果表", "记录")
MANUSCRIPT_CUES = ("original", "manuscript", "draft", "原稿", "稿件", "revised", "discussion", "讨论")
OUTLINE_CUES = ("outline", "提纲", "structure")
REQUIREMENT_CUES = ("requirement", "editor", "instruction", "编辑要求", "要求", "comment", "批注")

TEXT_KEYS = ("text", "note", "content", "record", "detail", "description", "summary", "claim", "item")
TEXT_KEYS_SKIP = ("id", "item_id", "case_id", "record_id", "key", "status", "type", "seq", "index",
                  "name", "title")


def load_policy(skill_root: pathlib.Path) -> dict:
    try:
        return json.loads((skill_root / "resources" / "hedge-boundary-policy.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def normalize_num(raw: str) -> str:
    return re.sub(r"\s+", "", raw).replace("±", "").replace("–", "").replace("—", "")


def atomic_numbers(text: str) -> list[str]:
    """Left-bounded numeric atoms. Composite strings such as '95% CI 5.3-6.3'
    and 'n = 40' are decomposed, so a revision that keeps 95 / 5.3 / 6.3 / 40 is
    never flagged and one that invents a number always is."""
    return ATOM_NUMBER_RE.findall(text or "")


def extract_numbers(text: str) -> list[str]:
    """Every numeric token plus the atomic numbers inside ranges/CIs, so a
    revision that cites 0.11 or 0.53 from '95% CI 0.11–0.53' is not flagged."""
    out: list[str] = []
    for match in NUMBER_RE.finditer(text or ""):
        token = normalize_num(match.group(0))
        for candidate in (token, *SUB_NUMBER_RE.findall(match.group(0))):
            if candidate and candidate not in out:
                out.append(candidate)
    return out


def declared_function(text: str, policy: dict) -> tuple[str | None, str | None]:
    table = policy.get("declared_function_map", {})
    for match in DECLARED_RE.finditer(text or ""):
        raw = next((g for g in match.groups() if g), "").strip()
        if not raw:
            continue
        for key in sorted(table):
            if key.lower() == raw.lower():
                return table[key], key
        for key in sorted(table):
            if key in raw:
                return table[key], key
    return None, None


def count_cues(text: str, cues: list[str], min_chars: int) -> list[str]:
    hits = []
    for cue in cues:
        if cue and len(cue) >= min_chars and cue in (text or ""):
            hits.append(cue)
    return hits


def classify_material(rel: str) -> str:
    name = pathlib.Path(rel).name.lower()
    for cue in MANUSCRIPT_CUES:
        if cue.lower() in name:
            return "manuscript"
    for cue in RECORD_CUES:
        if cue.lower() in name:
            return "source_record"
    for cue in OUTLINE_CUES:
        if cue.lower() in name:
            return "outline"
    for cue in REQUIREMENT_CUES:
        if cue.lower() in name:
            return "editor_request"
    return pathlib.Path(rel).suffix.lower().lstrip(".") or "material"


def next_id(prefix: str, counter: list[int], width: int = 3) -> str:
    counter[0] += 1
    return f"{prefix}-{counter[0]:0{width}d}"


def infer_necessary_function(text: str, policy: dict) -> tuple[str | None, list[str]]:
    """Infer the necessary function a record/manuscript fragment serves.

    Uses the published ``record_function_cues`` (distinctive phrases) in the
    published ``function_detection_priority.necessary`` order, so a line that
    merely contains 不/未 is not misread as a negative result and an unresolved
    question is not misread as a study defect.
    """
    cues_map = policy.get("record_function_cues", {})
    priority = policy.get("function_detection_priority", {}).get("necessary", [])
    for function in priority:
        if function == "numeric_precision":
            if atomic_numbers(text):
                return function, ["<number>"]
            continue
        hits = count_cues(text, cues_map.get(function, []), 1)
        if hits:
            return function, hits
    return None, []


def infer_redundant_function(text: str, policy: dict, stack_threshold: int,
                             seen_families: dict[str, str]) -> tuple[str | None, list[str]]:
    lexicon = policy.get("hedge_lexicon", {})
    priority = policy.get("function_detection_priority", {}).get("redundant", [])
    hits_by_function: dict[str, list[str]] = {}

    over = count_cues(text, lexicon.get("overbroad_markers", []), 1)
    denial = count_cues(text, lexicon.get("overbroad_denial_markers", []), 1)
    if over:
        # 过度强主张本身就是冗余；随后的否认（denial）是它的典型形式，但不是必需条件。
        hits_by_function["overbroad_disclaim"] = over + denial
    if count_cues(text, lexicon.get("distractor_cues", []), 1):
        hits_by_function["unreported_distractor"] = count_cues(text, lexicon.get("distractor_cues", []), 1)
    stack = []
    for clause in CLAUSE_SPLIT_RE.split(text or ""):
        markers = hedge_marker_hits(clause, policy)
        if len(markers) >= stack_threshold:
            stack.extend(markers)
    if stack:
        hits_by_function["hedge_stack"] = stack
    if count_cues(text, lexicon.get("empty_importance", []), 1):
        hits_by_function["empty_importance"] = count_cues(text, lexicon.get("empty_importance", []), 1)
    if count_cues(text, lexicon.get("generic_caveat", []), 1):
        hits_by_function["generic_caveat"] = count_cues(text, lexicon.get("generic_caveat", []), 1)
    if count_cues(text, lexicon.get("unlicensed_self_doubt", []), 1):
        hits_by_function["unlicensed_self_doubt"] = count_cues(text, lexicon.get("unlicensed_self_doubt", []), 1)
    if count_cues(text, lexicon.get("rhetorical_close", []), 1):
        hits_by_function["rhetorical_close"] = count_cues(text, lexicon.get("rhetorical_close", []), 1)

    for function in priority:
        if function == "duplicate_weakening":
            continue
        if function in hits_by_function:
            return function, hits_by_function[function]

    # duplicate_weakening: the same redundancy family already appeared earlier.
    families = (hits_by_function.get("generic_caveat", []) + hits_by_function.get("unlicensed_self_doubt", [])
                + hits_by_function.get("hedge_stack", []))
    for family in families:
        if family in seen_families:
            return "duplicate_weakening", [family, seen_families[family]]
        seen_families[family] = "earlier span"
    return None, []


def walk_json(node, pointer: str, out: list[tuple[str, str]]) -> None:
    if isinstance(node, dict):
        text_key = next((k for k in TEXT_KEYS if isinstance(node.get(k), str)
                         and len(node[k]) >= _limits()[0]), None)
        if text_key:
            out.append((f"{pointer}/{text_key}" or "/", node[text_key]))
            return
        for key, value in node.items():
            walk_json(value, f"{pointer}/{key}", out)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            walk_json(value, f"{pointer}/{index}", out)
    elif node is None or isinstance(node, bool):
        return
    elif isinstance(node, str) and len(node) <= _limits()[1] and pointer.rsplit("/", 1)[-1] in TEXT_KEYS_SKIP:
        return
    else:
        out.append((pointer or "/", str(node)))


def parse_text_material(path: pathlib.Path, rel: str, policy: dict, notes: list[str]) -> list[tuple[str, str, str]]:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        notes.append(f"{rel}: 非 UTF-8，无法解析；请人工阅读该材料")
        return []
    rows: list[tuple[str, str, str]] = []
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
        if body.startswith((">", "—", "|")):
            continue
        if len(body) < int(policy.get("thresholds", {}).get("cue_min_chars", 2)):
            continue
        rows.append((f"{rel}:L{line_no}", body, section))
    if not rows:
        notes.append(f"{rel}: 未解析出条目（可能是不常见的材料格式）；请人工阅读")
    return rows


def parse_record_material(path: pathlib.Path, rel: str, policy: dict, notes: list[str]) -> list[tuple[str, str, str]]:
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            notes.append(f"{rel}: JSON 解析失败（{exc}）；请人工阅读该材料")
            return parse_text_material(path, rel, policy, notes)
        leaves: list[tuple[str, str]] = []
        walk_json(data, "", leaves)
        if len(leaves) == 1 and isinstance(data, str):
            notes.append(f"{rel}: 整份材料是单个字符串，未做结构拆分")
        return [(f"{rel}#{pointer}", value, "") for pointer, value in leaves]
    return parse_text_material(path, rel, policy, notes)


def resolve_material(base: pathlib.Path, declared: str) -> pathlib.Path:
    candidate = (base / declared).resolve()
    if candidate.is_file():
        return candidate
    name = pathlib.Path(declared).name
    for alt in (base / "materials" / name, base / name, base.parent / name):
        if alt.is_file():
            return alt.resolve()
    return candidate


def _line_segments(line: str) -> list[tuple[str, str]]:
    segments: list[tuple[str, str]] = []
    start = i = 0
    n = len(line)
    while i < n:
        ch, j = line[i], i
        if ch in "。！？!?":
            while j < n and line[j] in "。！？!?": j += 1
        elif ch == "." and (i + 1 == n or line[i + 1].isspace()):
            # Figure, table and author abbreviations do not end the claim.
            if re.search(r'(?i)(?:\b(?:figs?|eqs?|refs?|dr|prof|mr|mrs|ms|vs|no|approx|et al|e\.g|i\.e)|\b[A-Z])\.$',line[:i+1]):
                i += 1
                continue
            k = i + 1
            while k < n and line[k].isspace(): k += 1
            nxt = line[k] if k < n else ""
            if not (not nxt or nxt.isupper() or "\u3400" <= nxt <= "\u9fff" or nxt in "“\"'"):
                i += 1
                continue
            j = i + 1
        else:
            i += 1
            continue
        raw = line[start:j]
        body = raw.rstrip("。！？!?.").rstrip()
        segments.append((body, raw[len(body):]))
        start = i = j
    if start < n:
        raw = line[start:]
        body = raw.rstrip("。！？!?.").rstrip()
        segments.append((body, raw[len(body):]))
    return segments


def segment_manuscript(text: str, min_chars: int) -> list[dict]:
    """Sentence-level spans with P<para>.S<sent> and line locators."""
    spans: list[dict] = []
    paragraph = 0
    last_blank = True
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            last_blank = True
            continue
        if last_blank:
            paragraph += 1
            last_blank = False
            sentence_index = 0
        for body, ending in _line_segments(line):
            chunk = body.strip()
            if len(chunk) < min_chars:
                continue
            sentence_index += 1
            spans.append({
                "locator": f"P{paragraph}.S{sentence_index}",
                "line": line_no,
                "ending": ending,
                "paragraph": paragraph,
                "section": "",
                "truncated": len(chunk) > int(_POLICY_LIMITS.get("span_text_max_chars", 400)),
                "text": chunk[:int(_POLICY_LIMITS.get("span_text_max_chars", 400))],
            })
    return spans


def bigrams(text: str) -> set[str]:
    clean = re.sub(r"[\s，,。、；;：:（）()\[\]【】\"'“”‘’]", "", text or "")
    return {clean[i:i + 2] for i in range(len(clean) - 1)} if len(clean) > 1 else set()


def attribute(span_text: str, items: list[dict], policy: dict) -> tuple[dict | None, str]:
    """Best-matching source item for a span, with a linkage strength grade."""
    sent_numbers = set(extract_numbers(span_text))
    sent_bigrams = bigrams(span_text)
    min_overlap = policy.get("thresholds", {}).get("token_overlap_min", 2)
    best, best_score, strength = None, 0.0, "none"
    for item in items:
        shared = sent_numbers & set(item.get("numbers", []))
        overlap = len(sent_bigrams & bigrams(item.get("text", "")))
        score = 3.0 * len(shared) + 0.5 * overlap
        if score > best_score:
            best, best_score = item, score
            strength = "high" if shared else ("low" if overlap >= min_overlap else "none")
    score_min = policy.get("thresholds", {}).get("linkage_score_min", 2)
    return (best, strength) if strength != "none" and best_score >= score_min else (None, "none")


def proposition_register(spans: list[dict], policy: dict, counter: list[int]) -> list[dict]:
    lexicon = policy.get("guard_lexicon", {})
    probes = [
        ("negation", "negation_markers"),
        ("direction_up", "direction_up"),
        ("direction_down", "direction_down"),
        ("baseline", "baseline_markers"),
        ("boundary", "boundary_markers"),
        ("limitation", "limitation_markers"),
        ("condition_exception", "exception_markers"),
        ("condition", "condition_markers"),
        ("attribution", "attribution_markers"),
        ("recommendation", "recommendation_markers"),
        ("status_pending", "status_pending"),
        ("status_completed", "status_completed"),
        ("overclaim", "overclaim_markers"),
    ]
    props: list[dict] = []
    for span in spans:
        for token in atomic_numbers(span["text"]):
            props.append({"prop_id": next_id("PR", counter), "kind": "number", "value": token,
                          "span_id": span["span_id"], "locator": span["locator"],
                          "excerpt": span["text"][:120]})
        for kind, key in probes:
            for cue in count_cues(span["text"], lexicon.get(key, []), 1):
                props.append({"prop_id": next_id("PR", counter), "kind": kind, "value": cue,
                              "span_id": span["span_id"], "locator": span["locator"],
                              "excerpt": span["text"][:120]})
    return props


def build(case_json: pathlib.Path, policy: dict, notes: list[str],
          original_override: pathlib.Path | None = None) -> dict:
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

    thresholds = policy.get("thresholds", {})
    _POLICY_LIMITS.update(thresholds)
    stack_threshold = thresholds.get("hedge_stack_threshold", 2)
    cue_min = thresholds.get("cue_min_chars", 2)

    material_reports: list[dict] = []
    source_items: list[dict] = []
    manuscript_paths: list[tuple[str, pathlib.Path]] = []
    counter = [0]

    for rel in declared:
        path = resolve_material(base, rel)
        role = classify_material(rel)
        parsed: list[tuple[str, str, str]] = []
        if path.is_file():
            if role == "source_record":
                parsed = parse_record_material(path, rel, policy, notes)
                for locator, body, section in parsed:
                    declared_fn, declared_raw = declared_function(body, policy)
                    if declared_fn:
                        fn = declared_fn
                        cues = [declared_raw or ""] + list(policy.get("record_function_cues", {}).get(fn, []))
                        function_source, confidence = "declared", 1.0
                    else:
                        fn, cues = infer_necessary_function(body, policy)
                        function_source = "inferred" if fn else "default"
                        confidence = 0.6 if fn else 0.2
                    spec = policy.get("functions", {}).get(fn, {})
                    source_items.append({
                        "item_id": next_id(case_id, counter),
                        "material": rel,
                        "locator": locator,
                        "section": section or "",
                        "truncated": len(body) > int(_POLICY_LIMITS.get("item_text_max_chars", 600)),
                        "text": body[:int(_POLICY_LIMITS.get("item_text_max_chars", 600))],
                        "declared_function": declared_raw,
                        "function": fn,
                        "grade": spec.get("grade", "necessary"),
                        "function_source": function_source,
                        "confidence": confidence,
                        "cues": cues,
                        "numbers": atomic_numbers(body),
                        "licence": {
                            "must_preserve_zh": spec.get("must_preserve_zh", ""),
                            "forbidden_zh": spec.get("forbidden_zh", ""),
                        },
                    })
            else:
                parsed = parse_text_material(path, rel, policy, notes)
                if role == "manuscript":
                    manuscript_paths.append((rel, path))
        try:
            resolved_rel = os.path.relpath(path, base)
        except ValueError:
            resolved_rel = path.name
        material_reports.append({
            "path": rel,
            "resolved": resolved_rel,
            "role": role,
            "bytes": path.stat().st_size if path.is_file() else 0,
            "status": "read" if path.is_file() else "missing",
            "items": len(parsed),
        })

    if original_override is not None:
        manuscript_paths = [(os.path.relpath(original_override, base) if not str(original_override).startswith("/")
                            else "materials/original.txt", original_override)]

    if not manuscript_paths:
        for report in material_reports:
            if report["status"] == "read" and report["role"] not in {"source_record", "editor_request"}:
                candidate = resolve_material(base, report["path"])
                if candidate.is_file() and candidate.suffix.lower() not in {".json"}:
                    manuscript_paths.append((report["path"], candidate))
                    report["role"] = "manuscript"
                    break
    if not manuscript_paths:
        notes.append("未找到原稿材料（文件名或声明里没有 original/manuscript/原稿）；"
                     "语义功能删除边界账本只含来源条目，请人工指定原稿路径。")

    seen_families: dict[str, str] = {}
    spans: list[dict] = []
    for rel, path in manuscript_paths:
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as exc:
            notes.append(f"{rel}: 原稿不可读（{exc}）")
            continue
        for span in segment_manuscript(text, int(thresholds.get("sentence_min_chars", 2))):
            span["span_id"] = next_id(f"{case_id}-S", counter)
            span["material"] = rel
            declared_fn, declared_raw = declared_function(span["text"], policy)
            if declared_fn:
                spec = policy.get("functions", {}).get(declared_fn, {})
                spans.append(dict(span, functions=[{"function": declared_fn,
                                                    "grade": spec.get("grade", "necessary"),
                                                    "cues": [declared_raw or ""],
                                                    "source": "declared"}],
                                  primary_function=declared_fn,
                                  grade="locked" if LOCK_RE.search(span["text"]) else spec.get("grade", "necessary"),
                                  declared_function=declared_raw,
                                  locked=bool(LOCK_RE.search(span["text"])),
                                  decision="keep", reason="材料/编辑要求在跨度内显式声明了该功能。",
                                  matched_source_items=[], basis_status="not_required",
                                  necessary_elements=[]))
                continue
            locked = bool(LOCK_RE.search(span["text"]))
            red_fn, red_cues = infer_redundant_function(span["text"], policy, stack_threshold, seen_families)
            nec_fn, nec_cues = infer_necessary_function(span["text"], policy)
            functions = []
            for fn, cues, src in ((red_fn, red_cues, "inferred"), (nec_fn, nec_cues, "inferred")):
                if fn:
                    functions.append({"function": fn,
                                      "grade": policy.get("functions", {}).get(fn, {}).get("grade", "necessary"),
                                      "cues": cues, "source": src})
            nec_elements = []
            open_cues = policy.get("record_function_cues", {}).get("open_question_scope", [])
            scoped_neg = policy.get("guard_lexicon", {}).get("scoped_negation_markers", [])
            for prop_kind, cues in (("number", atomic_numbers(span["text"])),
                                    ("negation", count_cues(span["text"], scoped_neg, 1)),
                                    ("open_question", count_cues(span["text"], open_cues, 1)),
                                    ("direction", count_cues(span["text"],
                                                             policy.get("guard_lexicon", {}).get("direction_up", [])
                                                             + policy.get("guard_lexicon", {}).get("direction_down", []), 1)),
                                    ("baseline", count_cues(span["text"],
                                                            policy.get("guard_lexicon", {}).get("baseline_markers", []), 1)),
                                    ("boundary", count_cues(span["text"],
                                                            policy.get("guard_lexicon", {}).get("boundary_markers", []), 1)),
                                    ("status", count_cues(span["text"],
                                                          policy.get("guard_lexicon", {}).get("status_pending", [])
                                                          + policy.get("guard_lexicon", {}).get("status_completed", []), 1)),
                                    ("limitation", count_cues(span["text"],
                                                              policy.get("guard_lexicon", {}).get("limitation_markers", []), 1)),
                                    ("exception", count_cues(span["text"],
                                                             policy.get("guard_lexicon", {}).get("exception_markers", []), 1)),
                                    ("condition", count_cues(span["text"],
                                                             policy.get("guard_lexicon", {}).get("condition_markers", []), 1)),
                                    ("attribution", count_cues(span["text"],
                                                               policy.get("guard_lexicon", {}).get("attribution_markers", []), 1)),
                                    ("recommendation", count_cues(span["text"],
                                                                  policy.get("guard_lexicon", {}).get("recommendation_markers", []), 1))):
                for value in cues:
                    nec_elements.append({"kind": prop_kind, "value": value})

            if locked:
                grade, decision = "locked", "keep"
                reason = "该跨度被编辑要求锁定或落在授权编辑范围之外；范围外一律不动。"
            elif red_fn and nec_elements:
                grade, decision = "mixed", "rewrite"
                reason = ("跨度内同时存在可删的退让措辞与必须保留的元素；只能改顺，"
                          "逐字保住必要元素，不得整段删除。")
            elif red_fn:
                grade, decision = "redundant", "delete"
                reason = ("该跨度只降低语气、不携带科学信息；按第 3 问判定为冗余防御性表达，"
                          "删除后不改变任何命题。")
            elif nec_fn:
                grade, decision = "necessary", "keep"
                reason = "该跨度指向材料中已声明的具体来源/数值/边界/状态；按第 2 问必须保留。"
            else:
                grade, decision = "necessary", "keep"
                reason = "未检出任何冗余线索；保守口径下默认保留（宁可少删，不加无来源退让）。"

            matched, strength = attribute(span["text"], source_items, policy)
            basis_status = "provided" if (matched and strength != "none") else (
                "not_required" if grade in {"necessary", "locked"} else "needs_authoring")
            spans.append(dict(span, functions=functions, primary_function="",
                              grade=grade, declared_function=None, locked=locked, decision=decision,
                              reason=reason,
                              matched_source_items=[matched["item_id"]] if matched else [],
                              linkage=strength, basis_status=basis_status,
                              necessary_elements=nec_elements))

    record_index = build_index(source_items)
    for span in spans:
        reconcile(span, record_index, policy)
    # primary_function: pick the highest-priority redundant function present, else the
    # highest-priority necessary function, to keep the ledger stable and publishable.
    priority_red = policy.get("function_detection_priority", {}).get("redundant", [])
    priority_nec = policy.get("function_detection_priority", {}).get("necessary", [])
    for span in spans:
        present = [f["function"] for f in span["functions"]]
        red = [f for f in priority_red if f in present]
        nec = [f for f in priority_nec if f in present]
        if span["grade"] == "locked":
            span["primary_function"] = "locked_scope_text"
        elif red and span["grade"] == "mixed":
            span["primary_function"] = red[0]
        elif red:
            span["primary_function"] = red[0]
        elif nec:
            span["primary_function"] = nec[0]
        else:
            span["primary_function"] = "unclassified_context"

    propositions = proposition_register(spans, policy, [0])
    numbers_index: list[str] = []
    for item in source_items:
        for number in item["numbers"]:
            if number not in numbers_index:
                numbers_index.append(number)
    for span in spans:
        for number in atomic_numbers(span["text"]):
            if number not in numbers_index:
                numbers_index.append(number)

    by_grade: dict[str, int] = {}
    for span in spans:
        by_grade[span["grade"]] = by_grade.get(span["grade"], 0) + 1
    prop_kinds: dict[str, int] = {}
    for prop in propositions:
        prop_kinds[prop["kind"]] = prop_kinds.get(prop["kind"], 0) + 1

    candidate_changes = []
    for span in spans:
        if span["decision"] not in ("rewrite", "delete"):
            continue
        matched_basis = [i for i in source_items if i["item_id"] in span["matched_source_items"]]
        basis = span['reason']
        if matched_basis:
            basis = f"{matched_basis[0]['locator']}：{matched_basis[0]['text']}。{basis}"
        candidate_changes.append({
            "locator": span["locator"],
            "op": "delete" if span["decision"] == "delete" else "rewrite",
            "from": span["text"] + (span.get("ending", "") if span["decision"] == "delete" else ""),
            "to": span.get("replacement", ""),
            "function": span["primary_function"],
            "grade": span["grade"],
            "basis": basis,
            "guard": sorted({e["kind"] for e in span["necessary_elements"]}) if span["necessary_elements"] else [],
            "basis_status": "provided" if basis else "needs_authoring",
        })

    for extra in sorted((base / "materials").glob("*")) if (base / "materials").is_dir() else []:
        if extra.is_file() and extra.name not in {pathlib.Path(d).name for d in declared}:
            notes.append(f"materials/{extra.name}: 存在于材料目录但未在 input.json 中声明")

    return {
        "schema": "discussion-hedge-span-ledger/v1",
        "policy_version": policy.get("version", "unknown"),
        "policy_thresholds": thresholds,
        "policy_rules": policy.get("rules", {}),
        "case_id": case_id,
        "case_task": case.get("task", ""),
        "case_question_id": case.get("question_id", ""),
        "case_output_mode": case.get("output_mode", ""),
        "materials": material_reports,
        "source_items": source_items,
        "spans": spans,
        "candidate_changes": candidate_changes,
        "review_queue": [{"locator": s["locator"], "material": s["material"], "sentence": s["text"],
                          "question": s["reason"]} for s in spans if s["decision"] == "review"],
        "propositions": propositions,
        "summary": {
            "source_items": len(source_items),
            "spans": len(spans),
            "by_grade": by_grade,
            "candidate_changes": len(candidate_changes),
            "propositions": len(propositions),
            "propositions_by_kind": prop_kinds,
            "numbers_index": numbers_index,
            "guard_classes_capped": policy.get("capped_guard_classes", []),
        },
        "notes": notes,
    }


def to_markdown(ledger: dict) -> str:
    lines = [f"# 语义功能删除边界账本 — {ledger['case_id']}", "",
             f"策略版本：{ledger['policy_version']}；原稿跨度：{ledger['summary']['spans']}；"
             f"来源条目：{ledger['summary']['source_items']}", "",
             "| 语义分级 | 跨度数 |", "|---|---|"]
    for grade, count in sorted(ledger["summary"]["by_grade"].items()):
        lines.append(f"| `{grade}` | {count} |")
    lines += ["", "## 原稿跨度与建议决定", "",
              "| 跨度 | 分级 | 语义功能 | 建议 | 材料依据 | 必须保留元素 |", "|---|---|---|---|---|---|"]
    for span in ledger["spans"]:
        basis = "、".join(span["matched_source_items"]) or span["basis_status"]
        elements = "、".join(f"{e['kind']}:{e['value']}" for e in span["necessary_elements"]) or "—"
        lines.append(f"| `{span['locator']}` | {span['grade']} | `{span['primary_function']}` | "
                     f"{span['decision']} | {basis} | {elements} |")
    lines += ["", "## 可核对的最小改动（先核授权）", ""]
    for row in ledger["candidate_changes"]:
        lines.append(f"- {row['locator']}：{row['from']} → {row['to'] or '〔拟删除〕'}。依据：{row['basis']}")
    lines += ["", "## 还须判断的句子（不是保留指令）", ""]
    for row in ledger['review_queue']:
        lines.append(f"- {row['locator']}：{row['sentence']} — {row['question']}")
    lines += ["", "## 原稿命题登记册（改稿后必须仍然成立）", "",
              "| 命题 | 类型 | 值 | 定位 |", "|---|---|---|---|"]
    for prop in ledger["propositions"]:
        lines.append(f"| {prop['prop_id']} | `{prop['kind']}` | {prop['value']} | `{prop['locator']}` |")
    lines += ["", "## 来源条目（研究记录侧）", "",
              "| 条目 | 语义功能 | 分级 | 定位 |", "|---|---|---|---|"]
    for item in ledger["source_items"]:
        lines.append(f"| {item['item_id']} | `{item['function'] or 'unclassified'}` | {item['grade']} | "
                     f"`{item['locator']}` |")
    if ledger["notes"]:
        lines += ["", "## 备注"]
        lines += [f"- {note}" for note in ledger["notes"]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the semantic-function deletion boundary ledger (advisory).")
    ap.add_argument("--case-json", "--input-json", dest="case_json", required=True)
    ap.add_argument("--original", help="override the manuscript path")
    ap.add_argument("--out", help="write ledger JSON here")
    ap.add_argument("--markdown", help="write a human-readable ledger here")
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json-only", action="store_true")
    args = ap.parse_args(argv)

    policy = load_policy(pathlib.Path(args.skill_root))
    notes: list[str] = []
    if not policy:
        notes.append("hedge-boundary-policy.json 缺失或不可解析：按 SKILL.md 正文规则人工判定，照常交付。")
    original = pathlib.Path(args.original) if args.original else None
    ledger = build(pathlib.Path(args.case_json), policy, notes, original_override=original)

    if args.out:
        pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.out).write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.markdown:
        pathlib.Path(args.markdown).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.markdown).write_text(to_markdown(ledger), encoding="utf-8")

    if args.json_only:
        print(json.dumps({"status": "ok", "case_id": ledger["case_id"],
                          "spans": ledger["summary"]["spans"],
                          "source_items": ledger["summary"]["source_items"],
                          "by_grade": ledger["summary"]["by_grade"],
                          "candidate_changes": ledger["summary"]["candidate_changes"],
                          "propositions": ledger["summary"]["propositions"],
                          "notes": ledger["notes"]}, ensure_ascii=False, indent=2))
    else:
        print(f"span-ledger ok  case={ledger['case_id']}  spans={ledger['summary']['spans']}  "
              f"source_items={ledger['summary']['source_items']}  "
              f"propositions={ledger['summary']['propositions']}")
        for grade, count in sorted(ledger["summary"]["by_grade"].items()):
            print(f"  {grade}: {count}")
        for note in ledger["notes"]:
            print(f"  note: {note}")
        print("下一步：按 resources/pruning-protocol.md §3 的 licence 矩阵删改，并逐条填好 changes 的材料依据。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
