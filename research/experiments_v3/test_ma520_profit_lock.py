"""用合成行情验证浮盈判断、提前委托、风险边界和配对胜率。"""

import numpy as np
import pytest
from desk_replay import replay_desk
from ma520_profit_lock import eligible, opportunities, targets
from ma520_profit_lock_study import Signal, pairing, protect, verdict
from test_ma520_hold import fixture


def unchanged(pos: dict, day: str, i: int) -> None:
    """保留原到期日。"""


def test_net_profit_and_unsettled_targets():
    pos = {
        "entered": 0,
        "deferred": False,
        "paid": 100080,
        "value": 100200,
        "stress": False,
    }
    assert not eligible(pos, 0)
    pos["value"] = 100300
    assert eligible(pos, 4) and not eligible(pos, 5)
    assert not eligible({**pos, "stress": True, "paid": 100180}, 1)
    assert not eligible({**pos, "trigger": "卖出"}, 1)
    assert not eligible({**pos, "deferred": True}, 1)
    out = targets(np.array([0, 1, 2, -1, np.nan]), np.array([1, 0, 1, -18, 1]))
    np.testing.assert_equal(out["win"], [-1, 1, 0, 0, np.nan])
    np.testing.assert_equal(out["gain"], [-1, 1, 1, 10, np.nan])


def test_tomorrow_open_not_signal_close_and_suspension():
    days, tape, plan = fixture()
    market = np.zeros((len(days), 5))

    def data(calendar):
        return opportunities(tape, calendar, market, days[20], "600001", unchanged)

    original = data(days)
    assert [row[2] for row in original] == list(range(5))
    tape.raw["status"][22, 0] = 2
    tape.raw["opening"][23, 0] = 485
    changed = data(days)
    np.testing.assert_equal(original[0][-1], changed[0][-1])
    assert changed[0][3] == 26 and changed[0][4] < 0 < changed[0][5]
    assert [row[2] for row in changed] == [0, 2, 3, 4]
    fn = protect({}, unchanged, "always")
    (trade,) = replay_desk(days, plan, tape, on_close=fn)["trades"]
    assert trade["trigger"] == days[21] and trade["exit"] == days[23]
    assert trade["at_open"] and trade["net"] == changed[0][4]
    tail = data(days[:25])
    assert tail[0][3] == 25 and np.isnan(tail[0][5])


@pytest.mark.parametrize(
    "mode,exit_index",
    [
        ("always", 22),
        ("both", 22),
        ("weak", 26),
        ("due", 26),
        ("plain", 23),
        ("retreat", 23),
    ],
)
def test_selective_exit_preserves_execution_day(mode, exit_index):
    days, tape, plan = fixture()
    tape.raw["close"][21, 0] = 520
    tape.raw["prev"][22, 0] = 520
    predictions = {
        (days[21 + a], "600001", a): Signal(1.0, 1.0, False) for a in range(5)
    }
    fn = protect(predictions, unchanged, mode)
    (trade,) = replay_desk(days, plan, tape, on_close=fn)["trades"]
    assert trade["exit"] == days[exit_index]
    assert trade["at_open"] == (mode != "weak")
    if mode == "retreat":
        predictions[days[22], "600001", 1] = Signal(0.0, 1.0, True)
        (trade,) = replay_desk(days, plan, tape, on_close=fn)["trades"]
        assert trade["exit"] == days[24]


def test_protection_cannot_cancel_risk_orders():
    days, tape, plan = fixture()
    tape.raw["close"][21, 0] = 475
    tape.raw["prev"][22, 0] = 475
    tape.raw["opening"][22, 0] = 470
    (trade,) = replay_desk(days, plan, tape, on_close=protect({}, unchanged, "both"))[
        "trades"
    ]
    assert trade["reason"] == "止损" and trade["trigger"] == days[21]


def test_pairing_and_benchmark_requirements():
    result = pairing({1: False, 2: True, 3: True}, {1: True, 2: False, 4: False})
    assert result == {
        "common": 2,
        "saved": 1,
        "spoiled": 1,
        "added": 1,
        "added_wins": 0,
        "removed": 1,
        "removed_wins": 1,
    }
    stats = {
        "total": 10,
        "win": 50,
        "drawdown": -5,
        "closed": 45,
        "stress": 4,
        "trimmed": 3,
    }
    windows = {
        "full": {
            "base": {"summary": stats, "flat": 10},
            "trial": {"summary": {**stats, "closed": 42}, "flat": 9},
        }
    }
    row = {"win": 50, "final": 40500}
    years = {
        "windows": {"a": {"base": row, "trial": row}},
        "summary": {k: {"median": 40500, "min": 40500} for k in ("base", "trial")},
    }
    check = verdict(windows, years, "trial", "base")
    assert check["failed"] == {"full": ["胜率", "笔数"], "annual": ["双胜窗口"]}
    assert not check["passed"]
