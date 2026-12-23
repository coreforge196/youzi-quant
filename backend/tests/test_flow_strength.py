"""独立核对强势蓄势时点、行业名次和放量的边界。"""

import numpy as np
import pytest

from youzi_quant.services.flow_strength import measure


def market():
    """第六天正好涨 3% 且放量至此前五日均额的 1.5 倍，第十一天再次走强。"""
    close = np.full((20, 10), 500, dtype=np.int32)
    close[5:10, 0] = 515
    close[10:, 0] = 531
    amount = np.full(close.shape, 1e8)
    amount[5, 0] = 1.5e8
    return dict(close=close, prev=np.vstack((close[0], close[:-1])),
                amount=amount, valid=np.ones_like(close, dtype=bool)), np.ones(10, dtype=int)


def test_burst_uses_prior_five_excluding_today_and_cutoff_is_inclusive():
    bars, sector = market()
    hit, = measure(bars, sector, np.array([0]))
    assert hit == dict(matched=True, active_days=2, burst_days=1, amount5=1., return20=.062,
                       distance=0., industry_rank=1, industry_size=10, failed=[])
    bars["amount"][5, 0] -= .01
    miss, = measure(bars, sector, np.array([0]))
    assert not miss["matched"] and miss["active_days"] == 2 and miss["burst_days"] == 0
    assert miss["failed"] == ["近15日无成交额放大至1.5倍的强势日"]


def test_relative_rank_preserves_cross_price_ties_and_first_thirty_percent():
    bars, sector = market()
    # 同比例不同面价，另外两只略高。并列第三仍通过。
    bars["prev"][:, 1] = 1000
    bars["close"][:, 1] = 1000
    bars["close"][-1, 1:4] = [1062, 532, 532]
    other, row = measure(bars, sector, np.array([1, 0]))
    assert row["industry_rank"] == other["industry_rank"] == 3 and row["matched"]
    bars["close"][-1, 4] = 532
    miss, = measure(bars, sector, np.array([0]))
    assert miss["industry_rank"] == 4 and not miss["matched"]
    assert miss["failed"] == ["20日涨幅未进同行业前30%"]


def test_incomplete_members_unknown_groups_and_short_history_cannot_pass():
    bars, sector = market()
    bars["valid"][0, 1] = False
    bars["prev"][10, 2] -= 1
    bars["amount"][3, 3] = np.nan
    sector[4] = 0
    good, invalid, unknown = measure(bars, sector, np.array([0, 1, 4]))
    assert good["matched"] and good["industry_size"] == 6
    assert not invalid["matched"] and invalid["industry_rank"] is None
    assert unknown["industry_size"] == 0 and unknown["industry_rank"] is None and not unknown["matched"]
    sector[5] = 2
    few, = measure(bars, sector, np.array([0]))
    assert few["industry_size"] == 5 and not few["matched"]
    bars["close"][-1, 6] = 540
    below, = measure(bars, sector, np.array([0]))
    assert below["failed"] == ["行业连续可比股票不足6只", "20日涨幅未进同行业前30%"]
    short, = measure({k: v[1:] for k, v in bars.items()}, sector, np.array([0]))
    assert not short["matched"] and short["industry_rank"] is None


def test_all_failures_reported_and_only_last_twenty_days_are_read():
    bars, sector = market()
    bars["close"][-1, 0] = 450
    bars["amount"][-5:, 0] = 1e7
    row, = measure(bars, sector, np.array([0]))
    assert row["distance"] == pytest.approx(1 - 450 / 531)
    assert row["return20"] == pytest.approx(-.1)
    assert {"近5日均成交额不足1亿元", "收盘低于20日线", "5日线低于20日线",
            "距20日最高收盘回撤超8%", "近20日涨幅为负", "20日涨幅未进同行业前30%"} == set(row["failed"])
    older = {key: np.vstack((np.zeros_like(values), values)) for key, values in bars.items()}
    assert measure(older, sector, np.array([0])) == [row]
    assert measure(bars, sector, np.array([], dtype=int)) == []
    with pytest.raises(ValueError, match="下标"):
        measure(bars, sector, np.array([-1]))
