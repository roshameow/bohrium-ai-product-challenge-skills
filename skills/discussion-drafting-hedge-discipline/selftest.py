from pathlib import Path
import json,sys,tempfile
p=Path(__file__).resolve().parent;sys.path.insert(0,str(p/'scripts'));import materials_ledger as ml, draft_check as dc
pol=ml.load_policy(p);checks=[]
def ck(k,x):
 checks.append(bool(x))
 if not x:print(k)
with tempfile.TemporaryDirectory() as w:
 root=Path(w);case=root/'case.json';case.write_text(json.dumps({'case_id':'sensor','materials':['log.json']}));f=root/'log.json'
 for tag in pol['statuses']:
  f.write_text(json.dumps({'data/A~B':[{'text':'在北站测得的平均温度上升。','status':tag}]}));a=ml.build(case,pol,[]);ck(tag,len(a['items'])==1 and a['items'][0]['status']==tag and a['items'][0]['status_source']=='declared' and a['items'][0]['locator']=='log.json#/data~1A~0B/0/text')
 for tag,expected in [('待核实问题','unresolved_question'),('真实限制','limitation'),('未来建议','future_proposal'),('阴性结果','negative_result')]:
  f.write_text(json.dumps([{'text':'风速增加','来源状态':tag}]));a=ml.build(case,pol,[]);ck(tag,len(a['items'])==1 and a['items'][0]['status']==expected)
 f.write_text(json.dumps([{'status':'未来建议','text':'北站完成了仪器校准（已确立事实）'}]));a=ml.build(case,pol,[]);ck('inconsistent',a['items'][0]['status']=='unresolved_question' and a['notes'])
 f.write_text(json.dumps([{'text':'北站温度传感器校准后均值上升。','status':'future_proposal'}]));a=ml.build(case,pol,[])
 for s,want in [('北站温度传感器校准后均值上升的验证已完成。',True),('后续拟验证北站温度传感器校准后均值上升。',False)]:
  out=dc.check(s,a,pol,'sensor',[0,700]);ck(s,bool(out['counts'].get('proposal_as_completed'))==want)
for ci,claim,want in [('−0.04–0.22','不跨零',True),('−0.04–0.22','包含零',False),('−0.35–−0.07','包含零',True),('−0.35–−0.07','不跨零',False),('0.00–0.11','不包含零',True),('0.00–0.11','包含零',False),('0.01–0.02','跨零',True),('0.4至0.8','不包含零',False),('0.15–0.11','不跨零',True)]:
 s=f'指向偏差（95% CI {ci}），该区间{claim}。';out=dc.check(s,{},pol,'read',[0,700]);ck(s,bool(out['counts'].get('interval_interpretation'))==want)
for claim,want in [('两站区间均不跨零',True),('两站区间均包含零',True),('两站点估计方向不同',False)]:
 s=f'甲站（95% CI −0.3–−0.2），乙站（95% CI −0.2–0.3），{claim}。';out=dc.check(s,{},pol,'read',[0,700]);ck(s,bool(out['counts'].get('interval_interpretation'))==want)
print(sum(checks),len(checks));sys.exit(not all(checks))
