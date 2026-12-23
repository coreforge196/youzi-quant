"""首日复判、强制空仓和季度截断的合成边界测试与冻结汇总核验。"""

import json
from pathlib import Path

import numpy as np
import pytest

from strength_timing import coverage_end, empty_windows, exit_features, mature
from test_desk_replay import sample


def test_maturity_blocks_entire_day_and_boundary():
    times = np.array([1, 1, 2, 2, 3])
    exits = np.array([2, 5, 3, 4, 10])
    assert mature(times, exits, 5).tolist() == [2, 3]
    assert mature(times, exits, 6).tolist() == [0, 1, 2, 3]
    with pytest.raises(ValueError):
        mature(times, times, 6)


def test_exit_inputs_cannot_change_after_first_close():
    days, _, tape = sample()
    raw = tape.raw
    raw["high"] = raw["low"] = raw["close"].copy()
    context = np.ones((len(days), 5))
    scores = np.arange(4)
    before = exit_features(raw, 0, 0, context, scores)
    for key in ("opening", "close", "amount", "prev", "high", "low"):
        raw[key][2:] = 0
    context[2:] = np.nan
    assert exit_features(raw, 0, 0, context, scores) == before


def test_coverage_includes_delayed_exit_and_is_conservative_on_missing_quotes():
    days, _, tape = sample()
    assert coverage_end(tape, days, 1, "600001") == 9
    tape.raw["opening"][9] = 550
    tape.raw["close"][10] = 450
    assert coverage_end(tape, days, 1, "600001") == 11
    tape.raw["status"][9] = 0
    assert coverage_end(tape, days, 1, "600001") == 11


def test_calendar_excludes_unfinished_but_not_short_weeks():
    days = ["2026-11-27", "2026-11-30", "2026-12-01", "2026-12-11", "2026-12-17"]
    result = empty_windows(days, np.array([False, False, True, False, False]))
    assert result["week"] == {"count": 3, "forced_zero": 2, "first": [days[0], days[3]]}
    assert result["month"] == {"count": 1, "forced_zero": 1, "first": [days[0]]}


def test_published_folds_and_realized_cash_reconcile():
    report = json.loads(Path(__file__).with_name("strength_timing_66.json").read_bytes())
    for training in report["training"].values():
        assert len(training["folds"]) == 32
        assert sum(f["test"] for f in training["folds"]) == training["tested"]
        assert all(f["last"] < f["start"] for f in training["folds"])
    for window in report["windows"].values():
        for record in window.values():
            for breakdown in record["attribution"].values():
                assert sum(item["count"] for item in breakdown.values()) == record["summary"]["closed"]
                assert sum(item["net"] for item in breakdown.values()) == pytest.approx(
                    record["summary"]["realized"]
                )
    for bounds in report["constraints"].values():
        assert bounds["learned"]["week"]["forced_zero"] >= bounds["base"]["week"]["forced_zero"] > 0
    assert not any(report["passed"].values())
