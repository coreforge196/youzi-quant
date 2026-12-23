"""逐日续持的时序、风控和交易归因。行情只用于合成测试。"""

import numpy as np
import pytest
from desk_replay import replay_desk
from holding_rotation import replay_scenarios
from ma520_daily_attribution import split
from ma520_daily_hold import AGES, observations
from ma520_daily_hold_study import Signal, reviewer
from ma520_hold_study import paired
from test_ma520_hold import fixture


def test_no_future_features_and_delayed_exit():
    days, tape, _ = fixture()
    market = np.zeros((len(days), 5))

    def rows():
        return observations(tape, days, market, days[20], "600001")

    before = rows()
    assert [r[2] for r in before] == list(AGES)
    assert before[0][3] == 27
    tape.raw["status"][27, 0] = 2
    tape.raw["opening"][28, 0] = 516
    after = rows()
    assert after[0][3] == 28 and after[0][5] != before[0][5]
    np.testing.assert_array_equal(after[0][-1], before[0][-1])
    assert 6 not in [r[2] for r in after]
    short = observations(tape, days[:28], market, days[20], "600001")
    assert short[0][3] == 28 and np.isnan(short[0][5])


def test_rolling_never_extends_more_than_a_day():
    days, tape, plan = fixture()
    scores = {(days[21 + i], "600001", i): Signal(False, 1.0, 1.0) for i in AGES}

    def exit_day(mode):
        (trade,) = replay_desk(days, plan, tape, on_close=reviewer(scores, mode))[
            "trades"
        ]
        return trade["exit"]

    assert exit_day("ma") == days[26]
    assert exit_day("always") == days[32]
    assert exit_day("lengthen") == days[32]
    scores[days[26], "600001", 5] = Signal(True, 1.0, 0.0)
    assert exit_day("both") == days[27]
    assert exit_day("gain") == days[32]
    scores[days[25], "600001", 4] = Signal(True, 0.0, 1.0)
    assert exit_day("both") == days[26]
    with pytest.raises(ValueError):
        reviewer(scores, "unknown")


def test_original_extension_and_stop_have_priority():
    days, tape, plan = fixture()
    tape.raw["close"][21:, 0] = 525
    for k in ("opening", "prev"):
        tape.raw[k][22:, 0] = 525
    scores = {
        (days[25], "600001", 4): Signal(True, 1.0, -1.0),
        (days[28], "600001", 7): Signal(False, 0.0, 0.0),
    }

    def trade(mode):
        return replay_desk(days, plan, tape, on_close=reviewer(scores, mode))["trades"][
            0
        ]

    assert trade("shorten")["exit"] == days[26]
    assert trade("lengthen")["exit"] == days[29]
    scores[days[25], "600001", 4] = Signal(True, 1.0, 1.0)
    assert trade("shorten")["exit"] == days[29]
    tape.raw["close"][25, 0] = 482
    tape.raw["prev"][26, 0] = 482
    tape.raw["opening"][26, 0] = 482
    assert trade("both")["reason"] == "止损" and trade("both")["at_open"]


def test_pairing_and_scenarios_resimulate():
    days, tape, plan = fixture()
    tape.raw["close"][27, 0] = 520
    tape.raw["prev"][28, 0] = 520
    assert paired(tape, days, plan, extra_days=1)["positive"] == 1
    assert paired(tape, days, plan)["mean"] == 0
    with pytest.raises(ValueError):
        paired(tape, days, plan, extra_days=0)
    scores = {
        (days[25], "600001", 4): Signal(True, 1.0, 1.0),
        (days[26], "600001", 5): Signal(True, -1.0, 1.0),
    }
    base, stress, removed = replay_scenarios(
        tape, days, plan, set(), False, on_close=reviewer(scores, "gain")
    )
    assert base["cash"] > stress["cash"] > removed["cash"] == 40000
    old = replay_desk(days, plan, tape, record_actions=True)
    report = split(old, base, plan)
    assert report["summary"]["changed"]["better"] == 1
    assert report["ratio"] == pytest.approx(base["cash"] / old["cash"])
    assert split(base, removed, plan)["summary"]["removed"]["count"] == 1
    open_run = replay_desk(days[:24], plan, tape, record_actions=True)
    assert split(open_run, open_run, plan)["summary"]["open"]["count"] == 1
