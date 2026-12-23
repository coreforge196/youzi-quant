"""Post-close public data. Only the completed session enters a screen."""
import json, math, time, datetime as dt, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from decimal import Decimal
from youzi_quant.config import DATA
from youzi_quant.screening.universe import board_reason, risk_name

ROOT = DATA / "screener"
CN=dt.timezone(dt.timedelta(hours=8))
CUTOFF=18
def cutoff(now):
    now=now.astimezone(CN)
    return now.date()-dt.timedelta(days=int(now.hour<CUTOFF))
def get(url):
    last=None
    for delay in [0,1.5]:
        if delay:time.sleep(delay)
        try:
            req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0','Accept':'application/json,*/*'})
            with urllib.request.urlopen(req,timeout=18) as response:
                body=response.read(2_000_000)
            try:return json.loads(body)
            except UnicodeError:return json.loads(body.decode('gb18030'))
        except Exception as err:last=err
    raise RuntimeError(str(last))
def save(p,b):
    p.parent.mkdir(parents=True,exist_ok=True)
    m=p.with_suffix('.tmp');m.write_text(b,encoding='utf-8',newline='');m.replace(p)
def history(symbol,day,span,stat=0,*,detailed=False):
    first=day-dt.timedelta(days=span)
    url=f'https://q.stock.sohu.com/hisHq?code={symbol}&start={first:%Y%m%d}&end={day:%Y%m%d}&stat={stat}&order=D&period=d&rt=json'
    a=get(url)
    if not isinstance(a,list) or len(a)!=1 or a[0].get('code')!=symbol or a[0].get('status')!=0:raise ValueError('行情响应异常')
    bars={}
    for r in a[0]['hq']:
        d=dt.date.fromisoformat(r[0])
        if d>day or d<first or r[0] in bars:raise ValueError('日期越界或重复')
        close=int(Decimal(r[2])*100);pc=close-int(Decimal(r[3])*100)
        amt=float(r[8])
        if min(pc,close)<=0 or not math.isfinite(amt) or amt<0:raise ValueError('无效价格或金额')
        bars[r[0]]=[close,pc,amt]
        if detailed:
            # 搜狐未复权日线，价格以分计、成交量以手计。
            opening,low,high = [int(Decimal(r[i])*100) for i in (1,5,6)]
            volume = int(r[7])
            if not (0 < low <= min(opening,close) <= max(opening,close) <= high and volume >= 0):
                raise ValueError('日线高低价或成交量异常')
            bars[r[0]].extend([opening,high,low,volume])
    return bars
def trading(end):
    days=sorted(history('zs_000300',end,45))
    if len(days)<11 or (end-dt.date.fromisoformat(days[-1])).days>11:raise ValueError('指数交易日期不足或过旧')
    return days[-11:]
def index_sessions() -> list[str]:
    """取沪深 300 日线的交易日期，允许包含盘中正在形成的当日日线。"""
    url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh000300,day,,,10,"
    days = [row[0] for row in get(url)["data"]["sh000300"]["day"]]
    if days != sorted(set(days)) or any(dt.date.fromisoformat(d).isoformat() != d for d in days):
        raise ValueError("指数交易日期重复或顺序异常")
    return days


def pool(day, *, confirm_day=False):
    url='https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt&Pageindex=0&pagesize=500&sort=fbt:asc&date='+day.replace('-','')
    a=get(url)
    if a.get('rc')!=0 or not a.get('data'):raise ValueError('涨停池不可用 '+day)
    raw=a['data'];rows=raw['pool']
    if confirm_day and str(raw.get("qdate")) != day.replace("-", ""):
        raise ValueError("涨停池返回日期与请求不符 " + day)
    if not isinstance(rows, list) or len(rows) != raw["tc"] or (not rows and not confirm_day):
        raise ValueError("涨停池不完整 " + day)
    duplicates={x['c'] for x in rows if len({(r['n'],r['p']) for r in rows if x['c']==r['c']})>1}
    return {
        x['c']: [x['n'], x['hybk'], round(x['p']/10)]
        for x in rows if x['c'] not in duplicates
        and not board_reason(x['c']) and not risk_name(x['n'])
    }
def stock_history(c,end,*,detailed=False):
    for n,stat in [(130,0),(106,1),(155,1),(180,1),(125,1)]:
        try:
            rows=history('cn_'+c,end,n,stat,detailed=detailed)
            if rows and end.isoformat() in rows:return rows
        except Exception as error:
            if n==125:raise error
    return {}
def collect(days,base=ROOT/'cache',*,detailed=False,progress=None,extra=()):
    day=days[-1];end=dt.date.fromisoformat(day)
    directory=base/day;directory.mkdir(exist_ok=True,parents=True)
    pools={}
    for d in days[-6:-1]:
        p=directory/('pool_'+d+'.json')
        if p.exists():row=json.loads(p.read_text('utf-8'))
        else:
            row=pool(d);save(p,json.dumps(row,ensure_ascii=False));time.sleep(.35)
        if not row or row in pools.values():raise ValueError('涨停池重复或为空，请核对 '+d)
        pools[d]=row
    codes=sorted(set().union(*pools.values()))
    codes = sorted(set(codes).union(extra))
    def fetch(c):
        p=directory/(c+'.json')
        try:
            if p.exists():return c,json.loads(p.read_text('utf-8')),None
            time.sleep(.5)
            bars=stock_history(c,end,detailed=detailed)
            if day in bars:save(p,json.dumps(bars))
            else:return c,{},'缺少当日记录'
            return c,bars,None
        except Exception as err:return c,{},str(err)
    data={};errors={}
    print('date',day,'codes',len(codes),flush=True)
    with ThreadPoolExecutor(4) as pooler:
        for i,(c,r,err) in enumerate(pooler.map(fetch,codes)):
            if err:errors[c]=err
            else:data[c]=r
            if progress:progress(i+1,len(codes),len(errors))
            if (i+1)%30==0:print('fetched',i+1,'errors',len(errors),flush=True)
    return dict(days=days,pools=pools,bars=data,errors=errors)

def check_dates(days,end):
    a=get('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh000300,day,,,30,')
    recent=sorted(x[0] for x in a['data']['sh000300']['day'] if x[0]<=end.isoformat())
    if days!=recent[-11:]:raise ValueError('两个来源的交易日不一致，暂停发布')

def quote_rows(codes: list[str], timeout: int = 18) -> list[list[str]]:
    """腾讯公开快照，收盘选股仍只用它核对名称。"""
    symbols = ",".join(("sh" if code.startswith("6") else "sz") + code for code in codes)
    with urllib.request.urlopen("https://qt.gtimg.cn/q=" + symbols, timeout=timeout) as response:
        text = response.read(500000).decode("gb18030")
    return [line.strip().split("~") for line in text.split(";") if line.strip()]


def confirm(codes,day):
    """Use live quote snapshots only for identity checks. Never input intraday returns."""
    seen={}
    for offset in range(0,len(codes),40):
        subset=codes[offset:offset+40]
        for k in range(3):
            try:
                for a in quote_rows(subset):
                    if len(a)>31 and a[2] in subset and a[30][:8]>=day.replace('-',''):
                        seen[a[2]]=a[1].strip()
                break
            except Exception:time.sleep(1+k)
        time.sleep(.3)
    return seen
