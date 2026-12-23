"""按交易周核算账户权益，假期短周与最后未结束周分开处理。"""
from datetime import date, timedelta
from math import isfinite
from decimal import Decimal
from itertools import groupby
from statistics import median

TARGET = 40
MONTH_TARGET = 30


def _period(first: dict, last: dict, count: int, goal: int = TARGET) -> dict:
    opening, balance = first["before"], last["nav"]
    target = Decimal(str(opening)) * (100 + goal) / 100
    return dict(start=first["day"], end=last["day"], days=count, opening=opening, balance=balance,
                profit=balance-opening, total=(balance/opening-1)*100, target=float(target),
                reached=Decimal(str(balance)) >= target)


def _validate(ledger: list[dict]) -> None:
    if not ledger:
        raise ValueError("缺少账户净值")
    for i, row in enumerate(ledger):
        if not all(isfinite(row[k]) and row[k] > 0 for k in ("before", "nav")):
            raise ValueError("账户净值必须为正")
        if i and (row["day"] <= ledger[i-1]["day"] or row["before"] != ledger[i-1]["nav"]):
            raise ValueError("净值日历或周初本金不连续")


def monthly_performance(ledger: list[dict]) -> dict:
    """按自然月承接本金。月末碰周末可在周五确认，其他休市短月等下月首条行情核验。"""
    _validate(ledger)
    months = []
    for _, group in groupby(ledger, key=lambda row: row["day"][:7]):
        rows = list(group)
        months.append(_period(rows[0], rows[-1], len(rows), MONTH_TARGET))
    last = date.fromisoformat(ledger[-1]["day"])
    following = last + timedelta(days=1)
    while following.weekday() >= 5:
        following += timedelta(days=1)
    pending = months.pop() if following.month == last.month else None
    hits = sum(row["reached"] for row in months)
    return dict(target=MONTH_TARGET, months=months, pending=pending, count=len(months),
                hits=hits, passed=bool(months) and hits == len(months))


def period_goals(weekly: dict, monthly: dict) -> dict:
    """所有已完整结束的周、月都达标才通过。缺任一周期均不通过。"""
    weeks, months = weekly["count"], monthly["count"]
    week_hits, month_hits = weekly["hits"], monthly["hits"]
    return dict(weeks=weeks, months=months, week_hits=week_hits, month_hits=month_hits,
                passed=weeks > 0 and months > 0 and week_hits == weeks and month_hits == months)


def weekly_performance(ledger: list[dict]) -> dict:
    """周末估值承接下一周本金。滚动窗口保留空仓日，不能替代自然周。"""
    _validate(ledger)
    weeks = []
    for _, group in groupby(ledger, key=lambda d: date.fromisoformat(d["day"]).isocalendar()[:2]):
        rows = list(group)
        weeks.append(_period(rows[0], rows[-1], len(rows)))
    pending = weeks.pop() if date.fromisoformat(ledger[-1]["day"]).weekday() < 4 else None
    rolling = [_period(ledger[i-4], ledger[i], 5) for i in range(4, len(ledger))]
    hits = sum(w["reached"] for w in weeks)
    return dict(target=TARGET, weeks=weeks, pending=pending, hits=hits, count=len(weeks),
                positive=sum(w["profit"] > 0 for w in weeks),
                passed=bool(weeks) and hits == len(weeks),
                median=median(w["total"] for w in weeks) if weeks else None,
                best=max(weeks, key=lambda w: w["total"], default=None),
                worst=min(weeks, key=lambda w: w["total"], default=None),
                rolling_count=len(rolling), rolling_hits=sum(w["reached"] for w in rolling),
                rolling_best=max(rolling, key=lambda w: w["total"], default=None))
