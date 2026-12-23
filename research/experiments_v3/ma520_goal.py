"""用完整日历和扣费净值复核 4 万至 50 万的一年目标。"""

import json
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path
from statistics import median

from desk_replay import replay_desk, summarize
from golden_study import CASH, frozen, orders
from ma520_review_study import DATA, RESULT, START, digest, save

GOAL = 500_000
OUTPUT = "ma520-annual-target-v1.json"


def starts(days: list[str]) -> list[str]:
    """只取能观测到下一年同月的起点，主动排除末尾不完整的月份。"""
    months = sorted({d[:7] for d in days if d >= START})
    indices = [int(month[:4]) * 12 + int(month[5:]) for month in months]
    if any(b - a != 1 for a, b in pairwise(indices)):
        raise ValueError("日历存在整月缺口")
    return [m + "-01" for m in months if f"{int(m[:4]) + 1}{m[4:]}" in months]


def outcome(ledger: list[dict], goal: int = GOAL) -> dict:
    """仅使用每日净值，区分中途达到和期末保持。"""
    if ledger[0]["before"] != CASH:
        raise ValueError("窗口起始本金异常")
    first = next((row["day"] for row in ledger if row["nav"] >= goal), None)
    return {
        "start": ledger[0]["day"],
        "end": ledger[-1]["day"],
        "first_hit": first,
        "peak": max(row["nav"] for row in ledger),
        "final": ledger[-1]["nav"],
        "reached": ledger[-1]["nav"] >= goal,
    }


def aggregate(rows: list[dict]) -> dict:
    """重叠窗口只汇总历史观察数，不将其解释为预测概率。"""
    amounts = [r["final"] for r in rows]
    return {
        "count": len(rows),
        "positive": sum(a > CASH for a in amounts),
        "touched": sum(r["first_hit"] is not None for r in rows),
        "reached": sum(r["reached"] for r in rows),
        "median": median(amounts),
        "min": min(amounts),
        "max": max(amounts),
        "peak": max(r["peak"] for r in rows),
        "drawdown": min(r["drawdown"] for r in rows),
    }


def study(root: Path) -> dict:
    """逐月空仓启动十二个月，另报截至最后一个交易日的最近一年。"""
    _, tape = frozen(root)
    previous = json.loads((root / RESULT).read_bytes())
    plans = {k: orders(tape, v) for k, v in previous["plans"].items()}
    days = [d for d in tape.raw["days"].tolist() if d >= START]
    periods = starts(days)
    if len(periods) != 72 or len(set(periods) & set(previous["annual"])) != 24:
        raise ValueError("年度窗口与原研究不匹配")
    last = date.fromisoformat(days[-1])
    trailing = (last.replace(year=last.year - 1) + timedelta(days=1)).isoformat()
    windows = {}
    for start in [*periods, trailing]:
        stop = f"{int(start[:4]) + 1}{start[4:]}"
        year = [d for d in days if start <= d < stop]
        group = {}
        for k, plan in plans.items():
            run = replay_desk(year, plan, tape)
            stats = summarize(run)
            if start in previous["annual"] and stats != previous["annual"][start][k]:
                raise ValueError("季度起点与原账户对账失败")
            group[k] = {
                **outcome(run["ledger"]),
                "drawdown": stats["drawdown"],
                "win": stats["win"],
                "closed": stats["closed"],
                "total": stats["total"],
            }
        windows[start] = group
    recent = windows.pop(trailing)
    summary = {k: aggregate([g[k] for g in windows.values()]) for k in plans}
    return {
        "source": digest(root / RESULT),
        "cash": CASH,
        "goal": GOAL,
        "summary": summary,
        "recent": recent,
        "windows": windows,
    }


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / OUTPUT,
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
    print(result["summary"])
