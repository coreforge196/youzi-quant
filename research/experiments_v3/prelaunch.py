"""按 docs/启动前对照.md 复算月初独立事件，只读冻结库，结果写标准输出。"""
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

import duckdb

GROUPS = ("流动性", "当天转强", "缩量蓄势", "温和突破", "均线回踩")
DATABASE = Path(__file__).resolve().parents[2] / "data" / "ashare_pit.duckdb"


def groups(bars):
    """传入截至信号日的连续 21 根，不能引用下一日。"""
    prices = [b[1] for b in bars]
    volume = [b[5] for b in bars]
    close = prices[-1]
    peak_ok = bars[-1][3] * 100 < prices[-2] * 103
    yield GROUPS[0]
    if peak_ok and close > bars[-1][2] and close*100 >= prices[-2]*101:
        yield GROUPS[1]
    if (not peak_ok or close*100 > prices[-6]*105 or close*100 > prices[0]*112
            or close*100 > min(prices[-20:])*115):
        return
    high = max(prices[:-1])
    if (max(prices[-5:])*100 <= min(prices[-5:])*106 and sum(volume[-5:])*5 <= sum(volume[-10:-5])*4
            and high*97 <= close*100 <= high*100):
        yield GROUPS[2]
    if close > high and volume[-1]*25 >= sum(volume[-6:-1])*7:
        yield GROUPS[3]
    avg = sum(prices[-20:])/20
    if avg < close <= avg*1.02 and sum(prices[-5:])/5 > avg and close < prices[-2] and volume[-1]<volume[-2]:
        yield GROUPS[4]


def executable(bar):
    return bar[6] and (bar[4]*9+5)//10 < bar[2] < (bar[4]*11+5)//10


def event(series, index, horizon):
    first = series.get(index+1)
    if not first or not executable(first) or not 100 <= first[2] <= 1000 or first[4] != series[index][1]:
        return "拒买", None
    previous = first[1]
    for offset in range(2, horizon+7):
        row = series.get(index+offset)
        if not row or row[4] != previous or not row[1]:
            return "中断", None
        previous = row[1]
        if offset >= horizon+1 and executable(row):
            return "延迟" if offset>horizon+1 else "正常", (first[2], row[2])
    return "中断", None


def performance(pair, extra):
    entry, exit_price = (p*100 for p in pair)
    cost = entry + (entry*(8+extra)+5000)//10000
    sale = exit_price - (exit_price*(13+extra)+5000)//10000
    return (sale/cost-1)*100


def run(db):
    calendar = [row[0] for row in db.execute("""
        SELECT calendar_date FROM trade_calendar WHERE is_trading_day=1
        AND calendar_date BETWEEN '2022-10-01' AND '2026-09-24' ORDER BY 1
    """).fetchall()]
    indices = {d:i for i,d in enumerate(calendar)}
    samples = defaultdict(list)
    for year in range(2023,2027):
        signals = [i for i,d in enumerate(calendar) if d.year==year and d.month!=calendar[i-1].month
                   and (year<2026 or d.month<=8)]
        rows = db.execute("""
            SELECT symbol,trade_date,close,open,high,preclose,volume,
                   tradestatus=1 AND isST=0 AND volume>0 AND trade_date-list_date>=90
                     AND (delist_date IS NULL OR trade_date<delist_date),amount
            FROM bars JOIN security_master USING(security_id)
            WHERE trade_date BETWEEN ? AND ? AND left(symbol,2) IN ('00','60')
            ORDER BY symbol,trade_date
        """, [calendar[signals[0]-20],calendar[signals[-1]+11]])
        pools = defaultdict(list)

        def process(symbol, series):
            for i in signals:
                if i not in series or not 100 <= series[i][1] <= 1000:
                    continue
                bars = [series.get(j) for j in range(i-20,i+1)]
                if any(not b or not b[6] or not b[1] for b in bars):
                    continue
                if any(a[1] != b[4] for a,b in zip(bars,bars[1:])):
                    continue
                for key in groups(bars):
                    top = pools[i,key]
                    top.append((-bars[-1][7],symbol,series))
                    top.sort(key=lambda r:r[:2])
                    del top[3:]

        last, data = None, {}
        while block := rows.fetchmany(5000):
            for code, day, close, opening, high, pc, volume, ok, amount in block:
                if last != code:
                    if last:
                        process(last,data)
                    last, data = code, {}
                data[indices[day]] = (day,round((close or 0)*100),round((opening or 0)*100),
                                      round((high or 0)*100),round((pc or 0)*100),volume,ok,amount or 0)
        process(last,data)
        for (i,key), top in pools.items():
            for _, _, series in top:
                for horizon in (1,3,5):
                    samples[key,horizon].append(event(series,i,horizon))
        print(year,len(signals),flush=True)

    for name in GROUPS:
        for horizon in (1,3,5):
            records = samples[name,horizon]
            moves = [performance(pair,0) for _,pair in records if pair]
            costs = [performance(pair,10) for _,pair in records if pair]
            counts = [sum(s==state for s,_ in records) for state in ("拒买","中断","延迟")]
            values = [mean(moves),median(moves),100*mean(x>0 for x in moves),
                      100*mean(x>=5 for x in moves),min(moves),mean(costs)] if moves else []
            print(name,horizon,len(records),*counts,len(moves),*(round(v,2) for v in values))
            if horizon == 5 and len(moves)>3:
                print("事后敏感性",name,round(max(moves),2),round(mean(sorted(moves)[:-3]),2))


if __name__ == "__main__":
    with duckdb.connect(str(DATABASE), read_only=True, config={"threads":2,"enable_external_access":False}) as db:
        run(db)
