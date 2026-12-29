from pathlib import Path
import json,sys,itertools,tempfile
p=Path(__file__).resolve().parent;sys.path.insert(0,str(p/'scripts'));import fedlib as f
base={'title':'Geothermal tracer residence in fractured basalt','author':[{'family':'Barton','given':'R.'}],'issued':{'date-parts':[[2024]]},'container-title':['Earth Physics']}
def rec(x):return dict(base,**({'DOI':'10.9999/geo.'+x} if x!='-' else {}))
tests=[]
def probe(keys,groups):
 case={'case_id':'geo','research_question':'Geothermal tracer','sources':{'crossref_geology':{'status':'ok','records':[rec(x)for x in keys]}}}
 with tempfile.TemporaryDirectory()as w:
  f.run_pipeline(case,w);s=json.loads((Path(w)/'substantive_result.json').read_text());members=[c['member_record_ids']for c in s['cluster_details']];d=s['deduplication'];clusters={x:i for i,m in enumerate(members)for x in m};valid=all(clusters[x['record_a']]==clusters[x['record_b']] for x in d['pair_reports']if x['decision']=='auto_merge');actual=sorted(''.join(sorted(keys[int(x[1:])-1] for x in m)) for m in members);ok=actual==sorted(groups) and valid;tests.append(ok)
  if not ok:print(keys,actual,'pair-consistency',valid)
for keys in itertools.permutations('A-B'):probe(keys,['A','-','B'])
for keys in sorted(set(itertools.permutations('AA-B'))):probe(keys,['AA','-','B'])
for keys,groups in [('A-',['-A']),('AA',['AA']),('AB',['A','B']),('--',['--']),('A--',['--A'])]:probe(keys,groups)
for item,want in [({'executed':' false ','status':'success'},'planned_not_executed'),({'executed':0,'status':'success'},'planned_not_executed'),({'executed':1},'declared_executed'),({'executed':True,'status':'not_run'},'state_unspecified'),({'executed':True,'status':'success'},'declared_executed'),({'executed':'unknown'},'state_unspecified'),({'status':'planned'},'planned_not_executed')]:
 got=getattr(f,'_execution_state',lambda *x:None)(item,'queries');tests.append(got==want)
 if got!=want:print(item,got)
print(sum(tests),len(tests));sys.exit(not all(tests))
