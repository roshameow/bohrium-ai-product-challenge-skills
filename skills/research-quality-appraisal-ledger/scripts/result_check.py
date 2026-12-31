#!/usr/bin/env python3
"""Read the produced result back against the published appraisal rules.

`verdict` is only `clean` or `review`; `review` is a prompt to re-check, never a
refusal. Advisory layer: exit code is always 0.

  python3 scripts/result_check.py --result /app/output/result.json \
      --ledger /app/work/appraisal.json --case /input/case.json --report /app/work/readback.json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import grade_aggregate as ga          # noqa: E402

DEFAULT_POLICY = pathlib.Path(__file__).resolve().parent.parent / "resources" / "appraisal-policy.json"


def load(path: str):
    p = pathlib.Path(path)
    if not path or not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:                                      # noqa: BLE001
        return None


def _documents(payload) -> list[dict]:
    if not isinstance(payload, dict):
        return []
    docs = payload.get("documents")
    if not isinstance(docs, list):
        inner = payload.get("result")
        docs = inner.get("documents") if isinstance(inner, dict) else None
    return [d for d in (docs or []) if isinstance(d, dict)]


def rows_of(doc_like: dict) -> list[dict]:
    if isinstance(doc_like.get("rows"), list):
        return doc_like["rows"]
    docs = doc_like.get("documents")
    if isinstance(docs, list):
        return [r for d in docs if isinstance(d, dict) for r in (d.get("rows") or [])]
    return []


def check(result: dict | None, ledger: dict | None, case: dict | None, policy: dict) -> dict:
    issues: list[dict] = []
    checks: list[dict] = []

    def issue(code: str, detail: str, scope: str = "result") -> None:
        issues.append({"code": code, "scope": scope, "detail": detail})

    def ok(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(passed), "detail": detail})

    vocab = set(policy["judgement_levels"])
    credit = set(ga.CREDIT)
    result_docs = _documents(result)
    ledger_docs = _documents(ledger)
    # The deliverable under review is the result; the ledger is the reference.
    source = result if (result_docs or isinstance(result, dict)) else ledger
    if not isinstance(source, dict):
        issue("E-NO-INPUT", "既无 result 也无 ledger 可回读")
        return {"verdict": "review", "issues": issues, "issue_count": len(issues), "checks": checks,
                "counts": {"documents": 0, "rows": 0, "abstained": 0, "by_judgement": {},
                           "quotes_checked": 0, "quotes_unverified": 0},
                "note_zh": "没有可读的 result/ledger；按顾问层记录为 review，不作拒答。"}

    case_id = str((result or {}).get("case_id") or source.get("case_id") or "")
    ok("case_id_present", bool(case_id), case_id)
    if not case_id:
        issue("E-CASE-ID", "结果缺少 case_id")

    docs = result_docs or ledger_docs
    if ledger_docs and result_docs and len(ledger_docs) != len(result_docs):
        issue("E-DOC-COUNT", f"结果文献数 {len(result_docs)} != 账本文献数 {len(ledger_docs)}")
    ok("documents_present", bool(docs), f"{len(docs)} document(s)")
    if not docs:
        issue("E-NO-DOCUMENTS", "没有任何文献评价记录", "appraisal")

    core_ids = [i["item_id"] for i in policy["core_items"]]
    all_rows: list[dict] = []
    for doc in docs:
        if not isinstance(doc, dict):
            issue("E-DOC-SHAPE", "文献记录不是对象", "appraisal")
            continue
        did = str(doc.get("document_id") or doc.get("source_id") or "?")
        rows = rows_of(doc)
        all_rows.extend(rows)
        ids = {r.get("item_id") for r in rows}
        missing = [i for i in core_ids if i not in ids]
        ok(f"{did}:core_rows", not missing, f"missing={missing}" if missing else "16/16")
        if missing:
            issue("E-CORE-MISSING", f"{did} 缺核心检查点：{missing}", did)
        type_rows = [r for r in rows if r.get("level") == "type_specific"]
        ok(f"{did}:type_rows", len(type_rows) >= policy["thresholds"]["min_design_checkpoints"],
           f"{len(type_rows)} 条类型特有检查点")
        if len(type_rows) < policy["thresholds"]["min_design_checkpoints"]:
            issue("E-TYPE-MISSING", f"{did} 缺类型特有检查点", did)
        for row in rows:
            rid = f"{did}:{row.get('item_id')}"
            if row.get("judgement") not in vocab:
                issue("E-JUDGEMENT", f"{rid} 判断词表外：{row.get('judgement')}", rid)
            if row.get("abstain"):
                if not row.get("abstain_reason"):
                    issue("E-ABSTAIN-REASON", f"{rid} 弃权但没有 abstain_reason", rid)
                if row.get("evidence"):
                    issue("E-ABSTAIN-EVIDENCE", f"{rid} 弃权却带证据", rid)
            if row.get("judgement") in credit:
                evidence = row.get("evidence") or []
                if not evidence:
                    issue("E-NO-EVIDENCE", f"{rid} 判定为 {row.get('judgement')} 但没有证据定位", rid)
                for ev in evidence:
                    if not ev.get("quote") or not ev.get("locator"):
                        issue("E-EVIDENCE-SHAPE", f"{rid} 证据缺 quote/locator", rid)
                    status = (ev.get("quote_check") or {}).get("status")
                    if status in {"not_found", "misplaced"}:
                        issue("E-QUOTE-" + status.upper(), f"{rid} 证据片段校验为 {status}", rid)
                    elif status is None:
                        issue("E-QUOTE-UNCHECKED", f"{rid} 证据片段未经 quote 校验", rid)
            if row.get("judgement") == "not_met":
                roles = {e.get("evidence_role") for e in (row.get("evidence") or [])}
                if "contradicting" not in roles:
                    issue("E-NOTMET-NO-CONTRADICTION", f"{rid} 判 not_met 但无反证角色", rid)
        grade = doc.get("grade") or {}
        if grade:
            recomputed = ga.overall(rows, policy["grades"],
                                     [d["dimension_id"] for d in policy["dimensions"]])
            if grade.get("overall_grade") != recomputed["overall_grade"]:
                issue("E-GRADE-DRIFT", f"{did} 等级 {grade.get('overall_grade')} != 复算 "
                                       f"{recomputed['overall_grade']}", did)
            if not grade.get("derivation"):
                issue("E-GRADE-NODERIVATION", f"{did} 等级没有 grade_derivation", did)
        bias = doc.get("bias_domains") or {}
        signals = {v.get("signal") for v in bias.values() if not (
            v.get('judgement') == v.get('risk_level') == 'not_applicable'
            and v.get('signal') == '不适用'
            and any(row.get('item_id') == v.get('item_id') and row.get('judgement') == 'not_applicable' for row in rows)
        )} if bias else set()
        ok(f"{did}:bias_domains", bool(bias) and signals <= set(policy["bias_levels"]),
           f"signals={sorted(signals)}")
        if not bias:
            issue("E-BIAS-MISSING", f"{did} 缺偏倚领域信号", did)

    sel = None
    for payload in (result, ledger):
        if isinstance(payload, dict) and isinstance(payload.get("result"), dict):
            if isinstance(payload["result"].get("selection"), dict):
                sel = payload["result"]["selection"]
                break
    if sel:
        counts = sel.get("reconciled_counts") or {}
        total = counts.get("records_total", 0)
        parts = sum(counts.get(k, 0) for k in ("include", "pending", "exclude"))
        ok("selection_reconciled", total == parts, f"{total} == {parts}")
        if total != parts:
            issue("E-SELECTION-COUNT", f"记录计数不对账：{counts}", "selection")
        for query in sel.get("queries", []):
            if not query.get("executed") and query.get("results_pointer") is not None:
                issue("E-UNEXECUTED-QUERY", f"未执行检索式 {query.get('query_id')} 带 results_pointer",
                      "selection")
        if not sel.get("omissions"):
            issue("E-NO-OMISSIONS", "缺遗漏/覆盖声明", "selection")
    else:
        issue("E-NO-SELECTION", "缺检索与筛选记录段", "selection")

    uncertainties = ((result or {}).get("uncertainties")
                     or (ledger or {}).get("uncertainties"))
    abstain_rows = [r for r in all_rows if r.get("abstain")]
    ok("uncertainties_present", bool(uncertainties) or not abstain_rows,
       f"{len(uncertainties or [])} 条不确定性 / {len(abstain_rows)} 条弃权")
    if abstain_rows and not uncertainties:
        issue("E-NO-UNCERTAINTY", "有弃权条目但缺 uncertainties", "uncertainty")

    if isinstance(result, dict):
        if "case_id" not in result:
            issue("E-RESULT-CASE-ID", "result.json 缺 case_id")
        conform = result.get("contract_conformance") or (ledger or {}).get("contract_conformance") or {}
        missing = conform.get("missing") or []
        ok("contract_fields", not missing, f"missing={missing}" if missing else "all mapped")
        if missing:
            issue("E-CONTRACT-GAP", f"契约字段未映射（显式 gap）：{missing}", "contract")

    status = (result or {}).get("status") if isinstance(result, dict) and result.get("status") \
        else source.get("status")
    ok("status_declared", status in {"success", "partial", "unable_to_determine", "failed"}, str(status))
    if status not in {"success", "partial", "unable_to_determine", "failed"}:
        issue("E-STATUS", f"status 不在契约枚举内：{status}")

    counts = {
        "documents": len(docs),
        "rows": len(all_rows),
        "abstained": len(abstain_rows),
        "by_judgement": {j: sum(1 for r in all_rows if r.get("judgement") == j) for j in sorted(vocab)},
        "quotes_checked": sum(1 for r in all_rows for e in (r.get("evidence") or []) if e.get("quote_check")),
        "quotes_unverified": sum(1 for r in all_rows for e in (r.get("evidence") or [])
                                 if (e.get("quote_check") or {}).get("status") in {"not_found", "misplaced"}),
    }
    return {"case_id": case_id if isinstance(result, dict) else source.get("case_id"),
            "verdict": "clean" if not issues else "review",
            "issue_count": len(issues), "issues": issues, "checks": checks, "counts": counts,
            "note_zh": "review 只是复查提示，不是拒答开关；有 issue 时仍保留全部结果。"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Read a result back against the published rules (advisory).")
    ap.add_argument("--result", default="")
    ap.add_argument("--ledger", default="")
    ap.add_argument("--case", default="")
    ap.add_argument("--policy", default=str(DEFAULT_POLICY))
    ap.add_argument("--report", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = json.loads(pathlib.Path(args.policy).read_text(encoding="utf-8"))
    case = load(args.case)
    if case:
        contract = case.get("output_contract") or {}
        policy["_case_contract"] = contract.get("required") or list((contract.get("properties") or {}))
    payload = check(load(args.result), load(args.ledger), case, policy)
    if args.report:
        rp = pathlib.Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"verdict={payload['verdict']} issues={payload['issue_count']} "
              f"rows={payload['counts'].get('rows')} abstained={payload['counts'].get('abstained')} "
              f"unverified_quotes={payload['counts'].get('quotes_unverified')}")
        for row in payload["issues"][:20]:
            print(f"  [{row['code']}] {row['scope']}: {row['detail'][:100]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
