"""将随项目冻结的研究信号与行情切片建立独立的只读查询索引。"""
from pathlib import Path
import datetime as dt
from functools import lru_cache
import duckdb
from filelock import FileLock

from youzi_quant.config import BASELINE
from youzi_quant.repositories.increment import Increment

INPUTS = BASELINE / "inputs"


class Archive:
    """只对原始研究 R 前三名计算后续走势，不更改原排名。"""

    def __init__(self, root: Path):
        self.path = root / "research.duckdb"
        self.market = root / "ashare_pit.duckdb"
        with FileLock(root / "archive-build.lock"):
            if not self.path.exists():
                self.build()

    def build(self) -> None:
        """仅在临时库建表，关库后才发布。"""
        temp = self.path.with_suffix(".building")
        with duckdb.connect(str(temp)) as db:
            db.execute("""CREATE OR REPLACE TABLE sessions AS
                SELECT d, row_number() OVER (ORDER BY d) AS k
                FROM read_csv(?, types={'d':'DATE'})""", [str(INPUTS / "calendar.csv")])
            db.execute("""CREATE OR REPLACE TABLE tape AS
                SELECT d, c, o, p, pc, tr, st, amt FROM read_csv(?,
                    types={'c':'VARCHAR', 'd':'DATE', 'pc':'DOUBLE', 'p':'DOUBLE'})""",
                       [str(INPUTS / "tape.csv.gz")])
            db.execute("""CREATE OR REPLACE TABLE signals AS
                SELECT d, c, rank, sector, close, r*100 AS pct, r5*100 AS five
                FROM read_csv(?, types={'c':'VARCHAR','d':'DATE'}) WHERE model='R'""",
                       [str(INPUTS / "signals.csv.gz")])
            db.execute("CREATE UNIQUE INDEX signal_key ON signals(d,c)")
            # 窗口按市场日历展开，缺失任何一日都不以后一日代替。
            db.execute("""CREATE OR REPLACE TABLE outcomes AS
                WITH daily AS (
                    SELECT s.d,s.c,n,
                        CASE WHEN t.tr=1 AND t.amt>0 AND t.p>0 AND t.pc>0
                            THEN t.p/t.pc END AS ratio
                    FROM signals s JOIN sessions a ON a.d=s.d
                    CROSS JOIN range(1,6) h(n)
                    LEFT JOIN sessions b ON b.k=a.k+h.n
                    LEFT JOIN tape t ON t.d=b.d AND t.c=s.c
                )
                SELECT d,c,100*(max(ratio) FILTER (WHERE n=1)-1) AS day1,
                    CASE WHEN count(ratio) FILTER (WHERE n<=3)=3
                        THEN 100*(product(ratio) FILTER (WHERE n<=3)-1) END AS day3,
                    CASE WHEN count(ratio)=5 THEN 100*(product(ratio)-1) END AS day5
                FROM daily GROUP BY d,c""")
        temp.replace(self.path)

    def history(self, year: int | None, code: str | None) -> dict:
        with duckdb.connect(str(self.path), read_only=True) as db:
            first, last, total, days = db.execute("""
                SELECT min(d),max(d),count(*),count(DISTINCT d) FROM signals
            """).fetchone()
            rows = db.execute("""
                SELECT d,c,rank,sector,close,pct,five,day1,day3,day5
                FROM signals JOIN outcomes USING(d,c)
                WHERE year(d)=? AND (? IS NULL OR c=?)
                ORDER BY d DESC,rank
            """, [year or last.year, code, code]).fetchall()
        return dict(first=first, last=last, total=total, days=days,
                    full=self.market.exists(), rows=[
                        dict(date=d, code=c, rank=rank, sector=sector, price=p, r=r,
                             r5=five, moves=[one,three,five_days])
                        for d,c,rank,sector,p,r,five,one,three,five_days in rows])


@lru_cache(maxsize=2)
def frozen_coverage(market: Path) -> dict:
    """仅在完整日线文件已发布时缓存统计。"""
    with duckdb.connect(str(market), read_only=True,
                        config={"enable_external_access":False,"threads":3}) as db:
        first, last, stocks, count = db.execute("""
            SELECT min(trade_date),max(trade_date),count(DISTINCT security_id),count(*) FROM bars
        """).fetchone()
    return dict(full=True, first=first, last=last, stocks=stocks, bars=count)


def coverage(market: Path) -> dict:
    """快照统计缓存，增量按已发布交易日实时读取。"""
    base = frozen_coverage(market)
    statuses = Increment(market).status()
    if not statuses:
        return base
    last = base["last"]
    usable = True
    streak = 0
    ready = []
    for row in statuses:
        if row["ready"]:
            ready.append(row)
            streak += 1
            if usable or streak >= 10:
                last = dt.date.fromisoformat(row["day"])
        else:
            usable = False
            streak = 0
    return dict(base, last=last, frozen=base["last"], sessions=statuses,
                extra_bars=sum(r["received"] for r in ready),
                pending=len(statuses)-len(ready))


def forecast_days(market: Path, code: str, end: dt.date, *, with_open: bool = False) -> list:
    """保留已有查询返回的列数。"""
    return [row[:11 if with_open else 10] for row in forecast_history(market, code, end)]


def forecast_history(market: Path, code: str, end: dt.date) -> list:
    """保留 1500 日观察窗和最早 5 日复核所需的额外历史，末两列为成交额和上市日。"""
    extra = Increment(market)
    recent = []
    if extra.path.is_file():
        with extra.connect() as db:
            recent = db.execute("""
                SELECT s.day,p.close,p.pc,p.trading,p.st,p.volume,p.name,f.back_factor,p.high,p.low,p.opening,p.amount,p.listed
                FROM sessions s LEFT JOIN prices p ON p.day=s.day AND p.symbol=? AND s.ready=1
                LEFT JOIN factors f ON f.day=p.day AND f.symbol=p.symbol
                WHERE s.day<=? ORDER BY s.day DESC LIMIT 1505
            """, (code, end.isoformat())).fetchall()
    old = []
    if market.is_file() and len(recent) < 1505:
        boundary = dt.date.fromisoformat(recent[-1][0]) - dt.timedelta(days=1) if recent else end
        with duckdb.connect(str(market), read_only=True,
                            config={"enable_external_access": False, "threads": 3}) as db:
            # 旧版精简库缺高低价时仍可查询原有收盘分析，指标保留缺失。
            columns = {row[0].lower() for row in db.execute("DESCRIBE bars").fetchall()}
            master = {row[0].lower() for row in db.execute("DESCRIBE security_master").fetchall()}
            listed = "CAST(list_date AS VARCHAR)" if "list_date" in master else "NULL"
            amount = "amount" if "amount" in columns else "NULL"
            opening = "open" if "open" in columns else "NULL AS open"
            extremes = "high,low" if {"high","low"} <= columns else "NULL AS high,NULL AS low"
            old = db.execute(f"""
                WITH calendar AS (
                    SELECT calendar_date FROM trade_calendar
                    WHERE is_trading_day=1 AND calendar_date<=?
                      AND calendar_date <= (SELECT max(trade_date) FROM bars)
                    ORDER BY calendar_date DESC LIMIT 1505
                ), stock AS (
                    SELECT trade_date,close,preclose,tradestatus,isST,volume,{extremes},{opening},
                           {amount} AS turnover_cash,{listed} AS listed_day
                    FROM bars JOIN security_master USING(security_id)
                    WHERE symbol=? AND trade_date<=?
                )
                SELECT DISTINCT CAST(calendar_date AS VARCHAR),close,preclose,tradestatus,isST,volume,
                    NULL AS name,NULL AS back_factor,high,low,open,turnover_cash,listed_day
                FROM calendar LEFT JOIN stock ON calendar_date=trade_date ORDER BY 1
            """, [boundary, code, boundary]).fetchall()
    rows = (old + list(reversed(recent)))[-1505:]
    return rows


def chart(market: Path, code: str, end: dt.date) -> list:
    """只查信号日及以前的未复权行情，金额元转万元，股转手。"""
    store = Increment(market)
    days, continuous = store.window(end, 110)
    extra = store.chart(code, days[-1], days[0]) if days else []
    if not continuous or not market.exists():
        return extra
    with duckdb.connect(str(market), read_only=True,
                        config={"enable_external_access":False,"threads":3}) as db:
        rows = db.execute("""
                SELECT trade_date,close,open,high,low,volume/100,amount/10000
                FROM bars JOIN security_master USING(security_id)
                WHERE symbol=? AND trade_date<=? AND tradestatus=1 AND volume>0
                ORDER BY trade_date DESC LIMIT 110
            """, [code, end]).fetchall()
    return (list(reversed(rows)) + extra)[-110:]


def main_board(market: Path, day: dt.date) -> tuple[list[str], list, list]:
    """读取指定日的沪深主板和预热窗口，包含后来退市股票，不用当前状态过滤。"""
    if not market.is_file():
        raise LookupError("请先在系统设置下载历史日线库")
    store = Increment(market)
    days, continuous = store.window(day, 10)
    if days and days[0] != day.isoformat():
        raise ValueError("该日休市或行情尚未核验")
    if days:
        members, recent = store.board(days[-1], days[0])
        if len(days) == 10:
            return list(reversed(days)), members, recent
    if not continuous:
        raise ValueError("近 10 个交易日有未核验日期，请继续补采")
    with duckdb.connect(str(market), read_only=True,
                        config={"enable_external_access": False, "threads": 3}) as db:
        calendar = db.execute("""
            SELECT calendar_date FROM trade_calendar
            WHERE is_trading_day=1 AND calendar_date<=?
            ORDER BY calendar_date DESC LIMIT 10
        """, [day]).fetchall()
        if days:
            calendar = calendar[:10-len(days)]
            if not calendar:
                raise ValueError("缺少增量之前的历史日线")
            old = db.execute("""
                SELECT symbol, trade_date, close, preclose, amount, volume, tradestatus, isST
                FROM bars JOIN security_master USING(security_id)
                WHERE trade_date BETWEEN ? AND ? AND left(symbol,2) IN ('00','60')
            """, [calendar[-1][0], calendar[0][0]]).fetchall()
            dates = [d.isoformat() for d, in reversed(calendar)] + list(reversed(days))
            if len(dates) != 10:
                raise ValueError("历史库不足 10 个交易日，无法筛选")
            return dates, members, old + recent
        if not calendar or calendar[0][0] != day:
            raise ValueError("所选日期休市或超出历史库范围，请选择已有交易日")
        if len(calendar) < 10:
            raise ValueError("历史库不足 10 个交易日，无法筛选")
        first = calendar[-1][0]
        members = db.execute("""
            SELECT symbol, name, list_date FROM security_master
            WHERE left(symbol,2) IN ('00','60') AND list_date<=?
              AND (delist_date IS NULL OR delist_date>?)
            ORDER BY symbol
        """, [day, day]).fetchall()
        rows = db.execute("""
            SELECT symbol, trade_date, close, preclose, amount, volume, tradestatus, isST
            FROM bars JOIN security_master USING(security_id)
            WHERE trade_date BETWEEN ? AND ? AND left(symbol,2) IN ('00','60')
        """, [first, day]).fetchall()
    return [d.isoformat() for d, in reversed(calendar)], members, rows
