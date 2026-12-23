"""使用合成价格检查信号时序、延期受阻及机会成本。"""

import numpy as np
import pytest
from anticipate import Tape
from desk_replay import replay_desk
from golden_study import orders
from ma520_hold import observe
from ma520_hold_study import paired, reviewer, verdict
from ma520_reinvest import capital_gap


def fixture() -> tuple:
    """两只合成股票，甲买后涨 2%，乙在换仓日收涨 4%。"""
    days = np.busday_offset("2025-01-02", np.arange(40)).astype(str).tolist()
    close = np.full((40, 2), 500)
    close[21:, 0] = 510
    close[27:, 1] = 520
    prev = np.vstack((close[:1], close[:-1]))
    tape = Tape(
        {
            "days": days,
            "codes": ["600001", "600002"],
            "status": np.ones_like(close),
            "amount": np.full_like(close, 100000000),
            "prev": prev,
            "opening": prev.copy(),
            "close": close,
            "high": np.maximum(prev, close),
            "low": np.minimum(prev, close),
        }
    )
    return days, tape, orders(tape, {days[20]: "600001"})


def test_both_reviews_change_only_untriggered_holding():
    days, tape, plan = fixture()
    scores = {(days[25], "600001", 4): 0.2, (days[28], "600001", 7): 0.1}
    for key, due in [
        ("base", 26),
        ("veto", 26),
        ("first", 29),
        ("second", 26),
        ("both", 32),
    ]:
        [trade] = replay_desk(days, plan, tape, on_close=reviewer(scores, key))[
            "trades"
        ]
        assert trade["exit"] == days[due]
    scores[days[25], "600001", 4] = 0
    [trade] = replay_desk(days, plan, tape, on_close=reviewer(scores, "both"))["trades"]
    assert trade["exit"] == days[26]
    with pytest.raises(ValueError, match="缺少续持"):
        replay_desk(days, plan, tape, on_close=reviewer({}, "both"))


def test_veto_only_cancels_original_extension():
    days, tape, plan = fixture()
    tape.raw["close"][21:, 0] = 525
    for k in ("opening", "prev"):
        tape.raw[k][22:, 0] = 525
    scores = {(days[25], "600001", 4): -1.0}
    [trade] = replay_desk(days, plan, tape, on_close=reviewer(scores, "veto"))["trades"]
    assert trade["exit"] == days[26]
    tape.raw["close"][25, 0] = 477
    tape.raw["prev"][26, 0] = 477
    tape.raw["opening"][26, 0] = 477
    [trade] = replay_desk(days, plan, tape, on_close=reviewer({}, "both"))["trades"]
    assert trade["reason"] == "止损" and trade["at_open"]


def test_future_price_changes_label_not_decision_features():
    days, tape, _ = fixture()
    market = np.zeros((len(days), 5))
    rows = observe(tape, days, market, days[20], "600001")
    assert [(r[1], r[3]) for r in rows] == [(4, 29), (7, 32)]
    tape.raw["close"][29, 0] = 520
    changed = observe(tape, days, market, days[20], "600001")
    np.testing.assert_equal(rows[0][-1], changed[0][-1])
    assert rows[0][5] != changed[0][5]
    tape.raw["status"][29, 0] = 2
    delayed = observe(tape, days, market, days[20], "600001")
    assert delayed[0][3] == 30
    tail = observe(tape, days[:30], market, days[20], "600001")
    assert tail[0][3] == 30 and np.isnan(tail[0][5])


def test_same_time_reinvestment_counts_only_after_actual_exit():
    days, tape, plan = fixture()
    assert paired(tape, days, plan)["closed"] == 1
    replacement = orders(tape, {days[26]: "600002"})
    idle, active = capital_gap(tape, days, replacement, 25, "600001", 4)
    assert idle == 0 and active < 0
    assert capital_gap(
        tape, days, orders(tape, {days[25]: "600002"}), 25, "600001", 4
    ) == (0, 0)
    tape.raw["status"][26, 0] = 2
    assert capital_gap(tape, days, replacement, 25, "600001", 4) == (0, 0)


def test_no_retraction_on_signal_or_deferral():
    decide = reviewer({}, "both")
    for block in ({"trigger": "submitted", "deferred": False}, {"deferred": True}):
        pos = {"entered": 1, "due": 6, **block}
        decide(pos, "2025-01-09", 5)
        assert pos["due"] == 6


def test_majority_of_annual_windows_is_required():
    scores = {"old": {"median": 1, "min": 0}, "new": {"median": 2, "min": 0}}
    windows = {
        str(i): {
            "old": {"final": 1, "win": 50},
            "new": {"final": 2, "win": 51 if i < 36 else 50},
        }
        for i in range(72)
    }
    annual = {"summary": scores, "windows": windows}
    assert not verdict({}, annual, "new", "old")["passed"]
    windows["36"]["new"]["win"] = 51
    assert verdict({}, annual, "new", "old")["passed"]
