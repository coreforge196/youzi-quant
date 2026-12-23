"""行业热度独立使用最新五个交易日的公开涨停池，禁止回写选股输入。"""

import json
import logging
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta

from youzi_quant.repositories.increment import Increment
from youzi_quant.repositories.locks import TaskLock
from youzi_quant.repositories.repository import Repository
from youzi_quant.screening import quotes

logger = logging.getLogger(__name__)


def distribution(pools: dict) -> dict:
    """按行业统计不同股票数、上榜次数和活跃交易日。"""
    groups = {}
    for day in sorted(pools):
        for code, (_, sector, _) in pools[day].items():
            item = groups.setdefault(
                sector or "暂无", {"codes": set(), "hits": 0, "days": set()}
            )
            item["codes"].add(code)
            item["hits"] += 1
            item["days"].add(day)
    return {
        "days": sorted(pools),
        "rows": [
            {
                "sector": name,
                "stocks": len(item["codes"]),
                "hits": item["hits"],
                "days": len(item["days"]),
            }
            for name, item in groups.items()
        ],
    }


def closing(day: str) -> datetime:
    """收盘后留出五分钟，防止把盘中缓存复用到下一个交易日。"""
    return datetime.combine(datetime.fromisoformat(day).date(), time(15, 5), quotes.CN)


class SectorHeat:
    """全窗口核对完成后原子发布，失败时保留最近一次完整结果。"""

    def __init__(self, repo: Repository):
        self.repo = repo
        self.lock = TaskLock(repo.root / "sector-heat.lock")
        self.market = Increment(repo.root / "ashare_pit.duckdb")

    def _pool(self, day: str, today: str, archived: dict) -> dict:
        """数据源的 qdate 指最新行情日期。历史池按请求日期及本机收盘价核对。"""
        closes = self.market.verified_closes(day)
        if day < today and archived.get(day):
            pool = archived[day]
            if not closes or all(
                closes.get(code) == row[2] for code, row in pool.items()
            ):
                return pool
        for _ in range(2):
            pool = quotes.pool(day, confirm_day=day == today)
            if not closes or all(
                closes.get(code) == row[2] for code, row in pool.items()
            ):
                return pool
        raise ValueError(f"{day} 涨停池与核验日线不符")

    def _update(self, now: datetime, previous: dict | None) -> dict:
        calendar = quotes.index_sessions()
        if len(calendar) < 5 or calendar[-1] > now.date().isoformat():
            raise ValueError("交易日不足或出现未来日期")
        days = calendar[-5:]
        saved = previous["pools"] if previous else {}
        if saved and days[-1] < max(saved):
            raise ValueError("指数交易日期回退")
        stamp = datetime.fromisoformat(previous["updated"]) if previous else None
        # 每次更新最新一日。已在收盘后核验过的历史日期可以复用。
        pools = {
            d: saved[d]
            for d in days[:-1]
            if d in saved and stamp and stamp >= closing(d)
        }
        missing = [d for d in days if d not in pools]
        batch = (
            self.repo.latest()
            if any(d < now.date().isoformat() for d in missing)
            else None
        )
        archived = json.loads(batch["meta"]).get("pools", {}) if batch else {}
        with ThreadPoolExecutor(max_workers=3) as workers:
            tasks = {
                d: workers.submit(self._pool, d, now.date().isoformat(), archived)
                for d in missing
            }
            for day, task in tasks.items():
                pools[day] = task.result()
        return {"pools": pools, "updated": now.isoformat(timespec="seconds")}

    def report(self, *, force: bool = False) -> dict:
        """页面可见时按分钟检查，收盘后降低请求频率。"""
        with self.lock:
            now = datetime.now(quotes.CN)
            cache = self.repo.heat_snapshot()
            failed = False
            if force or not self._fresh(cache, now):
                try:
                    new = self._update(now, cache)
                    self.repo.save_heat(new)
                    cache = new
                except (
                    OSError,
                    RuntimeError,
                    ValueError,
                    TypeError,
                    IndexError,
                    KeyError,
                    sqlite3.Error,
                ):
                    logger.warning(
                        "未能更新五日涨停池，保留上一份完整数据", exc_info=True
                    )
                    failed = True
            if not cache:
                batch = self.repo.latest()
                pools = json.loads(batch["meta"]).get("pools", {}) if batch else {}
                return self._view(
                    pools,
                    None,
                    "archive",
                    "涨停池更新失败，仅展示历史归档"
                    if pools
                    else "涨停池暂不可用，请重试",
                )
            latest = max(cache["pools"])
            stamp = datetime.fromisoformat(cache["updated"])
            note = ""
            if failed:
                note = "本次更新失败，保留上次完整数据"
            elif (
                latest != now.date().isoformat()
                and now.weekday() < 5
                and now.time() >= time(9, 30)
            ):
                note = "今日交易日尚未确认或休市，展示最近交易日"
            source = "intraday" if stamp < closing(latest) else "close"
            return self._view(cache["pools"], cache["updated"], source, note)

    @staticmethod
    def _fresh(cache: dict | None, now: datetime) -> bool:
        if not cache:
            return False
        stamp = datetime.fromisoformat(cache["updated"])
        today = now.date().isoformat()
        live = now.weekday() < 5 and time(9, 30) <= now.time() < time(15, 5)
        if (live and stamp.time() < time(9, 30)) or stamp < closing(today) <= now:
            return False
        interval = timedelta(minutes=1 if live else 15)
        return stamp.date() == now.date() and timedelta() <= now - stamp < interval

    @staticmethod
    def _view(pools: dict, updated: str | None, source: str, note: str) -> dict:
        latest = max(pools) if pools else None
        recent = distribution({latest: pools[latest]})["rows"] if latest else []
        return {
            **distribution(pools),
            "latest": recent,
            "updated": updated,
            "source": source,
            "warning": note,
        }
