"""在收盘边界内复用已有 R 筛选，不导入会覆盖基线的研究脚本。"""
import datetime as dt
import json
import logging
import math
from pathlib import Path
import sys
from threading import Lock
from typing import Callable

from backend.repository import Repository

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent / "screener"))
import quotes
import screen


def now() -> str:
    return dt.datetime.now(quotes.CN).strftime("%Y-%m-%d %H:%M:%S")


def evaluate(pack: dict) -> dict:
    """只向原公式传递收盘、昨收参考价、成交额。"""
    end = pack["days"][-1]
    bars = {c: {d: r[:3] for d, r in rows.items() if d <= end}
            for c, rows in pack["bars"].items()}
    result = screen.evaluate(dict(pack, bars=bars))
    result["missing"] = [r[1:4] for r in result.pop("excluded") if r[4] == "待核验"]
    return result


def follow(records: list[dict], calendar: list[str], bars: dict) -> list:
    """按市场交易日复合观察，缺失或停牌不向后挪日期。"""
    rows = []
    for record in records:
        day = record["date"]
        if day not in calendar:
            continue
        start = calendar.index(day) + 1
        for pick in record["picks"]:
            code = pick["code"]
            prices = bars.get(code, {})
            ratios = []
            for n, d in enumerate(calendar[start:start+5], 1):
                if d not in prices or min(prices[d][:3]) <= 0:
                    break
                ratios.append(prices[d][0] / prices[d][1])
                if n in (1, 3, 5):
                    rows.append((day, code, n, 100 * (math.prod(ratios) - 1)))
    return rows


def target_date(moment: dt.datetime) -> dt.date:
    """周末回看周五，工作日休市仍由双源核对保守拦截。"""
    day = quotes.cutoff(moment)
    return day - dt.timedelta(days=max(0, day.weekday() - 4))


class Lab:
    """后台任务在单个服务进程中串行执行，查询不阻塞下载。"""

    def __init__(self, repo: Repository):
        self.repo = repo
        self.lock = Lock()
        self.retry_after: dt.datetime | None = None

    def check_daily(self, moment: dt.datetime) -> None:
        """启动补查和收盘自动归档，共用手动操作的互斥锁。"""
        moment = moment.astimezone(quotes.CN)
        target = target_date(moment)
        if moment.date() == target and moment.time() < dt.time(18, 30):
            return
        if not self.lock.acquire(blocking=False):
            return
        job = None
        try:
            row = self.repo.latest()
            if row and row["day"] >= target.isoformat() and self.repo.published(row["id"]):
                return
            if self.retry_after and moment < self.retry_after:
                return
            job = self.repo.start("daily", now())
            self.retry_after = moment + dt.timedelta(hours=1)
        finally:
            if job is None:
                self.lock.release()
        self.execute(job, "daily", moment)

    def collect(self, report: Callable[[str], None], moment: dt.datetime) -> str:
        report("核对搜狐与腾讯交易日")
        end = quotes.cutoff(moment)
        days = quotes.trading(end)
        quotes.check_dates(days, end)
        day = days[-1]
        if day < end.isoformat() and end.weekday() < 5:
            raise ValueError("截止日无新行情，可能休市或数据尚未更新")
        history = self.repo.records()
        extra = {p["code"] for r in history if r["date"] in days[:-1]
                 for p in r["picks"] if None in p["moves"]}
        report("读取前五个交易日的东方财富涨停池")
        pack = quotes.collect(days, self.repo.root / "cache", detailed=True, extra=extra,
                              progress=lambda i,n,e: report(f"日线 {i}/{n}，缺失 {e} 只"))
        report("核对腾讯简称与涨停价格")
        pack["names"] = quotes.confirm(sorted(pack["bars"]), day)
        result = evaluate(pack)
        moves = follow(history, days, pack["bars"])
        report("保存行情与后续表现")
        self.repo.save(pack, result, now(), moves)
        return f"{day} 核验 {result['valid']}/{result['total']} 只，已更新 {len(moves)} 项走势"

    def select(self) -> str:
        row = self.repo.latest()
        if not row:
            raise ValueError("请先采集行情")
        pack = json.loads(row["meta"])
        pack["bars"] = {}
        for code, d, *values in self.repo.bars(row["id"]):
            pack["bars"].setdefault(code, {})[d] = values
        result = evaluate(pack)
        self.repo.publish(row["id"], result, now())
        return f"{result['date']} 命中 {len(result['picks'])} 只，已归档"

    def execute(self, job: int, kind: str, moment: dt.datetime | None = None) -> None:
        def report(message: str) -> None:
            self.repo.update(job, message)

        try:
            row = self.repo.latest()
            moment = moment or dt.datetime.now(quotes.CN)
            target = target_date(moment).isoformat()
            if kind == "collect" or not row or row["day"] < target:
                message = self.collect(report, moment)
            if kind in ("select", "daily"):
                report("执行 R 强势回调筛选")
                message = self.select()
            self.repo.update(job, message, "success")
            self.retry_after = None
        except Exception as exc:
            logging.exception("任务 %s 失败", job)
            reason = str(exc) if type(exc) is ValueError else "行情源或存储异常，请检查网络与服务日志"
            self.repo.update(job, reason[:180], "failed")
        finally:
            self.lock.release()
