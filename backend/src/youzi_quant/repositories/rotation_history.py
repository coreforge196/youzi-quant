"""启动前实验的历史价格和新闻读取。只写训练进程临时表。"""
from contextlib import contextmanager
from pathlib import Path
import json
import math
import sqlite3
from typing import Iterator

import duckdb

from youzi_quant.repositories.pullback_history import build_universe, execution_tape, load_bars


@contextmanager
def source(root: Path, days: list[str], cutoff: str) -> Iterator[duckdb.DuckDBPyConnection]:
    """共用主板日历和时点行业口径。"""
    path = root/"ashare_pit.duckdb"
    with duckdb.connect(str(path), read_only=True, config={
        "enable_external_access": False, "threads": 2, "memory_limit": "3600MB",
        "preserve_insertion_order": False,
    }) as db:
        load_bars(db, path, historical_days(db) + days, cutoff)
        build_universe(db)
        yield db


def historical_days(db: duckdb.DuckDBPyConnection) -> list[str]:
    """从早期交易日历补足冻结训练集之前的年份，不以现存证券构造日历。"""
    return [str(r[0]) for r in db.execute("""
        SELECT calendar_date FROM trade_calendar
        WHERE is_trading_day=1 AND calendar_date BETWEEN '2010-01-01' AND '2020-12-31'
        ORDER BY calendar_date
    """).fetchall()]


def index_extension(rows: list, expected: list[str], anchor: float) -> dict[str,float]:
    """仅接纳日期、指数代码和昨收与基线连续的前缀。"""
    result = {}
    for expected_day, row in zip(expected, rows):
        day, code, close, prior = row
        price = float(close)
        if (day != expected_day or code != "sh.000001" or not math.isfinite(price)
                or price <= 0 or anchor != float(prior)):
            break
        result[day] = price / anchor
        anchor = price
    return result


def index_changes(db: duckdb.DuckDBPyConnection, root: Path, dates: list[str]) -> dict[str, float]:
    """上证指数无行情的日期保持缺失，不能以个股上涨占比代填。"""
    rows = db.execute("""
        SELECT trade_date,close/preclose,close FROM index_daily
        WHERE baostock_code='sh.000001' AND trade_date>='2024-01-01'
            AND close>0 AND preclose>0 ORDER BY trade_date
    """).fetchall()
    observed = {str(day):ratio for day,ratio,_ in rows if str(day)<=dates[-1]}
    path = root/"increment/sh000001.json"
    if rows and path.exists():
        try:
            more = json.loads(path.read_bytes())["rows"]
            last = str(rows[-1][0])
            if more[0][0:2] == [last,"sh.000001"] and float(more[0][2]) == rows[-1][2]:
                observed.update(index_extension(more[1:], [d for d in dates if d>last], rows[-1][2]))
        except (OSError, IndexError, KeyError, TypeError, ValueError):
            # 缺失周仍可按普通日历检验账户，不以别的指数填充。
            return observed
    return observed


def sectors(db: duckdb.DuckDBPyConnection) -> list[tuple]:
    """按交易日、当时行业预聚合，保留无分类个股计算全市场基准。"""
    return db.execute("""
        SELECT d,sector,count(*),sum((cents>prev)::INT),round(sum(100*(cents/prev-1)),9),snap_date
        FROM universe JOIN sessions_v2 USING(d,k)
        WHERE ok
        GROUP BY d,sector,snap_date ORDER BY d,sector
    """).fetchall()


# rolling-12 最后一个冻结日。原窗口多读一天也可能改变浮点累积顺序与树模型分裂点。
FROZEN_SETUP_END = "2026-12-17"


def setups(db: duckdb.DuckDBPyConnection) -> list[tuple]:
    """保留两个历史段的输入边界，新交易日只使用自身及前二十个交易日。"""
    rows = _setups(db, "2010-01-01", "2010-01-01", "2020-12-31")
    rows.extend(_setups(db, "2020-12-01", "2021-01-01", FROZEN_SETUP_END))
    # 以市场日历取预热起点，不能用停牌股更早的交易记录填满窗口。
    windows = db.execute("""
        SELECT lag(d, 20) OVER (ORDER BY k) AS warmup, d
        FROM sessions_v2 QUALIFY d > ? AND warmup IS NOT NULL ORDER BY d
    """, [FROZEN_SETUP_END]).fetchall()
    for warmup, day in windows:
        rows.extend(_setups(db, str(warmup), str(day), str(day)))
    return rows


def _setups(db: duckdb.DuckDBPyConnection, warmup: str, first: str, end: str) -> list[tuple]:
    """量比按过去 5 日和再前 5 日计算，不含信号日。"""
    return db.execute("""
        WITH prices AS (
            SELECT d,k,c,sector,cents,prev,h,amt,vol,lag(cents) OVER stock AS prior_close
            FROM universe
            WHERE ok AND d BETWEEN ? AND ?
            WINDOW stock AS (PARTITION BY c ORDER BY k)
        ), windows AS (
            SELECT d,k,c,sector,cents,prev,h,
                k-lag(k,20) OVER stock AS span,
                count(*) FILTER (WHERE prev=prior_close) OVER continuity AS linked,
                sum(vol) OVER recent AS volume5, sum(vol) OVER earlier AS preceding,
                min(cents) OVER recent AS support, max(cents) OVER recent AS pressure,
                avg(amt) OVER recent AS liquidity, avg(abs(100*(cents/prev-1))) OVER prior20 AS swing,
                list(cents) OVER prior20 AS prices20
            FROM prices
            WINDOW stock AS (PARTITION BY c ORDER BY k),
                continuity AS (PARTITION BY c ORDER BY k ROWS BETWEEN 19 PRECEDING AND CURRENT ROW),
                recent AS (PARTITION BY c ORDER BY k ROWS BETWEEN 5 PRECEDING AND 1 PRECEDING),
                earlier AS (PARTITION BY c ORDER BY k ROWS BETWEEN 10 PRECEDING AND 6 PRECEDING),
                prior20 AS (PARTITION BY c ORDER BY k ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING)
        )
        SELECT d,c,sector,cents,prev,h,volume5/preceding,support,pressure,liquidity/1e8,swing,prices20
        FROM windows WHERE d>=? AND span=20 AND linked=20 AND cents BETWEEN 200 AND 1000
            AND liquidity>=1e8 AND pressure*100<=support*106 AND volume5*5<=preceding*4
            AND h>=cents/100 AND round(h*100)<=pressure AND round(h*100)*100<prev*103
            AND cents>=support AND cents*100>=pressure*98
        ORDER BY d,c
    """, [warmup, end, first]).fetchall()


def quotes_for(db: duckdb.DuckDBPyConnection, keys: set[tuple[str, str]], *, hold: int = 5) -> dict:
    """只为各对照组订单的并集读取撮合行情。"""
    if not keys:
        return {}
    days, symbols = zip(*sorted(keys))
    db.execute("""
        CREATE TEMP TABLE pool AS
        SELECT k,c FROM (SELECT unnest(?)::DATE AS d,unnest(?) AS c) JOIN sessions_v2 USING(d)
    """, [list(days),list(symbols)])
    return execution_tape(db, hold=hold)


def technical_bars(db: duckdb.DuckDBPyConnection) -> Iterator[tuple]:
    """只为形态池明细读取截止信号日最近 120 个交易日，池由 quotes_for 创建。"""
    cursor = db.execute("""
        WITH needed AS (
            SELECT c,k AS signal,unnest(range(greatest(k-119,1),k+1)) AS k FROM pool
        )
        SELECT s.d, n.c, list(CASE WHEN u.tr=1 THEN [u.h,u.l,u.p,u.pc] END ORDER BY n.k)
        FROM needed n LEFT JOIN universe u USING(c,k) JOIN sessions_v2 s ON n.signal=s.k
        GROUP BY s.d,n.c ORDER BY s.d,n.c
    """)
    while rows := cursor.fetchmany(256):
        yield from rows


def articles(root: Path, last: str) -> list[dict]:
    """只读取收盘前可见的原始标题，不使用之后补齐的摘要。"""
    path = root/"lab.sqlite"
    if not path.exists():
        return []
    db = sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)
    try:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("""
            SELECT link,title,channel,published,first_seen FROM events
            WHERE published<=? AND first_seen<=? ORDER BY published DESC,link
        """, (last,last))]
    finally:
        db.close()
