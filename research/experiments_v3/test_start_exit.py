"""合成行情仅验证卖点时序、配对口径和训练边界。"""

import math

import numpy as np
import pytest
from desk_replay import replay_desk
from start_exit_audit import audit, protected
from start_exit_study import failures, paired, reviewer
from start_exit_train import COLUMNS, adjust, decisions, save
from test_desk_replay import sample


def scenario(*closes: int):
    """从买入当日开始给定收盘分价，次日平开。"""
    days, picks, tape = sample()
    raw = tape.raw
    raw["amount"][:] = 100000000
    raw["close"][1 : 1 + len(closes), 0] = closes
    raw["close"][1 + len(closes) :] = closes[-1]
    raw["opening"][1:] = raw["prev"][1:] = raw["close"][:-1]
    raw["high"] = np.maximum(raw["opening"], raw["close"])
    raw["low"] = np.minimum(raw["opening"], raw["close"])
    return days, picks, tape


@pytest.mark.parametrize(
    "peak,close,expected",
    [
        (520, 510, "动态止盈"),
        (520, 511, "到期"),
        (540, 529, "动态止盈"),
        (540, 520, "跟踪止盈"),
        (500, 480, "止损"),
    ],
)
def test_priority_and_next_open(peak, close, expected):
    days, picks, tape = scenario(peak, close)
    records = []
    review = reviewer(tape, "rules", {}, records)
    run = replay_desk(days, picks, tape, on_close=review)
    (trade,) = run["trades"]
    assert trade["reason"] == expected
    assert bool(records) == (expected == "动态止盈")
    if expected != "到期":
        assert trade["trigger"] == days[2] and trade["exit"] == days[3]
        assert trade["at_open"]


def test_weak_exit_remains_locked_on_limit_and_halt():
    days, picks, tape = scenario(500, 490, 441, 441)
    tape.raw["opening"][3] = 441
    tape.raw["status"][4] = 2
    (trade,) = replay_desk(days, picks, tape, on_close=reviewer(tape, "weak", {}))[
        "trades"
    ]
    assert trade["reason"] == "弱势退出" and trade["deferred"]
    assert trade["trigger"] == days[2] and trade["exit"] == days[5]


@pytest.mark.parametrize("day4,held", [(515, 8), (525, 10)])
def test_strong_extension_at_most_once(day4, held):
    days, picks, tape = scenario(500, 500, 500, 500, day4, day4, day4, 545)
    records = []
    review = reviewer(tape, "extend", {}, records)
    (trade,) = replay_desk(days, picks, tape, on_close=review)["trades"]
    assert trade["held"] == held and trade["extended"]
    assert len(records) == 1 and not trade["at_open"]
    pos = records[0][2]
    adjust(pos, days[5], "extend")
    with pytest.raises(ValueError):
        adjust(pos, days[8], "weak")


def test_scores_are_specific_and_strictly_positive():
    days, picks, tape = scenario(520, 508, 520)
    key = (days[0], "600001", days[2], "protect")
    for scores, expected in [({}, 9), ({key: 0}, 9), ({key: 0.01}, 3)]:
        records = []
        review = reviewer(tape, "learned", scores, records)
        run = replay_desk(days, picks, tape, on_close=review)
        assert run["trades"][0]["exit"] == days[expected]
        stats = paired(tape, days, records, run["trades"])
        assert stats["changed"]["lost"] == int(expected == 3)


def test_two_paths_mature_and_features_ignore_future():
    def first(price, length):
        days, _, tape = scenario(520, 508, price)
        context = np.zeros((len(days), 5))
        return decisions(tape, days[:length], context, 0, 0, np.zeros(4))[0]

    a = first(520, 12)
    b = first(515, 12)
    pending = first(520, 5)
    assert a[:3] == b[:3] == pending[:3] and len(a[2]) == len(COLUMNS)
    # 浮盈达到 4% 后原版延至第 8 日，训练也必须等延长后的实际结算。
    assert a[0] == 2 and a[3] == 9 and b[3] == 6 and a[4] < b[4] < 0
    assert pending[3] == 5 and math.isnan(pending[4])


def test_shadow_blocks_freed_capital_only_until_original_sell():
    days, picks, tape = scenario(520, 508)
    for i in (3, 6):
        picks[days[i]] = [{"day": days[i], "code": "600001", "price": 5.08}]
    row = audit(tape, days, picks)["protect"]
    assert row["added"] == row["lost"] == 1 and row["buys"] == 2
    assert row["original"] == row["fixed"]
    for high in (True, False):
        run = protected(tape, days, picks, high)
        assert [r["day"] for r in run["ledger"] if r["bought"]] == [days[1], days[7]]


def test_gates_and_frozen_files(tmp_path):
    control = {"total": 11, "win": 50, "drawdown": -10}
    row = {
        "summary": dict(**control, stress=5, trimmed=0, closed=30),
        "paired": {"changed": {"count": 9}},
    }
    assert len(failures(row, [control])) == 3
    path = tmp_path / "frozen.json"
    save(path, b"1")
    save(path, b"1")
    with pytest.raises(ValueError):
        save(path, b"2")
    assert path.read_bytes() == b"1"
