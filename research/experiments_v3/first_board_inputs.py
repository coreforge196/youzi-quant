"""实验 18。首板日和首板前的可见信息与事后延续路径分别存放。"""
from collections import defaultdict
import csv
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from youzi_quant.config import DATA, BASELINE
from youzi_quant.repositories import rotation_history as history
from youzi_quant.repositories.increment import Increment
from youzi_quant.services.technicals import indicators

EXAMPLES = {"600719":"大连热电", "002467":"二六三", "002086":"东方海洋",
            "002724":"海洋王", "600376":"首开股份"}


def features(bars: list[tuple]) -> dict:
    """前序指标只算到首板前，量比基数不含首板。"""
    current = bars[-1]
    _, _, price, pc, vol, opening = current
    past = bars[:-1]
    technical = indicators([b[:4] if b else None for b in past])
    out = dict(gap=100*(opening/pc-1), spread=100*(current[0]-current[1])/pc,
               flat=int(current[0] == current[1]), price=price)
    if technical:
        out.update(k=technical["k"], d=technical["d"], j=technical["j"],
                   j_change=technical["j_delta"], macd=technical["macd"]/pc*100,
                   macd_change=technical["macd_delta"]/pc*100)
    clean = []
    last = pc
    for bar in reversed(past):
        if not bar or round(bar[2]*100) != round(last*100):
            break
        clean.append(bar)
        last = bar[3]
    if len(clean) >= 5:
        recent = sum(b[4] for b in clean[:5])
        out.update(multiple=vol*5/recent, r5=100*(pc/clean[4][3]-1),
                   ma5=100*(5*pc/sum(b[2] for b in clean[:5])-1))
        if len(clean) >= 10:
            out["dry"] = recent/sum(b[4] for b in clean[5:10])
    if len(clean) >= 20:
        out.update(peak=100*(price/max(b[2] for b in clean[:20])-1),
                   ma20=100*(20*pc/sum(b[2] for b in clean[:20])-1))
    return out


def extract(root: Path) -> dict:
    with (BASELINE/"inputs/calendar.csv").open(encoding="utf-8-sig") as file:
        days = [r["d"] for r in csv.DictReader(file)]
    cutoff = days[-1]
    days.extend(Increment(root/"ashare_pit.duckdb").verified_days(cutoff))
    with history.source(root, days, cutoff) as db:
        days = history.historical_days(db)+days
        print("主板行情就绪", days[-1], flush=True)
        db.execute("""
            CREATE TEMP TABLE caps18 AS
            SELECT d,k,c,sector,cents,prev,amt,vol FROM universe
            WHERE ok AND cents=(prev*11+5)//10 AND round(h*100)=cents AND l>0 AND o>0
        """)
        rows = db.execute("""
            WITH strength AS (
                SELECT *, count(*) OVER (PARTITION BY k) AS market,
                       count(*) OVER (PARTITION BY k,sector) AS peers
                FROM caps18
            )
            SELECT a.d,a.k,a.c,a.sector,a.amt/1e8,a.market,a.peers
            FROM strength a JOIN universe b ON a.k=b.k+1 AND a.c=b.c
            WHERE b.ok AND b.cents=a.prev AND b.cents<(b.prev*11+5)//10
              AND (a.c IN (SELECT unnest(?)) OR (a.cents BETWEEN 100 AND 1000 AND a.amt>=1e8))
            ORDER BY a.d, a.c
        """, [list(EXAMPLES)]).fetchall()
        cases = defaultdict(list)
        by_stock = defaultdict(dict)
        for day, k, code, sector, amount, market, peers in rows:
            by_stock[code][k] = dict(day=str(day), code=code, sector=sector, amount=amount,
                                     market=market, peers=peers-1 if sector else None)
        print("首板", len(rows), flush=True)
        # 流式按证券提取，上市或停牌缺口用空位置保留，不向前填充。
        stocks = sorted(by_stock)
        for start in range(0, len(stocks), 300):
            batch = stocks[start:start+300]
            bars = defaultdict(dict)
            for code,k,h,l,p,pc,vol,o in db.execute("""
                SELECT c,k,h,l,p,pc,vol,o FROM universe
                WHERE ok AND h>=p AND l>0 AND l<=p AND o>0 AND c IN (SELECT unnest(?))
            """, [batch]).fetchall():
                bars[code][k] = (h,l,p,pc,vol,o)
            for code in batch:
                series = bars[code]
                for k, row in by_stock[code].items():
                    sequence = [series.get(i) for i in range(k-120,k+1)]
                    row.update(features(sequence))
                    if code in EXAMPLES:
                        streak = 1
                        while is_board(series.get(k+streak), series[k+streak-1][2]) is True:
                            streak += 1
                        cases[code].append(dict(row, streak=streak, end=days[k+streak-2],
                                                hit=is_board(series.get(k+1), row["price"]),
                                                previous=days[k-2]))
            print("完成证券", start+len(batch), flush=True)
        pool = [row for code in stocks if code not in EXAMPLES for row in by_stock[code].values()
                if row.get("multiple") is not None]
        keys = {(r["day"], r["code"]) for r in pool}
        tape = history.quotes_for(db, keys)
        return dict(days=days, pool=pool, cases=cases, quotes=[[d,c,*bar] for (d,c),bar in sorted(tape.items())])


def is_board(bar: tuple | None, previous: float) -> bool | None:
    if not bar or round(bar[3]*100) != round(previous*100):
        return None
    return round(bar[2]*100) == (round(previous*100)*11+5)//10


if __name__ == "__main__":
    raw = extract(DATA)
    with TemporaryDirectory(dir=DATA) as tmp:
        target = Path(tmp)/"first-board-inputs.json.gz"
        target.write_bytes(gzip.compress(json.dumps(raw, ensure_ascii=False, allow_nan=False).encode(), 2))
        target.replace(DATA/target.name)
