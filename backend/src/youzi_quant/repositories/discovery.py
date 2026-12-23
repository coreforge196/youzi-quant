"""盘中观测使用独立表，永不写入收盘选股和账户快照。"""
import json
from datetime import date
from functools import lru_cache
from youzi_quant.repositories.increment import Increment

from youzi_quant.repositories.repository import Repository


class DiscoveryStore:
    def __init__(self, repo: Repository):
        self.repo = repo
        with repo.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS discovery_settings(
                    id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS discovery_scans(
                    id INTEGER PRIMARY KEY, scope TEXT NOT NULL, day TEXT NOT NULL,
                    observed TEXT NOT NULL, summary TEXT NOT NULL, observations TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS discovery_minutes(
                    scan_id INTEGER NOT NULL, code TEXT NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY(scan_id,code));
                CREATE TABLE IF NOT EXISTS study_briefs(
                    scan_id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS idx_discovery_scans_day ON discovery_scans(scope,day,id);
            """)

    @lru_cache(maxsize=3)
    def price_windows(self, prior: str) -> dict[str, list[int]]:
        """按已封存的增量交易日批量读取，不拼接缺报、除权或风险窗口。"""
        market = Increment(self.repo.root / "ashare_pit.duckdb")
        days, _ = market.window(date.fromisoformat(prior), 20)
        if len(days) != 20 or days[0] != prior:
            return {}
        result = {}
        with market.connect() as db:
            for code, close, pc in db.execute("""
                SELECT symbol,close,pc FROM prices
                WHERE day BETWEEN ? AND ? AND st=0 AND trading=1 AND volume>0
                  AND close>0 AND pc>0 AND substr(symbol,1,2) IN ('00','60')
                ORDER BY day
            """, (days[-1], prior)):
                values = result.setdefault(code, [])
                if values and values[-1] != round(pc*100):
                    values.clear()
                values.append(round(close*100))
        return {code:values for code, values in result.items() if len(values)==20}

    def enabled(self) -> bool:
        with self.repo.db() as db:
            row = db.execute("SELECT enabled FROM discovery_settings WHERE id=1").fetchone()
            return bool(row and row[0])

    def configure(self, enabled: bool) -> None:
        with self.repo.db() as db:
            db.execute("INSERT OR REPLACE INTO discovery_settings(id,enabled) VALUES(1,?)", (enabled,))

    def last_run(self) -> str | None:
        with self.repo.db() as db:
            row = db.execute("SELECT started FROM jobs WHERE kind='discovery' ORDER BY id DESC LIMIT 1").fetchone()
            return row[0] if row else None

    def save(self, scope: str, summary: dict, observations: dict) -> None:
        with self.repo.db() as db:
            db.execute("""INSERT INTO discovery_scans(scope,day,observed,summary,observations)
                          VALUES(?,?,?,?,?)""",
                       (scope, summary["day"], summary["observed"], json.dumps(summary), json.dumps(observations)))

    def latest(self, scope: str, day: str | None = None, scan_id: int | None = None) -> dict | None:
        with self.repo.db() as db:
            row = db.execute("""SELECT id,summary,observations FROM discovery_scans
                                WHERE scope=? AND (? IS NULL OR day=?) AND (? IS NULL OR id=?)
                                ORDER BY id DESC LIMIT 1""", (scope, day, day, scan_id, scan_id)).fetchone()
        if not row:
            return None
        return dict(json.loads(row["summary"]), id=row["id"], rows=json.loads(row["observations"]))

    def brief(self, scan_id: int) -> dict | None:
        with self.repo.db() as db:
            row = db.execute("SELECT payload FROM study_briefs WHERE scan_id=?", (scan_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_brief(self, scan_id: int, report: dict) -> None:
        with self.repo.db() as db:
            db.execute("INSERT OR IGNORE INTO study_briefs VALUES(?,?)", (scan_id, json.dumps(report)))

    def minutes(self, scan_id: int, code: str) -> dict | None:
        with self.repo.db() as db:
            row = db.execute("SELECT payload FROM discovery_minutes WHERE scan_id=? AND code=?",
                             (scan_id, code)).fetchone()
        return json.loads(row[0]) if row else None

    def keep_minutes(self, scan_id: int, code: str, payload: dict) -> dict:
        """不同窗口同时打开时，只保留同一轮同一股票首次成功核验的版本。"""
        with self.repo.db() as db:
            db.execute("INSERT OR IGNORE INTO discovery_minutes(scan_id,code,payload) VALUES(?,?,?)",
                       (scan_id, code, json.dumps(payload, allow_nan=False)))
            row = db.execute("SELECT payload FROM discovery_minutes WHERE scan_id=? AND code=?",
                             (scan_id, code)).fetchone()
        return json.loads(row[0])

    def rounds(self, scope: str, day: str) -> list[dict]:
        with self.repo.db() as db:
            return [dict(row) for row in db.execute(
                "SELECT id,observed FROM discovery_scans WHERE scope=? AND day=? ORDER BY id DESC",
                (scope, day),
            )]

    def entry_pair(self, scope: str, day: str) -> list[dict]:
        """读取同一价格范围当日最后两轮，排除隔夜和跨范围确认。"""
        with self.repo.db() as db:
            result = db.execute("""SELECT id,summary,observations FROM discovery_scans
                                   WHERE scope=? AND day=? ORDER BY id DESC LIMIT 2""", (scope, day))
            return [dict(json.loads(row["summary"]), id=row["id"], rows=json.loads(row["observations"]))
                    for row in result]

    def daily_trials(self, scope: str) -> list[dict]:
        """每个交易日只取最后一轮，避免把同一天的多次扫描算成多笔交易。"""
        with self.repo.db() as db:
            rows = db.execute("""
                SELECT json_extract(summary, '$.study.trial') AS trial
                FROM discovery_scans WHERE id IN (
                    SELECT max(id) FROM discovery_scans WHERE scope=? GROUP BY day)
                ORDER BY day
            """, (scope,))
            return [json.loads(row[0]) for row in rows if row[0]]

    def days(self, scope: str) -> list[str]:
        with self.repo.db() as db:
            return [row[0] for row in db.execute(
                "SELECT DISTINCT day FROM discovery_scans WHERE scope=? ORDER BY day DESC", (scope,)
            )]
