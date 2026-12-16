"""本地归档。先写不可变行情批次，再由 SQLite 事务发布可见版本。"""
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
import json
import sqlite3
import hashlib

import duckdb


class Repository:
    """SQLite 管理任务与信号，DuckDB 按批次读取未复权日线。"""

    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.market = root / "market.duckdb"
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs(
                    id INTEGER PRIMARY KEY, kind TEXT, started TEXT, state TEXT, message TEXT);
                CREATE TABLE IF NOT EXISTS batches(
                    id TEXT PRIMARY KEY, day TEXT, stamp TEXT, meta TEXT, result TEXT);
                CREATE TABLE IF NOT EXISTS records(
                    id TEXT PRIMARY KEY, day TEXT, stamp TEXT, result TEXT);
                CREATE TABLE IF NOT EXISTS moves(
                    day TEXT, code TEXT, horizon INTEGER, change REAL,
                    PRIMARY KEY(day,code,horizon));
                UPDATE jobs SET state='failed', message='服务中断，请重新执行'
                    WHERE state='running';
            """)
        with duckdb.connect(str(self.market)) as con:
            con.execute("""CREATE TABLE IF NOT EXISTS bars(
                batch VARCHAR, code VARCHAR, d VARCHAR, price INTEGER, pc INTEGER,
                amount DOUBLE, opening INTEGER, high INTEGER, low INTEGER, volume BIGINT,
                PRIMARY KEY(batch,code,d))""")

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        """确保每次操作独立提交并释放 Windows 文件句柄。"""
        conn = sqlite3.connect(self.root / "lab.sqlite", timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def start(self, kind: str, stamp: str) -> int:
        with self.db() as db:
            return db.execute("INSERT INTO jobs VALUES(NULL,?,?,'running','准备中')",
                              (kind, stamp)).lastrowid

    def update(self, job: int, message: str, state: str = "running") -> None:
        with self.db() as db:
            db.execute("UPDATE jobs SET state=?,message=? WHERE id=?", (state, message, job))

    def save(self, pack: dict, result: dict, stamp: str, moves: list) -> str:
        """将数据通过 JSON 数组一次写入，避免逐行提交。"""
        digest = hashlib.sha256(json.dumps(pack, sort_keys=True).encode()).hexdigest()
        batch = digest[:32]
        rows = [[code, day, *bar] for code, bars in pack["bars"].items()
                for day, bar in bars.items() if day <= result["date"]]
        payload = json.dumps(rows)
        with duckdb.connect(str(self.market)) as con:
            # 使用单个 JSON 参数批量导入，避免 Windows 下逐列列表绑定开销。
            con.execute("""INSERT OR IGNORE INTO bars
                SELECT ?, r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9]
                FROM (SELECT unnest(from_json(?, '[["VARCHAR"]]')) AS r)""",
                        [batch, payload])
        with self.db() as db:
            meta = {k: pack[k] for k in ("days", "names", "pools")}
            db.execute("INSERT OR REPLACE INTO batches VALUES(?,?,?,?,?)",
                       (batch, result["date"], stamp, json.dumps(meta), json.dumps(result)))
            db.executemany("INSERT OR IGNORE INTO moves VALUES(?,?,?,?)", moves)
        return batch

    def bars(self, batch: str, code: str | None = None) -> list:
        with duckdb.connect(str(self.market)) as con:
            return con.execute("""SELECT code,d,price,pc,amount,opening,high,low,volume
                FROM bars WHERE batch=? AND (? IS NULL OR code=?) ORDER BY d""",
                               [batch, code, code]).fetchall()

    def latest(self) -> sqlite3.Row | None:
        with self.db() as db:
            return db.execute("SELECT * FROM batches ORDER BY day DESC,rowid DESC LIMIT 1").fetchone()

    def publish(self, batch: str, result: dict, stamp: str) -> None:
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO records VALUES(?,?,?,?)",
                       (batch, result["date"], stamp, json.dumps(result)))

    def published(self, batch: str) -> bool:
        """判断该批次是否已经完成选股。"""
        with self.db() as db:
            return db.execute("SELECT 1 FROM records WHERE id=?", (batch,)).fetchone() is not None

    def records(self) -> list[dict]:
        with self.db() as db:
            changes = {(d,c,n): v for d,c,n,v in db.execute("SELECT * FROM moves")}
            rows = db.execute("""
                SELECT * FROM records WHERE rowid IN
                (SELECT max(rowid) FROM records GROUP BY day) ORDER BY day DESC
            """).fetchall()
        records = []
        for batch, day, stamp, data in rows:
            result = json.loads(data)
            for pick in result["picks"]:
                pick["moves"] = [changes.get((day,pick["code"],n)) for n in (1,3,5)]
            records.append(dict(id=batch, stamp=stamp, **result))
        return records

    def status(self) -> dict:
        with self.db() as db:
            jobs = [dict(row) for row in db.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 30")]
        row = self.latest()
        latest = None
        if row:
            result = json.loads(row["result"])
            latest = dict(id=row["id"], stamp=row["stamp"], published=self.published(row["id"]),
                          **{k: result[k] for k in ("date","valid","total","issues")})
        return dict(jobs=jobs, latest=latest)
