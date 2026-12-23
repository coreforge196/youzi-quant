"""仅用隔离的日线夹具验证实验 50 的限价、标签时界和双对照门槛。"""
import numpy as np
import pytest

from discount_rank import DISCOUNT, RULES, assess, labels, replay_all


def sample(opening: int) -> dict:
    count = 14
    close = np.full((count, 1), 400)
    starts = close.copy()
    starts[6] = opening
    return dict(t=np.array([5, 13]), c=np.array([0, 0]), codes=np.array(["000001"]),
                days=np.array([f"2025-01-{day:02}" for day in range(2, count+2)]),
                prev=close, close=close, opening=starts,
                amount=np.full_like(close, 1_000_000), status=np.ones_like(close))


def test_lower_limit_relabels_flat_open_as_unfilled_but_last_day_stays_unknown():
    raw = sample(400)
    old = labels(raw, np.array([0, 1]), account=RULES)
    new = labels(raw, np.array([0, 1]), account=DISCOUNT)
    assert old["stage"][0] > 0 and old["growth"][0] < 0
    assert new["known"].tolist() == [6, 14]
    assert new["stage"].tolist() == [0, -1]
    assert new["growth"][0] == 0 and np.isnan(new["growth"][1])


def test_discount_recomputes_round_lots_and_keeps_actual_exit_date():
    raw = sample(399)
    old = labels(raw, np.array([0]), account=RULES)
    new = labels(raw, np.array([0]), account=DISCOUNT)
    assert old["known"][0] == new["known"][0] == 11
    assert new["growth"][0] > old["growth"][0] > 0


def test_requires_two_controls_and_positive_paired_result():
    base = dict(total=40., stress=28., win=58., drawdown=-16.)
    cheaper = dict(total=45., stress=30., win=61., drawdown=-15.)
    trial = dict(total=45., stress=29., win=60., drawdown=-16., closed=45, trimmed=12.)
    rows = dict(flow=base, discount=cheaper, trained=trial)
    assert assess(rows, {"mean_delta": 0}) == ["标准净收益", "高费净收益", "回撤", "胜率", "改选收益"]
    trial.update(total=46., stress=31., win=61., drawdown=-15.)
    assert assess(rows, {"mean_delta": .1}) == []


def test_reference_mismatch_aborts_replay(monkeypatch):
    monkeypatch.setattr("discount_rank.account", lambda *args: {"total": 2.})
    with pytest.raises(ValueError, match="实验 49"):
        replay_all([], None, {"flow": {}}, {"flow": {"total": 3.}})
