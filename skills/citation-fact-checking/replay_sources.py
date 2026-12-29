#!/usr/bin/env python3
"""Offline replay of cited text. Verifies provenance, never semantic support."""
from pathlib import Path
import argparse, hashlib, json, re, sys

LOC = re.compile(r'(?:(?:p|page\s*)([1-9]\d{0,6})\s*[:,]\s*)?(?:L|lines?\s*)([1-9]\d{0,6})(?:\s*[-–]\s*L?([1-9]\d{0,6}))?',re.I)

def clean(text):
    return ' '.join(text.split())

def read_local(root, name):
    if not isinstance(name,str) or not name or Path(name).is_absolute() or '..' in Path(name).parts:
        raise ValueError('relative path under selected root required')
    path=(root/name).resolve()
    if root.resolve() not in path.parents or not path.is_file() or path.stat().st_size>16000000:
        raise ValueError('source unavailable or outside local size/path limit')
    return path.read_bytes()

def positions(scope, quote):
    # A suffix of a number (including a signed value or exponent) is not a quote.
    q=clean(quote); text=clean(scope); start=0; found=[]
    if len(q)<2 or len(q)>8000 or '\f' in quote:return []
    while len(found)<2:
        i=text.find(q,start)
        if i<0:break
        j=i+len(q);start=i+1
        if q[0].isdigit() and re.search(r'(?:[0-9.]|\d[eE]|(?:[+−-]|[<>≤≥]=?)\s*)$',text[:i][-6:]):continue
        if q[-1].isdigit() and re.match(r'(?:\d|[.,]\d|[eE][+−-]?\d|\s*[%‰])',text[j:j+6]):continue
        found.append(i)
    return found

def replay(doc,register,claims,root):
    issues=[]; witnesses=[];cache={};used=set()
    def flag(at,code):issues.append({'at':at,'issue':code})
    def by_id(rows,key):
        if not isinstance(rows,list):raise ValueError('expected array for '+key)
        result={}
        for row in rows:
            k=row.get(key) if isinstance(row,dict) else None
            if not isinstance(k,str) or not k.strip() or k in result:
                flag(key,'missing_or_duplicate_id');continue
            result[k]=row
        return result
    sources=by_id(register,'source_id');ledger=by_id(claims,'claim_id')
    def anchor(item,at):
        sid=item.get('source_id');src=sources.get(sid)
        if not src:flag(at,'unknown_source');return
        if src.get('text_extraction')!='native' or item.get('extraction_quality','native')!='native':
            flag(at,'manual_source_check');return
        if sid not in cache:
            try:
                raw=read_local(root,src.get('local_path'))
                digest=hashlib.sha256(raw).hexdigest()
                if digest!=src.get('sha256'):flag(at,'snapshot_changed_or_unpinned');return
                pages=raw.decode('utf-8-sig').replace('\r\n','\n').replace('\r','\n').split('\f')
                if len(pages)>1 and not pages[-1].strip():pages.pop()
                cache[sid]=(digest,pages)
            except (OSError,ValueError):flag(at,'unreadable_text');return
        digest,pages=cache[sid];m=LOC.fullmatch(str(item.get('locator','')).strip())
        if not m or (len(pages)>1 and not m[1]):flag(at,'need_explicit_locator');return
        page=int(m[1] or 1);lo=int(m[2]);hi=int(m[3] or lo)
        if page>len(pages):flag(at,'page_out_of_range');return
        lines=pages[page-1].split('\n')
        if lines[-1]=='':lines.pop()
        if not lo<=hi<=len(lines):flag(at,'line_out_of_range');return
        quote=item.get('quote');scope='\n'.join(lines[lo-1:hi])
        hits=positions(scope,quote) if isinstance(quote,str) else []
        if len(hits)!=1:
            flag(at,'ambiguous_quote' if hits else 'quote_not_at_locator');return
        witnesses.append(dict(at=at,source_id=sid,sha256=digest,page=page,lines=[lo,hi],
                              normalized_offset_in_range=hits[0],normalized_length=len(clean(quote))))
    for cid,c in ledger.items():
        anchor(dict(source_id=c.get('manuscript_source_id'),quote=c.get('context_quote'),locator=c.get('locator')),cid)
        refs=c.get('cited_source_ids',[])
        if not isinstance(refs,list) or any(x not in sources for x in refs):flag(cid,'unresolved_reference')
    for f in doc['result']['findings']:
        fid=f['finding_id']; ms=f['manuscript_evidence'];cs=f['comparison_evidence']
        for name,items in [('manuscript',ms),('comparison',cs)]:
            for n,x in enumerate(items):anchor(x,f'{fid}.{name}[{n}]')
        if f['primary_category']=='citation_support':
            support=f['citation_support'];label=support['label']
            matched=[x for x in support['matched_components'] if isinstance(x,str) and x.strip()]
            missing=[x for x in support['unmatched_components'] if isinstance(x,str) and x.strip()]
            if ((label=='fully_supported' and (missing or not matched)) or
                (label=='partially_supported' and (not matched or not missing)) or
                (label in ('contradicted','not_supported') and not missing)):
                flag(fid,'label_component_mismatch')
        for cid in f['claim_ids']:
            if cid not in ledger:flag(fid,'unknown_claim');continue
            used.add(cid);c=ledger[cid]
            if not any(x['source_id']==c.get('manuscript_source_id') and clean(x['quote']) in clean(c.get('context_quote') or '') and x['locator']==c.get('locator') for x in ms):
                flag(fid+':'+cid,'manuscript_link_mismatch')
            if f['primary_category']=='citation_support' and f['verification_state']=='verified':
                refs=c.get('cited_source_ids',[])
                if not isinstance(refs,list) or not refs or not set(refs)<={x['source_id'] for x in cs} or c.get('manuscript_source_id') in refs:
                    flag(fid+':'+cid,'cited_source_not_compared')
    if not ledger or not witnesses:flag('audit','no_replayable_claims')
    return dict(ok=not issues,case_id=doc['case_id'],scope='text provenance only; no entailment verdict',
                issues=issues,witnesses=witnesses,claims_without_finding=sorted(set(ledger)-used))

def main():
    import check_result
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('result',type=Path);ap.add_argument('--root',type=Path,required=True)
    args=ap.parse_args()
    try:
        doc=json.loads(args.result.read_bytes());v=check_result.validate_document(doc,args.result,False)
        if v.errors:raise ValueError('run check_result.py first')
        def load(key):return json.loads(read_local(args.result.parent,doc['evidence'][key]))
        out=replay(doc,load('source_register'),load('claim_ledger'),args.root)
    except (ValueError,KeyError,TypeError,AttributeError,OSError) as e:
        out={'ok':False,'issues':[{'at':'input','issue':type(e).__name__+'; check structure, local paths and encoding'}]}
    print(json.dumps(out,ensure_ascii=False,indent=2));return 0 if out['ok'] else 1
if __name__=='__main__':sys.exit(main())
