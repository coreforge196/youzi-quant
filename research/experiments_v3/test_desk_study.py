"""复判、同日比较及强股训练的可知时界、入围和对照回归。"""
import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from desk_study import event, failures
import hold_review
from leader_train import relative_targets
from peer_rank import comparisons
from strength_rank import FIELDS, STRONG_FIELDS, strong_inputs
from test_desk_replay import sample
from test_strength_gate import signal


def test_original_due_and_early_day_cannot_settle_on_decision_close():
    days, _, tape = sample()
    tape.raw["opening"][3] = 525
    known, growth, eligible, paired, gain = event(tape, days, 0, 0)
    assert (known, eligible, paired) == (6, True, 6)
    assert growth == pytest.approx(100 * math.log(39917.05 / 40000))
    assert gain > 4
    tape.raw["status"][6:9] = 2
    assert event(tape, days, 0, 0)[3] == 9


@pytest.mark.parametrize(("key", "index", "value"), [
    ("status", 2, 2), ("status", 2, 3), ("prev", 2, 501), ("close", 2, 475),
])
def test_no_review_for_halt_risk_discontinuity_or_prior_exit(key, index, value):
    days, _, tape = sample()
    tape.raw[key][index] = value
    _, _, eligible, known, gain = event(tape, days, 0, 0)
    assert not eligible and known == len(days) and math.isnan(gain)


def test_missing_after_review_never_removes_decision_but_prevents_training():
    days, _, tape = sample()
    tape.raw["status"][4] = 0
    for cal in (days[:3], days):
        known, growth, eligible, paired, gain = event(tape, cal, 0, 0)
        assert eligible and known == paired == len(cal)
        assert math.isnan(growth) and math.isnan(gain)


def test_unfilled_order_known_only_after_next_session():
    days, _, tape = sample("2026-03-31")
    assert event(tape, days, 0, 0)[:3] == (1, 0., False)
    assert math.isnan(event(tape, days[:1], 0, 0)[1])


def test_decision_features_ignore_future_and_one_price_day_is_neutral():
    _, _, tape = sample()
    raw = tape.raw
    raw.update(high=raw["close"].copy(), low=raw["close"].copy())
    args = (np.array([0]), np.array([0]), np.full((1, 4), .1))
    before = hold_review.features(raw, *args)
    for key in ("opening", "prev", "close", "high", "low", "status", "amount"):
        raw[key][3:] = 0
    np.testing.assert_array_equal(hold_review.features(raw, *args), before)
    assert before[0, hold_review.FIELDS.index("d2_location")] == .5
    raw["high"][2] = 499
    with pytest.raises(ValueError, match="最高价"):
        hold_review.features(raw, *args)


def test_training_delayed_original_exit_and_unresolved_test_row(monkeypatch):
    days = np.array(["2018-12-18", "2018-12-19", "2018-12-28", "2019-01-02", "2019-01-03"])
    decisions = np.array([0, 0, 1, 2, 3])
    known = np.array([1, 2, 2, 3, len(days)])
    gain = np.array([1., 2., -1., 9., np.nan])
    data = np.arange(5).reshape(5, 1)

    def fit(matrix, rows, target, weights, fields, test):
        np.testing.assert_array_equal(rows, [0, 1, 2])
        np.testing.assert_array_equal(target, [1., 2., -1.])
        np.testing.assert_allclose(weights, [.75, .75, 1.5])
        np.testing.assert_array_equal(matrix, data[:4])
        np.testing.assert_array_equal(test, data[4:])
        return np.array([-.1]), "训练回读测试"

    monkeypatch.setattr(hold_review, "fit_regression", fit)
    monkeypatch.setattr(hold_review, "TEST_QUARTERS", ("2019-01-01",))
    scores, meta = hold_review.train(days, decisions, data, known, gain)
    assert np.isnan(scores[:4]).all() and scores[-1] == -.1
    assert meta["folds"][0]["last"] == days[2]
    known[0] = 0
    with pytest.raises(ValueError, match="可知日"):
        hold_review.train(days, decisions, data, known, gain)


def test_peer_labels_ignore_size_of_outlier_exclude_unknown_group_and_tie():
    times = np.array([0, 0, 0, 0, 1, 1, 2])
    growth = np.array([0., 1., 10000., 1., 5., np.nan, -2.])
    scores = comparisons(times, growth)
    np.testing.assert_allclose(scores[:4], [-1., 0., 1., 0.])
    assert np.isnan(scores[4:]).all()
    growth[2] = 2.
    np.testing.assert_equal(scores, comparisons(times, growth))
    rows, target, _ = relative_targets(times, np.array([1, 2, 1, 2, 3, 6, 3]), scores, 5)
    np.testing.assert_array_equal(rows, [0, 1, 2, 3])
    np.testing.assert_array_equal(target, scores[:4])
    with pytest.raises(ValueError, match="对齐"):
        comparisons(times[::-1], growth)


def test_strong_features_share_point_in_time_universe_and_deduplicate_existing_columns():
    tape, pools, snaps, mapping = signal()
    day, = pools
    x = np.zeros((3, len(FIELDS)))
    x[1:, FIELDS.index("active_days")] = 2
    x[1:, FIELDS.index("r20")] = .062
    s = SimpleNamespace(tape=tape, times=np.array([19, 19, 19]), stocks=np.array([0, 2, 1]), matrix=x)
    indices, matrix = strong_inputs(s, snaps, mapping, {day: 2})
    assert matrix.shape == (2, len(set(STRONG_FIELDS))) == (2, 38)
    np.testing.assert_array_equal(indices, [1, 2])
    np.testing.assert_allclose(matrix[:, -4:], [[1., 1., 0., .1]] * 2)
    with pytest.raises(ValueError, match="未复现"):
        strong_inputs(s, snaps, mapping, {day: 3})
    x[1, FIELDS.index("r20")] = 0
    with pytest.raises(ValueError, match="未对齐"):
        strong_inputs(s, snaps, mapping, {day: 2})


@pytest.mark.parametrize("name", ["review_57", "peer_58", "strength_rank_60"])
def test_reports_reconcile_quarters_and_base_accounts(name):
    folder = Path(__file__).parent
    report = json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
    reference = json.loads((folder / "desk_55.json").read_text(encoding="utf-8"))
    models = report["training"]
    for model in ([models] if "folds" in models else models.values()):
        assert len(model["folds"]) == 32
        assert all(row["last"] < row["start"] for row in model["folds"])
        assert model["tested"] == sum(row["test"] for row in model["folds"])
    assert not report["passed"]
    for start in ("2024", "2026"):
        row = report["segments"][start]
        ref = reference["segments"][start]["desk"]
        assert all(row["base"][k] == v for k, v in ref["standard"].items())
        assert row["base"]["stress"] == ref["stress"]["total"]
        assert row["base"]["trimmed"] == ref["trimmed"]["total"]


def test_all_three_cost_scenarios_and_proportion_required():
    base = dict(total=8, stress=3, trimmed=2, win=59, closed=50, drawdown=-20, accelerated=5)
    trial = dict(base, total=10, stress=4, trimmed=3, win=60, closed=100, accelerated=10)
    assert failures(base, base, trial, review=False) == []
    assert failures(base, base, dict(trial, accelerated=9), review=False)
    assert failures(base, base, dict(trial, trimmed=2), review=False)
    assert failures(base, base, dict(trial, early=9, events={"mean": 1.}), review=True)
    assert failures(base, base, dict(trial, early=10, events={"mean": -.01}), review=True)
