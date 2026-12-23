"""盘后缩量回踩条件。仅根据当前及此前交易日的行情识别观察形态。"""

from datetime import date
from math import isfinite

import numpy as np

from youzi_quant.screening.universe import board_reason, risk_name


def identify(
    x: np.ndarray, close: np.ndarray, prev: np.ndarray, amount: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """首 22 列与实验 19 一致，价量切片按时间递增，含当日共 11 日。"""
    shape = (len(x), 11)
    if x.shape != (len(x), 22) or any(m.shape != shape for m in (close, prev, amount)):
        raise ValueError("缩量回踩输入未对齐")
    match, active, draw = conditions(
        close, prev, amount, x[:, 2], x[:, 3], x[:, 5], x[:, 11]
    )
    return match & np.isfinite(x[:, 18]), np.column_stack((x, active, draw))


def conditions(
    close: np.ndarray,
    prev: np.ndarray,
    amount: np.ndarray,
    r5: np.ndarray,
    r20: np.ndarray,
    ratio: np.ndarray,
    ma20: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """共享训练与个股的价量判断，单价为分，金额为元。"""
    if any(np.any(a <= 0) or not np.isfinite(a).all() for a in (close, prev, amount)):
        raise ValueError("缩量回踩窗口存在无效行情")
    active = (
        (close[:, :-1] * 100 >= prev[:, :-1] * 103) & (amount[:, :-1] >= 1e8)
    ).sum(axis=1)
    top = close[:, -6:-1].max(axis=1)
    last = close[:, -1]
    draw = 1 - last / top
    match = (
        (last >= 100)
        & (last <= 1000)
        & (last <= prev[:, -1])
        & (amount[:, -1] >= 5e7)
        & (r5 <= 0.05)
        & (r20 <= 0.12)
        & (np.abs(ma20) <= 0.05)
        & (ratio < 1)
        & (active > 0)
        & (last * 100 <= top * 99)
        & (last * 100 >= top * 94)
    )
    return match, active, draw


def usable(row: tuple) -> bool:
    """旧库缺少上市日、金额或某日价量时不补造历史。"""
    (
        day,
        close,
        ref,
        trading,
        st,
        volume,
        name,
        _,
        high,
        low,
        opening,
        amount,
        listed,
    ) = row
    if trading != 1 or st != 0 or risk_name(name or "") or not listed:
        return False
    if not all(
        v is not None and isfinite(v) and v > 0
        for v in (close, ref, volume, high, low, opening, amount)
    ):
        return False
    try:
        age = (date.fromisoformat(day) - date.fromisoformat(listed)).days
    except (TypeError, ValueError):
        return False
    return age >= 90 and low <= close <= high


def observations(history: list, code: str) -> list[dict]:
    """逐日核对近 20 个交易日，只展示当时可知的形态，不使用次日表现筛选。"""
    if board_reason(code):
        return []
    window = history[-79:]
    streak = 0
    matches = []
    for i, row in enumerate(window):
        if not usable(row):
            streak = 0
            continue
        if streak and round(row[2] * 100) != round(window[i - 1][1] * 100):
            streak = 0
        streak += 1
        if streak < 60:
            continue
        sample = window[i - 20 : i + 1]
        close, prev, volume, cash = np.asarray(
            [[r[1], r[2], r[5], r[11]] for r in sample], dtype=float
        ).T
        price = np.rint(close * 100).astype(np.int64)
        ref = np.rint(prev * 100).astype(np.int64)
        # 与训练输入相同的精度，防止边界处发生漂移。
        features = np.array(
            [
                [
                    price[-1] / price[-6] - 1,
                    price[-1] / price[0] - 1,
                    volume[-1] / volume[-6:-1].mean(),
                    price[-1] / price[-20:].mean() - 1,
                ]
            ],
            dtype=np.float32,
        )
        match, active, draw = conditions(
            price[None, -11:], ref[None, -11:], cash[None, -11:], *features.T
        )
        if match[0]:
            matches.append(
                {
                    "day": row[0],
                    "ratio": float(features[0, 2]),
                    "active": int(active[0]),
                    "draw": float(draw[0]),
                    "high": float(price[-6:-1].max() / 100),
                }
            )
    return matches
