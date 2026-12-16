"""Use only 09:30 through 09:36, with the preceding 20 recorded trading days for the opening proxy."""
import sys,csv,statistics as st
from pathlib import Path
from collections import defaultdict
import duckdb
from factors import e,signals,days,idx
folder=Path(sys.argv[1])
months=['2024-06','2025-06','2026-06']
obs=[r for r in signals if r['d'][:7] in months]
con=duckdb.connect(config={'threads':3})
out=[]
for c in sorted({r['c'] for r in obs}):
    file=folder/(c+'.parquet')
    data=defaultdict(dict)
    if file.is_file():
        rows=con.execute("""select cast(timestamp as date),minute(timestamp),open,close,volume,turnover,high,low
        from read_parquet(?) where year(timestamp) between 2024 and 2026 and month(timestamp) between 4 and 7 and hour(timestamp)=9 and minute(timestamp) between 30 and 36 order by timestamp""",[str(file)]).fetchall()
        for d,m,o,p,v,amt,h,l in rows:
            data[str(d)][m]=[round(o,2),round(p,2),v,amt,round(h,2),round(l,2)]
    for r in [x for x in obs if x['c']==c]:
        k=idx[r['d']]+1;d=days[k];b=e.tape.get((d,c))
        a=dict(day=r['d'],code=c,entry=d,status='缺失',gap='',ratio='',p30='',p31='',o32='',p35='',o36='',auction_like=0,sell36="",sell_day=days[k+1])
        out.append(a)
        if not b or not b[3] or b[4] or not b[2]:a['status']='日线不可用';continue
        v=data.get(d,{})
        if not all(j in v for j in range(30,37)):continue
        prev=[data[t][30][3] for t in days[k-20:k] if t in data and 30 in data[t] and data[t][30][3]>0]
        if abs(b[0]-v[30][0])>.006:a['status']='开盘不匹配';continue
        if min(v[j][2] for j in [30,31,32,35,36])<=0:a['status']='无成交分钟';continue
        if len(prev)<15:a['status']='历史不足';continue
        floor=(round(100*b[2])*9+5)//10;cap=(round(100*b[2])*11+5)//10
        if not all(floor<round(100*v[m][0])<cap for m in (30,32,36)):a['status']='三种价格不能同时成交';continue
        ex=days[k+1];sell=data.get(ex,{}).get(36);ref=e.tape.get((ex,c))
        if sell and sell[2]>0 and ref and ref[3] and not ref[4] and ref[2]>0 and round(100*sell[0])>(round(100*ref[2])*9+5)//10:
            a["sell36"]=sell[0]
        a.update(status='ok',gap=100*(b[0]/b[2]-1),ratio=v[30][3]/st.median(prev),p30=v[30][0],p31=v[31][1],o32=v[32][0],p35=v[35][1],o36=v[36][0],auction_like=int(v[30][4]==v[30][5]))
with open(e.ROOT/'inputs'/'minutes.csv','w',encoding='utf-8-sig',newline='') as f:
    w=csv.DictWriter(f,list(out[0]));w.writeheader();w.writerows(out)
print(len(out),e.Counter(a['status'] for a in out),sum(a['auction_like'] for a in out))
