"""仅用合成序列验证候选确认、风险标签和年度边界。"""

import numpy as np
import pytest
from ma520_goal import aggregate, outcome, starts
from ma520_review import shortlist, targets
from ma520_review_study import select


def test_shortlist_preserves_prior_order_and_skips_dead():
    codes = np.array([str(600000 + i) for i in range(14)])
    a = np.arange(14, dtype=float)
    selected = shortlist(codes, a, a, -a, a == 13)
    assert selected.tolist() == list(range(12, 2, -1))
    assert not shortlist(codes, a, a, -a, a >= 0).size


def test_downside_keeps_pending_and_blocked_distinct():
    win, risk = targets(np.array([-4.0, 0.0, 4.0, np.nan]))
    np.testing.assert_allclose(win, [-1, 0, 1, np.nan])
    np.testing.assert_allclose(risk, [-6, 0, 4, np.nan])


def test_review_requires_both_signs_and_retains_tie_order():
    scores = select(np.array([0.0, 1.0, 1.0]), np.array([-1.0, 2.0, 2.0]))
    assert set(scores.values()) == {1}
    scores = select(np.array([0.0, 1.0, -1.0]), np.array([-2.0, -1.0, 2.0]))
    assert scores["review"] == 0 and scores["better"] == 1
    assert select(np.array([1.0, 2.0]), np.array([-1.0, 2.0]))["review"] == 0
    with pytest.raises(ValueError, match="评分不对齐"):
        select(np.ones(2), np.ones(3))


def test_annual_windows_require_full_months():
    days = [f"2024-{i:02}-03" for i in range(1, 13)]
    assert starts(days) == []
    assert starts(days + ["2025-01-03"]) == ["2024-01-01"]
    with pytest.raises(ValueError, match="缺口"):
        starts(days[:3] + days[4:])


def test_touch_is_not_year_end_and_threshold_is_inclusive():
    rows = [
        {"day": "2024-01-02", "before": 40000, "nav": 500000},
        {"day": "2024-12-31", "before": 500000, "nav": 39000},
    ]
    a = outcome(rows)
    assert a["first_hit"] == rows[0]["day"] and not a["reached"]
    b = outcome(rows[:1])
    assert b["reached"]
    stats = aggregate([{**a, "drawdown": -92.2}, {**b, "drawdown": 0}])
    assert stats["touched"] == 2 and stats["reached"] == 1 and stats["positive"] == 1
