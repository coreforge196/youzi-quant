"""个股与状态分组、样本断点、单仓混合退出时序检查。"""
import numpy as np
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def personal(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import personal_exit
    return personal_exit


def test_overlaps_wait_for_both_exits_and_unresolved_blocks(personal):
    times = np.array([0, 1, 2, 3, 4, 5, 6])
    stocks = np.array([0, 1, 0, 0, 0, 1, 1])
    last = np.array([3, 10, 4, 4, 6, 6, 9])
    mask = np.array([1, 1, 1, 0, 1, 1, 1], dtype=bool)
    np.testing.assert_equal(personal.independent(times, stocks, last, mask, 2), [0, 1, 4])


def test_own_history_excluded_from_peer_prior_and_sample_limits(personal):
    counts = np.zeros((8, 31), dtype=int)
    counts[3] = 4
    counts[3, 0] = 12
    total = counts.astype(float) * .10
    total[3, 0] = 12.
    choice = personal.choices(0, 3, counts, total)
    assert choice["prior"] == "状态" and choice["peers"] == 120
    assert choice["estimate"] == pytest.approx((12 + 20 * .10) / 32)
    assert choice["stock"] == choice["blend"] == 3 and choice["state"] == 5
    counts[3, 0] = 11
    choice = personal.choices(0, 3, counts, total)
    assert choice["stock"] == choice["blend"] == 5
    assert choice["estimate"] == pytest.approx(.1)
    assert personal.horizon(.2) == 5


def test_future_outcomes_do_not_change_current_quarter(personal):
    days = np.array([*(f"2016-12-{d:02}" for d in range(1, 30)), "2017-01-03", "2017-01-04"])
    raw = dict(days=days, codes=np.array(["600001"]))
    t = np.array([*range(0, 26, 2), 29])
    c = np.zeros_like(t)
    known = t + 2
    known[-2] = 29
    base = dict(known=known, growth=np.zeros(len(t)), stage=np.ones_like(t))
    fast = dict(base, growth=np.ones(len(t)))
    orders = {"flow": {"2017-01-03": [{"code": "600001"}]}}
    initial, stats = personal.learn(raw, t, c, c, base, fast, orders)
    assert initial["flow"]["2017-01-03"]["n"] == 12
    assert stats["folds"][0]["last"] < "2017-01-01"
    fast["growth"][-2:] = -90.
    revised, _ = personal.learn(raw, t, c, c, base, fast, orders)
    assert revised == initial


def test_same_stock_changes_bucket_without_future_prices(personal):
    raw = {k: np.full((24, 1), v) for k, v in
           dict(close=100, prev=100, status=1, high=101, low=99, amount=1e8).items()}
    raw["close"][21:23, 0] = [104, 108]
    raw["prev"][22, 0] = 104
    raw["high"][21:23, 0] = [104, 108]
    idx = np.array([20, 22]), np.array([0, 0])
    states = personal.states(raw, *idx)
    np.testing.assert_equal(states, [0, 3])
    raw["close"][23] = 75
    np.testing.assert_equal(personal.states(raw, *idx), states)


def test_mixed_horizons_release_later_opportunity_without_reusing_exit_day(personal):
    from personal_audit import reconcile
    days = [str(k) for k in range(12)]
    picks = {d: [dict(day=d, code="600001", price=5., risk=3)] for d in ("0", "3", "4")}
    holds = {"0": 3, "3": 5, "4": 5}
    tape = {(d, "600001"): (5., 5., 5., True, False, 1e8) for d in days}
    run, entries = personal.simulate(days, picks, tape, False, "base", horizons=holds)
    assert [entry["signal"] for entry in entries] == ["0", "4"]
    assert [t["exit"] for t in run["trades"]] == ["4", "10"]
    assert reconcile(days, picks, holds, tape, False, run) == 2
    with pytest.raises(ValueError, match="持有期"):
        personal.simulate(days, picks, tape, False, "base", horizons={"0": 3})
