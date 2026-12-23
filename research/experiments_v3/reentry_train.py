"""再入场训练。未来五个信号日只影响结算标签，禁止进入行情特征。"""

import hashlib
import json
import math
from pathlib import Path

import numpy as np
from anticipate import Tape
from desk_replay import MissingExitError, replay_desk
from fill_factor_inputs import FILENAME
from fill_factors import MONEY, START, activity
from period_rank import INPUTS
from speed_train import DATA
from start_exit_study import orders, reviewer
from start_exit_train import REFERENCE, frozen, save
from strength_timing import rolling
from youzi_quant.services.short_portfolio import CASH

YEAR = "2021-01-01"
FIELDS = INPUTS + START + MONEY
SCORES = "reentry-scores-v1.json"
TARGETS = ("edge", "growth")


def settle_path(tape: Tape, days: list[str], t: int, plan: dict) -> tuple[int, float]:
    """最多尝试至第六日开盘，继续跟踪到所有持仓实际清算为止。"""
    n = len(days)
    for stop in range(t + 17, n + 17, 16):
        try:
            run = replay_desk(
                days[t:stop], plan, tape, on_close=reviewer(tape, "protect", {})
            )
        except MissingExitError:
            break
        if not run["remaining"]:
            last = tape.days[run["trades"][-1]["exit"]] if run["trades"] else t + 1
            return max(t + 6, last), run["cash"]
        if stop >= n:
            break
    return n, math.nan


def targets(
    tape: Tape, plan: dict, times: np.ndarray, stocks: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """同一信号日共享等待路径，非成交保留为零增量。"""
    raw = tape.raw
    days = list(raw["days"])
    n = len(days)
    known = np.full(len(times), n)
    values = np.full((len(times), 2), np.nan)
    previous = -1
    for row, (t, c) in enumerate(zip(times.tolist(), stocks.tolist(), strict=True)):
        if t + 6 >= n:
            continue
        day = days[t]
        if t != previous:
            future = {d: plan[d] for d in days[t + 1 : t + 6] if d in plan}
            wait_end, wait_cash = settle_path(tape, days, t, future)
            previous = t
        current = {
            day: [
                {
                    "day": day,
                    "code": str(raw["codes"][c]),
                    "price": int(raw["close"][t, c]) / 100,
                    "risk": 3,
                }
            ]
        }
        buy_end, buy_cash = settle_path(tape, days, t, current | future)
        single_end, single_cash = settle_path(tape, days, t, current)
        end = max(wait_end, buy_end, single_end)
        if end < n:
            known[row] = end
            values[row] = (
                100 * math.log(buy_cash / wait_cash),
                100 * math.log(single_cash / CASH),
            )
    if not np.array_equal(np.isfinite(values).all(axis=1), known < n):
        raise ValueError("标签时界错误")
    return known, values


def train(root: Path) -> dict:
    """重用经摘要核对的行情和信号，只导出冻结首名的季度外推分数。"""
    ref, tape = frozen(root)
    path = root / FILENAME
    if hashlib.sha256(path.read_bytes()).hexdigest() != ref["digest"]:
        raise ValueError("原始特征校验失败")
    raw = tape.raw
    days = raw["days"]
    with np.load(path, allow_pickle=False) as data:
        keep = days[data["times"]] >= "2019"
        t, c, x = (data[k][keep] for k in ("times", "stocks", "matrix"))
    if np.any(np.diff(t) < 0):
        raise ValueError("特征日期乱序")
    money, launch = activity(raw, t, c)
    matrix = np.column_stack((x, launch, money))
    plan = orders(tape, ref["daily"]["start_rank"])
    known, values = targets(tape, plan, t, c)
    stats = {
        "pool": len(t),
        "pending": int((known == len(days)).sum()),
        "source": REFERENCE,
    }
    print(stats, flush=True)
    index = {
        d: i
        for i, (d, code) in enumerate(
            zip(days[t].tolist(), raw["codes"][c].tolist(), strict=True)
        )
        if d >= YEAR and ref["daily"]["start_rank"].get(d) == code
    }
    if index.keys() != {d for d in plan if d >= YEAR}:
        raise ValueError("首名预测日期不全")
    training = {}
    predictions = {d: {} for d in index}
    for j, name in enumerate(TARGETS):
        models = []
        scores, meta = rolling(
            days,
            t,
            matrix,
            known,
            values[:, j],
            FIELDS,
            last_models=models,
            first_quarter=YEAR,
        )
        if len(meta["folds"]) != 24 or any(
            f["last"] >= f["start"] for f in meta["folds"]
        ):
            raise ValueError("季度时界未通过")
        blob = models[0].encode()
        save(root / f"research-reentry-{name}-2026Q4.txt", blob)
        meta["last_model"] = hashlib.sha256(blob).hexdigest()
        training[name] = meta
        for d, i in index.items():
            predictions[d][name] = float(scores[i])
        print(name, meta["tested"], len(predictions), flush=True)
    if training["edge"]["folds"] != training["growth"]["folds"]:
        raise ValueError("两组训练时段不一致")
    return {**stats, "training": training, "predictions": predictions}


if __name__ == "__main__":
    result = train(DATA)
    save(
        DATA / SCORES,
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
