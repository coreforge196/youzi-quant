"""实验 53。合成边界与公开汇总一致性。"""
import json
from pathlib import Path

import numpy as np
import pytest

import execution_gap as study


def example() -> tuple:
    """合成一次 5 元平开买入和次日开盘卖出，附带可变的买入日最高价。"""
    raw = dict(days=["2026-03-31", "2026-04-01", "2026-04-02"], codes=["600001"])
    for k in ("opening", "high", "low", "close", "prev"):
        raw[k] = np.full((3, 1), 500)
    raw.update(amount=np.full((3, 1), 100000.), status=np.ones((3, 1)))
    signal, entry, exit_day = raw["days"]
    code = raw["codes"][0]
    order = dict(day=signal, code=code, price=5.)
    trade = dict(signal=signal, entry=entry, exit=exit_day, code=code, shares=7900,
                 at_open=True, trigger=entry, profit=-82.95)
    return trade, order, study.Tape(raw), 40000.


def test_high_does_not_change_trade_size_or_cost_and_quarter_is_detected():
    inputs = example()
    tape = inputs[2]
    tape.raw["high"][1] = 514
    low, gap, fee = study.tags(*inputs)
    tape.raw["high"][1] = 515
    high, gap2, fee2 = study.tags(*inputs)
    assert low["below3"] and high["high3"] and not high["opening3"]
    assert low["cross_quarter"] and (gap, fee) == (gap2, fee2)
    assert fee == pytest.approx(82.95)


def test_locked_limit_up_changes_the_sale_diagnosis():
    trade, order, tape, cash = example()
    for key in ("high", "low", "opening", "close"):
        tape.raw[key][2] = 550
    trade["profit"] = 7900 * (5.5 * .9987 - 5 * 1.0008)
    tags, _, _ = study.tags(trade, order, tape, cash)
    assert tags["open_cap"] and tags["locked_cap"] and not tags["close_cap"]
    tape.raw["low"][2] = 548
    assert not study.tags(trade, order, tape, cash)[0]["locked_cap"]


@pytest.mark.parametrize("field,value", [("shares", 7800), ("trigger", "2026-04-02"), ("profit", 0)])
def test_rejects_corrupted_history(field, value):
    inputs = example()
    inputs[0][field] = value
    with pytest.raises(ValueError):
        study.tags(*inputs)


def test_strict_cap_and_suspended_entries():
    for key, value in [("opening", 505), ("status", 2)]:
        inputs = example()
        inputs[2].raw["high"][1] = 505
        inputs[2].raw[key][1] = value
        with pytest.raises(ValueError, match="开盘成交"):
            study.tags(*inputs)


def test_public_summary_matches_original_without_individual_trades():
    path = Path(__file__).parent
    rows = json.loads((path / "execution_53.json").read_bytes())["segments"]
    prior = json.loads((path / "loss_46.json").read_bytes())["segments"]
    assert set(rows) == set(prior) == {"2017", "2024", "2026"}
    for key, row in rows.items():
        assert row["net"] == round(prior[key]["trades"]["net"], 2)
        assert row["count"] == prior[key]["trades"]["closed"]
        for group in row["groups"].values():
            assert set(group) == {"count", "net"}
        for a, b in [("high3", "below3"), ("exit_open", "exit_close")]:
            x, y = row["groups"][a], row["groups"][b]
            assert x["count"] + y["count"] == row["count"]
            assert x["net"] + y["net"] == pytest.approx(row["net"], abs=.011)
