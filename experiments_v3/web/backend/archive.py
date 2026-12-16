"""将随项目冻结的研究信号与行情切片建立独立的只读查询索引。"""
from pathlib import Path
import datetime as dt
from functools import lru_cache
import duckdb

INPUTS = Path(__file__).resolve().parents[3] / "inputs"


class Archive:
    """只对原始研究 R 前三名计算后续走势，不更改原排名。"""

    def __init__(self, root: Path):
        self.path = root / "research.duckdb"
        self.market = root / "ashare_pit.duckdb"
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
def coverage(market: Path) -> dict:
    """仅在完整日线文件已发布时缓存统计。"""
    with duckdb.connect(str(market), read_only=True,
                        config={"enable_external_access":False,"threads":3}) as db:
        first, last, stocks, count = db.execute("""
            SELECT min(trade_date),max(trade_date),count(DISTINCT security_id),count(*) FROM bars
        """).fetchone()
    return dict(full=True, first=first, last=last, stocks=stocks, bars=count)


def chart(market: Path, code: str, end: dt.date) -> list:
    """只查信号日及以前的未复权行情，金额元转万元，股转手。"""
    if not market.exists():
        return []
    with duckdb.connect(str(market), read_only=True,
                        config={"enable_external_access":False,"threads":3}) as db:
        rows = db.execute("""
                SELECT trade_date,close,open,high,low,volume/100,amount/10000
                FROM bars JOIN security_master USING(security_id)
                WHERE symbol=? AND trade_date<=? AND tradestatus=1 AND volume>0
                ORDER BY trade_date DESC LIMIT 110
            """, [code, end]).fetchall()
    return list(reversed(rows))
