"""本机题材追踪。按来源记录更新情况，报道、日程与历史行情分开。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
import logging
import re
from xml.etree import ElementTree

from youzi_quant.repositories.locks import TaskLock
from youzi_quant.repositories.repository import Repository
from youzi_quant.services.sector_heat import SectorHeat, distribution
from youzi_quant.services.news_analysis import TOPICS, group_news
from youzi_quant.services.news_sources import CN, FEEDS, fetch, parse_feed as parse_feed

INTERVAL = timedelta(minutes=5)
# 只录入已公开、有可回查来源的日程。到期自动退出观察窗口。
CALENDAR = [
    dict(date="2026-12-16", end="2026-12-17", title="广州 · 数据中心算电协同大会",
         topics=["算电协同"], link="https://china-epower.com/news2.asp?id=4731"),
    dict(date="2026-12-17", end="2026-12-17", title="北京 · 智能感知产业峰会及传感器展",
         topics=["智能感知"], link="https://ifnews.com/article/2026/12/14/893956.html"),
    dict(date="2026-12-18", end="2026-12-19", title="深圳 · GAIR 全球人工智能与机器人大会",
         topics=["机器人", "人工智能"], link="https://finance.sina.com.cn/jjxw/2026-12-14/doc-inkeasum3023726.shtml"),
]


def agenda(rows: list[dict], now: datetime) -> list[dict]:
    """仅采用标题中有明确日期和未来时态的活动，不根据新闻发布时间猜会期。"""
    today = now.date().isoformat()
    horizon = (now.date()+timedelta(days=14)).isoformat()
    items = [dict(c, status="公开预告") for c in CALENDAR if today <= c["end"] and c["date"] <= horizon]
    for row in rows:
        if row.get("status") == "传闻或澄清" or re.search("取消|延期|暂停", row["title"]):
            continue
        match = re.search(r"(?:将于|定于|计划于|拟于|将)(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日.{0,18}(?:召开|开幕|举行|举办|发布|启幕)", row["title"])
        if not match or not row["topics"]:
            continue
        year, month, day = match.groups()
        try:
            base = datetime.fromisoformat(row["published"])
            event_year = int(year) if year else base.year + int(base.month == 12 and month in ("1", "01"))
            date = datetime(event_year, int(month), int(day)).date().isoformat()
        except ValueError:
            continue
        if today <= date <= horizon and all(c["link"] != row["link"] for c in items):
            items.append(dict(row, date=date, end=date, status="标题预告"))
    return sorted(items, key=lambda c: c["date"])


class Events:
    def __init__(self, repo: Repository):
        self.repo = repo
        self.lock = repo.events_lock
        self.heat = SectorHeat(repo)
        self.briefing_lock = TaskLock(repo.root / "briefing.lock")

    def due(self) -> bool:
        """按最后一次尝试计时，失败时也避免密集重试。"""
        if not self.repo.news_enabled():
            return False
        checked = max((s["checked"] for s in self.repo.news_sources().values()), default=None)
        return not checked or datetime.now(CN) - datetime.fromisoformat(checked) >= INTERVAL

    def check(self) -> None:
        """调度只更新公开材料，不调用模型。"""
        if self.due():
            self.collect(scheduled=True)

    @staticmethod
    def _channel(channel: str) -> tuple[list[tuple], str | None]:
        try:
            rows = fetch(channel, datetime.now(CN))
            return (rows, None) if rows else ([], "未取得有效条目")
        except OSError:
            return [], "网络或证书异常"
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, ElementTree.ParseError):
            return [], "来源格式异常"

    def collect(self, scheduled: bool = False) -> dict:
        """同一时刻只运行一轮。所有频道的条目和采集结果同时入库。"""
        if not self.lock.acquire(blocking=False):
            return dict(self.read(), busy=True)
        job = None
        try:
            if scheduled and not self.due():
                return {}
            job = self.repo.start("news", datetime.now(CN).strftime("%Y-%m-%d %H:%M:%S"),
                                  origin="scheduled" if scheduled else "manual")
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(self._channel, FEEDS))
            stamp = datetime.now(CN).isoformat()
            rows, checks, failures = [], [], []
            for channel, (items, error) in zip(FEEDS, results):
                if error:
                    failures.append(channel)
                newest = max((row[3] for row in items), default=None)
                checks.append((channel, stamp, None if error else stamp, len(items), newest, error))
                # 以实际收录时刻为准，不将请求发出时刻当作可用时刻。
                rows.extend((*row[:4], stamp, *row[5:]) for row in items)
            added = self.repo.save_events(rows, checks)
            message = f"{len(FEEDS)-len(failures)}/{len(FEEDS)} 个频道更新，收到 {len(rows)} 条，新增 {added} 条"
            if failures:
                message += "。未更新：" + "、".join(failures) + "，保留历史"
            self.repo.update(job, message, "failed" if failures else "success")
        except Exception:
            if job:
                self.repo.update(job, "新闻采集异常，请查看各来源状态", "failed")
            logging.exception("新闻采集异常")
            raise
        finally:
            self.lock.release()
        return {} if scheduled else dict(self.read(), added=added)

    def read(self) -> dict:
        """显示最近七天已收录事件及来源覆盖，不承诺全量。"""
        now = datetime.now(CN)
        raw, updated = self.repo.events((now - timedelta(days=7)).isoformat(), now.isoformat())
        rows = group_news(raw)
        checks = self.repo.news_sources()
        sources = []
        for channel, source in FEEDS.items():
            check = checks.get(channel, {"channel": channel})
            sources.append(dict(check, source=source, stored=sum(r["channel"] == channel for r in raw)))
        return dict(rows=rows, updated=updated, as_of=now.isoformat(), calendar=agenda(rows, now),
                    topics={k: v.split() for k, (_, v) in TOPICS.items()}, raw_count=len(raw),
                    sources=sources, enabled=self.repo.news_enabled(),
                    checked=max((s["checked"] for s in checks.values()), default=None),
                    failures=[s["channel"] for s in sources if s.get("error")])

    def sectors(self, batch: str) -> dict:
        record = self.repo.selection_detail(batch)
        if not record:
            raise LookupError("没有该日期的归档涨停池")
        pools = json.loads(record["meta"])["pools"]
        return distribution(pools)
