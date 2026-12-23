"""对照组、时点边界、同日并列与冻结信号风险。数据仅用于单元测试。"""
import numpy as np
import pytest

from anticipate import Tape
from fill_factor_audit import pairs, stats
from fill_factor_study import admitted, failed, select
from fill_start_check import check_day
from period_rank import INPUTS
from fill_factors import activity, leadership
from test_desk_replay import sample


def prices():
    close = np.full((16,7), 500)
    close[13,0] = 505
    pc = np.vstack([close[0], close[:-1]])
    amt = np.full_like(close, 100_000_000)
    amt[13,0] *= 2
    return dict(close=close, prev=pc, amount=amt, status=np.ones_like(close),
                high=close+10, low=close-10,days=np.array([f"2026-01-{i:02d}" for i in range(1,17)]))


def test_amount_and_launch_ignore_future():
    raw = prices()
    t, c = np.array([13]), np.array([0])
    money, launch = activity(raw,t,c)
    np.testing.assert_allclose(money[0], [1,1/3,.2,.2])
    np.testing.assert_allclose(launch[0], [1,1,2,7/12])
    for name in ("amount","status","prev","close","high","low"):
        raw[name][14:] = 0
    np.testing.assert_equal(activity(raw,t,c), (money,launch))
    raw["status"][0,0] = 0
    with pytest.raises(ValueError):
        activity(raw,t,c)


def test_sector_snapshot_strict_and_peer_exclusion():
    raw = prices()
    days = np.array(["2026-01-13","2026-01-14"])
    mapping = np.array([[1,1,1,1,1,1,2],[0,0,0,0,0,0,0]])
    t, c = np.array([13,13,13]), np.array([0,1,6])
    data = leadership(raw,t,c,days,mapping)
    np.testing.assert_allclose(data[0], [6/31,1,.01,1])
    np.testing.assert_allclose(data[1], [5/31,.4,-.002,-.2])
    assert np.isnan(data[2]).all()
    raw["status"][11,4] = 2
    assert np.isnan(leadership(raw,t,c,days,mapping)).all()


def test_flat_prices_and_non_contiguous_inputs():
    raw = prices()
    raw["high"] = raw["low"] = raw["close"].copy()
    _, launch = activity(raw,np.array([13]),np.array([2]))
    assert np.isnan(launch[0,[0,3]]).all()
    with pytest.raises(ValueError):
        activity(raw,np.array([12]),np.array([1]))


def test_weak_pool_requires_original_admission_and_positive_score():
    raw = dict(days=np.array(["2026-12-17"]),codes=np.array(["600001","600002","600003"]))
    x = np.zeros((3,len(INPUTS)))
    x[:,INPUTS.index("breadth")] = .45
    x[:,INPUTS.index("industry")] = [.65,.70,.62]
    data = dict(matrix=x,times=np.zeros(3,dtype=int),stocks=np.arange(3),weak=np.array([.1,-.1,.2]),
                original=np.zeros((3,4)))
    official = {"2026-12-17":[dict(size=1,code="600001")]}
    result = admitted(raw,data,official,np.array([]),np.array([]))
    assert result["2026-12-17"].tolist() == [0]
    with pytest.raises(ValueError):
        admitted(raw,data,{},np.array([]),np.array([]))


def test_research_export_has_quarter_and_schema_guard(tmp_path):
    class Model:
        def feature_name(self):
            return list(INPUTS)
    for day in ("2026-12-17","2027-01-05"):
        with pytest.raises(ValueError,match="季度或因子"):
            check_day(tmp_path,day,Model())


def test_same_rank_preference_and_no_substitution():
    codes = np.array(["600003","600002","600001"])
    pool = {"day":np.arange(3)}
    prices = np.full(3,5.)
    ranked, confirmed = select(pool,codes,prices,np.array([0,2,2]))
    assert ranked["day"][0]["code"] == "600001"
    assert not confirmed
    ranked, confirmed = select(pool,codes,prices,np.ones(3))
    assert ranked == confirmed and ranked["day"][0]["code"] == "600003"
    with pytest.raises(ValueError):
        select(pool,codes,prices,np.array([1., np.nan,0.]))


def test_improvement_requires_both_controls_and_pressure():
    row = dict(closed=31, stress=1, trimmed=2, total=4, win=51, drawdown=-9)
    base = dict(total=3, win=50, drawdown=-10)
    assert not failed(row,[base])
    assert failed(row,[base, dict(base,win=51)]) == ["胜率未改善"]
    assert len(failed(dict(row,closed=29,trimmed=-1,drawdown=-15),[base])) == 3


def test_pairs_use_signal_close_after_window_offset():
    days, _, tape = sample()
    raw = {k:np.repeat(tape.raw[k],2,axis=1) for k in ("opening","close","prev","status","amount")}
    raw.update(days=days,codes=["600001","600002"])
    raw["close"][0] = 300
    raw["close"][9,1] = 530
    base, changed = {days[3]:"600001"}, {days[3]:"600002"}
    result = pairs(Tape(raw),days[3:],base,changed)
    assert result["both"]["won"] == 1 and result["all"]["mean"] > 5
    pending = pairs(Tape(raw),days[3:7],base,changed)
    assert pending["all"]["count"] == 0 and pending["skipped"] == {"未结或持仓行情缺失":1}


def test_paired_outcomes_preserve_missing_and_ties():
    days, _, tape = sample()
    base = {days[-1]:"600001"}
    changed = {days[-1]:"600002"}
    assert pairs(tape,days,base,changed)["skipped"] == {"缺次日":1}
    with pytest.raises(ValueError):
        pairs(tape,days,base,{})
    assert stats([1.,-2.,0.])["tied"] == 1
