"""验证再入场时序和机会差，不使用实际账户作为测试夹具。"""

import math

import numpy as np
import pytest
from reentry_audit import audit
from reentry_check import partition
from reentry_study import compare, run_path, screen
from reentry_train import targets
from start_exit_audit import entries
from strength_timing import mature
from test_start_exit import scenario


def signal(day: str, price: float = 5.0) -> list[dict]:
    return [{"day": day, "code": "600001", "price": price, "risk": 3}]


def test_fifth_future_signal_counts_but_sixth_does_not():
    days, _, tape = scenario(500, 500, 500, 500, 500, 500, 510)
    plan = {days[5]: signal(days[5]), days[6]: signal(days[6])}
    known, y = targets(tape, plan, np.array([0]), np.array([0]))
    assert known[0] == 11 and y[0, 0] < y[0, 1] < 0
    assert not mature(np.array([0]), known, 11).size
    assert mature(np.array([0]), known, 12).tolist() == [0]
    del plan[days[5]]
    known, y = targets(tape, plan, np.array([0]), np.array([0]))
    assert known[0] == 6 and y[0, 0] == y[0, 1]


def test_unfinished_waiting_path_disables_both_targets():
    days, _, tape = scenario(500)
    tape.raw["status"][11] = 2
    known, y = targets(
        tape, {days[5]: signal(days[5])}, np.array([0, 6]), np.array([0, 0])
    )
    assert known.tolist() == [12, 12] and np.isnan(y).all()


def test_unfilled_candidate_is_not_removed():
    days, _, tape = scenario(500)
    tape.raw["opening"][1] = 506
    known, y = targets(tape, {days[1]: signal(days[1])}, np.array([0]), np.array([0]))
    assert known[0] == 7 and y.tolist() == [[0.0, 0.0]]


def test_shadow_only_filters_occupied_dates():
    days, _, _ = scenario(500)
    a, b = days[:2]
    plan = {a: signal(a), b: signal(b)}
    scores = {a: {"edge": -1, "growth": 1}, b: {"edge": 1, "growth": 0}}
    shadow = {"ledger": [{"day": a, "holding": False}, {"day": b, "holding": True}]}
    assert screen(plan, shadow, "edge", scores) == plan
    assert set(screen(plan, shadow, "growth", scores)) == {a}
    assert set(screen(plan, shadow, "both", scores)) == {a}
    assert set(screen(plan, shadow, "all_edge", scores)) == {b}
    assert not screen(plan, shadow, "all_both", scores)
    with pytest.raises(KeyError):
        screen(plan, shadow, "edge", {})
    with pytest.raises(ValueError):
        screen(plan, shadow, "invalid", scores)


def test_removal_replays_both_paths_and_preserves_inputs():
    days, plan, tape = scenario(520, 508)
    plan[days[3]] = signal(days[3], 5.08)
    scores = {days[3]: {"edge": 1}}
    group = {}
    for method in ("edge", "wait"):
        run = run_path(tape, days, plan, method, scores, False)
        group[method] = {"nav": run["ledger"][-1]["nav"], "buys": entries(run, plan)}
    result = audit(tape, days, plan, scores, group)
    (case,) = result["cases"]
    assert case["signal"] == days[3] and case["entry"] == days[4] and len(plan) == 2
    assert result["base"]["gap"] < 0 and math.isclose(case["gap"], 0)


def test_partition_respects_cutoff_and_keeps_zero():
    groups = partition(
        np.array([0, 1, -1, 1]),
        np.array([0, -2, 3, 5]),
        np.array([4, 4, 5, 6]),
        6,
    )
    assert groups["rest"]["equal"] == 1 and groups["rest"]["mean"] == 1.5
    assert groups["positive"]["pending"] == 1 and groups["positive"]["mean"] == -2


def test_gate_requires_new_fills_not_approved_signals():
    control = {"summary": {"total": 10, "win": 50, "drawdown": -5}, "buys": {}}
    group = {name: control for name in ("official", "start_rank", "wait", "protect")}
    row = {
        "summary": {
            "total": 11,
            "win": 50,
            "drawdown": -5,
            "closed": 30,
            "stress": 2,
            "trimmed": 1,
        },
        "buys": {},
        "accepted": 100,
    }
    compare(row, group)
    assert row["failed"] == ["买入日变化不足10天"]
    row["buys"] = {str(i): "600001" for i in range(10)}
    compare(row, group)
    assert not row["failed"]
