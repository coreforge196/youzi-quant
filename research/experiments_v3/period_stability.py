"""实验 83～85。限制极端盈利对补位排序的影响，并逐笔复核。"""

import json
import math
import sys
from pathlib import Path

import numpy as np
from youzi_quant.services.short_portfolio import CASH

from anticipate import Tape
from desk_replay import replay_desk
from period_rank import INPUTS, WINDOWS, evaluate
from period_sector import reproduce
from speed_train import DATA, END
from strength_timing import rolling
from weak_sector import orders


def targets(week: np.ndarray, month: np.ndarray) -> dict[str, np.ndarray]:
    """仅限制盈利，亏损保留原值。尚未成熟的结局保留缺失。"""
    pair = np.column_stack((week, month))
    return {
        "capped": np.minimum(pair, 100 * math.log1p(0.10)).mean(axis=1),
        "sign": np.sign(pair).mean(axis=1),
    }


def sensitivity(tape: Tape, days: list[str], plan: dict, base: dict, benchmark: float) -> dict:
    """对每个实际买到的补位信号单独重跑，避免直接减去盈利忽略持仓占用。"""
    if any(plan.get(day) != order for day, order in base.items()):
        raise ValueError("覆盖了原有首名")
    run = replay_desk(days, plan, tape)
    filled = [tr["signal"] for tr in run["trades"] if tr["signal"] not in base]
    if run["remaining"]:
        # 最后平仓前的委托不可能构成期末新仓。逐日截断确认期末首次占仓日。
        last = run["trades"][-1]["exit"] if run["trades"] else days[0]
        for i in range(days.index(last) + 1, len(days)):
            signal = days[i - 1]
            if signal in plan and replay_desk(days[: i + 1], plan, tape)["remaining"]:
                if signal not in base:
                    filled.append(signal)
                break
    returns = []
    for day in filled:
        reduced = plan.copy()
        del reduced[day]
        nav = replay_desk(days, reduced, tape)["ledger"][-1]["nav"]
        returns.append((nav / CASH - 1) * 100)
    return {
        "filled": len(returns),
        "min": min(returns, default=None),
        "max": max(returns, default=None),
        "no_gain": sum(v <= benchmark + 1e-9 for v in returns),
    }


def study(root: Path) -> dict:
    report, tape, controls, data = reproduce(root)
    expected = json.loads(Path(__file__).with_name("period_sector_82.json").read_bytes())
    if json.loads(json.dumps(report, allow_nan=False)) != expected:
        raise ValueError("实验 80～82 复现失败")
    days = tape.raw["days"]
    t, c, x = data["times"], data["stocks"], data["matrix"]
    scores, training = {}, {}
    for key, y in targets(data["week"], data["month"]).items():
        scores[key], training[key] = rolling(days, t, x, data["known"], y, INPUTS)
        if training[key]["folds"] != expected["training"]["week"]["folds"]:
            raise ValueError("训练时界不一致")
    scores["both"] = np.where(scores["sign"] > 0, scores["capped"], 0.0)
    test = days[t] >= "2019"
    plans = {k: controls[k] for k in ("switch", "fill")}
    for key, score in scores.items():
        values = data["original"][test].copy()
        values[:, 1] = values[:, 3] = score[test]
        selected = orders(days[t[test]], tape.raw["codes"][c[test]], x[test], values)[0]
        plans[key] = selected["only"] | plans["switch"]
    windows = evaluate(tape, plans)
    audit = {}
    for name, start, stop in WINDOWS:
        cal = [d for d in days.tolist() if start <= d < stop]
        reference = windows[name]["switch"]["summary"]["total"]
        audit[name] = {
            key: sensitivity(tape, cal, plan, plans["switch"], reference)
            for key, plan in plans.items()
            if key != "switch"
        }
    return {
        "revision": "period-stability-85",
        "end": END,
        "training": training,
        "samples": len(t),
        "windows": windows,
        "audit": audit,
        "passed": {k: all(v[k]["goals"]["passed"] for v in windows.values()) for k in plans},
    }


if __name__ == "__main__":
    result = study(DATA)
    with Path(sys.argv[1]).open("xb") as out:
        out.write((json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode())
    print(result["passed"])
