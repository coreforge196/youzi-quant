"""实验 86～90。单仓每个收盘独立比较提前退出与按原路径持有。"""

import json
import math
import sys
from datetime import date
from pathlib import Path

import numpy as np
from youzi_quant.services.short_portfolio import CASH

from anticipate import Tape
from desk_replay import buy_order, quarter, settle
from period_sector import reproduce
from regime_train import CONTEXT, environment
from speed_train import DATA, END
from strength_timing import rolling

FIELDS = CONTEXT + (
    "gap",
    "body",
    "range",
    "location",
    "turnover_ratio",
    "age",
    "since_entry",
    "peak_gain",
    "drawdown",
    "weekday",
)


def features(tape: Tape, context: np.ndarray, i: int, c: int, pos: dict) -> list[float]:
    """持仓状态已按当天收盘估值，只读当天与前一交易日。"""
    raw = tape.raw
    op, pc, close, high, low = (float(raw[key][i, c]) for key in ("opening", "prev", "close", "high", "low"))
    if not (0 < low <= min(op, close) <= max(op, close) <= high and pc > 0):
        raise ValueError("持仓行情错误")
    last = float(raw["amount"][i - 1, c])
    multiple = pos["value"] / pos["entry_value"]
    return [
        *context[i],
        op / pc - 1,
        (close - op) / pc,
        (high - low) / pc,
        (close - low) / (high - low) if high > low else 0.5,
        float(raw["amount"][i, c]) / last if last > 0 else math.nan,
        i - pos["entered"] + 1,
        multiple - 1,
        pos["peak"] - 1,
        multiple / pos["peak"] - 1,
        date.fromisoformat(raw["days"][i]).weekday(),
    ]


def liquidate(tape: Tape, days: list[str], i: int, pos: dict, cash: int) -> tuple[int, float]:
    """复制已知仓位，次日起尝试开盘卖出，受限则继续等待。"""
    probe = dict(pos, trigger=days[i], reason="提前退出")
    for j in range(i + 1, len(days)):
        bar = tape.get((days[j], probe["code"]))
        if bar is None:
            break
        trade = settle(probe, days[j], j, bar, False, None)
        if trade:
            return j, cash + trade["gross"] - trade["fee"]
    return len(days), math.nan


def decisions(tape: Tape, days: list[str], context: np.ndarray, t: int, c: int) -> list:
    """按原规则推进。只在尚未触发卖出且可正常观察时构造复判输入。"""
    if t + 1 >= len(days) or quarter(days[t]) != quarter(days[t + 1]):
        return []
    code = str(tape.raw["codes"][c])
    order = {"day": days[t], "code": code, "price": int(tape.raw["close"][t, c]) / 100, "risk": 3}
    budget = round(CASH * 100)
    pos = buy_order(order, tape.get((days[t + 1], code)), days[t + 1], t + 1, budget, False)
    if not pos:
        return []
    cash = budget - pos["paid"]
    pending = []
    end, final = len(days), math.nan
    for i in range(t + 1, len(days)):
        bar = tape.get((days[i], code))
        if bar is None:
            break
        trade = settle(pos, days[i], i, bar, False, None)
        if trade:
            end, final = i, cash + trade["gross"] - trade["fee"]
            break
        if pos.get("trigger") or pos["deferred"] or not bar[3] or bar[4]:
            continue
        state = features(tape, context, i, c, pos)
        early, amount = liquidate(tape, days, i, pos, cash)
        pending.append((i, state, early, amount))
    return [
        (i, (days[t], code, days[i]), state, max(early, end), 100 * math.log(amount / final))
        for i, state, early, amount in pending
    ]


def train(root: Path, *, protect: bool = False) -> dict:
    """全量复现实验 82 后训练。只将入选日所需信号写入本地中间文件。"""
    ref, tape, plans, data = reproduce(root)
    expected = json.loads(Path(__file__).with_name("period_sector_82.json").read_bytes())
    if json.loads(json.dumps(ref, allow_nan=False)) != expected:
        raise ValueError("补位对照复现失败")
    days = tape.raw["days"]
    cal = days.tolist()
    context = environment(tape.raw)
    rows = []
    for t, c, prior in zip(data["times"].tolist(), data["stocks"].tolist(), data["original"], strict=True):
        for i, key, state, known, label in decisions(tape, cal, context, t, c):
            rows.append((i, key, state, known, label, prior))
    rows.sort(key=lambda row: row[0])
    times, keys, states, known, labels, priors = zip(*rows, strict=True)
    del rows
    print("持仓决策", len(times), flush=True)
    scores, meta = rolling(
        days, np.asarray(times), np.asarray(states), np.asarray(known), np.asarray(labels), FIELDS
    )
    selected = {d: p[0]["code"] for d, p in plans["fill"].items()}
    exits = [keys[i] for i in np.flatnonzero(scores > 0) if selected.get(keys[i][0]) == keys[i][1]]
    result = {
        "end": END,
        "training": meta,
        "decisions": len(times),
        "exit": exits,
        "plans": {k: plans[k] for k in ("fill", "switch")},
    }
    if protect:
        reference = json.loads(Path(__file__).with_name("holding_rotation_90.json").read_bytes())
        if json.loads(json.dumps(meta)) != reference["training"]:
            raise ValueError("复判模型未复现")
        result["protection"] = fit_protection(days, times, keys, states, known, labels, priors, selected)
    return result


def asymmetric(delta: np.ndarray) -> np.ndarray:
    """提前卖出相对持有少赚的钱按双倍惩罚，未成熟的标签仍为空。"""
    return np.where(delta < 0, 2 * delta, delta)


def fit_protection(days, times, keys, states, known, labels, priors, selected: dict) -> dict:
    """实验 91～94 只用原先预测正增长的候选，保持决策日期顺序。"""
    original = np.asarray(priors)
    valid = np.flatnonzero(original[:, 1] > 0)
    matrix = np.column_stack((np.asarray(states)[valid], original[valid]))
    fields = FIELDS + ("entry_speed", "entry_growth", "entry_loss", "entry_flow")
    target = np.asarray(labels)[valid]
    result = {"decisions": len(valid), "training": {}, "signals": {}}
    for name, y in (("admitted", target), ("protect", asymmetric(target))):
        score, meta = rolling(days, np.asarray(times)[valid], matrix, np.asarray(known)[valid], y, fields)
        positive = [
            i for i in np.flatnonzero(score > 0) if selected.get(keys[valid[i]][0]) == keys[valid[i]][1]
        ]
        result["training"][name] = meta
        result["signals"][name] = [keys[valid[i]] for i in positive]
        if name == "protect":
            result["signals"]["weak"] = [
                keys[valid[i]] for i in positive if matrix[i, fields.index("since_entry")] < 0
            ]
        print(name, meta["tested"], flush=True)
    return result


if __name__ == "__main__":
    result = train(DATA, protect="--protect" in sys.argv[2:])
    with Path(sys.argv[1]).open("xb") as stream:
        stream.write(json.dumps(result, ensure_ascii=False, allow_nan=False).encode())
    print(result["training"]["tested"])
