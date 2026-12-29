from pathlib import Path
import sys,json,math
p=Path(__file__).resolve().parent;sys.path.insert(0,str(p/'scripts'));import comparability_audit as ca,numeric_compare as nc
policy=nc.load_policy();tests=[]
def ck(label,ok):
 tests.append(bool(ok))
 if not ok:print('failed',label)
def pool(nums,vec=None,times=(60,60),ids=None):
 docs=['a','b','c'][:len(nums)];ids=ids or docs
 def axis(k,items):return {'rule':'identity','name_zh':k,'moderator_fields':[],'decisive_fields':[k],'per_document':{d:{'canonical':v,'values':{k:v}}for d,v in zip(docs,items)}}
 vectors={'units':axis('metric_unit',[dict(unit=u,value=u)for _,u in (vec or nums)]),'budget':axis('reaction_time',[dict(unit='min',value=v)for v in times])}
 cells=[dict(cell_id='cell:metric_value@'+d,source_document_id=d,field_id='metric_value',value=v,unit=u)for d,(v,u)in zip(docs,nums)]
 return ca.pooling_decisions(policy,[dict(target_id='T',member_document_ids=ids)],cells,{'T':vectors})[0]
for x,u,y,v,w in [(80,'%',.9,'fraction',85),(.9,'fraction',80,'%',.85),(100,'W',200000,'mW',150),(.3,'min-1',12,'h-1',.25),(2,'h',60,'min',1.5),(80,'%',90,'%',85),(10,'g/L',4000,'mg/L',7),(60,'min',60,'%',None),(80,'%',None,'%',None),(2,'',4,'',None)]:
 a=pool([(x,u),(y,v)]);ck((x,u,y,v),a['pooled_value']==w and (w is None or a['pooled_unit']==u))
ck('missing member',pool([(80,'%'),(90,'%'),(None,'%')],times=(60,60,60))['pooled_document_ids']==['a','b'])
ck('axis mismatch',pool([(80,'%'),(90,'W')],vec=[(80,'%'),(90,'%')])['pooled_value'] is None)
ck('duplicate',pool([(80,'%'),(90,'%')],ids=['a','a'])['pooled_value'] is None)
ck('zero baseline',pool([(80,'%'),(90,'%')],times=(0,60))['pooled_value'] is None)
for b,expect in [(12,'same'),(18,'different')]:
 t=f'The rate constant was 0.2 min-1. The rate constant was {b} h-1.';idx={'a':{'source_document_id':'a','source_path':'a.md','paragraphs':[{'tier':1,'start':0,'paragraph_id':'P01','locator':'Results','text':t}]}}
 row=nc._duplicate_metric_rows(policy,[dict(field_id='metric_value',source_document_id='a',value=.2,metric_identity='rate_constant',unit='min-1')],idx)[0];ck('rate '+expect,row['status']==('consistent' if expect=='same' else 'conflict'))
for text,want in [('The pooled mean efficiency was 85%.','consistent'),('The pooled mean efficiency was 92%.','conflict'),('The ambient mean humidity was 25%.','unverifiable'),('No aggregate was reported.','unverifiable')]:
 cells=[dict(source_document_id=d,cell_id='cell:metric_value@'+d,value=v,unit=u) for d,v,u in [('a',80,'%'),('b',.9,'fraction')]]
 rows=nc._pooled_range_rows(policy,cells,[dict(target_id='T',member_document_ids=['a','b'],quantity='efficiency')],{'a':{'paragraphs':[dict(text=text,paragraph_id='P1',locator='p1')]}});ck(text,rows[0]['status']==want)
print(sum(tests),len(tests));sys.exit(not all(tests))
