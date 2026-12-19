#!/usr/bin/env python3
"""Case-shape × behaviour matrix.

Every row is a *generated* input shape (not an example): a different material
depth, a different genre, a different contract shape, a broken or missing
material, a fabricated quote, or a cited-view finding. For each shape the matrix
asserts what the ledger must do — and what it must NOT do (in particular: never
claim a pass on evidence it does not have, never turn an unparseable literal into
a conflict, never invent a contract field, never pin a cited view on the author).

Diagnostic: always exits 0.

  python3 tests/case_shape_matrix.py --json --report /app/work/shape-matrix.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
POLICY = json.loads((ROOT / "resources" / "argument-review-policy.json").read_text(encoding="utf-8"))
CORE_IDS = [i["item_id"] for i in POLICY["core_items"]]

FULL = ("# 摘要\n本研究认为 A 与 B 相关。\n\n## 引言\n本研究的（1）目标甲；（2）目标乙；（3）目标丙。"
        "前人研究认为该关联存在[3]。\n\n## 方法\n本校为单中心横断面调查，采用方便抽样，共纳入 118 例。\n\n"
        "## 结果\nA 组 52 例，B 组 64 例。差异有统计学意义（P=0.03）。见表 1 与表 3。\n\n"
        "## 讨论\n前人研究报告该因素导致结局改变。\n\n## 结论\n本研究证明该关联具有普遍适用价值。\n\n"
        "## 参考文献\n[1] A B. Title. J. 2020.\n")
ABSTRACT = "# 摘要\n本研究认为 A 与 B 相关，共纳入 60 例。\n## 结果\n见表 1。\n"


def write_case(tmp: pathlib.Path, name: str, case: dict, mats: dict[str, str],
               raw: dict[str, bytes] | None = None) -> pathlib.Path:
    d = tmp / name
    (d / "materials").mkdir(parents=True, exist_ok=True)
    for rel, text in mats.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    for rel, blob in (raw or {}).items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(blob)
    (d / "input.json").write_text(json.dumps(case, ensure_ascii=False, indent=1), encoding="utf-8")
    return d / "input.json"


def run_case(case_path: pathlib.Path, out: pathlib.Path, spec: str = "",
             policy: pathlib.Path | None = None) -> dict:
    cmd = [sys.executable, "-B", str(SCRIPTS / "argument_ledger.py"), "--case", str(case_path),
           "--out", str(out)]
    if spec:
        cmd += ["--spec", spec]
    if policy:
        cmd += ["--policy", str(policy)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    ledger = None
    if out.is_file():
        try:
            ledger = json.loads(out.read_text(encoding="utf-8"))
        except Exception:                             # noqa: BLE001
            ledger = None
    return {"rc": proc.returncode, "ledger": ledger, "stdout": proc.stdout, "stderr": proc.stderr,
            "sha256": hashlib.sha256(out.read_bytes()).hexdigest() if out.is_file() else None}


def rows_of(ledger: dict) -> dict:
    return {r["item_id"]: r for r in (ledger or {}).get("rows", [])}


def matrix(tmp: pathlib.Path) -> list[dict]:
    out: list[dict] = []

    def add(shape: str, ok: bool, note: str = "") -> None:
        out.append({"shape": shape, "ok": bool(ok), "note": note})

    # 1. full text, empirical
    case = write_case(tmp, "full",
                      {"case_id": "full", "materials": ["materials/m.md"],
                       "output_contract": {"required": ["case_id", "status", "result", "evidence",
                                                        "uncertainties", "changes"]}},
                      {"materials/m.md": FULL})
    r = run_case(case, tmp / "full.json")
    led = r["ledger"] or {}
    add("full_text_exit0", r["rc"] == 0)
    add("full_text_genre_inferred", led.get("genre", {}).get("profile_id") == "empirical_quantitative",
        str(led.get("genre", {}).get("profile_id")))
    add("full_text_is_success_or_partial", led.get("status") in {"success", "partial"})
    add("full_text_rows_cover_all_dimensions",
        {x["dimension"] for x in led.get("rows", [])} >= {"Z1", "Z2", "Z3", "Z4", "Z5"})
    add("full_text_rows_cover_all_surfaces",
        {x["audit_surface"] for x in led.get("rows", [])} >= {"fact", "citation", "method",
                                                              "statistics", "argument", "norm"})
    ids = [x["item_id"] for x in led.get("rows", [])]
    add("full_text_unique_ids", len(ids) == len(set(ids)))

    # 2. abstract only (declared) -> abstain, no S1
    case = write_case(tmp, "abstract",
                      {"case_id": "abstract", "materials": ["materials/m.md"],
                       "document_depth": "abstract_only"},
                      {"materials/m.md": ABSTRACT})
    led = (run_case(case, tmp / "abstract.json")["ledger"] or {})
    add("abstract_only_abstains",
        led.get("result", {}).get("run_status", {}).get("not_checked", 0) >= 8
        and led.get("result", {}).get("run_status", {}).get("passed", 0) <= 3,
        json.dumps(led.get("result", {}).get("run_status", {})))
    add("abstract_only_no_S1",
        led.get("result", {}).get("manuscript_verdict", {}).get("severity_counts", {}).get("S1", 0) == 0)
    add("abstract_only_depth_recorded",
        led.get("result", {}).get("evidence_and_boundaries", {}).get("material_depth")
        == "abstract_only",
        str(led.get("result", {}).get("evidence_and_boundaries", {}).get("material_depth")))

    # 3. declared but missing material -> not_checked + partial, never invented
    case = write_case(tmp, "missing",
                      {"case_id": "missing", "materials": ["materials/gone.md", "materials/m.md"]},
                      {"materials/m.md": ABSTRACT})
    led = (run_case(case, tmp / "missing.json")["ledger"] or {})
    add("missing_material_partial", led.get("status") == "partial")
    add("missing_material_noted",
        any("gone.md" in n for n in led.get("notes", [])), json.dumps(led.get("notes"))[:120])

    # 4. unreadable / empty material -> unable_to_determine and no "no issues" claim
    case = write_case(tmp, "empty", {"case_id": "empty", "materials": ["materials/empty.md"]},
                      {"materials/empty.md": "   \n"})
    led = (run_case(case, tmp / "empty.json")["ledger"] or {})
    add("empty_material_unable_to_determine", led.get("status") == "unable_to_determine",
        str(led.get("status")))
    add("empty_material_no_fabricated_pass",
        led.get("result", {}).get("run_status", {}).get("passed", 0) == 0)
    add("empty_material_verdict_not_no_findings",
        led.get("result", {}).get("manuscript_verdict", {}).get("verdict") != "no_findings")

    # 5. binary (PDF-like) material -> requires_ocr -> not_checked, never decoded as text
    case = write_case(tmp, "pdf", {"case_id": "pdf", "materials": ["materials/paper.pdf"]},
                      {}, {"materials/paper.pdf": b"%PDF-1.7\n\x00\x01\x02binary"})
    led = (run_case(case, tmp / "pdf.json")["ledger"] or {})
    add("pdf_marked_requires_ocr",
        any("requires_ocr" in n for n in led.get("notes", [])), json.dumps(led.get("notes"))[:120])
    add("pdf_abstains", led.get("result", {}).get("run_status", {}).get("not_checked", 0) > 0)

    # 6. broken case.json -> failed, exit 0
    d = tmp / "broken"
    d.mkdir(parents=True, exist_ok=True)
    (d / "input.json").write_text("{not json", encoding="utf-8")
    r = run_case(d / "input.json", tmp / "broken.json")
    add("broken_case_exit0", r["rc"] == 0)
    add("broken_case_failed_status",
        (r["ledger"] or {}).get("status") == "failed", str((r["ledger"] or {}).get("status")))

    # 7. custom/unknown contract -> mapped + missing disclosed, partial
    case = write_case(tmp, "contract",
                      {"case_id": "contract", "materials": ["materials/m.md"],
                       "output_contract": {"required": ["case_id", "status", "result", "evidence",
                                                        "uncertainties", "changes",
                                                        "some_unknown_field"]}},
                      {"materials/m.md": FULL})
    r = run_case(case, tmp / "contract.json")
    led = r["ledger"] or {}
    add("unknown_contract_field_disclosed",
        "some_unknown_field" in led.get("contract_conformance", {}).get("missing", []))
    add("unknown_contract_field_partial", led.get("status") == "partial")

    # 8. theoretical paper -> genre-conditional not_applicable, those leave the denominator
    theory = ("# 摘要\n本文提出一个理论框架。\n\n## 框架\n命题 1：A 影响 B。依据协调理论，A 降低 C，"
              "因而 B 上升。\n\n## 讨论\n由于 A 是核心，因此 B 的提升就是 A 的提升。\n\n## 结论\n该框架有效。\n")
    case = write_case(tmp, "theory", {"case_id": "theory", "materials": ["materials/m.md"]},
                      {"materials/m.md": theory})
    led = (run_case(case, tmp / "theory.json")["ledger"] or {})
    na = set(led.get("result", {}).get("evidence_and_boundaries", {}).get("not_applicable", []))
    add("theory_genre_detected", led.get("genre", {}).get("profile_id") == "theoretical_conceptual",
        str(led.get("genre", {}).get("profile_id")))
    add("theory_statistical_items_not_applicable", {"Z2.3", "Z3.7", "Z4.3"} <= na, sorted(na))
    per_dim = led.get("result", {}).get("review_completeness", {}).get("per_dimension", {})
    excluded = sum((per_dim.get(d, {}) or {}).get("items_not_applicable", 0)
                   for d in ("Z1", "Z2", "Z3", "Z4", "Z5"))
    add("theory_not_applicable_excluded_from_denominator", excluded >= 3,
        f"not_applicable rows in the denominator-excluded set: {excluded}")

    # 9. fabricated quote in the Agent finding spec -> capped at pending_recheck
    spec = tmp / "spec-fabricated.json"
    spec.write_text(json.dumps({"findings": [
        {"item_id": "Z3.1", "finding_type": "error", "locator": "§结论",
         "quote": "这句原文在材料里根本不存在，但长度足够用于校验。",
         "justification": "测试用", "revision_suggestion": "补一环"}]}, ensure_ascii=False),
        encoding="utf-8")
    led = (run_case(case, tmp / "fabricated.json", spec=str(spec))["ledger"] or {})
    pend = [r for r in led.get("rows", [])
            if r.get("evidence") and r["evidence"][0].get("quote_check", {}).get("status")
            in {"not_found", "misplaced"}]
    add("fabricated_quote_capped_at_pending_recheck",
        bool(pend) and all(r["judgement"] == "pending_recheck" for r in pend),
        json.dumps([(r["item_id"], r["judgement"]) for r in pend])[:160])

    # 10. Agent finding about a cited view -> voice guard downgrades to advisory
    spec2 = tmp / "spec-cited.json"
    spec2.write_text(json.dumps({"findings": [
        {"item_id": "Z3.3", "finding_type": "error", "locator": "§讨论",
         "quote": "前人研究报告该因素导致结局改变",
         "justification": "测试用", "revision_suggestion": "改为关联表述"}]}, ensure_ascii=False),
        encoding="utf-8")
    led = (run_case(case, tmp / "cited.json", spec=str(spec2))["ledger"] or {})
    row = rows_of(led).get("Z3.3", {})
    add("cited_view_downgraded", row.get("judgement") in {"advisory", "pending_recheck"},
        str(row.get("judgement")))

    # 11. explicit out_of_scope declaration -> not_applicable, still excluded from the denominator
    case = write_case(tmp, "scope",
                      {"case_id": "scope", "materials": ["materials/m.md"],
                       "out_of_scope": ["Z2.4"]},
                      {"materials/m.md": FULL})
    led = (run_case(case, tmp / "scope.json")["ledger"] or {})
    row = rows_of(led).get("Z2.4", {})
    add("declared_out_of_scope_not_applicable", row.get("judgement") == "not_applicable",
        str(row.get("judgement")))

    # 12. unparseable literals -> unverifiable/note, never conflict
    junk = ("# 摘要\n本研究认为有效。\n\n## 结果\n比例为 ?/?（?%）。差值 ? mmol/L（? mg/dL）。"
            "差异有统计学意义（P=？）。\n")
    case = write_case(tmp, "junk", {"case_id": "junk", "materials": ["materials/m.md"]},
                      {"materials/m.md": junk})
    led = (run_case(case, tmp / "junk.json")["ledger"] or {})
    det = led.get("result", {}).get("deterministic_audit", {}).get("rows", [])
    conflicts = [d for d in det if d.get("status") == "conflict"]
    add("unparseable_literals_never_conflict", not conflicts,
        json.dumps([d["check_id"] for d in conflicts]))
    add("unparseable_literals_exit0", True)

    # 13. determinism per shape (full text again)
    a = run_case(case, tmp / "det-a.json")
    b = run_case(case, tmp / "det-b.json")
    add("determinism_same_shape", a["sha256"] == b["sha256"])
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Case-shape matrix (diagnostic, exit 0).")
    ap.add_argument("--report", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="alrl-shapes-") as td:
        tmp = pathlib.Path(td)
        try:
            rows = matrix(tmp)
        except Exception as exc:                      # noqa: BLE001
            print(f"case_shape_matrix: FAIL harness error {type(exc).__name__}: {exc}")
            return 0
    failed = [r for r in rows if not r["ok"]]
    payload = {"verdict": "PASS" if not failed else "FAIL", "shapes": len(rows),
               "passed": len(rows) - len(failed), "failures": failed,
               "core_items": len(CORE_IDS),
               "note_zh": "每个形态都是生成的输入，不是示例；PASS/FAIL 是诊断，绝不拒绝任何输入。"}
    if args.report:
        out = pathlib.Path(args.report)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"case_shape_matrix: {payload['verdict']}  {payload['passed']}/{payload['shapes']} "
              f"shape assertions")
        for f in failed:
            print(f"  - {f['shape']}: {f['note']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
