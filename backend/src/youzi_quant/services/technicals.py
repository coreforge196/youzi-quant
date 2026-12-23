"""收盘信号日的 KDJ 和 MACD。仅使用截至当日连续可比的价格。"""
from collections import deque
from math import isclose, isfinite


def indicators(bars: list[tuple]) -> dict[str, float] | None:
    """按时间升序传入最高、最低、收盘、参考昨收（元），返回末日指标和变化。

    缺价或非法价格截断历史，最近连续样本不足 60 根时不计算。
    K、D 从 50 开始，在首个完整的九日窗口更新。EMA 用首日收盘初始化。
    """
    if len(bars) < 60:
        return None
    values = readings(bars)
    if values["length"] < 60:
        return None
    return {key: values[key] for key in ("k", "d", "j", "dif", "dea", "macd", "j_delta", "macd_delta")}


def readings(bars: list[tuple]) -> dict[str, float]:
    """行情参考值按各自的最短窗口提供，不回填模型输入。RSI 用首段均值和 Wilder 平滑。"""
    periods = (6, 12, 24)
    gains: dict[int, float] = {}
    moves: dict[int, float] = {}
    highs: deque[float] = deque(maxlen=9)
    lows: deque[float] = deque(maxlen=9)
    length = 0
    for row in bars[-120:]:
        try:
            high, low, close, reference = map(float, row)
            valid = (0 < low <= close <= high and isfinite(high)
                     and 0 < reference and isfinite(reference))
        except (ValueError, TypeError, OverflowError):
            valid = False
        if not valid:
            length = 0
            highs.clear()
            lows.clear()
            continue

        if not length:
            fast = slow = close
            dea = macd = 0.0
            k = d = j = 50.0
            gains = dict.fromkeys(periods, 0.0)
            moves = dict.fromkeys(periods, 0.0)
        elif reference != last_close:
            # 除权日只将昨日状态转到当日价格口径。K、D、J 为无量纲数，无需换算。
            scale = reference / last_close
            fast *= scale
            slow *= scale
            dea *= scale
            macd *= scale
            for n in periods:
                gains[n] *= scale
                moves[n] *= scale
            highs = deque((v * scale for v in highs), maxlen=9)
            lows = deque((v * scale for v in lows), maxlen=9)

        if length:
            change = close - reference
            for n in periods:
                weight = min(length, n)
                gains[n] += (max(0., change) - gains[n]) / weight
                moves[n] += (abs(change) - moves[n]) / weight
        length += 1
        last_close = close
        previous_j, previous_macd = j, macd
        highs.append(high)
        lows.append(low)
        if length >= 9:
            top, bottom = max(highs), min(lows)
            rsv = 50.0 if isclose(top, bottom, rel_tol=1e-12) else 100 * (close - bottom) / (top - bottom)
            k = (2 * k + rsv) / 3
            d = (2 * d + k) / 3
            j = 3 * k - 2 * d

        fast += (close - fast) * (2 / 13)
        slow += (close - slow) * (2 / 27)
        dif = fast - slow
        dea += (dif - dea) * (2 / 10)
        macd = 2 * (dif - dea)

    result: dict[str, float] = {"length": length}
    for n in periods:
        if length > n:
            result[f"rsi{n}"] = 100 * gains[n] / moves[n] if moves[n] else 50.
    if length >= 9:
        result.update(k=k, d=d, j=j)
    if length >= 10:
        result["j_delta"] = j - previous_j
    if length >= 34:
        result.update(dif=dif, dea=dea, macd=macd)
    if length >= 35:
        result["macd_delta"] = macd - previous_macd
    return result
