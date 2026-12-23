"""实验 72～75。对齐买入所属周月的净增长，整日成熟后滚动训练。"""

import json
import math
import sys
from datetime import date
from pathlib import Path
from statistics import mean, median

import numpy as np
from youzi_quant.services.short_portfolio import CASH, MissingExitError
from youzi_quant.services.weekly_performance import (
    monthly_performance,
    period_goals,
    weekly_performance,
)

from anticipate import Tape
from balanced_rank import FIELDS, ranking_sample
from desk_replay import replay_desk
from desk_study import account
from speed_train import DATA, END
from strength_goals import annual_rate
from strength_switch import switch
from strength_timing import prepare_controls, rolling
from weak_sector import orders

INPUTS = FIELDS + ("weekday", "calendar_day")
WINDOWS = (("full", "2019", "9999"), ("early", "2019", "2024"), ("recent", "2024", "9999"))


def event_labels(tape: Tape, days: list[str], t: int, c: int) -> tuple[int, float, float, float]:
    """退出前只在所属周月内取扣费净值，退出后资金保持不变。"""
    n = len(days)
    unknown = (n, math.nan, math.nan, math.nan)
    if t + 1 >= n:
        return unknown
    raw = tape.raw
    order = {"day": days[t], "code": str(raw["codes"][c]), "price": int(raw["close"][t, c]) / 100, "risk": 3}
    for stop in (min(t + 12, n), n):
        try:
            run = replay_desk(days[t:stop], {days[t]: [order]}, tape)
        except MissingExitError:
            return unknown
        if not run["trades"]:
            if not run["remaining"]:
                return t + 1, 0.0, 0.0, 0.0
            if stop == n:
                return unknown
            continue
        (trade,) = run["trades"]
        end = tape.days[trade["exit"]]
        entered = date.fromisoformat(days[t + 1])
        week = month = CASH
        for row in run["ledger"][1 : end - t + 1]:
            day = date.fromisoformat(row["day"])
            if day.isocalendar()[:2] == entered.isocalendar()[:2]:
                week = row["nav"]
            if (day.year, day.month) == (entered.year, entered.month):
                month = row["nav"]
        return (
            end,
            100 * math.log(week / CASH),
            100 * math.log(month / CASH),
            100 * math.log(run["cash"] / CASH),
        )
    return unknown


def summarize(period: dict, name: str) -> dict:
    rates = [p["total"] for p in period[name]]
    return {
        "count": len(rates),
        "hits": period["hits"],
        "mean": mean(rates),
        "median": median(rates),
        "worst": min(rates),
        "best": max(rates),
        "positive": sum(v > 0 for v in rates),
    }


def evaluate(tape: Tape, plans: dict) -> dict:
    results = {}
    for name, start, stop in WINDOWS:
        cal = [d for d in tape.raw["days"].tolist() if start <= d < stop]
        results[name] = {}
        for method, plan in plans.items():
            ledger = replay_desk(cal, plan, tape)["ledger"]
            summary = account(cal, tape, plan)
            weekly, monthly = weekly_performance(ledger), monthly_performance(ledger)
            if summary["months"] != monthly["count"] or summary["hits"] != monthly["hits"]:
                raise ValueError("完整月核算不一致")
            results[name][method] = {
                "summary": summary,
                "annual": annual_rate(ledger),
                "week": summarize(weekly, "weeks"),
                "month": summarize(monthly, "months"),
                "goals": period_goals(weekly, monthly),
            }
    return results


def controls(root: Path) -> dict:
    sample, _, _, learned, _, _ = prepare_controls(root)
    cal = [d for d in sample.tape.raw["days"].tolist() if d >= "2019"]
    sources = {"base": sample.plan, "learned": learned}
    ledgers = {k: replay_desk(cal, p, sample.tape)["ledger"] for k, p in sources.items()}
    plan, allocation = switch(cal, ledgers, sources)
    reference = json.loads(Path(__file__).with_name("strength_switch_70.json").read_bytes())
    if reference["allocation"] != allocation:
        raise ValueError("季度选择不一致")
    return plan


def reproduce(root: Path) -> tuple[dict, Tape, dict, dict]:
    """原组及后续对照共享只按时点生成的输入与预测，避免二次读取全量行情。"""
    rotation = controls(root)
    raw, ids, matrix, _, _, original, base = ranking_sample(root)
    tape = Tape(raw)
    days = raw["days"]
    if days[-1] != END:
        raise ValueError("行情终点不符")
    valid = days[raw["t"][ids]] >= "2017"
    indices = ids[valid]
    t, c = raw["t"][indices], raw["c"][indices]
    calendar = days.tolist()
    labels = [event_labels(tape, calendar, i, j) for i, j in zip(t.tolist(), c.tolist(), strict=True)]
    known, week, month, final = map(np.asarray, zip(*labels, strict=True))
    dates = np.array([(date.fromisoformat(d).weekday(), int(d[-2:])) for d in calendar])
    x = np.column_stack((matrix[valid], dates[t]))
    targets = {"terminal": final, "blend": (week + month) / 2, "week": week, "month": month}
    predictions, training = {}, {}
    for key, y in targets.items():
        predictions[key], training[key] = rolling(days, t, x, known, y, INPUTS)
        print(key, training[key]["tested"], flush=True)
    test = days[t] >= "2019"
    plans = {"base": base, "switch": rotation}
    joint = np.minimum(predictions["week"], predictions["month"])
    for key, score in (
        ("terminal", predictions["terminal"]),
        ("blend", predictions["blend"]),
        ("joint", joint),
        ("active", np.where(x[:, FIELDS.index("active_days")] >= 2, joint, 0.0)),
    ):
        values = original[test].copy()
        values[:, 1] = values[:, 3] = score[test]
        plans[key] = orders(days[t[test]], raw["codes"][c[test]], x[test], values)[0]["flow"]
    windows = evaluate(tape, plans)
    previous = json.loads(Path(__file__).with_name("strength_switch_70.json").read_bytes())
    old = json.loads(Path(__file__).with_name("strength_timing_66.json").read_bytes())
    for key, window in windows.items():
        if (
            window["switch"]["summary"] != previous["windows"][key]["summary"]
            or window["base"]["summary"] != old["windows"][key]["base"]["summary"]
        ):
            raise ValueError("历史参考账户未复现")
    report = {
        "revision": "period-75",
        "end": END,
        "samples": len(t),
        "training": training,
        "windows": windows,
        "passed": {k: all(v[k]["goals"]["passed"] for v in windows.values()) for k in plans},
    }

    inputs = {
        "times": t,
        "stocks": c,
        "matrix": x,
        "known": known,
        "week": week,
        "month": month,
        "original": original,
        "joint": joint,
    }
    return report, tape, plans, inputs


def study(root: Path) -> dict:
    return reproduce(root)[0]


if __name__ == "__main__":
    result = study(DATA)
    with Path(sys.argv[1]).open("xb") as out:
        out.write((json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode())
    print(result["passed"])
