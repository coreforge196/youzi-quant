"""风险模型只用已经实现的完整同日组标签，过滤原委托不可改首名。"""

import json
from pathlib import Path

import numpy as np
import pytest

from holding_entry import filter_orders, outcome, relative
from test_desk_replay import sample


def test_outcome_only_matures_at_exit():
    days, _, tape = sample()
    tape.raw["close"][1] = 490
    tape.raw["prev"][2] = 490
    end, loss, net = outcome(tape, days, 0, 0)
    assert end == 6 and loss > 1.9 and net < 0
    assert np.isnan(outcome(tape, days[:4], 0, 0)[1])
    tape.raw["opening"][1] = 505
    assert outcome(tape, days, 0, 0) == (1, 0.0, 0.0)


def test_relative_unknown_day_never_leaks_into_ready_group():
    values = relative(np.array([1, 1, 2, 2, 3]), np.array([1.0, 3.0, np.nan, 4.0, 1.0]))
    np.testing.assert_equal(values, [-1.0, 1.0, np.nan, np.nan, 0.0])


def test_veto_does_not_promote_second_stock():
    plan = {"a": [{"code": "1"}], "b": [{"code": "1"}], "c": [{"code": "1"}]}
    scores = {"loss": [1.0, -1.0, 0.0, 2.0], "net": [0.0, 1.0, -1.0, 2.0]}
    plans = filter_orders(plan, np.array(["a", "a", "b", "c"]), np.array(["1", "2", "1", "1"]), scores)
    assert set(plans["veto"]) == {"b", "c"}
    assert set(plans["shallow"]) == {"b"} and set(plans["reward"]) == {"c"}
    scores["loss"][0] = np.nan
    with pytest.raises(ValueError):
        filter_orders(plan, np.array(["a", "a", "b", "c"]), np.array(["1", "2", "1", "1"]), scores)


def test_risk_summary_matches_frozen_account():
    report = json.loads(Path(__file__).with_name("holding_entry_97.json").read_bytes())
    control = json.loads(Path(__file__).with_name("holding_rotation_90.json").read_bytes())
    for key, window in report["windows"].items():
        assert window["fill"] == control["windows"][key]["fill"]
        for row in window.values():
            assert row["actions"]["swap"] == 0
            assert row["week"]["count"] == window["fill"]["week"]["count"]
    for model in report["training"].values():
        assert len(model["folds"]) == 32 and model["tested"] == 67289
        assert all(f["last"] < f["start"] for f in model["folds"])
