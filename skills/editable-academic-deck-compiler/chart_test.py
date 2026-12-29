from pathlib import Path
import sys
p=Path(__file__).resolve().parent;sys.path.insert(0,str(p/'scripts'));import figures as f
checks=[]
def check(header,rows,expected):
 c=f.chart_from_table(dict(rows=[header]+rows,scope='engineering',units=['t1']))
 value={s['name']:s['values']for s in c['series']} if c else {}
 ok=value==expected and (not c or all(len(v)==len(c['categories']) for v in value.values()));checks.append(ok)
 if not ok:print(header,value)
check(['instrument','passed','total','rate'],[['A','1','2','50'],['B','3','4','75']],{'rate':[50,75]})
check(['station','wind'],[['A','4'],['B','NA'],['C','8']],{})
check(['station','wind','pressure'],[['A','4','60'],['B','','62'],['C','8','66']],{'pressure':[60,62,66]})
check(['station','wind'],[['A','4'],['B','0'],['C','8']],{'wind':[4,0,8]})
check(['site','wind'],[['A','1,2'],['B','8']],{})
check(['site','wind'],[['A','1,200'],['B','800']],{'wind':[1200,800]})
check(['site','wind'],[['A','−3.2'],['B','8']],{'wind':[-3.2,8]})
check(['site','wind','pressure'],[['A','2','60'],['B','4','62']],{'wind':[2,4],'pressure':[60,62]})
print(sum(checks),len(checks));sys.exit(not all(checks))
