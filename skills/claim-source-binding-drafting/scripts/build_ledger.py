#!/usr/bin/env python3
"""Build the claim-source ledger for one case.

  python3 scripts/build_ledger.py --case /input/case.json \
      --out /app/work/ledger.json --markdown /app/work/ledger.md \
      --result /app/output/result.json

Reads the case JSON and every material it names, then writes:

* `materials[]`  inventory (path, role, bytes, sha256, extraction quality)
* `items[]`      one source-status record per material item, with locator,
                 status, roles, numbers, units, licence and claim_role
* `citations[]`  bibliography entries with marker/authors/year/title/journal/doi
* `numbers[]`    every licensed number with its source locator
* `sections`     the resolved discipline template and its required rows
* `summary`      counts per status / role / template coverage

This script is advisory: it **always exits 0**, never gates, and parses what it
can. Anything a parser cannot classify is left to the agent to read by hand and
recorded in `notes`.

`--result` writes a *provisional* `result.json` (status `partial`, deliverable
empty) so an honest partial artifact exists before the draft is written.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _policy as P  # noqa: E402

LEDGER_SCHEMA = "claim-source-binding-ledger/v1"
REQUIRED_ROLES = ["claim", "number", "citation", "figure_table", "section_declaration"]

STATUS_ALIASES: dict[str, list[str]] = {
    "established_fact": ["established_fact", "established fact", "已确立事实", "既定事实", "结果"],
    "negative_result": ["negative_result", "negative result", "阴性结果", "无显著", "未观察到"],
    "design_boundary": ["design_boundary", "design boundary", "设计边界", "设计限制"],
    "limitation": ["limitation", "limitations", "真实限制", "局限", "限制"],
    "unresolved_question": ["unresolved", "unresolved_question", "待核实", "未核实", "开放问题"],
    "future_proposal": ["future_proposal", "future", "未来建议", "后续工作", "拟开展"],
    "background_attribution": ["background", "background_attribution", "背景与归属", "背景", "文献"],
}

KEY_STATUS_HINTS: dict[str, str] = {
    "results": "established_fact", "result": "established_fact", "observations": "established_fact",
    "findings": "established_fact", "primary": "established_fact", "measurements": "established_fact",
    "negative": "negative_result", "negative_results": "negative_result",
    "design": "design_boundary", "design_boundary": "design_boundary", "sampling": "design_boundary",
    "limitations": "limitation", "limitation": "limitation", "caveats": "limitation",
    "open_questions": "unresolved_question", "questions": "unresolved_question", "unresolved": "unresolved_question",
    "next_steps": "future_proposal", "future_work": "future_proposal", "recommendations": "future_proposal",
    "background": "background_attribution", "references": "background_attribution",
    "literature": "background_attribution", "intro": "background_attribution",
}

META_KEYS = {"record_version", "case_version", "case_id", "question_id", "id", "title",
             "disclaimer", "schema", "version", "date", "permission", "nature", "network",
             "material_base", "output_mode", "question_id"}

CLAIM_ROLE_HINTS: dict[str, str] = {
    "primary": "primary_result", "main": "main_conclusion", "main_conclusion": "main_conclusion",
    "primary_result": "primary_result", "negative": "negative_primary", "negative_primary": "negative_primary",
}

# Phrase-level template cues: a bare "trial"/"survey"/"qualitative" inside ordinary
# scientific wording (field trial, photometric survey, qualitative agreement) does
# not make a paper clinical or social-science.
TEMPLATE_HINT_PATTERNS: list[tuple[str, str]] = [
    ("imrad_clinical",
     r"临床|知情同意|\bCONSORT\b|\brandomi[sz]ed\s+controlled\b|"
     r"\bclinical\s+trials?\b|\brandomi[sz]ed\s+trials?\b"),
    ("review_meta",
     r"系统综述|荟萃|meta[- ]analysis|systematic\s+review|\bPRISMA\b"),
    ("social_science",
     r"问卷|社会科学|社会科学实证|访谈|\bquestionnaire\b|"
     r"\bsurvey\s+(?:study|research|questionnaire)\b|"
     r"\bcross[- ]sectional\s+survey\b|\bsocial\s+sciences?\b|"
     r"\bqualitative\s+(?:stud(?:y|ies)|research|interviews?|analysis|methods?)\b"),
]


def infer_status(text: str, key_path: str, policy: dict) -> tuple[str, str]:
    """Return (status, how) where how ∈ explicit-marker / key-path / keyword / default."""
    # 1. explicit marker anywhere in a parenthesis or bracket
    for status, aliases in STATUS_ALIASES.items():
        for alias in aliases:
            for box in ("（）", "()", "【】", "[]", "{{}}"):
                if f"{box[0]}{alias}{box[1]}" in text:
                    return status, "explicit-marker"
    # 2. key path
    for hint, status in KEY_STATUS_HINTS.items():
        if re.search(rf"\b{re.escape(hint)}\b", key_path, re.IGNORECASE):
            return status, "key-path"
    # 3. keywords, most specific first
    cues = policy.get("cues", {})
    if P.has_any(text, cues.get("negative_cues", [])):
        return "negative_result", "keyword"
    if P.has_any(text, cues.get("future_cues", [])):
        return "future_proposal", "keyword"
    if P.has_any(text, cues.get("open_question_cues", [])):
        return "unresolved_question", "keyword"
    if P.has_any(text, ["设计边界", "单站点", "非随机", "先导", "盲法", "随机化", "多中心", "回顾性", "前瞻性"]):
        return "design_boundary", "keyword"
    if P.has_any(text, ["限制", "局限", "未登记", "缺失会影响", "未能", "不足"]):
        return "limitation", "keyword"
    if P.has_any(text, ["已有研究", "文献", "综述", "既往", "据报道", "前人"]):
        return "background_attribution", "keyword"
    if P.extract_numbers(text):
        return "established_fact", "keyword"
    return "background_attribution", "default"


def infer_claim_role(text: str, key_path: str, status: str, index: int, policy: dict) -> str | None:
    for hint, role in CLAIM_ROLE_HINTS.items():
        if re.search(rf"\b{re.escape(hint)}\b", key_path, re.IGNORECASE) and hint not in {"negative"}:
            return role
    if re.search(r"\bnegative\b", key_path, re.IGNORECASE):
        return "negative_primary"
    if status == "negative_result":
        return "negative_primary"
    if status == "established_fact" and index == 0:
        return "primary_result"
    return None


def infer_roles(text: str, status: str, policy: dict) -> list[str]:
    roles = ["claim"]
    if P.extract_numbers(text):
        roles.append("number")
    if P.citation_markers(text, policy):
        roles.append("citation")
    if P.has_any(text, ["表", "图", "table", "figure", "fig.", "appendix", "附录"]):
        roles.append("figure_table")
    if P.has_any(text, ["数据可得性", "伦理", "利益冲突", "基金", "data availability",
                        "conflict of interest", "funding", "ethics"]):
        roles.append("section_declaration")
    return roles


# ----------------------------------------------------------------- materials

def collect_json_items(node, key_path: str, out: list[dict], policy: dict) -> None:
    if isinstance(node, dict):
        textish = None
        used_key = None
        for key in ("text", "note", "statement", "description", "claim", "requirement",
                    "summary", "value", "finding", "detail"):
            value = node.get(key)
            if isinstance(value, str) and len(value.strip()) >= 8:
                textish = value.strip()
                used_key = key
                break
        rid = None
        for key in ("record_id", "item_id", "id", "key", "claim_id", "source_id"):
            if node.get(key) is not None:
                rid = str(node.get(key))
                break
        if textish is not None:
            out.append({"raw_id": rid, "text": textish, "key_path": key_path})
        for key, value in node.items():
            if key == used_key:
                continue                               # already consumed as the record text
            collect_json_items(value, f"{key_path}.{key}" if key_path else key, out, policy)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            collect_json_items(value, f"{key_path}[{i}]", out, policy)
    elif isinstance(node, str) and len(node.strip()) >= 12:
        out.append({"raw_id": None, "text": node.strip(), "key_path": key_path})


def collect_line_items(text: str, path: str, policy: dict) -> list[dict]:
    out: list[dict] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        stripped = re.sub(r"^[-*+]\s+", "", stripped)
        stripped = re.sub(r"^\d+[.)、]\s*", "", stripped)
        stripped = re.sub(r"^#{1,6}\s*", "", stripped)
        if len(stripped) < 12:
            continue
        out.append({"raw_id": None, "text": stripped, "key_path": f"line {line_no}", "line": line_no,
                    "path": path})
    return out


def collect_csv_items(text: str, path: str) -> list[dict]:
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return []
    header = [h.strip() for h in re.split(r"[,\t;]", lines[0])]
    out: list[dict] = []
    for i, line in enumerate(lines[1:], start=2):
        cells = [c.strip() for c in re.split(r"[,\t;]", line)]
        pairs = [f"{header[j] if j < len(header) else 'col%d' % (j + 1)}={cells[j]}"
                 for j in range(len(cells)) if cells[j]]
        out.append({"raw_id": f"row{i}", "text": "；".join(pairs), "key_path": f"row {i}",
                    "line": i, "path": path})
    return out


def parse_bibliography(text: str, path: str, policy: dict) -> list[dict]:
    entries: list[dict] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        raw = line.strip()
        if len(raw) < 20:
            continue
        m = re.match(r"^\s*(?:[-*+]\s*)?(?:\[(\d+)\]|(\d+)[.)]|【(\d+)】)\s*(.+)$", raw)
        if not m:
            continue
        marker_n = m.group(1) or m.group(2) or m.group(3)
        body = m.group(4).strip()
        year = None
        ym = re.search(r"\b(19|20)\d{2}[a-z]?\b", body)
        if ym:
            year = ym.group(0)
        doi = None
        dm = re.search(policy.get("patterns", {}).get("doi", r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+"), body)
        if dm:
            doi = dm.group(0).rstrip(".")
        authors = body.split("(")[0].strip().rstrip(".") if "(" in body else body.split(".")[0].strip()
        if year:
            after = body.split(year, 1)[1].lstrip("). ").strip()
        else:
            after = body
        segs = [s.strip() for s in after.split(".") if s.strip()]
        title = segs[0] if segs else ""
        journal = segs[1] if len(segs) > 1 else ""
        entries.append({
            "marker": f"[{marker_n}]", "marker_number": int(marker_n),
            "authors_raw": authors, "year": year, "title": title, "journal": journal, "doi": doi,
            "locator": {"path": path, "line": line_no, "snippet": P.norm_ws(raw[:160])},
            "extract_quality": "native",
        })
    return entries


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the claim-source ledger (advisory).")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--skill-root", default=None)
    ap.add_argument("--out", default="/app/work/ledger.json")
    ap.add_argument("--markdown", default=None)
    ap.add_argument("--result", default=None)
    ap.add_argument("--json-only", action="store_true")
    args = ap.parse_args(argv)

    root = pathlib.Path(args.skill_root) if args.skill_root else P.skill_root()
    policy = P.load_policy(root)
    templates = P.load_templates(root)
    notes: list[str] = []
    case_path = pathlib.Path(args.case)
    case = P.load_json(case_path)
    if not case:
        notes.append(f"case JSON 不可读或为空：{case_path}")
    case_id = case.get("case_id") or case.get("id") or "UNKNOWN-CASE-ID"

    base = case_path.parent
    declared = case.get("material_base")
    if isinstance(declared, str) and declared and declared not in {"relative-to-this-input.json", "case"}:
        cand = (case_path.parent / declared)
        base = cand if cand.is_dir() else base

    material_rels: list[str] = []
    for key in ("materials", "material_files", "files", "documents", "inputs"):
        value = case.get(key)
        if isinstance(value, list):
            for v in value:
                if isinstance(v, str):
                    material_rels.append(v)
                elif isinstance(v, dict):
                    for kk in ("path", "file", "name", "staged_path"):
                        if isinstance(v.get(kk), str):
                            material_rels.append(v[kk])
                            break
    material_rels = [m for m in dict.fromkeys(material_rels)]

    materials: list[dict] = []
    items: list[dict] = []
    citations: list[dict] = []
    texts: dict[str, str] = {}

    for rel in material_rels:
        path = pathlib.Path(rel)
        if not path.is_absolute():
            path = (base / rel)
        exists = path.is_file()
        suffix = path.suffix.lower()
        quality = "missing"
        role = "material"
        if exists:
            if suffix == ".pdf":
                quality = "requires_ocr"
                role = "pdf"
                text = ""
            else:
                text = P.read_text(path)
                quality = "native" if text else "unreadable"
                role = "bibliography" if P.has_any(rel, ["bib", "ref", "literature", "文献", "参考"]) else "material"
                texts[rel] = text
        else:
            text = ""
        materials.append({"path": rel, "exists": exists,
                          "bytes": path.stat().st_size if exists else 0,
                          "sha256": P.sha256_file(path) if exists else "",
                          "extraction_quality": quality, "role": role})
        if not exists:
            notes.append(f"材料被声明但未提供：{rel}（相关行按 A1_material_absent 弃权）")
            continue
        if quality != "native":
            continue
        if suffix == ".json":
            blob = P.load_json(path)
            raw_items: list[dict] = []
            collect_json_items(blob, "", raw_items, policy)
            for raw in raw_items:
                last = (raw.get("key_path") or "").split(".")[-1]
                last = last.split("[")[0]
                if last in META_KEYS:
                    continue
                raw["path"] = rel
                items.append(raw)
        elif suffix in {".csv", ".tsv"}:
            for raw in collect_csv_items(text, rel):
                items.append(raw)
        else:
            for raw in collect_line_items(text, rel, policy):
                items.append(raw)

    # items -> ledger records
    records: list[dict] = []
    for i, raw in enumerate(items):
        text = raw["text"]
        status, how = infer_status(text, raw.get("key_path", ""), policy)
        claim_role = infer_claim_role(text, raw.get("key_path", ""), status, i, policy)
        roles = infer_roles(text, status, policy)
        nums = P.extract_numbers(text)
        lic = policy.get("statuses", {}).get(status, {})
        rec = {
            "item_id": raw.get("raw_id") or f"M{(i + 1):03d}",
            "role": roles[0],
            "roles": roles,
            "status": status,
            "status_source": how,
            "claim_role": claim_role,
            "text": text,
            "locator": {"path": raw.get("path", ""), "line": raw.get("line"),
                        "key_path": raw.get("key_path", ""),
                        "snippet": P.norm_ws(text[:160])},
            "numbers": [{"raw": n["raw"], "value": n["value"], "unit": n["unit"]} for n in nums],
            "units": sorted({n["unit"] for n in nums if n["unit"]}),
            "licence": {"must_preserve": lic.get("must_preserve", []),
                        "forbidden": lic.get("forbidden", [])},
        }
        records.append(rec)

    for rel, text in texts.items():
        if P.has_any(rel, ["bib", "ref", "literature", "文献", "参考"]):
            citations.extend(parse_bibliography(text, rel, policy))
        if not citations:
            entries = parse_bibliography(text, rel, policy)
            if entries and len(entries) >= 2:
                citations.extend(entries)

    # numbers registry: every number in every readable material (licenses the draft)
    numbers: list[dict] = []
    seen: set[str] = set()
    for material in materials:
        rel = material["path"]
        if material["extraction_quality"] != "native":
            continue
        text = texts.get(rel)
        if text is None:
            continue
        for n in P.extract_numbers(text):
            key = P.number_key(n["value"], n["unit"])
            dedup = f"{key}|{rel}"
            if dedup in seen:
                continue
            seen.add(dedup)
            numbers.append({"key": key, "raw": n["raw"], "value": n["value"], "unit": n["unit"],
                            "source": rel, "context": n["context"]})
    for rec in records:
        for n in rec["numbers"]:
            key = P.number_key(n["value"], n["unit"])
            if f"{key}|ledger" in seen:
                continue
            seen.add(f"{key}|ledger")
            numbers.append({"key": key, "raw": n["raw"], "value": n["value"], "unit": n["unit"],
                            "source": rec["item_id"], "context": rec["text"][:80]})

    # section template
    template_id = None
    for key in ("template", "section_template", "discipline", "paper_type", "article_type"):
        if isinstance(case.get(key), str):
            candidate = case[key].strip().lower()
            if candidate in templates.get('templates', {}):
                template_id = candidate
                break
    blob = " ".join([json.dumps(case, ensure_ascii=False)] + list(texts.values()))
    if not template_id or template_id not in templates.get("templates", {}):
        # IDs, filenames and output schemas do not describe article genre.
        genre = ' '.join([case.get(k,'') for k in ('title','task','paper_type','article_type','discipline') if isinstance(case.get(k),str)] + list(texts.values()))
        hints = [tid for tid, pattern in TEMPLATE_HINT_PATTERNS
                 if re.search(pattern, genre, re.IGNORECASE)]
        if 'review_meta' in hints and re.search(r'(?i)systematic\s+review|meta[- ]analysis|系统综述|荟萃',genre):
            hints = ['review_meta']
        template_id = hints[0] if hints else templates.get("default_template", "imrad")
    template = templates.get("templates", {}).get(template_id) or templates.get("templates", {}).get("imrad", {})

    present_sections = []
    for sec in template.get("sections", []):
        if P.has_any(blob, sec.get("aliases", [])):
            present_sections.append(sec["id"])
    present_decls = []
    for dec in template.get("declarations", []):
        if P.has_any(blob, dec.get("aliases", [])):
            present_decls.append(dec["id"])

    status_counts: dict[str, int] = {}
    for rec in records:
        status_counts[rec["status"]] = status_counts.get(rec["status"], 0) + 1
    role_counts: dict[str, int] = {}
    for rec in records:
        for role in rec["roles"]:
            role_counts[role] = role_counts.get(role, 0) + 1

    ledger = {
        "schema": LEDGER_SCHEMA,
        "case_id": case_id,
        "skill": policy.get("skill_name", "claim-source-binding-drafting"),
        "policy_schema": policy.get("schema"),
        "template": {"id": template_id, "label_zh": template.get("label_zh", ""),
                     "required_sections": [s["id"] for s in template.get("sections", []) if s.get("required")],
                     "required_declarations": [d["id"] for d in template.get("declarations", []) if d.get("required")],
                     "critical_sections": [s["id"] for s in template.get("sections", []) if s.get("critical")],
                     "present_sections": present_sections,
                     "present_declarations": present_decls},
        "output_contract": case.get("output_contract", {}) if isinstance(case.get("output_contract"), dict) else {},
        "task": case.get("task") or case.get("task_instruction") or "",
        "materials": materials,
        "items": records,
        "citations": citations,
        "numbers": numbers,
        "summary": {
            "materials_declared": len(material_rels),
            "materials_readable": sum(1 for m in materials if m["extraction_quality"] == "native"),
            "items": len(records),
            "citations": len(citations),
            "numbers": len(numbers),
            "status_counts": status_counts,
            "role_counts": role_counts,
            "required_roles": REQUIRED_ROLES,
            "coverage": {role: (1.0 if role_counts.get(role, 0) > 0 else 0.0) for role in REQUIRED_ROLES},
        },
        "draft_path": None,
        "notes": notes,
        "advisory_note_zh": "本脚本是建议层：解析不出的条目交给人工阅读，绝不因此停止交付；退出码恒 0。",
    }

    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.markdown:
        md = pathlib.Path(args.markdown)
        md.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"# 来源状态账本 — {case_id}", "",
                 f"- 模板：`{template_id}`（{template.get('label_zh', '')}）",
                 f"- 材料：{len(materials)} 份（可读 {ledger['summary']['materials_readable']}）",
                 f"- 条目：{len(records)}；文献条目：{len(citations)}；许可数值：{len(numbers)}", "",
                 "| item_id | 状态 | 角色 | claim_role | 定位 | 原文 |", "|---|---|---|---|---|---|"]
        for rec in records:
            loc = rec["locator"]
            where = f"{loc.get('path', '')}#{loc.get('line') or loc.get('key_path', '')}"
            lines.append(f"| {rec['item_id']} | {rec['status']} | {','.join(rec['roles'])} | "
                         f"{rec['claim_role'] or '-'} | {where} | {rec['text'][:120]} |")
        if citations:
            lines += ["", "## 文献条目", "", "| marker | authors | year | title | journal | doi |",
                      "|---|---|---|---|---|---|"]
            for c in citations:
                lines.append(f"| {c['marker']} | {c['authors_raw'][:40]} | {c['year']} | "
                             f"{c['title'][:50]} | {c['journal'][:30]} | {c['doi']} |")
        if notes:
            lines += ["", "## notes", ""] + [f"- {n}" for n in notes]
        md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    if args.result:
        provisional = {
            "case_id": case_id,
            "status": "partial",
            "result": {
                "deliverable": {"path": None, "note_zh": "章节稿尚未写出：先落盘诚实的中期结果。"},
                "preserved_facts": [
                    {"item_id": r["item_id"], "status": r["status"], "claim_role": r["claim_role"],
                     "value": r["text"][:200], "locator": r["locator"],
                     "must_preserve": r["licence"]["must_preserve"]} for r in records[:200]
                ],
                "evidence_map": [],
                "change_log": [{"action": "build_ledger", "reason_zh": "先建账本再动笔（规则 E02）",
                                "target": str(args.out)}],
            },
            "evidence": {"ledger_schema": LEDGER_SCHEMA, "materials": materials,
                         "citations": citations, "numbers_count": len(numbers),
                         "template": ledger["template"]},
            "uncertainties": notes,
            "changes": [],
            "contract_conformance": {},
            "notes": "provisional result written by build_ledger.py; draft_check.py replaces it "
                     "after the manuscript exists.",
        }
        pathlib.Path(args.result).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.result).write_text(json.dumps(provisional, ensure_ascii=False, indent=2),
                                             encoding="utf-8")

    print(json.dumps({"case_id": case_id, "items": len(records), "citations": len(citations),
                      "numbers": len(numbers), "template": template_id,
                      "status_counts": status_counts, "notes": notes},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    main()
