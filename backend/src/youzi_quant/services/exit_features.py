"""收盘延期特征。研究训练和本机模拟共用相同的可比行情、市场环境和持仓路径。"""

import numpy as np

CONTEXT = ("above_ma20", "follow5", "daily_mean", "advances5", "declines5")
FEATURES = (
    "gain",
    "peak",
    "pullback",
    "latest",
    "body",
    "gap",
    "range",
    "position",
    "amount_ratio",
    "distance_ma5",
    "momentum3",
    "distance_ma20",
    "path_min",
    "daily_volatility",
) + CONTEXT


def environment(raw: dict) -> np.ndarray:
    """按日期递进。停牌、昨收断裂和资格缺失重置连续天数。"""
    close, prev = raw["close"], raw["prev"]
    market = np.full((len(close), len(CONTEXT)), np.nan)
    daily = np.full((len(close), 3), np.nan)
    length = np.zeros(close.shape[1], dtype=np.int32)
    prior_active = np.zeros(close.shape[1], dtype=bool)
    for i, prices in enumerate(close):
        pc = prev[i]
        valid = (
            (raw["status"][i] == 1) & (pc > 0) & (prices > 0) & (raw["amount"][i] > 0)
        )
        continuous = (pc == close[i - 1]) if i else np.zeros_like(valid)
        length = np.where(valid, 1 + length * continuous, 0)
        comparable = length >= 20
        if comparable.any():
            total = close[i - 19 : i + 1, comparable].sum(axis=0)
            market[i, 0] = (prices[comparable] * 20 > total).mean()
        if valid.any():
            market[i, 2] = (prices[valid] / pc[valid] - 1).mean()
            daily[i, 1] = (prices[valid] > pc[valid]).mean()
            daily[i, 2] = (prices[valid] * 100 <= pc[valid] * 95).mean()
        follow = prior_active & continuous & valid
        if follow.sum() >= 10:
            daily[i, 0] = (prices[follow] / pc[follow] - 1).mean()
        prior_active = valid & (prices * 100 >= pc * 103) & (raw["amount"][i] >= 1e8)
        if i >= 4:
            market[i, [1, 3, 4]] = daily[i - 4 : i + 1].mean(axis=0)
    return market


def holding_features(
    raw: dict, j: int, market: np.ndarray, peak: float, t: int, path: list[float]
) -> np.ndarray:
    """仅看截至复核收盘的持仓和连续可比行情。断档时将受影响的特征留空。"""
    p, prev, amount, states = (
        raw[k][t - 19 : t + 1, j] for k in ("close", "prev", "amount", "status")
    )
    hi, lo, op = (float(raw[k][t, j]) for k in ("high", "low", "opening"))
    close = float(p[-1])
    gain = path[-1]

    def linked(n: int) -> bool:
        return (
            len(p) >= n
            and np.all(states[-n:] == 1)
            and np.array_equal(p[-n:-1], prev[-n + 1 :])
        )

    values = [
        gain - 1,
        peak - 1,
        gain / peak - 1,
        close / prev[-1] - 1,
        close / op - 1,
        op / prev[-1] - 1,
        (hi - lo) / prev[-1],
        (close - lo) / (hi - lo) if hi > lo else np.nan,
        amount[-1] / amount[-6:-1].mean()
        if linked(6) and amount[-6:-1].mean() > 0
        else np.nan,
        close / p[-5:].mean() - 1 if linked(5) else np.nan,
        close / p[-4] - 1 if linked(4) else np.nan,
        close / p.mean() - 1 if linked(20) else np.nan,
        min(path) - 1,
        np.std(np.diff(np.log([1.0, *path]))),
        *market[t],
    ]
    return np.array(values)
