from pathlib import Path
import sys,math
p=Path(__file__).resolve().parent;sys.path.insert(0,str(p/'scripts'));import sda_stats as st,sda_analysis as sa
checks=[]
def ck(k,v):
 checks.append(bool(v))
 if not v:print(k)
for a,b in [([4,5,6],[1,2,3]),([3,3,4],[2,3,3]),([5,6,9],[2,4,8,10]),([1,2,2],[1,2,2]),([1,5,7],[2,3,6]),([4,9],[4,5,9])]:
 for x,y in [(a,b),(b,a)]:
  r=st.mann_whitney_u(x,y);expected=sum((i>j)-(i<j)for i in x for j in y)/(len(x)*len(y))
  ck('rank direction',math.isclose(r['rank_biserial'],expected,abs_tol=1e-6))
  if expected==0:ck('centered',r['p_value']==1)
for g in [[[3,3],[3,3],[3,3]],[[2]*6]*3]:
 try:r=st.kruskal_wallis(g);ok=r['p_value'] is None and bool(r.get('note'))
 except ZeroDivisionError:ok=False
 ck('degenerate',ok)
for xs in [[2,3,4,5,6,7,8,19],[2,2,3,5,6,7,9,9],[0,1,1,2,3,6,8,10,13,34]]:
 m=sum(xs)/len(xs);z=[v-m for v in xs];v=sum(t*t for t in z)/len(z);s=sum((t/math.sqrt(v))**3 for t in z)/len(z);e=sum((t/math.sqrt(v))**4 for t in z)/len(z)-3;j=len(z)*(s*s+e*e/4)/6;r=st.jarque_bera(xs);ck('jb',abs(r['statistic']-j)<1e-5);ck('jb_p',abs(r['p_value']-math.exp(-j/2))<1e-5)
a=st.correlation_matrix(['x','y'],{'x':[1,2,3,None,5],'y':[1,None,3,4,None]});ck('pair counts',a['matrix_n']==[[4,2],[2,3]])
for labels in [['A']*4+['B']*4,[1]*4+[2]*4]:
 a=sa.analyze_group_comparisons([],{'v':[9,9,7,8,3,4,5,6]},['v'],'label',{'label':labels})['by_numeric']['v'];ck('labels',a['n_rows_used']==8);ck('direction in primary result',(a.get('effect_sizes',{}).get('rank_biserial') or 0)>0 and a.get('group_order')==sorted(set(map(str,labels))))
print(sum(checks),len(checks));sys.exit(not all(checks))
