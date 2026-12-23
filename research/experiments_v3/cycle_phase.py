"""按主板当日截面和近十日连续价量，记录可在收盘识别的市场阶段。"""

import numpy as np

PHASES = ("未知", "修复", "加速", "分歧", "退潮")
MOOD = (
    "cap_share",
    "cap_change",
    "unsealed",
    "prior_cap_return",
    "repeat_share",
    "prior_cap_loss",
    "chain_share",
    "unknown_phase",
    "repair",
    "acceleration",
    "split",
    "ebb",
)
STAGE = (
    "distance10",
    "age10",
    "active10",
    "turnover5",
    "close_location",
    "expansion",
    "rest",
    "weakening",
    "other",
)


def regime(expanding: bool, median: float) -> int:
    """昨日封板样本不足时不作退潮判断。"""
    if not np.isfinite(median):
        return 0
    if expanding:
        return 2 if median > 0 else 1
    return 3 if median > 0 else 4


def environment(raw: dict) -> tuple[np.ndarray, np.ndarray]:
    """按交易日递推，开收盘超限或最高价不可核实的日线不进入触板统计。"""
    close = raw["close"]
    output = np.full((len(close), len(MOOD)), np.nan)
    phase = np.zeros(len(close), dtype=int)
    prior = np.zeros(close.shape[1], dtype=bool)
    last_share = np.nan
    for i, p in enumerate(close):
        prev, high, low, opening = (
            raw[k][i] for k in ("prev", "high", "low", "opening")
        )
        upper = (prev * 11 + 5) // 10
        lower = (prev * 9 + 5) // 10
        eligible = (
            (raw["status"][i] == 1)
            & (prev > 0)
            & (raw["amount"][i] > 0)
            & (low > 0)
            & (low >= lower)
            & (high <= upper)
            & (high >= np.maximum(p, opening))
            & (low <= np.minimum(p, opening))
        )
        caps = eligible & (p == upper)
        touched = eligible & (high == upper)
        share = caps.sum() / eligible.sum() if eligible.any() else np.nan
        broken = 1 - caps.sum() / touched.sum() if touched.any() else np.nan
        follow = prior & eligible & (prev == close[i - 1]) if i else prior
        median = repeat = loss = np.nan
        if follow.sum() >= 5:
            median = float(np.median((p[follow] - prev[follow]) / prev[follow]))
            repeat = caps[follow].mean()
            loss = (p[follow] * 100 <= prev[follow] * 95).mean()
        chain = (follow & caps).sum() / caps.sum() if caps.any() else np.nan
        phase[i] = regime(caps.sum() >= prior.sum(), median)
        output[i, :7] = [share, share - last_share, broken, median, repeat, loss, chain]
        output[i, 7:] = np.arange(len(PHASES)) == phase[i]
        last_share = share
        prior = caps
    return phase, output


def stages(raw: dict, t: np.ndarray, c: np.ndarray) -> np.ndarray:
    """以今日和前十日为窗口，缺报或断档时不猜测个股阶段。"""
    if t.shape != c.shape or np.any(t < 10):
        raise ValueError("个股阶段历史不足")
    index = t[:, None] - np.arange(10, -1, -1), c[:, None]
    p, prev, cash = (raw[k][index] for k in ("close", "prev", "amount"))
    high, low = raw["high"][t, c], raw["low"][t, c]
    valid = ((raw["status"][index] == 1) & (cash > 0) & (p > 0) & (prev > 0)).all(
        axis=1
    )
    valid &= (
        (prev[:, 1:] == p[:, :-1]).all(axis=1)
        & (high >= p[:, -1])
        & (low <= p[:, -1])
        & (low > 0)
    )
    active = (p[:, -10:] * 100 >= prev[:, -10:] * 103) & (cash[:, -10:] >= 1e8)
    age = np.where(active.any(axis=1), active[:, ::-1].argmax(axis=1), 10)
    peak = p[:, :-1].max(axis=1)
    normal = cash[:, -6:-1].mean(axis=1)
    amount = cash[:, -1]
    last = p[:, -1]
    expansion = (last > peak) & (amount > normal)
    rest = active.any(axis=1) & (last <= prev[:, -1]) & (amount < normal)
    weakening = (last < prev[:, -1]) & (amount >= normal)
    location = np.where(high > low, (last - low) / np.maximum(high - low, 1), 0.5)
    result = np.column_stack(
        (
            last / np.maximum(peak, 1) - 1,
            age,
            active.sum(axis=1),
            amount / np.maximum(normal, 1),
            location,
            expansion,
            rest,
            weakening,
            ~(expansion | rest | weakening),
        )
    )
    result[~valid] = np.nan
    return result
