"""五二零训练集。只用当时已知的日线构造特征，独立撮合记录真实退出时点。"""

import io
import math
from pathlib import Path

import numpy as np
from anticipate import Tape
from golden_study import (
    CASH,
    DATA,
    EXAMPLES,
    buy_order,
    eligible,
    float_value,
    frozen,
    indicators,
    liquidity,
    quarter,
    save,
    settle,
    timing,
)
from leader_features import FLOW, load_snapshots, pressure

FILE = "ma520-sample-v1.npz"
BASE = (
    "price",
    "amount",
    "change",
    "r5",
    "r20",
    "ma_gap",
    "ma5",
    "ma20",
    "volume",
    "dry",
    "fresh",
)
FIELDS = (
    BASE
    + (
        "ma_slope",
        "distance",
        "gap",
        "body",
        "macd",
        "delta",
        "near",
        "early",
        "red",
        "turn",
        "float_cap",
        "range5",
        "range20",
        "up_share",
        "active_days",
        "market",
        "sector",
        "relative",
        "sector_strong",
        "sector_amount",
        "prior_burst",
        "contraction",
    )
    + FLOW
)


def label(
    tape: Tape, days: list[str], i: int, code: str, price: float
) -> tuple[int, float, float]:
    """依次返回结算时点、独立账户对数增长、实投净收益率。未成交与持仓缺报分开。"""
    unknown = (len(days), math.nan, math.nan)
    if i + 1 >= len(days):
        return unknown
    day, entry = days[i : i + 2]
    unfilled = (i + 1, 0.0, math.nan)
    if quarter(day) != quarter(entry):
        return unfilled
    order = {"day": day, "price": price, "code": code}
    pos = buy_order(order, tape[entry, code], entry, i + 1, round(CASH * 100), False)
    if not pos:
        return unfilled
    for k in range(i + 1, len(days)):
        bar = tape[days[k], code]
        if not bar:
            return unknown
        trade = settle(pos, days[k], k, bar, False, None)
        if trade:
            return k, 100 * math.log1p(trade["profit"] / CASH), trade["net"]
    return unknown


def industry(raw: dict, t: int, j: np.ndarray, sectors: np.ndarray) -> tuple:
    """当日有效同行业上涨比例、相对大盘强度、涨幅至少 3% 的股票占比与成交额占比。"""
    price, prev, amt = (raw[k][t] for k in ("close", "prev", "amount"))
    ok = (raw["status"][t] == 1) & (prev > 0) & (amt > 0)
    up = price > prev
    market = up[ok].mean()
    ids = sectors[j]

    def sums(values: np.ndarray) -> np.ndarray:
        return np.bincount(
            sectors[ok], weights=values[ok], minlength=int(sectors.max()) + 1
        )[ids]

    n = sums(ok)
    n[(ids == 0) | (n < 6)] = np.nan
    share = sums(up) / n
    ratio = amt[j] / np.maximum(1, sums(amt))
    ratio[np.isnan(n)] = np.nan
    return (
        np.full(len(j), market),
        share,
        share - market,
        sums(price * 100 >= prev * 103) / n,
        ratio,
    )


def inputs(root: Path, raw: dict) -> tuple:
    """严格复用金叉实验的均线池，快照从下一日才允许使用。"""
    p = raw["close"]
    vol, turn = liquidity(root, raw)
    length = eligible(dict(raw, volume=vol))
    traces = []
    indicators(dict(raw, valid=length > 0), trace=traces)
    snaps, table = load_snapshots(
        root / "ashare_pit.duckdb", raw["codes"], str(raw["days"][-1])
    )
    vintage = np.searchsorted(snaps, raw["days"], side="left") - 1
    allowed = ~np.isin(raw["codes"], list(EXAMPLES))
    times, stocks, features, sub = [], [], [], []
    for i in range(59, len(p)):
        j = np.flatnonzero(
            allowed
            & (length[i] >= 60)
            & (p[i] >= 100)
            & (p[i] <= 1000)
            & (raw["amount"][i] >= 5e7)
        )
        j = j[p[i - 4 : i + 1, j].sum(axis=0) * 4 > p[i - 19 : i + 1, j].sum(axis=0)]
        if not len(j):
            continue
        hist = np.array(traces[i - 3 : i + 1])[:, j]
        f = timing(p[i - 20 : i + 1, j], hist)
        close = p[i, j]
        prev = raw["prev"][i, j]
        amount = raw["amount"][i - 19 : i + 1, j]
        ma5 = p[i - 4 : i + 1, j].mean(axis=0)
        ma20 = p[i - 19 : i + 1, j].mean(axis=0)
        v = vol[i, j] / vol[i - 5 : i, j].mean(axis=0)
        dry = vol[i - 4 : i + 1, j].sum(axis=0) / vol[i - 9 : i - 4, j].sum(axis=0)
        pct = turn[i, j]
        span = (raw["high"][i - 19 : i + 1, j] - raw["low"][i - 19 : i + 1, j]) / raw[
            "prev"
        ][i - 19 : i + 1, j]
        daily = p[i - 19 : i + 1, j] / raw["prev"][i - 19 : i + 1, j]
        burst = (daily * 100 >= 103) & (amount >= 1e8)
        opening = raw["opening"][i, j]
        sectors = (
            table[vintage[i]] if vintage[i] >= 0 else np.zeros(p.shape[1], dtype=int)
        )
        matrix = np.column_stack(
            (
                close / 100,
                amount[-1] / 1e8,
                close / prev - 1,
                close / p[i - 5, j] - 1,
                close / p[i - 20, j] - 1,
                ma5 / ma20 - 1,
                close / ma5 - 1,
                close / ma20 - 1,
                v,
                dry,
                f["fresh"],
                ma5 / p[i - 5 : i, j].mean(axis=0) - 1,
                close / p[i - 20 : i, j].max(axis=0) - 1,
                opening / prev - 1,
                (close - opening) / prev,
                hist[-1] / close,
                (hist[-1] - hist[-2]) / close,
                f["near"],
                f["early"],
                f["red"],
                pct,
                float_value(close / 100, vol[i, j], pct),
                span[-5:].mean(axis=0),
                span.mean(axis=0),
                (amount * (daily > 1)).sum(axis=0) / amount.sum(axis=0),
                burst.sum(axis=0),
                *industry(raw, i, j, sectors),
                burst[:-5].sum(axis=0),
                vol[i - 3 : i, j].mean(axis=0) / vol[i - 8 : i - 3, j].mean(axis=0),
            )
        )
        times.append(np.full(len(j), i, dtype=np.int32))
        stocks.append(j)
        features.append(matrix.astype(np.float32))
        sub.append(
            f["fresh"]
            & (f["near"] | f["red"])
            & (v >= 1.2)
            & (v <= 2.5)
            & (close >= prev)
        )
    t, c = np.concatenate(times), np.concatenate(stocks)
    extra = np.vstack(
        [
            pressure(raw, t[k : k + 25000], c[k : k + 25000])
            for k in range(0, len(t), 25000)
        ]
    )
    x = np.column_stack((np.vstack(features), extra))
    if x.shape != (len(t), len(FIELDS)) or np.isinf(x).any():
        raise ValueError("特征列或取值异常")
    return t, c, x, np.concatenate(sub)


def prepare(root: Path) -> None:
    """导出独立样本，保留未结记录和训练清单。"""
    _, tape = frozen(root)
    raw = tape.raw
    t, c, x, sub = inputs(root, raw)
    print("建样", x.shape, flush=True)
    days = raw["days"].tolist()
    codes = raw["codes"].tolist()
    values = np.empty((len(t), 3))
    for k, (i, j) in enumerate(zip(t.tolist(), c.tolist(), strict=True)):
        values[k] = label(tape, days, i, codes[j], float(raw["close"][i, j]) / 100)
        if k % 300000 == 0:
            print(k, flush=True)
    data = io.BytesIO()
    np.savez(
        data,
        t=t,
        c=c,
        x=x,
        sub=sub,
        known=values[:, 0].astype(int),
        growth=values[:, 1],
        net=values[:, 2],
        fields=np.array(FIELDS),
        days=raw["days"],
        codes=raw["codes"],
    )
    save(root / FILE, data.getvalue())


if __name__ == "__main__":
    prepare(DATA)
