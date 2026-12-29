#!/usr/bin/env python3
"""Bind a reviewed manuscript and editor decisions to the current source ledger.
This is an optional authoring helper, not an automatic editor or semantic judge.
"""
import argparse
import json
from pathlib import Path
import re


def _unique_index(rows, keys):
    index = {}
    for row in rows:
        for field in keys:
            key = row.get(field)
            if not key:
                continue
            if key in index and index[key] is not row:
                index[key] = None
            else:
                index[key] = row
    return index


def audit(contract, ledger):
    """Yield (rule, target, detail). A valid pointer does not imply entailment."""
    items = ledger.get('source_items', [])
    sources = _unique_index(items, ('item_id','locator'))
    files = {row['material'] for row in items if row.get('material')}
    spans = _unique_index(ledger.get('spans', []), ('locator','span_id'))
    body = contract.get('result')
    text = body.get('text') if isinstance(body,dict) else ''
    text = text if isinstance(text,str) else ''
    evidence = contract.get('evidence')
    for i, row in enumerate(evidence if isinstance(evidence,list) else []):
        target = f'evidence[{i}]'
        if not isinstance(row,dict) or not isinstance(row.get('supports'),str) or not row['supports'].strip():
            yield 'empty_support',target,'材料依据需具体说明支持哪项事实或改动。'
            continue
        ref = str(row.get('material_id') or '')
        item = sources.get(ref)
        if not ref or (items and not item and ref not in files):
            yield 'source_not_resolved',target,'无法唯一定位材料行；请回查输入编号与原始行号。'
        if row.get('quote') is not None:
            q = row['quote']
            if not isinstance(q,str) or not q.strip() or not item or q not in item['text']:
                yield 'source_quote_mismatch',target,'短引文须逐字出现在指定材料条目，不能借用相邻行。'
    seen = set()
    changes = contract.get('changes')
    for i, row in enumerate(changes if isinstance(changes,list) else []):
        if not isinstance(row,dict) or row.get('op') not in ('rewrite','delete'):
            continue
        target = f'changes[{i}]'
        loc, before, after = [str(row.get(key) or '') for key in ('locator','from','to')]
        span = spans.get(loc)
        if (loc,before) in seen:
            yield 'duplicate_change',target,'同一定位的同一片段不应重复列为多项修改。'
        seen.add((loc,before))
        if spans and (not span or not before.strip() or before not in (span['text'] + span.get('ending',''))):
            yield 'original_mismatch',target,'改动原文与所指句子不符，须回到本轮原稿。'
        if span and (span.get('locked') or span.get('grade')=='locked'):
            yield 'locked_edit',target,'锁定句不得作为删改对象。'
        if row['op']=='rewrite' and (after not in text or not after.strip() or before==after):
            yield 'replacement_mismatch',target,'替换文字不在最终正文中，或并无实质改动。'
        if row['op']=='delete' and (after or (before and before in text and sum(before in s['text'] for s in ledger.get('spans',[]))<=1)):
            yield 'deletion_mismatch',target,'请核对删除声明、重复出现的片段与实际正文。'
        if items:
            for ref in re.findall(r'[\w./-]+:L\d+\b',str(row.get('basis',''))):
                if not sources.get(ref):
                    yield 'basis_mismatch',target,'修改依据中的行号未对应到有效研究记录。'


def assemble(ledger, text, notes):
    if not isinstance(text,str) or not text.strip() or not ledger.get('case_id'):
        raise ValueError('missing final manuscript or case identifier')
    if notes.get('case_id')!=ledger['case_id']:
        raise ValueError('notes and input must name the same case')
    items = _unique_index(ledger['source_items'], ('locator','item_id'))
    spans = _unique_index(ledger['spans'], ('locator',))
    refs = notes['supports']
    if not isinstance(refs,dict) or not refs:
        raise ValueError('supply source-bound support statements, or handle missing evidence manually')
    evidence=[]
    for locator, statement in refs.items():
        item = items.get(locator)
        if not item or item.get('truncated'):
            raise ValueError('source missing, ambiguous or truncated: '+locator)
        evidence.append({'material_id':item['locator'], 'supports':statement})
    changes=[]
    for note in notes['edits']:
        span = spans.get(note['locator'])
        if not span or span.get('truncated'):
            raise ValueError('source sentence missing, ambiguous or truncated')
        ref = note['ref']
        if ref not in refs or not isinstance(note['reason'],str) or not note['reason'].strip():
            raise ValueError('each edit needs a linked reference and an editorial reason')
        after = note['to']
        if not isinstance(after,str):
            raise ValueError('use an empty string only for a deletion')
        changes.append({'locator':span['locator'],'op':'rewrite' if after else 'delete',
                        'from':span['text'],'to':after,'function':note['function'],'grade':note['grade'],
                        'basis':items[ref]['locator']+' — '+note['reason'],
                        'guard':sorted(set(x['kind'] for x in span.get('necessary_elements',[])))})
    result = {'case_id':ledger['case_id'],'result':{'text':text},'evidence':evidence,
              'changes':changes,'status':notes['status'],'uncertainties':notes['uncertainties']}
    problems=list(audit(result,ledger))
    if problems:
        raise ValueError(str(problems))
    return result


def main():
    from span_ledger import build,load_policy
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('case','text','notes','out'):
        parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args()
    policy=load_policy(Path(__file__).resolve().parents[1])
    try:
        ledger=build(args.case,policy,[])
        result=assemble(ledger,args.text.read_bytes().decode('utf-8'),json.loads(args.notes.read_bytes()))
        with args.out.open('x',encoding='utf-8') as out:
            json.dump(result,out,ensure_ascii=False,indent=2)
    except (ValueError,KeyError,TypeError,OSError) as exc:
        parser.error(str(exc))


if __name__=='__main__':
    main()
