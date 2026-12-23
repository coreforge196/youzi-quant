"""与只读历史快照隔离的日线增量库。按交易日原子提交。"""
from contextlib import contextmanager
import datetime as dt
import json
from pathlib import Path
import sqlite3
from typing import Iterator


def active_rows(root: Path, rows: list[dict]) -> list[dict]:
    """仅清理当前观察，不追溯改写已经到期的历史预测。"""
    scope = Increment(root/"ashare_pit.duckdb").active_universe()
    if scope is None:
        return rows
    return [row for row in rows if row["code"] in scope[1]]


class Increment:
    """每个已核验交易日存一份证券状态和日线，查询不使用未核验文件。"""

    def __init__(self, market: Path):
        self.folder = market.parent / "increment"
        self.path = self.folder / "daily.sqlite"

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=15)
        try:
            with db:
                yield db
        finally:
            db.close()

    def verified_closes(self, day: str) -> dict[str, int] | None:
        """核对历史涨停池用的已发布收盘价，未核验时不混用临时日线。"""
        if not self.path.is_file():
            return None
        with self.connect() as db:
            rows = db.execute("""
                SELECT symbol, close FROM prices JOIN sessions USING(day)
                WHERE day=? AND ready=1 AND trading=1 AND st=0 AND close>0
            """, (day,)).fetchall()
        return {code: round(close * 100) for code, close in rows} if rows else None

    def prepare(self, days: list[str]) -> None:
        self.folder.mkdir(exist_ok=True, parents=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS sessions(
                    day TEXT PRIMARY KEY, ready INTEGER NOT NULL DEFAULT 0, audit TEXT);
                CREATE TABLE IF NOT EXISTS prices(
                    day TEXT, symbol TEXT, name TEXT, listed TEXT,
                    opening REAL, high REAL, low REAL, close REAL, pc REAL,
                    volume INTEGER, amount REAL, trading INTEGER, st INTEGER,
                    PRIMARY KEY(day,symbol));
                CREATE INDEX IF NOT EXISTS ix_chart ON prices(symbol,day);
                CREATE TABLE IF NOT EXISTS factors(
                    day TEXT, symbol TEXT, back_factor REAL, PRIMARY KEY(day,symbol));
            """)
            db.executemany("INSERT OR IGNORE INTO sessions(day) VALUES(?)", [(d,) for d in days])

    def publish(self, audit: dict, bars: list, factors: list) -> None:
        """异常日期只记录核验结果。后续数据源修订不静默覆盖已发布版本。"""
        day = audit["day"]
        with self.connect() as db:
            if db.execute("SELECT ready FROM sessions WHERE day=?", (day,)).fetchone() != (0,):
                raise ValueError("日期未登记或已发布")
            if audit["ready"]:
                db.executemany("INSERT INTO prices VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", bars)
                db.executemany("INSERT INTO factors VALUES(?,?,?)", factors)
            db.execute("UPDATE sessions SET ready=?,audit=? WHERE day=?",
                       (audit["ready"], json.dumps(audit, ensure_ascii=False), day))

    def verified_days(self, after: str) -> list[str]:
        """只沿登记日历向后推进，首个未通过核验的交易日即停止。"""
        if not self.path.is_file():
            return []
        dates = []
        with self.connect() as db:
            for day, ready in db.execute("SELECT day,ready FROM sessions WHERE day>? ORDER BY day", (after,)):
                if not ready:
                    break
                dates.append(day)
        return dates

    def active_universe(self) -> tuple[str, set[str]] | None:
        """取最近连续核验日的在市代码，保留停牌，不能把历史出现过的代码并入。"""
        if not self.path.is_file():
            return None
        with self.connect() as db:
            row = db.execute("""
                SELECT max(day) FROM sessions
                WHERE ready=1 AND day < coalesce((SELECT min(day) FROM sessions WHERE ready=0),'9999')
            """).fetchone()
            if not row[0]:
                return None
            codes = db.execute("""
                SELECT symbol FROM prices WHERE day=? AND name NOT LIKE '%退%'
            """,(row[0],))
            return row[0], {code for code, in codes}

    def training_bars(self, day: str) -> list[tuple]:
        """按日取当时的主板原始数据，保留停牌和风险警示供撮合判断。"""
        with self.connect() as db:
            return db.execute("""
                SELECT symbol,listed,opening,close,pc,amount,volume,trading,st
                FROM prices JOIN sessions USING(day)
                WHERE day=? AND ready=1 AND substr(symbol,1,2) IN ('00','60') ORDER BY symbol
            """, (day,)).fetchall()

    def status(self) -> list[dict]:
        if not self.path.is_file():
            return []
        with self.connect() as db:
            rows = db.execute("SELECT day,audit FROM sessions ORDER BY day").fetchall()
        return [json.loads(a) if a else {"day": d, "ready": False} for d, a in rows]

    def window(self, day: dt.date, limit: int) -> tuple[list[str], bool]:
        """只返回最近连续可用窗口，遇缺口截断，禁止跨缺口拼接均线。"""
        if not self.path.is_file():
            return [], True
        with self.connect() as db:
            sessions = db.execute("""
                SELECT day,ready FROM sessions WHERE day<=? ORDER BY day DESC LIMIT ?
            """, (day.isoformat(), limit)).fetchall()
        days = []
        for date, ready in sessions:
            if not ready:
                return days, False
            days.append(date)
        return days, len(days) < limit

    def chart(self, code: str, first: str, last: str) -> list:
        with self.connect() as db:
            rows = db.execute("""
                SELECT day,close,opening,high,low,volume/100.0,amount/10000.0
                FROM prices WHERE symbol=? AND day BETWEEN ? AND ? AND trading=1 AND volume>0
                ORDER BY day
            """, (code, first, last)).fetchall()
        return [(dt.date.fromisoformat(d), *values) for d, *values in rows]

    def board(self, first: str, last: str) -> tuple[list, list]:
        with self.connect() as db:
            members = db.execute("""
                SELECT symbol,name,listed FROM prices WHERE day=? AND substr(symbol,1,2) IN ('00','60')
                ORDER BY symbol
            """, (last,)).fetchall()
            rows = db.execute("""
                SELECT symbol,day,close,pc,amount,volume,trading,st FROM prices
                WHERE day BETWEEN ? AND ? AND substr(symbol,1,2) IN ('00','60')
            """, (first, last)).fetchall()
        return ([(c, name, dt.date.fromisoformat(d)) for c, name, d in members],
                [(c, dt.date.fromisoformat(d), *values) for c, d, *values in rows])
