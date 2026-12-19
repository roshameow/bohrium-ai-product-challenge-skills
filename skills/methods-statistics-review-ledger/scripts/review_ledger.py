#!/usr/bin/env python3
"""Build a reviewable **research-methods-and-statistics review ledger** from the
actual supplied case material.

Output shape: 检查面/维度 -> 判断 -> 类型 -> 严重度 -> 证据定位 -> 依据 -> 修改建议,
with every judgement anchored to a verbatim slice of a real file, every executed
constant read from `resources/review-policy.json`, and every number the material
reports re-derived by `numeric_audit.py`. "The authors did not report it" is
`insufficient_evidence`; "we were not given the material" is `not_checked`;
neither is a refusal. ABSTAIN / 待复核 / 未检查 are graded outputs.

  python3 scripts/review_ledger.py --case /input/case.json \
      --out /app/work/review.json --markdown /app/work/review.md \
      --result /app/output/result.json --spec /app/work/numeric-claims.json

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
import evidence_check as ec            # noqa: E402
import numeric_audit as na            # noqa: E402
import severity_grade as sg            # noqa: E402

DEFAULT_POLICY = pathlib.Path(__file__).resolve().parent.parent / "resources" / "review-policy.json"
SCHEMA = "methods-statistics-review-ledger/v1"

MATERIAL_KEYS = ("materials", "documents", "files", "inputs", "attachments", "sources")
OUT_OF_SCOPE_KEYS = ("out_of_scope", "not_applicable", "excluded_items", "out_of_scope_items")
DEPTH_KEYS = ("document_depth", "material_depth", "depth", "full_text_available")
ROLE_HINTS = [
    ("table", r"(?i)table|表|figure|图|fig"),
    ("supplement", r"(?i)supplement|appendix|补充|附录"),
    ("protocol", r"(?i)protocol|方案|注册"),
    ("checklist", r"(?i)checklist|清单|guideline|规范"),
    ("statistics_output", r"(?i)statistic|统计|output|模型|回归|analysis"),
    ("metadata", r"(?i)metadata|record|题录|crossref|registry|注册库"),
]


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
            "abs_path": None,   # deliberately not carried: a package must not leak a home path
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
        "abs_path": None,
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


def material_depth(entries: list[dict], case: dict) -> str:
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
    readable = [e for e in docs if e["extraction"] == "native" and e["chars"] >= ec.DEFAULT_TIER * 0 + 2500]
    if readable:
        return "full_text"
    if any(e["extraction"] == "native" and e["chars"] > 0 for e in docs):
        return "abstract_only"
    if docs:
        return "unreadable"
    return "metadata_only"


# ------------------------------------------------------------ design detection
def detect_design(entries: list[dict], policy: dict) -> dict:
    readable = [e for e in entries if e["text"] and e["role"] not in {"metadata", "case"}]
    corpus = "\n\n".join(e["text"] for e in readable)
    best: dict | None = None
    for profile in policy["design_profiles"]:
        rx = profile["detect_regex"]
        try:
            pattern = re.compile(rx)
        except re.error:
            continue
        hits = list(pattern.finditer(corpus))
        if not hits:
            continue
        if best is None or len(hits) > best["hits"]:
            best = {"profile": profile, "hits": len(hits), "match": hits[0].group(0),
                    "offset": hits[0].start()}
    if best is None:
        other = next(p for p in policy["design_profiles"] if p["profile_id"] == "other")
        return {"profile_id": "other", "name_zh": other["name_zh"], "confidence": "provisional",
                "hits": 0, "quote": "", "locator": "", "note_zh":
                "未匹配到任何设计剖面，按 other 剖面执行通用检查点；设计特有检查点无法应用。"}
    # locate the matched design word inside a real chunk so a quote can be cited
    quote, locator = "", ""
    for entry in readable:
        idx = ec.build_index(entry["text"], entry["source_id"], entry["path"])
        found = ec.find_in_chunks(idx, best["profile"]["detect_regex"], policy["thresholds"]["quote_max_chars"])
        if found:
            quote, locator = found[0]["quote"], found[0]["locator"]
            break
    declared = bool(re.search(r"(?i)(研究设计|study design|研究类型)", corpus))
    return {"profile_id": best["profile"]["profile_id"], "name_zh": best["profile"]["name_zh"],
            "confidence": "declared" if declared else "inferred", "hits": best["hits"],
            "quote": quote, "locator": locator,
            "note_zh": ("设计剖面由材料中的设计声明确定。" if declared else
                        "设计剖面由材料用词推断，未发现显式设计声明；类型特有检查点按推断执行。")}


# ------------------------------------------------------------------- judging
def judge_item(item: dict, index: dict, policy: dict, depth: str, unreadable: bool) -> dict:
    thresholds = policy["thresholds"]
    max_chars = thresholds["quote_max_chars"]
    met_tier_max = thresholds["met_tier_max"]
    defect_hits = []
    for probe in item.get("defect_probes", []):
        for hit in ec.find_in_chunks(index, probe["regex"], max_chars):
            hit = {**hit, "probe_id": probe["probe_id"], "probe_kind": "defect",
                   "finding_type": probe.get("finding_type", "insufficient_evidence"),
                   "note": probe.get("note", "")}
            defect_hits.append(hit)
            break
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


def basis_of(item: dict, judged: dict) -> dict:
    chosen = judged.get("chosen")
    ft = judged.get("finding_type", "none")
    if not chosen:
        return {"field": "-", "offending_value": None,
                "limit": ("材料深度不足以支撑判定" if judged["judgement"] == "not_checked"
                          else f"未检出该检查点所需的报告类别（finding_type={ft}）")}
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
    quote_check = {"status": "unverifiable", "reason": "no evidence quote",
                   "checked_locator": ""}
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
    severity = sg.severity_for(ft, crit, policy)
    confirmed = judged["judgement"] != "pending_recheck"
    row = {
        "item_id": item_id or item["item_id"],
        "dimension": dimension or item.get("dimension", "D5"),
        "audit_surface": surface or item.get("audit_surface", "statistics"),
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
        "basis": basis_of(item, judged),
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
            "quote_check": quote_check,
        }] if chosen else []),
        "finding_source": "probe",
        "abstain": judged["judgement"] in {"pending_recheck", "not_checked"},
        "abstain_reason": judged["reason_zh"] if judged["judgement"] in
                          {"pending_recheck", "not_checked"} else "",
        "recheck_reason": judged["reason_zh"] if judged["judgement"] == "pending_recheck" else "",
    }
    if severity == "none":
        row["severity_confirmed"] = True
    if judged["judgement"] == "insufficient_evidence":
        # "the authors did not report it" must itself be reproducible. When no probe
        # hit at all, record the probes that were searched; when a defect probe hit,
        # the quoted passage is the evidence and the probe list is the audit trail.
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


# ------------------------------------------------------------ numeric binding
NUMERIC_REVISION = {
    "N01": "让百分比与分子/分母同源：同一行的百分比一律由同一组 k/n 计算，并标注分母。",
    "N02": "差值类估计量的 95% CI 必须关于点估计对称；若明显不对称，说明区间口径（比值尺度）未写清。",
    "N03": "由估计量与区间反推的标准误与正文报告的标准误/精确 P 值不一致，需统一口径并给出标准误。",
    "N04": "复核 χ² 与自由度：自由度应与所列联列表的 (r-1)(c-1) 一致，并给出精确 P 值。",
    "N05": "复核 t 统计量与自由度，按自由度重新给出精确 P 值。",
    "N06": "复核 F 统计量与两个自由度，按 F 分布重新给出精确 P 值。",
    "N07": "比值比的区间应在 log 尺度上关于点估计对称；请核对点估计与区间的出处。",
    "N08": "样本量估算与所声明的 α/把握度/效应量不自洽；给出效应量来源并按同一公式展示算术。",
    "N09": "多重比较需声明族与校正方法（或说明为何无需校正），并给出校正后阈值/调整 P 值。",
    "N10": "分组样本量之和与报告的总 N 不一致；给出丢失/剔除的去向使流程闭合。",
    "N11": "互斥分类的百分比合计应为 100（±1）；请核对分母或是否漏报一类。",
    "N12": "同一指标出现两种单位而未给出换算；请统一单位或标注换算关系。",
}


def _numeric_fingerprint(chk: dict) -> tuple:
    """Two layers (text scanning and the Agent's spec) can read the same number;
    the fingerprint of the rounded observed values collapses them into one row."""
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
    return (chk.get("check_id"), tuple(sorted(nums(chk.get("observed")))))


def numeric_rows(check_rows: list[dict], policy: dict, bind_map: dict, index_by_path: dict) -> tuple[list[dict], dict]:
    extra: list[dict] = []
    conflicts: list[dict] = []
    seen: set = set()
    for chk in check_rows:
        key = _numeric_fingerprint(chk)
        if key in seen:
            continue
        seen.add(key)
        cid = chk.get("check_id", "N00")
        bound = bind_map.get(cid)
        if chk.get("status") != "conflict" or not bound:
            continue
        conflicts.append(chk)
        base = next((i for i in policy["core_items"] if i["item_id"] == bound), None)
        crit = base.get("criticality", "standard") if base else "critical"
        declared = next((c.get("finding_type", "error") for c in policy["numeric_audit"]["checks"]
                         if c["check_id"] == cid), None)
        if declared is None:
            declared = next((c.get("finding_type", "error")
                             for c in policy["numeric_audit"]["extra_arithmetic"]
                             if c["check_id"] == cid), "error")
        ftype = declared if declared in policy["finding_types"] else "error"
        severity = sg.severity_for(ftype, crit, policy)
        extra.append({
            "item_id": f"{bound}.{cid}",
            "dimension": base["dimension"] if base else "D5",
            "audit_surface": base["audit_surface"] if base else "fact",
            "criticality": crit,
            "checkpoint_zh": f"数值复算 {cid}：{chk.get('kind')}（绑定检查点 {bound}）",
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
            "reason_zh": (f"确定性复算与原文报告不一致（类型 {ftype}）："
                          f"{chk.get('check_id')} {chk.get('kind')}，"
                          f"observed={chk.get('observed')}，recomputed={chk.get('recomputed')}，"
                          f"限值 {chk.get('limit_key')}={chk.get('limit')}。"),
            "basis": {"field": f"{chk.get('check_id')}@{chk.get('locator')}",
                      "offending_value": chk.get("observed"),
                      "limit": f"{chk.get('limit_key')}={chk.get('limit')} | "
                               f"recomputed={chk.get('recomputed')}"},
            "revision_suggestion": NUMERIC_REVISION.get(cid, "按同一公式重新展示算术。"),
            "locator": chk.get("locator", ""),
            "source_path": chk.get("_source_path", ""),
            "evidence": [{"quote": chk.get("context", ""), "locator": chk.get("locator", ""),
                          "source_path": chk.get("_source_path", ""),
                          "evidence_tier": chk.get("tier", 2), "probe_id": f"numeric:{cid}",
                          "probe_kind": "recompute",
                          "quote_check": ec.check_quote(
                              chk.get("context", ""),
                              index_by_path.get(chk.get("_source_id", "")) or
                              index_by_path.get("ALL") or {},
                              chk.get("locator", ""),
                              policy["thresholds"]["quote_min_chars"])}],
            "finding_source": "numeric_recompute",
            "abstain": False, "abstain_reason": "", "recheck_reason": "",
            "numeric_check": {k: chk.get(k) for k in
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
    "grading": "result.grades", "numeric_audit": "evidence.numeric_audit",
    "checked_pass": "result.run_status.passed",
    "problems": "result.run_status.problems",
    "pending_recheck": "result.run_status.pending_recheck",
    "not_checked": "result.run_status.not_checked",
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
    depth = material_depth(entries, case)
    thresholds = policy["thresholds"]
    indexes: dict[str, dict] = {}
    for entry in entries:
        tier_hint = 4 if entry["role"] in {"metadata", "case"} else None
        index = ec.build_index(entry["text"], entry["source_id"], entry["path"],
                              default_tier=tier_hint)
        indexes[entry["source_id"]] = index
    # one shared index so a probe can cite any material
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

    design = detect_design(entries, policy)
    profile = next(p for p in policy["design_profiles"] if p["profile_id"] == design["profile_id"])
    applicability = policy.get("domain_applicability", {})
    profile_na = set(applicability.get("profiles", {}).get(design["profile_id"], {})
                     .get("not_applicable", []))
    covered_by = applicability.get("covered_by", {}).get(design["profile_id"], {})
    skip = set(out_of_scope(case)) | profile_na
    na_reason = {}
    for item_id in profile_na:
        cover = covered_by.get(item_id, [])
        na_reason[item_id] = ("按设计剖面 " + design["profile_id"] +
                              " 该方法学关切不适用；由类型特有检查点 " +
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
                "basis": {"field": ("design_profile_not_applicable"
                                    if item["item_id"] in profile_na else "case.out_of_scope"),
                          "offending_value": item["item_id"],
                          "limit": na_reason.get(item["item_id"], "declared out of scope")},
                "revision_suggestion": "",
                "locator": "", "source_path": "", "evidence": [],
                "finding_source": "scope_declaration",
                "abstain": False, "abstain_reason": "", "recheck_reason": ""})
            continue
        rows.append(build_row(item, combined, policy, depth, unreadable))
    # ---- design-specific rows
    if profile["checkpoints"]:
        for cp in profile["checkpoints"]:
            item = {"item_id": cp["checkpoint_id"], "dimension": "T",
                    "audit_surface": "design", "criticality": cp["criticality"],
                    "title_zh": f"〔{profile['name_zh']}〕{cp['title_zh']}",
                    "positive_probes": cp["positive_probes"], "defect_probes": cp["defect_probes"],
                    "revision_hint": cp["revision_hint"],
                    "evidence_preference": {"prefer_tier": 2, "prefer_section": "method|方法|设计"}}
            if cp["checkpoint_id"] in skip:
                continue
            if unreadable or (depth != "full_text" and not any(
                    ec.find_in_chunks(combined, p["regex"], 10)
                    for p in cp["positive_probes"] + cp["defect_probes"])):
                judged = {"judgement": "not_checked", "finding_type": "none", "chosen": None,
                          "reason_zh": f"设计特有检查点 {cp['checkpoint_id']} 需要完整正文/表格；"
                                       f"本次材料深度为 {depth}，未检查。"}
                rows.append(_make_forced(item, judged, policy, "T", "design", cp["criticality"]))
                continue
            rows.append(build_row(item, combined, policy, depth, unreadable,
                                  dimension="T", surface="design", criticality=cp["criticality"],
                                  item_id=cp["checkpoint_id"],
                                  title_zh=f"〔{profile['name_zh']}〕{cp['title_zh']}"))

    # ---- numeric recomputation
    bind_map = {c["check_id"]: c["binds_to"] for c in policy["numeric_audit"]["checks"]}
    for c in policy["numeric_audit"]["extra_arithmetic"]:
        bind_map.setdefault(c["check_id"], c["binds_to"])
    check_rows: list[dict] = []
    for entry in readable:
        if entry["role"] == "case":
            continue
        for chk in na.audit_text(entry["text"], entry["path"]):
            chk["_source_path"] = entry["path"]
            chk["_source_id"] = entry["source_id"]
            check_rows.append(chk)
    for chk in check_rows:
        chk.setdefault("layers", ["text_scan"])
    by_fingerprint: dict = {}
    spec = None
    if spec_path:
        spath = pathlib.Path(spec_path)
        if spath.is_file():
            spec, err = load_json(spath)
            if err:
                notes.append(f"spec 不可读：{err}")
        if isinstance(spec, dict):
            for chk in na.audit_spec(spec):
                chk.setdefault("_source_path", pathlib.Path(spec_path).name)
                chk.setdefault("layers", ["agent_finding_spec"])
                check_rows.append(chk)
    # one register entry per distinct recomputation, listing which layers read it
    merged: list[dict] = []
    for chk in check_rows:
        key = _numeric_fingerprint(chk) + (chk.get("status"),)
        if key in by_fingerprint:
            merged[by_fingerprint[key]]["layers"] = sorted(
                set(merged[by_fingerprint[key]].get("layers", []) + chk.get("layers", [])))
            continue
        by_fingerprint[key] = len(merged)
        merged.append(chk)
    check_rows = merged
    extra_rows, numeric_summary = numeric_rows(check_rows, policy, bind_map,
                                               {**indexes, "ALL": combined})
    rows.extend(extra_rows)
    if not isinstance(spec, dict):
        spec = {}

    # ---- Agent-declared findings (quote must verify, severity is still derived)
    item_lookup = {i["item_id"]: i for i in policy["core_items"]}
    for profile2 in policy["design_profiles"]:
        for cp in profile2["checkpoints"]:
            item_lookup.setdefault(cp["checkpoint_id"], {
                "item_id": cp["checkpoint_id"], "dimension": "T", "audit_surface": "design",
                "criticality": cp["criticality"], "title_zh": cp["title_zh"],
                "revision_hint": cp["revision_hint"]})
    declared_findings = spec.get("findings", []) if isinstance(spec, dict) else []
    if not isinstance(declared_findings, list):
        declared_findings = []
    by_id = {r["item_id"]: r for r in rows}
    for i, finding in enumerate(declared_findings):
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
        crit = base.get("criticality", "standard")
        severity = sg.severity_for(judgement, crit, policy)
        new_row = {
            "item_id": item_id, "dimension": base.get("dimension", "T"),
            "audit_surface": base.get("audit_surface", "design"), "criticality": crit,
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
                      "offending_value": (finding.get("offending_value")
                                          or quote[:160]),
                      "limit": f"severity_matrix[{judgement}][{crit}]={severity}"
                               + (f" | {extra_reason}" if extra_reason else "")},
            "revision_suggestion": finding.get("revision_suggestion", ""),
            "locator": locator, "source_path": finding.get("source_path", ""),
            "evidence": ([{"quote": quote, "locator": locator,
                           "source_path": finding.get("source_path") or pathlib.Path(spec_path).name,
                           "evidence_tier": quote_check.get("evidence_tier", 2),
                           "probe_id": f"agent:{item_id}", "probe_kind": "agent_finding",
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
                    "note_zh": "同一条目的第二个证据来源，未改变该行判级。"})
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
            "error": {"zh": "有正向证据的可判定错误", "count": sum(1 for r in rows if r["finding_type"] == "error")},
            "insufficient_evidence": {"zh": "作者未报告（证据不足）",
                                      "count": sum(1 for r in rows if r["finding_type"] == "insufficient_evidence")},
            "norm_violation": {"zh": "规范问题（有证据）",
                               "count": sum(1 for r in rows if r["finding_type"] == "norm_violation")},
            "advisory": {"zh": "建议性意见",
                         "count": sum(1 for r in rows if r["finding_type"] == "advisory")},
            "pending_recheck": {"zh": "待复核（材料不足以确认）", "count": len(abstained)},
            "not_checked": {"zh": "未检查（材料未提供或不可解析）", "count": len(unchecked)},
            "not_applicable": {"zh": "不适用（题目声明超出范围）", "count": len(not_applicable)},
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
            add_uncertainty(f"{r['item_id']}",
                            r["recheck_reason"] or r["reason_zh"],
                            "该检查点未计入可判定条目；等级由可判定检查点支撑。",
                            "补充可定位的全文/表格证据后重跑，或在人工复核中裁决。")
        if r["judgement"] == "not_checked":
            add_uncertainty(f"{r['item_id']}", r["reason_zh"],
                            "该检查点本次未检查，审查覆盖度下降。",
                            "补齐被声明但未提供的材料后重跑。")
    for note in notes:
        add_uncertainty("material", note, "相关材料未参与审查。", "补充材料后重跑。")
    if design["confidence"] != "declared":
        add_uncertainty("design", design["note_zh"],
                        "设计归类为推断值，类型特有检查点可能不完整。",
                        "由正文方法学段落确认设计类型后重跑。")

    review_report = {
        "rows": rows,
        "row_count": len(rows),
        "dimensions": policy["dimensions"],
        "audit_surfaces": policy["audit_surfaces"],
        "core_item_count": len(policy["core_items"]),
        "design_profile": design,
        "applicability": {"not_applicable_by_profile": sorted(profile_na),
                          "covered_by": covered_by,
                          "declared_out_of_scope": sorted(set(out_of_scope(case))),
                          "rule_zh": applicability.get("rule_zh", "")},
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
        "numeric_audit": {"rows": check_rows, "summary": na.summarise(check_rows),
                          "binding": bind_map,
                          "note_zh": policy["numeric_audit"]["note_zh"]},
        "rubric": {"policy_version": policy["version"], "policy_sha256": policy_sha,
                   "item_ids": [i["item_id"] for i in policy["core_items"]],
                   "design_checkpoints": {p["profile_id"]: [c["checkpoint_id"] for c in p["checkpoints"]]
                                          for p in policy["design_profiles"]}},
        "method": "source-bound, checklist-driven methods/statistics review ledger with deterministic recomputation",
        "artifacts": ["review.md"],
    }
    result = {
        "summary": (f"按 {len(policy['core_items'])} 条核心检查点（5 个检查面 / 6 类审查面）+ "
                    f"{profile['name_zh']} 类型特有检查点审查 {len(readable)} 份材料；"
                    f"结果状态 通过 {run_status['passed']} / 问题 {run_status['problems']} / "
                    f"待复核 {run_status['pending_recheck']} / 未检查 {run_status['not_checked']}；"
                    f"稿件判定 {grade['manuscript_verdict']['verdict']}；"
                    f"审查覆盖度 {grade['review_completeness']['coverage']}。"),
        "review_report": review_report,
        "evidence_and_boundaries": boundaries,
        "run_status": run_status,
        "review_completeness": grade["review_completeness"],
        "manuscript_verdict": grade["manuscript_verdict"],
        "grades": grade,
        "numeric_audit": {"rows": check_rows, "summary": na.summarise(check_rows)},
        "manual_review": {"queue": [u["uncertainty_id"] for u in uncertainties],
                          "pending_high_weight": grade["pending_high_weight"],
                          "note_zh": "人工复核入口：逐条 uncertainty 可改判；改判沉淀为规则/量表修订建议（A16）。"},
    }
    changes = [
        {"artifact": "review.json", "action": "created", "description": "由材料确定性构建的审查账本"},
        {"artifact": "result.json", "action": "created", "description": "按案例 output_contract 映射的结果"},
        {"artifact": "review.md", "action": "created", "description": "同一批数字的人类可读审查单"},
    ]
    if spec_path:
        changes.append({"artifact": "numeric-claims.json", "action": "read",
                        "description": "Agent 从材料读出并声明的数值主张；由 numeric_audit 确定性复算"})

    required = contract_fields(case)
    mapped = [f for f in required if f.lower() in CONTRACT_SYNONYMS]
    missing = [f for f in required if f.lower() not in CONTRACT_SYNONYMS]

    ledger = {
        "schema": SCHEMA,
        "case_id": str(case.get("case_id") or case.get("id") or case_path.stem),
        "status": "success",
        "policy": {"version": policy["version"], "sha256": policy_sha},
        "design": design,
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
        "numeric_conflicts": numeric_summary["conflicts"],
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
        "revision_suggestion": "", "locator": "", "source_path": "", "evidence": [],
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
    lines = [f"# 研究方法与统计审查单（{ledger['case_id']}）", "",
             f"- 运行状态：`{ledger['status']}`",
             f"- 设计剖面：{ledger['design']['name_zh']}（{ledger['design']['confidence']}）",
             f"- 稿件判定：`{mv.get('verdict')}`"
             f"（S1 {sc['S1']} / S2 {sc['S2']} / S3 {sc['S3']} / S4 {sc['S4']}）",
             f"- 审查覆盖度：{rc_.get('coverage')}（{rc_.get('grade')}）",
             f"- 结果状态：通过 {us.get('passed')} / 问题 {us.get('problems')} / "
             f"待复核 {us.get('pending_recheck')} / 未检查 {us.get('not_checked')} / "
             f"不适用 {us.get('not_applicable')}",
             f"- 策略版本：policy v{ledger['policy']['version']} "
             f"(sha256 {ledger['policy']['sha256'][:16]}…)", "",
             "## 一、审查报告（逐条：位置 / 类型 / 严重度 / 依据 / 修改建议）", "",
             "| 条目 | 检查面 | 维度 | 判断 | 类型 | 严重度 | 位置 | 依据（限值） | 修改建议 |",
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
    nt = v.get("numeric_audit") or {"rows": [], "summary": {"checks": 0, "status_counts": {}}}
    lines += ["", "## 二、数值复算（把材料里的数字真的算一遍）", "",
              ("- 复算条目 %s：consistent %s / conflict %s / note %s / unverifiable %s" % (
                  (nt.get("summary") or {}).get("checks", 0),
                  (nt.get("summary") or {}).get("status_counts", {}).get("consistent", 0),
                  (nt.get("summary") or {}).get("status_counts", {}).get("conflict", 0),
                  (nt.get("summary") or {}).get("status_counts", {}).get("note", 0),
                  (nt.get("summary") or {}).get("status_counts", {}).get("unverifiable", 0))),
              "", "| 检查 | 类型 | 状态 | 观测值 | 复算值 | 限值 | 位置 |", "|---|---|---|---|---|---|---|"]
    for chk in (nt.get("rows") or []):
        if chk.get("status") == "unverifiable" and len(nt.get("rows") or []) > 40:
            continue
        lines.append(f"| {chk['check_id']} | {chk['kind']} | {chk['status']} | "
                     f"{str(chk['observed'])[:55].replace('|', '/')} | "
                     f"{str(chk['recomputed'])[:55].replace('|', '/')} | "
                     f"{chk['limit_key']}={chk['limit']} | {chk['locator'][:40]} |")
    b = eb
    lines += ["", "## 三、依据与边界（错误 / 证据不足 / 规范问题 / 建议 / 待复核 / 未检查 / 不适用）", "",
              "| 类别 | 说明 | 计数 |", "|---|---|---|"]
    for kind, item in (b.get("boundary_kinds") or {}).items():
        lines.append(f"| {kind} | {item['zh']} | {item['count']} |")
    lines += ["", f"材料深度：`{b['material_depth']}`", "",
              "### 待复核队列（有片段但不足以判定，严重度为'若确认后'）", "",
              "| 条目 | 位置 | 若确认后严重度 | 原因 |", "|---|---|---|---|"]
    for row in (b.get("pending_recheck") or []):
        lines.append(f"| {row['item_id']} | {row['locator'] or '—'} | {row['severity_if_confirmed']} | "
                     f"{row['reason_zh'][:80]} |")
    lines += ["", "### 未检查队列（材料未提供或不可解析）", "", "| 条目 | 原因 |", "|---|---|"]
    for row in (b.get("not_checked") or []):
        lines.append(f"| {row['item_id']} | {row['reason_zh'][:100]} |")
    lines += ["", "## 四、结果状态与不确定性与人工复核", "",
              f"- 通过 {v['run_status']['passed']} ｜ 问题 {v['run_status']['problems']} ｜ "
              f"待复核 {v['run_status']['pending_recheck']} ｜ 未检查 {v['run_status']['not_checked']} ｜ "
              f"不适用 {v['run_status']['not_applicable']}", "",
              "| ID | 范围 | 原因 | 影响 | 需要的证据/动作 |", "|---|---|---|---|---|"]
    for u in (ledger.get("uncertainties") or []):
        lines.append(f"| {u['uncertainty_id']} | {u['scope']} | {u['reason'][:60]} | "
                     f"{u['impact'][:45]} | {u['resolution'][:45]} |")
    lines += ["", "> 待复核 / 未检查是评分输出，不是拒答：条目照常列出、只降 coverage、进复核队列。",
              "> 每个 evidence.quote 都是材料文件的原文切片，并由 `evidence_check.py` 独立复检定位。",
              "> 本示例/运行中的所有数字由 `numeric_audit.py` 复算，脚本恒 exit 0，无任何拒答开关。", ""]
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
                short = pointer.split(".")[0]
                if len(pointer.split(".")) == 1:
                    value = short_map.get(pointer)
                else:
                    value = resolve_pointer({"result": ledger["result"],
                                             "evidence": ledger["evidence"],
                                             "case_id": ledger["case_id"]},
                                            pointer)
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
    ap = argparse.ArgumentParser(description="Build a methods/statistics review ledger (advisory).")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--policy", default=str(DEFAULT_POLICY))
    ap.add_argument("--spec", default="", help="Agent-authored numeric claims JSON")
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
            "design": {"profile_id": "other", "name_zh": "未能归类", "confidence": "provisional",
                       "hits": 0, "quote": "", "locator": "",
                       "note_zh": "案例输入不可读，未做设计识别。"},
            "rows": [], "uncertainties": [], "changes": [],
            "result": {"summary": "案例输入不可读，未产出审查单。",
                       "review_report": {"rows": [], "row_count": 0},
                       "evidence_and_boundaries": {"material_depth": "unreadable"},
                       "run_status": {"passed": 0, "problems": 0, "pending_recheck": 0,
                                      "not_checked": 0, "not_applicable": 0, "total_rows": 0},
                       "review_completeness": {"coverage": 0.0, "grade": "insufficient_evidence"},
                       "manuscript_verdict": {"verdict": "insufficient_evidence"},
                       "grades": {}, "numeric_audit": {"rows": [], "summary": {}}},
            "evidence": {}, "numeric_conflicts": [],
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
        "design_profile": ledger["design"]["profile_id"],
        "rows": ledger["result"].get("review_report", {}).get("row_count", 0),
        "passed": rs.get("passed"), "problems": rs.get("problems"),
        "pending_recheck": rs.get("pending_recheck"), "not_checked": rs.get("not_checked"),
        "manuscript_verdict": ledger["result"].get("manuscript_verdict", {}).get("verdict"),
        "review_coverage": ledger["result"].get("review_completeness", {}).get("coverage"),
        "numeric_conflicts": len(ledger.get("numeric_conflicts", [])),
        "uncertainties": len(ledger["uncertainties"]),
        "out": str(out),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
