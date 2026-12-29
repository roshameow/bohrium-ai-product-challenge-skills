import sys,json
from pathlib import Path
p=Path(__file__).resolve().parent;sys.path.insert(0,str(p/'scripts'));import deck_common as dc
policy=json.load(open(p/'resources/deck-policy.json'));checks=[]
for number in ['5.4%','−3.23%','7.152e-4','250.54','-0.763%','3.1×10⁻⁵','12,432.18','18.95％']:
 text='仪器读数为'+number+'，仍须核对校准结果。';a=text.index(number);b=a+len(number);clip=getattr(dc,'clip_text',lambda s,n:s[:n]);safe=True
 for n in range(a+1,b):
  s=clip(text,n);safe &= len(s)<=a and text.startswith(s)
 checks.append(safe);checks.append(all(number in dc.slice_at(text,i,policy)for i in range(a,b)))
 if not safe:print('unsafe cut',number)
for sentence,flag in [('残差为 5.4%，满足 5% 以下的通过标准。',True),('残差为 4.4%，满足 5% 以下的通过标准。',False),('效率 95%，满足不低于 96% 的标准。',True),('效率 96%，满足不低于 96% 的标准。',False),('误差 5%，满足低于 5% 的标准。',True),('误差 5%，满足不超过 5% 的标准。',False),('误差 3%，不满足低于 5% 的标准。',True),('误差 7%，不满足低于 5% 的标准。',False),('误差 7%，样本占比低于 5%。',False),('误差 7%，满足低于 5 ms 的标准。',False)]:
 got=bool(getattr(dc,'threshold_conflicts',lambda x:[])(sentence));checks.append(got==flag)
 if got!=flag:print('threshold',sentence)
print(sum(checks),len(checks));sys.exit(not all(checks))
