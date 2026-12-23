"""扣费浮盈出现后，学习次日开盘退出相对原退出方式的增量。"""

import io
import json
import math
from pathlib import Path

import numpy as np
from anticipate import Tape
from desk_replay import CloseReview, buy_order, charge, quarter, settle
from golden_study import CASH, frozen
from ma520_daily_hold import FIELDS
from ma520_daily_hold import META as PARENT
from ma520_daily_hold_study import load_scores, reviewer
from ma520_hold import features, settle_path, training_plan
from ma520_review_study import RESULT, START
from ma520_train import DATA, digest, rolling, save
from regime_train import environment

META = "ma520-profit-lock-v1.json"
PANEL = "ma520-profit-lock-v1.npz"
MODELS = ("win", "gain")


def eligible(pos: dict, i: int) -> bool:
    """以分为单位核对已付买费、卖出估费和持仓净值。"""
    if pos.get("trigger") or pos["deferred"] or not 0 <= i - pos["entered"] <= 4:
        return False
    value = math.floor(pos["value"] + 0.5)
    return value - charge(value, False, pos["stress"]) > pos["paid"]


def opportunities(
    tape: Tape,
    days: list[str],
    market: np.ndarray,
    signal: str,
    code: str,
    baseline: CloseReview,
) -> list[tuple]:
    """沿原路径走到实际退出。提前卖单只在副本上执行，不改变后续采样。"""
    entry = tape.days[signal] + 1
    if entry >= len(days) or quarter(days[entry]) != quarter(signal):
        return []
    order = {"day": signal, "code": code, "price": tape[signal, code][1]}
    pos = buy_order(
        order, tape[days[entry], code], days[entry], entry, round(CASH * 100), False
    )
    if not pos:
        return []
    path = []
    choices = []
    normal_day, normal = len(days), np.nan
    for t in range(entry, len(days)):
        day = days[t]
        bar = tape[day, code]
        if not bar:
            break
        trade = settle(pos, day, t, bar, False, None)
        if trade:
            normal_day, normal = t, trade["net"]
            break
        path.append(pos["value"] / pos["entry_value"])
        if not bar[3] or bar[4] or pos.get("trigger") or pos["deferred"]:
            continue
        if day >= START:
            baseline(pos, day, t)
        if eligible(pos, t):
            age = t - entry
            x = (*features(tape, market, pos, t, path), age)
            alternative = {**pos, "trigger": day, "reason": "提前退出"}
            sold, net = settle_path(tape, days, alternative, t, pos["due"])
            choices.append((t, age, sold, net, x))
    return [
        (t, tape.codes[code], age, max(sold, normal_day), net, normal, x)
        for t, age, sold, net, x in choices
    ]


def targets(early: np.ndarray, normal: np.ndarray) -> dict[str, np.ndarray]:
    """未成熟记录不能被比较符误记成没有改善。"""
    known = np.isfinite(early) & np.isfinite(normal)
    wins = (early > 0).astype(float) - (normal > 0).astype(float)
    return {
        "win": np.where(known, wins, np.nan),
        "gain": np.clip(early - normal, -10, 10),
    }


def train(root: Path) -> dict:
    """逐季扩窗训练。未知结果保留评分，但不能成为训练标签。"""
    _, tape = frozen(root)
    baseline = reviewer(load_scores(root, tape), "shorten")
    days = tape.raw["days"]
    calendar = days.tolist()
    market = environment(tape.raw)
    candidates = training_plan(root, tape)
    rows = [
        r
        for d, c in candidates
        for r in opportunities(tape, calendar, market, d, c, baseline)
    ]
    rows.sort(key=lambda r: r[0])
    t, c, age, known, early, normal, x = map(np.array, zip(*rows, strict=True))
    meta = {
        "source": digest(root / RESULT),
        "baseline": digest(root / PARENT),
        "candidates": len(candidates),
        "rows": len(t),
        "models": {},
    }
    scores = {}
    for name, target in targets(early, normal).items():
        np.testing.assert_array_equal(known < len(days), np.isfinite(target))
        models = []
        scores[name], info = rolling(
            days, t, x, known, target, FIELDS, last_models=models, first_quarter=START
        )
        if len(info["folds"]) != 28:
            raise ValueError("预测季度不全")
        path = root / f"ma520-profit-lock-{name}-2026Q4.txt"
        save(path, models[0].encode())
        meta["models"][name] = {"training": info, "model": digest(path)}
        print(
            name, len(candidates), len(t), info["tested"], info["folds"][-1], flush=True
        )
    buf = io.BytesIO()
    np.savez(
        buf,
        days=days,
        codes=tape.raw["codes"],
        t=t,
        c=c,
        age=age,
        known=known,
        early=early,
        normal=normal,
        x=x,
        **scores,
    )
    save(root / PANEL, buf.getvalue())
    meta["panel"] = digest(root / PANEL)
    return meta


if __name__ == "__main__":
    save(DATA / META, json.dumps(train(DATA), indent=2, allow_nan=False).encode())
