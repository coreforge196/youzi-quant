"""Reproduce the portfolio tests from inputs/ with Python 3.9+, no network."""
import csv, gzip, math, statistics as st, random
from pathlib import Path
from collections import defaultdict,Counter
ROOT=Path(__file__).resolve().parent
OUT=ROOT/'results'
OUT.mkdir(exist_ok=True)
def read(name):
    path=ROOT/'inputs'/name
    with (gzip.open if name.endswith('.gz') else open)(path,'rt',encoding='utf-8-sig') as f:
        yield from csv.DictReader(f)
def write(name,rows):
    with (OUT/name).open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
cal=list(read('calendar.csv'))
names=dict(B='涨停成交额对照',F='行业热股不去重',L='行业前排接力',Z='二板与同行响应',R='强势回调对照',X='强行业回调',P='连续走弱再急跌对照',Y='市场恐慌后急跌',N='情绪过滤前排',D='前排亏损后暂停',H='大成交额趋势',M='强弱分支切换')
orders=defaultdict(list)
for r in read('signals.csv.gz'):
    orders[r['d'],r['model']].append((r['c'],float(r['close'])))
tape={}
for r in read('tape.csv.gz'):
    tape[r['d'],r['c']]=(float(r['o'] or 0),float(r['p'] or 0),float(r['pc'] or 0),int(r['tr']),int(r['st']),float(r['amt'] or 0))
def branch(x,a):
    good=a['good']=='True'; panic=a['panic']=='True'
    if x=='D':return 'L'
    if x=='N':return 'L' if good else '-'
    if x=='Y':return 'P' if panic else '-'
    if x=='M':return 'P' if panic else ('L' if good else '-')
    return x

def run(code,start,end,cost,exit_days=1):
    days=[a for a in cal if start<=a['d']<=end]
    cash=nav=peak=1_000_000.
    positions={};trades=[];reject=[];daily=[]
    cnt=Counter();pause=0
    buy,sell={'standard':(.0008,.0013),'stress':(.0018,.0023),'zero':(0,0)}[cost]
    for i,row in enumerate(days):
        d=row['d'];base=nav
        if i and i+exit_days<len(days):
            sig=days[i-1]
            label=branch(code,sig)
            for c,cp in orders[sig['d'],label]:
                def skip(reason):
                    cnt[reason]+=1
                    reject.append(dict(model=code,signal=sig['d'],entry=d,code=c,reason=reason))
                if pause>0:skip('冷静期');continue
                if c in positions:skip('尚在持有');continue
                b=tape.get((d,c))
                if not b or not b[3] or min(b[0],b[2],b[5])<=0:skip('无可用开盘');continue
                o,p,pc,tr,risk,amt=b
                if risk:skip('转ST');continue
                # Only opening price is used for entry. Daily volume is a validity check.
                if round(100*o)>=(round(100*pc)*11+5)//10:skip('涨停开盘');continue
                if round(100*o)<=(round(100*pc)*9+5)//10:skip('跌停开盘');continue
                cap=min(cash,base/6)
                shares=100*int(cap/(100*cp*1.1*(1+buy)))
                paid=shares*o*(1+buy)
                if shares==0 or paid>cash:skip('现金或整手不足');continue
                cash-=paid
                positions[c]=dict(signal=sig['d'],entry=d,k=i,qty=shares,paid=paid,value=o*shares,
                                  op=o,adjust=0,delayed=0,via=label)
        if pause:pause-=1
        gross=0
        for c,a in list(positions.items()):
            b=tape.get((d,c))
            # A truncated price tape must never silently value a position indefinitely.
            if not b:raise ValueError(f"Missing valuation: {d} {c}")
            valid=b and b[3] and min(b[1],b[2],b[5])>0
            if valid:
                o,p,pc,tr,risk,amt=b
                if i==a['k']:a['value']=a['qty']*p
                else:
                    if abs(a['last']-pc)>.005:a['adjust']+=1
                    a['value']*=p/pc
                a['last']=p
            gross+=a['value']
            if i<a['k']+exit_days:continue
            # Conservatively defer all closes at the applicable estimated floor.
            if not valid or round(100*p)<=(round(100*pc)*(95 if risk else 90)+50)//100:
                a['delayed']+=1
                continue
            pay=a['value']*(1-sell)
            cash+=pay
            trades.append(dict(model=code,via=a['via'],signal=a['signal'],code=c,entry=a['entry'],exit=d,
                               open=a['op'],close=p,shares=a['qty'],paid=round(a['paid'],2),
                               proceeds=round(pay,2),net_pct=round(100*(pay/a['paid']-1),6),
                               pnl=round(pay-a['paid'],2),delay=a['delayed'],adjust=a['adjust']))
            del positions[c]
        nav=cash+sum(a['value'] for a in positions.values())
        assert cash>=-0.0001 and nav>0
        peak=max(peak,nav)
        if code=='D' and nav/base-1<=-.02:pause=2
        daily.append(dict(model=code,day=d,nav=nav/1e6,ret=nav/base-1,dd=nav/peak-1,
                          gross=gross/base,dayend=len(positions)))
    pnl=[r['net_pct'] for r in trades]
    ret=[r['ret'] for r in daily]
    assert abs(nav-1e6-sum(r['pnl'] for r in trades)-sum(a['value']-a['paid'] for a in positions.values()))<len(trades)*.011+.01
    summary=dict(model=code,name=names[code],start=days[0]['d'],end=days[-1]['d'],cost=cost,hold=exit_days,
        days=len(days),closed=len(pnl),open_end=len(positions),end_value_pct=round(100*(nav-cash)/nav,3),
        skipped=len(reject),gap_up=cnt['涨停开盘'],delayed=sum(r['delay']>0 for r in trades),
        win_pct=round(100*sum(t>0 for t in pnl)/max(len(pnl),1),2),mean_trade_pct=round(st.mean(pnl),3) if pnl else '',
        total_pct=round(100*(nav/1e6-1),3),annual_pct=round(100*((nav/1e6)**(242/len(days))-1),3),
        maxdd_pct=round(100*min(r['dd'] for r in daily),3),exposure_pct=round(100*st.mean(r['gross'] for r in daily),2),
        sharpe=round(st.mean(ret)*math.sqrt(242)/st.stdev(ret),3) if st.stdev(ret)>0 else 0)
    return summary,daily,trades,reject

