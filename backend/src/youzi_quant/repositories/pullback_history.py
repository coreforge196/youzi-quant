"""从只读历史快照和连续核验增量重建当时主板候选，临时表只在训练进程中存在。"""
from pathlib import Path

import duckdb

from youzi_quant.repositories.increment import Increment


def load_bars(db: duckdb.DuckDBPyConnection, path: Path, days: list[str], cutoff: str) -> None:
    """用统一价格口径拼接历史和增量，并校验回放日历。"""
    extended = days[0] < "2021-01-01"
    first = days[0] if extended else "2020-12-01"
    db.execute("""
        CREATE TEMP TABLE raw AS
        SELECT trade_date AS d, s.symbol AS c, s.list_date AS listed,
               b.open AS o, b.high AS h, b.low AS l, b.close AS p, b.preclose AS pc,
               b.amount AS amt, b.volume AS vol, b.tradestatus AS tr, b.isST AS st
        FROM bars b JOIN security_master s USING(security_id)
        WHERE trade_date BETWEEN ? AND ? AND left(s.symbol,2) IN ('00','60')
    """, [first, cutoff])
    store = Increment(path)
    extra = [d for d in days if d > cutoff]
    if extra:
        with store.connect() as source:
            for start in range(0, len(extra), 20):
                rows = source.execute("""
                    SELECT day,symbol,listed,opening,high,low,close,pc,amount,volume,trading,st
                    FROM prices JOIN sessions USING(day) WHERE ready=1 AND day BETWEEN ? AND ?
                    AND substr(symbol,1,2) IN ('00','60') ORDER BY day,symbol
                """, (extra[start], extra[start:start+20][-1])).fetchall()
                if not rows:
                    raise ValueError("增量行情为空")
                db.execute("""
                    INSERT INTO raw SELECT unnest(?),unnest(?),unnest(?),unnest(?),
                        unnest(?),unnest(?),unnest(?),unnest(?),unnest(?),unnest(?),unnest(?),unnest(?)
                """, [list(col) for col in zip(*rows)])
    actual = db.execute("""
        SELECT d, count(*)=count(distinct c) FROM raw GROUP BY d ORDER BY d
    """).fetchall()
    if not all(unique for _, unique in actual) or [str(d) for d, _ in actual if extended or d.year >= 2021] != days:
        raise ValueError("全候选交易日缺失或股票日线重复")


def build_universe(db: duckdb.DuckDBPyConnection) -> None:
    """先计算市场及同行业全体有效股票统计，再做价格与回调过滤。"""
    db.execute("""
        CREATE TEMP TABLE sessions_v2 AS
        SELECT d, row_number() OVER (ORDER BY d) AS k, snap_date
        FROM (SELECT DISTINCT d FROM raw) t
        ASOF LEFT JOIN (SELECT DISTINCT snap_date FROM industry) i ON t.d > i.snap_date
    """)
    db.execute("""
        CREATE TEMP TABLE universe AS
        SELECT r.*, a.k, nullif(i.industry,'') AS sector,
               round(p*100)::BIGINT AS cents, round(pc*100)::BIGINT AS prev,
               tr=1 AND st=0 AND p>0 AND pc>0 AND amt>0 AND vol>0 AND d-listed>=90 AS ok
        FROM raw r JOIN sessions_v2 a USING(d)
        LEFT JOIN (
            SELECT symbol AS c, snap_date, industry
            FROM industry JOIN security_master USING(security_id)
            WHERE list_date<=snap_date AND (delist_date IS NULL OR delist_date>snap_date)
        ) i ON i.c=r.c AND i.snap_date=a.snap_date
    """)
    db.execute("DROP TABLE raw")


def _signals(db: duckdb.DuckDBPyConnection) -> None:
    """强势回调专用筛选。"""
    db.execute("""
        CREATE TEMP TABLE pool AS
        WITH changes AS (
            SELECT d,k,c,sector,p,h,l,amt/1e8 AS amount,cents,prev,
                   cents/prev AS ratio,cents=(prev*11+5)//10 AS up
            FROM universe WHERE ok
        ), breadth AS (
            SELECT d,sector, count(*) AS n, avg((ratio>1)::INT) AS share,
                   round(avg(ratio-1),12) AS gain, sum(up::INT) AS hits
            FROM changes GROUP BY d,sector
        ), market AS (
            SELECT d, sum(round(n*share))/sum(n) AS positive, sum(hits)/sum(n) AS limits
            FROM breadth GROUP BY d
        ), windows AS (
            SELECT *, k-lag(k,9) OVER stock AS span, product(ratio) OVER prior5 AS previous5,
                   sum(up::INT) OVER prior5 AS boards, product(ratio) OVER latest5 AS gain5,
                   avg(amount) OVER latest5 AS mean5
            FROM changes
            WINDOW stock AS (PARTITION BY c ORDER BY k),
                   prior5 AS (PARTITION BY c ORDER BY k ROWS BETWEEN 5 PRECEDING AND 1 PRECEDING),
                   latest5 AS (PARTITION BY c ORDER BY k ROWS BETWEEN 4 PRECEDING AND CURRENT ROW)
        )
        SELECT w.d,w.k,w.c,w.p,100*(ratio-1) AS change_pct,100*(gain5-1) AS five,
               amount,mean5,100*(previous5-1) AS prior_gain,boards,(p-l)/nullif(h-l,0) AS location,
               positive,limits,CASE WHEN n>=5 THEN share END AS sector_share,
               CASE WHEN n>=5 THEN gain END AS sector_gain
        FROM windows w JOIN market USING(d) LEFT JOIN breadth b USING(d,sector)
        WHERE w.d>='2021-01-01' AND span=9 AND cents BETWEEN 200 AND 1000
          AND 100*cents BETWEEN 95*prev AND 99*prev AND boards>=1
          AND previous5>=1.08-1e-12 AND mean5>=1
    """)


def history(path: Path, days: list[str], cutoff: str) -> tuple[list[tuple], dict]:
    """取完整信号和买入至最晚计划退出所需的逐日行情，延迟卖出不截断。"""
    with duckdb.connect(str(path), read_only=True, config={
        "enable_external_access": False, "threads": 3, "memory_limit": "1800MB",
    }) as db:
        load_bars(db, path, days, cutoff)
        build_universe(db)
        _signals(db)
        picks = db.execute("""
            SELECT * EXCLUDE(k) FROM pool ORDER BY d,five DESC,amount DESC,c
        """).fetchall()
        return picks, execution_tape(db)


def execution_tape(db: duckdb.DuckDBPyConnection, *, hold: int = 5) -> dict:
    """用当日已生成的候选表提取执行行情，不能将未来行情用于排名。"""
    if hold not in (5, 8):
        raise ValueError("撮合行情只支持五日或八日窗口")
    quotes = db.execute("""
        WITH exits AS (
            SELECT c,k,min(k) FILTER (WHERE tr=1 AND amt>0 AND p>0 AND pc>0
                AND cents>(prev*(CASE WHEN st=1 THEN 95 ELSE 90 END)+50)//100)
                OVER (PARTITION BY c ORDER BY k RANGE BETWEEN ? FOLLOWING AND UNBOUNDED FOLLOWING) AS last_k
            FROM universe WHERE c IN (SELECT c FROM pool)
        ), needed AS (
            SELECT DISTINCT c,unnest(range(k+1,coalesce(last_k,(SELECT max(k) FROM sessions_v2))+1)) AS k
            FROM exits JOIN pool USING(c,k)
        )
        SELECT d,c,o,p,pc,tr,st,amt FROM universe JOIN needed USING(c,k)
    """, [hold + 1]).fetchall()
    tape = {(str(d), c): (o or 0,p or 0,pc or 0,int(tr == 1),int(st != 0),amt or 0)
            for d,c,o,p,pc,tr,st,amt in quotes}
    return tape
