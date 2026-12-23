"""量价模型在收盘后的首选快照。跨进程只接受同版本、同日期的相同结果。"""
from collections.abc import Callable
import datetime as dt
import json
from sqlite3 import Row

from youzi_quant.repositories.repository import Repository


class FlowSignals:
    """保留第一次实际生成时点，空仓与命中都记录，不回填模拟成交。"""

    def __init__(self, repo: Repository, *, clock: Callable[[], dt.datetime] | None = None):
        self.repo = repo
        self.clock = clock
        with repo.db() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS flow_signals(
                    day TEXT NOT NULL, model_digest TEXT NOT NULL, created TEXT NOT NULL,
                    result TEXT NOT NULL, PRIMARY KEY(day,model_digest))
            """)

    def snapshots(self) -> list[Row]:
        """读取各日冻结版本，主键保证同日同指纹只有第一次生成的结果。"""
        with self.repo.db() as db:
            return db.execute("""
                SELECT day, model_digest, created, result FROM flow_signals ORDER BY day DESC
            """).fetchall()

    def verify(self, result: dict, digest: str) -> None:
        """仅核对已有冻结结果。查看明细不能提前创建或改写首选记录。"""
        with self.repo.db() as db:
            row = db.execute("SELECT result FROM flow_signals WHERE day=? AND model_digest=?",
                             (result["day"], digest)).fetchone()
        if row and row["result"] != json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False):
            raise ValueError("同日量价结果与首次记录不一致，已暂停，需核对数据")

    def freeze(self, result: dict, digest: str) -> dict:
        """按 SQLite 首次写入时间冻结，重复请求保留原时刻和原结果。"""
        payload = json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False)
        key = result["day"], digest
        with self.repo.db() as db:
            # 在评分和锁等待之后取时，避免跨过 09:15 的迟到信号沿用请求开始时间。
            db.execute("BEGIN EXCLUSIVE")
            source = "now"
            if self.clock is not None:
                instant = self.clock()
                if instant.utcoffset() is None:
                    raise ValueError("冻结时钟必须包含时区")
                source = instant.isoformat(timespec="seconds")
            db.execute("""
                INSERT OR IGNORE INTO flow_signals(day,model_digest,created,result)
                VALUES(?,?,strftime('%Y-%m-%dT%H:%M:%S+08:00', ?, '+8 hours'),?)
            """, (*key, source, payload))
            row = db.execute("SELECT result,created FROM flow_signals WHERE day=? AND model_digest=?", key).fetchone()
            if row["result"] != payload:
                raise ValueError("同日量价结果与首次记录不一致，已暂停，需核对数据")
            return dict(json.loads(row["result"]), created=row["created"], model_digest=digest)
