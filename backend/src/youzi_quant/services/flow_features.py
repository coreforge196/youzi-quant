"""原量价模型的收盘特征。只计算传入窗口的最后一个交易日。"""
import numpy as np

CORE = ("price", "change", "r5", "r20", "amount", "multiple", "dry", "spread", "location", "gap",
        "ma5", "ma20", "peak", "caps", "k", "d", "j", "macd", "macd_delta", "breadth", "limits",
        "industry", "active_days", "up_amount_share", "range_ratio", "active_age", "relative_industry", "body")
FLOW = ("close_pressure", "up_share_change", "amount_ratio", "recent_range", "lower_shadow", "prior_surge")
HISTORY = 23
FIELDS = ("opening", "high", "low", "close", "prev", "volume", "amount", "valid")


def indicators(bars: dict, state: dict | None = None, *, trace: list | None = None) -> dict:
    """延续实验 19 从 2010 年开始的指标。停牌、风险或昨收断档均重置。"""
    close, high, low = bars["close"], bars["high"], bars["low"]
    if state is None:
        length = np.zeros(close.shape[1], dtype=np.int32)
        fast = slow = dea = macd = np.zeros(close.shape[1])
        k = d = np.full(close.shape[1], 50.)
        first = 0
    else:
        length, fast, slow, dea, macd, k, d = (state[key] for key in
                                             ("length", "fast", "slow", "dea", "macd", "k", "d"))
        first = HISTORY
    if first >= len(close):
        raise ValueError("缺少当日行情")
    for i in range(first, len(close)):
        price = close[i]
        link = (bars["prev"][i] == close[i - 1]) if i else False
        length = np.where(bars["valid"][i], 1 + length * link, 0)
        fast = np.where(length <= 1, price, fast + (price - fast) * 2 / 13)
        slow = np.where(length <= 1, price, slow + (price - slow) * 2 / 27)
        dea = np.where(length <= 1, 0., dea + (fast - slow - dea) * .2)
        prior, macd = macd, 2 * (fast - slow - dea)
        if trace is not None:
            trace.append(macd)
        if i >= 8:
            hi, lo = high[i-8:i+1].max(axis=0), low[i-8:i+1].min(axis=0)
            rsv = np.where(hi > lo, 100. * (price - lo) / np.maximum(hi - lo, 1), 50.)
            k = np.where(length >= 9, (2 * k + rsv) / 3, 50.)
            d = np.where(length >= 9, (2 * d + k) / 3, 50.)
    return dict(length=length, fast=fast, slow=slow, dea=dea, k=k, d=d, macd=macd, prior=prior)


def extend(warm: dict, rows: np.ndarray, *, trace: list | None = None) -> tuple[dict, dict, np.ndarray, np.ndarray]:
    """从历史快照末日逐日推进。增量新上市股票不回填历史或行业。"""
    codes = np.union1d(warm["codes"], rows["code"])
    if any(c[:3] not in {"000", "001", "002", "003", "600", "601", "603", "605"} or not c.isdigit()
           for c in codes):
        raise ValueError("量价样本含非沪深主板股票")
    old = np.searchsorted(codes, warm["codes"])
    sector = np.zeros(len(codes), dtype=np.int32)
    sector[old] = warm["sector"]
    dates, index = np.unique(rows["day"], return_inverse=True)
    location = HISTORY + index, np.searchsorted(codes, rows["code"])
    if np.isnat(rows["listed"]).any() or any(not np.isfinite(rows[k]).all() for k in FIELDS[:-1]):
        raise ValueError("量价行情存在无效数值")
    active = rows["trading"] == 1
    if (any(np.any(rows[k] <= 0) for k in FIELDS[:5])
            or any(np.any(rows[k][active] <= 0) for k in ("volume", "amount"))
            or np.any(rows["low"] > np.minimum(rows["opening"], rows["close"]))
            or np.any(rows["high"] < np.maximum(rows["opening"], rows["close"]))
            or not np.isin(rows["trading"], [0, 1]).all() or not np.isin(rows["st"], [0, 1]).all()):
        raise ValueError("量价行情或交易状态异常")
    valid = active & (rows["st"] == 0)
    valid &= rows["day"].astype("datetime64[D]") - rows["listed"] >= np.timedelta64(90, "D")
    bars = {}
    for key in FIELDS:
        values = np.zeros((HISTORY + len(dates), len(codes)), dtype=warm[key].dtype)
        values[:HISTORY, old] = warm[key]
        if key == "valid":
            values[location] = valid
        elif key in ("amount", "volume"):
            values[location] = rows[key]
        else:
            values[location] = np.rint(rows[key] * 100)
        bars[key] = values
    state = {}
    for key in ("length", "fast", "slow", "dea", "macd", "k", "d"):
        values = np.zeros(len(codes), dtype=warm[key].dtype)
        values[old] = warm[key]
        state[key] = values
    return bars, indicators(bars, state, trace=trace), codes, sector


def trend_checks(close: np.ndarray, high: np.ndarray) -> np.ndarray:
    """逐项计算均线排列、斜率、收盘位置和高点，调用方另核验连续天数。"""
    window = close[-24:]
    short = window[-10:].sum(axis=0)
    long = window[-20:].sum(axis=0)
    rising = (100 * short > 101 * window[-14:-4].sum(axis=0)) & (long > window[:-4].sum(axis=0))
    votes = (2 * short > long, rising, 20 * window[-1] > long, 100 * high[-1] >= 99 * high[-20:].max(axis=0))
    return np.asarray(votes)


def trend(close: np.ndarray, high: np.ndarray, length: np.ndarray) -> np.ndarray:
    """四项趋势中至少满足三项，使用截至当日的连续 24 日。"""
    return (length >= 24) & (trend_checks(close, high).sum(axis=0) >= 3)


def features(bars: dict, state: dict, codes: np.ndarray, sector: np.ndarray,
             exclude: list[str], *, research_pool: bool = False) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """按原研究的逐层筛选顺序，计算 28 项基础和 6 项量价特征。"""
    price = bars["close"]
    prev = bars["prev"]
    valid = bars["valid"][-1]
    if not valid.any():
        raise ValueError("当日主板没有有效行情")
    up = price[-1] > prev[-1]
    breadth = float(up[valid].mean())
    members = np.bincount(sector[valid], minlength=int(sector.max()) + 1)
    advances = np.bincount(sector[valid & up], minlength=members.size)
    shares = advances / np.maximum(members, 1)
    shares[0] = np.nan
    capped = (price[-20:] == (prev[-20:] * 11 + 5) // 10) & bars["valid"][-20:]
    last = price[-1]
    # 实验 19、21、25 的涨幅上限和最低成交额依次收紧。
    ok = (state["length"] >= 21) & (last >= 100) & (last <= 1000) & (bars["amount"][-1] >= 1e7)
    ok &= (last * 100 < prev[-1] * 105) & (last * 100 <= price[-6] * (108 if research_pool else 105))
    ok &= ~np.isin(codes, exclude)
    j = np.flatnonzero(ok)
    v = bars["volume"][-10:, j]
    window = price[-21:, j]
    change = last[j] / prev[-1, j] - 1
    amount = bars["amount"][-1, j] / 1e8
    multiple = v[-1] / v[-6:-1].mean(axis=0)
    ma20 = last[j] / window[-20:].mean(axis=0) - 1
    peak = last[j] / window[:-1].max(axis=0) - 1
    r20 = last[j] / window[0] - 1
    filters = np.column_stack((change, amount, multiple, ma20, peak, r20)).astype(np.float32)
    pct, money, ratio, offset, gap, month = filters.T
    keep = (abs(pct) <= .03) & (money >= .5) & (ratio <= 1.2) & (offset >= -.03)
    keep &= (gap >= -.10) & (gap <= 0) & (month <= .20)
    if research_pool:
        # 独立研究包含放量突破和缩量形态，不能套用原量价的上限。
        keep = (money >= .5) & (state["length"][j] >= 60)
    j = j[keep]
    v = v[:, keep]
    # 量价窗口由当日向前，精度与训练时的浮点输入一致。
    p, pc, h, low, opening, amt = (bars[key][-20:, j][::-1].T for key in
                                    ("close", "prev", "high", "low", "opening", "amount"))
    width = h - low
    span = width / pc
    location = np.where(width > 0, (p - low) / np.maximum(width, 1), .5)
    active = (p * 100 >= pc * 103) & (amt >= 1e8)
    up_amount = amt * (p > pc)
    k, d = state["k"][j], state["d"][j]
    macd, prior = state["macd"][j], state["prior"][j]
    industry = shares[sector[j]].astype(np.float32)
    relative = industry - np.float32(breadth)
    volume5 = amt[:, :5].sum(axis=1)
    volume10 = amt[:, 5:10].sum(axis=1)
    shadow = (np.minimum(opening, p) - low) / np.maximum(width, 1)
    matrix = np.column_stack((
        last[j] / 100, pct[keep], last[j] / price[-6, j] - 1, month[keep], money[keep], ratio[keep],
        v[-5:].sum(axis=0) / v[:-5].sum(axis=0), span[:, 0], location[:, 0], opening[:, 0] / pc[:, 0] - 1,
        last[j] / p[:, :5].mean(axis=1) - 1, offset[keep], gap[keep], capped[:, j].sum(axis=0),
        k, d, 3 * k - 2 * d, macd / last[j], (macd - prior) / last[j],
        np.full(len(j), breadth), np.full(len(j), capped[-1].sum()), industry,
        active.sum(axis=1), up_amount.sum(axis=1) / amt.sum(axis=1),
        span[:, :5].sum(axis=1) / np.maximum(span[:, 5:10].sum(axis=1), 1e-8),
        np.where(active.any(axis=1), active.argmax(axis=1), 20), relative, (last[j] - opening[:, 0]) / pc[:, 0],
        (location[:, :5] * amt[:, :5]).sum(axis=1) / volume5,
        up_amount[:, :5].sum(axis=1) / volume5 - up_amount[:, 5:10].sum(axis=1) / volume10,
        amt[:, :3].mean(axis=1) / amt[:, 3:10].mean(axis=1),
        span[:, :3].mean(axis=1) / np.maximum(span[:, 3:10].mean(axis=1), 1e-8),
        shadow[:, :5].mean(axis=1), (p[:, 5:] / pc[:, 5:] - 1).max(axis=1),
    )).astype(np.float32)
    matrix[state["length"][j] < 60, 14:19] = np.nan
    strong = trend(price, bars["high"], state["length"])[j]
    return codes[j], matrix, strong, breadth
