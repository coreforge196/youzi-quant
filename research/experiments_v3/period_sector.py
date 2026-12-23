"""实验 80～82。以同日行业和趋势合格池检验弱市短线机会。"""

import json
import sys
from datetime import date
from pathlib import Path

import numpy as np

from anticipate import Tape
from leader_features import pressure
from period_rank import INPUTS, controls, evaluate, event_labels
from speed_train import DATA, END, dataset, inputs
from strength_timing import coverage_end, empty_windows, rolling
from weak_sector import infer, orders, sample


def opportunity(tape: Tape, t: np.ndarray, c: np.ndarray, known: np.ndarray, start: str) -> dict:
    """所有真实成交结局晚于买入日，未知交易也先覆盖，保证只高估可持仓范围。"""
    days = tape.raw["days"].tolist()
    left = int(np.searchsorted(days, start))
    mask = np.zeros(len(days), dtype=bool)
    eligible = (t >= left) & (known > t + 1)
    for i, j in zip(t[eligible].tolist(), c[eligible].tolist(), strict=True):
        code = str(tape.raw["codes"][j])
        mask[i + 1 : coverage_end(tape, days, i + 1, code) + 1] = True
    return empty_windows(days[left:], mask[left:])


def reproduce(root: Path, *, last_models: list[str] | None = None,
              factor_inputs: bool = False) -> tuple[dict, Tape, dict, dict]:
    rotation = controls(root)
    reference = json.loads(Path(__file__).with_name("period_rank_75.json").read_bytes())
    raw = dataset(root)
    ids, base = inputs(raw)
    rows = sample(raw, ids, base)
    tape = Tape(raw)
    days = raw["days"]
    calendar = days.tolist()
    indices = ids[rows]
    t, c = raw["t"][indices], raw["c"][indices]
    matrix = np.column_stack((base[rows], pressure(raw, t, c)))
    original = infer(root, raw, ids, rows, matrix)
    dates = np.array([(date.fromisoformat(d).weekday(), int(d[-2:])) for d in calendar])
    x = np.column_stack((matrix, dates[t]))
    strong = matrix[:, INPUTS.index("breadth")] > 0.5
    if strong.sum() != reference["samples"]:
        raise ValueError("原强市池规模发生变化")
    labels = [event_labels(tape, calendar, i, j) for i, j in zip(t.tolist(), c.tolist(), strict=True)]
    known, week, month, growth = map(np.asarray, zip(*labels, strict=True))
    test = days[t] >= "2019"
    scores, training = {}, {}
    for key, target in (("week", week), ("month", month)):
        scores[key], training[key] = rolling(days, t, x, known, target, INPUTS, last_models=last_models)
        print(key, training[key]["tested"], flush=True)
    values = original[test].copy()
    values[:, 1] = values[:, 3] = np.minimum(scores["week"][test], scores["month"][test])
    selected = orders(days[t[test]], raw["codes"][c[test]], matrix[test], values)[0]
    if selected["flow"].keys() & selected["only"].keys():
        raise ValueError("强弱市场划分重叠")
    plans = {
        "switch": rotation,
        "strong": selected["flow"],
        "sector": selected["sector"],
        "fill": selected["only"] | rotation,
    }
    windows = evaluate(tape, plans)
    for key, groups in windows.items():
        if groups["switch"] != reference["windows"][key]["switch"]:
            raise ValueError("原季度择优对照不符")
        groups["joint"] = reference["windows"][key]["joint"]
    constraints = {
        k: opportunity(tape, t, c, known, start) for k, start in (("full", "2019"), ("recent", "2024"))
    }
    report = {
        "revision": "period-sector-82",
        "end": END,
        "samples": len(t),
        "training": training,
        "windows": windows,
        "coverage": constraints,
        "weak_days": len(selected["only"]),
        "passed": {k: all(v[k]["goals"]["passed"] for v in windows.values()) for k in plans},
    }

    data = {
        "times": t,
        "stocks": c,
        "matrix": x,
        "known": known,
        "week": week,
        "month": month,
        "original": original,
    }
    if factor_inputs:
        data.update(period_scores=scores, growth=growth)
    return report, tape, plans, data


def study(root: Path) -> dict:
    return reproduce(root)[0]


if __name__ == "__main__":
    result = study(DATA)
    with Path(sys.argv[1]).open("xb") as out:
        out.write((json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode())
    print(result["passed"])
