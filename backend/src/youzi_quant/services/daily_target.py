"""按真实净值检验日目标。周行情标签仅用于事后复盘。"""
from datetime import date
from decimal import Decimal
from itertools import groupby
from statistics import mean
from typing import Iterable


def strong_weeks(dates: list[str], index: dict[str,float], topics: dict) -> dict:
    """上证指数周涨且至少三个交易日达到六成上涨广度才计入。"""
    selected = []
    missing = complete = 0
    for _, entries in groupby(dates, key=lambda d: date.fromisoformat(d).isocalendar()[:2]):
        days = list(entries)
        if [date.fromisoformat(d).weekday() for d in days] != list(range(5)):
            continue
        complete += 1
        if any(d not in index or not topics.get(d) for d in days):
            missing += 1
            continue
        change = 1.
        for day in days:
            change *= index[day]
        broad = sum(topics[d][0]["breadth"] >= 60 for d in days)
        if change > 1 + 1e-10 and broad >= 3:
            selected.append(dict(days=days, index=100*(change-1), broad=broad))
    return dict(complete=complete, missing=missing, weeks=selected,
                index_end=max(index,default=None))


def _stats(items: Iterable[tuple[str, Decimal]]) -> dict:
    """只对有观测值的日期计算均值和极值。"""
    rows = list(items)
    values = [v for _,v in rows]
    return dict(days=len(rows), average=float(mean(values)) if rows else None,
                best=float(max(values)) if rows else None, worst=float(min(values)) if rows else None,
                floor=sum(v>=2 for v in values), goal=sum(v>=5 for v in values),
                flat=sum(v==0 for v in values))


def measure(ledger: list[dict], market: dict) -> dict:
    """日收益不先四舍五入，完整五天都过线才记录一周。"""
    changes = {r["day"]:100*(Decimal(str(r["nav"]))/Decimal(str(r["before"]))-1) for r in ledger}
    by_day = {r["day"]:r for r in ledger}
    weeks = []
    for week in market["weeks"]:
        dates = week["days"]
        start, end = dates[0], dates[-1]
        daily = [changes[d] for d in dates]
        total = 100*(by_day[end]["nav"]/by_day[start]["before"]-1)
        weeks.append(dict(start=start, end=end, total=total, index=week["index"], broad=week["broad"],
                          daily=list(map(float,daily)), floor=min(daily)>=2, goal=min(daily)>=5))
    selected = _stats((d,changes[d]) for w in market["weeks"] for d in w["days"])
    return dict(overall=_stats(changes.items()), strong=selected, weeks=weeks,
                floor=sum(w["floor"] for w in weeks), goal=sum(w["goal"] for w in weeks),
                best=max((w["total"] for w in weeks),default=None))
