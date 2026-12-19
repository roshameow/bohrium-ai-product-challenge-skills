#!/usr/bin/env python3
"""Deterministic behaviour suite for the argument/logic review ledger.

Run it after any edit:

  python3 scripts/self_test.py
  python3 scripts/self_test.py --json --report /app/work/self-test.json

It asserts, on synthetic fixtures with known answers, that

  * every published deterministic check (L01-L14) fires on its planted defect and
    stays quiet on its clean counterpart;
  * the voice guard (A11) and the contrast guard (A12) actually protect the two
    classic misjudgements (cited view / explicit comparison);
  * the published one-step severity escalation (E1) only fires in the conclusion
    layer and records `escalated_from`;
  * the ledger produces a stable, contract-shaped result for three very different
    material shapes (full empirical text / abstract only / theoretical paper);
  * the same input twice is byte-identical;
  * the read-back (`result_check.py`) is clean, and the three required output rows
    exist with the four result statuses;
  * no refusal switch exists anywhere in the runtime scripts.

The suite is DETERMINISTIC and ADVISORY: it prints PASS/FAIL lines and always
exits 0 — a FAIL is a diagnostic, not a refusal of any case input.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import argument_audit as aa             # noqa: E402
import argument_ledger as al            # noqa: E402
import chain_extract as cx              # noqa: E402
import evidence_check as ec             # noqa: E402
import severity_grade as sg             # noqa: E402

POLICY = json.loads((ROOT / "resources" / "argument-review-policy.json").read_text(encoding="utf-8"))
EXAMPLES = ROOT / "examples" / "example-case"


class Suite:
    def __init__(self) -> None:
        self.passed = 0
        self.failed: list[str] = []
        self.checks: list[str] = []

    def check(self, name: str, condition: bool, detail: str = "") -> None:
        self.checks.append(name)
        if condition:
            self.passed += 1
        else:
            self.failed.append(f"{name}: {detail}" if detail else name)

    def summary(self) -> dict:
        return {"passed": self.passed, "failed": len(self.failed), "total": len(self.checks),
                "failures": self.failed}


def _rows(text: str, check_id: str) -> list[dict]:
    return [r for r in aa.audit_text(text, "T", aa.split_sections(text), POLICY)
            if r["check_id"] == check_id]


def _status(text: str, check_id: str) -> list[str]:
    return [r["status"] for r in _rows(text, check_id)]


def run_ledger(case: str, out: pathlib.Path, spec: str = "") -> dict:
    cmd = [sys.executable, "-B", str(SCRIPTS / "argument_ledger.py"), "--case", str(case),
           "--out", str(out)]
    if spec:
        cmd += ["--spec", spec]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return {"rc": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}


def write_case(tmp: pathlib.Path, name: str, case: dict, materials: dict[str, str]) -> pathlib.Path:
    d = tmp / name
    (d / "materials").mkdir(parents=True, exist_ok=True)
    for rel, body in materials.items():
        path = d / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    path = d / "input.json"
    path.write_text(json.dumps(case, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


FULL_TEXT = ("# 摘要\n我们证明所有成年人均应改变习惯。\n\n## 引言\n本研究的（1）目标甲；（2）目标乙；"
             "（3）目标丙。\n\n## 方法\n单中心横断面调查，纳入 118 例。\n\n## 结果\n"
             "A 组 52 例，B 组 64 例。比例为 31/52（48.1%）。差异有统计学意义（P=0.03）。"
             "见表 1 与表 3。\n\n## 讨论\n前人研究报告了导致关系的结论。\n\n## 结论\n"
             "本研究证明该关联具有普遍适用价值。\n\n## 参考文献\n[1] A B. Title. J. 2020.\n")


def suite(tmp: pathlib.Path) -> Suite:
    s = Suite()

    # ---------------------------------------------------------------- L01
    s.check("L01_detects_wrong_percent",
            "conflict" in _status("血糖异常比例 31/52（48.1%）。", "L01"))
    s.check("L01_accepts_right_percent",
            _status("血糖异常比例 31/52（59.6%）。", "L01") == ["consistent"])
    s.check("L01_ignores_neighbouring_percent",
            _status("比例为 48.1%；另一组为 20/64。", "L01") == [])
    s.check("L01_abstains_without_literals",
            _status("两组比例不同。", "L01") == [])

    # ---------------------------------------------------------------- L02
    s.check("L02_detects_sign_conflict",
            "conflict" in _status("睡眠不足使血糖升高的回归系数 β=-0.41。", "L02"))
    s.check("L02_accepts_matching_sign",
            _status("睡眠不足使血糖升高的回归系数 β=0.41。", "L02") == ["consistent"])
    s.check("L02_abstains_without_estimate",
            "note" in _status("睡眠不足使血糖升高。", "L02"))

    # ---------------------------------------------------------------- L03
    s.check("L03_detects_cross_section_gap",
            "conflict" in _status("# 摘要\n共纳入 120 例。\n\n## 方法\n共纳入 118 例。\n", "L03"))
    s.check("L03_accepts_equal_totals",
            _status("# 摘要\n共纳入 118 例。\n\n## 方法\n共纳入 118 例。\n", "L03") == ["consistent"])
    s.check("L03_abstains_on_single_report",
            "note" in _status("# 方法\n共纳入 118 例。\n", "L03"))

    # ---------------------------------------------------------------- L04
    s.check("L04_detects_scope_overreach",
            "conflict" in _status("结论：所有患者均有改善。\n本研究为单中心方便抽样的小样本调查。\n",
                                  "L04"))
    s.check("L04_abstains_without_universal",
            "note" in _status("部分患者有改善。\n", "L04"))

    # ---------------------------------------------------------------- L05
    s.check("L05_detects_causal_from_observational",
            "conflict" in _status("本研究为横断面调查。睡眠不足导致血糖升高。", "L05"))
    s.check("L05_accepts_randomized",
            _status("本研究为随机分组对照试验。睡眠不足导致血糖升高。", "L05") == ["consistent"])
    s.check("L05_respects_future_recommendation",
            "conflict" in _status("本研究为横断面调查。睡眠不足导致血糖升高。仍需随机对照试验确认。",
                                  "L05"))

    # ---------------------------------------------------------------- L06
    s.check("L06_detects_unresolved_citation",
            "conflict" in _status("前人研究认为该效应存在[3]。\n\n## 参考文献\n[1] A. B. 2020.\n",
                                  "L06"))
    s.check("L06_accepts_resolved_citation",
            "consistent" in _status("前人研究认为该效应存在[1]。\n\n## 参考文献\n[1] A. B. 2020.\n",
                                    "L06"))
    s.check("L06_abstains_without_reference_list",
            "note" in _status("前人研究认为该效应存在[3]。\n", "L06"))

    # ---------------------------------------------------------------- L07
    s.check("L07_detects_significance_mismatch",
            "conflict" in _status("两组差异有统计学意义（P=0.32）。", "L07"))
    s.check("L07_accepts_matching_significance",
            _status("两组差异有统计学意义（P=0.03）。", "L07") == ["consistent"])
    s.check("L07_abstains_near_alpha",
            "note" in _status("两组差异有统计学意义（P=0.05）。", "L07"))

    # ---------------------------------------------------------------- L08
    s.check("L08_detects_undelivered_promises",
            "conflict" in _status("本研究的目标是：（1）甲；（2）乙；（3）丙。\n\n## 结果\n见表 1。\n",
                                  "L08"))
    s.check("L08_abstains_without_enumeration",
            "note" in _status("本研究的目标是回答一个问题。\n", "L08"))

    # ---------------------------------------------------------------- L09
    s.check("L09_detects_two_senses",
            "conflict" in _status("# 方法\n采用 P<0.05 判定统计学显著。\n\n## 讨论\n该差异具有显著的临床意义。\n",
                                  "L09"))
    s.check("L09_respects_explicit_distinction",
            "note" in _status("# 方法\n采用 P<0.05 判定统计学显著。\n\n## 讨论\n统计学显著不等同于显著的临床意义。\n",
                              "L09"))

    # ---------------------------------------------------------------- L10
    s.check("L10_accepts_correct_conversion",
            _status("血糖 5.6 mmol/L（100 mg/dL）。", "L10") == ["consistent"])
    s.check("L10_detects_wrong_conversion",
            "conflict" in _status("血糖 5.6 mmol/L（50 mg/dL）。", "L10"))

    # ---------------------------------------------------------------- L11
    s.check("L11_detects_percent_sum_gap",
            "conflict" in _status("三类分别占 30%、30%、30%。", "L11"))
    s.check("L11_accepts_full_sum",
            _status("三类分别占 33.3%、33.3%、33.4%。", "L11") == ["consistent"])

    # ---------------------------------------------------------------- L12
    s.check("L12_detects_n_flow_gap",
            "conflict" in _status("A 组 52 例，B 组 64 例，共纳入 120 例。", "L12"))
    s.check("L12_accepts_closed_flow",
            _status("A 组 52 例，B 组 64 例，共纳入 116 例。", "L12") == ["consistent"])

    # ---------------------------------------------------------------- L13
    s.check("L13_detects_missing_table",
            "conflict" in _status("见表 3 的敏感性分析。\n\n**表 1** 基线特征\n", "L13"))
    s.check("L13_accepts_present_table",
            _status("见表 1 的基线。\n\n**表 1** 基线特征\n", "L13") == ["consistent"])
    s.check("L13_abstains_without_caption",
            "note" in _status("见表 3 的敏感性分析。\n", "L13"))

    # ---------------------------------------------------------------- L14
    novel = ("# 结果\n空腹血糖在两组间存在差异。\n\n# 结论\n此外，本研究发现新的机制路径，"
             "改善睡眠结构并降低炎症水平，进而重塑代谢网络与免疫应答。")
    s.check("L14_detects_novel_conclusion_claims", "conflict" in _status(novel, "L14"))
    shared = ("# 结果\n空腹血糖在两组间存在差异，异常血糖比例为 40.5%。\n\n"
              "# 结论\n空腹血糖在两组间存在差异，异常血糖比例为 40.5%。")
    s.check("L14_accepts_repeated_conclusion", _status(shared, "L14") == ["consistent"])

    # --------------------------------------------------------- voice & contrast guards
    cited = {"text": "前人研究报告睡眠不足导致血糖升高。", "voice": ""}
    s.check("A11_cited_view_is_not_author_defect",
            cx.classify_voice(cited["text"], POLICY["voice_guard"]) == "cited_view")
    s.check("A11_assumed_scenario_is_flagged_as_such",
            cx.classify_voice("假设情形：若只观察 52 例，则稳定性有限。",
                              POLICY["voice_guard"]) == "assumed_scenario")
    s.check("A11_author_claim_default",
            cx.classify_voice("本文认为该关联成立。", POLICY["voice_guard"]) == "author_claim")

    case_voice = write_case(tmp, "voice",
                            {"case_id": "voice", "materials": ["materials/m.md"],
                             "output_contract": {"required": ["case_id", "status", "result"]}},
                            {"materials/m.md": "# 讨论\n前人研究报告睡眠不足导致血糖升高。本研究为横断面调查。\n"})
    out = tmp / "voice-review.json"
    run_ledger(case_voice, out)
    rows = {r["item_id"]: r for r in json.loads(out.read_text(encoding="utf-8"))["rows"]}
    s.check("A11_guard_caps_probe_finding_at_advisory",
            rows["Z3.3"]["judgement"] == "advisory" and bool(rows["Z3.3"].get("misjudgement_guard")),
            json.dumps(rows["Z3.3"], ensure_ascii=False)[:200])

    case_contrast = write_case(tmp, "contrast",
                               {"case_id": "contrast", "materials": ["materials/m.md"],
                                "output_contract": {"required": ["case_id", "status", "result"]}},
                               {"materials/m.md": "# 结果\n与对照组相比，A 组升高但 B 组下降，"
                                                  "这是有意设置的对照。\n"})
    out2 = tmp / "contrast-review.json"
    run_ledger(case_contrast, out2)
    rows2 = {r["item_id"]: r for r in json.loads(out2.read_text(encoding="utf-8"))["rows"]}
    s.check("A12_contrast_guard_keeps_row_advisory",
            rows2["Z2.3"]["judgement"] in {"advisory", "pending_recheck"},
            json.dumps(rows2["Z2.3"], ensure_ascii=False)[:200])

    # --------------------------------------------------------------- escalation
    esc_sev, prev = al.escalate("S2", "error", {"heading": "结论", "locator": "§结论", "tier": 2},
                                POLICY)
    s.check("E1_escalates_conclusion_layer_error", (esc_sev, prev) == ("S1", "S2"))
    esc2, prev2 = al.escalate("S2", "error", {"heading": "结果", "locator": "§结果", "tier": 2}, POLICY)
    s.check("E1_does_not_escalate_body_error", (esc2, prev2) == ("S2", ""))
    esc3, prev3 = al.escalate("S1", "error", {"heading": "摘要", "locator": "§摘要", "tier": 3},
                              POLICY)
    s.check("E1_never_goes_above_S1", (esc3, prev3) == ("S1", ""))

    # ------------------------------------------------------------- chain layer
    part = cx.extract("# 结果\n结果显示 A 组升高。\n\n# 讨论\n假设情形：若 A 成立，则 B 成立。"
                      "因为 X 因此 Y 就是 X 成立。\n", POLICY)
    s.check("chain_detects_nodes", part["node_counts"].get("claim", 0) >= 1)
    s.check("chain_keeps_voices", sum(part["voices"].values()) == part["sentences"])
    s.check("chain_finds_missing_links",
            any(c["missing_links"] for c in part["chains"]) or part["chain_count"] == 0)

    # ------------------------------------------------------------ evidence check
    idx = ec.build_index("# 摘要\n摘要句一。\n\n## 方法\n方法句二，包含足够长度的片段用于校验。\n", "S1", "m")
    s.check("evidence_verified_in_scope",
            ec.check_quote("方法句二，包含足够长度的片段用于校验", idx, "§方法", 12)["status"]
            == "verified")
    s.check("evidence_misplaced_out_of_scope",
            ec.check_quote("方法句二，包含足够长度的片段用于校验", idx, "§摘要", 12)["status"]
            == "misplaced")
    s.check("evidence_not_found",
            ec.check_quote("这句话在材料里完全不存在，长度也足够。", idx, "§方法", 12)["status"]
            == "not_found")
    s.check("evidence_unverifiable_when_short",
            ec.check_quote("太短", idx, "§方法", 12)["status"] == "unverifiable")
    s.check("evidence_spans_chunk_boundary",
            ec.check_quote("摘要句一。\n\n## 方法\n方法句二，包含足够长度的片段用于校验", idx, "m", 12)
            ["status"] == "verified")

    # ------------------------------------------------------------ example cases
    for case_id in ("EX01", "EX02", "EX03"):
        case_path = EXAMPLES / case_id / "input.json"
        out = tmp / f"{case_id}.json"
        res = run_ledger(case_path, out)
        s.check(f"{case_id}_ledger_exit0", res["rc"] == 0, res["stderr"][-200:])
        ledger = json.loads(out.read_text(encoding="utf-8"))
        rows = ledger["rows"]
        s.check(f"{case_id}_rows_present", len(rows) >= 28)
        s.check(f"{case_id}_all_five_dimensions",
                {r["dimension"] for r in rows} >= {"Z1", "Z2", "Z3", "Z4", "Z5"})
        s.check(f"{case_id}_all_six_surfaces",
                {r["audit_surface"] for r in rows} >= {"fact", "citation", "method",
                                                       "statistics", "argument", "norm"})
        ids = [r["item_id"] for r in rows]
        s.check(f"{case_id}_unique_item_ids", len(ids) == len(set(ids)))
        s.check(f"{case_id}_severity_derivable",
                all(r["severity"] == sg.severity_for(r["finding_type"], r["criticality"], POLICY)
                    or r.get("escalated_from") for r in rows))
        s.check(f"{case_id}_three_output_rows",
                all(k in ledger["result"] for k in ("review_report", "evidence_and_boundaries",
                                                    "run_status")))
        if case_id == "EX01":
            s.check("EX01_reports_S1", ledger["result"]["manuscript_verdict"]["severity_counts"]["S1"] >= 3)
            s.check("EX01_verdict_unsound",
                    ledger["result"]["manuscript_verdict"]["verdict"] == "unsound")
            s.check("EX01_coverage_complete", ledger["result"]["review_completeness"]["coverage"] >= 0.9)
            s.check("EX01_claim_list_nonempty",
                    len(ledger["result"]["review_report"]["claims"]) >= 1)
        if case_id == "EX02":
            s.check("EX02_partial_and_abstains", ledger["status"] == "partial"
                    and ledger["result"]["run_status"]["not_checked"] >= 10)
            s.check("EX02_no_invented_findings",
                    ledger["result"]["manuscript_verdict"]["severity_counts"]["S1"] == 0)
        if case_id == "EX03":
            na = set(ledger["result"]["evidence_and_boundaries"]["not_applicable"])
            s.check("EX03_genre_conditional_applicability",
                    {"Z2.3", "Z3.7", "Z4.3"} <= na, sorted(na))
            s.check("EX03_genre_profile", ledger["genre"]["profile_id"] == "theoretical_conceptual")

    # --------------------------------------------------------------- determinism
    a = tmp / "det-a.json"
    b = tmp / "det-b.json"
    case = EXAMPLES / "EX01" / "input.json"
    run_ledger(case, a)
    run_ledger(case, b)
    s.check("determinism_byte_identical",
            a.read_bytes() == b.read_bytes())

    # ------------------------------------------------------------------ readback
    for case_id in ("EX01", "EX02", "EX03"):
        res = subprocess.run([sys.executable, "-B", str(SCRIPTS / "result_check.py"),
                              "--result", str(EXAMPLES / case_id / "illustrative" / "result-skill.json"),
                              "--ledger", str(EXAMPLES / case_id / "expected" / "review.json"),
                              "--case", str(EXAMPLES / case_id / "input.json"), "--json"],
                             capture_output=True, text=True)
        try:
            payload = json.loads(res.stdout)
        except Exception:                             # noqa: BLE001
            payload = {"verdict": "unreadable", "problems": ["readback unreadable"]}
        s.check(f"{case_id}_readback_clean", payload.get("verdict") == "clean"
                and res.returncode == 0, json.dumps(payload.get("problems"))[:200])

    # ------------------------------------------------------------ contract mapping
    contract_case = write_case(tmp, "contract",
                               {"case_id": "contract", "materials": ["materials/m.md"],
                                "output_contract": {"required": ["case_id", "status", "result",
                                                                 "evidence", "uncertainties",
                                                                 "changes", "totally_unknown_field"]}},
                               {"materials/m.md": "# 摘要\n本研究认为 A 与 B 相关。\n"})
    res = subprocess.run([sys.executable, "-B", str(SCRIPTS / "argument_ledger.py"),
                          "--case", str(contract_case), "--out", str(tmp / "c.json"),
                          "--result", str(tmp / "c-result.json")],
                         capture_output=True, text=True)
    payload = json.loads((tmp / "c-result.json").read_text(encoding="utf-8"))
    s.check("contract_required_fields_present",
            all(f in payload for f in ("case_id", "status", "result", "evidence",
                                       "uncertainties", "changes")))
    s.check("contract_unknown_field_disclosed",
            "totally_unknown_field_note" in payload
            or "totally_unknown_field" in payload.get("contract_conformance", {}).get("missing", []))
    s.check("contract_partial_status", payload.get("status") in {"partial", "success"})
    s.check("contract_exit0", res.returncode == 0)

    # ---------------------------------------------------- spec layer (agent claims)
    spec = tmp / "spec.json"
    spec.write_text(json.dumps({"findings": [
        {"item_id": "Z3.1", "finding_type": "error", "locator": "§摘要",
         "quote": "本研究认为 A 与 B 相关",
         "justification": "测试用：Agent 从材料读出的推理跳跃。",
         "revision_suggestion": "补一条保证（warrant）。"},
        {"item_id": "Z9.9", "finding_type": "error", "locator": "§摘要",
         "quote": "本研究认为 A 与 B 相关"}]}, ensure_ascii=False), encoding="utf-8")
    res = subprocess.run([sys.executable, "-B", str(SCRIPTS / "argument_ledger.py"),
                          "--case", str(contract_case), "--spec", str(spec),
                          "--out", str(tmp / "s.json")], capture_output=True, text=True)
    ledger_s = json.loads((tmp / "s.json").read_text(encoding="utf-8"))
    s.check("spec_unknown_item_skipped",
            any("未知检查点" in n for n in ledger_s["notes"]))
    s.check("spec_finding_merged_without_free_severity",
            all(r["severity"] == sg.severity_for(r["finding_type"], r["criticality"], POLICY)
                or r.get("escalated_from") for r in ledger_s["rows"]))
    s.check("spec_exit0", res.returncode == 0)

    # ------------------------------------------------------------------ policy
    core_ids = [i["item_id"] for i in POLICY["core_items"]]
    s.check("policy_single_source", POLICY.get("single_source_of_constants") is True)
    s.check("policy_core_27", len(core_ids) == 27)
    s.check("policy_critical_published",
            len([i for i in POLICY["core_items"] if i["criticality"] == "critical"]) == 15)
    s.check("policy_every_item_has_probe",
            all(i["positive_probes"] or i["defect_probes"] for i in POLICY["core_items"]))
    s.check("policy_every_item_has_revision",
            all(i.get("revision_hint") for i in POLICY["core_items"]))
    s.check("policy_severity_matrix_complete",
            all(ft in POLICY["severity_matrix"] for ft in
                ("error", "insufficient_evidence", "norm_violation", "advisory",
                 "pending_recheck", "checked_pass", "not_checked", "not_applicable")))
    s.check("policy_14_deterministic_checks", len(POLICY["argument_audit"]["checks"]) == 14)
    s.check("policy_10_genre_profiles", len(POLICY["genre_profiles"]) == 10)
    s.check("policy_10_fallacies", len(POLICY["fallacy_types"]) == 10)
    s.check("policy_18_rules", len(POLICY["rules"]) == 18)
    s.check("policy_deterministic_limits_published",
            all(c.get("limit_key") and c.get("limit") is not None
                for c in POLICY["argument_audit"]["checks"]))

    # ------------------------------------------------------------------ hygiene
    files = [p for p in sorted(ROOT.rglob("*")) if p.is_file()]
    bad_suffix = [p.name for p in files if p.suffix.lower() in {".jsonl", ".ndjson", ".sha256"}]
    s.check("hygiene_no_forbidden_types", not bad_suffix, str(bad_suffix[:5]))
    s.check("hygiene_no_symlinks", not [p for p in ROOT.rglob("*") if p.is_symlink()])
    s.check("hygiene_no_pycache",
            not [p for p in ROOT.rglob("*") if "__pycache__" in p.parts or p.suffix == ".pyc"])
    limit = POLICY["thresholds"]
    s.check("hygiene_file_count", len(files) <= limit["max_files"], f"{len(files)} files")
    total = sum(p.stat().st_size for p in files)
    s.check("hygiene_total_bytes", total <= limit["max_total_bytes"], f"{total} bytes")
    biggest = max((p.stat().st_size for p in files), default=0)
    s.check("hygiene_max_file_bytes", biggest <= limit["max_file_bytes"], f"{biggest} bytes")

    # ------------------------------------------------------- advisory behaviour
    for name in ("argument_ledger.py", "argument_audit.py", "chain_extract.py",
                 "evidence_check.py", "severity_grade.py", "result_check.py",
                 "review_workbench.py", "precheck.py"):
        text = (SCRIPTS / name).read_text(encoding="utf-8")
        s.check(f"advisory_no_refusal_switch_{name}",
                ("--str" + "ict") not in text and ("fail" + "-closed") not in text
                and ("sys." + "exit(1)") not in text)
    missing = subprocess.run([sys.executable, "-B", str(SCRIPTS / "argument_ledger.py"),
                              "--case", str(tmp / "does-not-exist.json"),
                              "--out", str(tmp / "missing.json")],
                             capture_output=True, text=True)
    s.check("advisory_missing_case_exits_0", missing.returncode == 0)
    missing2 = subprocess.run([sys.executable, "-B", str(SCRIPTS / "argument_audit.py"),
                               "--text", str(tmp / "does-not-exist.md")],
                              capture_output=True, text=True)
    s.check("advisory_missing_text_exits_0", missing2.returncode == 0)
    return s


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Argument-review behaviour suite (deterministic).")
    ap.add_argument("--report", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="alrl-selftest-") as td:
        tmp = pathlib.Path(td)
        try:
            s = suite(tmp)
        except Exception as exc:                      # noqa: BLE001
            print(f"self_test: FAIL harness error {type(exc).__name__}: {exc}")
            return 0
    payload = s.summary()
    payload["verdict"] = "PASS" if not s.failed else "FAIL"
    payload["note_zh"] = ("PASS/FAIL 是行为诊断，不是拒答：任何输入都不因本套件而失败；"
                          "套件恒 exit 0，可重复运行且结果一致。")
    if args.report:
        out = pathlib.Path(args.report)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"self_test: {payload['verdict']}  {s.passed}/{payload['total']} checks passed")
        for failure in s.failed:
            print(f"  - {failure}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
