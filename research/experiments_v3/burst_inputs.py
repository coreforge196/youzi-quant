"""实验 17。按历史时点构建尚未拉升的主板股票池。"""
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


def candidates(db: duckdb.DuckDBPyConnection, topics: dict) -> dict:
    """滚动窗口只包含当日及以前数据，按时间分段控制内存。"""
    pools = {}
    last = db.execute("SELECT max(k) FROM universe").fetchone()[0]
    for start in range(21,last+1,500):
        rows = db.execute("""
            WITH valid AS (
                SELECT d,k,c,cents,prev,vol,amt,sector,h,l,o,
                       lag(cents) OVER stock AS prior_close
                FROM universe WHERE ok AND k BETWEEN ? AND ?
                WINDOW stock AS (PARTITION BY c ORDER BY k)
            ), measures AS (
                SELECT *, k-lag(k,20) OVER stock AS span,
                    count(*) FILTER (WHERE prev=prior_close) OVER recent AS links,
                    lag(cents,5) OVER stock AS p5,lag(cents,20) OVER stock AS p20,
                    max(cents) OVER prior AS peak,
                    count(*) FILTER (WHERE cents=(prev*11+5)//10) OVER recent AS caps,
                    count(*) FILTER (WHERE cents=(prev*11+5)//10) OVER short AS hot,
                    avg(vol) OVER baseline AS avgvol, avg(amt) OVER baseline AS avgamt,
                    avg(abs(cents/prev-1)) OVER recent AS swing
                FROM valid
                WINDOW stock AS (PARTITION BY c ORDER BY k),
                    recent AS (PARTITION BY c ORDER BY k ROWS BETWEEN 19 PRECEDING AND CURRENT ROW),
                    short AS (PARTITION BY c ORDER BY k ROWS BETWEEN 4 PRECEDING AND CURRENT ROW),
                    prior AS (PARTITION BY c ORDER BY k ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING),
                    baseline AS (PARTITION BY c ORDER BY k ROWS BETWEEN 5 PRECEDING AND 1 PRECEDING)
            )
            SELECT d,c,sector,cents/100,vol/avgvol AS multiple,amt/1e8,
                   100*(cents/prev-1),100*(cents/p5-1),100*(cents/p20-1),
                   100*(peak/cents-1),caps,swing*100,amt/avgamt,
                   (cents/100-l)/nullif(h-l,0),10000*(h-l)/prev,100*(cents/100/o-1)
            FROM measures WHERE k>=? AND span=20 AND links=20 AND hot=0
                AND cents BETWEEN 100 AND 1500 AND amt>=1e8 AND h>=cents/100 AND l>0 AND l<=cents/100 AND o>0
                AND cents*100>=prev*97 AND cents*100<prev*105
                AND cents*100 BETWEEN p5*95 AND p5*108 AND cents*100 BETWEEN peak*90 AND peak*100
            QUALIFY row_number() OVER (PARTITION BY k ORDER BY vol/avgvol DESC,amt DESC,c)<=12
            ORDER BY d,multiple DESC,amt DESC,c
        """,[start-20,start+499,start]).fetchall()
        for day,code,sector,price,multiple,amount,*other in rows:
            ranking = topics.get(str(day),[])
            market = ranking[0] if ranking else {}
            topic = next((t for t in ranking if t["name"] in rotation.mapped_topics(sector)),{})
            values = [price,multiple,amount,*other,market.get("breadth"),market.get("market"),
                      topic.get("excess"),topic.get("share"),topic.get("rank")]
            pools.setdefault(str(day),[]).append(dict(day=str(day),code=code,price=price,
                multiple=multiple,amount=amount,change=other[0],r5=other[1],sector=sector,
                topic=topic.get("name"),features=values))
        print("截至交易日序号",min(start+499,last),flush=True)
    return pools


def extract(root: Path) -> dict:
    """复用行业快照、交易日历、强行情评估与延迟退出行情。"""
    with (BASELINE/"inputs/calendar.csv").open(encoding="utf-8-sig") as file:
        days = [r["d"] for r in csv.DictReader(file)]
    cutoff = days[-1]
    days.extend(Increment(root/"ashare_pit.duckdb").verified_days(cutoff))
    with source.source(root,days,cutoff) as db:
        days = source.historical_days(db)+days
        topics = rotation.rotation(source.sectors(db))
        pools = candidates(db,topics)
        market = strong_weeks([d for d in days if d>="2024"],source.index_changes(db,root,days),topics)
        keys = {(d,r["code"]) for d,rows in pools.items() for r in rows}
        tape = source.quotes_for(db,keys)
    return dict(days=days,pools=pools,market=market,quotes=[[d,c,*bar] for (d,c),bar in sorted(tape.items())])


if __name__ == "__main__":
    raw = extract(DATA)
    print(raw["days"][-1],sum(map(len,raw["pools"].values())))
    with TemporaryDirectory(dir=DATA) as tmp:
        path = Path(tmp)/"burst-inputs.json"
        path.write_text(json.dumps(raw,ensure_ascii=False,allow_nan=False), encoding="utf8")
        path.replace(DATA/path.name)
