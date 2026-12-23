"""模型模拟盘使用独立 SQLite 库，委托和结算快照在同一事务内写入。"""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
from typing import Iterator

from youzi_quant.repositories.increment import Increment


class ModelBook:
    def __init__(self, root: Path):
        self.path = root / "model-paper.sqlite"
        self.market = Increment(root / "ashare_pit.duckdb")
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings(
                    id INTEGER PRIMARY KEY, enabled INTEGER, started TEXT, resumed TEXT);
                INSERT OR IGNORE INTO settings(id,enabled) VALUES(1,0);
                CREATE TABLE IF NOT EXISTS model_sessions(
                    day TEXT PRIMARY KEY, created TEXT, revision TEXT, orders TEXT, snapshot TEXT);
            """)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def settings(self) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT * FROM settings WHERE id=1").fetchone()
            return dict(enabled=bool(row["enabled"]), started=row["started"], resumed=row["resumed"])

    def configure(self, enabled: bool, stamp: str) -> None:
        with self.connect() as db:
            if enabled:
                db.execute("""UPDATE settings SET enabled=1, started=coalesce(started,?), resumed=?
                              WHERE id=1 AND enabled=0""", (stamp, stamp))
            else:
                db.execute("UPDATE settings SET enabled=0 WHERE id=1")

    def latest(self) -> dict | None:
        with self.connect() as db:
            last = db.execute("SELECT snapshot FROM model_sessions ORDER BY day DESC LIMIT 1").fetchone()
        return json.loads(last[0]) if last else None

    def orders(self) -> dict:
        with self.connect() as db:
            return {r[0]:json.loads(r[1]) for r in db.execute("SELECT day,orders FROM model_sessions ORDER BY day")}

    def tape(self, days: list[str], codes: set[str]) -> dict:
        if not days or not codes:
            return {}
        result = {}
        with self.market.connect() as db:
            for code in codes:
                rows = db.execute("""
                    SELECT day,opening,close,pc,trading,st,amount FROM prices JOIN sessions USING(day)
                    WHERE ready=1 AND symbol=? AND day BETWEEN ? AND ?
                """, (code, days[0], days[-1]))
                for day, opening, close, pc, trading, st, amount in rows:
                    result[day,code] = (opening or 0, close or 0, pc or 0, int(trading==1), int(st!=0), amount or 0)
        return result

    def record(self, stamp: str, revision: str, orders: dict, snapshot: dict) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO model_sessions VALUES(?,?,?,?,?)",
                       (snapshot["day"], stamp, revision, json.dumps(orders,allow_nan=False),
                        json.dumps(snapshot, ensure_ascii=False, allow_nan=False)))
