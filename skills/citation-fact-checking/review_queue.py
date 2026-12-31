"""Produce a reviewer handoff without changing any finding or consulting a network."""
import json,sys
from pathlib import Path

def queue(doc):
    items=[]
    for row in doc['result']['findings']:
        reasons=[]
        if row.get('verification_state')!='verified':reasons.append('incomplete_verification')
        if row.get('disposition')=='needs_verification':reasons.append('requested_review')
        if (row.get('citation_support') or {}).get('label')=='not_verifiable':reasons.append('source_unavailable')
        evidence=row.get('manuscript_evidence') or []
        if any(x.get('extraction_quality')=='ocr_uncertain' for x in evidence):reasons.append('check_original_image')
        if not reasons:continue
        revision=row.get('revision') or {}
        items.append(dict(finding_id=row['finding_id'],reasons=reasons,claim_ids=row['claim_ids'],
                          locations=[dict(source_id=x['source_id'],locator=x['locator'])for x in evidence],
                          required=revision.get('evidence_needed') or [],title=row['title']))
    return dict(case_id=doc.get('case_id'),pending=len(items),queue=items)
if __name__=='__main__':
    print(json.dumps(queue(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))),ensure_ascii=False,indent=2))
