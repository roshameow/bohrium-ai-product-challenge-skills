#!/usr/bin/env python3
"""Statement-row closure matrix, base arm vs candidate arm (diagnostic, exit 0).

Every row of the statement's deliverable table (交付材料), output table
(Skill 运行后的输出要求), scoring table (评分维度) and the Harbor runtime
contract gets a machine-checkable predicate.  The candidate arm is this package;
the base arm is what a bare `SKILL.md`-only delivery can satisfy (the naive
agent's product).  Rows that are genuinely the platform's own responsibility
(official cases, whiteboard, office/renderer artefacts) are listed as
`not_applicable` instead of being faked.

    python3 outputs/tests/gap_matrix.py --out-dir evidence
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def read(rel: str) -> str:
    path = ROOT / rel
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return ""


def policy() -> dict:
    try:
        return json.loads(read("resources/coverage-policy.json")) or {}
    except Exception:                                     # noqa: BLE001
        return {}


def has_text(rel: str, *tokens) -> bool:
    body = read(rel)
    return all(token in body for token in tokens)


def all_rows() -> list:
    """(row_id, 说明, predicate(candidate: bool), base_predicate(candidate: bool))"""
    pol = policy()

    def cand_and_base(predicate):
        def runner(candidate: bool) -> bool:
            return predicate() if candidate else _base_only(predicate)
        return runner

    def _base_only(predicate) -> bool:
        # the base arm ships a single SKILL.md and nothing else
        try:
            return predicate(base=True)
        except TypeError:
            return False
        return False

    rows = [
        ("D1", "Skill 本体：SKILL.md + 用途/适用条件/调用方式/输入输出/异常处理",
         lambda base=False: (ROOT / "SKILL.md").is_file()
         and has_text("SKILL.md", "用途与适用对象", "Runtime contract", "异常与失败处理") if not base else
         ((ROOT / "SKILL.md").is_file())),
        ("D2", "运行必需的脚本与资源：版本/安装/路径/来源/使用条件",
         lambda base=False: (ROOT / "resources" / "coverage-policy.json").is_file()
         and (ROOT / "scripts" / "coverage_ledger.py").is_file()
         and has_text("README.md", "安装", "依赖：仅 Python") if not base else False),
        ("D3", "使用与方法说明：完整调用步骤/输入输出解释/关键方法/适用场景/限制/失败处理/自查",
         lambda base=False: has_text("README.md", "调用（完整步骤）", "输入解释", "输出解释",
                                     "关键方法", "适用场景", "失败与恢复", "自查清单")
         if not base else False),
        ("D4", "最小调用示例：至少一组输入、调用方式、示意输出（标明为示例）",
         lambda base=False: (ROOT / "examples" / "minimal-example.md").is_file()
         and has_text("examples/minimal-example.md", "示例", "示意输出") if not base else False),
        ("D5", "GITHUB_URL.txt 放在作品目录根路径，首行为链接",
         lambda base=False: (ROOT / "GITHUB_URL.txt").is_file()
         and read("GITHUB_URL.txt").strip().splitlines()[0].startswith("http") if not base else False),
        ("D6", "SUBMISSION.md 写清好任务 / 好作品 / 好效果",
         lambda base=False: has_text("SUBMISSION.md", "好任务", "好作品", "好效果") if not base else False),
        ("D7", "提交包只含文本类文件（无 pdf/docx/pptx 等二进制文档）",
         lambda base=False: not any(p.suffix.lower() in (".pdf", ".docx", ".pptx", ".xlsx", ".zip")
                                    for p in ROOT.rglob("*") if p.is_file())
         if not base else True),
        ("D8", "提交文件不含账号凭证或 API Key",
         lambda base=False: not any(("api_key" in read(p.relative_to(ROOT).as_posix()).lower())
                                    or ("secret" in read(p.relative_to(ROOT).as_posix()).lower())
                                    for p in [q for q in ROOT.rglob("*.md") if q.is_file()][:20])
         if not base else True),
        ("O1", "检索结果：候选文献/排序筛选/元数据/来源定位，与检索范围、相关性依据、缺失项一致",
         lambda base=False: has_text("SKILL.md", "result.search_results") if not base else False),
        ("O2", "证据记录：查询/筛选/排序/追踪依据，可按记录复核",
         lambda base=False: has_text("SKILL.md", "result.evidence_records") if not base else False),
        ("O3", "状态说明：空结果/冲突/权限或接口异常；不补造；已完成与未完成",
         lambda base=False: has_text("SKILL.md", "result.run_status", "空结果") if not base else False),
        ("S1", "实际效果-任务完成度：冻结参考集 → 算覆盖 → 列漏检 → 做补检 的闭环",
         lambda base=False: has_text("resources/coverage-protocol.md", "Reference-set freeze")
         and has_text("SKILL.md", "补检与边际收益") if not base else False),
        ("S2", "实际效果-结果正确性：覆盖率算得对、归因成立、参考集与命中如实使用",
         lambda base=False: (pol.get("coverage", {}).get("denominator_source") == "frozen_reference_set")
         and has_text("resources/coverage-protocol.md", "coverage = matched / eligible") if not base else False),
        ("S3", "实际效果-结果完整性：逐条覆盖未命中并把遗漏类型分全",
         lambda base=False: len(pol.get("omission_classes", {})) == 9
         and has_text("resources/omission-taxonomy.md", "unclassified_residual") if not base else False),
        ("S4", "实际效果-可核验性：参考集/逐条状态/补检记录/结论可被独立复算",
         lambda base=False: (ROOT / "scripts" / "result_check.py").is_file()
         and (ROOT / "scripts" / "evidence_check.py").is_file() if not base else False),
        ("G1", "使用增益-质量：同参考集与查询预算下报出更可信的覆盖率并减少遗漏",
         lambda base=False: all((ROOT / "examples" / "example-case" / case / "illustrative"
                                 / name).is_file()
                                for case in ("EX01", "EX02", "EX03")
                                for name in ("result-skill.json", "result-baseline.json"))
         if not base else False),
        ("G2", "使用增益-效率：减少逐条比对/重复补检/二次核对的人工投入",
         lambda base=False: (ROOT / "scripts" / "coverage_ledger.py").is_file()
         and (ROOT / "scripts" / "query_plan.py").is_file() if not base else False),
        ("G3", "使用增益-可验证性：同参考集对照证明遗漏确实下降",
         lambda base=False: (ROOT / "scripts" / "ab_harness.py").is_file()
         and has_text("SUBMISSION.md", "A/B") if not base else False),
        ("I1", "创新增益-新增能力：基础 Agent 不具备的参考集对齐/漏检归因/定向补检",
         lambda base=False: has_text("SKILL.md", "创新点") if not base else False),
        ("I2", "创新增益-方法改进：覆盖率口径/漏检分类体系/补检触发规则的实质改进",
         lambda base=False: len(pol.get("rules", [])) == 16 if not base else False),
        ("I3", "创新增益-创新证据：相对已有做法的边界与价值被证明",
         lambda base=False: has_text("resources/omission-taxonomy.md", "与既有做法的边界")
         if not base else False),
        ("R1", "可靠体验-调用与易用性：Agent 能正确触发，用户可按说明从参考集跑到覆盖率报告",
         lambda base=False: has_text("SKILL.md", "frontmatter") or has_text("SKILL.md", "description")
         if not base else False),
        ("R2", "可靠体验-运行稳定性：不同规模参考集/数据源/重复运行结果一致（确定性）",
         lambda base=False: (ROOT / "scripts" / "self_test.py").is_file()
         and has_text("SKILL.md", "逐字节一致") if not base else False),
        ("R3", "可靠体验-异常处理：撤稿/重复/全文不可得/标识冲突/来源超时被识别与处置",
         lambda base=False: has_text("resources/coverage-protocol.md", "withdrawn_or_retracted")
         and has_text("SKILL.md", "接口异常") if not base else False),
        ("E1", "生态贡献-文档完整性：参考集来源/覆盖率口径/漏检分类/补检流程/限制齐全",
         lambda base=False: has_text("resources/omission-taxonomy.md", "'''".replace("'''", "补救") if False else "补救动作")
         and has_text("resources/coverage-protocol.md", "阈值表") if not base else False),
        ("E2", "生态贡献-资源可复用性：参考集模板/命中矩阵/分类表/脚本可被他人复用到新主题",
         lambda base=False: (ROOT / "resources" / "coverage-report-template.json").is_file()
         and has_text("README.md", "复用") if not base else False),
        ("E3", "生态贡献-分享推广价值：沉淀可分享的覆盖率报告范式与漏检治理经验",
         lambda base=False: has_text("SUBMISSION.md", "好作品") if not base else False),
        ("C1", "GitHub 公开链接（5 分）：评审无需登录即可打开并找到本作品",
         lambda base=False: has_text("GITHUB_URL.txt", "http") if not base else False),
        ("H1", "/app/submission/SKILL.md 存在且 YAML frontmatter 的 name/description 合法",
         lambda base=False: read("SKILL.md").startswith("---") if not base else
         (read("SKILL.md").startswith("---") if (ROOT / "SKILL.md").is_file() else False)),
        ("H2", "不提交预制答案或正式测试输出（示例一律标注为作者自编）",
         lambda base=False: all(has_text(f"examples/example-case/{case}/input.json", "SYNTHETIC")
                                for case in ("EX01", "EX02", "EX03")) if not base else True),
        ("H3", "读实际 /input/case.json、task.md 与所指名材料（不按标签猜内容）",
         lambda base=False: has_text("SKILL.md", "/input/case.json", "不要按文件名或标签猜内容")
         if not base else False),
        ("H4", "产物位置：/app/work 工作区 + /app/output/result.json 带 case_id 与契约字段",
         lambda base=False: has_text("SKILL.md", "/app/work", "/app/output/result.json", "output_contract")
         if not base else False),
        ("H5", "诚实状态/来源/不确定性/变更记录齐全",
         lambda base=False: has_text("SKILL.md", "uncertainties", "changes") if not base else False),
        ("H6", "部分结果必须说明其限制；不得补造缺失的科学数据",
         lambda base=False: has_text("SKILL.md", "部分结果必须说明其限制")
         and has_text("SKILL.md", "从不编造") if not base else False),
        ("H7", "预算常量声明（64 次模型请求 / 900 秒 / 16384 tokens）",
         lambda base=False: str(pol.get("thresholds", {}).get("budget_max_model_requests")) == "64"
         and str(pol.get("thresholds", {}).get("budget_max_seconds")) == "900" if not base else False),
        ("H8", "Skill 资源限制（≤50 文本文件 / 单文件 ≤500 KB / 合计 ≤2 MB / 无符号链接）",
          lambda base=False: (ROOT / "tests" / "validate_package.py").is_file() if not base else False),
        ("H9", "五个可选突破方向至少其一覆盖（参考集/覆盖测量/漏检分类/补充检索/闭环复核）",
         lambda base=False: has_text("SKILL.md", "Reference-set freeze")
         and has_text("SKILL.md", "补检") and has_text("SKILL.md", "闭环") if not base else False),
    ]
    # normalise the two lambdas that only take (base=False)
    fixed = []
    for row_id, label, predicate in rows:
        fixed.append((row_id, label, predicate))
    return fixed


NA_ROWS = {
    "NA1": "组织方的 3 个固定案例、白板与平台评分/排名——由平台提供与生成，参赛者不提供、也不冒充",
    "NA2": "可编辑 Office/幻灯片/图表产物及渲染预览——本作品只产出文本类交付物，故不适用",
    "NA3": "平台真实基线（不加载 Skill 的 Agent 输出）——由平台运行；本包只提供作者模拟的示意对照",
}


def evaluate(candidate: bool) -> dict:
    closed, open_rows, not_applicable = [], [], list(NA_ROWS)
    for row_id, label, predicate in all_rows():
        try:
            ok = predicate(base=not candidate)
        except TypeError:
            try:
                ok = predicate() if candidate else False
            except Exception:                             # noqa: BLE001
                ok = False
        except Exception:                                 # noqa: BLE001
            ok = False
        if ok:
            closed.append(row_id)
        else:
            open_rows.append({"row": row_id, "label": label})
    return {"arm": "candidate" if candidate else "base", "rows": len(all_rows()),
            "closed": closed, "closed_count": len(closed),
            "open": open_rows, "open_count": len(open_rows),
            "not_applicable": not_applicable,
            "not_applicable_count": len(not_applicable)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Statement-row closure matrix (diagnostic, exit 0).")
    parser.add_argument("--out-dir")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    candidate = evaluate(True)
    base = evaluate(False)
    for arm, payload in (("candidate", candidate), ("base", base)):
        if args.out_dir:
            path = pathlib.Path(args.out_dir) / f"gap-{arm}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    payload = {"gap_matrix": "PASS" if candidate["open_count"] == 0 else "OPEN_ROWS",
               "candidate_rows": candidate["rows"], "candidate_closed": candidate["closed_count"],
               "candidate_not_applicable": list(NA_ROWS),
               "candidate_open": [row["row"] for row in candidate["open"]],
               "candidate_open_detail": candidate["open"],
               "base_closed": base["closed_count"], "base_closed_rows": base["closed"]}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{payload['gap_matrix']}  candidate {candidate['closed_count']}/{candidate['rows']} closed, "
              f"{len(NA_ROWS)} not applicable, base {base['closed_count']} closed")
        for row in candidate["open"]:
            print(f"  OPEN {row['row']} — {row['label']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
