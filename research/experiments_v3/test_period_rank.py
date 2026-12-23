"""周末、月末的持仓估值不得使用下一期的收益。"""

import json
from pathlib import Path

import numpy as np
import pytest

from period_rank import event_labels
from period_stability import sensitivity, targets
from period_surge import rotate, tail_labels
from test_desk_replay import sample


def test_week_and_month_cutoff_and_actual_exit():
    days, _, tape = sample("2026-01-29")
    first = event_labels(tape, days, 0, 0)
    tape.raw["close"][6] = 530
    later = event_labels(tape, days, 0, 0)
    assert first[:3] == later[:3] and first[3] < later[3]
    assert later[1] < 0 and later[2] < 0
    assert event_labels(tape, days[:3], 0, 0)[0] == 3
    tape.raw["opening"][1] = 505
    assert event_labels(tape, days, 0, 0) == (1, 0.0, 0.0, 0.0)


def test_week_can_end_before_month():
    days, _, tape = sample("2026-03-05")
    tape.raw["close"][6] = 530
    end, w, m, net = event_labels(tape, days, 0, 0)
    assert end == 6 and w < 0 < m and m == pytest.approx(net)


def test_tail_targets_missing_and_no_fill():
    labels = tail_labels(np.array([6.0, 0.0, np.nan]), np.array([-4.0, 0.0, 9.0]))
    for values in labels.values():
        np.testing.assert_equal(values, [0.5, 0.0, np.nan])


def test_rotation_cannot_use_next_quarter():
    days = [str(d) for d in np.busday_offset("2025-01-02", np.arange(270))]
    reference = [{"day": d, "before": 100, "nav": 100} for d in days]
    changed = [row.copy() for row in reference]
    i = days.index("2026-01-01")
    changed[i - 1]["nav"] = 150
    books = {"switch": reference, "joint": changed}
    plans = {"switch": {}, "joint": {days[i]: ["观察"]}}
    picks, first = rotate(days, books, plans)
    assert first["2026Q1"]["source"] == "joint" and picks == plans["joint"]
    changed[i]["nav"] = 1
    assert rotate(days, books, plans)[1] == first


def test_limited_and_direction_targets():
    y = targets(np.array([30.0, -25.0, 0.0, np.nan]), np.array([1.0, 3.0, 0.0, -1.0]))
    np.testing.assert_allclose(y["capped"], [(100 * np.log1p(0.10) + 1) / 2, -11.0, 0.0, np.nan])
    np.testing.assert_equal(y["sign"], [1.0, 0.0, 0.0, np.nan])


def test_sensitivity_includes_open_position_but_skips_failed_orders():
    days, picks, tape = sample()
    for cal in (days, days[:2]):
        assert sensitivity(tape, cal, picks, {}, 0.0) == {"filled": 1, "min": 0.0, "max": 0.0, "no_gain": 1}
        assert sensitivity(tape, cal, picks, picks, 0.0)["filled"] == 0
    tape.raw["opening"][1] = 505
    assert sensitivity(tape, days, picks, {}, 0.0)["filled"] == 0
    with pytest.raises(ValueError):
        sensitivity(tape, days, {}, picks, 0.0)


def test_published_time_boundary_and_goals():
    for name, tested in (
        ("period_rank_75.json", 51520),
        ("period_surge_79.json", 51520),
        ("period_sector_82.json", 67289),
        ("period_stability_85.json", 67289),
    ):
        report = json.loads(Path(__file__).with_name(name).read_bytes())
        for model in report["training"].values():
            assert len(model["folds"]) == 32 and model["tested"] == tested
            assert all(item["last"] < item["start"] for item in model["folds"])
        for period in report["windows"].values():
            for row in period.values():
                assert row["goals"]["passed"] == all(
                    row[k]["hits"] == row[k]["count"] > 0 for k in ("week", "month")
                )
