"""五日线上穿、MACD 初期和流通盘的共用收盘条件。"""

from pathlib import Path

import numpy as np

from youzi_quant.repositories import turnover
from youzi_quant.services import flow_score
from youzi_quant.services.flow_features import extend


def float_value(price: np.ndarray, volume: np.ndarray, turn: np.ndarray) -> np.ndarray:
    """价格为元、成交量为股、换手为百分点，输出估算流通市值亿元。"""
    valid = np.isfinite(turn) & (turn > 0) & (volume > 0) & (price > 0)
    return np.divide(
        price * volume, turn * 1e6, out=np.full(price.shape, np.nan), where=valid
    )


def timing(close: np.ndarray, hist: np.ndarray) -> dict[str, np.ndarray]:
    """以同单位的最近 21 个收盘和 4 根 MACD 柱计算，收盘窗口从远到近。"""
    a, b, c, d = hist[-4:]
    above = close[-5:].sum(axis=0) * 4 > close[-20:].sum(axis=0)
    prior = close[-6:-1].sum(axis=0) * 4 > close[-21:-1].sum(axis=0)
    near = (d <= 0) & (d >= -0.002 * close[-1]) & (d > c) & (c > b)
    cross = (c <= 0) & (d > 0)
    early = cross | ((d > c) & (c > 0) & ((b <= 0) | ((c > b) & (b > 0) & (a <= 0))))
    return {
        "above": above,
        "fresh": above & ~prior,
        "near": near,
        "cross": cross,
        "early": early,
        "red": d > 0,
        "dead": (c >= 0) & (d < 0),
    }


def medium(cap: np.ndarray, turn: np.ndarray) -> np.ndarray:
    """研究用流通盘条件，不能据此判断具体资金身份。"""
    return (cap >= 20) & (cap <= 150) & (turn >= 1)


def describe(
    flags: dict[str, np.ndarray], hist: np.ndarray, j: int, dates: np.ndarray
) -> str:
    """将死叉与红柱缩短区分开，交叉日期只取当前可见的连续记录。"""
    if flags["dead"][j]:
        return "当日死叉"
    if flags["cross"][j]:
        return "当日金叉"
    if flags["near"][j]:
        return "临近金叉，未确认"
    if hist[-1, j] <= 0:
        return "尚未金叉"
    if flags["early"][j]:
        return "金叉初期，红柱放大"
    crossings = np.flatnonzero((hist[:-1, j] <= 0) & (hist[1:, j] > 0))
    stamp = f"{str(dates[crossings[-1] + 1])[5:]} 金叉，" if len(crossings) else ""
    return stamp + ("红柱缩短" if hist[-1, j] < hist[-2, j] else "已过启动期")


def screen(
    root: Path, day: str, listed: set[str], inspect: set[str]
) -> tuple[list[dict], dict[str, str]]:
    """与独立研究同口径，显示放量状态，不将收盘观察升级为交易信号。"""
    data = turnover.readings(root, day)
    model, warm = flow_score.load_package(root, day)
    rows, names = flow_score.read(root, model["anchor"], day)
    trace = []
    bars, state, codes, _ = extend(warm, rows, trace=trace)
    dates = np.unique(rows["day"])
    if len(trace) < 4 or str(dates[-1]) != day:
        raise ValueError("金叉观察缺少同步日线")
    p = bars["close"]
    hist = np.stack(trace)
    flags = timing(p[-21:], hist)
    vol = bars["volume"]
    last = p[-1]
    pct = np.full(len(codes), np.nan)
    for j, code in enumerate(codes):
        record = data.get(code)
        if record and record[:2] == (last[j], vol[-1, j]):
            pct[j] = record[2]
    cap = float_value(last / 100, vol[-1], pct)
    valid = (
        (state["length"] >= 60)
        & (last >= 100)
        & (last <= 1000)
        & (bars["amount"][-1] >= 5e7)
    )
    initial = flags["near"] | flags["early"]
    # 额外保留均线今日上穿时的既有金叉，只有选择宽口径组合时才展示。
    match = valid & flags["above"] & (initial | (flags["fresh"] & flags["red"]))
    watch = []
    notes = {}
    for j in np.flatnonzero(match | np.isin(codes, list(inspect))):
        code = str(codes[j])
        if not flow_score._visible(code, names.get(code, ""), listed):
            continue
        phase = (
            describe(flags, hist, j, dates)
            if state["length"][j] >= 60
            else "模型连续行情不足60日，交叉见个股行情"
        )
        size = (
            f"流通约 {cap[j]:.1f} 亿，换手 {pct[j]:.2f}%"
            if np.isfinite(cap[j])
            else "流通市值待核"
        )
        if code in inspect:
            notes[code] = f"MACD {phase} · {size}"
        if not match[j]:
            continue
        ratio = float(vol[-1, j] / vol[-6:-1, j].mean())
        change = float(last[j] / bars["prev"][-1, j] - 1)
        expanded = 1.2 <= ratio <= 2.5 and change >= 0
        if not initial[j] and not expanded:
            continue
        watch.append(
            {
                "code": code,
                "name": names[code],
                "price": float(last[j] / 100),
                "change": change,
                "phase": phase,
                "medium": bool(medium(cap[j], pct[j])),
                "cap": float(cap[j]) if np.isfinite(cap[j]) else None,
                "turn": float(pct[j]) if np.isfinite(cap[j]) else None,
                "ratio": ratio,
                "amount": float(bars["amount"][-1, j] / 1e8),
                "volume": bool(expanded),
                "earlier": not bool(initial[j]),
                "fresh": bool(flags["fresh"][j]),
                "near": bool(flags["near"][j]),
            }
        )
    watch.sort(key=lambda row: (-row["amount"], row["code"]))
    return watch, notes
