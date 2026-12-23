"""实验 76～79。周月上行和下行分开预测，检验相同首名和季度来源规则。"""

import json
import math
import sys
from pathlib import Path
from statistics import mean

import numpy as np
from youzi_quant.services.weekly_performance import (
    monthly_performance,
    weekly_performance,
)

from desk_replay import quarter, replay_desk
from period_rank import INPUTS, evaluate, reproduce
from speed_train import DATA, END
from strength_timing import rolling
from weak_sector import orders


def tail_labels(week: np.ndarray, month: np.ndarray) -> dict:
    """比较同一单位的净增长，缺失不得成为已知的负例。"""
    marks = np.column_stack((week, month))
    ready = np.isfinite(marks).all(axis=1)
    high = (marks >= 100 * math.log(1.05)).mean(axis=1)
    low = (marks <= 100 * math.log(0.97)).mean(axis=1)
    return {"high": np.where(ready, high, np.nan), "low": np.where(ready, low, np.nan)}


def shortfall(ledger: list[dict]) -> float | None:
    """输入只到季首前一日，末周若未确认完结则不计。"""
    if not ledger:
        return None
    weekly = weekly_performance(ledger)
    # 每次评估均在新季首个交易日，当时已确认上一个自然月全部结束。
    monthly = monthly_performance(ledger)
    months = monthly["months"] + ([monthly["pending"]] if monthly["pending"] else [])
    if len(weekly["weeks"]) < 52 or len(months) < 12:
        return None
    week_gap = mean(max(0.0, weekly["target"] - row["total"]) for row in weekly["weeks"][-52:])
    month_gap = mean(max(0.0, monthly["target"] - row["total"]) for row in months[-12:])
    return (week_gap + month_gap) / 2


def rotate(days: list[str], ledgers: dict, plans: dict) -> tuple[dict, dict]:
    chosen, log = {}, {}
    for i, day in enumerate(days):
        q = quarter(day)
        if q not in log:
            prior = {name: shortfall(ledgers[name][:i]) for name in ("switch", "joint")}
            source = "switch"
            if all(v is not None for v in prior.values()) and prior["joint"] < prior["switch"]:
                source = "joint"
            log[q] = {"source": source, "through": days[i - 1] if i else None, "gaps": prior}
        plan = plans[log[q]["source"]]
        if day in plan:
            chosen[day] = plan[day]
    return chosen, log


def study(root: Path) -> dict:
    control, tape, plans, data = reproduce(root)
    expected = json.loads(Path(__file__).with_name("period_rank_75.json").read_bytes())
    if json.loads(json.dumps(control, allow_nan=False)) != expected:
        raise ValueError("实验 72～75 模型或账本没有逐项复现")
    raw = tape.raw
    days = raw["days"]
    t, c, x = data["times"], data["stocks"], data["matrix"]
    predictions, training = {}, {}
    for key, y in tail_labels(data["week"], data["month"]).items():
        predictions[key], training[key] = rolling(days, t, x, data["known"], y, INPUTS)
        if training[key]["folds"] != expected["training"]["week"]["folds"]:
            raise ValueError("冲刺训练时界与周月共识不符")
    score = predictions["high"] - predictions["low"]
    test = days[t] >= "2019"
    variants = {
        "surge": score,
        "filtered": np.where(data["original"][:, 1] > 0, score, 0.0),
        "supplement": np.where(data["joint"] > 0, score, 0.0),
    }
    selected = {name: plans[name] for name in ("switch", "joint")}
    for name, values in variants.items():
        scores = data["original"][test].copy()
        scores[:, 1] = scores[:, 3] = values[test]
        plan = orders(days[t[test]], raw["codes"][c[test]], x[test], scores)[0]["flow"]
        selected[name] = plan if name != "supplement" else plan | plans["switch"]
    cal = days[days >= "2019"].tolist()
    ledgers = {name: replay_desk(cal, plans[name], tape)["ledger"] for name in ("switch", "joint")}
    selected["rotate"], allocation = rotate(cal, ledgers, plans)
    windows = evaluate(tape, selected)
    return {
        "revision": "period-surge-79",
        "end": END,
        "training": training,
        "allocation": allocation,
        "windows": windows,
        "passed": {k: all(v[k]["goals"]["passed"] for v in windows.values()) for k in selected},
    }


if __name__ == "__main__":
    result = study(DATA)
    with Path(sys.argv[1]).open("xb") as out:
        out.write((json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode())
    print(result["passed"])
