from factors import e,state,days,signals,target
import random,statistics as st,math
from collections import defaultdict
P={(r['day'],r['code']):float(r['pred']) for r in e.read('predictions.csv')}
blocks=defaultdict(list)
e.names.update(COOL='降温子组',PK='名额模型',RAND='名额随机日程')
for d in days:
    x=e.orders[d,'X']
    if state[d]['state']=='降温':e.orders[d,'COOL']=x
    if d>='2024' and x and d<=days[-3]:
        k=sum(P[d,c]>0 for c,_ in x)
        e.orders[d,'PK']=x[:k]
        blocks[d[:4],len(x)].append((d,k))
periods=[('2021','2023-12-29','X'),('2021','2023-12-29','COOL'),('2024',days[-1],'COOL'),('2024',days[-1],'PK')]
out=[];byyear=[]
for s,b,c in periods:
    for cost in ['standard','stress']:
        a,h,t,_=e.run(c,s,b,cost)
        out.append(a)
        for y in sorted({z['day'][:4] for z in h}):
            sub=[z for z in h if z['day'][:4]==y]
            exclude=sorted([z['ret'] for z in sub],reverse=True)[3:]
            byyear.append(dict(year=y,model=c,cost=cost,total_pct=100*(math.prod(1+i['ret'] for i in sub)-1),omit_best_3_pct=100*(math.prod(1+i for i in exclude)-1)))
e.write('exploratory.csv',out);e.write('year_check.csv',byyear)
rng=random.Random(20261216);rows=[]
for n in range(500):
    for _,v in blocks.items():
        ks=[k for d,k in v]
        rng.shuffle(ks)
        for (d,_),k in zip(v,ks):e.orders[d,'RAND']=e.orders[d,'X'][:k]
    a,h,t,_=e.run('RAND','2024',days[-1],'standard')
    rows.append(dict(trial=n,**{k:a[k] for k in ['total_pct','maxdd_pct','closed','exposure_pct']}))
e.write('permutations.csv',rows)
r=sorted(x['total_pct'] for x in rows)
print('Random',r[24],st.median(r),r[474],sum(i>=55.488 for i in r))
