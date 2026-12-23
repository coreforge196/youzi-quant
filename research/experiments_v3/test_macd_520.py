"""仅用构造价格检验信号时界，不作为绩效数据。"""
import numpy as np
import pytest

from macd_520 import Tape, isolated, plans


def sample(prices: list[int]) -> dict:
    n = len(prices)
    days = np.busday_offset("2024-01-02", np.arange(n)).astype(str)
    close = np.tile(np.array(prices)[:, None], (1, 2))
    prev = np.vstack((close[:1], close[:-1]))
    return dict(days=days, codes=np.array(["000001", "600001"]), close=close,
                status=np.ones_like(close), prev=prev, opening=prev.copy(),
                amount=np.full_like(close, 20_000_000))


def test_cross_uses_today_and_does_not_see_next_open():
    raw = sample([500]*61 + [505, 502, 501])
    day = raw["days"][61]
    first = plans(raw)
    for key in ("普通金叉", "上穿零轴", "零上金叉", "日线520"):
        assert first[key][day][0]["code"] == "000001"
    assert day not in first["零下金叉"]
    raw["opening"][62] = 555
    raw["close"][62] = 550
    assert plans(raw)["普通金叉"][day] == first["普通金叉"][day]
    raw["status"][59, 0] = 3
    assert plans(raw)["普通金叉"][day][0]["code"] == "600001"
    raw["prev"][61, 1] = 499
    assert day not in plans(raw)["普通金叉"]


def test_complete_week_and_ma_recovery():
    raw = sample([500]*108 + [510, 510])
    friday = raw["days"][108]
    assert friday in plans(raw)["周线520"]
    assert not plans(sample([500]*108+[510]))["周线520"]
    # 昨日 MA5 略降，今天转升并收回 MA5，期间保持多头。
    raw = sample([500]*65+[510,510,510,510,510,506,515])
    assert raw["days"][-1] in plans(raw)["520回踩"]


def test_entry_block_and_net_fee():
    raw = sample([500]*61 + [505]*9)
    days = raw["days"].tolist()
    order = plans(raw)["普通金叉"][days[61]][0]
    tape = Tape(raw)
    assert isolated(days, 61, order, tape) == pytest.approx(-.20983, abs=.001)
    raw["opening"][62,0] = 510
    assert isolated(days, 61, order, tape) is None
    raw["opening"][62,0] = 505
    raw["status"][62,0] = 2
    assert isolated(days, 61, order, tape) is None
