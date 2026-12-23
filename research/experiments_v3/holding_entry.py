"""实验 95～97。只评估全仓入场时的风险，原首名不可递补。"""

import json
import math
import sys
from datetime import date
from pathlib import Path

import numpy as np
from youzi_quant.services.short_portfolio import CASH, MissingExitError

from anticipate import Tape
from desk_replay import replay_desk
from holding_rotation import account
from leader_features import pressure
from period_rank import INPUTS, WINDOWS
from speed_train import DATA, END, dataset, inputs
from strength_timing import rolling
from weak_sector import sample


def outcome(tape: Tape, days: list[str], t: int, c: int) -> tuple[int, float, float]:
    """只有完整退出时，才用原始单仓账本计算最低净值和终值。"""
    n = len(days)
    unknown = (n, math.nan, math.nan)
    if t + 1 >= n:
        return unknown
    order = {
        "day": days[t],
        "code": str(tape.raw["codes"][c]),
        "price": int(tape.raw["close"][t, c]) / 100,
        "risk": 3,
    }
    for stop in (min(t + 12, n), n):
        try:
            run = replay_desk(days[t:stop], {days[t]: [order]}, tape)
        except MissingExitError:
            return unknown
        if run["remaining"]:
            if stop == n:
                return unknown
            continue
        if not run["trades"]:
            return t + 1, 0.0, 0.0
        low = min(row["nav"] for row in run["ledger"])
        loss = 100 * math.log(CASH / low)
        growth = 100 * math.log(run["cash"] / CASH)
        return tape.days[run["trades"][0]["exit"]], loss, growth - loss
    return unknown


def relative(times: np.ndarray, y: np.ndarray) -> np.ndarray:
    """同一天存在未平仓结局时，整日保留缺失，避免从不完整组挑选。"""
    _, start, sizes = np.unique(times, return_index=True, return_counts=True)
    avg = np.add.reduceat(y, start) / sizes
    return y - np.repeat(avg, sizes)


def filter_orders(plan: dict, dates: np.ndarray, codes: np.ndarray, scores: dict) -> dict:
    """风险判断只接收前夜的预测，无法定位原始首名直接报错。"""
    keep = {"fill": plan, "shallow": {}, "reward": {}, "veto": {}}
    pairs = {(day, code): i for i, (day, code) in enumerate(zip(dates, codes, strict=True))}
    for day, orders in plan.items():
        i = pairs[day, orders[0]["code"]]
        loss, net = scores["loss"][i], scores["net"][i]
        if not math.isfinite(loss) or not math.isfinite(net):
            raise ValueError("原首名缺少预测")
        if loss <= 0:
            keep["shallow"][day] = orders
        if net > 0:
            keep["reward"][day] = orders
        if loss <= 0 or net > 0:
            keep["veto"][day] = orders
    return keep


def study(root: Path, plan: dict) -> dict:
    original = json.loads(Path(__file__).with_name("holding_rotation_90.json").read_bytes())
    raw = dataset(root)
    tape = Tape(raw)
    days = raw["days"]
    cal = days.tolist()
    ids, base = inputs(raw)
    rows = sample(raw, ids, base)
    t, c = raw["t"][ids[rows]], raw["c"][ids[rows]]
    if len(t) != 74555:
        raise ValueError("候选池规模不符")
    dates = np.array([(date.fromisoformat(d).weekday(), int(d[-2:])) for d in cal])
    x = np.column_stack((base[rows], pressure(raw, t, c), dates[t]))
    labels = [outcome(tape, cal, i, j) for i, j in zip(t.tolist(), c.tolist(), strict=True)]
    known, loss, net = map(np.asarray, zip(*labels, strict=True))
    scores, training = {}, {}
    for key, target in (("loss", loss), ("net", net)):
        scores[key], training[key] = rolling(days, t, x, known, relative(t, target), INPUTS)
        print(key, training[key]["tested"], flush=True)
    plans = filter_orders(plan, days[t], raw["codes"][c], scores)
    windows = {}
    for window, start, stop in WINDOWS:
        selected = [d for d in cal if start <= d < stop]
        result = {name: account(tape, selected, p, set(), False) for name, p in plans.items()}
        baseline = result["fill"]
        if baseline != original["windows"][window]["fill"]:
            raise ValueError("原首名未复现")
        windows[window] = result

    def improves(w: dict, k: str) -> bool:
        row, ref = w[k]["summary"], w["fill"]["summary"]
        return row["drawdown"] > ref["drawdown"] and all(
            row[m] >= ref[m] for m in ("total", "stress", "trimmed")
        )

    return {
        "revision": "holding-entry-97",
        "end": END,
        "training": training,
        "samples": len(t),
        "signals": {k: len(p) for k, p in plans.items()},
        "windows": windows,
        "improved": {k: all(improves(w, k) for w in windows.values()) for k in plans if k != "fill"},
        "passed": {k: all(w[k]["goals"]["passed"] for w in windows.values()) for k in plans},
    }


if __name__ == "__main__":
    result = study(DATA, json.loads(Path(sys.argv[1]).read_bytes())["plans"]["fill"])
    with Path(sys.argv[2]).open("xb") as stream:
        stream.write((json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode())
    print(result["signals"], result["passed"], result["improved"])
