"""Run costed portfolio and paired event tests from the frozen input slices."""
from factors import e,signals,days,idx,state,target
import random,statistics as st,math
from collections import Counter
key=lambda r:(r['day'],r['code'])
e.write('states.csv',list(state.values()))
P={key(r):float(r['pred']) for r in e.read('predictions.csv')}
T={key(r):r for r in e.read('theme.csv')}
S={(r['d'],r['c']):r for r in signals if r['d']>='2024'}
assert set(P)==set(S) and set(T)=={k for k in S if k[0]>='2026'}
names=dict(EQ='热或修复',NV='避开冷与降温',ONE='原排名第一',AI='模型排名第一',POS='模型预测大于零',TM='有题材记录',TH='同标签另有≥2只',TC='剔除泛词后≥2只',TK='同名额原排序',PK='正预测同名额原排序')
e.names.update(names)
for d in days:
    if d<'2024':continue
    x=e.orders[d,'X'];s=state[d]['state']
    m=[a for a in x if T.get((d,a[0]),{}).get('matched')=='1']
    sub=lambda field:[a for a in m if int(T[d,a[0]][field])>=2]
    pos=[a for a in x if P[d,a[0]]>0]
    orders=dict(EQ=x if s in ['热','修复'] else [],NV=x if s not in ['冷','降温'] else [],
        ONE=x[:1],AI=sorted(x,key=lambda a:-P[d,a[0]])[:1],POS=pos,PK=x[:len(pos)],
        TM=m,TH=sub('others'),TC=sub('clean_others'),TK=m[:len(sub('clean_others'))])
    for k,v in orders.items():e.orders[d,k]=v
summary=[];ledger=[];annual=[];trades=[];skips=[];paths={}
for period,models in [('2024',['X','NV','EQ','ONE','AI','PK','POS']),('2026',['X','TM','TH','TK','TC'])]:
    for model in models:
        for cost in ['standard','stress']:
            a,h,t,r=e.run(model,period,'2026-09-24',cost)
            summary.append(a)
            if cost!='standard':continue
            print(period,model,*(a[k] for k in ['closed','total_pct','maxdd_pct','exposure_pct']))
            if model=='X' and period=='2024':assert a['closed']==1706 and a['total_pct']==23.953
            paths[period,model]=[i['ret'] for i in h]
            for sink,source in [(ledger,h),(trades,t),(skips,r)]:
                sink.extend(dict(period=period,**i) for i in source)
            for y in sorted({u['day'][:4] for u in h}):
                daily=[u for u in h if u['day'].startswith(y)]
                annual.append(dict(period=period,model=model,year=y,total_pct=round(100*(math.prod(1+x['ret'] for x in daily)-1),4)))
for file,rows in [('summary',summary),('ledger',ledger),('annual',annual),('trades',trades),('skips',skips)]:e.write(file+'.csv',rows)
def interval(seq):
    rng=random.Random(20261216);n=len(seq);b=10;w=[sum(seq[i:i+b]) for i in range(n-b+1)]
    draws=sorted(sum(rng.choices(w,k=n//b))/(b*(n//b)) for _ in range(3000))
    return [round(a,4) for a in [st.mean(seq),draws[74],draws[2924]]]
pairs=[]
for p,k,c in [('2024','NV','X'),('2024','EQ','X'),('2024','AI','ONE'),('2024','POS','PK'),('2024','POS','X'),('2026','TM','X'),('2026','TH','TM'),('2026','TC','TM'),('2026','TC','TK')]:
    x,y=paths[p,k],paths[p,c];assert len(x)==len(y)
    v,l,h=interval([(a-b)*10000 for a,b in zip(x,y)])
    pairs.append(dict(period=p,model=k,control=c,days=len(x),mean_bp=v,low_bp=l,high_bp=h))
e.write('pairs.csv',pairs)
events=[];raw=[]
for (d,c),r in S.items():
    a=target(r)
    if not a:continue
    m=T.get((d,c),{})
    raw.append(dict(day=d,code=c,state=state[d]['state'],exit=a[0],net=a[1],matched=int(m.get('matched',0)),peers=int(m.get('others',0)),clean=int(m.get('clean_others',0))))
e.write('events.csv',raw)
def group(kind,name,rows,field='net',ref=None):
    for yr in ['全部','2024','2025','2026']:
        b=[r for r in rows if yr=='全部' or r['day'][:4]==yr]
        if not b:continue
        returns=[z[field] for z in b]
        events.append(dict(test=kind,group=name,year=yr,n=len(b),days=len(set(r['day'] for r in b)),field=field,
            mean_pct=round(st.mean(returns),4),median_pct=round(st.median(returns),4),win_pct=round(100*sum(u>0 for u in returns)/len(b),2),
            compare=ref or '',diff_pp=round(st.mean(z[field]-z[ref] for z in b),4) if ref else ''))
for s in ['冷','降温','中性','修复','热']:group('情绪',s,[r for r in raw if r['state']==s])
for f in ['peers','clean']:
    for b in [True,False]:group('题材',f+('≥2' if b else '<2'),[r for r in raw if r['matched'] and (r[f]>=2)==b])
ticks=[]
for t in e.read('minutes.csv'):
    if t['status']!='ok':continue
    d,c=key(t);r=S[d,c];ex,net=target(r)
    x={k:float(t[k]) for k in ['gap','ratio','p30','p31','o32','p35','o36']}
    f=(1+net/100)*x['p30']
    a=dict(day=d,code=c,entry=t['entry'],exit=ex,**x,at_open=net,at_32=(f/x['o32']-1)*100,at_36=(f/x['o36']-1)*100,
         strong=int(x['gap']>0 and x['ratio']>=1.5),up31=int(x['p31']>x['p30']),up35=int(x['p35']>x['p30']),flat30=int(t['auction_like']),sell36=t['sell36'],early='')
    if t['sell36']:
        entry=e.tape[t['entry'],c];exitbar=e.tape[t['sell_day'],c]
        a['early']=100*(entry[1]/entry[0]*float(t['sell36'])/exitbar[2]*(1-.0013)/(1+.0008)-1)
    ticks.append(a)
e.write('minutes_detail.csv',ticks)
for f,name in [('at_open','开盘'),('at_32','09:32'),('at_36','09:36')]:
    group('时点',name,ticks,f,'at_open' if f!='at_open' else None)
for k,f,name in [('strong','at_32','高开放量'),('up31','at_32','31分站上'),('up35','at_36','35分站上')]:
    for b in [1,0]:
        group('条件',name+('是' if b else '否'),[r for r in ticks if r[k]==b],f,'at_open')
        if k=='strong':group('平价首条',name+('是' if b else '否'),[r for r in ticks if r[k]==b and r['flat30']],f,'at_open')
sell=[r for r in ticks if r['early']!='']
group('卖出','原退出',sell,'at_open');group('卖出','翌日09:36',sell,'early','at_open')
e.write('groups.csv',events)
