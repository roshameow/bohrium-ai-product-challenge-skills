import sys,json
from pathlib import Path
p=Path(__file__).resolve().parent;sys.path.insert(0,str(p/'scripts'));import draft_check as dc
pol=json.load(open(p/'resources/binding-policy.json'));P=dc.P
items=[]
for i,(s,t) in enumerate([('established_fact','北站风速增加 12%。'),('established_fact','南站水位下降 12%。'),('negative_result','西站波高未观察到显著增加。'),('background_attribution','已有研究报道海冰厚度下降 20%。'),('established_fact','East turbine output increased 8%.'),('negative_result','No significant increase in northern rainfall.'),('established_fact','北站气压升高 3 hPa。')]):items.append(dict(item_id='I'+str(i),text=t,status=s,numbers=P.extract_numbers(t),claim_role='primary_result'))
ledger={'items':items};cases=[('北站风速增加 12%。',0),('北站风速下降 12%。',1),('北站风速下降 12%，而南站水位增加 12%。',2),('北站风速增加 12%，而南站水位下降 12%。',0),('北站风速下降 12%，而南站水位下降 12%。',1),('北站风速增加 12%，西站波高未观察到显著增加。',0),('北站风速增加 12%，西站波高显著增加。',1),('西站波高显著下降，但北站风速增加 12%。',1),('东区能耗下降 12%。',0),('东区能耗增加 12%。',0),('本研究显示电池效率下降 20%。',0),('本研究显示海冰厚度下降 20%。',1),('已有研究报道海冰厚度下降 20%。',0),('北站气压降低 3 hPa。',1),('北站气压升高 3 hPa。',0),('East turbine output decreased 8%.',1),('East turbine output increased 8%.',0),('Northern rainfall increased significantly.',1),('No significant increase in northern rainfall.',0),('East turbine output increased 8%, but northern rainfall increased significantly.',1),('北站风速未见增加 12%。',1),('北站风速增加 12%，但未评估维护费。',0)]
ok=0
for text,n in cases:
 f=getattr(dc,'check_direction_negation_attribution',lambda *x:[])(text,ledger,pol);actual=len(f);passed=n==actual and len({x['finding_id'] for x in f})==n and all(x['quote'] in text for x in f);ok+=passed
 if not passed:print(text,n,actual,[x['basis']['field'] for x in f])
print(ok,len(cases));sys.exit(ok!=len(cases))
