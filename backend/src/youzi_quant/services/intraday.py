"""当日行情仅用于观察，不写入正式筛选、回放或模拟买单。"""
import datetime as dt
import json
import threading
import time
from decimal import Decimal, InvalidOperation

from youzi_quant.screening import quotes
from youzi_quant.screening.universe import board_reason, risk_name
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from youzi_quant.services.lab import Lab

SURGE = 3


def validated(row: list[str], price: float, moment: dt.datetime, *, closing: bool = False, chart_only: bool = False) -> dict | None:
    """过滤昨收不一致、无成交、超时或非当日快照。午休和收盘后显示最后报价时间。"""
    if len(row) < 35 or (not chart_only and risk_name(row[1])) or not row[1].strip():
        return None
    try:
        stamp = dt.datetime.strptime(row[30], "%Y%m%d%H%M%S").replace(tzinfo=quotes.CN)
        if stamp.date() != moment.date() or stamp > moment + dt.timedelta(seconds=10):
            return None
        if closing:
            if stamp.time() < dt.time(15) or stamp > moment:
                return None
        elif not dt.time(9, 25) <= stamp.time() <= dt.time(15, 10):
            return None
        end = moment.replace(hour=15, minute=0, second=0)
        if dt.time(11, 30) <= moment.time() < dt.time(13):
            end = moment.replace(hour=11, minute=30, second=0)
        if min(moment, end) - stamp > dt.timedelta(minutes=3):
            return None
        last, previous, opening, high, low = (Decimal(row[i]) for i in (3, 4, 5, 33, 34))
        if not all(v.is_finite() and 0 < v < 100000 for v in (last, previous, opening, high, low)):
            return None
        if previous != Decimal(str(price)) or int(row[6]) <= 0:
            return None
        if not low <= min(last, opening) <= max(last, opening) <= high:
            return None
        peak = (high - previous) * 100 / previous
        return dict(time=stamp.strftime("%H:%M:%S"), price=float(last),
                    change=float((last - previous) * 100 / previous), peak=float(peak),
                    surged=peak >= SURGE)
    except (ValueError, InvalidOperation, OverflowError):
        return None


class Intraday:
    def __init__(self, lab: "Lab"):
        self.lab = lab
        self.lock = threading.Lock()
        self.cached: dict = {}
        self.expires = 0.0

    def read(self, batch: str, moment: dt.datetime) -> dict:
        record = self.lab.repo.last_record()
        if not record or record["id"] != batch:
            raise LookupError("仅最新收盘名单可对照今日行情")
        today = moment.date()
        result = dict(day=today.isoformat(), threshold=SURGE, rows={}, state="closed")
        if record["day"] >= result["day"] or today.weekday() >= 5 or moment.time() < dt.time(9, 30):
            return result
        previous = today - dt.timedelta(days=3 if today.weekday() == 0 else 1)
        if record["day"] != previous.isoformat():
            return dict(result, state="gap")
        plan = self.lab.repo.price_plan()
        key = (batch, plan, today)
        with self.lock:
            if self.cached.get("key") == key and time.monotonic() < self.expires:
                return self.cached["result"]
            signal = self.lab.personal(batch, plan) if plan else json.loads(record["result"])
            prices = {p["code"]: p["price"] for p in signal["picks"] if not board_reason(p["code"])}
            codes = list(prices)
            for start in range(0, len(codes), 40):
                group = codes[start:start+40]
                try:
                    rows = quotes.quote_rows(group, timeout=5)
                except (OSError, UnicodeError):
                    continue
                for row in rows:
                    if len(row) < 35 or row[2] not in group:
                        continue
                    tick = validated(row, prices[row[2]], moment)
                    if tick:
                        result["rows"][row[2]] = tick
            result["state"] = "ready" if result["rows"] else "unavailable"
            self.cached = {"key": key, "result": result}
            self.expires = time.monotonic() + 20
            return result
