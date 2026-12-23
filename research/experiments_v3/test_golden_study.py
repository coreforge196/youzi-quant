"""用独立合成序列核对金叉研究的费用、时界和缺报处理。"""

import pytest
from golden_events import event
from golden_study import single
from test_desk_replay import sample


def test_same_fill_in_top_and_all_events():
    days, picks, tape = sample()
    outcome = event(tape, days, 0, "600001", 5.0)
    summary = single(tape, days, picks)
    assert outcome == pytest.approx(summary["mean"])
    assert -0.22 < outcome < -0.20
    assert summary["win"] == 0
    assert event(tape, days, len(days) - 1, "600001", 5.0) == "pending"


def test_no_fill_and_missing_after_entry_stay_separate():
    days, _, tape = sample()
    tape.raw["opening"][1] = 505
    assert event(tape, days, 0, "600001", 5.0) == "blocked"
    tape.raw["opening"][1] = 500
    tape.raw["status"][3] = 0
    assert event(tape, days, 0, "600001", 5.0) == "missing"
