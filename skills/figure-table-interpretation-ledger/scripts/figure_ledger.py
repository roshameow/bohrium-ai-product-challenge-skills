#!/usr/bin/env python3
"""Build the reviewable interpretation ledger and the contract-shaped result.json.

Pipeline (all advisory, all deterministic):

    material_probe  -> probe.json      (what the material really contains)
    evidence_check  -> evidence.json   (does each declared anchor exist?)
    consistency_audit -> findings.json (the 20 published checks)
    severity_grade  -> grade.json      (derived severity + status)
    figure_ledger   -> result.json     (mapped to the case's output_contract)

Running it with no `--spec` is not an error: it still lands a contract-shaped
`result.json` with the honest gaps, so a partial deliverable exists from the
first second (budget rule A02). Exit code is always 0.

  # land an honest baseline first
  python3 /skills/weekly-skill/scripts/figure_ledger.py \
      --case /input/case.json --input-dir /input \
      --work /app/work --result /app/output/result.json

  # then declare what you read off the figure, and rebuild
  python3 /skills/weekly-skill/scripts/figure_ledger.py \
      --case /input/case.json --input-dir /input --spec /app/work/spec.json \
      --work /app/work --result /app/output/result.json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import pathlib
import subprocess
import time

POLICY_REL = "resources/figure-policy.json"
KIND_ZH = {}


def run_script(skill_root: pathlib.Path, name: str, argv: list) -> dict:
    script = skill_root / "scripts" / name
    if not script.exists():
        return {"rc": -1, "error": f"{name} not found", "stdout": "", "stderr": ""}
    try:
        proc = subprocess.run([sys.executable, "-B", str(script)] + argv,
                              capture_output=True, text=True, timeout=300)
        return {"rc": proc.returncode, "stdout": proc.stdout[-2000:], "stderr": proc.stderr[-2000:]}
    except Exception as exc:  # noqa: BLE001
        return {"rc": -1, "error": f"{type(exc).__name__}: {exc}", "stdout": "", "stderr": ""}


def load_json(path, default=None):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build the interpretation ledger (advisory, exit 0).")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--spec", default=None)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--result", default="/app/output/result.json")
    ap.add_argument("--probe", default=None)
    ap.add_argument("--evidence", default=None)
    ap.add_argument("--findings", default=None)
    ap.add_argument("--grade", default=None)
    ap.add_argument("--markdown", default=None)
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    t0 = time.time()
    skill_root = pathlib.Path(args.skill_root)
    policy = json.loads((skill_root / POLICY_REL).read_text(encoding="utf-8"))
    policy_sha = hashlib.sha256((skill_root / POLICY_REL).read_bytes()).hexdigest()
    kind_zh = {k: v.get("zh") for k, v in policy["element_kinds"].items()}

    work = pathlib.Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    steps = []

    probe_path = pathlib.Path(args.probe) if args.probe else work / "probe.json"
    if not probe_path.exists():
        steps.append(("material_probe", run_script(skill_root, "material_probe.py", [
            "--input-dir", args.input_dir, "--case", args.case, "--out", str(probe_path)])))
    probe = load_json(probe_path, {}) or {}

    case = load_json(args.case, None)
    case_error = None
    if case is None:
        if probe.get("case_loaded"):
            case = {}
        else:
            case_error = probe.get("case_error") or f"cannot read {args.case}"
            case = {}

    spec = load_json(args.spec, {}) if args.spec else {}
    has_spec = bool(spec)

    evidence_path = pathlib.Path(args.evidence) if args.evidence else work / "evidence.json"
    findings_path = pathlib.Path(args.findings) if args.findings else work / "findings.json"
    grade_path = pathlib.Path(args.grade) if args.grade else work / "grade.json"
    evidence, findings, grade = {}, {}, {}
    if has_spec:
        if not evidence_path.exists():
            steps.append(("evidence_check", run_script(skill_root, "evidence_check.py", [
                "--spec", args.spec, "--probe", str(probe_path), "--out", str(evidence_path)])))
        evidence = load_json(evidence_path, {}) or {}
        if not findings_path.exists():
            steps.append(("consistency_audit", run_script(skill_root, "consistency_audit.py", [
                "--spec", args.spec, "--probe", str(probe_path),
                "--evidence", str(evidence_path), "--out", str(findings_path)])))
        findings = load_json(findings_path, {}) or {}
        if not grade_path.exists():
            steps.append(("severity_grade", run_script(skill_root, "severity_grade.py", [
                "--findings", str(findings_path), "--probe", str(probe_path),
                "--spec", args.spec, "--out", str(grade_path)])))
        grade = load_json(grade_path, {}) or {}
    else:
        findings = {"checks": [{"check_id": c["id"], "name_zh": c["name_zh"],
                                "status": "not_checked", "finding_type": c["finding_type"],
                                "criticality": c["criticality"],
                                "reason_zh": "尚无元素清单（--spec 未提供）"}
                               for c in policy["consistency_checks"]],
                    "findings": [], "finding_count": 0, "coverage": 0.0,
                    "judged": 0, "pending": 0, "not_checked": len(policy["consistency_checks"]),
                    "severity_counts": {k: 0 for k in policy["severity_levels"]},
                    "finding_index": 0}

    anchor_status = {row["item_id"]: row for row in evidence.get("rows", [])}

    # ------------------------------------------------------------ inventory
    inventory = []
    for key, group in (("axes", "axis"), ("series", "series"), ("points", "data_point"),
                       ("error_bars", "error_bar"), ("significance", "significance_marker"),
                       ("scale_bars", "scale_bar"), ("panels", "panel"),
                       ("legend_entries", "legend_entry")):
        for item in spec.get(key, []) or []:
            eid = (item.get("element_id") or item.get("panel_id") or item.get("token") or "?")
            anchor = item.get("locator") or {}
            row = anchor_status.get(eid, {})
            inventory.append({
                "element_id": eid,
                "declared_kind": item.get("kind") or group,
                "kind_zh": kind_zh.get(item.get("kind") or group, kind_zh.get(group, "")),
                "panel_id": item.get("panel_id"),
                "label": item.get("label") or item.get("name") or item.get("token"),
                "unit": item.get("unit"),
                "scale_type": item.get("scale_type"),
                "value": item.get("value") if item.get("value") is not None else item.get("y"),
                "error_bar_definition": item.get("definition"),
                "n": item.get("n"),
                "decimals": item.get("decimals"),
                "evidence_tier": row.get("tier", (anchor.get("tier"))),
                "anchor_status": row.get("status", "undeclared" if not anchor else "unknown"),
                "locator": anchor,
            })
    for table in spec.get("tables", []) or []:
        anchor = table.get("locator") or {}
        row = anchor_status.get(str(table.get("table_id")), {})
        inventory.append({
            "element_id": table.get("table_id"),
            "declared_kind": table.get("kind") or "table",
            "kind_zh": "字面表格",
            "panel_id": None,
            "label": table.get("title"),
            "unit": ", ".join(str(u) for u in (table.get("column_units") or table.get("units") or [])[:8]),
            "scale_type": None,
            "value": None,
            "error_bar_definition": None,
            "n": table.get("reported_total_n"),
            "decimals": None,
            "evidence_tier": row.get("tier", anchor.get("tier")),
            "anchor_status": row.get("status", "unknown"),
            "locator": anchor,
        })

    # ------------------------------------------------------------ claim chain
    claim_chain = []
    contract_claims = []
    uncertainties = []
    for claim in spec.get("claims", []) or []:
        cid = claim.get("claim_id")
        row = anchor_status.get(cid, {})
        status = row.get("status")
        kind = claim.get("kind") or "unverifiable"
        # A claim whose anchor failed verification is capped, not deleted.
        effective_kind = kind
        cap_reason = None
        if status in ("not_found", "misplaced", "visual_unanchored") and kind in ("readable", "inferred", "conflict"):
            effective_kind = "unverifiable"
            cap_reason = f"定位未通过独立复检（{status}），按 A05 封顶为待复核/无法确定"
        if kind == "readable" and row.get("tier", 1) and int(row.get("tier", 1)) > policy["met_tier_max"]:
            effective_kind = "inferred" if effective_kind == "readable" else effective_kind
            cap_reason = cap_reason or f"证据层级 {row.get('tier')} > met_tier_max={policy['met_tier_max']}，不能算“图中直接可读”"
        entry = {
            "claim_id": cid,
            "text": claim.get("text"),
            "kind": kind,
            "kind_zh": policy["output_contract"]["claim_kind_zh"].get(kind, kind),
            "effective_kind": effective_kind,
            "effective_kind_zh": policy["output_contract"]["claim_kind_zh"].get(effective_kind, effective_kind),
            "evidence": claim.get("evidence"),
            "source_id": claim.get("source_id"),
            "location": claim.get("location"),
            "implication": claim.get("implication"),
            "supports": claim.get("supports") or [],
            "anchor_status": status or "undeclared",
            "tier": row.get("tier"),
            "cap_reason_zh": cap_reason,
            "only_supported_by_figure": bool(status in ("verified", "visual_anchored")),
        }
        claim_chain.append(entry)
        contract_claims.append({
            "kind": kind,
            "kind_zh": policy["output_contract"]["claim_kind_zh"].get(kind, kind),
            "evidence": claim.get("evidence"),
            "source_id": claim.get("source_id"),
            "location": claim.get("location"),
            "text": claim.get("text"),
            "implication": claim.get("implication"),
            "anchor_status": status or "undeclared",
            "evidence_tier": row.get("tier"),
        })
        if effective_kind != kind:
            uncertainties.append({"item": cid, "kind": "capped_claim_kind",
                                  "reason_zh": cap_reason})

    for gap in probe.get("unprovided_figure_gaps", []):
        uncertainties.append({"item": gap["token"], "kind": "unprovided_figure",
                              "reason_zh": gap["reason_zh"], "found_in": gap["found_in"]})
    for rec in probe.get("image_fidelity", []):
        if not rec.get("found"):
            uncertainties.append({"item": rec.get("declared_file"), "kind": "required_image_missing",
                                  "reason_zh": "scope 声明的图片不在材料中，无法读取"})
        elif not rec.get("match"):
            uncertainties.append({"item": rec.get("declared_file"), "kind": "image_sha256_mismatch",
                                  "reason_zh": f"实际 sha256={str(rec.get('actual_sha256'))[:16]}… 与声明 "
                                               f"{str(rec.get('declared_sha256'))[:16]}… 不一致"})
    for rec in probe.get("table_fidelity", []):
        if not rec.get("present"):
            uncertainties.append({"item": rec.get("table_id"), "kind": "required_table_missing",
                                  "reason_zh": "scope 声明的字面表格未在材料 JSON 中找到"})
    for row in findings.get("findings", []):
        if row.get("check_id") in ("C07",) and row.get("severity") in ("S1", "S2"):
            uncertainties.append({"item": row.get("item_id"), "kind": row["check_id"],
                                  "reason_zh": row.get("message_zh")})
    for item in spec.get("uncertainties", []) or []:
        uncertainties.append(item if isinstance(item, dict) else {"item": str(item),
                                                                  "kind": "declared",
                                                                  "reason_zh": str(item)})

    # ------------------------------------------------------------ build result
    contract = (case.get("output_contract") if isinstance(case, dict) else None) or {}
    required_fields = list(contract.keys()) or policy["output_contract"]["fallback_required_fields"]
    grade = grade or {}
    status = grade.get("run_status") or ("partial" if has_spec else "insufficient_evidence")
    if case_error:
        status = "input_error"
    if status not in policy["output_contract"]["status_values"]:
        status = "insufficient_evidence"

    coverage_block = {
        "checks_coverage": findings.get("coverage", 0.0),
        "required_object_coverage": grade.get("required_objects", {}).get("object_coverage", 0.0),
        "required_images": grade.get("required_objects", {}).get("images", probe.get("required_images", [])),
        "required_tables": grade.get("required_objects", {}).get("tables", probe.get("required_tables", [])),
        "parsed_images": grade.get("required_objects", {}).get("parsed_images", []),
        "parsed_tables": grade.get("required_objects", {}).get("parsed_tables", []),
        "missing_images": grade.get("required_objects", {}).get("missing_images", []),
        "missing_tables": grade.get("required_objects", {}).get("missing_tables", []),
        "elements": len(inventory),
        "claims": len(claim_chain),
        "interpretation_verdict": grade.get("interpretation_verdict", "review"),
        "verdict_reasons": grade.get("verdict_reasons", []),
    }

    result = {
        "schema": "figure-interpretation-ledger/v1",
        "policy_sha256": policy_sha,
        "element_inventory": inventory,
        "consistency_findings": findings.get("findings", []),
        "consistency_checks": findings.get("checks", []),
        "claim_chain": claim_chain,
        "coverage": coverage_block,
        "gaps": grade.get("gaps", {"unprovided_figure_gaps": probe.get("unprovided_figure_gaps", []),
                                   "missing_required_images": coverage_block["missing_images"],
                                   "missing_required_tables": coverage_block["missing_tables"]}),
        "severity_summary": {"counts": findings.get("severity_counts", {}),
                             "finding_index": findings.get("finding_index", 0),
                             "matrix": policy["severity_matrix"],
                             "weights": policy["severity_weights"]},
    }

    contract_conformance = {
        "required_fields": required_fields,
        "present_fields": [],
        "missing_fields": [],
        "status_value_valid": status in policy["output_contract"]["status_values"],
        "claim_kinds_valid": all(c["kind"] in policy["output_contract"]["claim_kinds"]
                                 for c in claim_chain),
    }
    payload = {
        "case_id": (case.get("case_id") if isinstance(case, dict) else None)
                   or probe.get("case_id") or "unknown",
        "status": status,
        "status_zh": policy["output_contract"]["status_map_zh"].get(status, ""),
        "result": result,
        "claims": contract_claims,
        "uncertainties": uncertainties,
        "evidence": {
            "input_dir": probe.get("input_dir"),
            "case_path": probe.get("case_path"),
            "materials": [{k: m[k] for k in ("path", "kind", "bytes", "sha256",
                                             "extraction_quality", "tier_default")
                           if k in m} for m in probe.get("materials", [])],
            "image_fidelity": probe.get("image_fidelity", []),
            "table_fidelity": probe.get("table_fidelity", []),
            "required_images": probe.get("required_images", []),
            "required_tables": probe.get("required_tables", []),
            "anchor_counts": evidence.get("counts", {}),
            "verified_anchors": evidence.get("verified_total", 0),
            "capped_anchors": evidence.get("capped", []),
            "scope_id": probe.get("scope_id"),
        },
        "changes": [
            {"what": "material_probe", "why": "登记真实文件并核对 scope 的 sha256/表 id"},
            {"what": "evidence_check", "why": "独立复检每条声明的定位是否真的在材料里"},
            {"what": "consistency_audit", "why": "执行公开的 20 条确定性一致性检查"},
            {"what": "severity_grade", "why": "由公开矩阵推导严重度与状态，不自由设定"},
        ],
        "contract_conformance": contract_conformance,
        "notes": {
            "policy_schema": policy["schema_version"],
            "policy_sha256": policy_sha,
            "advisory_scripts": True,
            "exit_policy": "all scripts exit 0; abstention is a graded output, not a refusal",
            "budget": policy["runtime"],
            "generated_by": "figure_ledger.py",
            "steps": [{"script": s, "rc": r.get("rc"), "error": r.get("error")} for s, r in steps],
        },
    }
    for field in required_fields:
        if field in payload:
            contract_conformance["present_fields"].append(field)
        else:
            contract_conformance["missing_fields"].append(field)
    if contract_conformance["missing_fields"]:
        payload["status"] = "partial" if payload["status"] == "answered" else payload["status"]
        payload["uncertainties"].append({
            "item": "contract", "kind": "unmapped_contract_field",
            "reason_zh": f"契约要求字段 {contract_conformance['missing_fields']} 无法从材料映射；"
                         f"已保留实质账本，绝不为了填字段而编造内容。"})

    result_path = pathlib.Path(args.result)
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    try:
        markdown = render_markdown(payload, policy)
        md_path = pathlib.Path(args.markdown) if args.markdown else work / "ledger.md"
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(markdown, encoding="utf-8")
        # human-readable companion next to the JSON, so the deliverable is inspectable
        (result_path.parent / "interpretation-notes.md").write_text(markdown, encoding="utf-8")
    except Exception as exc:  # noqa: BLE001 - the JSON deliverable already exists
        payload["notes"]["markdown_error"] = f"{type(exc).__name__}: {exc}"

    summary = {
        "ok": True, "case_id": payload["case_id"], "status": status,
        "elements": len(inventory), "claims": len(claim_chain),
        "findings": len(findings.get("findings", [])),
        "severity": findings.get("severity_counts", {}),
        "coverage": findings.get("coverage", 0.0),
        "result": str(result_path),
        "missing_contract_fields": contract_conformance["missing_fields"],
        "elapsed_ms": round((time.time() - t0) * 1000, 2),
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
    else:
        print(f"figure_ledger: case={payload['case_id']} status={status} "
              f"elements={len(inventory)} claims={len(claim_chain)} -> {result_path}")
    return 0


def render_markdown(payload: dict, policy: dict) -> str:
    lines = []
    lines.append(f"# 图表解读账本 — {payload['case_id']}")
    lines.append("")
    lines.append(f"- 运行状态（契约）：**{payload['status']}** — {payload.get('status_zh','')}")
    cov = payload["result"]["coverage"]
    lines.append(f"- 检查覆盖度：{cov['checks_coverage']:.3f}；必做对象覆盖度："
                 f"{cov['required_object_coverage']:.3f}")
    lines.append(f"- 解读判定：**{cov['interpretation_verdict']}** "
                 f"（{'; '.join(cov['verdict_reasons']) or '无缺口'}）")
    lines.append("")
    lines.append("## 一、元素清单（逐元素，带定位与证据层级）")
    lines.append("")
    lines.append("| 元素 | 类型 | 面板 | 标签/名称 | 单位 | 尺度 | 读数 | 误差线语义 | n | 层级 | 锚点状态 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for row in payload["result"]["element_inventory"][:400]:
        lines.append("| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            row.get("element_id"), row.get("kind_zh") or row.get("declared_kind"),
            row.get("panel_id") or "", row.get("label") or "", row.get("unit") or "",
            row.get("scale_type") or "", row.get("value") if row.get("value") is not None else "",
            row.get("error_bar_definition") or "", row.get("n") if row.get("n") is not None else "",
            row.get("evidence_tier") if row.get("evidence_tier") is not None else "",
            row.get("anchor_status")))
    lines.append("")
    lines.append("## 二、确定性一致性检查（20 条公开检查）")
    lines.append("")
    lines.append("| 检查 | 名称 | 状态 | 严重度类型 | criticality |")
    lines.append("|---|---|---|---|---|")
    for row in payload["result"]["consistency_checks"]:
        lines.append(f"| {row.get('check_id')} | {row.get('name_zh','')} | {row.get('status')} | "
                     f"{row.get('finding_type','')} | {row.get('criticality','')} |")
    lines.append("")
    if payload["result"]["consistency_findings"]:
        lines.append("### 发现（每条带 {field, offending value, limit}）")
        lines.append("")
        lines.append("| 检查 | 严重度 | 依据 | 说明 |")
        lines.append("|---|---|---|---|")
        for f in payload["result"]["consistency_findings"]:
            basis = f"{f['basis']['field']} = {f['basis']['offending_value']} (限 {f['basis']['limit']})"
            lines.append(f"| {f['check_id']} | {f['severity']} | {basis} | {f['message_zh']} |")
        lines.append("")
    lines.append("## 三、claim → evidence → implication")
    lines.append("")
    lines.append("| 结论 | 类型 | 有效性 | 依据定位 | 含义 | 仅由图表支持 |")
    lines.append("|---|---|---|---|---|---|")
    for c in payload["result"]["claim_chain"]:
        lines.append("| {} | {} ({}) | {} | {} @ {} | {} | {} |".format(
            c["claim_id"], c["kind"], c.get("kind_zh", ""),
            c["anchor_status"], str(c.get("evidence"))[:60], c.get("location"),
            str(c.get("implication"))[:80], c["only_supported_by_figure"]))
    lines.append("")
    lines.append("## 四、缺口与不确定（分级输出，不是拒答）")
    lines.append("")
    for item in payload["uncertainties"][:200]:
        lines.append(f"- `{item.get('kind')}` {item.get('item')} — {item.get('reason_zh')}")
    if not payload["uncertainties"]:
        lines.append("- 无")
    lines.append("")
    lines.append("> 本账本由 advisory 脚本生成：所有脚本恒 exit 0；弃权（待复核/无法确定）是输出语义，"
                 "不是拒绝。")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"ok": False, "advisory": True,
                          "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        raise SystemExit(0)
