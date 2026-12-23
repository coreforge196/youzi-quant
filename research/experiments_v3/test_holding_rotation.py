"""验证全仓的成交顺序、受限退出、收盘估值和时点边界。"""

import json
from pathlib import Path

import numpy as np
import pytest

from anticipate import Tape
from desk_replay import replay_desk
from holding_rotation import activity, confirmed
from holding_train import asymmetric, decisions
from test_desk_replay import sample


def two_stocks():
    """仅供测试，分开设置两种证券的开收盘价。"""
    days, plan, tape = sample()
    raw = {k: np.repeat(v, 2, axis=1) for k, v in tape.raw.items() if k not in ("codes", "days")}
    raw["low"] = raw["close"].copy()
    raw["high"] = raw["close"].copy()
    raw.update(days=days, codes=["600001", "600002"])
    plan[days[1]] = [{"day": days[1], "code": "600002", "price": 5.0}]
    raw["opening"][2, 1] = 490
    raw["low"][2, 1] = 490
    raw["close"][2, 1] = 502
    raw["high"][2, 1] = 502
    return days, plan, Tape(raw)


def rotate(days, plan, tape):
    return replay_desk(days, plan, tape, rotate_close=True, record_actions=True, exit_signal=lambda *_: True)


def test_sale_funds_only_replace_at_close_and_new_stock_not_reclassified():
    days, plan, tape = two_stocks()
    result = rotate(days, plan, tape)
    old, new = result["trades"]
    assert old["exit"] == new["entry"] == days[2]
    assert new["exit"] == days[7] and new["reason"] == "到期"
    assert new["shares"] == 7900 and new["profit"] < 0
    assert result["ledger"][2]["nav"] < result["ledger"][1]["nav"]
    assert activity(result) == {"flat": 5, "hold": 4, "buy": 1, "sell": 1, "swap": 1}
    assert result["skipped"] == result["occupied"] == 0
    assert replay_desk(days, plan, tape, exit_signal=lambda *_: True)["skipped"] == 1


@pytest.mark.parametrize("reason", ["同股", "停牌", "卖不出", "收盘超限", "风险警示", "收盘跌停", "到期收盘"])
def test_no_invalid_replacement(reason):
    days, plan, tape = two_stocks()
    if reason == "同股":
        plan[days[1]][0]["code"] = "600001"
    elif reason == "停牌":
        tape.raw["status"][2, 1] = 2
    elif reason == "卖不出":
        tape.raw["opening"][2, 0] = 450
    elif reason == "收盘超限":
        tape.raw["close"][2, 1] = 505
    elif reason == "风险警示":
        tape.raw["status"][2, 1] = 3
    elif reason == "收盘跌停":
        tape.raw["close"][2, 1] = 450
    if reason == "到期收盘":
        plan[days[5]] = plan.pop(days[1])
        plan[days[5]][0]["day"] = days[5]
        result = replay_desk(days, plan, tape, rotate_close=True, record_actions=True)
    else:
        result = rotate(days, plan, tape)
    assert len(result["trades"]) == result["skipped"] == 1
    assert activity(result)["swap"] == 0


def test_exit_target_ignores_future_inputs_and_waits_for_both_sides():
    days, _, tape = two_stocks()
    ctx = np.ones((len(days), 5))
    initial = decisions(tape, days, ctx, 0, 0)
    tape.raw["close"][6, 0] = 530
    later = decisions(tape, days, ctx, 0, 0)
    assert initial[0][:4] == later[0][:4] and later[0][3] == 6
    assert later[0][-1] < initial[0][-1] == 0
    assert np.isnan(decisions(tape, days[:4], ctx, 0, 0)[0][-1])
    tape.raw["opening"][2:8, 0] = 450
    tape.raw["low"][2:8, 0] = 450
    assert decisions(tape, days, ctx, 0, 0)[0][3] == 8
    np.testing.assert_equal(asymmetric(np.array([1.0, 0.0, -2.0, np.nan])), [1.0, 0.0, -4.0, np.nan])


def test_two_consecutive_trade_days_for_same_lot():
    days, _, _ = two_stocks()
    keys = {(days[0], "600001", days[i]) for i in (1, 2, 4)}
    keys.add((days[1], "600001", days[3]))
    assert confirmed(days, keys) == {(days[0], "600001", days[2])}


@pytest.mark.parametrize("file", ["holding_rotation_90.json", "holding_protection_94.json"])
def test_registered_results_and_no_lookahead(file):
    result = json.loads(Path(__file__).with_name(file).read_bytes())
    meta = result["training"]
    for m in [meta] if "folds" in meta else meta.values():
        assert len(m["folds"]) == 32 and all(f["last"] < f["start"] for f in m["folds"])
        assert sum(f["test"] for f in m["folds"]) == m["tested"]
    for window, group in result["windows"].items():
        for method, row in group.items():
            a = row["actions"]
            assert sum(a.values()) == {"full": 1931, "early": 1214, "recent": 717}[window]
            assert a["sell"] + a["swap"] == row["summary"]["closed"]
            assert a["buy"] - a["sell"] == row["summary"]["remaining"]
            assert row["goals"]["passed"] == all(
                row[k]["count"] == row[k]["hits"] > 0 for k in ("week", "month")
            )
            if "swap" not in method:
                assert a["swap"] == 0
