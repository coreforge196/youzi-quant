"""复核原方向首名提前腾出现金的价值，比较同一天的两条净值。"""

import io
import json
from pathlib import Path

import numpy as np
from anticipate import Tape
from desk_replay import check_exit, replay_desk
from golden_study import CASH, frozen, orders
from ma520_hold import AGES, FEATURES, MANIFEST, PANEL, RESULT, START
from ma520_review_study import BASE
from ma520_train import DATA, digest, rolling, save

FILE = "ma520-reinvest-v1.npz"
META = "ma520-reinvest-v1.json"


def capital_gap(
    tape: Tape, days: list[str], plan: dict, t: int, code: str, age: int
) -> tuple[float, float]:
    """分数标签按同一估值日比较。新首名最早是按期卖出日收盘才知道的。"""
    segment = days[t - age - 1 : t + 5]
    if len(segment) != age + 6:
        return np.nan, np.nan
    signal = segment[0]
    original = orders(tape, {signal: code})
    next_plan = {d: plan[d] for d in segment[age + 2 : -1] if d in plan}

    def value(delay: int, follow: bool) -> float:
        def exit_rule(pos: dict, day: str, i: int) -> None:
            if pos["signal"] == signal:
                pos["skip_extension"] = True
                pos["due"] = pos["entered"] + age + delay
            check_exit(pos, day)

        picks = {**original, **next_plan} if follow else original
        run = replay_desk(segment, picks, tape, exit_rule=exit_rule)
        return run["ledger"][-1]["nav"]

    idle = value(4, False) - value(1, False)
    active = value(4, True) - value(1, True) if next_plan else idle
    return 100 * idle / CASH, 100 * active / CASH


def train(root: Path) -> dict:
    """逐日可知性取两个原平仓时点与统一估值时点的最大值。"""
    _, tape = frozen(root)
    manifest = json.loads((root / MANIFEST).read_bytes())
    if manifest["panel"] != digest(root / PANEL) or manifest["source"] != digest(
        root / RESULT
    ):
        raise ValueError("上一轮持仓样本不符")
    with np.load(root / PANEL, allow_pickle=False) as b:
        t, c, age, known, x = (b[k] for k in ("t", "code", "age", "known", "x"))
    parent = json.loads((root / RESULT).read_bytes())
    plan = orders(tape, parent["plans"][BASE])
    days = tape.raw["days"]
    calendar = days.tolist()
    codes = tape.raw["codes"].tolist()
    gaps = np.array(
        [
            capital_gap(tape, calendar, plan, i, codes[j], a)
            for i, j, a in zip(t.tolist(), c.tolist(), age.tolist(), strict=True)
        ]
    )
    known = np.minimum(len(days), np.maximum(known, t + 4))
    if not np.isfinite(gaps[known < len(days)]).all():
        raise ValueError("结算时点与标签冲突")
    meta = {
        "parent": digest(root / MANIFEST),
        "source": digest(root / RESULT),
        "models": {},
    }
    score = np.full(len(t), np.nan)
    for at in AGES:
        mask = age == at
        files = []
        score[mask], info = rolling(
            days,
            t[mask],
            x[mask],
            known[mask],
            np.clip(gaps[mask, 1], -10, 10),
            FEATURES,
            last_models=files,
            first_quarter=START,
        )
        if len(info["folds"]) != 28:
            raise ValueError("复核季度缺失")
        model = root / f"ma520-reinvest-{at}-2026Q4.txt"
        save(model, files[0].encode())
        meta["models"][str(at)] = {"training": info, "model": digest(model)}
        print(at, info["folds"][-1], flush=True)
    buf = io.BytesIO()
    np.savez(buf, t=t, code=c, age=age, score=score, known=known, gaps=gaps)
    save(root / FILE, buf.getvalue())
    meta["panel"] = digest(root / FILE)
    return meta


if __name__ == "__main__":
    save(DATA / META, json.dumps(train(DATA), allow_nan=False, indent=2).encode())
