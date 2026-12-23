"""合成首日价格只用于校验先观察、后下单的顺序。"""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from desk_replay import replay_desk
from strength_confirm import (
    Confirmed,
    plans_for,
    positive_close,
    signal_mask,
    weak_close,
)
from test_desk_replay import sample


@pytest.mark.parametrize(
    "opening,close,expected",
    [
        (500, 500, False),
        (500, 499, False),
        (500, 504, True),
        (500, 505, False),
        (99, 101, False),
    ],
)
def test_observation_must_finish_above_open_within_cap(opening, close, expected):
    assert positive_close(500, opening, close) == expected


def test_weak_close_cannot_sell_at_known_close():
    days, picks, tape = sample()
    tape.raw["close"][1] = 498
    tape.raw["opening"][2] = 490
    tape.raw["prev"][2] = 498
    assert not weak_close(tape, days[0], "600001", days[2])
    result = replay_desk(days, picks, tape, exit_signal=lambda *args: weak_close(tape, *args))
    (trade,) = result["trades"]
    assert trade["trigger"] == days[1] and trade["exit"] == days[2]
    assert trade["at_open"] and trade["profit"] < 0


def test_no_retroactive_entry_or_replacement():
    days, prior, tape = sample()
    tape.raw["days"] = np.array(days)
    tape.raw["codes"] = np.array(["600001"])
    tape.raw["close"][1] = tape.raw["prev"][2] = 504
    data = Confirmed(
        np.array([0]), np.array([1]), np.array([0]), np.ones((1, 53)), np.array([10]), np.array([1.0])
    )
    source = SimpleNamespace(tape=tape, matrix=np.ones((1, 34)), scores=np.ones((1, 4)))
    single, ranked = plans_for(source, data, np.array([0.5]), prior)
    for plan in (single, ranked):
        assert list(plan) == [days[1]] and plan[days[1]][0]["price"] == 5.04
        run = replay_desk(days, plan, tape)
        assert run["ledger"][1]["nav"] == 40000 and run["trades"][0]["entry"] == days[2]
        assert signal_mask(tape, plan, days)[:3].tolist() == [False, False, True]
    prior[days[0]][0]["code"] = "600002"
    single, ranked = plans_for(source, data, np.array([0.5]), prior)
    assert not single and ranked


def test_frozen_confirm_report():
    report = json.loads(Path(__file__).with_name("strength_confirm_69.json").read_bytes())
    training = report["training"]
    assert len(training["fields"]) == 53 and len(training["folds"]) == 32
    assert all(f["last"] < f["start"] for f in training["folds"])
    assert training["tested"] == sum(f["test"] for f in training["folds"])
    for key in report["passed"]:
        assert report["passed"][key] == all(not w[key]["failed"] for w in report["windows"].values())
