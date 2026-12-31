from pathlib import Path
import sys,math,itertools
root=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent
sys.path.insert(0,str(root/'scripts'));import sda_stats as stats
results=[]
for n in (5,13,40):
    x=list(range(n));y=[5+2*j+(j%3-1)*.25 for j in x]
    b=sum((j-sum(x)/n)*v for j,v in zip(x,y))/sum((j-sum(x)/n)**2 for j in x)
    for names in itertools.permutations(('speed','setpoint','fixed')):
        table=[[j if k=='speed' else 0.1 if k=='fixed' else 8.0 for k in names] for j in x]
        try:
            fit=stats.ols_regression(list(names),table,y)
            results.append(fit['predictors']==['speed'] and abs(fit['coefficients'][0]['coefficient']-b)<1e-6 and fit['df_residual']==n-2 and set(fit['dropped_constant_predictors'])=={'setpoint','fixed'} and (n<30 or fit['holdout']['n_test']==8))
        except (IndexError,KeyError,ZeroDivisionError):results.append(False)
for n in (3,6,11):
    x=[j*1e-16 for j in range(n)]
    for sign in (-1,1):results.append(stats.spearman(x,[sign*j for j in range(n)])['rho']==sign)
    results.append(stats.spearman([1.0]*n,x)['rho'] is None)
results.append(stats.ols_regression(['a','b'],[[i,2*i]for i in range(10)],list(range(10)))['status']=='skipped')
print(sum(results),'/',len(results));assert all(results)
