#!/usr/bin/env python3
"""Second-reviewer workbench: compare two independent appraisals of the same
material item by item, record the disagreements, and turn repeated disagreements
into rubric-revision suggestions.

The reviewer entry is a file, not a person-specific convention: reviewer B reads
the same rubric (`resources/appraisal-policy.json`) and the same material, writes
an appraisal in the same shape, and this script produces the diff workbook that a
human adjudicates. Advisory layer: exit code is always 0.

  python3 scripts/review_workbench.py --a /app/work/appraisal-r1.json \
      --b /app/work/appraisal-r2.json --out /app/work/disagreements.json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import grade_aggregate as ga

DEFAULT_POLICY = pathlib.Path(__file__).resolve().parent.parent / "resources" / "appraisal-policy.json"
ADJUDICATION = ("分歧裁决：先看证据层级与定位（tier 低者优先）；同级则由第三人按同一量表独立判定，"
                "裁决结果写回 disagreements.json 的 adjudication 字段；同一 item_id 反复分歧时，"
                "进入 rubric_revision_suggestions，作为量表/判据修订依据，而不是一次性修补。")


def load(path: str) -> dict:
    p = pathlib.Path(path)
    if not path or not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:                                      # noqa: BLE001
        return {}


def index_rows(ledger: dict) -> dict[tuple[str, str], dict]:
    out = {}
    docs = ledger.get("documents") or (ledger.get("result") or {}).get("documents") or []
    for doc in docs:
        did = str(doc.get("document_id") or doc.get("source_id") or "?")
        for row in doc.get("rows") or []:
            out[(did, str(row.get("item_id")))] = row
    return out


def identity(ledger,policy):
    docs=ledger.get('documents') or (ledger.get('result') or {}).get('documents') or []
    case=ledger.get('case_id')
    rubric=(ledger.get('policy') or {}).get('sha256') or (ledger.get('evidence') or {}).get('rubric',{}).get('policy_sha256')
    sources={};bindings={};issues=[]
    for src in (ledger.get('evidence') or {}).get('source_register',[]):
        sid=src.get('source_id')
        if sid in sources:issues.append('duplicate_source')
        sources[sid]=src.get('sha256')
    if not case or not rubric or not docs:issues.append('missing_case_rubric_or_documents')
    for doc in docs:
        did=doc.get('document_id');sid=doc.get('source_id');seen=set()
        if not did or did in bindings or not sources.get(sid):issues.append('unresolved_document')
        bindings[did]=sources.get(sid)
        for row in doc.get('rows',[]):
            item=row.get('item_id')
            if not item or item in seen or row.get('judgement') not in policy['judgement_levels']:
                issues.append('invalid_or_duplicate_item')
            seen.add(item)
    return (case,rubric,bindings),issues


def evidence_key(row):
    return sorted(tuple(str(e.get(k,'')).strip() for k in
                        ('source_id','locator','quote','evidence_role','evidence_tier'))
                  for e in row.get('evidence',[]))


def compare(a: dict, b: dict, policy: dict) -> dict:
    key_a,ia=identity(a,policy);key_b,ib=identity(b,policy)
    issues=sorted(set(ia+ib))
    if key_a!=key_b:issues.append('case_policy_or_material_mismatch')
    if issues:
        return {'identity_issues':issues,'items_compared':0,'items_agree':0,'items_disagree':0,
                'agreement_rate':None,'items':[],'disagreements':[],
                'note_zh':'不能确认同案、同量表、同一版本材料与唯一条目；先对齐再复核。'}
    rows_a, rows_b = index_rows(a), index_rows(b)
    evidence_differences=[];paired=0
    dims=[d['dimension_id'] for d in policy['dimensions']]
    by_doc={}
    for (doc,item),row in rows_a.items():by_doc.setdefault(doc,[]).append(row)
    keys = sorted(set(rows_a) | set(rows_b))
    items, disagreements, counter = [], [], 0
    for key in keys:
        ra, rb = rows_a.get(key), rows_b.get(key)
        ja = ra.get("judgement") if ra else None
        jb = rb.get("judgement") if rb else None
        entry = {"document_id": key[0], "item_id": key[1], "reviewer_a": ja, "reviewer_b": jb,
                 "agree": ja == jb}
        if ra and rb:
            paired+=1
            if ja==jb and evidence_key(ra)!=evidence_key(rb):
                evidence_differences.append({'document_id':key[0],'item_id':key[1],
                    'a_evidence':ra.get('evidence',[]),'b_evidence':rb.get('evidence',[]),
                    'action':'核对原句、角色、层级及定位；判断相同并不等于依据一致。'})
        if ja != jb:
            if ra and rb:
                original=by_doc[key[0]]
                changed=[dict(row,judgement=jb) if row['item_id']==key[1] else row for row in original]
                before=ga.overall(original,policy['grades'],dims)
                after=ga.overall(changed,policy['grades'],dims)
                entry.update(grade_a=before['overall_grade'],grade_if_b_replaces_a=after['overall_grade'],
                             changes_grade=before['overall_grade']!=after['overall_grade'],
                             critical=key[1] in policy['grades']['critical_items'])
            counter += 1
            ev_a = (ra or {}).get("evidence") or []
            ev_b = (rb or {}).get("evidence") or []
            entry.update({
                "disagreement_id": f"D{counter:03d}",
                "a_evidence_locator": ev_a[0].get("locator") if ev_a else None,
                "b_evidence_locator": ev_b[0].get("locator") if ev_b else None,
                "adjudication": None,
                "adjudication_rule": ADJUDICATION,
            })
            disagreements.append(entry)
        items.append(entry)
    counts: dict[str, int] = {}
    for entry in disagreements:
        k = f"{entry['reviewer_a']}->{entry['reviewer_b']}"
        counts[k] = counts.get(k, 0) + 1
    repeated = sorted({e["item_id"] for e in disagreements
                       if sum(1 for x in disagreements if x["item_id"] == e["item_id"]) > 1})
    total = len(items)
    payload = {
        "reviewers": {"a": a.get("case_id"), "b": b.get("case_id")},
        'paired_items':paired,'missing_pairs':total-paired,
        'paired_agreement_rate':round((total-len(disagreements))/paired,4) if paired else None,
        'evidence_differences':evidence_differences,
        'priority_review':[v['disagreement_id'] for v in disagreements if v.get('changes_grade') or v.get('critical')],
        'scope_note':'原 agreement_rate 按两侧并集；paired_agreement_rate 只用双侧齐全项。单项替换是敏感性检查，不是裁决。',
        "items_compared": total,
        "items_agree": total - len(disagreements),
        "items_disagree": len(disagreements),
        "agreement_rate": round((total - len(disagreements)) / total, 4) if total else 0.0,
        "disagreement_patterns": counts,
        "items": items,
        "disagreements": disagreements,
        "rubric_revision_suggestions": [
            {"item_id": item, "suggestion_zh": f"同一检查点在不同文献上反复分歧（{item}）："
                                              "复核该检查点的 required_evidence 与判据表述，必要时拆分为更窄的可判定条目。"}
            for item in repeated],
        "adjudication_rule": ADJUDICATION,
        "one_click_entry_zh": "复核入口 = 本文件；每条 disagreement 由人工填 adjudication + 依据，"
                             "沉淀为 rubric_revision_suggestions，而不是直接改结果。",
    }
    return payload


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Two-reviewer divergence workbook (advisory).")
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    a, b = load(args.a), load(args.b)
    if not a or not b:
        payload = {"items_compared": 0, "items_disagree": 0, "disagreements": [],
                   "note_zh": "至少一侧账本不可读；不拒答，记录为无法比较。"}
    else:
        payload = compare(a, b, json.loads(DEFAULT_POLICY.read_text(encoding="utf-8")))
    if args.out:
        out = pathlib.Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if payload.get('identity_issues'):print(payload['note_zh'])
        print('evidence_differences=',len(payload.get('evidence_differences',[])),'priority=',payload.get('priority_review',[]))
        print(f"items={payload.get('items_compared')} agree={payload.get('items_agree')} "
              f"disagree={payload.get('items_disagree')} rate={payload.get('agreement_rate')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
