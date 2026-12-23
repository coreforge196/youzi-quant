"""一周持有只在第三日晚复判，复判输入与未来卖价隔离。"""

import numpy as np
import pytest
from desk_replay import replay_desk
from test_cycle_phase import history
from week_keep_extension import compare
from week_keep_study import paired, reviewer
from week_keep_train import decision, technical


@pytest.mark.parametrize(
    ("mode", "score", "day", "opening"),
    [
        ("original", 1, 6, False),
        ("three", 1, 3, False),
        ("five", 1, 5, False),
        ("model", 0, 4, True),
        ("model", 1, 5, False),
        ("trend", 1, 4, True),
        ("next", 1, 4, True),
    ],
)
def test_day_includes_entry(mode, score, day, opening):
    days, plan, tape = history(500, 500, 500, 510, 515)
    checks = {days[0]: {"600001": {"day": days[3], "score": score, "trend": False}}}
    log = []
    (trade,) = replay_desk(
        days, plan, tape, exit_rule=reviewer(tape, checks, mode, log)
    )["trades"]
    assert trade["exit"] == days[day] and trade["at_open"] is opening
    assert len(log) == int(mode in ("model", "next", "trend"))


def test_comparable_window_and_rsi():
    _, _, tape = history(510)
    assert technical(tape.raw, 19, 0) is None
    assert technical(tape.raw, 24, 0)[2] == 50
    assert technical(tape.raw, 25, 0)[2] == 100
    _, _, tape = history(490)
    assert technical(tape.raw, 25, 0)[2] == 0
    tape.raw["prev"][17, 0] = 501
    assert technical(tape.raw, 25, 0) is None


def test_future_prices_affect_label_and_maturity_only():
    records = []
    for price in (530, 572):
        _, _, tape = history(500, 500, 500, 520, price)
        records.append(
            decision(tape, tape.raw["days"].tolist(), np.zeros((40, 5)), 24, 0)
        )
    a, b = records
    assert a[0] == b[0] == 27
    np.testing.assert_equal(a[2], b[2])
    assert a[3] == 29 and b[3] == 30
    assert a[4] != b[4]


def test_stop_overrides_and_missing_prediction_fails():
    days, plan, tape = history(500, 500, 480, 510, 510)
    (trade,) = replay_desk(days, plan, tape, exit_rule=reviewer(tape, {}, "model"))[
        "trades"
    ]
    assert trade["exit"] == days[4] and "止损" in trade["reason"]
    assert decision(tape, tape.raw["days"].tolist(), np.zeros((40, 5)), 24, 0) is None
    days, plan, tape = history()
    with pytest.raises(ValueError, match="缺少"):
        replay_desk(days, plan, tape, exit_rule=reviewer(tape, {}, "model"))


def test_extension_only_after_day_five():
    days, plan, tape = history(500, 500, 500, 510, 520, 525, 530, 535, 540)
    base = replay_desk(days, plan, tape)
    original = {"trades": base["trades"], "nav": base["ledger"][-1]["nav"]}
    result = compare(tape, days, plan, original)
    assert result["better"] == result["closed"] == 1 and result["delta"] > 0
    assert not result["passed"]
    assert base["trades"][0]["exit"] == days[9]


def test_unfinished_pair_is_not_profit():
    days, plan, tape = history(500, 500, 500, 510, 515)
    checks = {days[0]: {"600001": {"day": days[3], "score": 1, "trend": False}}}
    partial = paired(tape, days[:5], plan, checks)["keep"]
    assert (
        partial["pending"] == 1 and partial["closed"] == 0 and partial["mean"] is None
    )
    complete = paired(tape, days, plan, checks)["keep"]
    assert complete["better"] == 1 and complete["mean"] > 0
