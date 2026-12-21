#!/usr/bin/env python3
"""Build a reviewable research-quality appraisal ledger from the actual supplied
case material.

Output shape: 维度 → 判断 → 证据 → 等级 per rubric item, with every judgement
anchored to a verbatim snippet of a real file and an explicit ABSTAIN when the
required evidence is absent. ABSTAIN is a graded output, not a refusal.

  python3 scripts/appraisal_ledger.py --case /input/case.json \
      --out /app/work/appraisal.json --markdown /app/work/appraisal.md \
      --result /app/output/result.json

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
import evidence_check as ec          # noqa: E402
import grade_aggregate as ga          # noqa: E402

DEFAULT_POLICY = pathlib.Path(__file__).resolve().parent.parent / "resources" / "appraisal-policy.json"
JSON_KEYS = {"case_id", "status", "result", "evidence", "uncertainties", "change_log", "changes",
             "summary", "grades", "appraisal", "selection", "documents", "contract_conformance",
             "notes", "uncertainty", "reconciled_counts", "operational_issues"}


# --------------------------------------------------------------------------- #
# policy / case loading
# --------------------------------------------------------------------------- #
def load_policy(path: pathlib.Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


def load_json(path: pathlib.Path):
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except Exception as exc:                              # noqa: BLE001 - report, never raise
        return None, f"{type(exc).__name__}: {exc}"


def resolve_path(root: pathlib.Path, rel: str) -> pathlib.Path:
    p = pathlib.Path(rel)
    return p if p.is_absolute() else (root / p)


def classify_material(path: pathlib.Path, text: str, declared: str = "") -> dict:
    name = path.name.lower()
    rel = path.as_posix()
    if declared:
        role = declared
    elif name.endswith((".json",)) and re.search(r"quer(y|ies)", name):
        role = "queries"
    elif name.endswith(".json") and re.search(r"reference|graph|citation", name):
        role = "reference_graph"
    elif name.endswith(".json") and re.search(r"record|candidate|metadata|crossref|europepmc", name):
        role = "metadata_records"
    elif name.endswith(".json"):
        role = "structured_material"
    elif re.search(r"brief|scope|protocol", name):
        role = "brief"
    else:
        role = "document"
    if name.endswith(".pdf"):
        role = declared or "document"
        kind = "pdf"
    elif name.endswith(".json"):
        kind = "json"
    else:
        kind = "text"
    return {"role": role, "kind": kind, "rel_path": rel}


# --------------------------------------------------------------------------- #
# per-document appraisal
# --------------------------------------------------------------------------- #
def judge(hits_positive: list[dict], hits_negative: list[dict], tiers: dict) -> dict:
    met_tier_max = tiers["met_tier_max"]
    negative = sorted(hits_negative, key=_hit_key)
    positive = sorted(hits_positive, key=_hit_key)
    if negative:
        return {"judgement": "not_met", "basis": "negative_probe",
                "reason_zh": "命中正向反驳证据（negative probe），该检查点在本文献中明确不成立/明确存在缺口。",
                "best_positive_tier": min((h["tier"] for h in positive), default=None)}
    if positive:
        best = min(positive, key=lambda h: h["tier"])
        best = {"tier": best["tier"], "locator": positive[0]["locator"]}
        if best["tier"] <= met_tier_max:
            return {"judgement": "met", "basis": "positive_probe", "best_positive_tier": best["tier"],
                    "reason_zh": f"证据位于 {best['locator']}（层级 {best['tier']}），达到 met 所需层级。"}
        if best["tier"] == tiers["abstract_only_tier"]:
            return {"judgement": "partially_met", "basis": "abstract_only", "best_positive_tier": best["tier"],
                    "reason_zh": "仅摘要支撑：摘要不能单独支撑完整判断，最高部分满足（层级 3）。"}
        if best["tier"] == tiers["metadata_only_tier"]:
            return {"judgement": "unclear", "basis": "metadata_only", "best_positive_tier": best["tier"],
                    "reason_zh": "仅题录/注册库支撑，不能替代全文证据，判 unclear 并弃权（层级 4）。",
                    "abstain": True}
        return {"judgement": "partially_met", "basis": "supplement_only", "best_positive_tier": best["tier"],
                "reason_zh": "仅补充材料引用支撑，只能部分满足（层级 5）。"}
    return {"judgement": "not_reported", "basis": "no_probe", "best_positive_tier": None,
            "reason_zh": "本次材料中找不到该检查点所需的证据类别；按规则 A03 显式弃权，不补造判断。",
            "abstain": True}


def _hit_key(hit: dict) -> tuple:
    pref = hit.get("preference") or {}
    prefer_tier = pref.get("prefer_tier", 2)
    section = (pref.get("prefer_section") or "").strip()
    heading = hit.get("locator") or ""
    section_ok = 0 if (section and re.search(section, heading)) else 1
    return (0 if hit["tier"] == prefer_tier else 1, section_ok, hit["tier"],
            hit.get("section_rank", 5), hit["document_position"], hit.get("probe_id", ""))


def positive_hits(index: dict, item: dict, max_chars: int) -> list[dict]:
    out = []
    for probe in item.get("positive_probes", []):
        for hit in ec.find_in_chunks(index, probe["regex"], max_chars):
            out.append({**hit, "probe_id": probe["probe_id"], "probe_declared_tier": probe["tier"],
                        "locator_hint": probe.get("locator_hint", ""),
                        "preference": item.get("evidence_preference") or {}})
    out.sort(key=_hit_key)
    return out


def negative_hits(index: dict, item: dict, design: str, max_chars: int) -> list[dict]:
    out = []
    for probe in item.get("negative_probes", []):
        excluded = probe.get("only_when_design_not_in", [])
        if excluded and design in excluded:
            continue
        for hit in ec.find_in_chunks(index, probe["regex"], max_chars):
            out.append({**hit, "probe_id": probe["probe_id"], "note": probe.get("note", ""),
                        "preference": item.get("evidence_preference") or {}})
    out.sort(key=_hit_key)
    return out


def build_row(item: dict, index: dict, policy: dict, design: str, level: str) -> dict:
    tiers = policy["thresholds"]
    max_chars = tiers["quote_max_chars"]
    positives = positive_hits(index, item, max_chars)
    negatives = negative_hits(index, item, design, max_chars)
    verdict = judge(positives, negatives, tiers)
    judgement = verdict["judgement"]
    def evidence_row(hit: dict, role: str) -> dict:
        return {
            "probe_id": hit["probe_id"],
            "source_id": hit["source_id"],
            "source_path": hit["source_path"],
            "locator": hit["locator"],
            "quote": hit["quote"],
            "evidence_tier": hit["tier"],
            "evidence_section_rank": hit.get("section_rank"),
            "evidence_class": policy["evidence_tiers"][str(hit["tier"])]["key"],
            "evidence_role": role,
            "quote_check": ec.check_quote(hit["quote"], index, hit["locator"]),
        }

    evidence = []
    ordering = (["contradicting", "supporting"] if judgement == "not_met"
                else ["supporting", "contradicting"])
    for role in ordering:
        rows = (negatives[:1] if role == "contradicting" else positives[:2])
        for hit in rows:
            print_role = "contradicting" if role == "contradicting" else "supporting"
            evidence.append(evidence_row(hit, print_role))
    abstain = bool(verdict.get("abstain")) or judgement in {"unclear", "not_reported"}
    row = {
        "item_id": item.get("item_id") or item.get("id"),
        "level": level,
        "dimension": item["dimension"],
        "question_zh": item["question_zh"],
        "required_evidence": item.get("required_evidence", ""),
        "judgement": judgement,
        "judgement_zh": policy["judgement_levels"][judgement]["zh"],
        "credit": policy["judgement_levels"][judgement]["credit"],
        "evidence": evidence,
        "abstain": abstain,
        "abstain_reason": verdict["reason_zh"] if abstain else "",
        "basis": verdict["basis"],
        "standards": item.get("standards", []),
        "human_review": judgement in {"unclear", "not_reported", "partially_met"} or abstain,
    }
    if level == "type_specific":
        row["checkpoint_id"] = item.get("item_id") or item.get("id")
    return row


def design_checkpoints(profile: dict, policy: dict) -> list[dict]:
    dimension_map = policy.get("checkpoint_dimension_map", {})
    rows = []
    for cp in profile.get("checkpoints", []):
        rows.append({
            "item_id": cp["id"],
            "dimension": dimension_map.get(cp["id"], "D1"),
            "question_zh": cp["question_zh"],
            "required_evidence": cp.get("required_evidence", ""),
            "evidence_preference": {"prefer_tier": cp.get("tier", 2),
                                    "prefer_section": cp.get("prefer_section", "")},
            "positive_probes": [{"probe_id": f"P-{cp['id']}", "tier": cp.get("tier", 2),
                                 "regex": cp["positive_regex"]}],
            "negative_probes": [{"probe_id": f"N-{cp['id']}", "tier": cp.get("tier", 2),
                                 "regex": cp["negative_regex"],
                                 "note": cp.get("negative_regex_note", "命中反驳证据 → 该检查点不满足。")}],
            "standards": [],
        })
    return rows


DECLARATION = re.compile(r"(?:研究设计|设计类型|study design|design)[^。；]{0,12}[:：为是]?")


def detect_design(policy: dict, doc_indexes: list[dict], metadata_index: dict | None) -> dict:
    scores = []
    for key, profile in policy["design_profiles"].items():
        if key == "other":
            continue
        pattern = re.compile(profile["recognise"])
        declared = None
        best = None
        for index in doc_indexes:
            for chunk in index["chunks"]:
                match = pattern.search(chunk["text"])
                if not match:
                    continue
                candidate = {"tier": chunk["tier"], "quote": match.group(0).split("\n", 1)[0][:120],
                             "locator": chunk["locator"], "source_id": index["source_id"],
                             "declaration_context": bool(DECLARATION.search(chunk["text"]))}
                if candidate["declaration_context"] and (declared is None or
                                                         candidate["tier"] < declared["tier"]):
                    declared = candidate
                if best is None or candidate["tier"] < best["tier"]:
                    best = candidate
        chosen = declared or best
        if chosen is None and metadata_index:
            for chunk in metadata_index["chunks"]:
                match = pattern.search(chunk["text"])
                if match:
                    chosen = {"tier": 4, "quote": match.group(0)[:120], "locator": chunk["locator"],
                              "source_id": metadata_index["source_id"], "declaration_context": False}
                    break
        if chosen:
            scores.append({"profile": key, "name_zh": profile["name_zh"], "evidence": chosen})
    scores.sort(key=lambda s: (0 if s["evidence"].get("declaration_context") else 1,
                               s["evidence"]["tier"], s["profile"]))
    if not scores:
        profile = policy["design_profiles"]["other"]
        return {"profile": "other", "name_zh": profile["name_zh"], "recognised": False,
                "confidence": "unclassified",
                "evidence": [], "alternatives": [],
                "note_zh": "未能从材料中识别设计类型；按 other 出检查点，并声明归类不确定。"}
    chosen = scores[0]
    profile = policy["design_profiles"][chosen["profile"]]
    confidence = ("declared" if chosen["evidence"].get("declaration_context") and
                  chosen["evidence"]["tier"] <= 2 else
                  ("declared" if chosen["evidence"]["tier"] <= 2 else "provisional"))
    return {"profile": chosen["profile"], "name_zh": profile["name_zh"], "recognised": True,
            "confidence": confidence, "evidence": [chosen["evidence"]],
            "alternatives": [s["profile"] for s in scores[1:4]],
            "standards": profile.get("standards", []),
            "note_zh": ("设计由全文证据识别。" if confidence == "declared"
                        else "设计仅由摘要/题录识别，归类为暂定。")}


def appraise_document(doc: dict, index: dict, policy: dict, metadata_index: dict | None) -> dict:
    design = detect_design(policy, [index], metadata_index)
    core_rows = [build_row(item, index, policy, design["profile"], "core") for item in policy["core_items"]]
    type_rows = [build_row(cp, index, policy, design["profile"], "type_specific")
                 for cp in design_checkpoints(policy["design_profiles"][design["profile"]], policy)]
    na_declared = {str(x) for x in (doc.get("not_applicable_items") or [])}
    for row in core_rows + type_rows:
        if row["item_id"] in na_declared:
            row.update({"judgement": "not_applicable", "judgement_zh": policy["judgement_levels"]["not_applicable"]["zh"],
                        "credit": None, "evidence": [], "abstain": False,
                        "abstain_reason": "", "basis": "declared_not_applicable",
                        "human_review": False,
                        "reason_zh": "案例声明该检查点不适用于本文献类型，按 not_applicable 计入「不适用」而非缺失。"})
    rows = core_rows + type_rows
    core_grade = ga.overall(core_rows, policy["grades"], [d["dimension_id"] for d in policy["dimensions"]])
    all_grade = ga.overall(rows, policy["grades"], [d["dimension_id"] for d in policy["dimensions"]])
    return {
        "document_id": doc["document_id"],
        "source_id": index["source_id"],
        "path": doc["path"],
        "extraction": doc["extraction"],
        "chars": index["chars"],
        "locator_chunks": len(index["chunks"]),
        "has_page_markers": index["has_page_markers"],
        "design": design,
        "rows": rows,
        "core_grade": core_grade,
        "grade": all_grade,
        "grade_derivation": all_grade["derivation"],
        "bias_domains": ga.bias_domains(core_rows, policy),
        "abstained_items": sorted(r["item_id"] for r in rows if r["abstain"]),
    }


# --------------------------------------------------------------------------- #
# selection / search side
# --------------------------------------------------------------------------- #
def term_set(case: dict) -> list[str]:
    scope = case.get("scope") or {}
    terms = list(scope.get("topic_terms") or [])
    if not terms:
        terms = [t for t in re.split(r"[\s,，、;；/]+", str(scope.get("topic") or case.get("topic") or "")) if len(t) > 1]
    return terms


def records_of(material: dict) -> list[dict]:
    data = material.get("data")
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        for key in ("records", "candidates", "items", "results", "works"):
            if isinstance(data.get(key), list):
                return [r for r in data[key] if isinstance(r, dict)]
    return []


def screen_record(record: dict, terms: list[str]) -> dict:
    title = str(record.get("title") or "")
    abstract = str(record.get("abstract") or "")
    haystack = f"{title} {abstract}"
    matched = [t for t in terms if t and t.casefold() in haystack.casefold()]
    if not title and not abstract:
        return {"decision": "pending", "reason_code": "metadata_incomplete",
                "relevance_basis": "", "matched_terms": [],
                "note_zh": "题录缺题名与摘要 → 按规则转 pending + manual_review，不静默丢弃。"}
    if not matched:
        return {"decision": "exclude", "reason_code": "out_of_scope",
                "relevance_basis": title[:200], "matched_terms": [],
                "note_zh": "题名/摘要不含检索范围主题词 → exclude，保留原始题录以便复核。"}
    role = "core_direct" if len(matched) >= max(2, len(terms) // 2) else "core_partial"
    return {"decision": "include", "reason_code": "topic_match", "matched_terms": matched,
            "relevance_basis": " ".join(m for m in matched)[:200],
            "note_zh": f"命中的主题词：{'、'.join(matched)}。"}


def retrieval_audit(records, policy):
    """Review order & bibliographic discrepancies; never change rubric grades."""
    tiers = policy["selection"]["source_tiers"]
    order = sorted((i for i, r in enumerate(records) if r["decision"] == "include"),
                   key=lambda i: (-len(set(t.casefold() for t in records[i]["matched_terms"])), i))
    groups, pending = {}, []
    for i, row in enumerate(records):
        doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "",
                     row["doi"].strip().casefold())
        key = doi if re.fullmatch(r"10\.\d{4,9}/\S+", doi) else f"row:{i}"
        # The source row index disambiguates repeated local record IDs.
        def observe(field, source, value):
            if isinstance(value, bool) or not isinstance(value, (str, int)):
                return
            clean = " ".join(str(value).split()).casefold()
            if clean in {"", "n/a", "unknown", "null", "未提供", "未知"}:
                return
            source = str(source or "unclassified")
            entry = {"row": i, "source": source, "value": value,
                     "tier": tiers.get(source, tiers["unclassified"])}
            groups.setdefault((key, field), {})[(i, source, clean)] = entry

        declared = row["raw"].get("conflict")
        if declared is not None:
            obj = declared if isinstance(declared, dict) else {}
            field = str(obj.get("field") or "").strip()
            values = obj.get("values")
            if field and isinstance(values, list):
                for item in values:
                    if isinstance(item, dict):
                        observe(field, item.get("source"), item.get("value"))
            if not field or not isinstance(values, list) or len(values) < 2 or any(
                    not isinstance(x, dict) or not x.get("source") or x.get("value") is None
                    for x in values):
                pending.append(i)
        for field in ("title", "year", "journal"):
            observe(field, row["source"], row[field])

    clashes = []
    for (key, field), indexed in groups.items():
        if len({k[2] for k in indexed}) < 2:
            continue
        level = min(x["tier"] for x in indexed.values())
        preferred = {k[2]: x["value"] for k, x in indexed.items() if x["tier"] == level}
        tie = len(preferred) > 1
        clashes.append({"identity": key, "field": field, "raw_by_source": list(indexed.values()),
                        "resolved_value": None if tie else next(iter(preferred.values())),
                        "manual_review": tie, "resolution_basis":
                        f"最高优先来源层级 {level}：" + ("取值不一致，待复核" if tie else "取值一致或唯一")})
    return {
        "candidates": [{"rank": rank, "row": i, "record_id": records[i]["record_id"],
                        "hits": len({t.casefold() for t in records[i]["matched_terms"]})}
                       for rank, i in enumerate(order, 1)],
        "order_basis": "按命中主题词去重数降序，同分沿用原序。仅供检索复核，不表示研究质量。",
        "scope_note": ("给定材料没有题录；不代表不存在相关文献。" if not records else
                       "本批题录无纳入项；参见各条筛选理由。" if not order else
                       f"仅据本批材料纳入 {len(order)} 条。"),
        "conflicts": clashes, "incomplete_declarations": pending,
    }


def build_selection(materials: list[dict], case: dict, policy: dict) -> dict:
    terms = term_set(case)
    records, queries, graph, omissions = [], [], [], []
    for material in materials:
        role = material["role"]
        if role == "metadata_records":
            for i, record in enumerate(records_of(material), start=1):
                rid = str(record.get("record_id") or record.get("id") or f"{material['source_id']}-R{i}")
                screen = screen_record(record, terms)
                source = str(record.get("source") or record.get("source_tier") or "unclassified")
                records.append({
                    "record_id": rid,
                    "source_id": material["source_id"],
                    "source": source,
                    "source_tier": policy["selection"]["source_tiers"].get(source, 9),
                    "title": str(record.get("title") or ""),
                    "doi": str(record.get("doi") or ""),
                    "year": record.get("year"),
                    "journal": str(record.get("journal") or ""),
                    "import_state": record.get("import_state", "not_supplied"),
                    "raw": {k: record.get(k) for k in ("title", "doi", "year", "source", "abstract", "conflict")
                            if k in record},
                    **screen,
                })
        elif role == "queries":
            data = material.get("data") or {}
            for q in (data.get("queries") if isinstance(data, dict) else []) or []:
                executed = bool(q.get("executed"))
                queries.append({
                    "query_id": str(q.get("query_id") or f"Q{len(queries) + 1}"),
                    "source": str(q.get("source") or "unclassified"),
                    "field_tags": q.get("field_tags", []),
                    "syntax": str(q.get("syntax") or ""),
                    "executed": executed,
                    "results_pointer": q.get("results_pointer") if executed else None,
                    "note": q.get("note", ""),
                })
        elif role == "reference_graph":
            data = material.get("data") or {}
            graph.append({
                "source_id": material["source_id"],
                "exhaustiveness": "observed_only",
                "nodes": data.get("nodes", []),
                "edges": data.get("edges", []),
                "note_zh": "只记录材料中观测到的引用边；题名相似或作者相同不作为引用证据。",
            })
    decisions = {"include": 0, "pending": 0, "exclude": 0}
    for record in records:
        decisions[record["decision"]] = decisions.get(record["decision"], 0) + 1
    pending_imports = sorted({r["import_state"] for r in records if r["import_state"] != "imported"})
    if pending_imports:
        omissions.append({
            "omission_id": "O-IMPORT",
            "kind": "incremental_import_state",
            "detail_zh": f"材料声明的增量导入状态：{'、'.join(pending_imports)}；按原样记录，不视为已收录。",
        })
    unexecuted = [q["query_id"] for q in queries if not q["executed"]]
    if unexecuted:
        omissions.append({
            "omission_id": "O-QUERY",
            "kind": "query_not_executed",
            "detail_zh": f"未执行的检索式：{'、'.join(unexecuted)}；未执行一律不作为结果报告。",
        })
    if (case.get("scope") or {}).get("full_text_available") is False:
        omissions.append({
            "omission_id": "O-FULLTEXT",
            "kind": "coverage_limit",
            "detail_zh": "案例声明本批未提供全文，只有摘要/题录：判断按可用证据层级给出，缺失层级显式弃权。",
        })
    omissions.append({
        "omission_id": "O-LIVE",
        "kind": "coverage_limit",
        "detail_zh": "本 Skill 不做实时联网覆盖，也不对全局新颖性/最新发表作断言；只对给定材料负责。",
    })
    return {
        **retrieval_audit(records, policy),
        "topic_terms": terms,
        "records": records,
        "queries": queries,
        "reference_graph": graph,
        "decisions": decisions,
        "reconciled_counts": {
            "records_total": len(records),
            "include": decisions.get("include", 0),
            "pending": decisions.get("pending", 0),
            "exclude": decisions.get("exclude", 0),
        },
        "omissions": omissions,
        "coverage": {
            "terms_declared": len(terms),
            "records_screened": len(records),
            "queries_executed": sum(1 for q in queries if q["executed"]),
            "queries_declared": len(queries),
        },
    }


# --------------------------------------------------------------------------- #
# result contract
# --------------------------------------------------------------------------- #
def contract_fields(case: dict) -> list[str]:
    contract = case.get("output_contract") or {}
    required = contract.get("required")
    if isinstance(required, list) and required:
        return [str(x) for x in required]
    props = contract.get("properties")
    if isinstance(props, dict) and props:
        return list(props)
    return ["case_id", "status", "result", "evidence", "uncertainties", "changes"]


def map_contract(case: dict, ledger: dict) -> dict:
    wanted = contract_fields(case)
    known = {
        "case_id": ledger["case_id"],
        "status": ledger["status"],
        "result": ledger["result"],
        "evidence": ledger["evidence"],
        "uncertainties": ledger["uncertainties"],
        "changes": ledger["changes"],
        "change_log": ledger["changes"],
        "summary": ledger["result"]["summary"],
        "grades": ledger["result"]["grades"],
        "appraisal": ledger["result"]["appraisal"],
        "selection": ledger["result"]["selection"],
        "documents": ledger["result"]["documents"],
        "uncertainty": ledger["uncertainties"],
        "reconciled_counts": ledger["result"]["selection"]["reconciled_counts"],
        "contract_conformance": ledger["contract_conformance"],
        "notes": ledger["notes"],
        "score": ledger["result"]["grades"]["corpus_grade"],
        "grade": ledger["result"]["grades"]["corpus_grade"],
    }
    out, missing = {}, []
    for field in wanted:
        key = field if field in known else None
        if key is None:
            key = next((k for k in known if k.lower() == field.lower()), None)
        if key is None:
            missing.append(field)
            continue
        out[field] = known[key]
    ledger["contract_conformance"] = {
        "required_fields": wanted,
        "mapped_fields": [f for f in wanted if f not in missing],
        "missing": missing,
        "note_zh": "缺失字段写成显式 gap，绝不用编造的科研内容填充。",
    }
    out["contract_conformance"] = ledger["contract_conformance"]
    return out


# --------------------------------------------------------------------------- #
# main build
# --------------------------------------------------------------------------- #
def build(case: dict, case_path: pathlib.Path, policy: dict, policy_sha: str) -> dict:
    notes: list[str] = []
    root = case_path.parent
    materials: list[dict] = []
    docs: list[dict] = []
    declared_docs = case.get("documents") or []
    doc_specs = [((d if isinstance(d, str) else (d.get("path") or "")), "document",
                  (d if isinstance(d, dict) else {})) for d in declared_docs]
    declared_paths = {str(d.get("path") or "") for d in declared_docs if isinstance(d, dict)}
    for rel in case.get("materials", []) or []:
        if rel not in declared_paths:
            doc_specs.append((rel, "", {}))
    for i, spec in enumerate(doc_specs, start=1):
        rel, declared_role, spec_extra = spec
        declared = declared_role or str(spec_extra.get("role") or "")
        source_id = f"S{i}"
        path = resolve_path(root, rel)
        if not path.is_file():
            materials.append({"source_id": source_id, "path": rel, "role": declared or "document",
                              "kind": "missing", "extraction": "unavailable", "chars": 0,
                              "sha256": None, "data": None, "text": ""})
            notes.append(f"{source_id} 未随案例提供：{rel}（按缺失记录，不推断内容）")
            continue
        raw = path.read_bytes()
        meta = classify_material(path, "", declared)
        entry = {"source_id": source_id, "path": rel, "role": meta["role"], "kind": meta["kind"],
                 "extraction": "native", "chars": len(raw),
                 "sha256": hashlib.sha256(raw).hexdigest(), "data": None, "text": "",
                 "not_applicable_items": list(spec_extra.get("not_applicable_items") or [])}
        if meta["kind"] == "json":
            data, error = load_json(path)
            entry["data"] = data
            entry["chars"] = len(raw)
            if error:
                entry["extraction"] = "unavailable"
                notes.append(f"{source_id} JSON 解析失败：{error}")
        else:
            try:
                entry["text"] = raw.decode("utf-8")
                entry["chars"] = len(entry["text"])
            except UnicodeDecodeError:
                entry["text"] = raw.decode("utf-8", errors="replace")
                entry["extraction"] = "ocr_uncertain"
                notes.append(f"{source_id} 非严格 UTF-8，已按替换字符读取，标记 ocr_uncertain")
        materials.append(entry)

    indexes = {}
    for entry in materials:
        if entry["role"] == "document" and entry["text"]:
            index = ec.build_index(entry["text"], entry["source_id"], entry["path"])
            default_tier = 2
            if "abstract" in pathlib.Path(entry["path"]).name.lower():
                default_tier = policy["thresholds"]["abstract_only_tier"]
            elif not any(c["heading"] for c in index["chunks"]) and \
                    index["chars"] <= policy["thresholds"]["abstract_doc_max_chars"]:
                default_tier = policy["thresholds"]["abstract_only_tier"]
            for chunk in index["chunks"]:
                if not chunk["heading"]:
                    chunk["tier"] = default_tier
            index["default_tier"] = default_tier
            indexes[entry["source_id"]] = index
            docs.append({"document_id": pathlib.Path(entry["path"]).stem, "source_id": entry["source_id"],
                         "path": entry["path"], "extraction": entry["extraction"],
                         "not_applicable_items": list(entry.get("not_applicable_items") or [])})
    metadata_index = None
    for entry in materials:
        if entry["role"] == "metadata_records" and entry.get("data") is not None:
            metadata_index = ec.build_index(json.dumps(entry["data"], ensure_ascii=False, indent=2),
                                            entry["source_id"], entry["path"])
            metadata_index["default_tier"] = policy["thresholds"]["metadata_only_tier"]
            for chunk in metadata_index["chunks"]:
                chunk["tier"] = policy["thresholds"]["metadata_only_tier"]
            break

    readback = [appraise_document(doc, indexes[doc["source_id"]], policy, metadata_index) for doc in docs]
    selection = build_selection(materials, case, policy)

    corpus = ga.overall([r for d in readback for r in d["rows"]], policy["grades"],
                        [d["dimension_id"] for d in policy["dimensions"]])
    document_grades = {d["document_id"]: d["grade"]["overall_grade"] for d in readback}
    if document_grades:
        corpus["corpus_grade"] = min(document_grades.values(),
                                     key=lambda g: ga.GRADE_ORDER.index(g))
    else:
        corpus["corpus_grade"] = "insufficient_evidence"
    corpus["document_grades"] = document_grades
    corpus["corpus_rule"] = "corpus_grade = 各文献 overall_grade 中最差者（单篇不足不因平均而掩盖）"
    corpus["grade_derivation"] = corpus["derivation"]

    uncertainties: list[dict] = []
    area = 0

    def add_uncertainty(scope: str, reason: str, impact: str, resolution: str) -> None:
        nonlocal area
        area += 1
        uncertainties.append({"uncertainty_id": f"U{area:03d}", "scope": scope, "reason": reason,
                              "impact": impact, "resolution": resolution})

    for doc in readback:
        for row in doc["rows"]:
            if row["abstain"]:
                add_uncertainty(f"{doc['document_id']}:{row['item_id']}",
                                row["abstain_reason"],
                                "该检查点无法判定，未计入分母；等级由可判定的检查点支撑。",
                                "补充可定位的原文证据后重跑；或在人工复核中裁决。")
        if doc["design"]["confidence"] != "declared":
            add_uncertainty(f"{doc['document_id']}:design", doc["design"]["note_zh"],
                            "设计类型归类为暂定，类型特有检查点可能不完整。",
                            "由全文方法学段落确认设计类型。")
    for record in selection["records"]:
        if record["decision"] == "pending":
            add_uncertainty(f"selection:{record['record_id']}", record["note_zh"],
                            "该记录未进入候选集，未计入检索结果完成度。",
                            "补齐题录或摘要后重新筛选。")
        if record["import_state"] not in {"imported", "not_supplied"}:
            add_uncertainty(f"selection:{record['record_id']}",
                            f"材料声明的增量导入状态为 {record['import_state']}",
                            "该记录可能尚未完整收录。", "等待组织方增量导入完成。")
    for query in selection["queries"]:
        if not query["executed"]:
            add_uncertainty(f"selection:{query['query_id']}", "检索式未执行",
                            "该检索式的结果不作为结果报告。", "执行检索并补 results_pointer。")
    for note in notes:
        add_uncertainty("material", note, "相关材料未参与评价。", "补充材料后重跑。")

    manual_review = [u["uncertainty_id"] for u in uncertainties]
    operational = [n for n in notes]
    unmapped = [f for f in contract_fields(case) if f not in {
        "case_id", "status", "result", "evidence", "uncertainties", "changes", "change_log",
        "summary", "grades", "appraisal", "selection", "documents", "uncertainty",
        "reconciled_counts", "contract_conformance", "notes", "score", "grade"}]

    if not readback:
        status = "unable_to_determine"
    elif notes or operational:
        status = "partial"
    else:
        status = "success"

    result = {
        "summary": (f"对 {len(readback)} 篇文献按 {policy['thresholds']['core_item_count']} 条核心量表 + "
                    f"类型特有检查点产出「维度—判断—证据—等级」账本；"
                    f"corpus_grade={corpus['corpus_grade']}；"
                    f"弃权条目 {sum(len(d['abstained_items']) for d in readback)} 条（显式 ABSTAIN，非拒答）。"),
        "documents": readback,
        "grades": corpus,
        "appraisal": {"documents": readback, "row_total": sum(len(d["rows"]) for d in readback),
                      "abstain_total": sum(len(d["abstained_items"]) for d in readback),
                      "dimensions": policy["dimensions"], "core_item_count": len(policy["core_items"])},
        "selection": selection,
        "manual_review": {"queue": manual_review, "count": len(manual_review),
                          "note_zh": "人工复核入口：逐条 uncertainty 可改判，改动沉淀为量表/判据修订建议。"},
    }
    evidence = {
        "source_register": [
            {k: m[k] for k in ("source_id", "path", "role", "kind", "extraction", "chars", "sha256")}
            for m in materials],
        "locator_index": {sid: {"chunks": [{"chunk_id": c["chunk_id"], "locator": c["locator"],
                                            "tier": c["tier"], "heading": c["heading"]}
                                           for c in idx["chunks"]],
                                "has_page_markers": idx["has_page_markers"],
                                "default_tier": idx.get("default_tier", 2)}
                          for sid, idx in sorted(indexes.items())},
        "rubric": {"policy_version": policy["version"], "policy_sha256": policy_sha,
                   "dimensions": [d["dimension_id"] for d in policy["dimensions"]],
                   "item_ids": [i["item_id"] for i in policy["core_items"]]},
        "method": "scale-driven, evidence-anchored appraisal ledger",
        "artifacts": ["appraisal.md", "readback.json"],
    }
    changes = [
        {"artifact": "appraisal.json", "action": "created", "description": "由材料构建的账本（确定性输出）"},
        {"artifact": "result.json", "action": "created", "description": "按案例 output_contract 映射的结果"},
    ]
    mapped = [f for f in contract_fields(case) if f not in unmapped]
    ledger = {
        "schema": "research-quality-appraisal-ledger/v1",
        "case_id": str(case.get("case_id") or case_path.stem),
        "status": status,
        "policy": {"version": policy["version"], "sha256": policy_sha},
        "notes": notes,
        "result": result,
        "evidence": evidence,
        "uncertainties": uncertainties,
        "changes": changes,
        "operational_issues": operational,
        "documents": readback,
        "appraisal": {"rows": [r for d in readback for r in d["rows"]]},
        "contract_conformance": {"required_fields": contract_fields(case), "mapped_fields": mapped,
                                 "missing": unmapped},
    }
    if unmapped:
        status = "partial"
        ledger["status"] = status
        ledger["result"]["unmapped_contract_fields"] = unmapped
    return ledger


def render_markdown(ledger: dict, policy: dict) -> str:
    lines = [f"# 文献研究质量评价账本（{ledger['case_id']}）", "",
             f"- 状态：`{ledger['status']}`",
             f"- 量表：{policy['thresholds']['core_item_count']} 条核心检查点 + 类型特有检查点"
             f"（policy v{policy['version']}）",
             f"- corpus_grade：`{ledger['result']['grades']['corpus_grade']}`",
             f"- 弃权（ABSTAIN）条目：{ledger['result']['appraisal']['abstain_total']}（显式弃权是评分输出）",
             "", "## 一、文献清单与设计识别", "",
             "| 文献 | 设计 | 归类置信 | 核心等级 | 综合等级 | 弃权条目 |",
             "|---|---|---|---|---|---|"]
    for doc in ledger["result"]["documents"]:
        lines.append(f"| {doc['document_id']} | {doc['design']['name_zh']} | {doc['design']['confidence']} | "
                     f"{doc['core_grade']['overall_grade']} | {doc['grade']['overall_grade']} | "
                     f"{len(doc['abstained_items'])} |")
    for doc in ledger["result"]["documents"]:
        lines += ["", f"## 二、{doc['document_id']} 维度—判断—证据—等级表", "",
                  "| 条目 | 维度 | 判断 | 证据定位 | 原文片段（verbatim） | 层级 | 校验 |",
                  "|---|---|---|---|---|---|---|"]
        for row in doc["rows"]:
            if row["evidence"]:
                ev = row["evidence"][0]
                quote = ev["quote"].replace("|", "\\|")[:120]
                check = ev["quote_check"].get("status", "")
                lines.append(f"| {row['item_id']} | {row['dimension']} | {row['judgement']}"
                             f"（{row['judgement_zh']}） | {ev['locator']} | {quote} | "
                             f"{ev['evidence_tier']} | {check} |")
            else:
                lines.append(f"| {row['item_id']} | {row['dimension']} | {row['judgement']}"
                             f"（{row['judgement_zh']}） | — | **ABSTAIN：{row['abstain_reason'][:80]}** | "
                             f"— | abstain |")
        lines += ["", "### 分级依据（grade_derivation）", ""]
        for dim, value in doc["grade"]["per_dimension"].items():
            lines.append(f"- {dim}：score={value['score']} coverage={value['coverage']} → "
                         f"**{value['grade']}**（{value['items_graded']} 判定 / {value['items_abstained']} 弃权 / "
                         f"{value['items_not_applicable']} 不适用）")
        lines += ["", "### 偏倚领域信号", "",
                  "| 领域 | 信号 | 风险等级 | 依据条目 |", "|---|---|---|---|"]
        for domain, value in doc["bias_domains"].items():
            lines.append(f"| {domain} | {value['signal']} | {value['risk_level']} | {value['item_id']} |")
    sel = ledger["result"]["selection"]
    lines += ["", "## 三、检索与筛选记录（候选集、依据、遗漏）", "",
              f"检索主题词：{'、'.join(sel['topic_terms']) or '（未声明）'}", "",
              "| 记录 | 来源 | 决策 | 理由码 | 相关性依据 | 导入状态 |", "|---|---|---|---|---|---|"]
    for record in sel["records"]:
        lines.append(f"| {record['record_id']} | {record['source']} | {record['decision']} | "
                     f"{record['reason_code']} | {record['relevance_basis'][:60]} | {record['import_state']} |")
    lines += ["", sel["scope_note"], sel["order_basis"],
              "复核顺序：" + " → ".join(x["record_id"] for x in sel["candidates"])]
    for issue in sel["conflicts"]:
        lines.append(f"- {issue['identity']} / {issue['field']}：{issue['raw_by_source']}；"
                     f"{issue['resolution_basis']}，建议值：{issue['resolved_value']}")
    if sel["incomplete_declarations"]:
        lines.append(f"- 声明不完整，请回查题录（从 0 起）：{sel['incomplete_declarations']}")
    lines += ["", f"计数对账：{sel['reconciled_counts']}", "", "### 遗漏与覆盖声明", ""]
    for omission in sel["omissions"]:
        lines.append(f"- `{omission['kind']}`：{omission['detail_zh']}")
    lines += ["", "## 四、不确定性与人工复核队列", "",
              "| ID | 范围 | 原因 | 影响 | 需要的证据/动作 |", "|---|---|---|---|---|"]
    for row in ledger["uncertainties"]:
        lines.append(f"| {row['uncertainty_id']} | {row['scope']} | {row['reason'][:60]} | "
                     f"{row['impact'][:50]} | {row['resolution'][:50]} |")
    lines += ["", "> ABSTAIN（unclear/not_reported）是评分输出之一，不是拒答：条目照常列出并进入复核队列。",
              "> 本账本的每条 evidence.quote 都是材料文件的原文切片，并由 `evidence_check.py` 独立校验定位。", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build a research-quality appraisal ledger (advisory).")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--policy", default=str(DEFAULT_POLICY))
    ap.add_argument("--out", default="/app/work/appraisal.json")
    ap.add_argument("--markdown", default="")
    ap.add_argument("--result", default="")
    args = ap.parse_args(argv)

    policy, policy_sha = load_policy(pathlib.Path(args.policy))
    case_path = pathlib.Path(args.case)
    case, error = load_json(case_path) if case_path.is_file() else (None, "case file not found")
    if error or not isinstance(case, dict):
        ledger = {"schema": "research-quality-appraisal-ledger/v1",
                  "case_id": case_path.stem, "status": "failed", "notes": [f"无法读取案例输入：{error}"],
                  "result": {"summary": "案例输入不可读，未产出评价。", "documents": [],
                             "grades": {"corpus_grade": "insufficient_evidence"}, "appraisal": {"abstain_total": 0},
                             "selection": {"reconciled_counts": {}}},
                  "evidence": {}, "uncertainties": [], "changes": [], "documents": [], "appraisal": {"rows": []},
                  "contract_conformance": {"required_fields": [], "mapped_fields": [], "missing": []},
                  "policy": {"version": policy["version"], "sha256": policy_sha}}
    else:
        ledger = build(case, case_path, policy, policy_sha)

    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.markdown:
        md = pathlib.Path(args.markdown)
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text(ledger["notes"][0] if ledger["status"] == "failed" else render_markdown(ledger, policy), encoding="utf-8")
    if args.result:
        payload = map_contract(case if isinstance(case, dict) else {}, ledger)
        res = pathlib.Path(args.result)
        res.parent.mkdir(parents=True, exist_ok=True)
        res.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "case_id": ledger["case_id"], "status": ledger["status"],
        "documents": len(ledger["result"].get("documents", [])),
        "rows": ledger["result"].get("appraisal", {}).get("row_total", 0),
        "abstain_total": ledger["result"].get("appraisal", {}).get("abstain_total", 0),
        "corpus_grade": ledger["result"].get("grades", {}).get("corpus_grade"),
        "selection": ledger["result"].get("selection", {}).get("reconciled_counts", {}),
        "uncertainties": len(ledger["uncertainties"]),
        "out": str(out),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
