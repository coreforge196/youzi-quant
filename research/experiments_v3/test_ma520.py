"""只用合成日线验证五二零训练中的结算、排序和退出约束。"""

from functools import partial

import numpy as np
import pytest
from desk_replay import replay_desk
from ma520_sample import industry, label
from ma520_study import choose, failures, independent, protect
from strength_timing import mature
from test_desk_replay import sample


def test_labels_observe_cost_and_actual_exit():
    days, plan, tape = sample()
    tape.raw["status"][6] = 2
    known, growth, net = label(tape, days, 0, "600001", 5.0)
    [trade] = replay_desk(days, plan, tape)["trades"]
    assert days[known] == trade["exit"] == days[7]
    assert net == trade["net"] < 0
    assert growth == pytest.approx(100 * np.log1p(trade["profit"] / 40000))
    assert not mature(np.array([0, 0]), np.array([1, known]), known).size
    assert mature(np.array([0, 0]), np.array([1, known]), known + 1).tolist() == [0, 1]


def test_unfilled_is_distinct_from_unresolved():
    days, plan, tape = sample()
    tape.raw["opening"][1] = 505
    known, growth, net = label(tape, days, 0, "600001", 5.0)
    assert known == 1 and growth == 0 and np.isnan(net)
    assert independent(tape, days, plan, None)["blocked"] == 1
    tape.raw["opening"][1] = 500
    tape.raw["status"][4] = 0
    known, growth, net = label(tape, days, 0, "600001", 5.0)
    assert known == len(days) and np.isnan([net, growth]).all()
    assert independent(tape, days, plan, None)["missing"] == 1
    assert independent(tape, days[:3], plan, None)["pending"] == 1


def test_joint_ranks_and_ties():
    codes = np.array(["600003", "600002", "600001"])
    predictions = {
        "direction": np.array([2.0, 1.0, 0.0]),
        "growth": np.array([0.0, 1.0, 2.0]),
    }
    assert choose(codes, np.array([2, 3, 3]), predictions) == {
        "direction": "600003",
        "growth": "600001",
        "joint": "600001",
    }
    predictions["growth"][0] = np.nan
    with pytest.raises(ValueError, match="打分缺失"):
        choose(codes, np.ones(3), predictions)


def test_protection_executes_at_following_open():
    days, plan, tape = sample()
    tape.raw["close"][1] = 515
    tape.raw["prev"][2] = 515
    fn = partial(protect, tape)
    [trade] = replay_desk(days, plan, tape, on_close=fn)["trades"]
    assert trade["trigger"] == days[2] and trade["exit"] == days[3]
    assert trade["at_open"] and trade["reason"] == "浮盈保护"
    assert independent(tape, days, plan, fn)["mean"] == trade["net"]


def test_ma_exit_needs_comparable_history():
    days, _, tape = sample()
    tape.raw["close"][4] = 499
    pos = {
        "code": "600001",
        "peak": 1.0,
        "value": 499,
        "entry_value": 500,
        "paid": 501,
        "entered": 3,
    }
    tape.raw["prev"][4] = 499
    protect(tape, pos, days[4], 4)
    assert "trigger" not in pos
    tape.raw["prev"][4] = 500
    protect(tape, pos, days[4], 4)
    assert pos["reason"] == "失守五日线"


def test_sector_skips_unknown_and_tiny_groups():
    sectors = np.array([1] * 6 + [0, 2])
    raw = {k: np.ones((1, 8), dtype=int) for k in ("status", "amount", "prev", "close")}
    raw["prev"] *= 100
    raw["close"] *= 100
    raw["close"][0, 0] = 103
    market, share, relative, strong, ratio = industry(
        raw, 0, np.array([0, 6, 7]), sectors
    )
    assert market[0] == 1 / 8
    assert share[0] == strong[0] == ratio[0] == 1 / 6
    assert relative[0] == pytest.approx(1 / 6 - 1 / 8)
    for field in (share, relative, strong, ratio):
        assert np.isnan(field[1:]).all()


def test_win_rate_alone_cannot_pass():
    row = {
        "summary": {
            "win": 60,
            "total": 10,
            "drawdown": -20,
            "closed": 32,
            "stress": 5,
            "trimmed": -1,
        },
        "single": {"win": 55, "missing": 0},
    }
    base = {"summary": {"win": 50, "total": 12, "drawdown": -21}}
    assert failures(row, base, {"win": 45}) == ["收益未提高", "压力未盈利"]
