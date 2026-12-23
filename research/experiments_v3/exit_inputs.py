"""实验 16 从冻结名单重建信号价格、风险和执行行情。"""
import csv
import json
from pathlib import Path

import duckdb

from youzi_quant.config import BASELINE, DATA
from youzi_quant.repositories import rotation_history as source


def public_orders(db: duckdb.DuckDBPyConnection) -> dict:
    """同花顺社区规则的本地主板变体，缺换手率的交易日不参与。"""
    signals = db.execute("""
        WITH candidates AS (
            SELECT u.k AS signal,u.c,unnest(range(u.k-9,u.k+1)) AS k
            FROM universe u JOIN security_master m ON m.symbol=u.c
            JOIN bars b ON b.security_id=m.security_id AND b.trade_date=u.d
            WHERE u.ok AND u.d>='2017-01-01' AND u.cents BETWEEN 200 AND 1000
                AND u.cents*100>u.prev*103 AND u.cents*100<u.prev*105
                AND b.turn>3 AND b.turn<10
        ), series AS (
            SELECT n.signal,n.c,n.k,u.cents,u.prev,u.amt,
                   lag(u.cents) OVER (PARTITION BY n.c,n.signal ORDER BY n.k) AS prior_close
            FROM candidates n JOIN universe u USING(k,c) WHERE u.ok
        ), selected AS (
            SELECT signal,c,max(amt) FILTER (WHERE k=signal) AS amount
            FROM series GROUP BY signal,c
            HAVING count(*)=10 AND count(*) FILTER (WHERE prev=prior_close)=9
                AND sum(cents) FILTER (WHERE k>signal-5)*2>sum(cents)
        )
        SELECT s.d,c FROM selected JOIN sessions_v2 s ON signal=s.k
        QUALIFY row_number() OVER (PARTITION BY signal ORDER BY amount DESC,c)<=3
        ORDER BY s.d,amount DESC,c
    """).fetchall()
    orders = {}
    for day, code in signals:
        orders.setdefault(str(day),[]).append(code)
    return orders


def extract(root: Path) -> dict:
    """同一批交易行情服务各个退出对照。"""
    ema = json.loads((root/"ema-14.json").read_bytes())
    launch = json.loads((root/"launch-15.json").read_bytes())
    inputs = json.loads((root/"launch-15-inputs.json").read_bytes())
    days = inputs["days"]
    if ema["end"] != days[-1] or launch["end"] != days[-1]:
        raise ValueError("请对齐离线实验的核验日")
    with (BASELINE/"inputs/calendar.csv").open(encoding="utf-8-sig") as file:
        cutoff = list(csv.DictReader(file))[-1]["d"]
    with source.source(root,[d for d in days if d>="2021"],cutoff) as db:
        groups = dict(joint=ema["orders"]["joint"],probe=ema["orders"]["joint_probe"],
                      flow=launch["orders"]["flow"],public=public_orders(db))
        keys = {(d,c) for group in groups.values() for d, codes in group.items() for c in codes}
        print("待核对信号",len(keys),flush=True)
        tape = source.quotes_for(db,keys,hold=8)
        bars = db.execute("""
            WITH needed AS (
                SELECT c,k AS anchor,unnest(range(k-19,k+1)) AS k FROM pool
            )
            SELECT s.d,n.c,max(u.p) FILTER (WHERE n.k=anchor),
                   avg(abs(100*(u.cents/u.prev-1))) FILTER (WHERE u.ok),count(*) FILTER (WHERE u.ok)
            FROM needed n JOIN universe u USING(k,c) JOIN sessions_v2 s ON s.k=n.anchor
            GROUP BY s.d,n.c ORDER BY s.d,n.c
        """).fetchall()
    lookup = {}
    for d,code,price,swing,count in bars:
        topics = inputs["topics"][str(d)]
        lookup[str(d),code] = dict(day=str(d),code=code,price=price,
                                    risk=max(3.,min(6.,2.5*swing)) if count==20 else None,
                                    breadth=topics[0]["breadth"] if topics else None)
    orders = {key:{d:[lookup[d,c] for c in codes] for d,codes in group.items()}
              for key,group in groups.items()}
    if any(r["risk"] is None for k,g in orders.items() if k!="public" for rows in g.values() for r in rows):
        raise ValueError("模型候选缺少连续风险窗口")
    return dict(days=days,cutoff=cutoff,orders=orders,market=inputs["market"],
                quotes=[[d,c,*bar] for (d,c),bar in sorted(tape.items())])


if __name__ == "__main__":
    data = extract(DATA)
    (DATA/"exit-16-inputs.json").write_text(json.dumps(data,allow_nan=False), encoding="utf8")
