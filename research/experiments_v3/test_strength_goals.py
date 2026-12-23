"""目标核验包含零收益、末周待定、跨年与恰好达标。"""
import numpy as np
import pytest

from strength_goals import joint_target, periods


def test_label_preserves_unresolved_and_unfilled():
    values = np.array([np.nan, 0., -2., 4.])
    np.testing.assert_equal(joint_target(values), [np.nan, 0., -5., 7.])
    np.testing.assert_equal(values, [np.nan, 0., -2., 4.])


def test_calendar_week_continues_over_year():
    days = ["2024-12-23", "2024-12-27", "2024-12-30", "2024-12-31",
            "2025-01-02", "2025-01-03", "2025-01-06"]
    values = [100, 100, 100, 120, 115, 120, 140, 220]
    rows = [dict(day=d, before=values[i], nav=values[i+1]) for i, d in enumerate(days)]
    result = periods(rows)
    assert result["annual"] is None and result["week_count"] == 2 and result["week_hits"] == 1
    assert len(result["weeks"]) == 3 and result["years"][0][-1] == 115
    assert result["full"] == 0
    rows[-1]["before"] = 100
    with pytest.raises(ValueError):
        periods(rows)


def test_daily_floor_uses_every_session():
    rows = [dict(day=f"2026-01-{5+i:02d}", before=100 * 2**i, nav=100 * 2**(i+1)) for i in range(5)]
    rows[-1]["nav"] = 1632
    result = periods(rows)
    assert result["full"] == result["daily2"] == 1 and result["daily5"] == 0
