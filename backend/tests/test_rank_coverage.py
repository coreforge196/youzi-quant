"""覆盖完整排名、同股持仓去重和固定首名分母的回归风险。"""
import numpy as np
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def study(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import rank_coverage

    return rank_coverage


def test_rank_day_orders_and_net_growth_filter(study):
    codes = np.array(["600003", "600002", "600001", "600010", "600009", "600000"])
    amounts = np.array([20., 10., 10., 20., 20., 40.])
    old = np.array([[.5, .2], [.5, .2], [.5, .2], [.5, .3], [.8, .1], [1., 0.]])
    loss = np.array([0., 0., 0., 0., .5, 0.])
    flow = np.array([.1, .1, .1, .05, .1, .5])
    ranks = study.rank_day(codes, amounts, old, loss, flow)
    np.testing.assert_array_equal(ranks["flow"], [2, 4, 3, 5, 1, 0])
    np.testing.assert_array_equal(ranks["wide"], [3, 5, 4, 2, 1, 0])
    np.testing.assert_array_equal(ranks["growth"], [2, 4, 3, 1, 5, 0])
    loss[1] = np.nan
    with pytest.raises(ValueError, match="缺失"):
        study.rank_day(codes, amounts, old, loss, flow)
    with pytest.raises(ValueError, match="重复"):
        study.rank_day(codes[:1].repeat(len(codes)), amounts, old, loss, flow)


def test_growth_of_consensus_and_nonoverlap_across_depths(study):
    calendar = np.array(["2023-12-01", "2023-12-04", "2023-12-05", "2023-12-07",
                         "2023-12-08", "2023-12-12", "2024-01-01", "2024-01-02"])
    base = dict(code="600001", quarter="2023-10-01", bucket=4, status="已退出")
    flow = dict(flow=1, wide=9, growth=15)
    wide = dict(flow=11, wide=1, growth=14)
    events = [
        dict(base, day=calendar[0], ranks=flow, exit=calendar[3]),
        dict(base, day=calendar[1], ranks=wide, exit=calendar[4]),
        dict(base, day=calendar[3], ranks=wide, exit=calendar[5]),
        dict(base, day=calendar[4], ranks=flow, exit=None, status="未成交"),
        dict(base, day=calendar[5], ranks=flow, exit=calendar[6]),
        dict(base, day=calendar[7], ranks=flow, exit=None, status="待次日", quarter="2024-01-01"),
    ]
    # 持仓中的新信号不计，退出日收盘允许再入，季首才退出的记录仍不可用。
    row = study.observe(events, calendar, 1)[-1]
    assert row["events"] == 2 and row["second"] == 1
    row = study.observe(events, calendar, 10)[-1]
    assert row["events"] == 2 and row["second"] == 0 and row["common"]
    events[0].update(exit=None, status="未平仓")
    assert study.observe(events, calendar, 1)[-1]["events"] == 0
    events[0].update(status="未成交")
    assert study.observe(events, calendar, 1)[-1]["events"] == 1


def test_fixed_denominator_preserves_first_choices(study, monkeypatch):
    calendar = np.array(["2023-12-01", "2023-12-07", "2024-01-08"])
    base = dict(code="600001", bucket=1, status="已退出", quarter="2023-10-01")
    leader = dict(flow=1, wide=1, growth=1)
    events = [
        dict(base, day=calendar[0], ranks=dict(flow=0, wide=0, growth=0), exit=calendar[1]),
        dict(base, day=calendar[0], code="600002", ranks=leader, exit=calendar[1]),
        dict(base, day=calendar[0], code="600003", ranks=dict(flow=4, wide=8, growth=2), exit=calendar[1]),
        dict(base, day=calendar[2], code="600003", ranks=leader, exit=None,
             status="待次日", quarter="2024-01-01"),
    ]
    reference = study.observe(events, calendar, 1)
    monkeypatch.setattr(study, "rankings", lambda root, prior: (events, calendar))
    monkeypatch.setattr(study, "frozen", lambda root, sha: {"records": reference})
    report = study.study(ROOT)
    assert report["positive"] == 3
    assert [r["all"]["signals"] for r in report["results"]] == [1, 1, 2, 1, 2, 1]
    assert [r["fixed"]["signals"] for r in report["results"]] == [1] * 6
    assert [r["fixed"]["none"] for r in report["results"]] == [1, 1, 1, 0, 1, 0]
    reference.clear()
    with pytest.raises(ValueError, match="首名覆盖未复现"):
        study.study(ROOT)
