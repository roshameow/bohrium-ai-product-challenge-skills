from pathlib import Path
import sys,json
p=Path(__file__).resolve().parent;sys.path.insert(0,str(p/'scripts'));import numeric_units as nu
pol=json.load(open(p/'resources/binding-policy.json'));tests=[]
for x,u,y,v in [(1,'bar',100,'kPa'),(50,'kPa',50000,'Pa'),(1,'MPa',10,'bar'),(2,'pc',6.52,'ly'),(1,'kWh',3.6,'MJ'),(3,'GW',3000,'MW'),(36,'km/h',10,'m/s'),(1,'km',1000,'m'),(1,'μm',1000,'nm')]:
 for n,want in [(y,False),(2*y,True),(0,True)]:
  t=f'{x} {u}（≈ {n} {v}）';a=nu.check_unit_pairs(t,pol);ok=bool(a)==want and (not a or abs(a[0]['recomputed']-y)<.01*y);tests.append(ok)
  if not ok:print(t)
print(sum(tests),len(tests));sys.exit(not all(tests))
