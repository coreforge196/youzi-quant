"""用合成行情验证智能止盈的时界、委托优先级和反转统计。"""

import numpy as np
import pytest
from desk_replay import replay_desk
from ma520_smart_exit import capital_bound
from ma520_smart_exit_study import (
    SMART,
    Vote,
    decisions,
    extend,
    follow,
    review,
    selection_audit,
)
from test_ma520_hold import fixture


def setup_position():
    """第 4 日收盘相对开盘买入价涨 5%，计划第 8 日退出。"""
    days, tape, plan = fixture()
    tape.raw["close"][25:, 0] = 525
    for key in ("opening", "prev"):
        tape.raw[key][26:, 0] = 525
    votes = {(days[25], "600001"): Vote(1, -1, 1, 1, -1, 1, 1, 0)}
    return days, tape, plan, votes


def test_time_bound_includes_valuation_and_delays():
    np.testing.assert_array_equal(
        capital_bound(np.array([2, 3, 7]), np.array([5, 8, 9]), 10), [6, 8, 10]
    )


@pytest.mark.parametrize(
    "mode,exit_at",
    [
        (SMART, 26),
        ("fixed", 26),
        ("daily_sign", 26),
        ("daily_gain", 29),
        ("triple", 29),
        ("triple_gain", 29),
        ("gate", 26),
        ("cash", 26),
    ],
)
def test_horizon_respects_only_its_own_scores(mode, exit_at):
    days, tape, plan, votes = setup_position()
    (trade,) = replay_desk(days, plan, tape, on_close=review(votes, mode))["trades"]
    assert trade["exit"] == days[exit_at] and not trade["at_open"]


def test_no_extra_extension_when_below_four_percent_or_pending():
    days, tape, plan = fixture()
    (trade,) = replay_desk(days, plan, tape, on_close=review({}, "triple"))["trades"]
    assert trade["exit"] == days[26]
    for attrs in ({"trigger": days[24]}, {"deferred": True}):
        pos = {"entered": 21, "due": 29, "deferred": False, **attrs}
        review({}, "fixed")(pos, days[25], 25)
        assert pos["due"] == 29


def test_frozen_pairs_replay_blocked_exit_and_report_open():
    days, tape, plan, votes = setup_position()
    tape.raw["status"][26, 0] = 2
    tape.raw["opening"][27, 0] = 515

    def inspect(calendar):
        run = replay_desk(calendar, plan, tape, on_close=review(votes, SMART))
        (row,) = decisions(tape, calendar, plan, votes, run["ledger"][-1]["nav"])
        return row

    row = inspect(days)
    assert row["exit5"] == days[27] and row["exit8"] == days[29]
    assert row["reversed"] == replay_desk(days, plan, tape)["cash"]
    assert row["net5"] < row["net8"]
    tail = inspect(days[:28])
    assert tail["net8"] is None and tail["exit8"] is None
    assert selection_audit([tail])["closed"] == 0


def test_reversal_requires_matching_code_and_date():
    days, tape, plan, votes = setup_position()
    for key in ((days[24], "600001"), (days[25], "600002")):
        (trade,) = replay_desk(
            days, plan, tape, on_close=review(votes, SMART, reverse=key)
        )["trades"]
        assert trade["exit"] == days[26]
    with pytest.raises(ValueError):
        extend(next(iter(votes.values())), "unknown")


def test_peak_and_postponement_guard():
    days, tape, plan, votes = setup_position()

    def trade(mode):
        (result,) = replay_desk(days, plan, tape, on_close=follow(tape, votes, mode))[
            "trades"
        ]
        return result

    assert trade("rescue")["exit"] == days[29]
    assert trade("peak")["exit"] == days[29]
    assert trade("one")["exit"] == days[26]
    votes[days[25], "600001"] = Vote(*([1.0] * 8))
    assert trade("one")["exit"] == days[27]
    tape.raw["close"][26, 0] = 510
    tape.raw["opening"][27, 0] = 507
    tape.raw["prev"][27, 0] = 510
    protected = trade("guard")
    assert protected["trigger"] == days[26] and protected["exit"] == days[27]
    assert protected["reason"] == "延期保护" and protected["at_open"]
    tape.raw["close"][26, 0] = 470
    tape.raw["prev"][27, 0] = 470
    assert trade("guard")["reason"] == "止损"


def test_combinations_count_ties_and_exclude_unsettled():
    rows = [
        {"net5": 1, "net8": v, "extend": {SMART: i < 2}}
        for i, v in enumerate([4, 2, 2, 1, None])
    ]
    result = selection_audit(rows)
    assert result["closed"] == 4 and result["kept"] == 2
    assert result["total"] == 6 and result["at_least"] == 2
    assert result["score"] == 4
