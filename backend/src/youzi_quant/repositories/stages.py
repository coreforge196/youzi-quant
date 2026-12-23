"""按任务、交易日和价格范围保存快照，和正式信号隔离。"""
import datetime as dt
import json
from youzi_quant.repositories.repository import Repository


class StageStore:
    def __init__(self, repo: Repository):
        self.repo = repo
        with repo.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS stage_settings (
                    kind TEXT PRIMARY KEY, enabled INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS stage_results (
                    day TEXT NOT NULL, scope TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY(day,scope,kind));
            """)

    def flags(self) -> dict[str, bool]:
        with self.repo.db() as db:
            return {k: bool(v) for k,v in db.execute("SELECT kind,enabled FROM stage_settings")}

    def configure(self, kind: str, enabled: bool) -> None:
        with self.repo.db() as db:
            db.execute("INSERT OR REPLACE INTO stage_settings VALUES(?,?)", (kind,enabled))

    def due(self, day: str, scope: str, kind: str, moment: dt.datetime, delay: int) -> bool:
        with self.repo.db() as db:
            if db.execute("SELECT 1 FROM stage_results WHERE day=? AND scope=? AND kind=?",
                          (day,scope,kind)).fetchone():
                return False
            count, last = db.execute("""
                SELECT count(*),max(started) FROM jobs WHERE kind=? AND started LIKE ?
            """, (kind, day+" %")).fetchone()
            return count < 3 and (not last or moment.replace(tzinfo=None) >=
                                  dt.datetime.fromisoformat(last)+dt.timedelta(seconds=delay))

    def save(self, scope: str, kind: str, payload: dict) -> None:
        with self.repo.db() as db:
            db.execute("INSERT INTO stage_results VALUES(?,?,?,?)",
                       (payload["day"],scope,kind,json.dumps(payload,ensure_ascii=False)))

    def read(self, scope: str, day: str) -> dict:
        with self.repo.db() as db:
            return {k:json.loads(v) for k,v in db.execute(
                "SELECT kind,payload FROM stage_results WHERE day=? AND scope=?", (day,scope))}
