"""模拟账户独立 SQLite 文件，行情只读。每次变更原子更新账户与日记账。"""
from datetime import date
import json
from pathlib import Path
import sqlite3
from contextlib import closing

from youzi_quant.repositories.increment import Increment
from youzi_quant.repositories.archive import chart


class PaperStore:
    def __init__(self, root: Path):
        self.file = root / "paper.sqlite"
        self.market = Increment(root / "ashare_pit.duckdb")
        self.snapshot = root / "ashare_pit.duckdb"
        with closing(sqlite3.connect(self.file)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS accounts(
                id INTEGER PRIMARY KEY, version INTEGER NOT NULL, snapshot TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP)""")

    def accounts(self) -> list[dict]:
        with closing(sqlite3.connect(self.file)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("""
                SELECT id, version, json_extract(snapshot,'$.start') AS start,
                       json_extract(snapshot,'$.day') AS day, json_extract(snapshot,'$.capital') AS capital,
                       json_extract(snapshot,'$.auto_intraday') AS auto_intraday,
                       json_extract(snapshot,'$.single_full') AS single_full,
                       coalesce(json_extract(snapshot,'$.intraday_trigger'),'prelaunch') AS intraday_trigger,
                       json_extract(snapshot,'$.auto_buy') AS auto_buy, json_extract(snapshot,'$.auto_message') AS auto_message
                FROM accounts WHERE json_extract(snapshot,'$.day') IS NOT NULL ORDER BY id DESC""")
            return [dict(row, auto_buy=bool(row["auto_buy"]), single_full=bool(row["single_full"]),
                         auto_intraday=bool(row["auto_intraday"])) for row in rows]

    def get(self, account: int) -> dict:
        with closing(sqlite3.connect(self.file)) as db:
            row = db.execute("""SELECT snapshot,version FROM accounts
                                WHERE id=? AND json_extract(snapshot,'$.day') IS NOT NULL""", (account,)).fetchone()
        if not row:
            raise LookupError("模拟账户不存在")
        return dict(json.loads(row[0]), id=account, version=row[1])

    def save(self, data: dict) -> int:
        payload = json.dumps({k: v for k, v in data.items() if k not in ("id", "version")}, ensure_ascii=False)
        with closing(sqlite3.connect(self.file, timeout=10)) as db, db:
            if "id" not in data:
                return db.execute("INSERT INTO accounts(version,snapshot) VALUES(0,?)", (payload,)).lastrowid
            updated = db.execute("""UPDATE accounts SET snapshot=?,version=version+1,updated_at=CURRENT_TIMESTAMP
                                    WHERE id=? AND version=?""", (payload, data["id"], data["version"]))
            if not updated.rowcount:
                raise ValueError("账户已变化，请刷新后重试")
            return data["id"]

    def automated(self) -> list[int]:
        with closing(sqlite3.connect(self.file)) as db:
            return [row[0] for row in db.execute(
                "SELECT id FROM accounts WHERE json_extract(snapshot,'$.auto_buy')=1 "
                "OR json_extract(snapshot,'$.auto_intraday')=1 ORDER BY id"
            )]

    def delete(self, account: int, version: int) -> None:
        """清除整个快照，仅保留空编号，防止旧标签页误操作复用编号的新账户。"""
        with closing(sqlite3.connect(self.file, timeout=10)) as db, db:
            result = db.execute("""UPDATE accounts SET snapshot='{}', version=version+1, updated_at=CURRENT_TIMESTAMP
                                   WHERE id=? AND version=? AND json_extract(snapshot,'$.day') IS NOT NULL""",
                                (account, version))
            if not result.rowcount:
                raise ValueError("账户已变化，请刷新后重试")

    def days(self) -> list[str]:
        return [row["day"] for row in self.market.status() if row["ready"]]

    def next_session(self, day: str) -> dict | None:
        """仅读取紧接账户的交易日，不跨过未通过核验的日期。"""
        return next((row for row in self.market.status() if row["day"] > day), None)

    def following(self, day: str) -> str | None:
        session = self.next_session(day)
        return session["day"] if session and session["ready"] else None

    def bar(self, day: str, code: str) -> dict:
        if not self.market.path.is_file():
            raise LookupError("请先增量更新沪深日线")
        with self.market.connect() as db:
            db.row_factory = sqlite3.Row
            row = db.execute("""SELECT p.name,p.listed,p.opening,p.close,p.pc,p.trading,p.st,
                                p.volume, f.symbol IS NOT NULL AS adjusted
                                FROM prices p JOIN sessions s USING(day) LEFT JOIN factors f USING(day,symbol)
                                WHERE s.ready=1 AND p.day=? AND p.symbol=?""", (day, code)).fetchone()
        if not row:
            raise LookupError(f"{day} 没有 {code} 的已核验行情")
        result = dict(row)
        for field in ("opening", "close", "pc"):
            result[field] = round(result[field] * 100)
        return result

    def closes(self, day: str, code: str) -> list[float]:
        days, continuous = self.market.window(date.fromisoformat(day), 20)
        if not days:
            return []
        rows = self.market.chart(code, days[-1], day)
        if continuous and len(rows) < 20 and self.snapshot.exists():
            rows = chart(self.snapshot, code, date.fromisoformat(day))[-20:]
        return [r[1] for r in rows] if rows and str(rows[-1][0]) == day else []
