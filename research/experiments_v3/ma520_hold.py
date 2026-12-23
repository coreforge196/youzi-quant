"""用同一笔持仓在不同到期日的实际收益差训练续持模型。"""

import io
import json
from pathlib import Path

import numpy as np
from anticipate import Tape
from desk_replay import buy_order, quarter, settle
from golden_study import CASH, frozen
from ma520_review import FILE_OUT, INFO, START
from ma520_review_study import BASE, RESULT
from ma520_train import DATA, digest, rolling, save
from regime_train import environment
from youzi_quant.services.exit_features import FEATURES, holding_features

SOURCES = (BASE, "joint", "official", "pair")
AGES = (4, 7)
PANEL = "ma520-hold-v1.npz"
MANIFEST = "ma520-hold-v1.json"


def profitable(pos: dict) -> bool:
    """估值相同视为平手，防止逐日复利舍入引起分歧。"""
    return pos["value"] > pos["entry_value"] * (1 + 1e-10)


def settle_path(
    tape: Tape, days: list[str], pos: dict, now: int, due: int
) -> tuple[int, float]:
    """在复制的持仓上改到期日。风控、涨跌停与延期沿用原撮合器。"""
    trial = {**pos, "due": due}
    for i in range(now + 1, len(days)):
        day = days[i]
        bar = tape[day, trial["code"]]
        if not bar:
            break
        trade = settle(trial, day, i, bar, False, None)
        if trade:
            return i, trade["net"]
    return len(days), np.nan


def features(
    tape: Tape, market: np.ndarray, pos: dict, t: int, path: list[float]
) -> np.ndarray:
    """使用模拟盘共用的持仓特征。"""
    return holding_features(tape.raw, tape.codes[pos["code"]], market, pos["peak"], t, path)


def observe(
    tape: Tape, days: list[str], market: np.ndarray, signal: str, code: str
) -> list[tuple]:
    """第二次复核使用统一延至第八日的路径，不按后来是否卖出删选样本。"""
    entry = tape.days[signal] + 1
    if entry >= len(days) or quarter(days[entry]) != quarter(signal):
        return []
    order = {"day": signal, "price": tape[signal, code][1], "code": code}
    pos = buy_order(
        order, tape[days[entry], code], days[entry], entry, round(CASH * 100), False
    )
    if not pos:
        return []
    path = []
    rows = []
    for t in range(entry, min(len(days), entry + 8)):
        age = t - entry
        day = days[t]
        bar = tape[day, code]
        if not bar or settle(pos, day, t, bar, False, None) or pos.get("trigger"):
            break
        path.append(pos["value"] / pos["entry_value"])
        if age == 4:
            pos["due"] = entry + 8
        if age not in AGES or not bar[3] or bar[4] or not profitable(pos):
            continue
        x = features(tape, market, pos, t, path)
        left, early = settle_path(tape, days, pos, t, t + 1)
        right, late = settle_path(tape, days, pos, t, t + 4)
        rows.append((t, age, tape.codes[code], max(left, right), early, late, x))
    return rows


def training_plan(root: Path, tape: Tape) -> list[tuple[str, str]]:
    """合并逐季前十和四组首名。同一信号、同股只学习一次。"""
    ref = json.loads((root / RESULT).read_bytes())
    meta = json.loads((root / INFO).read_bytes())
    if ref["training"] != digest(root / INFO) or meta["scores"] != digest(
        root / FILE_OUT
    ):
        raise ValueError("上轮预测清单不符")
    with np.load(root / FILE_OUT, allow_pickle=False) as b:
        for key in ("days", "codes"):
            np.testing.assert_array_equal(b[key], tape.raw[key])
        candidates = set(
            zip(b["days"][b["t"]].tolist(), b["codes"][b["c"]].tolist(), strict=True)
        )
    for name in SOURCES:
        candidates.update((d, c) for d, c in ref["plans"][name].items() if d >= "2019")
    return sorted(candidates)


def train(root: Path) -> dict:
    """按决策日训练，只有两条路径都结算后标签才可用。"""
    _, tape = frozen(root)
    days = tape.raw["days"]
    calendar = days.tolist()
    market = environment(tape.raw)
    candidates = training_plan(root, tape)
    rows = [r for d, c in candidates for r in observe(tape, calendar, market, d, c)]
    rows.sort(key=lambda r: r[0])
    t, age, code, known, early, late, x = map(np.array, zip(*rows, strict=True))
    np.testing.assert_array_equal(known < len(days), np.isfinite(late - early))
    score = np.full(len(t), np.nan)
    manifest = {
        "source": digest(root / RESULT),
        "candidates": len(candidates),
        "models": {},
    }
    for at in AGES:
        mask = age == at
        target = np.clip(late[mask] - early[mask], -10, 10)
        files = []
        score[mask], meta = rolling(
            days,
            t[mask],
            x[mask],
            known[mask],
            target,
            FEATURES,
            last_models=files,
            first_quarter=START,
        )
        if len(meta["folds"]) != 28:
            raise ValueError("续持模型季度数异常")
        file = root / f"ma520-hold-{at}-2026Q4.txt"
        save(file, files[0].encode())
        manifest["models"][str(at)] = {"training": meta, "model": digest(file)}
        print(at, meta["tested"], meta["folds"][-1], flush=True)
    buf = io.BytesIO()
    np.savez(
        buf,
        t=t,
        code=code,
        age=age,
        score=score,
        x=x,
        known=known,
        early=early,
        late=late,
    )
    save(root / PANEL, buf.getvalue())
    manifest["panel"] = digest(root / PANEL)
    return manifest


if __name__ == "__main__":
    save(DATA / MANIFEST, json.dumps(train(DATA), allow_nan=False, indent=2).encode())
