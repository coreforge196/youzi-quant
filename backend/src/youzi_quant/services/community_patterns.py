"""社区短线形态的收盘观察。日常明细与历史研究使用同一套判断。"""
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class PatternReadings:
    """命中标记与复核数值，价格以分计，波幅用小数比例。"""

    flags: dict[str, np.ndarray]
    width: np.ndarray
    previous_min: np.ndarray
    ranges: np.ndarray
    ma10: np.ndarray
    prior_ma10: np.ndarray


def readings(high: np.ndarray, low: np.ndarray, close: np.ndarray,
             multiple: np.ndarray, dry: np.ndarray) -> PatternReadings:
    """输入为截至信号日的连续 15 日整分价格，列由早到晚。调用方先排除断档和停牌。"""
    if high.ndim != 2 or high.shape[1] != 15 or low.shape != high.shape or close.shape != high.shape:
        raise ValueError("社区形态需要按日期升序排列的 15 根可比日线")
    size = len(high)
    if multiple.shape != (size,) or dry.shape != (size,):
        raise ValueError("量能与价格行数不一致")
    if (not all(np.isfinite(x).all() for x in (high, low, close, multiple, dry))
            or (low <= 0).any() or (low > close).any() or (high < close).any()
            or (multiple <= 0).any() or (dry <= 0).any()):
        raise ValueError("形态输入包含无效价量")
    # 用整分交叉相乘处理相等边界，避免五日区间四舍五入后误报收缩。
    high, low, close = (x.astype(np.int64, copy=False) for x in (high, low, close))
    widths = high[:, -7:] - low[:, -7:]
    width = widths[:, -1]
    previous_min = widths[:, :-1].min(axis=1)
    peaks = high.reshape(size, 3, 5).max(axis=2)
    spans = peaks - low.reshape(size, 3, 5).min(axis=2)
    shrinking = (spans[:, :-1] * peaks[:, 1:] > spans[:, 1:] * peaks[:, :-1]).all(axis=1)
    current = close[:, -10:].sum(axis=1)
    prior = close[:, -11:-1].sum(axis=1)
    flags = {
        "nr7": (width > 0) & (width < previous_min),
        "contraction": shrinking & (spans[:, -1] > 0) & (dry < 1) & (multiple < 1),
        "pullback": ((close[:, -2] * 10 > prior) & (current > prior)
                     & (low[:, -1] * 10 <= current) & (close[:, -1] * 10 >= current) & (multiple < 1)),
    }
    return PatternReadings(flags, width, previous_min, spans / peaks, current / 10, prior / 10)


def evaluate_patterns(high: np.ndarray, low: np.ndarray, close: np.ndarray,
                      multiple: np.ndarray, dry: np.ndarray) -> dict[str, np.ndarray]:
    """给同日候选计算三个独立形态，允许同一股票命中多个条件。"""
    return readings(high, low, close, multiple, dry).flags
