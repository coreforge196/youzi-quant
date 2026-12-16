"""Secondary tests and integrity checks for the archived run."""
from factors import e,state,days,idx,target,signals
import math,statistics as st
from collections import defaultdict
gaps={(r['entry'],r['code']):r for r in e.read('gaps.csv')}
tick={(r['day'],r['code']):r for r in e.read('../results/minutes_detail.csv')}
obs=[]
for r in signals:
    d,c=r['d'],r['c']
    if d<'2024':continue
    known=target(r)
    if not known:continue
    t=days[idx[d]+1];a=gaps[t,c];o,p,pc,*_=e.tape[t,c]
    assert abs(float(a['gap'])-100*(o/pc-1))<.0001
    if int(a['n'])<20:continue
    flag=float(a['gap'])>max(0,float(a['q80']))+1e-9
    close_ok=(round(pc*100)*9+5)//10<round(100*p)<(round(pc*100)*11+5)//10
    obs.append(dict(day=d,code=c,entry=t,exit=known[0],gap=a['gap'],q80=a['q80'],strong=int(flag),
        at_32=tick.get((d,c),{}).get('at_32',''),at_close=((1+known[1]/100)*o/p-1)*100 if close_ok else ''))
e.write('gap_detail.csv',obs)
B=[]
for field in ['at_32','at_close']:
    for y in ['全部','2024','2025','2026']:
        for b in [1,0]:
            rows=[v for v in obs if v['strong']==b and (y=='全部' or v['day'][:4]==y) and v[field]!='']
            if not rows:continue
            vals=[float(v[field]) for v in rows]
            B.append(dict(field=field,year=y,high=b,n=len(vals),days=len(set(x['day'] for x in rows)),mean_pct=round(st.mean(vals),4),median_pct=round(st.median(vals),4),win_pct=round(st.mean(int(v>0) for v in vals)*100,2)))
e.write('gap_check.csv',B)
print('gap',len(obs),[r for r in B if r['year']=='全部'])
cool=[];sweep=[];xtra=[]
for threshold in [.10,.15,.20]:
    e.names['COOL']='降温'
    for d in days:
        s=state[d];e.orders[d,'COOL']=e.orders[d,'X'] if .30<=s['score']<.70 and s['delta']<=-threshold else []
    for start,end in [('2021','2023-12-29'),('2024',days[-1])]:
        a,h,t,_=e.run('COOL',start,end,'standard')
        sweep.append(dict(delta=threshold,**a))
        if threshold==.15:
            cool.extend(t);xtra.extend(h)
e.write('cool_sensitivity.csv',sweep);e.write('cool_trades.csv',cool);e.write('cool_ledger.csv',xtra)
# Reconcile the simulated transactions against independently computed event-level cash flows.
S={(r['d'],r['c']):r for r in signals}
cnt=0
for t in list(e.read('../results/trades.csv'))+cool:
    d=t['signal'];c=t['code']
    out=target(S[d,c])
    assert t['entry']==days[idx[d]+1] and out[0]==t['exit'] and abs(out[1]-float(t['net_pct']))<1e-6
    cnt+=1
pred={(r['day'],r['code']):float(r['pred']) for r in e.read('predictions.csv')}
for r in e.read('../results/contributions.csv'):
    assert abs(sum(float(v) for k,v in r.items() if k not in ['day','code'])-pred[r['day'],r['code']])<1e-6
for a in e.read('../results/tree_shap.csv'):assert a['last_label']<a['year']
for a in e.read('theme.csv'):
    if a['matched']=='1':assert max(a['days'].split('|'))<a['day']
assert len(tick)==156 and len(pred)==1836
print('reconciled',cnt,'trades')
