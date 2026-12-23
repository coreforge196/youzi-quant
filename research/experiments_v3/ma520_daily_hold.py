"""用同一笔持仓的两次真实结算模拟，训练逐日续持模型。"""

import io
import json
from pathlib import Path

import numpy as np
from anticipate import Tape
from desk_replay import buy_order, quarter, settle
from golden_study import CASH, frozen
from ma520_hold import FEATURES, features, profitable, settle_path, training_plan
from ma520_review_study import RESULT, START
from ma520_train import DATA, digest, rolling, save
from regime_train import environment

AGES = range(4, 10)
FIELDS = (*FEATURES, "age")
MODELS = ("gain", "sign")
PANEL = "ma520-daily-hold-v1.npz"
META = "ma520-daily-hold-v1.json"


def observations(
    tape: Tape, days: list[str], market: np.ndarray, signal: str, code: str
) -> list[tuple]:
    """统一延至第十一日生成训练机会，原风控指令一经产生就停止采样。"""
    entry = tape.days[signal] + 1
    if entry >= len(days) or quarter(days[entry]) != quarter(signal):
        return []
    order = {"day": signal, "price": tape[signal, code][1], "code": code}
    pos = buy_order(
        order, tape[days[entry], code], days[entry], entry, round(CASH * 100), False
    )
    if pos is None:
        return []
    pos.update(due=entry + 11, skip_extension=True)
    rows = []
    path = []
    for t in range(entry, min(len(days), entry + AGES.stop)):
        day = days[t]
        age = t - entry
        bar = tape[day, code]
        if not bar or settle(pos, day, t, bar, False, None) or pos.get("trigger"):
            break
        path.append(pos["value"] / pos["entry_value"])
        if age not in AGES or not bar[3] or bar[4] or not profitable(pos):
            continue
        x = (*features(tape, market, pos, t, path), age)
        left, early = settle_path(tape, days, pos, t, t + 1)
        right, late = settle_path(tape, days, pos, t, t + 2)
        rows.append((t, tape.codes[code], age, max(left, right), early, late, x))
    return rows


def train(root: Path) -> dict:
    """按决策日扩窗，延迟退出未结算的记录仅保留评分。"""
    _, tape = frozen(root)
    days = tape.raw["days"]
    calendar = days.tolist()
    market = environment(tape.raw)
    candidates = training_plan(root, tape)
    rows = [
        r for d, c in candidates for r in observations(tape, calendar, market, d, c)
    ]
    rows.sort(key=lambda r: r[0])
    t, c, age, known, early, late, x = map(np.array, zip(*rows, strict=True))
    gain = late - early
    np.testing.assert_array_equal(known < len(days), np.isfinite(gain))
    meta = {
        "source": digest(root / RESULT),
        "candidates": len(candidates),
        "rows": len(t),
        "models": {},
    }
    scores = {}
    for name in MODELS:
        models = []
        target = np.clip(gain, -10, 10) if name == "gain" else np.sign(gain)
        scores[name], info = rolling(
            days, t, x, known, target, FIELDS, last_models=models, first_quarter=START
        )
        if len(info["folds"]) != 28:
            raise ValueError("预测季度不全")
        path = root / f"ma520-daily-hold-{name}-2026Q4.txt"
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
        late=late,
        x=x,
        **scores,
    )
    save(root / PANEL, buf.getvalue())
    meta["panel"] = digest(root / PANEL)
    return meta


if __name__ == "__main__":
    save(DATA / META, json.dumps(train(DATA), indent=2, allow_nan=False).encode())
