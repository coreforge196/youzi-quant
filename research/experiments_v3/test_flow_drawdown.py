"""量价择强账户归因的峰谷、费用和分类口径。测试用合成数据，另核对脱敏汇总。"""
import json
from pathlib import Path

import numpy as np
import pytest

from anticipate import Tape
from flow_drawdown import bucket, decompose, drawdown, streak, trading


def test_first_deepest_trough_uses_latest_peak_and_recovers_at_equality():
    ledger = [dict(day=str(i), nav=n, before=100.) for i, n in enumerate([100, 100, 90, 95, 80, 80, 90, 100])]
    result = drawdown(ledger)
    assert result["percent"] == pytest.approx(-20.)
    assert (result["peak"], result["trough"], result["recovery"]) == ("1", "4", "7")
    assert (result["fall_days"], result["repair_days"]) == (3, 3)
    assert result["down_amount"] == 25 and result["up_amount"] == 5 and result["decline"] == 20


def test_initial_capital_is_a_peak_and_no_recovery_is_null():
    result = drawdown([dict(day="A", nav=90., before=100.), dict(day="B", nav=99., before=90.)])
    assert result["peak"] is None and result["trough"] == "A" and result["fall_days"] == 1
    assert result["repair_days"] is None and result["recovery"] is None


def test_flat_trade_breaks_streak_and_ties_use_first_sequence():
    assert streak([-2, -3, 0, -4, -5]) == dict(count=2, loss=5)
    stats = trading([10., -5., 0., 2., 6., 4.])
    assert stats["payoff"] == pytest.approx(1.1)
    assert stats["profit_factor"] == pytest.approx(4.4)
    assert stats["top3_share"] == pytest.approx(100*20/22)
    assert stats["flat"] == 1 and stats["win"] == pytest.approx(100*4/6)
    assert trading([-1., 0.])["top3_share"] is None
    assert trading([1.])["payoff"] is None


def test_market_boundaries_and_cent_prices():
    assert bucket(.70, 499, 500) == ("过半", "低开")
    assert bucket(.7001, 500, 500) == ("普涨", "平开")
    assert bucket(.6, 501, 500) == ("过半", "高开")
    with pytest.raises(ValueError):
        bucket(.50, 500, 500)


def test_three_classifications_reconcile_without_double_counting():
    raw = dict(days=np.array(["A", "B", "C", "D"]), codes=np.array(["600001"]),
               close=np.full((4, 1), 500), opening=np.array([[500], [499], [500], [501]]))
    trades = [dict(signal="A", entry="B", code="600001", reason="到期", profit=35.),
              dict(signal="C", entry="D", code="600001", reason="止损", profit=-15.)]
    groups = decompose(trades, Tape(raw), {"A": .61, "C": .72})
    assert groups["market"]["过半"]["net"] == 35. and groups["gap"]["高开"]["net"] == -15.
    assert groups["exit"]["跟踪止盈"]["win"] is None
    for group in groups.values():
        assert sum(r["net"] for r in group.values()) == 20.
    trades[0]["entry"] = "C"
    with pytest.raises(ValueError, match="首个交易日"):
        decompose(trades, Tape(raw), {"A": .61, "C": .72})


def test_aggregate_contains_only_reconciled_research_statistics():
    result = json.loads(Path(__file__).with_name("loss_46.json").read_bytes())
    assert set(result["segments"]) == {"2017", "2024", "2026"}
    assert not any(key in json.dumps(result) for key in ('"code"', '"entry"', '"ledger"', '"shares"'))
    for row in result["segments"].values():
        stats = row["trades"]
        assert 40000*row["total"]/100 == pytest.approx(stats["net"]+row["floating"], abs=.01)
        for groups in row["groups"].values():
            assert sum(s["closed"] for s in groups.values()) == stats["closed"]
            assert sum(s["gross_loss"] for s in groups.values()) == pytest.approx(stats["gross_loss"], abs=.01)
            assert sum(s["net"] for s in groups.values()) == pytest.approx(stats["net"], abs=.01)
