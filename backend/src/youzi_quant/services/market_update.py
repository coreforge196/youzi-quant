"""沪深日线增量采集。快照只读，按日校验后才可用于筛选。"""
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys
from threading import Timer
import time
from typing import Callable

from youzi_quant.repositories.archive import frozen_coverage
from youzi_quant.repositories.increment import Increment

STOCK = re.compile(r"(?:sh\.(?:60|68)|sz\.(?:00|30))[0-9]{4}")


def load(path: Path, fields: str) -> list:
    """按字段名取值，防止上游改变列顺序后错位。"""
    data = json.loads(path.read_text("utf8"))
    columns = data["fields"]
    indexes = [columns.index(name) for name in fields.split()]
    if len(set(columns)) != len(columns) or any(len(row) != len(columns) for row in data["rows"]):
        raise ValueError(f"{path.stem} 字段异常")
    return [tuple(row[i] for i in indexes) for row in data["rows"]]


def trading_days(raw: Path, first: dt.date, end: dt.date) -> list[str]:
    """日历必须完整列出区间内每个自然日，拒绝缺失、乱序和重复。"""
    rows = load(raw / f"calendar-{first}-{end}.json", "calendar_date is_trading_day")
    dates = [(first+dt.timedelta(days=i)).isoformat() for i in range((end-first).days+1)]
    if [d for d, _ in rows] != dates or any(flag not in ("0", "1") for _, flag in rows):
        raise ValueError("交易日历不完整，请稍后重试")
    return [d for d, flag in rows if flag == "1"]


def securities(path: Path) -> dict:
    """只取沪深 A 股，不以最新在市状态筛掉过去仍在交易的股票。"""
    result = {}
    for code, name, listed, gone, kind in load(path, "code code_name ipoDate outDate type"):
        if not STOCK.fullmatch(code) or kind != "1":
            continue
        if code in result or not name or not listed:
            raise ValueError("证券主表存在缺项或重复")
        dt.date.fromisoformat(listed)
        if gone and dt.date.fromisoformat(gone) <= dt.date.fromisoformat(listed):
            raise ValueError("证券上市时间异常")
        result[code] = (name, listed, gone)
    if len(result) < 5000:
        raise ValueError("沪深证券主表不完整")
    return result


def validate(raw: Path, day: str, master: dict) -> tuple[dict, list, list]:
    """按上市区间对照当日代码全集，停牌不得补零价或模拟交易。"""
    expected = {c for c, (_, start, end) in master.items() if start <= day and (not end or day < end)}
    path = raw / f"bars-{day}.json"
    fields = "date code open high low close preclose volume amount adjustflag tradestatus isST"
    bars, factors = [], []
    seen, conflicts, duplicates = {}, set(), 0
    for row in load(path, fields):
        date, code, o, h, low, close, pc, vol, amt, flag, trading, st = row
        if date != day or code not in expected or flag != "3":
            conflicts.add(code)
            continue
        if code in seen:
            if seen[code] == row:
                duplicates += 1
            else:
                conflicts.add(code)
            continue
        seen[code] = row
        try:
            prices = [float(v) for v in (o, h, low, close, pc)]
            opening, high, bottom, price, previous = prices
            volume = int(vol or 0)
            amount = float(amt or 0)
            if not all(math.isfinite(p) and p > 0 for p in prices):
                raise ValueError
            if not bottom <= min(opening, price) <= max(opening, price) <= high:
                raise ValueError
            if st not in ("0", "1") or trading not in ("0", "1") or not math.isfinite(amount):
                raise ValueError
            if trading == "1" and (volume <= 0 or amount <= 0):
                raise ValueError
            if trading == "0" and (volume or amount):
                raise ValueError
        except (ValueError, TypeError):
            conflicts.add(code)
            continue
        name, listed, _ = master[code]
        bars.append((day, code[3:], name, listed, *prices, volume, amount, int(trading), int(st)))

    factor_path = raw / f"factors-{day}.json"
    adjustments = {}
    for code, date, value in load(factor_path, "code dividOperateDate backAdjustFactor"):
        if not STOCK.fullmatch(code):
            continue
        factor = float(value)
        if (date != day or not math.isfinite(factor) or factor <= 0 or code not in expected
                or (code in adjustments and adjustments[code] != factor)):
            conflicts.add(code)
        else:
            adjustments[code] = factor
    factors.extend((day, code[3:], value) for code, value in adjustments.items())
    missing = expected - seen.keys()
    digest = hashlib.sha256(path.read_bytes() + factor_path.read_bytes()).hexdigest()
    audit = dict(day=day, ready=bool(expected) and not missing and not conflicts,
                 expected=len(expected), received=len(seen), suspended=sum(r[-2] == 0 for r in bars),
                 st=sum(r[-1] for r in bars if r[1].startswith(("00", "60"))),
                 star=sum(r[1].startswith("68") for r in bars),
                 growth=sum(r[1].startswith("30") for r in bars),
                 missing=len(missing), conflicts=len(conflicts), duplicates=duplicates,
                 samples=sorted(missing | conflicts)[:10], factors=len(factors), digest=digest,
                 received_at=json.loads(path.read_text("utf8"))["received"])
    return audit, bars, factors


def publish_cached(store: Increment, first: dt.date, end: dt.date) -> list[str]:
    """只发布校验通过的交易日，中断后从未通过的日期继续。"""
    raw = store.folder / "raw"
    days = trading_days(raw, first, end)
    store.prepare(days)
    if not days:
        return []
    master = securities(raw / f"master-{days[-1]}.json")
    ready = {r["day"] for r in store.status() if r["ready"]}
    for day in days:
        if day in ready or not all((raw / f"{kind}-{day}.json").exists() for kind in ("bars", "factors")):
            continue
        audit, bars, factors = validate(raw, day, master)
        store.publish(audit, bars, factors)
        if audit["ready"]:
            ready.add(day)
        else:
            for kind in ("bars", "factors"):
                path = raw / f"{kind}-{day}.json"
                path.rename(path.with_suffix(f".{time.time_ns()}.rejected"))
    return [d for d in days if d not in ready]


def run_source(store: Increment, first: dt.date, end: dt.date, report: Callable[[str], None]) -> bool:
    """隔离供应商全局连接状态，单次响应长时间卡住时终止本次拉取。"""
    raw = store.folder / "raw"
    cmd = [sys.executable, "-X", "utf8", "-u", "-m", "youzi_quant.services.market_source",
           str(raw), str(first), str(end)]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, encoding="utf8", errors="replace") as process:
        try:
            while True:
                guard = Timer(420, process.kill)
                guard.start()
                try:
                    line = process.stdout.readline()
                finally:
                    guard.cancel()
                if not line:
                    code = process.wait(timeout=10)
                    if code in (130, 0xC000013A):
                        raise ValueError("沪深日线已中止，已核验的日期保留")
                    return code == 0
                if line.startswith("进度 "):
                    stage, _, date = line[3:].strip().partition("-")
                    label = {"calendar": "交易日历", "master": "证券主表", "bars": "未复权日线",
                             "factors": "复权因子"}.get(stage, "行情")
                    report(f"沪深日线采集 · {date} {label}")
                elif line.startswith("核验 "):
                    pending = publish_cached(store, first, end)
                    report(f"沪深日线核验 · 还有 {len(pending)} 个交易日待补")
        finally:
            if process.poll() is None:
                process.kill()


def update(market: Path, report: Callable[[str], None], end: dt.date) -> str:
    """逐日续传，不将当日盘中数据写入收盘库。"""
    if not market.is_file():
        raise ValueError("请先下载历史日线库")
    store = Increment(market)
    first = frozen_coverage(market)["last"] + dt.timedelta(days=1)
    if first > end:
        return "历史日线已覆盖截止日期"
    raw = store.folder / "raw"
    report("核对沪深交易日历与证券主表")
    attempt = 0
    while attempt < 3:
        completed = sum(row["ready"] for row in store.status())
        if (raw / f"calendar-{first}-{end}.json").exists():
            days = trading_days(raw, first, end)
            if not days:
                return "区间内无新交易日"
            if (raw / f"master-{days[-1]}.json").exists() and not publish_cached(store, first, end):
                return f"沪深日线已核验至 {days[-1]}，共 {len(days)} 个增量交易日"
        if attempt:
            report(f"数据源连接中断，正在第 {attempt} 次续传")
            time.sleep(3 * attempt)
        if run_source(store, first, end, report):
            pending = publish_cached(store, first, end)
            if pending:
                raise ValueError(f"{len(pending)} 个交易日核验未通过，详见增量明细")
            statuses = store.status()
            return "沪深日线已核验至 " + statuses[-1]["day"] if statuses else "区间内无新交易日"
        # 连续三次没有取得任何新交易日才暂停，长区间中途断线可从成功处续传。
        attempt = 1 if sum(row["ready"] for row in store.status()) > completed else attempt + 1
    raise ValueError("沪深行情源连续响应异常，已保留完成的日期，可继续更新")
