"""本地归档。先写不可变行情批次，再由 SQLite 事务发布可见版本。"""
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from collections.abc import Callable
import json
import sqlite3
import hashlib

import duckdb
from filelock import FileLock

from youzi_quant.repositories.locks import TaskLock
from youzi_quant.schemas.settings import PricePlan, Schedule


class Repository:
    """SQLite 管理任务与信号，DuckDB 按批次读取未复权日线。"""

    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.market = root / "market.duckdb"
        self.job_lock = TaskLock(root / "jobs.lock")
        self.events_lock = TaskLock(root / "events.lock")
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS sector_heat(
                    id INTEGER PRIMARY KEY CHECK(id=1), snapshot TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS price_plans(
                    id INTEGER PRIMARY KEY CHECK(id=1), config TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS schedules(
                    id INTEGER PRIMARY KEY CHECK(id=1), config TEXT NOT NULL,
                    retry_after TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS training_settings(
                    id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 0,
                    processed TEXT, retry_after TEXT);
                INSERT OR IGNORE INTO training_settings(id) VALUES(1);
                CREATE TABLE IF NOT EXISTS news_settings(
                    id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS news_sources(
                    channel TEXT PRIMARY KEY, checked TEXT, success TEXT, received INTEGER, newest TEXT, error TEXT);
                CREATE TABLE IF NOT EXISTS news_excerpts(
                    link TEXT PRIMARY KEY, excerpt TEXT NOT NULL, seen TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events(
                    link TEXT PRIMARY KEY, title TEXT, channel TEXT, published TEXT, first_seen TEXT, last_seen TEXT);
                CREATE TABLE IF NOT EXISTS jobs(
                    id INTEGER PRIMARY KEY, kind TEXT, started TEXT, state TEXT, message TEXT);
                CREATE TABLE IF NOT EXISTS job_details(
                    job_id INTEGER PRIMARY KEY, origin TEXT NOT NULL, account INTEGER, finished TEXT);
                CREATE INDEX IF NOT EXISTS idx_job_details_account ON job_details(account, job_id);
                CREATE TABLE IF NOT EXISTS batches(
                    id TEXT PRIMARY KEY, day TEXT, stamp TEXT, meta TEXT, result TEXT);
                CREATE TABLE IF NOT EXISTS records(
                    id TEXT PRIMARY KEY, day TEXT, stamp TEXT, result TEXT);
                CREATE TABLE IF NOT EXISTS moves(
                    day TEXT, code TEXT, horizon INTEGER, change REAL,
                    PRIMARY KEY(day,code,horizon));
                CREATE TABLE IF NOT EXISTS scheduler_state(
                    id INTEGER PRIMARY KEY CHECK(id=1), last_check TEXT NOT NULL);
            """)
        # 新进程启动时，其他工作进程可能仍在执行任务。
        if self.job_lock.acquire(blocking=False):
            try:
                with self.db() as db:
                    db.execute("UPDATE jobs SET state='failed', message='服务中断，请重新执行' WHERE state='running' AND kind!='news'")
            finally:
                self.job_lock.release()
        if self.events_lock.acquire(blocking=False):
            try:
                with self.db() as db:
                    db.execute("UPDATE jobs SET state='failed', message='采集中断' WHERE state='running' AND kind='news'")
            finally:
                self.events_lock.release()
        with self.market_db() as con:
            con.execute("""CREATE TABLE IF NOT EXISTS bars(
                batch VARCHAR, code VARCHAR, d VARCHAR, price INTEGER, pc INTEGER,
                amount DOUBLE, opening INTEGER, high INTEGER, low INTEGER, volume BIGINT,
                PRIMARY KEY(batch,code,d))""")

    @contextmanager
    def market_db(self) -> Iterator[duckdb.DuckDBPyConnection]:
        """同一可写 DuckDB 文件的连接不能跨进程重叠。"""
        with FileLock(self.root / "market.lock"), duckdb.connect(str(self.market)) as conn:
            yield conn

    def record_check(self, stamp: str) -> None:
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO scheduler_state VALUES(1,?)", (stamp,))

    def last_check(self) -> str | None:
        with self.db() as db:
            row = db.execute("SELECT last_check FROM scheduler_state WHERE id=1").fetchone()
        return row[0] if row else None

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

    def heat_snapshot(self) -> dict | None:
        """读取独立于收盘选股归档的行业热度缓存。"""
        with self.db() as db:
            row = db.execute("SELECT snapshot FROM sector_heat WHERE id=1").fetchone()
        return json.loads(row[0]) if row else None

    def save_heat(self, snapshot: dict) -> None:
        """交易日和五个完整涨停池在同一事务中替换。"""
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO sector_heat VALUES(1,?)",
                       (json.dumps(snapshot, ensure_ascii=False, allow_nan=False),))

    def price_plan(self) -> PricePlan | None:
        """未设置个人区间时沿用原公开 R。"""
        with self.db() as db:
            row = db.execute("SELECT config FROM price_plans WHERE id=1").fetchone()
        return PricePlan.model_validate_json(row[0]) if row else None

    def save_price_plan(self, plan: PricePlan) -> None:
        with self.db() as db:
            db.execute("""
                INSERT INTO price_plans(id, config) VALUES(1,?)
                ON CONFLICT(id) DO UPDATE SET config=excluded.config,updated_at=CURRENT_TIMESTAMP
            """, (plan.model_dump_json(),))

    def schedule(self) -> tuple[Schedule, str | None]:
        """调度进度与设置一同持久化，服务重启后继续遵守重试间隔。"""
        with self.db() as db:
            row = db.execute("SELECT config, retry_after FROM schedules WHERE id=1").fetchone()
        if not row:
            return Schedule(), None
        return Schedule.model_validate_json(row["config"]), row["retry_after"]

    def save_schedule(self, config: Schedule, retry_after: str | None = None) -> None:
        with self.db() as db:
            db.execute("""
                INSERT INTO schedules(id, config, retry_after) VALUES(1,?,?)
                ON CONFLICT(id) DO UPDATE SET config=excluded.config,
                    retry_after=excluded.retry_after, updated_at=CURRENT_TIMESTAMP
            """, (config.model_dump_json(), retry_after))

    def selection(self, batch: str) -> tuple[str, list[str]] | None:
        """读取已发布的信号日和候选代码，未发布行情不能作为历史信号。"""
        with self.db() as db:
            row = db.execute("SELECT day, result FROM records WHERE id=?", (batch,)).fetchone()
        if row is None:
            return None
        return row["day"], [pick["code"] for pick in json.loads(row["result"])["picks"]]

    def recent_closes(self, batch: str, day: str, codes: list[str], limit: int) -> dict[str, list[float]]:
        """仅取指定批次信号日之前及当日的有效收盘价，所有候选共用一次查询。"""
        if not codes:
            return {}
        with self.market_db() as con:
            rows = con.execute("""
                WITH recent AS (
                    SELECT code, d, price FROM bars
                    WHERE batch=? AND d<=? AND code IN (SELECT unnest(?))
                      AND price>0 AND volume>0
                    QUALIFY row_number() OVER (PARTITION BY code ORDER BY d DESC)<=?
                )
                SELECT code, list(price/100.0 ORDER BY d)
                FROM recent GROUP BY code HAVING max(d)=?
            """, [batch, day, codes, limit, day]).fetchall()
        return dict(rows)

    def selection_detail(self, batch: str) -> sqlite3.Row | None:
        """原始入池范围和正式归档必须属于同一批次。"""
        with self.db() as db:
            return db.execute("""
                SELECT r.result,b.meta FROM records AS r
                JOIN batches AS b ON b.id=r.id WHERE r.id=?
            """, (batch,)).fetchone()

    def last_record(self) -> sqlite3.Row | None:
        with self.db() as db:
            return db.execute("SELECT * FROM records ORDER BY day DESC,rowid DESC LIMIT 1").fetchone()

    def last_update(self) -> sqlite3.Row | None:
        """重启后仍可判断当天收盘后的沪深增量是否已完成。"""
        with self.db() as db:
            return db.execute("""
                SELECT started,state FROM jobs WHERE kind='increment' ORDER BY id DESC LIMIT 1
            """).fetchone()

    def start(self, kind: str, stamp: str, origin: str = "manual", account: int | None = None) -> int:
        with self.db() as db:
            job = db.execute("INSERT INTO jobs VALUES(NULL,?,?,'running','准备中')", (kind, stamp)).lastrowid
            db.execute("INSERT INTO job_details(job_id,origin,account) VALUES(?,?,?)", (job, origin, account))
            return job

    def update(self, job: int, message: str, state: str = "running") -> None:
        with self.db() as db:
            db.execute("UPDATE jobs SET state=?,message=? WHERE id=?", (state, message, job))
            if state != "running":
                db.execute("UPDATE job_details SET finished=datetime('now','+8 hours') WHERE job_id=?", (job,))

    def save(self, pack: dict, result: dict, stamp: str, moves: list) -> str:
        """将数据通过 JSON 数组一次写入，避免逐行提交。"""
        digest = hashlib.sha256(json.dumps(pack, sort_keys=True).encode()).hexdigest()
        batch = digest[:32]
        rows = [[code, day, *bar] for code, bars in pack["bars"].items()
                for day, bar in bars.items() if day <= result["date"]]
        payload = json.dumps(rows)
        with self.market_db() as con:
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
        with self.market_db() as con:
            return con.execute("""SELECT code,d,price,pc,amount,opening,high,low,volume
                FROM bars WHERE batch=? AND (? IS NULL OR code=?) ORDER BY d""",
                               [batch, code, code]).fetchall()

    def pack(self, batch: str) -> dict:
        """只按指定批次重建输入，避免混入后续采集的行情。"""
        with self.db() as db:
            row = db.execute("SELECT meta FROM batches WHERE id=?", (batch,)).fetchone()
        if not row:
            raise LookupError("未找到原始行情批次")
        pack = json.loads(row["meta"])
        pack["bars"] = {}
        for code, day, *values in self.bars(batch):
            pack["bars"].setdefault(code, {})[day] = values
        return pack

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

    def records(self, resolve: Callable[[str, dict], dict] | None = None) -> list[dict]:
        with self.db() as db:
            changes = {(d,c,n): v for d,c,n,v in db.execute("SELECT * FROM moves")}
            rows = db.execute("""
                SELECT * FROM records WHERE rowid IN
                (SELECT max(rowid) FROM records GROUP BY day) ORDER BY day DESC
            """).fetchall()
        records = []
        for batch, day, stamp, data in rows:
            result = json.loads(data)
            if resolve:
                result = resolve(batch, result)
            result.pop("excluded", None)
            for pick in result["picks"]:
                pick["moves"] = [changes.get((day,pick["code"],n)) for n in (1,3,5)]
            records.append(dict(id=batch, stamp=stamp, **result))
        return records

    def training_settings(self) -> dict:
        """读取独立训练开关及已处理的数据日期。"""
        with self.db() as db:
            row = db.execute("SELECT enabled,processed,retry_after FROM training_settings WHERE id=1").fetchone()
            return dict(enabled=bool(row[0]), processed=row[1], retry_after=row[2])

    def configure_training(self, enabled: bool) -> None:
        with self.db() as db:
            db.execute("UPDATE training_settings SET enabled=?,retry_after=NULL WHERE id=1", (enabled,))

    def training_attempt(self, retry_after: str) -> None:
        with self.db() as db:
            db.execute("UPDATE training_settings SET retry_after=? WHERE id=1", (retry_after,))

    def training_finished(self, day: str) -> None:
        with self.db() as db:
            db.execute("UPDATE training_settings SET processed=?,retry_after=NULL WHERE id=1", (day,))

    def news_enabled(self) -> bool:
        """独立读取新闻采集开关。"""
        with self.db() as db:
            return bool(db.execute("SELECT 1 FROM news_settings WHERE enabled=1").fetchone())

    def configure_news(self, enabled: bool) -> None:
        """设置本机采集，不注册操作系统任务。"""
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO news_settings VALUES(1,?)", (enabled,))

    def news_sources(self) -> dict[str, dict]:
        """读取各频道最后尝试和最后成功状态。"""
        with self.db() as db:
            return {r["channel"]: dict(r) for r in db.execute("SELECT * FROM news_sources")}

    def save_events(self, rows: list[tuple], checks: list[tuple] | None = None) -> int:
        """原标题和首次收录时间固定。后补摘要单独记录首次可见时间。"""
        with self.db() as db:
            before = db.total_changes
            db.executemany("INSERT OR IGNORE INTO events VALUES(?,?,?,?,?5,?5)", [r[:5] for r in rows])
            added = db.total_changes - before
            db.executemany("UPDATE events SET last_seen=max(last_seen, ?) WHERE link=?", [(r[4],r[0]) for r in rows])
            db.executemany("INSERT OR IGNORE INTO news_excerpts VALUES(?,?,?)",
                           [(r[0], r[5], r[4]) for r in rows if len(r) > 5 and r[5]])
            db.executemany("""INSERT INTO news_sources VALUES(?,?,?,?,?,?) ON CONFLICT(channel) DO UPDATE SET
                checked=excluded.checked, success=coalesce(excluded.success,success), received=excluded.received,
                newest=coalesce(excluded.newest,newest), error=excluded.error""", checks or [])
            return added

    def events(self, first: str, last: str) -> tuple[list[dict], str | None]:
        """只读取截止时间前已发布且已收录的证据。"""
        with self.db() as db:
            rows = db.execute("""SELECT e.link,title,channel,published,first_seen,x.excerpt,x.seen AS excerpt_seen
                                 FROM events e LEFT JOIN news_excerpts x ON e.link=x.link AND x.seen<=?
                                 WHERE published BETWEEN ? AND ? AND first_seen <= ?
                                 ORDER BY published DESC,e.link""", (last, first, last, last))
            return [dict(row) for row in rows], db.execute("SELECT max(last_seen) FROM events").fetchone()[0]

    def job_page(self, page: int, size: int, kind: str | None, state: str | None,
                 sort: str = "id", direction: str = "desc", account: int | None = None) -> dict:
        """按任务类型和状态筛选后，再按创建顺序倒排分页。"""
        # 白名单映射到页面中文名称的拼音顺序，并列按创建顺序倒排。
        column = {
            "id": "id", "started": "started",
            "state": "CASE state WHEN 'failed' THEN 1 WHEN 'success' THEN 2 ELSE 3 END",
            "kind": """CASE kind WHEN 'select' THEN 1 WHEN 'collect' THEN 2 WHEN 'increment' THEN 3
                       WHEN 'baseline' THEN 4 WHEN 'history' THEN 5 WHEN 'verify' THEN 6 ELSE 7 END""",
        }[sort]
        order = " ASC" if direction == "asc" else " DESC"
        where = """ FROM jobs LEFT JOIN job_details ON jobs.id=job_details.job_id
                    WHERE (? IS NULL OR kind=?) AND (? IS NULL OR state=?) AND (? IS NULL OR account=?)"""
        params = (kind, kind, state, state, account, account)
        with self.db() as db:
            db.execute("BEGIN")
            total = db.execute("SELECT count(*)" + where, params).fetchone()[0]
            rows = db.execute(
                "SELECT jobs.*,origin,account,finished" + where + " ORDER BY " + column + order + ", id DESC LIMIT ? OFFSET ?",
                (*params, size, (page - 1) * size),
            )
            return {"total": total, "rows": [dict(row) for row in rows]}

    def status(self) -> dict:
        with self.db() as db:
            jobs = [dict(row) for row in db.execute("""
                SELECT jobs.*,origin,account,finished FROM jobs LEFT JOIN job_details ON jobs.id=job_details.job_id
                ORDER BY id DESC LIMIT 31""")]
        row = self.latest()
        latest = None
        if row:
            result = json.loads(row["result"])
            latest = dict(id=row["id"], stamp=row["stamp"], published=self.published(row["id"]),
                          **{k: result[k] for k in ("date","valid","total","issues")})
        return dict(jobs=jobs[:30], has_more_jobs=len(jobs) > 30, latest=latest)
