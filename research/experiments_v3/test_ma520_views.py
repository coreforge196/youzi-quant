"""用合成日线验证同行时点、召集、复排和成交约束。"""

import numpy as np
import pytest
from ma520_lead_lag import blocked, classify
from ma520_views import factors, history, membership, peer_day
from ma520_views_study import leaders
from ma520_views_train import labels
from test_desk_replay import sample


def test_peer_removes_self_and_requires_five_valid_others():
    sector = np.array([1] * 6 + [0])
    valid = np.ones(7, dtype=bool)
    change = np.array([0.06] + [0.01] * 6)
    amount = np.array([20.0] + [2.0] * 6)
    delta, ratio = peer_day(sector, valid, change, amount)
    assert delta[0] == pytest.approx(0.05) and ratio[0] == 2.0
    assert np.isnan(delta[-1])
    valid[1] = False
    assert np.isnan(peer_day(sector, valid, change, amount)[0]).all()


def test_sector_is_never_backfilled_and_changed_snapshot_is_delayed():
    days = np.array(["2025-01-02", "2025-01-03", "2025-01-06"])
    raw = {k: np.ones((3, 6)) for k in ("status", "prev", "amount", "close")}
    raw["days"] = days
    _, diff, _ = history(raw, days[:2], np.array([[1] * 6, [1] * 5 + [2]]))
    assert np.isnan(diff[0]).all()
    assert np.isfinite(diff[1]).all()
    assert np.isnan(diff[2]).all()


def test_signal_bar_does_not_enter_preparation_flow_or_use_tomorrow():
    raw = {
        k: np.full((22, 1), 100.0)
        for k in ("close", "low", "high", "prev", "amount", "opening")
    }
    raw["high"] += 1
    raw["low"] -= 1
    ctx = np.tile([0.45, 0.55, 0.0], (22, 1))

    def calculate():
        return factors(
            raw, np.array([20]), np.array([0]), ctx, np.ones((22, 1)), np.ones((22, 1))
        )[0]

    a = calculate()
    raw["amount"][20:] = 10000.0
    raw["close"][21] = 125.0
    np.testing.assert_array_equal(a, calculate())
    raw["amount"][19] = 200.0
    assert calculate()[1] < a[1]
    ctx[:, 1] = 0.5
    assert np.isnan(calculate()[6])


def test_membership_deduplicates_with_stable_tie_breaks():
    codes = np.arange(12)
    amount = np.arange(12)
    block = np.zeros((12, 12))
    block[:, 3:6] = np.nan
    mask = membership(block, amount, codes)
    assert mask.sum(axis=0).tolist() == [10, 0, 10]
    assert np.flatnonzero(mask.any(axis=1)).tolist() == list(range(2, 12))


def test_tail_target_preserves_unknown_and_limits():
    net = np.array([np.nan, 8.0, -3.0, 7.999, -2.99, np.nan])
    growth = np.array([0.0, 7.0, -3.0, 6.0, -2.0, np.nan])
    np.testing.assert_equal(
        labels(growth, net)["tail"], [0.0, 1.0, -1.0, 0.0, 0.0, np.nan]
    )


def test_rank_within_source_and_switch_only_on_observed_state():
    scores = {
        "growth": np.array([3, 2, 1]),
        "plain": np.array([1, 2, 3]),
        "win": np.array([1, 3, 2]),
        "tail": np.array([3, 2, 1]),
    }
    flags = np.array([[1, 0, 0], [0, 0, 1], [0, 0, 1]], dtype=bool)
    args = (np.array(["a", "b", "c"]), np.ones(3), flags, scores)
    result = leaders(*args, False)
    assert "leader" not in result
    assert (
        result["blend"] == "b" and result["market"] == "a" and result["pressure"] == "a"
    )
    assert leaders(*args, True)["market"] == "b"


def test_lag_rechecks_eligibility_and_keeps_original_order():
    raw = {"amount": np.full((12, 3), 100.0), "close": np.full((12, 3), 500)}
    raw["amount"][7:10, 1] = 80.0
    ranked = {6: [2, 0, 1], 8: [2], 9: [2, 1]}
    assert classify(9, ranked, {0, 1}, raw) == {"fresh": 1, "lag": 0, "rest": 1}
    raw["close"][9, 1] = 511
    assert "rest" not in classify(9, ranked, {0, 1}, raw)


def test_open_limit_and_over_cap_are_separate():
    days, _, tape = sample()
    signals = {d: "600001" for d in days[:3]}
    tape.raw["opening"][1:4, 0] = [505, 550, 504]
    assert blocked(tape, days, signals) == {"gap": 1, "limit": 1}
