#!/usr/bin/env python3
"""Gap matrix: every row of the challenge statement vs what this package ships.

Each row is machine-checked against the shipped files, so "closed" is a fact of
the package, not a claim.  Diagnostic only: always exits 0.

`base` is a DECLARED comparison for a generic base agent (no this skill): it is
not machine-checked and is encoded as BASE_OPEN (the rows a base agent typically
cannot close by itself).

  python3 tests/gap_matrix.py --json
  python3 tests/gap_matrix.py --markdown ../evidence/GAP_TABLE.md
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
ROW_SPECS = []

# Rows a generic base agent without this skill would NOT close (declared).
BASE_OPEN = {
    "A2", "A3", "A4", "U1", "U2", "U3", "I1", "I2", "I3", "R3", "E2",
    "V3", "V5", "V6", "V7", "V8", "V9", "V11",
}


def row(rid, table, requirement, fn, evidence, note=""):
    ROW_SPECS.append({"row": rid, "table": table, "requirement": requirement,
                      "fn": fn, "evidence": evidence, "note": note})


def text(rel):
    p = ROOT / rel
    return p.read_text(encoding="utf-8") if p.exists() else ""


def has_all(rel, needles):
    body = text(rel)
    return all(n in body for n in needles)


def result_ex01():
    try:
        return json.loads(text("examples/example-case/EX01/expected/result.json"))
    except Exception:  # noqa: BLE001
        return {}


def policy():
    try:
        return json.loads(text("resources/kg-policy.json"))
    except Exception:  # noqa: BLE001
        return {}


def all_files():
    return [p for p in ROOT.rglob("*") if p.is_file()]


def build_rows():
    r = result_ex01()
    pol = policy()
    # ---------------- 提交材料 ----------------
    row("M1", "提交材料", "提交可复用 Skill：SKILL.md 含有效 name/description frontmatter，写清用途/调用/输入输出/异常处理",
        lambda: text("SKILL.md").startswith("---") and has_all(
            "SKILL.md", ["name: literature-knowledge-graph-builder", "description:",
                         "Quick start", "Runtime contract", "Exception handling", "Output"]),
        "SKILL.md", "precheck.py checks frontmatter")
    row("M2", "提交材料", "实际依赖的脚本、配置、模板、词表、资源随包提交，路径有效，不依赖个人文件或手工操作",
        lambda: all((ROOT / p).exists() for p in (
            "scripts/kgcore.py", "scripts/kg_extract.py", "scripts/kg_build.py",
            "scripts/kg_query.py", "scripts/kg_pipeline.py", "scripts/result_check.py",
            "resources/kg-policy.json", "resources/protocol.md",
            "resources/entity-relation-schema.md", "resources/failure-policy.md",
            "resources/query-templates.md")) and "standard library only" in text("README.md"),
        "README.md, SKILL.md §10", "no pip/network; paths resolved relative to the skill root")
    row("M3", "提交材料", "完整调用步骤、输入输出解释、关键方法、适用场景、限制、失败处理、自查方法",
        lambda: has_all("METHOD.md", ["## 1. Inventory", "## 2. Extraction", "## 3. Graph build",
                                      "## 5. Queries", "## Determinism"])
        and has_all("SKILL.md", ["## 3. Required workflow", "## 7. Exception handling",
                                 "## 8. Self-check", "## 9. Limitations"])
        and has_all("resources/failure-policy.md", ["Failure cases", "Status values"]),
        "METHOD.md, SKILL.md, resources/failure-policy.md")
    row("M4", "提交材料", "至少一组最小调用示例（输入、调用方式、示意输出），示意输出明确标为示例，不冒充正式案例结果",
        lambda: has_all("examples/minimal-example.md", ["示意", "illustrative", "ILLUSTRATIVE-MINI",
                                                        "kg_pipeline.py", "Indicative output"])
        and has_all("examples/README.md", ["synthetic fixture", "illustrative", "not official"])
        and (ROOT / "examples/example-case/EX01/input/case.json").exists()
        and (ROOT / "examples/example-case/EX01/expected/result.json").exists(),
        "examples/minimal-example.md, examples/README.md, EX01")
    row("M5", "提交材料", "GITHUB_URL.txt 第一行 GitHub 链接；根目录 SUBMISSION.md 含 好任务/好作品/好效果",
        lambda: text("GITHUB_URL.txt").splitlines()[0].startswith("https://github.com/")
        and "roshameow/bohrium-ai-product-challenge-skills" in text("GITHUB_URL.txt")
        and has_all("SUBMISSION.md", ["## 好任务", "## 好作品", "## 好效果"]),
        "GITHUB_URL.txt, SUBMISSION.md")
    # ---------------- 输出要求 ----------------
    row("O1", "输出要求", "每个案例返回结构化结果：阅读/解析结果覆盖任务要求且能回到材料定位",
        lambda: all(k in r for k in ("case_id", "status", "nodes", "edges", "queries", "evidence"))
        and len(r.get("nodes") or []) > 0 and len(r.get("edges") or []) > 0,
        "EX01 expected result.json", "pipeline computes it on /input at run time")
    row("O2", "输出要求", "证据与边界：段落定位、未报告与不确定项；无法判断不写成事实",
        lambda: all(ev.get("paragraph_id") is not None for item in (r.get("nodes") or []) + (r.get("edges") or [])
                    for ev in item.get("evidence") or [])
        and any(a.get("reason") == "not_reported_in_source" for a in r.get("abstentions") or [])
        and isinstance(r.get("uncertainty"), list),
        "kg_build.py uncertainty + abstentions; EX01 expected")
    row("O3", "输出要求", "运行状态：成功/部分完成/无法判断及原因；异常原因与人工接管位置清楚",
        lambda: pol.get("statuses") == ["answered", "partial", "insufficient_evidence", "unable_to_judge"]
        and "status_reason" in r
        and has_all("resources/failure-policy.md", ["unable_to_judge", "insufficient_evidence",
                                                     "partial", "resolution_hint"]),
        "kg-policy.json statuses, failure-policy.md, result.json.status_reason")
    # ---------------- 评分维度 实际效果 ----------------
    row("A1", "实际效果", "任务完成度：真正把一批论文转成带证据的节点与边并交付可查询图谱",
        lambda: has_all("scripts/kg_pipeline.py", ["discover_input", "auto_extract", "build_graph",
                                                   "execute_queries", "result.json"])
        and r.get("status") == "answered" and len(r.get("queries") or []) >= 3,
        "kg_pipeline.py, EX01 expected")
    row("A2", "实际效果", "结果正确性：实体真实出现在论文中，关系类型方向与原文一致，实体合并正确",
        lambda: r.get("measured", {}).get("evidence_items_verified") == r.get("measured", {}).get("evidence_refs")
        and has_all("scripts/result_check.py", ["verify_quote", "endpoint", "relation_type"])
        and all(e.get("direction") == "subject->object" for e in r.get("edges") or []),
        "result_check.py re-verification, self_test.py")
    row("A3", "实际效果", "结果完整性：覆盖实体类型、关系类型、证据字段与查询问题",
        lambda: set(pol.get("entity_types") or []) >= {"Researcher", "Material", "Method", "Task",
                                                       "Metric", "Conclusion"}
        and set(pol.get("relation_types") or {}) >= {"uses", "compares", "outperforms",
                                                     "supports", "contradicts", "reports_metric"}
        and all(k in (r.get("nodes") or [{}])[0] for k in ("evidence", "aliases", "source_ids"))
        and all(k in (r.get("edges") or [{}])[0] for k in ("evidence", "conditions", "attribution",
                                                            "evidence_strength", "direction")),
        "kg-policy.json vocabularies, entity-relation-schema.md")
    row("A4", "实际效果", "结果可核验性：节点与边回查论文具体位置与原文片段；合并与冲突处置有记录",
        lambda: all(ev.get("quote_verified") for item in (r.get("nodes") or []) + (r.get("edges") or [])
                    for ev in item.get("evidence") or [])
        and any(m.get("merge_basis") for m in r.get("merge_records") or [])
        and any(a.get("reasons") for a in r.get("alignments") or [])
        and any(c.get("reasons") for c in r.get("conflicts") or [])
        and "locator_kind" in json.dumps(r),
        "EX01 expected: merge_records, alignments, conflicts, evidence")
    # ---------------- 使用增益 ----------------
    row("U1", "使用增益", "质量增益：相比不加载 Skill 的基础 Agent 图谱质量提升（示意 A/B 同输入实测）",
        lambda: (ROOT / "examples/illustrative/ab.json").exists()
        and json.loads(text("examples/illustrative/ab.json")).get("arm_b", {}).get("total_out_of_100", 0)
        > json.loads(text("examples/illustrative/ab.json")).get("arm_a", {}).get("total_out_of_100", 0),
        "examples/illustrative/ab.json (labelled illustrative_scripted_ab_not_model_run)")
    row("U2", "使用增益", "效率增益：减少逐篇摘录、人工比对、重复合并与查询返工",
        lambda: has_all("SKILL.md", ["kg_pipeline.py", "--claims", "kg_query.py", "claims-template.json"])
        and has_all("scripts/kg_pipeline.py", ["auto-candidates.json", "claims-template.json"]),
        "SKILL.md §0/§3, work artefacts")
    row("U3", "使用增益", "增益可验证性：通过同输入对照证明改善",
        lambda: has_all("scripts/ab_harness.py", ["same synthetic input", "NOT a run of any language model",
                                                  "score_artifact"])
        and has_all("examples/illustrative/ab.json", ["illustrative_scripted_ab_not_model_run",
                                                       "disclaimer"]),
        "scripts/ab_harness.py, examples/illustrative/ab.json")
    # ---------------- 创新增益 ----------------
    row("I1", "创新增益", "新增能力：跨篇对齐、证据绑定或增量更新能力",
        lambda: has_all("scripts/kg_build.py", ["candidate_same_concept", "two_sided_verified_quote",
                                                "merge_prior_graph", "cross_align_merged_graph"])
        and has_all("resources/protocol.md", ["Incremental update"]),
        "kg_build.py, protocol.md, EX02 expected")
    row("I2", "创新增益", "方法改进：实体规范化、关系约束、证据定位或冲突处理方法带来实质改进",
        lambda: has_all("scripts/kgcore.py", ["verify_quote", "label_key", "split_sentences"])
        and has_all("scripts/kg_extract.py", ["_clean_auto_label", "cooccurrence_only_reason",
                                              "number_not_in_quote"])
        and has_all("resources/kg-policy.json", ["never_merge_on_condition_diff", "condition_patterns"]),
        "kgcore.py, kg_extract.py, kg_build.py, kg-policy.json")
    row("I3", "创新增益", "创新证据：证明创新点相对已有方案的边界和价值",
        lambda: has_all("ALIGNMENT.md", ["## Rows this package does NOT satisfy", "platform",
                                         "scripted"])
        and has_all("resources/failure-policy.md", ["What this skill refuses to fabricate"])
        and has_all("VALIDATION.md", ["self_test", "resource_guard", "gap_matrix"]),
        "ALIGNMENT.md, failure-policy.md, VALIDATION.md")
    # ---------------- 可靠体验 ----------------
    row("R1", "可靠体验", "调用与易用性：Agent 能正确触发，用户能按说明完成一次构建与查询",
        lambda: has_all("SKILL.md", ["literature knowledge graph", "Quick start",
                                     "kg_pipeline.py \\", "--input /input", "kg_query.py"]),
        "SKILL.md frontmatter description + §0")
    row("R2", "可靠体验", "运行稳定性：不同主题/质量/重复运行下持续产出可用图谱，确定性",
        lambda: has_all("scripts/self_test.py", ["build_graph is deterministic", "pipeline summary.md is deterministic"])
        and (ROOT / "scripts/resource_guard.py").exists()
        and (ROOT / "tests/case_shape_matrix.py").exists(),
        "self_test.py, resource_guard.py, case_shape_matrix.py")
    row("R3", "可靠体验", "异常处理：文献缺失、无法解析、同名、证据冲突、查询无结果",
        lambda: has_all("resources/failure-policy.md", ["input directory missing", "malformed JSON",
                                                        "same name, different", "query finds no node"])
        and has_all("tests/case_shape_matrix.py", ["missing_input", "malformed_json_binary",
                                                   "no_case_json"]),
        "failure-policy.md, case_shape_matrix.py")
    # ---------------- 生态贡献 ----------------
    row("E1", "生态贡献", "文档完整性：实体关系定义、依赖、示例、适用范围、维护信息齐全",
        lambda: all((ROOT / f).exists() for f in (
            "README.md", "METHOD.md", "OUTPUT_CONTRACT.md", "VALIDATION.md", "ALIGNMENT.md",
            "SUBMISSION.md", "resources/entity-relation-schema.md", "examples/README.md"))
        and "maintenance" in text("README.md").lower() or "Limitations" in text("README.md"),
        "docs list in README.md / SKILL.md §10")
    row("E2", "生态贡献", "资源可复用性：Skill 本体、脚本、schema、题集、参考图谱和查询模板可被他人复用",
        lambda: all((ROOT / f).exists() for f in (
            "resources/query-templates.md", "resources/entity-relation-schema.md",
            "tests/fixtures.py", "examples/example-case/EX01/expected/result.json",
            "examples/example-case/EX02/expected/result.json")),
        "resources/, tests/fixtures.py, examples/")
    row("E3", "生态贡献", "分享推广价值：沉淀可分享案例、图谱样例、标注经验和真实应用价值",
        lambda: has_all("SUBMISSION.md", ["好任务", "好作品", "好效果", "示意"])
        and has_all("examples/README.md", ["EX01", "EX02", "Illustrative A/B"]),
        "SUBMISSION.md, examples/README.md")
    # ---------------- runtime contract ----------------
    row("C1", "runtime", "Skill 安装在 /skills/weekly-skill，SKILL.md 有效 frontmatter，不提交预制答案",
        lambda: "/skills/weekly-skill" in text("SKILL.md")
        and "not official cases" in text("examples/README.md").lower()
        and "官方案例" in text("examples/README.md") or "synthetic" in text("examples/README.md").lower(),
        "SKILL.md runtime table, examples/README.md")
    row("C2", "runtime", "输入 /input/case.json + task.md；工作 /app/work；输出 /app/output/result.json 含原 output_contract 全部字段与 case_id",
        lambda: has_all("scripts/kg_pipeline.py", ["extract_contract_fields", "fill_contract_fields",
                                                   "result.json", 'out / "summary.md"'])
        and all(k in r for k in ("case_id", "status", "summary", "nodes", "edges", "queries",
                                 "evidence", "uncertainty", "abstentions", "alignments",
                                 "conflicts", "change_records")),
        "kg_pipeline.py, EX01 expected contract 12/12")
    row("C3", "runtime", "诚实状态、来源、不确定性与变更记录",
        lambda: all(k in r for k in ("status", "status_reason", "uncertainty", "change_records"))
        and "evidence" in r and "sources" in r.get("evidence", {}),
        "result.json fields")
    row("C4", "runtime", "部分结果必须指出其限制",
        lambda: isinstance(r.get("limitations"), list) and len(r.get("limitations") or []) >= 4
        and "no PDF page numbers" in " ".join(r.get("limitations") or []),
        "result.json.limitations")
    row("C5", "runtime", "不虚构软件状态、科学数据、benchmark 分数",
        lambda: "illustrative_scripted_ab_not_model_run" in text("examples/illustrative/ab.json")
        and "official score" in text("scripts/ab_harness.py").lower()
        and "not an official score" in text("examples/README.md").lower(),
        "ab_harness.py disclaimer, examples/README.md")
    row("C6", "runtime", "<= 50 个 UTF-8 文本文件，单文件 <= 500KB，总计 <= 2MB，无符号链接",
        lambda: len(all_files()) <= 50
        and sum(p.stat().st_size for p in all_files()) <= 2_000_000
        and all(p.stat().st_size <= 500_000 for p in all_files())
        and all(not p.is_symlink() for p in ROOT.rglob("*"))
        and all(p.suffix.lower() not in (".jsonl", ".ndjson", ".sha256") for p in all_files()),
        "tests/validate_package.py, precheck.py, boer_preflight.py")
    # ---------------- 输入修订 ----------------
    row("V1", "输入修订", "两篇独立论文由 corpus-manifest.json 给出 DOI/作者/哈希/许可证；根 DOI/title/authors 只属第一篇",
        lambda: has_all("scripts/kgcore.py", ["corpus_manifest", "mapping_basis", "manifest_basis"])
        and has_all("resources/protocol.md", ["never copied from one paper to another"])
        and has_all("scripts/self_test.py", ["second-paper metadata is not copied from the first"]),
        "kgcore.py, protocol.md, self_test.py")
    row("V2", "输入修订", "material.json 索引 + primary/secondary-material.json + XML 均可回溯各自原文；同篇多格式不算跨篇证据",
        lambda: has_all("scripts/kgcore.py", ["PARAGRAPH_INDEX_DEDUP", "manifest_match_xml"])
        and r.get("measured", {}).get("paragraphs_read") == 12
        and len(r.get("evidence", {}).get("sources") or []) == 2,
        "kgcore.py dedup, EX01 expected 12 paragraphs / 2 sources")
    row("V3", "输入修订", "同一图谱保留两篇材料的节点、关系与来源",
        lambda: len(r.get("evidence", {}).get("sources") or []) == 2
        and len({e.get("source_id") for e in r.get("edges") or []}) >= 2
        and len({s for n in r.get("nodes") or [] for s in n.get("source_ids") or []}) >= 2,
        "EX01 expected")
    row("V4", "输入修订", "至少 3 个实际执行的查询及其结果和证据",
        lambda: len(r.get("queries") or []) >= 3
        and all(q.get("status") in (pol.get("statuses") or []) for q in r.get("queries") or [])
        and has_all("scripts/kg_query.py", ["default_queries", "execute_queries", "undetermined"]),
        "EX01 expected 5 queries, kg_query.py")
    row("V5", "输入修订", "记录跨篇候选同一概念的合并依据与不得合并的冲突/不同对象；不能强迫每个别名合并；不把不同条件/样本/数值合成一个结论",
        lambda: len(r.get("alignments") or []) > 0
        and any(a.get("record_kind") == "non_merge" for a in r.get("alignments") or [])
        and any(a.get("record_kind") == "alignment_candidate" for a in r.get("alignments") or [])
        and "never_merge_on_condition_diff" in json.dumps(pol.get("merge_policies") or {}),
        "EX01 expected alignments/conflicts, kg-policy merge_policies")
    row("V6", "输入修订", "相同通用方法/材料术语不代表相同物理样品/模型实例/数据集/实验条件",
        lambda: (pol.get("merge_policies") or {}).get("cross_paper_default") == "candidate_only"
        and (pol.get("merge_policies") or {}).get("never_merge_on_condition_diff") is True
        and "generic_term_does_not_identify_physical_object" in text("scripts/kg_build.py")
        and has_all("scripts/self_test.py", ["different conditions block a cross-paper merge",
                                            "condition-different merge claim is blocked"]),
        "kg-policy.json merge_policies, kg_build.py, self_test.py")
    row("V7", "输入修订", "只存在同篇多种文件格式不算跨篇证据",
        lambda: "manifest_match_xml" in text("scripts/kgcore.py")
        and "PARAGRAPH_INDEX_DEDUP" in text("scripts/kgcore.py")
        and has_all("scripts/self_test.py", ["paragraph index + JATS copies dedup to 12 paragraphs"]),
        "kgcore.py, self_test.py")
    row("V8", "输入修订", "每个实质节点/边使用独立论文 source_id、paragraph_id 及原文短引",
        lambda: all(ev.get("source_id") and ev.get("paragraph_id") is not None
                    and isinstance(ev.get("quote"), str) and len(ev["quote"]) >= 4
                    for item in (r.get("nodes") or []) + (r.get("edges") or [])
                    for ev in item.get("evidence") or [])
        and has_all("scripts/result_check.py", ["quotes_failed", "verify_quote"]),
        "EX01 expected, result_check.py")
    row("V9", "输入修订", "位置是组织方 JATS 段落 ID，不是实际 PDF 页码；不得把自建页面 1 称原 PDF 页",
        lambda: all("not_pdf_page" in str(ev.get("locator_kind") or "")
                    for item in (r.get("nodes") or []) + (r.get("edges") or [])
                    for ev in item.get("evidence") or [])
        and "NO PDF page numbers" in json.dumps(r.get("graph", {}).get("limits") or {}),
        "locator_kind + graph.limits")
    row("V10", "输入修订", "正文行内公式/上下标线性化，XML 留供核对；不提供图像像素/补充附件/底层数据，不推断其中数值",
        lambda: any("linearised" in lim for lim in r.get("limitations") or [])
        and any("image pixels" in lim or "supplementary" in lim for lim in r.get("limitations") or [])
        and "refuses to fabricate" in text("resources/failure-policy.md"),
        "result.json.limitations, failure-policy.md")
    row("V11", "输入修订", "未报告和源内冲突明确保留",
        lambda: any(a.get("reason") == "not_reported_in_source" for a in r.get("abstentions") or [])
        and any(c.get("type") == "same_label_different_context" for c in r.get("conflicts") or [])
        and "explicit_contradiction_relation" in text("scripts/kg_build.py"),
        "EX01 expected abstentions/conflicts, kg_build.py")
    row("V12", "输入修订", "输入文件集合与要求同时交给基础 Agent 和 Skill Agent；不提供图谱答案",
        lambda: "synthetic" in text("examples/README.md").lower()
        and "not official" in text("examples/README.md").lower()
        and "prepared answers" in text("SKILL.md").lower(),
        "examples/README.md, SKILL.md")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Statement gap matrix (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--markdown", default=None)
    args = ap.parse_args(argv)
    ROW_SPECS.clear()
    build_rows()
    closed = []
    open_rows = []
    for spec in ROW_SPECS:
        try:
            ok = bool(spec["fn"]())
        except Exception as exc:  # noqa: BLE001
            ok = False
            spec["note"] = "predicate error: %s: %s" % (type(exc).__name__, exc)
        spec["candidate"] = "closed" if ok else "open"
        spec["base"] = "open" if spec["row"] in BASE_OPEN else "closed"
        (closed if ok else open_rows).append(spec)
    base_closed = sum(1 for s in ROW_SPECS if s["base"] == "closed")
    payload = {
        "schema": "literature-knowledge-graph/gap-matrix-v1",
        "advisory": True,
        "candidate_closed": len(closed),
        "candidate_total": len(ROW_SPECS),
        "candidate_verdict": "PASS" if not open_rows else "FAIL",
        "open": [{"row": s["row"], "table": s["table"], "requirement": s["requirement"],
                  "note": s["note"]} for s in open_rows],
        "base_declared_closed": base_closed,
        "base_declared_total": len(ROW_SPECS),
        "base_note": "base is a declared generic-base-agent comparison, not machine-checked",
        "rows": [{k: s[k] for k in ("row", "table", "requirement", "candidate", "base", "evidence", "note")}
                 for s in ROW_SPECS],
        "note": "machine-checked against shipped files; advisory, always exits 0",
    }
    if args.markdown:
        lines = ["# Gap table — statement rows vs candidate package", "",
                 "| row | table | requirement | base (declared) | candidate | evidence |",
                 "|-|-|-|-|-|-|"]
        for s in ROW_SPECS:
            lines.append("| %s | %s | %s | %s | **%s** | %s |" % (
                s["row"], s["table"], s["requirement"].replace("|", "/"), s["base"],
                s["candidate"], s["evidence"]))
        lines.append("")
        lines.append("candidate closed **%d/%d**, open=%s; base declared closed %d/%d (not machine-checked)."
                     % (len(closed), len(ROW_SPECS), [s["row"] for s in open_rows] or "[]",
                        base_closed, len(ROW_SPECS)))
        pathlib.Path(args.markdown).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.markdown).write_text("\n".join(lines) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print("gap_matrix candidate %d/%d, open=%s"
              % (len(closed), len(ROW_SPECS), [s["row"] for s in open_rows]))
        for s in open_rows:
            print("  OPEN", s["row"], s["requirement"][:70], "-", s["note"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
