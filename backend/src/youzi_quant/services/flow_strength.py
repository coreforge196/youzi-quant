"""强势蓄势的可核对证据。只使用信号日及之前的主板价量和当日行业。"""

import numpy as np

from youzi_quant.services.active_flow import strength


def _price_volume(prices: list[int], previous: list[int], amounts: list[float]) -> dict:
    """复用活跃强股的量价准入，逐项说明未过原因，不查询席位或新闻。"""
    # 时点风险状态已由 valid 核验，不能把当前简称带回历史。
    series = [("", p, pc, a) for p, pc, a in zip(prices, previous, amounts, strict=True)]
    active = [p * 100 >= pc * 103 and a >= 1e8 for _, p, pc, a in series]
    # 第 6 到第 20 日，以该日前五日为基准，不把当天成交额放进均值。
    burst = sum(active[i] and amounts[i] * 10 >= 3 * sum(amounts[i-5:i]) for i in range(5, 20))
    amount5 = sum(amounts[-5:]) / 5e8
    last, high = prices[-1], max(prices)
    failed = []
    if strength(series) is None:
        total = sum(prices)
        if sum(active) < 2:
            failed.append("近20日强势日不足2次")
        if amount5 < 1:
            failed.append("近5日均成交额不足1亿元")
        if last * 20 < total:
            failed.append("收盘低于20日线")
        if sum(prices[-5:]) * 4 < total:
            failed.append("5日线低于20日线")
        if last * 100 < high * 92:
            failed.append("距20日最高收盘回撤超8%")
        if last < previous[0]:
            failed.append("近20日涨幅为负")
        if last * 100 > previous[0] * 120:
            failed.append("近20日涨幅超20%")
        if last * 100 > prices[-6] * 108:
            failed.append("近5日涨幅超8%")
        if last * 100 >= previous[-1] * 103:
            failed.append("当日涨幅达到3%")
        if not failed:
            failed.append("未通过活跃强股量价条件")
    if not burst:
        failed.append("近15日无成交额放大至1.5倍的强势日")
    return dict(active_days=sum(active), burst_days=burst, amount5=amount5,
                distance=(high - last) / high, return20=(last - previous[0]) / previous[0], failed=failed)


def measure(bars: dict, sector: np.ndarray, indices: np.ndarray) -> list[dict]:
    """按输入顺序返回证据。行业分母含本人，按整分交叉相乘排名，同收益共享最小名次。"""
    close, prev, amount, valid = (np.asarray(bars[key])[-20:] for key in ("close", "prev", "amount", "valid"))
    sector = np.asarray(sector)
    indices = np.asarray(indices)
    if (close.ndim != 2 or not close.shape == prev.shape == amount.shape == valid.shape
            or sector.shape != (close.shape[1],) or indices.ndim != 1):
        raise ValueError("强势蓄势行情、行业和股票维度不一致")
    if not indices.size:
        return []
    if indices.dtype.kind not in "iu" or np.any(indices < 0) or np.any(indices >= len(sector)):
        raise ValueError("强势蓄势股票下标越界")
    comparable = np.zeros(len(sector), dtype=bool)
    if len(close) == 20:
        comparable = (valid & (prev > 0) & (close > 0) & (amount > 0)
                      & np.isfinite(close) & np.isfinite(prev) & np.isfinite(amount)).all(axis=0)
        comparable &= (prev[1:] == close[:-1]).all(axis=0)

    result = []
    industries = {}
    for index in indices:
        group = sector[index]
        if group > 0 and group not in industries:
            industries[group] = np.flatnonzero(comparable & (sector == group))
        peers = industries.get(group, ())
        size, rank = len(peers), None
        if comparable[index]:
            row = _price_volume(close[:, index].astype(np.int64).tolist(),
                                prev[:, index].astype(np.int64).tolist(), amount[:, index].tolist())
            if size:
                higher = (close[-1, peers].astype(np.int64) * int(prev[0, index])
                          > prev[0, peers].astype(np.int64) * int(close[-1, index]))
                rank = 1 + int(higher.sum())
        else:
            row = dict(active_days=0, burst_days=0, amount5=0., distance=0., return20=0.,
                       failed=["缺少连续可比的20日行情"])
        if not group > 0:
            row["failed"].append("缺少当日行业归属")
        elif size < 6:
            row["failed"].append("行业连续可比股票不足6只")
        if rank is not None and rank * 10 > size * 3:
            row["failed"].append("20日涨幅未进同行业前30%")
        result.append(dict(row, matched=not row["failed"], industry_rank=rank, industry_size=size))
    return result
