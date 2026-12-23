"""个股临时日 K。独立于归档、信号和模拟委托，只有昨天与今天确实相邻才拼接。"""
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path

from youzi_quant.repositories.increment import Increment
from youzi_quant.screening import quotes
from youzi_quant.services.discovery import market_days
from youzi_quant.services.intraday import validated
from youzi_quant.services.stages import quote_amount


@lru_cache(maxsize=2)
def sessions(today: date) -> tuple[str,str]:
    """仅缓存指数确认过的交易日对。"""
    return market_days(today)


def candle(root: Path, code: str, prior: date, moment: datetime) -> dict:
    """按真实时间戳返回价格、手和万元。交易规则与分析仍读正式行情。"""
    moment = moment.astimezone(quotes.CN)
    today = moment.date()
    day = today.isoformat()
    if prior >= today or today.weekday() >= 5 or moment.time() < time(9,30):
        return dict(state="closed")
    store = Increment(root/"ashare_pit.duckdb")
    days, _ = store.window(today, 1)
    if days == [day]:
        return dict(state="verified", day=day)
    if not days:
        # 今天已列入采集计划但尚未核验时，仍按上一交易日核对开盘快照。
        days, _ = store.window(today-timedelta(days=1), 1)
    if days != [prior.isoformat()]:
        return dict(state="history")
    try:
        if sessions(today) != (prior.isoformat(), day):
            return dict(state="gap")
        bars = store.chart(code, days[0], days[0])
        if not bars:
            return dict(state="gap")
        for row in quotes.quote_rows([code], timeout=5):
            if len(row) < 38 or row[2] != code:
                continue
            tick = validated(row, bars[0][1], moment, chart_only=True)
            if not tick or tick["time"] < "09:30:00":
                continue
            amount = quote_amount(row)
            if amount <= 0:
                continue
            return dict(state="snapshot", code=code, prior=days[0], previous=bars[0][1],
                        time=tick["time"], change=tick["change"], source="腾讯行情",
                        bar=[day,tick["price"],float(row[5]),float(row[33]),float(row[34]),
                             int(row[6]),amount])
    except (OSError, UnicodeError, RuntimeError, ValueError, OverflowError):
        return dict(state="unavailable")
    return dict(state="unavailable")
