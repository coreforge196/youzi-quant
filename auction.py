"""Optional historical auction adapter. No login or network is needed for the main results."""
import os,sys,csv,statistics as st,time
from factors import e,days,idx
def collect(rows):
    import tushare as ts
    pro=ts.pro_api(os.environ['TUSHARE_TOKEN'])
    cache=e.ROOT/'auction_cache';cache.mkdir(exist_ok=True)
    files=[]
    for d in sorted({d for r in rows for d in days[idx[r['entry']]-20:idx[r['entry']]+1]}):
        day=d.replace('-','');file=cache/(day+'.csv')
        if not file.exists():
            df=pro.stk_auction_o(trade_date=day,fields='ts_code,trade_date,close,amount')
            if df is None or not 0<len(df)<10000:raise ValueError('check data permissions or truncation '+day)
            df.to_csv(file,index=False);time.sleep(1.2)
        files.append(file)
    return files
def readfiles(files):
    result={}
    for file in files:
        with open(file,encoding='utf-8-sig') as f:
            for a in csv.DictReader(f):
                c=a['ts_code'].split('.')[0];d=a['trade_date'].replace('-','')
                k=c,d[:4]+'-'+d[4:6]+'-'+d[6:]
                pair=float(a['close'] or 0),float(a['amount'] or 0)
                if k in result and result[k]!=pair:raise ValueError('conflicting records '+str(k))
                result[k]=pair
    return result
def compare(rows,records):
    out=[]
    for r in rows:
        c,t=r['code'],r['entry'];i=idx[t]
        p,amt=records.get((c,t),(0,0))
        base=[records.get((c,d),(0,0))[1] for d in days[i-20:i]]
        base=[v for v in base if v>0]
        ok=amt>0 and abs(p-float(r['p30']))<.005 and len(base)>=15
        ratio=amt/st.median(base) if ok else ''
        out.append(dict(day=r['day'],code=c,entry=t,valid=int(ok),prior=len(base),price=p,amount=amt,ratio=ratio,
            strong=int(float(r['gap'])>0 and ratio>=1.5) if ok else '',net32=r['at_32'] if ok else ''))
    return out
if __name__=='__main__':
    if len(sys.argv)<2:raise SystemExit('python auction.py data.csv  OR  python auction.py --fetch')
    rows=list(e.read('../results/minutes_detail.csv'))
    files=collect(rows) if sys.argv[1]=='--fetch' else sys.argv[1:]
    out=compare(rows,readfiles(files));e.write('auction_matched.csv',out)
    for v in [0,1]:
        values=[float(r['net32']) for r in out if r['strong']==v]
        print('strong',v,'n',len(values),'net_pct',st.mean(values) if values else 'NA')
