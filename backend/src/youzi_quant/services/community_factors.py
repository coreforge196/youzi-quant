"""将共用的三个收盘形态和五个连续因子转换成有序数值列。"""
import numpy as np

from youzi_quant.services.community_patterns import readings

FACTORS = (
    "nr7", "contraction", "pullback", "nr7_ratio", "last_first_range",
    "last_middle_range", "low_ma10", "ma10_slope",
)


def _ratio(numerator: np.ndarray, denominator: np.ndarray) -> np.ndarray:
    """真实波幅为零可以保留，作为分母时比值无定义。"""
    return np.divide(numerator, denominator, out=np.full(len(numerator), np.nan), where=denominator > 0)


def community_factors(high: np.ndarray, low: np.ndarray, close: np.ndarray,
                      multiple: np.ndarray, dry: np.ndarray) -> np.ndarray:
    """输入连续十五根整分日线，按时间升序。返回按 FACTORS 排列的浮点数，缺失记 NaN。"""
    measures = readings(high, low, close, multiple, dry)
    first, middle, last = measures.ranges.T
    return np.column_stack((
        measures.flags["nr7"], measures.flags["contraction"], measures.flags["pullback"],
        _ratio(measures.width, measures.previous_min),
        _ratio(last, first), _ratio(last, middle),
        low[:, -1] / measures.ma10 - 1,
        measures.ma10 / measures.prior_ma10 - 1,
    )).astype(np.float32)
