"""实验 15 只读日线取样。行业比较涵盖当日所有有效同行。"""
from collections import defaultdict
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from youzi_quant.config import BASELINE, DATA
from youzi_quant.repositories import rotation_history as source
from youzi_quant.repositories.increment import Increment
from youzi_quant.services import rotation
from youzi_quant.services.daily_target import strong_weeks


def context(db: duckdb.DuckDBPyConnection, lookup: dict) -> None:
    """只读信号日及此前的量价，百分位为严格低于个股的同业占比。"""
    series = db.execute("""
        WITH windows AS (
            SELECT c,k AS anchor,unnest(range(k-9,k+1)) AS k FROM pool
        )
        SELECT s.d,w.c,list([u.h,u.l,u.p,u.pc,u.vol,u.amt] ORDER BY w.k)
        FROM windows w JOIN universe u USING(c,k)
        JOIN sessions_v2 s ON s.k=w.anchor
        GROUP BY s.d,w.c
    """).fetchall()
    for day, code, bars in series:
        item = lookup[str(day), code]
        item["flow"] = compression(bars)
        item["peers_all"] = [None]*5
    peers = db.execute("""
        WITH target AS (
            SELECT k,c,sector,cents/prev AS relative,amt FROM universe JOIN pool USING(c,k)
        )
        SELECT s.d,t.c,count(*),sum((u.cents/u.prev<t.relative)::INT),
               sum((u.amt<t.amt)::INT),round(avg(100*(u.cents/u.prev-1)),8),
               sum((u.cents>u.prev)::INT)
        FROM target t JOIN universe u ON u.sector=t.sector AND u.k=t.k
        JOIN sessions_v2 s ON s.k=t.k
        WHERE u.ok GROUP BY s.d,t.c HAVING count(*)>=5 ORDER BY s.d,t.c
    """).fetchall()
    for day, code, count, strength, volume, mean, up in peers:
        item = lookup[str(day),code]
        item["peers_all"] = [strength/(count-1), volume/(count-1), mean,
                             up/count, item["change"]-mean]


def compression(bars: list) -> list[float | None]:
    """成交额分布与振幅均为代理变量。无振幅时相应因子留空。"""
    if len(bars) != 10 or any(not b[0] or not b[1] or not 0 < b[1] <= b[2] <= b[0] for b in bars):
        return [None]*5
    swings = [(h-l)/pc for h,l,_,pc,_,_ in bars]
    recent = bars[-5:]
    high, low, close, _, volume, _ = bars[-1]
    return [
        sum(swings[5:])/sum(swings[:5]) if sum(swings[:5]) else None,
        sum(b[5] for b in recent if b[2]>b[3])/sum(b[5] for b in recent),
        5*volume/sum(b[4] for b in bars[-6:-1]),
        (close-low)/(high-low) if high>low else None,
        100*(close/bars[-6][2]-1),
    ]


def extract(root: Path) -> dict:
    """复用原形态池、行业快照和收盘判断，另取最长八日的执行行情。"""
    with (BASELINE/"inputs/calendar.csv").open(encoding="utf-8-sig") as file:
        days = [row["d"] for row in csv.DictReader(file)]
    last = days[-1]
    days.extend(Increment(root/"ashare_pit.duckdb").verified_days(last))
    pools = defaultdict(list)
    with source.source(root, days, last) as db:
        days = source.historical_days(db) + days
        topics = rotation.rotation(source.sectors(db))
        market = strong_weeks([d for d in days if d>="2024"], source.index_changes(db,root,days),topics)
        print("载入行业与交易日", days[-1], flush=True)
        for entry in source.setups(db):
            row = rotation.shape(entry)
            if row:
                pools[row["day"]].append(row)
        for day in days:
            pools[day], _, _ = rotation.rank_day(pools[day],topics.get(day,[]),{})
        lookup = {(d,r["code"]):r for d,rows in pools.items() for r in rows}
        print("启动前候选", len(lookup), flush=True)
        tape = source.quotes_for(db,set(lookup),hold=8)
        context(db,lookup)
    return dict(days=days,pools=pools,topics=topics,market=market,
                quotes=[[d,c,*bar] for (d,c),bar in sorted(tape.items())])


def save_inputs(root: Path, raw: dict) -> None:
    """保留同一信号日的行业与市场背景，供冻结名单回放复用。"""
    path = root/"launch-15-inputs.json"
    with TemporaryDirectory(dir=root) as tmp:
        target = Path(tmp)/path.name
        target.write_text(json.dumps(raw, ensure_ascii=False, allow_nan=False),encoding="utf8")
        target.replace(path)


if __name__ == "__main__":
    save_inputs(DATA, extract(DATA))
