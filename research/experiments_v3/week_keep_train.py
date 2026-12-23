"""在第 3 个持仓日估计继续持有到第 5 日相对次日开盘退出的净值差。"""

import hashlib
import json
import math
from pathlib import Path

import numpy as np
from anticipate import Tape
from cycle_phase import MOOD, STAGE, stages
from cycle_phase import environment as cycle
from desk_replay import buy_order, quarter, settle
from fill_factor_inputs import FILENAME
from fill_factors import LEADER, leadership
from first_board_inputs import EXAMPLES
from holding_train import FIELDS, features
from leader_features import load_snapshots
from regime_train import environment
from speed_train import DATA, END
from start_exit_train import REFERENCE, finish, frozen, save
from strength_timing import rolling
from youzi_quant.services.short_portfolio import CASH

FILE = "week-keep-train-v1.json"
MODEL = "research-week-keep-2026Q4.txt"
TECH = ("fast8", "slow20", "rsi14", "range5_ratio", "pivot20")
COLUMNS = FIELDS + TECH + MOOD + STAGE + LEADER


def technical(raw: dict, i: int, c: int) -> list[float] | None:
    """21 日连续可比。RSI 按近 14 个价格变动的上涨总额占绝对变动总额计算。"""
    if i < 20:
        return None
    ix = slice(i - 20, i + 1), c
    close, prev, high, low, cash, status = (
        raw[k][ix] for k in ("close", "prev", "high", "low", "amount", "status")
    )
    if not (
        (status == 1)
        & (close > 0)
        & (prev > 0)
        & (cash > 0)
        & (high >= close)
        & (low <= close)
        & (low > 0)
    ).all() or not np.array_equal(prev[1:], close[:-1]):
        return None
    move = np.diff(close[-15:].astype(float))
    total = np.abs(move).sum()
    rsi = 100 * np.maximum(move, 0).sum() / total if total else 50.0
    width = (high - low) / prev
    prior = width[-10:-5].mean()
    ratio = width[-5:].mean() / prior if prior else math.nan
    return [
        close[-1] / close[-8:].mean() - 1,
        close[-1] / close[-20:].mean() - 1,
        rsi,
        ratio,
        close[-1] / close[:-1].max() - 1,
    ]


def paths(tape: Tape, calendar: list[str], i: int, pos: dict) -> tuple[int, float]:
    """当晚复制仓位。只有两条路径均实际退出后标签才成熟。"""
    delayed = pos.copy()
    early = dict(pos, trigger=calendar[i], reason="第三日复判")
    later, hold = finish(tape, calendar, i, delayed)
    sooner, sell = finish(tape, calendar, i, early)
    if not hold or not sell:
        return len(calendar), math.nan
    cash = round(CASH * 100) - pos["paid"]
    return max(later, sooner), 100 * math.log(
        (cash + hold["gross"] - hold["fee"]) / (cash + sell["gross"] - sell["fee"])
    )


def decision(
    tape: Tape, calendar: list[str], context: np.ndarray, t: int, c: int
) -> tuple | None:
    """以信号日 D 对应 D+3 复判。成交后停牌、已触发卖单等均不能借机取消。"""
    i = t + 3
    if i >= len(calendar) or quarter(calendar[t]) != quarter(calendar[t + 1]):
        return None
    code = str(tape.raw["codes"][c])
    order = {
        "day": calendar[t],
        "code": code,
        "price": int(tape.raw["close"][t, c]) / 100,
    }
    pos = buy_order(
        order,
        tape.get((calendar[t + 1], code)),
        calendar[t + 1],
        t + 1,
        round(CASH * 100),
        False,
    )
    if not pos:
        return None
    pos["due"] = t + 5
    for j in range(t + 1, i + 1):
        bar = tape.get((calendar[j], code))
        if (
            not bar
            or settle(pos, calendar[j], j, bar, False, None)
            or pos.get("trigger")
            or pos["deferred"]
        ):
            return None
    tech = technical(tape.raw, i, c)
    if tech is None:
        return None
    state = features(tape, context, i, c, pos) + tech
    known, gain = paths(tape, calendar, i, pos)
    return i, c, state, known, gain


def train(root: Path) -> dict:
    """交易日等权，按复判日所在季度而非信号日所在季度预测。"""
    ref, tape = frozen(root)
    path = root / FILENAME
    if hashlib.sha256(path.read_bytes()).hexdigest() != ref["digest"]:
        raise ValueError("候选输入版本发生变化")
    with np.load(path, allow_pickle=False) as data:
        times, stocks = data["times"], data["stocks"]
    raw = tape.raw
    if np.isin(raw["codes"][stocks], list(EXAMPLES)).any():
        raise ValueError("留出案例进入训练")
    context = environment(raw)
    days = raw["days"]
    calendar = days.tolist()
    observations = []
    for t, c in zip(times.tolist(), stocks.tolist(), strict=True):
        record = decision(tape, calendar, context, t, c)
        if record:
            observations.append(record)
    when, c, states, known, gain = map(np.asarray, zip(*observations, strict=True))
    if not np.array_equal(known < len(days), np.isfinite(gain)):
        raise ValueError("复判成熟日期与收益不一致")
    print("复判股票日", len(when), "未结", int(np.isnan(gain).sum()), flush=True)
    _, market = cycle(raw)
    snaps, mapping = load_snapshots(root / "ashare_pit.duckdb", raw["codes"], END)
    leaders = leadership(raw, when, c, snaps, mapping)
    matrix = np.column_stack((states, market[when], stages(raw, when, c), leaders))
    models = []
    scores, meta = rolling(days, when, matrix, known, gain, COLUMNS, last_models=models)
    if len(meta["folds"]) != 32:
        raise ValueError("复判季度覆盖不足")
    result = {}
    for j in np.flatnonzero(days[when - 3] >= "2019"):
        d = calendar[when[j] - 3]
        code = str(raw["codes"][c[j]])
        if all(
            ref["daily"][name].get(d) != code for name in ("official", "start_rank")
        ):
            continue
        record = {
            "day": calendar[when[j]],
            "score": float(scores[j]),
            "trend": bool(
                states[j, len(FIELDS) + 1] >= 0 and states[j, len(FIELDS) + 2] <= 74
            ),
        }
        result.setdefault(d, {})[code] = record
    blob = models[0].encode()
    save(root / MODEL, blob)
    print("复判末季", meta["folds"][-1], flush=True)
    return {
        "source": REFERENCE,
        "digest": hashlib.sha256(blob).hexdigest(),
        "meta": meta,
        "total": len(when),
        "pending": int(np.isnan(gain).sum()),
        "checks": result,
    }


if __name__ == "__main__":
    save(
        DATA / FILE,
        json.dumps(train(DATA), ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
