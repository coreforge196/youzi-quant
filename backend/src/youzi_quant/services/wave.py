"""主板短线形态。训练与工作台共用同一组收盘特征，不读取次日信息。"""
import numpy as np

from youzi_quant.services.flow_features import CORE

NAMES = ("潜龙蓄势", "龙回头", "主升引擎")
FIELDS = CORE[:22] + ("active", "gain_share6", "coil", "retest", "breakout")


def inputs(x: np.ndarray, close: np.ndarray, prev: np.ndarray, amount: np.ndarray,
           macd: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """窗口每行一股，21 日从最早到最新，价格为分，成交额为元。"""
    daily = close[:, 1:] - prev[:, 1:]
    active = ((close[:, 1:]*100 >= prev[:, 1:]*103) & (amount[:, 1:] >= 1e8)).sum(axis=1)
    changes = daily[:, -6:]
    total = np.abs(changes).sum(axis=1)
    gain = np.maximum(changes, 0).sum(axis=1)
    share = np.divide(gain, total, out=np.full(len(x), .5), where=total > 0)
    ma5 = close[:, -5:].sum(axis=1)
    ma20 = close[:, -20:].sum(axis=1)
    tight = abs(ma5*4 - ma20)*100 <= ma20*3
    pullback = np.zeros(len(x), dtype=bool)
    for end in range(15, 20):
        pullback |= close[:, end]*5 <= close[:, end-4:end+1].sum(axis=1)
    crosses = (macd[:, 1:] > 0) & (macd[:, :-1] <= 0)
    repeat = crosses[:, -1] & crosses[:, :-1].any(axis=1)
    a, b, c, d = macd[:, -4:].T
    shrinking = (d < 0) & (d > c) & (c > b) & (b <= a)
    ratio, caps, breadth, industry = x[:, [5, 13, 19, 21]].T
    coil = shrinking & (ratio <= 1) & tight & (active >= 1)
    retest = (repeat & (ma5*4 > ma20) & (close[:, -1] > close[:, 0]) & pullback
              & (close[:, -1]*5 > ma5) & (industry > .5))
    breakout = ((close[:, -1] > close[:, :-1].max(axis=1)) & (ratio >= 1.2)
                & (industry > .5) & (industry > breadth) & ((caps >= 1) | (active >= 2)))
    tags = np.column_stack((coil, retest, breakout))
    return tags, np.column_stack((x[:, :22], active, share, tags)).astype(np.float32)


def order(codes: np.ndarray, x: np.ndarray, scores: np.ndarray) -> np.ndarray:
    """模型同分时按成交额、代码排序，保留全部命中。"""
    return np.lexsort((codes, -x[:, 4], -scores))
