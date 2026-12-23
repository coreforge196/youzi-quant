"""合成数据只检验同日标签、市场强弱和名次处理。"""

import numpy as np
import pytest
from anticipate import Tape
from ma520_regime import (
    attribution,
    check,
    dead_cross,
    first,
    ranks,
    skip_cross,
    start_audit,
    strong_days,
)
from ma520_relative import relative_labels
from ma520_train import FIELDS
from strength_timing import mature


def test_centered_outcome_only_uses_closed_peers_and_never_releases_partial_day():
    times = np.array([0, 0, 0, 1, 1, 2, 2])
    growth = np.array([3.0, -1.0, 0.0, 4.0, 6.0, np.nan, -2.0])
    net = growth.copy()
    net[2] = np.nan
    labels = relative_labels(times, net, growth)
    np.testing.assert_allclose(
        labels,
        [[1, 2], [-1, -2], [0, 0], [0, -1], [0, 1], [np.nan, np.nan], [0, 0]],
        equal_nan=True,
    )
    ready = mature(times, np.array([3, 4, 1, 6, 5, 10, 5]), 6)
    assert ready.tolist() == [0, 1, 2]


def test_unfilled_days_do_not_leak_into_next_day():
    labels = relative_labels(
        np.array([0, 0, 1]), np.full(3, np.nan), np.array([0.0, 0.0, np.nan])
    )
    assert np.all(labels[:2] == 0) and np.isnan(labels[2]).all()
    with pytest.raises(ValueError, match="增长不符"):
        relative_labels(np.array([1]), np.array([np.nan]), np.array([1.0]))


def test_same_score_same_rank_independent_of_turnover():
    codes = np.array(["600001", "600002", "600003"])
    amounts = np.array([200.0, 150.0, 100.0])
    direction = np.array([1.0, 1.0, 1.0])
    growth = np.array([0.0, 1.0, 2.0])
    np.testing.assert_allclose(ranks(np.array([3.0, 3.0, 1.0])), [1.5, 1.5, 3.0])
    assert first(codes, amounts, direction, growth, pair=True) == "600003"
    assert first(codes, amounts, direction, growth, pair=False) == "600001"
    with pytest.raises(ValueError, match="缺失"):
        ranks(np.array([np.nan, 1.0]))


def test_breadth_uses_previous_five_days_not_future():
    raw = {
        key: np.ones((9, 4), dtype=int) for key in ("status", "amount", "prev", "close")
    }
    raw["amount"] *= 100
    raw["close"][:, :3] = 2
    raw["close"][6, 2] = 1
    raw["amount"][7, 0] = 99
    raw["amount"][8] = 10000
    assert strong_days(raw).tolist() == [False] * 5 + [True, False, False, True]
    raw["status"][5, 0] = 2
    assert not strong_days(raw)[5]


def test_dead_cross_excludes_only_new_negative_histogram():
    x = np.zeros((4, len(FIELDS)))
    x[:, FIELDS.index("macd")] = [-1.0, -1.0, 2.0, 1.0]
    x[:, FIELDS.index("delta")] = [-2.0, -0.5, 3.0, -1.0]
    assert dead_cross(x).tolist() == [True, False, False, False]
    x[0, FIELDS.index("delta")] = -1.0
    with pytest.raises(ValueError, match="原始精度"):
        dead_cross(x)


def test_tied_flat_days_allowed_but_not_declining_independent_win():
    base = {
        "flat": 10,
        "summary": {"win": 40, "drawdown": -30, "total": 10},
        "single": {"win": 44},
    }
    row = {
        "flat": 10,
        "summary": {
            "win": 50,
            "drawdown": -20,
            "total": 11,
            "stress": 2,
            "trimmed": 3,
            "closed": 35,
        },
        "single": {"win": 44, "missing": 0},
    }
    assert check(row, base) == []
    row["single"]["win"] = 43
    assert check(row, base) == ["独立胜率或覆盖不足"]


def test_skip_preserves_full_order_and_never_requires_a_pick():
    indices = np.array([2, 1, 0])
    assert skip_cross(indices, np.array([True, True, False])) == 2
    assert skip_cross(indices, np.array([False, False, True])) == 1
    assert skip_cross(indices, np.ones(3, dtype=bool)) is None


def test_flat_does_not_change_profit_loss_ratio():
    stats = attribution([{"net": v} for v in (2.0, 0.0, -2.0, 4.0)])
    assert stats["ratio"] == 1.5 and stats["positive"] == 2 and stats["negative"] == 1
    assert attribution([])["ratio"] is None


def test_start_audit_does_not_use_a_signal_before_start():
    days = [str(d) for d in np.busday_offset("2024-01-02", np.arange(45))]
    raw = {k: np.full((45, 1), 500) for k in ("opening", "close", "prev", "amount")}
    raw.update(days=days, codes=["600001"], status=np.ones((45, 1)))
    plans = {
        n: {days[0]: "600001"}
        for n in ("official", "joint", "direction", "direction_skip")
    }
    result = start_audit(Tape(raw), plans, days)
    assert len(result) == 20
    assert result[days[0]]["direction_skip"]["closed"] == 1
    assert result[days[1]]["direction_skip"]["closed"] == 0
