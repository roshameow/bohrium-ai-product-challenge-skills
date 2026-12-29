from pathlib import Path
from copy import deepcopy
import json,sys,hashlib,tempfile
p=Path(__file__).resolve().parent
sys.path.insert(0,str(p));import check_result as cr
import replay_sources as rs

def run(base,kind):
 m='Across all sites, cooling reached 15% (R1).';q='Cooling reached 5% at one site.'
 src={'M1':'Results\n'+m,'R1':'Methods\nNo direct estimate.\fResults\n'+q+'\nNo trend in winter.\n','R2':'Alternative\nCooling reached 15% at one site.'}
 if kind=='duplicate':src['R1']+=q
 if kind=='header repeated':src['R1']+=q
 register=[]
 for k,v in src.items():
  f=base/(k+'.txt');f.write_bytes(v.encode());register.append(dict(source_id=k,local_path=f.name,role='manuscript' if k=='M1' else 'cited_source',version='v2',sha256=hashlib.sha256(f.read_bytes()).hexdigest(),text_extraction='native'))
 me=dict(source_id='M1',locator='L2',quote=m,extraction_quality='native');ce=dict(source_id='R1',locator='p2:L2',quote=q,extraction_quality='native');cs=dict(label='contradicted',matched_components=['cooling'],unmatched_components=['15% vs 5%'])
 f=dict(finding_id='F001',primary_category='citation_support',secondary_categories=[],finding_type='wrong_estimate',disposition='confirmed_problem',severity='major',title='Unsupported magnitude',claim_ids=['C001'],manuscript_evidence=[me],comparison_evidence=[ce],citation_support=cs,reasoning='R1 reports 5% at one site, not 15% across all sites.',revision=dict(action='narrow_claim',minimal_change='Restore magnitude and scope.',replacement_text=q,evidence_needed=[]),confidence='high',verification_state='verified')
 rows=[dict(claim_id='C001',manuscript_source_id='M1',locator='L2',context_quote=m,atomic_claim='Cooling reached 15%',cited_source_ids=['R1'])]
 a=dict(case_id='WIND',result=dict(summary=f['reasoning'],coverage={k:dict(state='complete',checked=1) for k in cr.CATEGORIES},findings=[f],checks_passed=[],not_assessed=[],priorities=['Fix estimate']),status='success',evidence=dict(source_register='sources.json',claim_ledger='claims.json',audit_log='log.txt',locator_map='map.txt',artifacts=[],method='mechanical regression only',generated_at='synthetic'),uncertainties=[])
 if kind=='label':cs.update(label='fully_supported')
 if kind=='empty partial':cs.update(label='partially_supported',matched_components=[])
 if kind=='number prefix':ce.update(quote='5% at one site.');raw='Methods\nSummary\fResults\nIn 2026 5% at one site.';(base/'R1.txt').write_text(raw);register[1]['sha256']=hashlib.sha256(raw.encode()).hexdigest()
 if kind=='page':ce['locator']='p1:L2'
 if kind=='line':ce['locator']='p2:L3'
 if kind=='range':ce['locator']='p2:L2-L20'
 if kind=='cross page':ce.update(locator='p1:L2',quote='No direct estimate. Results')
 if kind=='wrong file':ce.update(source_id='R2',locator='L2')
 if kind=='wrong citation':ce.update(source_id='R2',locator='L2',quote=src['R2'].splitlines()[1])
 if kind=='changed':(base/'R1.txt').write_text(src['R1']+'\nUpdated')
 if kind=='ocr':register[1]['text_extraction']='ocr'
 if kind=='manuscript':me.update(locator='L1')
 if kind=='ledger':rows[0]['context_quote']='Cooling reached 25%.'
 if kind=='unknown claim':f['claim_ids']=['C003']
 if kind=='extra source':ce['source_id']='R10'
 if kind=='repeat id':register.append(deepcopy(register[1]))
 if kind=='duplicate':ce['locator']='p2:L1-L4'
 if kind=='edited':ce['quote']=q.replace('5%','15%')
 if kind=='suffix':ce['quote']='5% at one site.';ce.update(source_id='R2',locator='L2');rows[0]['cited_source_ids']=['R2']
 if kind=='numeric sign':ce.update(quote='5% at one site.',source_id='R2',locator='L2');rows[0]['cited_source_ids']=['R2'];raw='Summary\nCooling reached -5% at one site.';(base/'R2.txt').write_text(raw);register[2]['sha256']=hashlib.sha256(raw.encode()).hexdigest()
 if kind=='traversal':register[1]['local_path']='../R1.txt'
 if kind=='range ok':ce['locator']='p2:L1-L3'
 if kind=='unicode':ce.update(quote='Cooling reached 5%\nat one site.')
 for name,obj in [('sources.json',register),('claims.json',rows),('log.txt','test'),('map.txt','M1 L2'),('result.json',a)]: (base/name).write_text(json.dumps(obj))
 valid=not cr.validate_document(a,base/'result.json',True).errors
 if rs:valid=valid and rs.replay(a,register,rows,base)['ok']
 return valid
if __name__=='__main__':
 good=['exact','header repeated','range ok','unicode','number prefix'];bad=['page','line','range','cross page','wrong file','wrong citation','changed','ocr','manuscript','ledger','unknown claim','extra source','repeat id','duplicate','edited','suffix','numeric sign','traversal','label','empty partial'];hits=0
 with tempfile.TemporaryDirectory() as w:
  for kind in good+bad:
   if run(Path(w),kind)==(kind in good):hits+=1
   else:print('mismatch',kind)
 print('replay',hits,len(good+bad));sys.exit(hits!=len(good+bad))
