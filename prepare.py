"""Rebuild the compact replay inputs from the public FREE_DATA_v0 DuckDB file."""
import sys, hashlib
from pathlib import Path
import numpy as np
import pandas as pd
import duckdb
ROOT=Path(__file__).resolve().parent
DIR=ROOT/'inputs'
DIR.mkdir(exist_ok=True)
path=Path(sys.argv[1])
with path.open('rb') as f:
    h=hashlib.sha256()
    for part in iter(lambda:f.read(2**20),b''): h.update(part)
assert h.hexdigest()=='95601e2f1f5b62595a80e735a52da3a64c7446ebe7f8c984e3394b96f90e4778'
db=duckdb.connect(str(path),read_only=True,config={'enable_external_access':False,'threads':3,'memory_limit':'2400MB'})
idx=db.sql("""select trade_date d,close from index_daily where baostock_code='sh.000300' and trade_date>='2020-09-01' order by 1""").df().set_index('d').close
idx.index=pd.to_datetime(idx.index)
def pull(year):
    # 4-month warm-up. Use the previous month's published industry snapshot.
    sql=f"""
    select trade_date as d, symbol as c, b.open as o, b.high as h,b.close as p,b.preclose as pc,
    b.amount/100000000 as amt, b.tradestatus as tr,b.isST as st, b.trade_date-s.list_date as age,
    i.industry as sector
    from bars b join security_master s using(security_id)
    left join industry i on i.security_id=b.security_id
      and date_trunc('month',i.snap_date)=date_trunc('month',b.trade_date)-interval 1 month
    where b.trade_date between '{year-1}-09-01' and '{year}-12-31' and left(s.symbol,2) in ('00','60')
    order by c,d"""
    x=db.sql(sql).df()
    assert not x.duplicated(['d','c']).any()
    x.d=pd.to_datetime(x.d)
    x['di']=x.d.map(pd.Series(np.arange(len(idx)),index=idx.index))
    assert x.di.notna().all()
    return x
def signals(x,y):
    c=x.c; d=x.d; S=x.sector
    ok=(x.tr==1)&(x.st==0)&(x.pc>0)&(x.p>0)&(x.amt>0)&(x.age>=90)
    # Chinese main board limit prices, in integer fen. Half up at 0.5 fen.
    pc=(x.pc*100).round()
    up=(pc*11+5)//10
    hit=(x.h*100).round()>=up
    z=ok & ((x.p*100).round()==up)
    r=(x.p/x.pc-1).where(x.tr==1,0)
    log=np.log1p(r)
    def lag(a,n=1):return a.groupby(c,sort=False).shift(n)
    def roll(a,n):return a.groupby(c,sort=False).rolling(n).sum().droplevel(0).reindex(x.index)
    r5=np.expm1(roll(log,5).fillna(0))
    r10=np.expm1(roll(log,10).fillna(0))
    prev=lag(z).eq(True)
    lbc=z.astype(int)
    for i in range(1,10):lbc+=lag(z,i).eq(True)&(lbc==i)
    zold=lag(roll(z.astype(int),5)).ge(1)
    avg=roll(x.amt,5)/5
    active=ok&(avg>=1)&(x.p>=2)&(x.di-lag(x.di,10)==10)&(roll(ok.astype(int),10)==10)
    g=[d,S]
    n=z.groupby(g).transform('sum')
    sect5=r5.where(ok).groupby(g).transform('median')
    sect_score=sect5.groupby(g).first().groupby(level=0).rank(pct=True)
    sr=pd.Series(sect_score.reindex(pd.MultiIndex.from_arrays(g)).values,index=x.index)
    broad=(r>0).where(ok).groupby(d).mean().astype(float)
    m5=r5.where(ok).groupby(d).median()
    med=r.where(prev&ok).groupby(d).median()
    fail=1-z.groupby(d).sum()/(ok&hit).groupby(d).sum().replace(0,np.nan)
    good=(med>0)&(fail<=0.4)
    panic=(broad<=0.25)&(m5.shift(1)<=-0.03)
    A=active&(d.dt.year==y)
    info=pd.DataFrame(dict(index_close=idx.reindex(broad.index),universe=ok.groupby(d).sum(),eligible=active.groupby(d).sum(),up_share=broad,m5=m5,prev_zt=med,broken=fail,good=good,panic=panic,up_count=z.groupby(d).sum()))
    info=info.loc[info.index.year==y]
    out=[]
    def choose(label,mask,fields,sector=False):
        a=pd.DataFrame(dict(c=c,d=d,sector=S,close=x.p,r=r,r5=r5,r10=r10,amount=x.amt,avg=avg,boards=lbc,n=n,sector_pct=sr)).loc[A&mask]
        a=a.sort_values(['d']+fields+['c'],ascending=[True]+[False]*len(fields)+[True])
        if sector:a=a.drop_duplicates(['d','sector'])
        a=a.groupby('d').head(3).copy()
        a['rank']=a.groupby('d').cumcount()+1
        a['model']=label
        out.append(a)
    choose('B',z,['amount'])
    choose('L',z&(n>=3),['boards','r5','amount'],True)
    choose('Z',z&(lbc==2)&(n>=2),['amount','r5'],True)
    choose('X',zold&lag(r5).ge(0.08)&r.between(-0.05,-0.01)&sr.ge(.75),['r5','amount'])
    choose('P',r.le(-.05)&r10.le(-.15),['amount'])
    choose('H',r.between(.03,.085)&r10.ge(.10)&avg.ge(10),['amount'])
    choose('R',zold&lag(r5).ge(0.08)&r.between(-0.05,-0.01),['r5','amount'])
    choose('F',z & (n>=3),['boards','r5','amount'])
    return info,pd.concat(out)
frames=[];short=[]
for year in range(2021,2027):
    df=pull(year)
    a,b=signals(df,year)
    print(year,len(a),len(b),a.universe.mean(),a.good.sum(),a.panic.sum(),flush=True)
    frames.append(a);short.append(b)
    del df
cal=pd.concat(frames)
cal.index.name='d'
cal.to_csv(DIR/'calendar.csv',float_format='%.9g')
order=pd.concat(short).sort_values(['d','model','rank'])
order.to_csv(DIR/'signals.csv.gz',index=False,float_format='%.10g')
# Small execution tape. Keep all following bars through the first sellable close
# for each name, plus the following signal day. Generate separately from selection.
calendar=cal.index
pos={v:i for i,v in enumerate(calendar)}
keys=order[['c','d']].drop_duplicates()
wanted=set((c,pos[d]+i) for c,d in keys.itertuples(index=False) for i in range(1,13))
pieces=[]
for year in range(2021,2027):
    a=pull(year)
    a=a.loc[a.d.dt.year==year,['d','c','o','p','pc','tr','st','amt']].copy()
    a['k']=a.d.map(pos)
    a['keep']=[(c,k) in wanted for c,k in zip(a.c,a.k)]
    pieces.append(a.loc[a.keep].drop(columns='keep'))
bars=pd.concat(pieces)
# Add long suspension/limit-down tails whenever no exit exists within 12 sessions.
sellable=(bars.tr==1)&(bars.amt>0)&(bars.p>0)&(bars.p*100).round().gt(((bars.pc*100).round()*np.where(bars.st==1,95,90)+50)//100)
exists=set(zip(bars.c[sellable],bars.k[sellable]))
extra=[]
for c,d in keys.itertuples(index=False):
    k=pos[d]
    if k+12>=len(calendar) or any((c,k+n) in exists for n in range(3,13)):continue
    extra.append((c,calendar[k+12]))
for c,d in extra:
    temp=db.execute("""select trade_date as d,symbol c,b.open o,b.close p,b.preclose pc,tradestatus tr,isST st,amount/100000000 amt
    from bars b join security_master using(security_id) where symbol=? and trade_date>? order by trade_date""",[c,d]).df()
    temp['k']=pd.to_datetime(temp.d).map(pos)
    bars=pd.concat([bars,temp])
bars.drop_duplicates(['d','c']).sort_values(['d','c']).to_csv(DIR/'tape.csv.gz',index=False,float_format='%.10g')
print('Done',len(order),len(bars))
