"""攻守择强的时间边界、目标、独立配对及准入判定回归。"""
import numpy as np
import pytest

from balanced_rank import balanced_targets, compare_pairs, complete_windows, verdict


def test_targets_are_capped_day_centered_and_only_use_fully_settled_groups():
    times = np.array([1, 1, 1, 2, 2, 3, 3, 8, 8])
    known = np.array([2, 2, 2, 4, 5, 5, 8, 10, 10])
    growth = np.array([-15., 0., 30., 4., -2., 6., 1., 99., 1.])
    rows, score, weights = balanced_targets(times, known, growth, 8)
    np.testing.assert_array_equal(rows, [0, 1, 2, 3, 4])
    np.testing.assert_allclose(score, [-13., 0., 13., 6., -6.])
    assert weights[:3].sum() == pytest.approx(weights[3:].sum())
    growth[5:] = np.nan
    for a, b in zip((rows, score, weights), balanced_targets(times, known, growth, 8), strict=True):
        np.testing.assert_array_equal(a, b)


def test_pair_comparison_treats_no_fill_as_zero_and_never_uses_out_of_period_exit():
    plans = {"flow": {}, "balanced": {}}
    for d in ["d1", "d2", "d3"]:
        plans["flow"][d] = [{"code": "a"}]
        plans["balanced"][d] = [{"code": "b" if d != "d3" else "a"}]
    outcomes = {("d1", "a"): (2, 0.), ("d1", "b"): (4, -3.),
                ("d2", "a"): (4, 4.), ("d2", "b"): (5, 100.)}
    result = compare_pairs(outcomes, plans, ["d0", "d1", "d2", "d3"], 4)
    assert result == dict(changes=2, mature=1, missing=1, mean_delta=-3., better=0, worse=1, ties=0)
    assert compare_pairs(outcomes, plans, ["d2"], 4)["mean_delta"] is None


def test_twelve_month_windows_exclude_partial_month_and_detect_missing_month():
    months = [f"2025-{month:02}-12" for month in range(1, 13)]
    days = months + ["2026-01-04", "2026-02-04"]
    assert complete_windows(days, "2026-02-04") == [months, days[1:-1]]
    with pytest.raises(ValueError, match="缺失"):
        complete_windows(days[1:4] + days[5:], "2026-02-04")


def test_relative_improvement_never_bypasses_absolute_risk_and_win_requirements():
    base = dict(total=10., stress=5., drawdown=-40., win=45.)
    trial = dict(total=20., stress=9., drawdown=-32., win=54., closed=55, added_closed=23, trimmed=5.)
    assert verdict(base, trial, {"mean_delta": 0.}) == ["胜率未达60%", "回撤超过30%", "同日改选未改善"]
    assert verdict(base, dict(trial, drawdown=-30., win=60.), {"mean_delta": .1}) == []
