from pathlib import Path
from copy import deepcopy
import json,sys
p=Path(__file__).resolve().parent;sys.path.insert(0,str(p/'scripts'));import grade_aggregate as ga,review_workbench as rw
pol=json.loads((p/'resources/appraisal-policy.json').read_bytes());tests=[]
def check(k,x):
 tests.append(bool(x))
 if not x:print('failed',k)
def doc(d):
 rows=[dict(item_id=x['item_id'],dimension=x['dimension'],judgement='met',evidence=[dict(source_id=d,locator='Methods L3',quote='The same sensor was calibrated on both test benches.',evidence_tier=2,evidence_role='supporting')])for x in pol['core_items']]
 return dict(document_id=d,source_id=d,path=d+'.md',rows=rows)
a=dict(case_id='Wind',policy=dict(sha256='v1'),documents=[doc('A'),doc('B')],evidence=dict(source_register=[dict(source_id=d,sha256=d*64)for d in ['A','B']]))
for row in a['documents'][1]['rows']:
 if row['dimension']=='D3':row.update(judgement='not_met',evidence=[dict(source_id='B',locator='L7',quote='Only the stations with small errors were included.',evidence_tier=2,evidence_role='contradicting')])
a['appraisal']={'rows':[r for d in a['documents'] for r in d['rows']]}
g=ga.grade_ledger(a,pol);check('separate grades',g.get('document_grades')=={'A':'A','B':'D'});check('corpus not pooled',g.get('corpus_grade')=='D');check('separate bias',g.get('by_document',{}).get('B',{}).get('bias_domains',{}).get('selection',{}).get('risk_level')=='high');check('pooled diagnostic retained',g['items_graded']==32)
for kind in ['same','reorder','locator','different quote','evidence order','absent','case','policy','document','duplicate','invalid','no identity','changed judgement','missing row','missing proof','swapped source']:
 b=deepcopy(a);row=b['documents'][0]['rows'][1]
 if kind=='reorder':b['documents'].reverse()
 if kind=='locator':row['evidence'][0]['locator']='Results L99'
 if kind=='different quote':row['evidence'][0]['quote']='The readings are not comparable across stations.'
 if kind=='evidence order':b['documents'][0]['rows'].reverse()
 if kind=='absent':b['documents'][0]['rows'].pop()
 if kind=='case':b['case_id']='Rain'
 if kind=='policy':b['policy']['sha256']='v2'
 if kind=='document':b['evidence']['source_register'][0]['sha256']='c'*64
 if kind=='duplicate':b['documents'][0]['rows'].append(deepcopy(row))
 if kind=='invalid':row['judgement']='maybe'
 if kind=='no identity':del b['evidence']
 if kind=='changed judgement':row.update(judgement='not_met',evidence=[dict(source_id='A',locator='L9',quote='There was no concurrent reference sensor.',evidence_tier=2,evidence_role='contradicting')])
 if kind=='missing row':b['documents'][0]['rows'].pop(1)
 if kind=='missing proof':row['evidence']=[]
 if kind=='swapped source':row['evidence'][0]['source_id']='B'
 r=rw.compare(a,b,pol)
 if kind in ('same','reorder','evidence order'):check(kind,r['agreement_rate']==1 and not r.get('evidence_differences'))
 elif kind in ('locator','different quote','missing proof','swapped source'):check(kind,r['agreement_rate']==1 and len(r.get('evidence_differences',[]))==1)
 elif kind in ('absent','missing row'):check(kind,r.get('paired_items')==31 and r.get('missing_pairs')==1)
 elif kind=='changed judgement':check(kind,r['items_disagree']==1 and r['disagreements'][0].get('grade_if_b_replaces_a')=='C' and r['disagreements'][0].get('adjudication') is None)
 else:check(kind,r.get('agreement_rate') is None and bool(r.get('identity_issues')))
print(sum(tests),len(tests));sys.exit(not all(tests))
