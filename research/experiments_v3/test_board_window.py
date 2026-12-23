"""合成日线仅验证首板时序、模拟成交边界和样本一致性。"""

import numpy as np
import pytest
from board_window_audit import attribute, supplement
from board_window_study import (
    comparisons,
    factor_groups,
    observable,
    signals,
    verify_trades,
)
from board_window_train import event, first_board, labels
from desk_replay import replay_desk
from test_start_exit import scenario


@pytest.mark.parametrize(
    "closes,offset",
    [
        ((550, 550, 550), 1),
        ((505, 556, 556), 2),
        ((500, 500, 550), 3),
        ((500, 500, 500, 550), 0),
    ],
)
def test_first_close_and_window(closes, offset):
    _, _, tape = scenario(*closes)
    assert event(tape, 0, 0) == (offset, True, offset > 0)
    tape.raw["close"][4:] = 0
    assert first_board(tape.raw, 0, 0) == offset


@pytest.mark.parametrize("opening", [505, 550, 450])
def test_gap_or_limit_is_not_a_fill(opening):
    _, _, tape = scenario(550)
    tape.raw["opening"][1] = opening
    assert event(tape, 0, 0) == (1, False, False)


def test_stop_precedes_board_but_blocked_open_does_not_sell():
    _, _, tape = scenario(480, 528)
    assert event(tape, 0, 0) == (2, True, False)
    tape.raw["opening"][2] = 528
    assert event(tape, 0, 0) == (2, True, True)


def test_halt_missing_risk_and_reference_break_are_unknown():
    days, _, tape = scenario(500, 550)
    for status in (0, 2, 3, 4):
        tape.raw["status"][1] = status
        assert first_board(tape.raw, 0, 0) == -1
    tape.raw["status"][1] = 1
    tape.raw["prev"][2] = 499
    assert first_board(tape.raw, 0, 0) == -1
    assert first_board(tape.raw, len(days) - 1, 0) == -1
    with pytest.raises(ValueError):
        first_board(tape.raw, 2, 0)


def test_full_date_maturity_and_no_invented_hit():
    t = np.array([0, 0, 0, 0])
    end = np.array([6, 6, 1, 6])
    target = np.array([1.0, -1.0, 0.0, 1.0])
    events = np.array([[1, 1, 1], [3, 1, 1], [1, 0, 0], [-1, 1, 0]])
    known, gain, bonus, hit = labels(t, end, target, events, 10)
    assert known.tolist() == [6, 6, 3, 10]
    assert bonus[:3].tolist() == [2.0, -1.0, 0.0]
    assert np.isnan([gain[-1], bonus[-1], hit[-1]]).all()
    cases = supplement(t, end, target, events, 10)
    assert cases["retain"][1].tolist() == [2.0, -1.0, 0.0, 1.0]
    assert cases["delay"][0].tolist() == [6, 6, 3, 6]
    assert cases["retain"][0].tolist() == end.tolist()
    events[2, 2] = 1
    with pytest.raises(ValueError):
        labels(t, end, target, events, 10)


def test_unobservable_after_cutoff_and_same_day_comparison():
    yes = {"offset": 2, "bought": True, "caught": True}
    no = {"offset": 0, "bought": True, "caught": False}
    assert observable(yes, 2) and not observable(yes, 1)
    assert not observable(no, 2) and observable(no, 3)
    row = comparisons({"d": yes, "e": yes}, {"base": {"d": no, "f": yes}})
    assert row["base"] == {"count": 1, "gain": 1, "loss": 0}
    assert signals([yes, no])["timing"] == [0, 1, 0]
    missing = {**yes, "expansion": True, "rising": False, "leading": None}
    data = factor_groups({"d": {"600001": missing}}, {"d": 2})
    assert data["leading"]["missing"] == 1 and data["leading"]["no"]["count"] == 0


def test_occupied_account_cannot_add_a_second_capture():
    days, plan, tape = scenario(500, 550, 535, 525, 515)
    plan[days[1]] = [{"day": days[1], "code": "600001", "price": 5.0}]
    trades = replay_desk(days, plan, tape)["trades"]
    observations = {
        d: {"600001": {"offset": 2 - i, "caught": True, "bought": True}}
        for i, d in enumerate(days[:2])
    }
    selected = {d: r["600001"] for d, r in observations.items()}
    caught = verify_trades(days, selected, trades)
    assert caught == 1
    row = {"events": {"account": caught}, "trades": trades}
    detail = attribute(tape, days, plan, observations, row)
    assert detail["blocked"] == 1 and detail["pending"] == 0
    assert detail["other"] == 0 and detail["profit"] == trades[0]["profit"]
