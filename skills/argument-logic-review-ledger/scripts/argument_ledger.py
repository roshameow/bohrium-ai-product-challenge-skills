#!/usr/bin/env python3
"""Build a reviewable **argument & cross-section logic review ledger** from the
actual supplied case material.

Output shape: 检查面/维度 -> 判断 -> 类型 -> 严重度 -> 证据定位 -> 依据 -> 修改建议,
with every judgement anchored to a verbatim slice of a real file, every executed
constant read from `resources/argument-review-policy.json`, and every quantifier /
direction / citation / promise / term-sense literal re-derived by
`argument_audit.py` and `chain_extract.py`.

Three verdicts are kept apart on purpose:
  * "the authors did not report it"  -> insufficient_evidence
  * "we were not given the material" -> not_checked
  * "the evidence says otherwise"    -> error
ABSTAIN / 待复核 / 未检查 are graded outputs, never a refusal.

  python3 scripts/argument_ledger.py --case /input/case.json \
      --out /app/work/review.json --markdown /app/work/review.md \
      --result /app/output/result.json --spec /app/work/claims.json

Advisory: exit code is always 0. `verdict` is only clean/review.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import argument_audit as aa             # noqa: E402
import chain_extract as cx              # noqa: E402
import evidence_check as ec             # noqa: E402
import severity_grade as sg             # noqa: E402

DEFAULT_POLICY = pathlib.Path(__file__).resolve().parent.parent / "resources" / "argument-review-policy.json"
SCHEMA = "argument-logic-review-ledger/v1"

MATERIAL_KEYS = ("materials", "documents", "files", "inputs", "attachments", "sources")
OUT_OF_SCOPE_KEYS = ("out_of_scope", "not_applicable", "excluded_items", "out_of_scope_items")
DEPTH_KEYS = ("document_depth", "material_depth", "depth", "full_text_available")
ROLE_HINTS = [
    ("table", r"(?i)table|表|figure|图|fig"),
    ("supplement", r"(?i)supplement|appendix|补充|附录"),
    ("protocol", r"(?i)protocol|方案|注册|prereg"),
    ("checklist", r"(?i)checklist|清单|guideline|规范|rubric"),
    ("reference", r"(?i)reference|参考文献|bib"),
    ("metadata", r"(?i)metadata|record|题录|crossref|registry|注册库"),
]
SEVERITY_ORDER = ["S1", "S2", "S3", "S4"]


def load_json(path: pathlib.Path):
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except Exception as exc:                          # noqa: BLE001 - report, never raise
        return None, f"{type(exc).__name__}: {exc}"


def load_policy(path: pathlib.Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


# ------------------------------------------------------------------ inventory
def case_material_paths(case: dict) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for key in MATERIAL_KEYS:
        value = case.get(key)
        if not value:
            continue
        if isinstance(value, str):
            value = [value]
        if isinstance(value, dict):
            value = list(value.keys())
        for entry in value:
            if isinstance(entry, dict):
                path = (entry.get("path") or entry.get("file") or entry.get("href")
                        or entry.get("name") or "")
                declared = entry.get("role") or entry.get("document_id") or ""
            else:
                path, declared = str(entry), ""
            if not path or path in seen:
                continue
            seen.add(path)
            out.append({"path": path, "declared_role": declared})
    return out


def classify_role(path: pathlib.Path, declared: str = "") -> str:
    if declared:
        return declared
    name = path.name
    for role, pattern in ROLE_HINTS:
        if re.search(pattern, name):
            return role
    return "document"


def read_text(path: pathlib.Path) -> tuple[str, str]:
    """Return (text, extraction_quality). Never reads content from a label."""
    if not path.is_file():
        return "", "missing"
    raw = path.read_bytes()
    if not raw.strip():
        return "", "empty"
    if path.suffix.lower() == ".pdf":
        return "", "requires_ocr"          # the host OCR tool is not run here
    for enc in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError:
            continue
        quality = "native" if enc != "latin-1" else "ocr_uncertain"
        if re.search(r"[\ufffd]", text):
            quality = "ocr_uncertain"
        return text, quality
    return "", "unreadable"


def inventory(case: dict, case_path: pathlib.Path) -> tuple[list[dict], list[str]]:
    root = case_path.parent
    notes: list[str] = []
    entries: list[dict] = []
    declared = case_material_paths(case)
    if not declared:
        notes.append("案例未声明任何材料路径；仅使用 case.json 自身作为来源。")
    for i, item in enumerate(declared):
        rel = item["path"]
        path = pathlib.Path(rel)
        if not path.is_absolute():
            path = root / path
        text, quality = read_text(path)
        entry = {
            "source_id": f"S{i + 1}",
            "path": rel,
            "declared_role": item["declared_role"],
            "role": classify_role(pathlib.Path(rel), item["declared_role"]),
            "kind": pathlib.Path(rel).suffix.lower().lstrip(".") or "unknown",
            "exists": path.is_file(),
            "chars": len(text),
            "extraction": quality,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,
            "bytes": path.stat().st_size if path.is_file() else 0,
            "text": text,
        }
        entries.append(entry)
        if not entry["exists"]:
            notes.append(f"材料已声明但未提供：{rel}（按 A09 记 not_checked，不推断其内容）")
        elif quality in {"empty", "unreadable", "requires_ocr"}:
            notes.append(f"材料无法直接解析（{quality}）：{rel}（相关检查点记 not_checked）")
    entries.append({
        "source_id": f"S{len(entries) + 1}",
        "path": case_path.name,
        "declared_role": "case",
        "role": "metadata",
        "kind": "json",
        "exists": case_path.is_file(),
        "chars": len(json.dumps(case, ensure_ascii=False)),
        "extraction": "native" if case_path.is_file() else "missing",
        "sha256": hashlib.sha256(case_path.read_bytes()).hexdigest() if case_path.is_file() else None,
        "bytes": case_path.stat().st_size if case_path.is_file() else 0,
        "text": json.dumps(case, ensure_ascii=False, indent=2),
    })
    return entries, notes


def material_depth(entries: list[dict], case: dict, floor: int = 1200) -> str:
    for key in DEPTH_KEYS:
        value = case.get(key)
        if isinstance(value, str):
            v = value.strip().lower()
            if v in {"full_text", "abstract_only", "metadata_only", "unreadable"}:
                return v
            if v in {"true", "yes", "1"}:
                return "full_text"
            if v in {"false", "no", "0"}:
                return "abstract_only"
    docs = [e for e in entries if e["role"] not in {"metadata", "case"}]
    readable = [e for e in docs if e["extraction"] == "native" and e["chars"] >= floor]
    if readable:
        return "full_text"
    if any(e["extraction"] == "native" and e["chars"] > 0 for e in docs):
        return "abstract_only"
    if docs:
        return "unreadable"
    return "metadata_only"


# ------------------------------------------------------------- genre detection
def detect_genre(entries: list[dict], policy: dict) -> dict:
    readable = [e for e in entries if e["text"] and e["role"] not in {"metadata", "case"}]
    corpus = "\n\n".join(e["text"] for e in readable)
    best: dict | None = None
    for profile in policy["genre_profiles"]:
        if profile["profile_id"] == "other":
            continue
        try:
            pattern = re.compile(profile["detect_regex"])
        except re.error:
            continue
        hits = list(pattern.finditer(corpus))
        if not hits:
            continue
        if best is None or len(hits) > best["hits"]:
            best = {"profile": profile, "hits": len(hits), "match": hits[0].group(0)}
    if best is None:
        other = next(p for p in policy["genre_profiles"] if p["profile_id"] == "other")
        return {"profile_id": "other", "name_zh": other["name_zh"], "confidence": "provisional",
                "hits": 0, "quote": "", "locator": "",
                "note_zh": "未匹配到任何体裁剖面，按 other 剖面执行通用检查点；体裁特有检查点无法应用。"}
    quote, locator = "", ""
    for entry in readable:
        idx = ec.build_index(entry["text"], entry["source_id"], entry["path"])
        found = ec.find_in_chunks(idx, best["profile"]["detect_regex"],
                                  policy["thresholds"]["quote_max_chars"])
        if found:
            quote, locator = found[0]["quote"], found[0]["locator"]
            break
    declared = bool(re.search(r"(研究设计|研究类型|研究方案|病例报告|系统综述|荟萃分析|本文为|这是一篇)",
                              corpus))
    return {"profile_id": best["profile"]["profile_id"], "name_zh": best["profile"]["name_zh"],
            "confidence": "declared" if declared else "inferred", "hits": best["hits"],
            "quote": quote, "locator": locator,
            "note_zh": ("体裁剖面由材料中的显式声明确定。" if declared else
                        "体裁剖面由材料用词推断，未发现显式声明；体裁特有检查点按推断执行。")}


# --------------------------------------------------------------------- guards
def quote_voice(quote: str, policy: dict) -> str:
    return cx.classify_voice(quote, policy.get("voice_guard", {}))


def defect_hit_guarded(item: dict, chosen: dict, policy: dict, index: dict | None = None) -> str:
    """Return a guard note when a defect probe hit is not an author fallacy:
    explicit negation/limitation (A14), a valid randomized design supporting a
    causal verb, or a procedural universal statement inside Methods."""
    quote = chosen.get("quote") or ""
    rx = ""
    for probe in item.get("defect_probes", []):
        if probe.get("probe_id") == chosen.get("probe_id"):
            rx = probe.get("regex", "")
            break
    negated = False
    if rx:
        try:
            m = re.compile(rx).search(quote,chosen.get("probe_offset",0))
        except re.error:
            m = None
        if m:
            negated = aa.negated_or_limited(quote, m.start(), m.end(), policy)

    if negated:
        return ("否定/限定守卫(A14)：该句明确否定因果、承认局限或限定范围，"
                "不构成作者逻辑谬误 → 记 checked_pass。")
    item_id = item.get("item_id", "")
    if (chosen.get("probe_id") in {"Z3.3D1", "Z3.3.D1"} and index is not None
            and (index["_confirmed_randomization"] if "_confirmed_randomization" in index else has_effective_randomization(index,policy))
            and not quote_has_observational_design(quote, policy)):
        return ("设计匹配守卫：材料报告随机分配，未识别反向设计线索；只检查措辞，不证明随机化有效，"
                "因果动词不作为逻辑谬误 → 记 checked_pass。")
    locator = chosen.get("locator", "") or ""
    if (item_id in {"Z3.2", "Z1.2"}
            and re.search(r"(?i)method|方法|材料|实验|试验|protocol|design", locator)
            and not re.search(r"(结论|表明|说明|证明|因此|综上|可见|提示|suggest|show|conclude)",
                              quote, re.I)):
        return ("方法程序守卫：方法/程序描述中的全数量词不是结论层范围越界 → 记 checked_pass。")
    return ""


def has_effective_randomization(index: dict, policy: dict) -> bool:
    """True when the material reports a randomized design outside a future
    recommendation or an explicit negation ("未进行任何随机化")."""
    text = "\n".join(c.get("text", "") for c in (index or {}).get("chunks", []))
    lex = policy.get("argument_lexicons", {})
    pats = [lex.get("randomization_design", {}).get("regex_zh", r"$^"),
            lex.get("randomization_design", {}).get("regex_en", r"$^")]
    rec = re.compile(r"(仍需|需要|应当|建议|未来|应进一步|should be|future|is needed)")
    for chunk in index.get('chunks', []):
        for sentence in re.split(r'[。；！？\n]',chunk.get('text','')):
            if quote_has_observational_design(sentence,policy) and aa.sentence_voice(sentence,policy)=='author_claim':
                return False
    for pat in pats:
        try:
            for m in re.finditer(pat, text, re.I):
                sent = aa._sentence_at(text, m.start())
                if aa.sentence_voice(sent,policy)!="author_claim" or rec.search(sent) or aa.negated_or_limited(text, m.start(), m.end(), policy):
                    continue
                return True
        except re.error:
            continue
    return False


def quote_has_observational_design(quote: str, policy: dict) -> bool:
    lex = policy.get("argument_lexicons", {})
    for pat in (lex.get("observational_design", {}).get("regex_zh", r"$^"),
                lex.get("observational_design", {}).get("regex_en", r"$^")):
        try:
            if re.search(pat, quote or "", re.I):
                return True
        except re.error:
            continue
    return False


def has_contrast_frame(quote: str, policy: dict) -> bool:
    """A12 only protects an *apparent contradiction* inside an explicit comparison
    frame: the sentence must carry both a contrast cue and a counterbalanced cue.
    An exclusivity claim that merely mentions a control group is not protected."""
    if not re.search(policy["argument_lexicons"]["contradiction"]["regex_zh"], quote):
        return False
    for cue in policy.get("contrast_guard", {}).get("cues", []):
        try:
            if re.search(cue, quote):
                return True
        except re.error:
            continue
    return False


def escalate(severity: str, finding_type: str, chunk: dict | None, policy: dict) -> tuple[str, str]:
    """Published escalation (policy severity_escalation): a conclusion-layer error
    rises one step, and the row records what it was escalated from."""
    if chunk is None or finding_type != "error":
        return severity, ""
    heading = (chunk.get("heading") or "") + " " + (chunk.get("locator") or "")
    conclusion_layer = bool(re.search(r"(?i)abstract|摘要|结论|conclusion", heading)) or \
        chunk.get("tier") == 3
    if not conclusion_layer or severity not in SEVERITY_ORDER:
        return severity, ""
    idx = SEVERITY_ORDER.index(severity)
    if idx == 0:
        return severity, ""
    return SEVERITY_ORDER[idx - 1], severity


# ------------------------------------------------------------------- judging
def judge_item(item: dict, index: dict, policy: dict, depth: str, unreadable: bool) -> dict:
    thresholds = policy["thresholds"]
    max_chars = thresholds["quote_max_chars"]
    met_tier_max = thresholds["met_tier_max"]
    defect_hits = []
    for probe in item.get("defect_probes", []):
        prepared = []
        local = item.get('item_id') in {'Z3.3','Z3.2','Z1.2'}
        for hit in ec.find_in_chunks(index, probe["regex"], max_chars, each_claim=local):
            hit = {**hit, "probe_id": probe["probe_id"], "probe_kind": "defect",
                   "finding_type": probe.get("finding_type", "insufficient_evidence"),
                   "note": probe.get("note", "")}
            prepared.append(hit)
        if not prepared:
            continue
        if item.get('item_id') == 'Z3.3':
            index = dict(index, _confirmed_randomization=has_effective_randomization(index,policy))
        unguarded = [h for h in prepared
                     if not (h["finding_type"] == "error"
                             and defect_hit_guarded(item, h, policy, index))]
        direct = [h for h in unguarded if quote_voice(aa._sentence_at(h['quote'],h.get('probe_offset',0)),policy)=='author_claim'] if local else []
        defect_hits.append((direct or unguarded or prepared)[0])
    positive_hits = []
    for probe in item.get("positive_probes", []):
        for hit in ec.find_in_chunks(index, probe["regex"], max_chars):
            hit = {**hit, "probe_id": probe["probe_id"], "probe_kind": "positive",
                   "note": probe.get("note", ""),
                   "preference": item.get("evidence_preference") or {}}
            positive_hits.append(hit)
            break
    if unreadable and not depth == "full_text":
        return {"judgement": "not_checked", "finding_type": "none", "chosen": None,
                "reason_zh": "本次没有可解析的材料文本；该检查点所依赖的材料未提供或无法解析。"}
    if defect_hits:
        chosen = sorted(defect_hits, key=lambda h: (h["tier"], h.get("section_rank", 5),
                                                    h["document_position"]))[0]
        ft = chosen["finding_type"]
        return {"judgement": ft, "finding_type": ft, "chosen": chosen,
                "reason_zh": f"命中缺陷探针 {chosen['probe_id']}：{chosen['note']}"}
    if positive_hits:
        chosen = sorted(positive_hits, key=lambda h: (h["tier"], h.get("section_rank", 5),
                                                      h["document_position"]))[0]
        if chosen["tier"] <= met_tier_max:
            return {"judgement": "checked_pass", "finding_type": "none", "chosen": chosen,
                    "reason_zh": f"证据位于 {chosen['locator']}（层级 {chosen['tier']} ≤ "
                                 f"met_tier_max={met_tier_max}），检查点成立。"}
        return {"judgement": "pending_recheck", "finding_type": "pending_recheck", "chosen": chosen,
                "reason_zh": f"证据只位于 {chosen['locator']}（层级 {chosen['tier']} > "
                             f"met_tier_max={met_tier_max}），不足以判定，进入待复核。"}
    if depth in {"abstract_only", "metadata_only"}:
        return {"judgement": "not_checked", "finding_type": "none", "chosen": None,
                "reason_zh": f"本次材料深度为 {depth}：完整正文/表格未提供，该检查点未检查"
                             "（这是材料问题，不是作者未报告）。"}
    return {"judgement": "insufficient_evidence", "finding_type": "insufficient_evidence",
            "chosen": None,
            "absence_check": {
                "probes_searched": [p.get("probe_id") for p in
                                    (item.get("positive_probes", []) + item.get("defect_probes", []))],
                "probe_hits": 0,
                "note_zh": ("'原文未报告'这一判断本身可复核：上述探针在全部可读材料上均已执行且零命中；"
                            "要推翻它，只需给出一段真实存在的原文片段。"),
            },
            "reason_zh": "本次材料中找不到该检查点所需的证据类别；按 A02 记'原文未报告'，不补造判断。"}


def basis_of(item: dict, judged: dict, policy: dict) -> dict:
    chosen = judged.get("chosen")
    ft = judged.get("finding_type", "none")
    if not chosen:
        return {"field": "-", "offending_value": None,
                "limit": ("材料深度不足以支撑判定" if judged["judgement"] == "not_checked"
                          else f"未检出该检查点所需的证据类别（finding_type={ft}）")}
    return {"field": chosen.get("probe_id") or "-",
            "offending_value": {"probe_note": chosen.get("note", ""),
                                "matched_quote": chosen.get("quote", "")[:160]},
            "limit": f"evidence_tier={chosen.get('tier')} vs met_tier_max="
                     f"{item.get('_met_tier_max', 2)}"}


def revision_of(item: dict, judged: dict) -> str:
    if judged["judgement"] in {"checked_pass", "not_applicable"}:
        return ""
    return item.get("revision_hint", "")


def build_row(item: dict, index: dict, policy: dict, depth: str, unreadable: bool,
              dimension: str | None = None, surface: str | None = None,
              criticality: str | None = None, item_id: str | None = None,
              title_zh: str | None = None) -> dict:
    item = {**item, "_met_tier_max": policy["thresholds"]["met_tier_max"]}
    judged = judge_item(item, index, policy, depth, unreadable)
    chosen = judged.get("chosen")
    quote_check = {"status": "unverifiable", "reason": "no evidence quote", "checked_locator": ""}
    guard_notes: list[str] = []
    if chosen:
        quote_check = ec.check_quote(chosen["quote"], index, chosen["locator"],
                                     policy["thresholds"]["quote_min_chars"])
        if quote_check.get("status") != "verified" and judged["judgement"] not in {
                "pending_recheck", "not_checked", "not_applicable"}:
            judged = {**judged, "judgement": "pending_recheck",
                      "finding_type": "pending_recheck",
                      "reason_zh": f"证据片段校验为 {quote_check['status']}："
                                   f"{quote_check.get('reason', '')}；该行封顶为待复核（A05）。"}
    ft = judged.get("finding_type", "none")
    crit = criticality or item.get("criticality", "standard")

    # ---- voice guard (A11) + contrast guard (A12): misjudgement protection
    if chosen and ft in {"error", "insufficient_evidence", "norm_violation"}:
        spoken = chosen['quote']
        if 'probe_offset' in chosen:
            spoken = aa._sentence_at(spoken,chosen['probe_offset'])
        voice = quote_voice(spoken, policy)
        if voice != "author_claim":
            guard_notes.append(f"声音守卫(A11)：该句为 {voice}，不得判定为作者缺陷 → 降级为 advisory。")
            ft = "advisory"
            judged = {**judged, "judgement": "advisory", "finding_type": "advisory",
                      "reason_zh": judged["reason_zh"] + " " + guard_notes[-1]}
        elif ft == "error" and has_contrast_frame(chosen["quote"], policy):
            guard_notes.append("对照守卫(A12)：该句带有显式对照框架（对照组/相比/分别）→ 降级为 advisory。")
            ft = "advisory"
            judged = {**judged, "judgement": "advisory", "finding_type": "advisory",
                      "reason_zh": judged["reason_zh"] + " " + guard_notes[-1]}
        elif ft == 'error' and item.get('item_id')=='Z3.3' and not defect_hit_guarded(item,chosen,policy,index) and aa.check_causal('\n'.join(c.get('text','') for c in index['chunks']),pol=policy)[0].get('recomputed')=={'design':'mixed_or_unresolved'}:
            ft = 'pending_recheck'
            judged = {**judged, 'judgement':ft,'finding_type':ft,
                      'reason_zh':'多种设计并存，需核实该因果句具体对应的分配机制与分析子集；不能借用另一项实验的设计。'}
        elif ft == "error":
            note = defect_hit_guarded(item, chosen, policy, index)
            if note:
                guard_notes.append(note)
                ft = "none"
                judged = {**judged, "judgement": "checked_pass", "finding_type": "none",
                          "reason_zh": note}

    severity = sg.severity_for(ft, crit, policy)
    escalated_from = ""
    if ft == "error" and judged["judgement"] == "error":
        severity2, prev = escalate(severity, ft, chosen, policy)
        if prev:
            escalated_from, severity = prev, severity2
    confirmed = judged["judgement"] != "pending_recheck"
    row = {
        "item_id": item_id or item["item_id"],
        "dimension": dimension or item.get("dimension", "Z5"),
        "audit_surface": surface or item.get("audit_surface", "argument"),
        "criticality": crit,
        "checkpoint_zh": title_zh or item.get("title_zh", ""),
        "judgement": judged["judgement"],
        "judgement_zh": policy["judgement_levels"][judged["judgement"]]["zh"],
        "status": policy["judgement_levels"][judged["judgement"]]["status"],
        "status_zh": policy["status_vocabulary"][
            policy["judgement_levels"][judged["judgement"]]["status"]]["zh"],
        "finding_type": ft,
        "finding_type_zh": policy["finding_types"].get(ft, {}).get("zh", ft),
        "severity": severity,
        "severity_zh": policy["severity_levels"].get(severity, {}).get("zh", severity),
        "severity_confirmed": confirmed,
        "reason_zh": judged["reason_zh"],
        "basis": basis_of(item, judged, policy),
        "revision_suggestion": revision_of(item, judged),
        "locator": chosen["locator"] if chosen else "",
        "source_path": chosen.get("source_path", "") if chosen else "",
        "evidence": ([{
            "quote": chosen["quote"],
            "locator": chosen["locator"],
            "source_path": chosen.get("source_path", ""),
            "evidence_tier": chosen["tier"],
            "section_rank": chosen.get("section_rank"),
            "probe_id": chosen.get("probe_id", ""),
            "probe_kind": chosen.get("probe_kind", ""),
            "voice": quote_voice(aa._sentence_at(chosen["quote"],chosen['probe_offset'])
                                 if 'probe_offset' in chosen else chosen['quote'],policy),
            "quote_check": quote_check,
        }] if chosen else []),
        "finding_source": "probe",
        "abstain": judged["judgement"] in {"pending_recheck", "not_checked"},
        "abstain_reason": judged["reason_zh"] if judged["judgement"] in
                          {"pending_recheck", "not_checked"} else "",
        "recheck_reason": judged["reason_zh"] if judged["judgement"] == "pending_recheck" else "",
    }
    if escalated_from:
        row["escalated_from"] = escalated_from
        row["escalation_rule"] = "E1: 结论层（摘要/结论）缺陷升一档"
    if severity == "none":
        row["severity_confirmed"] = True
    if guard_notes:
        row["misjudgement_guard"] = guard_notes
    if judged["judgement"] == "insufficient_evidence":
        row["absence_check"] = judged.get("absence_check") or {
            "probes_searched": [p.get("probe_id") for p in
                                (item.get("positive_probes", []) + item.get("defect_probes", []))],
            "probe_hits": 1 if judged.get("chosen") else 0,
            "matched_probe": (judged.get("chosen") or {}).get("probe_id", ""),
            "note_zh": ("由缺陷探针命中的'未报告'：引用的原句即依据，此处记录探针清单以便复核。"
                        if judged.get("chosen") else
                        "'原文未报告'这一判断本身可复核：上述探针在全部可读材料上均已执行且零命中。"),
        }
    return row


# ------------------------------------------------- deterministic binding rows
DET_REVISION = {
    "L01": "让百分比与分子/分母同源：同一行的百分比一律由同一组 k/n 计算，并标出分母。",
    "L02": "让方向词与估计量符号一致：同一比较的方向、符号与区间位置必须同源（必要时重复关键数字）。",
    "L03": "统一全书的样本量口径：摘要、方法、结果中的总数必须是同一个数，分组计数不要写成总数。",
    "L04": "把普适量词降级为与证据相称的表述（“在本样本中多数/部分”），并给出支持该量词的计数。",
    "L05": "把因果动词改为关联表述，或补上因果识别设计（随机化/自然实验/时序证据）并讨论剩余混杂。",
    "L06": "补齐可解析的参考文献条目：正文引用标记与条目一一对应；若为节选材料，请把参考文献表一并提供。",
    "L07": "让 P 值与显著性表述一致：按 P 值重写“有/无统计学意义”，并把 α 与检验类型写明。",
    "L08": "把引言承诺编号（Q1…Qn），并在结果中逐条交付；未交付的问题显式说明理由或移出承诺。",
    "L09": "为关键术语给出操作性定义并全文统一；若确有两种含义，分别命名（如统计显著 vs 实践显著）。",
    "L10": "同一指标出现两种单位时必须给出换算系数；请统一单位或标注换算关系。",
    "L11": "互斥分类的百分比合计应为 100（±1）；请核对分母或是否漏报一类。",
    "L12": "分组样本量之和应与总数闭合；若差额为脱落/剔除，请在流程中写明去向。",
    "L13": "为每次图表引用给出准确编号，并确认材料中包含该图表标题；核对正文描述与图表一致。",
    "L14": "把结论段出现但结果段未报告的主张移回结果章节（或删除）；讨论只解释、不回填新证据。",
}


def _fingerprint(chk: dict) -> tuple:
    def nums(obj):
        if isinstance(obj, bool):
            return []
        if isinstance(obj, dict):
            return [n for v in obj.values() for n in nums(v)]
        if isinstance(obj, list):
            return [n for v in obj for n in nums(v)]
        if isinstance(obj, (int, float)):
            return [round(float(obj), 6)]
        return []
    return (chk.get("check_id"), chk.get("kind"), tuple(sorted(nums(chk.get("observed")))))


def deterministic_rows(check_rows: list[dict], policy: dict, bind_map: dict,
                       index_by_path: dict) -> tuple[list[dict], dict]:
    extra: list[dict] = []
    conflicts: list[dict] = []
    seen: set = set()
    specs = {c["check_id"]: c for c in policy["argument_audit"]["checks"]}
    core_by_id = {i["item_id"]: i for i in policy["core_items"]}
    for chk in check_rows:
        key = _fingerprint(chk)
        if key in seen:
            continue
        seen.add(key)
        cid = chk.get("check_id", "L00")
        bound = bind_map.get(cid)
        if chk.get("status") != "conflict" or not bound:
            continue
        conflicts.append(chk)
        base = core_by_id.get(bound)
        spec = specs.get(cid, {})
        crit = base.get("criticality", "standard") if base else "standard"
        ftype = spec.get("finding_type", "error")
        if ftype not in policy["finding_types"]:
            ftype = "error"
        severity = sg.severity_for(ftype, crit, policy)
        extra.append({
            "item_id": f"{bound}.{cid}",
            "dimension": base["dimension"] if base else "Z5",
            "audit_surface": base["audit_surface"] if base else "argument",
            "criticality": crit,
            "checkpoint_zh": f"确定性检查 {cid}：{chk.get('kind')}（绑定检查点 {bound}）",
            "judgement": ftype,
            "judgement_zh": policy["judgement_levels"][ftype]["zh"],
            "status": policy["judgement_levels"][ftype]["status"],
            "status_zh": policy["status_vocabulary"][
                policy["judgement_levels"][ftype]["status"]]["zh"],
            "finding_type": ftype,
            "finding_type_zh": policy["finding_types"][ftype]["zh"],
            "severity": severity,
            "severity_zh": policy["severity_levels"][severity]["zh"],
            "severity_confirmed": True,
            "reason_zh": (f"确定性复算与原文报告不一致（类型 {ftype}）：{cid} {chk.get('kind')}，"
                          f"observed={json.dumps(chk.get('observed'), ensure_ascii=False)[:260]}，"
                          f"recomputed={json.dumps(chk.get('recomputed'), ensure_ascii=False)[:160]}，"
                          f"限值 {chk.get('limit_key')}={chk.get('limit')}。"
                          + (" " + chk.get("note", "") if chk.get("note") else "")),
            "basis": {"field": f"{cid}@{chk.get('locator')}",
                      "offending_value": chk.get("observed"),
                      "limit": f"{chk.get('limit_key')}={chk.get('limit')} | "
                               f"recomputed={json.dumps(chk.get('recomputed'), ensure_ascii=False)[:120]}"},
            "revision_suggestion": DET_REVISION.get(cid, "按同一规则重新展示算术/口径。"),
            "locator": chk.get("locator", ""),
            "source_path": chk.get("_source_path", ""),
            "evidence": [{"quote": chk.get("context", ""), "locator": chk.get("locator", ""),
                          "source_path": chk.get("_source_path", ""),
                          "evidence_tier": chk.get("tier", 2), "probe_id": f"deterministic:{cid}",
                          "probe_kind": "recompute",
                          "quote_check": ec.check_quote(
                              chk.get("context", ""),
                              index_by_path.get(chk.get("_source_id", "")) or
                              index_by_path.get("ALL") or {},
                              chk.get("locator", ""),
                              policy["thresholds"]["quote_min_chars"])}],
            "finding_source": "deterministic_recompute",
            "abstain": False, "abstain_reason": "", "recheck_reason": "",
            "deterministic_check": {k: chk.get(k) for k in
                                    ("check_id", "kind", "status", "observed", "recomputed",
                                     "limit_key", "limit", "note")},
        })
    return extra, {"conflicts": conflicts}


# ---------------------------------------------------------------- case intake
def out_of_scope(case: dict) -> list[str]:
    out: list[str] = []
    for key in OUT_OF_SCOPE_KEYS:
        value = case.get(key)
        if isinstance(value, list):
            out.extend(str(x) for x in value)
        elif isinstance(value, dict):
            out.extend(str(k) for k, v in value.items() if v)
        elif isinstance(value, str):
            out.append(value)
    return out


def contract_fields(case: dict) -> list[str]:
    for key in ("output_contract", "output_schema", "result_contract", "outputContract"):
        contract = case.get(key)
        if isinstance(contract, dict):
            req = contract.get("required")
            if isinstance(req, list):
                return [str(x) for x in req]
            props = contract.get("properties")
            if isinstance(props, dict):
                return [str(x) for x in props.keys()]
    return []


CONTRACT_SYNONYMS = {
    "case_id": "case_id", "status": "status", "result": "result", "review": "result",
    "review_report": "result.review_report", "report": "result.review_report",
    "findings": "result.review_report", "issues": "result.review_report",
    "comments": "result.review_report", "review_items": "result.review_report",
    "checklist": "result.review_report", "rows": "result.review_report",
    "evidence": "evidence", "evidence_and_boundaries": "result.evidence_and_boundaries",
    "boundaries": "result.evidence_and_boundaries", "sources": "evidence.source_register",
    "uncertainties": "uncertainties", "pending": "result.evidence_and_boundaries.pending_recheck",
    "changes": "changes", "change_log": "changes", "changes_log": "changes",
    "summary": "result.summary", "verdict": "result.manuscript_verdict.verdict",
    "severity_summary": "result.manuscript_verdict.severity_counts",
    "result_status": "result.run_status", "run_status": "result.run_status",
    "reviewed_checks": "result.review_report", "coverage": "result.review_completeness",
    "grading": "result.grades", "argument_audit": "evidence.deterministic_audit",
    "checked_pass": "result.run_status.passed", "problems": "result.run_status.problems",
    "pending_recheck": "result.run_status.pending_recheck",
    "not_checked": "result.run_status.not_checked",
    "claims": "result.review_report.claims",
}


def resolve_pointer(payload: dict, pointer: str):
    node = payload
    for part in pointer.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return None
    return node


# ---------------------------------------------------------------------- build
def build(case: dict, case_path: pathlib.Path, policy: dict, policy_sha: str,
          spec_path: str = "") -> dict:
    entries, notes = inventory(case, case_path)
    thresholds = policy["thresholds"]
    depth = material_depth(entries, case, int(thresholds.get("full_text_min_chars", 1200)))
    indexes: dict[str, dict] = {}
    for entry in entries:
        tier_hint = 4 if entry["role"] in {"metadata", "case"} else None
        index = ec.build_index(entry["text"], entry["source_id"], entry["path"],
                               default_tier=tier_hint)
        indexes[entry["source_id"]] = index
    readable_docs = [e for e in entries if e["text"] and e["role"] not in {"case", "metadata"}]
    readable = [e for e in entries if e["text"]]
    combined: dict = {"source_id": "ALL", "source_path": "", "chunks": [], "chars": 0,
                      "norm_all": "", "has_page_markers": False, "default_tier": 2}
    for entry in readable:
        readable_index = indexes[entry["source_id"]]
        for chunk in readable_index["chunks"]:
            combined["chunks"].append({**chunk, "source_path": entry["path"],
                                       "chunk_id": f"{entry['source_id']}-{chunk['chunk_id']}"})
        combined["chars"] += readable_index["chars"]
    combined["norm_all"] = "".join(c["norm"] for c in combined["chunks"])
    combined["has_page_markers"] = any(indexes[e["source_id"]]["has_page_markers"] for e in readable)
    for i, chunk in enumerate(combined["chunks"]):
        chunk["document_position"] = i
    unreadable = not readable_docs

    genre = detect_genre(entries, policy)
    profile = next(p for p in policy["genre_profiles"] if p["profile_id"] == genre["profile_id"])
    applicability = policy.get("genre_applicability", {})
    profile_na = set(applicability.get("profiles", {}).get(genre["profile_id"], {})
                     .get("not_applicable", []))
    covered_by = applicability.get("covered_by", {}).get(genre["profile_id"], {})
    skip = set(out_of_scope(case)) | profile_na
    na_reason = {}
    for item_id in profile_na:
        cover = covered_by.get(item_id, [])
        na_reason[item_id] = ("按体裁剖面 " + genre["profile_id"] +
                              " 该关切在方法学/结构上不适用；由体裁特有检查点 " +
                              ("、".join(cover) if cover else "同一剖面的其他检查点") +
                              " 覆盖（规则 A10）。")

    # ---- core rows
    rows: list[dict] = []
    for item in policy["core_items"]:
        if item["item_id"] in skip:
            rows.append({
                "item_id": item["item_id"], "dimension": item["dimension"],
                "audit_surface": item["audit_surface"], "criticality": item["criticality"],
                "checkpoint_zh": item["title_zh"], "judgement": "not_applicable",
                "judgement_zh": policy["judgement_levels"]["not_applicable"]["zh"],
                "status": "not_applicable", "status_zh": "不适用", "finding_type": "none",
                "finding_type_zh": policy["finding_types"]["none"]["zh"], "severity": "none",
                "severity_zh": "无", "severity_confirmed": True,
                "reason_zh": na_reason.get(item["item_id"]) or
                             "案例声明该检查点超出范围（规则 A10），不计入分母。",
                "basis": {"field": ("genre_profile_not_applicable"
                                    if item["item_id"] in profile_na else "case.out_of_scope"),
                          "offending_value": item["item_id"],
                          "limit": na_reason.get(item["item_id"], "declared out of scope")},
                "revision_suggestion": "",
                "locator": "", "source_path": "", "evidence": [],
                "finding_source": "scope_declaration",
                "abstain": False, "abstain_reason": "", "recheck_reason": ""})
            continue
        rows.append(build_row(item, combined, policy, depth, unreadable))
    # ---- genre-specific rows
    for cp in profile.get("checkpoints", []):
        item = {"item_id": cp["checkpoint_id"], "dimension": "T",
                "audit_surface": "argument", "criticality": cp["criticality"],
                "title_zh": f"〔{profile['name_zh']}〕{cp['title_zh']}",
                "positive_probes": cp["positive_probes"], "defect_probes": cp["defect_probes"],
                "revision_hint": cp["revision_hint"]}
        if cp["checkpoint_id"] in skip:
            continue
        if unreadable or (depth != "full_text" and not any(
                ec.find_in_chunks(combined, p["regex"], 10)
                for p in cp["positive_probes"] + cp["defect_probes"])):
            judged = {"judgement": "not_checked", "finding_type": "none", "chosen": None,
                      "reason_zh": f"体裁特有检查点 {cp['checkpoint_id']} 需要完整正文/表格；"
                                   f"本次材料深度为 {depth}，未检查。"}
            rows.append(_make_forced(item, judged, policy, "T", "argument", cp["criticality"]))
            continue
        rows.append(build_row(item, combined, policy, depth, unreadable,
                              dimension="T", surface="argument", criticality=cp["criticality"],
                              item_id=cp["checkpoint_id"],
                              title_zh=f"〔{profile['name_zh']}〕{cp['title_zh']}"))

    # ---- deterministic argument audit (L01-L14)
    bind_map = {c["check_id"]: c["binds_to"] for c in policy["argument_audit"]["checks"]}
    check_rows: list[dict] = []
    for entry in readable:
        if entry["role"] == "case":
            continue
        sections = aa.split_sections(entry["text"])
        for chk in aa.audit_text(entry["text"], entry["path"], sections, policy):
            chk["_source_path"] = entry["path"]
            chk["_source_id"] = entry["source_id"]
            chk.setdefault("layers", ["text_scan"])
            check_rows.append(chk)
    if spec_path:
        spath = pathlib.Path(spec_path)
        spec_payload, err = load_json(spath) if spath.is_file() else (None, "spec missing")
        if err and spath.is_file():
            notes.append(f"spec 不可读：{err}")
        if isinstance(spec_payload, dict):
            for chk in aa.audit_spec(spec_payload):
                chk.setdefault("_source_path", spath.name)
                chk.setdefault("_source_id", "ALL")
                chk.setdefault("layers", ["agent_claim_spec"])
                check_rows.append(chk)
        else:
            spec_payload = {}
    else:
        spec_payload = {}
    # one register entry per distinct recomputation, listing which layers read it
    merged: list[dict] = []
    by_fingerprint: dict = {}
    for chk in check_rows:
        key = _fingerprint(chk) + (chk.get("status"),)
        if key in by_fingerprint:
            merged[by_fingerprint[key]]["layers"] = sorted(
                set(merged[by_fingerprint[key]].get("layers", []) + chk.get("layers", [])))
            continue
        by_fingerprint[key] = len(merged)
        merged.append(chk)
    check_rows = merged
    extra_rows, det_summary = deterministic_rows(check_rows, policy, bind_map,
                                                 {**indexes, "ALL": combined})
    rows.extend(extra_rows)

    # ---- chain extraction (claims -> warrant -> premise -> evidence)
    chain_payload = {"chain_count": 0, "chains": [], "circular_pairs": [], "voices": {},
                     "node_counts": {}}
    for entry in readable:
        if entry["role"] == "case":
            continue
        part = cx.extract(entry["text"], policy)
        chain_payload["chain_count"] += part["chain_count"]
        chain_payload["chains"].extend([
            {**c, "source_path": entry["path"]} for c in part["chains"][:40]])
        chain_payload["circular_pairs"].extend([
            {**c, "source_path": entry["path"]} for c in part["circular_pairs"][:20]])
        for k, v in part["voices"].items():
            chain_payload["voices"][k] = chain_payload["voices"].get(k, 0) + v
        for k, v in part["node_counts"].items():
            chain_payload["node_counts"][k] = chain_payload["node_counts"].get(k, 0) + v
    chain_payload["note_zh"] = ("论证链抽取结果：claim←warrant←premise←evidence；"
                                "missing_links 列出的环节即为需要人工确认的推理跳跃候选，"
                                "voice 分布用于避免把转述/假设情形误判为作者缺陷（A11）。")
    chain_payload["chains"] = chain_payload["chains"][:120]

    # ---- Agent-declared findings (quote must verify, severity is still derived)
    item_lookup = {i["item_id"]: i for i in policy["core_items"]}
    for prof in policy["genre_profiles"]:
        for cp in prof["checkpoints"]:
            item_lookup.setdefault(cp["checkpoint_id"], {
                "item_id": cp["checkpoint_id"], "dimension": "T", "audit_surface": "argument",
                "criticality": cp["criticality"], "title_zh": cp["title_zh"],
                "revision_hint": cp["revision_hint"]})
    declared = spec_payload.get("findings", []) if isinstance(spec_payload, dict) else []
    if not isinstance(declared, list):
        declared = []
    by_id = {r["item_id"]: r for r in rows}
    for i, finding in enumerate(declared):
        if not isinstance(finding, dict):
            continue
        item_id = str(finding.get("item_id") or "").strip()
        base = item_lookup.get(item_id)
        if not base:
            notes.append(f"spec finding {i + 1}: 未知检查点 {item_id!r}，跳过（不推断该检查点内容）")
            continue
        ft = str(finding.get("finding_type") or "advisory")
        if ft not in policy["finding_types"] or ft == "none":
            notes.append(f"spec finding {i + 1}: 未知 finding_type {ft!r}，按 advisory 记录")
            ft = "advisory"
        quote = finding.get("quote") or ""
        locator = finding.get("locator") or ""
        quote_check = ec.check_quote(quote, combined, locator,
                                     policy["thresholds"]["quote_min_chars"])
        judgement = ft
        extra_reason = ""
        if quote_check.get("status") != "verified":
            judgement = "pending_recheck"
            extra_reason = (f"证据片段校验为 {quote_check['status']}："
                            f"{quote_check.get('reason', '')}；该行封顶为待复核（A05）。")
        # voice guard also applies to Agent-declared findings
        if quote and judgement in {"error", "insufficient_evidence", "norm_violation"}:
            voice = quote_voice(quote, policy)
            if voice != "author_claim":
                judgement = "advisory"
                extra_reason = (extra_reason + f" 声音守卫(A11)：该句为 {voice}，"
                                "不得判定为作者缺陷 → 降级为 advisory。").strip()
            # A free-form finding need not identify a probe; without a specific
            # anchor, a negation somewhere in the quote cannot clear it.
        crit = base.get("criticality", "standard")
        severity = sg.severity_for(judgement, crit, policy)
        new_row = {
            "item_id": item_id, "dimension": base.get("dimension", "T"),
            "audit_surface": base.get("audit_surface", "argument"), "criticality": crit,
            "checkpoint_zh": base.get("title_zh", ""),
            "judgement": judgement,
            "judgement_zh": policy["judgement_levels"][judgement]["zh"],
            "status": policy["judgement_levels"][judgement]["status"],
            "status_zh": policy["status_vocabulary"][
                policy["judgement_levels"][judgement]["status"]]["zh"],
            "finding_type": judgement,
            "finding_type_zh": policy["finding_types"].get(judgement, {}).get("zh", judgement),
            "severity": severity,
            "severity_zh": policy["severity_levels"].get(severity, {}).get("zh", severity),
            "severity_confirmed": judgement != "pending_recheck",
            "reason_zh": (finding.get("justification") or "Agent 从材料中读出并声明的主张。") + (
                " " + extra_reason if extra_reason else ""),
            "basis": {"field": f"agent_finding@{locator or '-'}",
                      "offending_value": (finding.get("offending_value") or quote[:160]),
                      "limit": f"severity_matrix[{judgement}][{crit}]={severity}"
                               + (f" | {extra_reason}" if extra_reason else "")},
            "revision_suggestion": finding.get("revision_suggestion", ""),
            "locator": locator, "source_path": finding.get("source_path", ""),
            "evidence": ([{"quote": quote, "locator": locator,
                           "source_path": finding.get("source_path") or pathlib.Path(spec_path).name,
                           "evidence_tier": quote_check.get("evidence_tier", 2),
                           "probe_id": f"agent:{item_id}", "probe_kind": "agent_finding",
                           "voice": quote_voice(quote, policy) if quote else "",
                           "quote_check": quote_check}] if quote else []),
            "finding_source": "agent_finding",
            "abstain": judgement in {"pending_recheck", "not_checked"},
            "abstain_reason": extra_reason if judgement == "pending_recheck" else "",
            "recheck_reason": extra_reason if judgement == "pending_recheck" else "",
        }
        existing = by_id.get(item_id)
        if existing is not None:
            old_w = policy["severity_levels"].get(existing.get("severity"), {}).get("weight", 0)
            new_w = policy["severity_levels"].get(severity, {}).get("weight", 0)
            promotable = (existing.get("judgement") != "checked_pass"
                          or judgement in {"error", "insufficient_evidence", "norm_violation"})
            if new_w > old_w and promotable:
                new_row["supersedes"] = {"previous_severity": existing.get("severity"),
                                         "previous_judgement": existing.get("judgement")}
                rows[rows.index(existing)] = new_row
                by_id[item_id] = new_row
            elif judgement in {"advisory", "pending_recheck"} and not promotable:
                suffix = "A" if judgement == "advisory" else "R"
                n_extra = sum(1 for x in rows if x["item_id"].startswith(f"{item_id}.{suffix}"))
                new_row["item_id"] = f"{item_id}.{suffix}{n_extra + 1}"
                new_row["checkpoint_zh"] += (
                    "（并存建议性意见，未改写该行的判级）" if judgement == "advisory" else
                    "（片段未通过位置校验，封顶为待复核；未改写该行的判级）")
                rows.append(new_row)
                by_id[new_row["item_id"]] = new_row
            else:
                if not promotable:
                    new_row["reason_zh"] += " （原文未通过片段校验，故未改写该行判级。）"
                existing.setdefault("alternatives", []).append({
                    "finding_source": "agent_finding", "judgement": judgement,
                    "severity": severity, "locator": locator,
                    "reason_zh": new_row["reason_zh"],
                    "note_zh": "同一条目的第二个证据来源，未改变该行判级（A18）。"})
        else:
            rows.append(new_row)
            by_id[item_id] = new_row

    # ---- defensive item_id uniqueness (a second source can never shadow a row)
    seen_ids: dict[str, int] = {}
    for row in rows:
        base = row["item_id"]
        seen_ids[base] = seen_ids.get(base, 0) + 1
        if seen_ids[base] > 1:
            row["item_id"] = f"{base}#{seen_ids[base]}"
            row["reason_zh"] += f" （同一条目的第 {seen_ids[base]} 个来源，已分离 id 以免覆盖。）"

    # ---- grade
    grade = sg.grade(rows, policy)

    # ---- evidence and boundaries (output table row 2)
    abstained = [r for r in rows if r["judgement"] == "pending_recheck"]
    unchecked = [r for r in rows if r["judgement"] == "not_checked"]
    not_applicable = [r for r in rows if r["judgement"] == "not_applicable"]
    boundaries = {
        "boundary_kinds": {
            "error": {"zh": "有正向证据的可判定错误",
                      "count": sum(1 for r in rows if r["finding_type"] == "error")},
            "insufficient_evidence": {"zh": "作者未报告（证据不足）",
                                      "count": sum(1 for r in rows if r["finding_type"] == "insufficient_evidence")},
            "norm_violation": {"zh": "规范问题（有证据）",
                               "count": sum(1 for r in rows if r["finding_type"] == "norm_violation")},
            "advisory": {"zh": "建议性意见",
                         "count": sum(1 for r in rows if r["finding_type"] == "advisory")},
            "pending_recheck": {"zh": "待复核（材料不足以确认）", "count": len(abstained)},
            "not_checked": {"zh": "未检查（材料未提供或不可解析）", "count": len(unchecked)},
            "not_applicable": {"zh": "不适用（题目声明超出范围/体裁不适用）",
                               "count": len(not_applicable)},
        },
        "material_depth": depth,
        "material_notes": notes,
        "pending_recheck": [{"item_id": r["item_id"], "locator": r["locator"],
                             "quote": (r["evidence"][0]["quote"][:160] if r["evidence"] else ""),
                             "severity_if_confirmed": r["severity"],
                             "reason_zh": r["recheck_reason"]} for r in abstained],
        "not_checked": [{"item_id": r["item_id"], "reason_zh": r["reason_zh"]} for r in unchecked],
        "not_applicable": [r["item_id"] for r in not_applicable],
        "quote_verification": {
            "verified": sum(1 for r in rows if (r["evidence"] and
                                                r["evidence"][0]["quote_check"].get("status") == "verified")),
            "misplaced": sum(1 for r in rows if (r["evidence"] and
                                                 r["evidence"][0]["quote_check"].get("status") == "misplaced")),
            "not_found": sum(1 for r in rows if (r["evidence"] and
                                                 r["evidence"][0]["quote_check"].get("status") == "not_found")),
            "unverifiable": sum(1 for r in rows if (r["evidence"] and
                                                    r["evidence"][0]["quote_check"].get("status") == "unverifiable")),
        },
        "misjudgement_guards_applied": [
            {"item_id": r["item_id"], "guard": r["misjudgement_guard"]}
            for r in rows if r.get("misjudgement_guard")],
        "note_zh": "本条区分'错误 / 证据不足 / 规范问题 / 建议'与'待复核 / 未检查 / 不适用'；"
                   "每条判断都带 locator、verbatim quote 与其校验结果。",
    }

    # ---- result-status (output table row 3)
    run_status = {
        "passed": sum(1 for r in rows if r["judgement"] == "checked_pass"),
        "problems": sum(1 for r in rows if r["status"] == "problem"),
        "pending_recheck": len(abstained),
        "not_checked": len(unchecked),
        "not_applicable": len(not_applicable),
        "total_rows": len(rows),
        "by_severity": grade["manuscript_verdict"]["severity_counts"],
        "note_zh": "通过 / 问题 / 待复核 / 未检查 四项即题面要求的结果状态；不凭空补齐缺失信息。",
    }

    uncertainties: list[dict] = []
    counter = {"n": 0}

    def add_uncertainty(scope: str, reason: str, impact: str, resolution: str) -> None:
        counter["n"] += 1
        uncertainties.append({"uncertainty_id": f"U{counter['n']:03d}", "scope": scope,
                              "reason": reason, "impact": impact, "resolution": resolution})

    for r in rows:
        if r["judgement"] == "pending_recheck":
            add_uncertainty(f"{r['item_id']}", r["recheck_reason"] or r["reason_zh"],
                            "该检查点未计入可判定条目；等级由可判定检查点支撑。",
                            "补充可定位的全文/表格/被引文献证据后重跑，或在人工复核中裁决。")
        if r["judgement"] == "not_checked":
            add_uncertainty(f"{r['item_id']}", r["reason_zh"],
                            "该检查点本次未检查，审查覆盖度下降。",
                            "补齐被声明但未提供的材料后重跑。")
    for note in notes:
        add_uncertainty("material", note, "相关材料未参与审查。", "补充材料后重跑。")
    if genre["confidence"] != "declared":
        add_uncertainty("genre", genre["note_zh"],
                        "体裁归类为推断值，体裁特有检查点可能不完整。",
                        "由正文声明确认体裁后重跑。")

    # claims inventory: the author's core claims extracted from the chain layer
    claims = [{"claim_id": f"C{k + 1}", "text": c["claim"]["text"],
               "locator": c["claim"]["locator"], "voice": c["claim"]["voice"],
               "missing_links": c["missing_links"]}
              for k, c in enumerate(chain_payload["chains"][:30])]

    review_report = {
        "rows": rows,
        "row_count": len(rows),
        "claims": claims,
        "claim_count": len(claims),
        "dimensions": policy["dimensions"],
        "audit_surfaces": policy["audit_surfaces"],
        "core_item_count": len(policy["core_items"]),
        "genre_profile": genre,
        "applicability": {"not_applicable_by_profile": sorted(profile_na),
                          "covered_by": covered_by,
                          "declared_out_of_scope": sorted(set(out_of_scope(case))),
                          "rule_zh": applicability.get("rule_zh", "")},
        "fallacy_vocabulary": [{"fallacy_id": f["fallacy_id"], "name_zh": f["name_zh"],
                                "binds_to": f["binds_to"], "deterministic_check":
                                f["deterministic_check"]}
                               for f in policy["fallacy_types"]],
        "note_zh": "逐条问题：位置、缺陷类型、严重度、依据与修改建议。",
    }
    evidence_block = {
        "source_register": [{k: e[k] for k in ("source_id", "path", "role", "kind", "exists",
                                               "chars", "extraction", "sha256", "bytes")}
                            for e in entries],
        "locator_index": {sid: {"default_tier": idx["default_tier"],
                                "has_page_markers": idx["has_page_markers"],
                                "chunks": [{"chunk_id": c["chunk_id"], "locator": c["locator"],
                                            "tier": c["tier"], "heading": c["heading"]}
                                           for c in idx["chunks"][:200]]}
                          for sid, idx in sorted(indexes.items())},
        "deterministic_audit": {"rows": check_rows, "summary": aa.summarise(check_rows),
                                "binding": bind_map,
                                "note_zh": policy["argument_audit"]["note_zh"]},
        "argument_chains": {"summary": {k: chain_payload[k] for k in
                                        ("chain_count", "voices", "node_counts")},
                            "node_types": [n["node_id"] for n in policy["chain"]["node_types"]],
                            "link_rules": policy["chain"]["link_rules"],
                            "chains": chain_payload["chains"][:40],
                            "circular_pairs": chain_payload["circular_pairs"][:10],
                            "note_zh": chain_payload["note_zh"]},
        "misjudgement_table": policy["misjudgement_table"],
        "rubric": {"policy_version": policy["version"], "policy_sha256": policy_sha,
                   "item_ids": [i["item_id"] for i in policy["core_items"]],
                   "genre_checkpoints": {p["profile_id"]: [c["checkpoint_id"] for c in p["checkpoints"]]
                                         for p in policy["genre_profiles"]}},
        "method": ("source-bound, checklist-driven argument/logic review ledger with "
                   "deterministic quantifier/citation/promise recomputation and chain extraction"),
        "artifacts": ["review.md"],
    }
    result = {
        "summary": (f"按 {len(policy['core_items'])} 条核心检查点（5 个审查维度 / 6 类审查面）+ "
                    f"{profile['name_zh']} 体裁特有检查点审查 {len(readable)} 份材料；"
                    f"结果状态 通过 {run_status['passed']} / 问题 {run_status['problems']} / "
                    f"待复核 {run_status['pending_recheck']} / 未检查 {run_status['not_checked']}；"
                    f"稿件判定 {grade['manuscript_verdict']['verdict']}；"
                    f"审查覆盖度 {grade['review_completeness']['coverage']}；"
                    f"论证链 {chain_payload['chain_count']} 条。"),
        "review_report": review_report,
        "evidence_and_boundaries": boundaries,
        "run_status": run_status,
        "review_completeness": grade["review_completeness"],
        "manuscript_verdict": grade["manuscript_verdict"],
        "grades": grade,
        "deterministic_audit": {"rows": check_rows, "summary": aa.summarise(check_rows)},
        "manual_review": {"queue": [u["uncertainty_id"] for u in uncertainties],
                          "pending_high_weight": grade["pending_high_weight"],
                          "note_zh": "人工复核入口：逐条 uncertainty 可改判；改判沉淀为规则/量表修订建议（A18）。"},
    }
    changes = [
        {"artifact": "review.json", "action": "created", "description": "由材料确定性构建的审查账本"},
        {"artifact": "result.json", "action": "created", "description": "按案例 output_contract 映射的结果"},
        {"artifact": "review.md", "action": "created", "description": "同一批数字的人类可读审查单"},
    ]
    if spec_path:
        changes.append({"artifact": "claims.json", "action": "read",
                        "description": "Agent 从材料读出并声明的主张/数值；片段会被复检，严重度仍由矩阵推导"})

    required = contract_fields(case)
    mapped = [f for f in required if f.lower() in CONTRACT_SYNONYMS]
    missing = [f for f in required if f.lower() not in CONTRACT_SYNONYMS]

    ledger = {
        "schema": SCHEMA,
        "case_id": str(case.get("case_id") or case.get("id") or case_path.stem),
        "status": "success",
        "policy": {"version": policy["version"], "sha256": policy_sha},
        "genre": genre,
        "rows": rows,
        "result": result,
        "evidence": evidence_block,
        "uncertainties": uncertainties,
        "changes": changes,
        "notes": notes,
        "contract_conformance": {"required_fields": required, "mapped_fields": mapped,
                                 "missing": missing,
                                 "synonym_map": {k: v for k, v in CONTRACT_SYNONYMS.items()},
                                 "note_zh": "结果保留案例 output_contract 的字段名与 case_id；"
                                            "无法映射的必需字段在 missing 中显式列出。"},
        "operational_issues": notes,
        "deterministic_conflicts": det_summary["conflicts"],
    }
    if unreadable:
        ledger["status"] = "unable_to_determine"
    elif notes or missing:
        ledger["status"] = "partial"
    return ledger


def _make_forced(item: dict, judged: dict, policy: dict, dimension: str, surface: str,
                 criticality: str) -> dict:
    """A row whose judgement was decided by the material's depth, not by a probe."""
    ft = judged["finding_type"]
    severity = policy["severity_levels"].get(
        sg.severity_for(ft, criticality, policy), {}).get("weight")
    return {
        "item_id": item["item_id"], "dimension": dimension, "audit_surface": surface,
        "criticality": criticality, "checkpoint_zh": item["title_zh"],
        "judgement": judged["judgement"],
        "judgement_zh": policy["judgement_levels"][judged["judgement"]]["zh"],
        "status": policy["judgement_levels"][judged["judgement"]]["status"], "status_zh": "未检查",
        "finding_type": ft, "finding_type_zh": policy["finding_types"][ft]["zh"],
        "severity": sg.severity_for(ft, criticality, policy),
        "severity_zh": policy["severity_levels"][sg.severity_for(ft, criticality, policy)]["zh"],
        "severity_confirmed": True, "reason_zh": judged["reason_zh"],
        "basis": {"field": "material-depth", "offending_value": None,
                  "limit": judged["reason_zh"]},
        "revision_suggestion": item.get("revision_hint", ""),
        "locator": "", "source_path": "", "evidence": [],
        "finding_source": "material_depth",
        "abstain": True, "abstain_reason": judged["reason_zh"], "recheck_reason": "",
        "_severity_weight": severity,
    }


# ---------------------------------------------------------------- rendering
def _g(node, *path, default=None):
    for part in path:
        if isinstance(node, dict):
            node = node.get(part)
        else:
            return default
    return node if node is not None else default


def render_markdown(ledger: dict, policy: dict) -> str:
    v = ledger.get("result") or {}
    mv = v.get("manuscript_verdict") or {}
    sc = mv.get("severity_counts") or {"S1": 0, "S2": 0, "S3": 0, "S4": 0}
    rc_ = v.get("review_completeness") or {}
    us = v.get("run_status") or {}
    rr = (v.get("review_report") or {}).get("rows") or []
    eb = v.get("evidence_and_boundaries") or {}
    lines = [f"# 论文逻辑与论证审查单（{ledger['case_id']}）", "",
             f"- 运行状态：`{ledger['status']}`",
             f"- 体裁剖面：{ledger['genre']['name_zh']}（{ledger['genre']['confidence']}）",
             f"- 稿件判定：`{mv.get('verdict')}`"
             f"（S1 {sc['S1']} / S2 {sc['S2']} / S3 {sc['S3']} / S4 {sc['S4']}）",
             f"- 审查覆盖度：{rc_.get('coverage')}（{rc_.get('grade')}）",
             f"- 结果状态：通过 {us.get('passed')} / 问题 {us.get('problems')} / "
             f"待复核 {us.get('pending_recheck')} / 未检查 {us.get('not_checked')} / "
             f"不适用 {us.get('not_applicable')}",
             f"- 策略版本：policy v{ledger['policy']['version']} "
             f"(sha256 {ledger['policy']['sha256'][:16]}…)", "",
             "## 一、审查报告（逐条：位置 / 类型 / 严重度 / 依据 / 修改建议）", "",
             "| 条目 | 审查面 | 维度 | 判断 | 类型 | 严重度 | 位置 | 依据（限值） | 修改建议 |",
             "|---|---|---|---|---|---|---|---|---|"]
    for row in rr:
        lines.append(f"| {row['item_id']} | {row['audit_surface']} | {row['dimension']} | "
                     f"{row['judgement_zh']} | {row['finding_type_zh']} | {row['severity']}"
                     f"{'' if row['severity_confirmed'] else '（待确认）'} | "
                     f"{row['locator'] or '—'} | {str(row['basis']['limit'])[:60].replace('|', '/')} | "
                     f"{row['revision_suggestion'][:70].replace('|', '/')} |")
    lines += ["", "### 严重度与缺陷性质对应（判定矩阵）", "",
              "| finding_type | critical | standard |", "|---|---|---|"]
    matrix = policy["severity_matrix"]
    for ft in ("error", "insufficient_evidence", "norm_violation", "advisory", "pending_recheck"):
        lines.append(f"| {ft} | {matrix[ft]['critical']} | {matrix[ft]['standard']} |")
    lines += ["", "### 每条判断的原文依据（verbatim + 定位校验）", "",
              "| 条目 | 位置 | 层级 | 校验 | 原文片段 |", "|---|---|---|---|---|"]
    for row in rr:
        if not row["evidence"]:
            lines.append(f"| {row['item_id']} | — | — | {row['judgement_zh']} | "
                         f"**{row['reason_zh'][:90]}** |")
            continue
        ev = row["evidence"][0]
        quote = ev["quote"].replace("|", "\\|").replace("\n", " ")[:150]
        lines.append(f"| {row['item_id']} | {ev['locator']} | {ev['evidence_tier']} | "
                     f"{ev['quote_check'].get('status', '')} | {quote} |")
    da = v.get("deterministic_audit") or {"rows": [], "summary": {"checks": 0, "status_counts": {}}}
    lines += ["", "## 二、确定性论证复算（量词/方向/引用/承诺/术语/口径）", "",
              ("- 复算条目 %s：consistent %s / conflict %s / note %s / unverifiable %s" % (
                  (da.get("summary") or {}).get("checks", 0),
                  (da.get("summary") or {}).get("status_counts", {}).get("consistent", 0),
                  (da.get("summary") or {}).get("status_counts", {}).get("conflict", 0),
                  (da.get("summary") or {}).get("status_counts", {}).get("note", 0),
                  (da.get("summary") or {}).get("status_counts", {}).get("unverifiable", 0))),
              "", "| 检查 | 类型 | 状态 | 观测值 | 复算值 | 限值 | 位置 |", "|---|---|---|---|---|---|---|"]
    for chk in (da.get("rows") or []):
        if chk.get("status") in {"note", "unverifiable"} and len(da.get("rows") or []) > 40:
            continue
        lines.append(f"| {chk['check_id']} | {chk['kind']} | {chk['status']} | "
                     f"{str(chk['observed'])[:55].replace('|', '/')} | "
                     f"{str(chk['recomputed'])[:55].replace('|', '/')} | "
                     f"{chk['limit_key']}={chk['limit']} | {chk['locator'][:40]} |")
    ac = (ledger.get("evidence") or {}).get("argument_chains") or {}
    lines += ["", "## 三、论证链抽取（claim ← warrant ← premise ← evidence）", "",
              f"- 链数：{(ac.get('summary') or {}).get('chain_count')}；"
              f"声音分布：{json.dumps((ac.get('summary') or {}).get('voices', {}), ensure_ascii=False)}；"
              f"节点计数：{json.dumps((ac.get('summary') or {}).get('node_counts', {}), ensure_ascii=False)}",
              "", "| 链 | 主张（verbatim） | 缺失环节 | 位置 |", "|---|---|---|---|"]
    for c in (ac.get("chains") or [])[:20]:
        lines.append(f"| {c['claim']['index']} | {c['claim']['text'][:80].replace('|', '/')} | "
                     f"{', '.join(c['missing_links']) or '—'} | {c['claim']['locator']} |")
    lines += ["", "## 四、依据与边界（错误 / 证据不足 / 规范问题 / 建议 / 待复核 / 未检查 / 不适用）", "",
              "| 类别 | 说明 | 计数 |", "|---|---|---|"]
    for kind, item in (eb.get("boundary_kinds") or {}).items():
        lines.append(f"| {kind} | {item['zh']} | {item['count']} |")
    lines += ["", f"材料深度：`{eb['material_depth']}`", "",
              "### 待复核队列（有片段但不足以判定，严重度为'若确认后'）", "",
              "| 条目 | 位置 | 若确认后严重度 | 原因 |", "|---|---|---|---|"]
    for row in (eb.get("pending_recheck") or []):
        lines.append(f"| {row['item_id']} | {row['locator'] or '—'} | {row['severity_if_confirmed']} | "
                     f"{row['reason_zh'][:80]} |")
    lines += ["", "### 未检查队列（材料未提供或不可解析）", "", "| 条目 | 原因 |", "|---|---|"]
    for row in (eb.get("not_checked") or []):
        lines.append(f"| {row['item_id']} | {row['reason_zh'][:100]} |")
    lines += ["", "## 五、结果状态与不确定性与人工复核", "",
              f"- 通过 {v['run_status']['passed']} ｜ 问题 {v['run_status']['problems']} ｜ "
              f"待复核 {v['run_status']['pending_recheck']} ｜ 未检查 {v['run_status']['not_checked']} ｜ "
              f"不适用 {v['run_status']['not_applicable']}", "",
              "| ID | 范围 | 原因 | 影响 | 需要的证据/动作 |", "|---|---|---|---|---|"]
    for u in (ledger.get("uncertainties") or []):
        lines.append(f"| {u['uncertainty_id']} | {u['scope']} | {u['reason'][:60]} | "
                     f"{u['impact'][:45]} | {u['resolution'][:45]} |")
    lines += ["", "> 待复核 / 未检查是评分输出，不是拒答：条目照常列出、只降 coverage、进复核队列。",
              "> 每个 evidence.quote 都是材料文件的原文切片，并由 `evidence_check.py` 独立复检定位。",
              "> 本审查单中的所有数字由 `argument_audit.py` 复算，脚本恒 exit 0，无任何拒答开关。", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- contract map
def map_contract(case: dict, ledger: dict) -> dict:
    payload: dict = {}
    payload["case_id"] = ledger["case_id"]
    payload["status"] = ledger["status"]
    payload["result"] = ledger["result"]
    payload["evidence"] = ledger["evidence"]
    payload["uncertainties"] = ledger["uncertainties"]
    payload["changes"] = ledger["changes"]
    payload["contract_conformance"] = ledger["contract_conformance"]
    payload["notes"] = ledger["notes"]
    required = ledger["contract_conformance"]["required_fields"]
    if required:
        out: dict = {}
        short_map = {"case_id": ledger["case_id"], "status": ledger["status"],
                     "result": ledger["result"], "evidence": ledger["evidence"],
                     "uncertainties": ledger["uncertainties"], "changes": ledger["changes"]}
        for field in required:
            pointer = CONTRACT_SYNONYMS.get(field.lower())
            value = None
            if pointer:
                if len(pointer.split(".")) == 1:
                    value = short_map.get(pointer)
                else:
                    value = resolve_pointer({"result": ledger["result"],
                                             "evidence": ledger["evidence"],
                                             "case_id": ledger["case_id"]}, pointer)
                if value is None:
                    value = resolve_pointer(ledger, pointer)
            out[field] = value
            if value is None:
                out[field + "_note"] = "no mapping in this build; disclosed, never invented"
        for key, value in short_map.items():
            out.setdefault(key, value)
        out.setdefault("contract_conformance", ledger["contract_conformance"])
        out.setdefault("notes", ledger["notes"])
        payload = out
    return payload


# ---------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build an argument/logic review ledger (advisory).")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--policy", default=str(DEFAULT_POLICY))
    ap.add_argument("--spec", default="", help="Agent-authored claims/findings JSON")
    ap.add_argument("--out", default="/app/work/review.json")
    ap.add_argument("--markdown", default="")
    ap.add_argument("--result", default="")
    args = ap.parse_args(argv)

    try:
        policy, policy_sha = load_policy(pathlib.Path(args.policy))
    except Exception as exc:                          # noqa: BLE001
        print(json.dumps({"status": "failed",
                          "note_zh": f"policy 不可读（{type(exc).__name__}）；未产出审查单。"
                                     "（advisory 层，不拒答）"}, ensure_ascii=False))
        return 0

    case_path = pathlib.Path(args.case)
    case, error = load_json(case_path) if case_path.is_file() else (None, "case file not found")
    if error or not isinstance(case, dict):
        ledger = {
            "schema": SCHEMA, "case_id": case_path.stem, "status": "failed",
            "notes": [f"无法读取案例输入：{error}"],
            "policy": {"version": policy["version"], "sha256": policy_sha},
            "genre": {"profile_id": "other", "name_zh": "未能归类", "confidence": "provisional",
                      "hits": 0, "quote": "", "locator": "",
                      "note_zh": "案例输入不可读，未做体裁识别。"},
            "rows": [], "uncertainties": [], "changes": [],
            "result": {"summary": "案例输入不可读，未产出审查单。",
                       "review_report": {"rows": [], "row_count": 0, "claims": []},
                       "evidence_and_boundaries": {"material_depth": "unreadable"},
                       "run_status": {"passed": 0, "problems": 0, "pending_recheck": 0,
                                      "not_checked": 0, "not_applicable": 0, "total_rows": 0},
                       "review_completeness": {"coverage": 0.0, "grade": "insufficient_evidence"},
                       "manuscript_verdict": {"verdict": "insufficient_evidence"},
                       "grades": {}, "deterministic_audit": {"rows": [], "summary": {}}},
            "evidence": {}, "deterministic_conflicts": [],
            "contract_conformance": {"required_fields": [], "mapped_fields": [], "missing": []},
            "operational_issues": [f"case unreadable: {error}"],
        }
    else:
        ledger = build(case, case_path, policy, policy_sha, args.spec)

    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.markdown:
        md = pathlib.Path(args.markdown)
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text(render_markdown(ledger, policy), encoding="utf-8")
    if args.result:
        payload = map_contract(case if isinstance(case, dict) else {}, ledger)
        res = pathlib.Path(args.result)
        res.parent.mkdir(parents=True, exist_ok=True)
        res.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rs = ledger["result"].get("run_status", {})
    print(json.dumps({
        "case_id": ledger["case_id"], "status": ledger["status"],
        "genre_profile": ledger["genre"]["profile_id"],
        "rows": ledger["result"].get("review_report", {}).get("row_count", 0),
        "passed": rs.get("passed"), "problems": rs.get("problems"),
        "pending_recheck": rs.get("pending_recheck"), "not_checked": rs.get("not_checked"),
        "manuscript_verdict": ledger["result"].get("manuscript_verdict", {}).get("verdict"),
        "review_coverage": ledger["result"].get("review_completeness", {}).get("coverage"),
        "deterministic_conflicts": len(ledger.get("deterministic_conflicts", [])),
        "uncertainties": len(ledger["uncertainties"]),
        "out": str(out),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
