"""同日买入比较的信号边界、未成交和配对核验。"""

import math

import numpy as np
import pytest
from desk_replay import replay_desk
from ma520_challenger import FULL, PANEL, TECH, outcome, technical
from ma520_challenger_audit import restore
from ma520_challenger_study import confirmation, events, restrict, select
from test_ma520_hold import fixture


def test_technical_no_future_data_and_breaks():
    price = np.arange(500, 565).reshape(-1, 1)
    raw = {
        "close": price.copy(),
        "high": price + 2,
        "low": price - 2,
        "prev": price - 1,
        "amount": np.full_like(price, 100000000),
        "status": np.ones_like(price),
    }

    def vector():
        return technical(raw, np.array([62]), np.array([0]))[0]

    before = vector()
    assert np.isfinite(before).all()
    assert before[TECH.index("rsi14")] == 100
    assert before[TECH.index("ma_gap")] > 0
    raw["close"][63, 0] = 200
    np.testing.assert_array_equal(vector(), before)
    raw["status"][30, 0] = 2
    assert np.isnan(vector()[TECH.index("kd_gap")]) and np.isfinite(vector()[-1])
    raw["prev"][60, 0] = 402
    assert np.isnan(vector()[2:]).all()


def test_rank_only_eligible_and_stable_tie_break():
    allowed = np.array([False, True, True, True])
    win = np.array([8.0, 4.0, 3.0, 1.0])
    gain = np.array([9.0, 1.0, 2.0, 0.0])
    assert select(win, gain, "full", allowed) == 0
    assert select(win, gain, "confirm", allowed) == 1
    assert select(win, -gain, "confirm", allowed) is None
    assert select(win, -gain, "win", allowed) == 0
    assert select(-win, gain, "gain", allowed) == 0
    assert select(-win, gain, "tech", allowed) is None
    with pytest.raises(ValueError):
        select(win, np.array([np.nan] * 4), "full", allowed)


def test_industry_missing_and_market_split():
    x = np.ones((5, len(FULL)))
    x[:, FULL.index("amount_ratio")] = 1.2
    x[:, FULL.index("lead5")] = 0.6
    for i, field in enumerate(("delta", "kd_gap", "amount_ratio", "lead5")):
        x[i, FULL.index(field)] = np.nan if field == "lead5" else 0
    assert confirmation(x).tolist() == [False] * 4 + [True]
    for strong in (True, False):
        result = restrict("甲", "乙", False, strong)
        assert result["unanimous"] == "甲"
        assert result["strong" if strong else "other"] == "乙"
        assert result["other" if strong else "strong"] == "甲"
    assert set(restrict("甲", "甲", True, True).values()) == {"甲"}


def test_exit_date_growth_and_unfilled_labels():
    days, tape, plan = fixture()

    def delay(pos, day, i):
        if i - pos["entered"] == 4:
            pos["due"] = i + 4

    known, growth = outcome(tape, days, 20, 0, delay)
    run = replay_desk(days, plan, tape, on_close=delay)
    assert known == 29 and days[known] == run["trades"][0]["exit"]
    assert growth == pytest.approx(100 * math.log(run["cash"] / 40000))
    assert np.isnan(outcome(tape, days[:28], 20, 0, delay)[1])
    tape.raw["opening"][21, 0] = 505
    assert outcome(tape, days, 20, 0, delay) == (21, 0.0)


def test_unsettled_day_and_breakeven_are_distinct(tmp_path):
    days = np.array(
        ["2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07", "2025-01-08"]
    )
    np.savez(
        tmp_path / PANEL,
        days=days,
        codes=["甲", "乙"],
        t=[0, 0, 1, 1, 2, 2],
        c=[0, 1] * 3,
        y=[0, 1, 0, -1, 1, np.nan],
        known=[2, 3, 2, 4, 4, 5],
    )
    signals = {
        k: {d: code for d in days[:3]}
        for k, code in (("official", "甲"), ("confirm", "乙"))
    }
    report = events(tmp_path, signals, {days[0]: False})
    assert report["settled"] == 2 and report["rows"]["official"]["closed"] == 1
    assert report["rows"]["confirm"]["gained_fill"] == 1
    assert report["conditional"]["other"] == {
        "available": 1,
        "paired": 1,
        "rescued": 1,
        "lost": 0,
    }


def test_restore_exactly_one_signal():
    old = {"a": 1, "b": 2}
    new = {"a": 3, "b": 4}
    assert restore(old, new, "a") == {"a": 1, "b": 4}
    assert new["a"] == 3
    with pytest.raises(ValueError):
        restore(old, {"a": 3}, "a")
