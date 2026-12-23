"""合成日线只验证时界与多目标判定，不能作为模型收益。"""

import math

from daily_strength_overnight import label, quarter
from daily_strength_rotation import compare
from daily_strength_study import failures
from test_desk_replay import sample


def test_overnight_fee_and_delayed_exit():
    days, _, tape = sample()
    quarters = list(map(quarter, days))
    assert label(tape, days, quarters, 0, "600001", 5.0) == (2, -1.0)
    tape.raw["opening"][2] = 450
    tape.raw["opening"][3] = 510
    assert label(tape, days, quarters, 0, "600001", 5.0) == (3, 1.0)
    tape.raw["status"][3:] = 2
    known, result = label(tape, days, quarters, 0, "600001", 5.0)
    assert known == len(days) and math.isnan(result)


def test_no_entry_or_quarter_boundary():
    days, _, tape = sample("2026-03-31")
    quarters = list(map(quarter, days))
    assert label(tape, days, quarters, 0, "600001", 5.0) == (1, 0.0)
    tape.raw["opening"][2] = 505
    assert label(tape, days, quarters, 1, "600001", 5.0) == (2, 0.0)


def test_joint_improvement_needs_all_metrics():
    base = {
        "flat": 90,
        "extra": 30,
        "summary": {"win": 52, "total": 25, "drawdown": -20, "stress": 2, "trimmed": 3},
    }
    row = dict(base, flat=60, summary=dict(base["summary"], win=54, total=26))
    assert failures(row, base) == []
    assert compare(row, base) == ["回撤未缩小"]
    row["summary"]["drawdown"] = -19
    assert compare(row, base) == []
    row["summary"]["win"] = 52
    assert compare(row, base) == ["胜率未提高"]
    assert "补充平仓不足30笔" in failures(dict(row, extra=29), base)
