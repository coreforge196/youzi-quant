"""启动筛选与退出时点的回归检查。"""
import numpy as np
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def study(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import entry_exit
    import exit_check
    return entry_exit, exit_check


def test_prelaunch_observations_are_point_in_time(study):
    entry, _ = study
    prices = np.array([500, 515, 500, 515] + [500] * 18).reshape(-1, 1)
    raw = dict(close=prices, prev=np.roll(prices, 1, axis=0), amount=np.full_like(prices, 100_000_000),
               status=np.ones_like(prices))
    x = np.zeros(len(entry.FEATURES))
    x[entry.FEATURES.index("breadth")] = 0.7
    x[entry.FEATURES.index("industry")] = np.nan
    observed = entry.evidence(raw, 20, 0, x)
    assert observed == dict(active=True, leader=False, broad=False, fast=False, calm=True)
    prices[21] = 550
    assert entry.evidence(raw, 20, 0, x) == observed
    raw["amount"][1] -= 1
    assert not entry.evidence(raw, 20, 0, x)["active"]
    raw["prev"][2] -= 1
    with pytest.raises(ValueError, match="不连续"):
        entry.evidence(raw, 20, 0, x)


def test_price_limit_and_signal_filter_use_separate_inputs(study):
    _, check = study
    original = {"01": [dict(day="01", code="600001", price=5)]}
    variants = check.alternatives(original, {"01": dict(calm=False, broad=True)})
    assert not variants["signal"][0] and not variants["both"][0]
    assert "01" in variants["gap"][0] and "risk" not in original["01"][0]
    bar = (5.05, 5.4, 5, True, False, 1e8)
    assert not variants["gap"][1].accepts(5, bar)
    assert variants["dynamic"][1].accepts(5, bar)


def test_pair_requires_two_mature_exits_and_preserves_missed_orders(study):
    _, check = study
    days = [f"{i:02}" for i in range(10)]
    orders = {"00": [dict(day="00", code="600001", price=5, risk=3)]}
    tape = {(d, "600001"): (5 if i == 1 else 5.3, 5.3, 5 if i == 1 else 5.3, True, False, 1e8)
            for i, d in enumerate(days[1:], 1)}
    assert not check.independent(days[:7], orders, tape)
    assert len(check.independent(days, orders, tape)) == 1
    tape["01", "600001"] = (5.5, 5.5, 5, True, False, 1e8)
    assert check.independent(days, orders, tape) == [["00", 0, 0]]


def test_dynamic_single_stock_stop_waits_for_sellable_open(study):
    _, check = study
    days = ["00", "01", "02", "03"]
    orders = {"00": [dict(day="00", code="600001", price=5, risk=3)]}
    tape = {
        ("01", "600001"): (5, 4.7, 5, True, False, 1e8),
        ("02", "600001"): (4.23, 4.23, 4.7, True, False, 1e8),
        ("03", "600001"): (4.25, 4.3, 4.23, True, False, 1e8),
    }
    row, records = check.paths(days, orders, tape, check.DYNAMIC, False)
    trade, = records[0]["trades"]
    assert trade["trigger"] == "01" and trade["exit"] == "03"
    assert trade["shares"] == 7700 and trade["at_open"]
    assert row["paths"][0] < 0 and row["paths"][1:] == [0.0] * 5


def test_omission_releases_cash_for_previous_unfilled_signal(study):
    _, check = study
    days = [f"2026-01-{i:02}" for i in range(1, 10)]
    orders = {day: [dict(day=day, code=code, price=5, risk=3)]
              for day, code in zip(days, ["600001", "600002"])}
    tape = {(day, code): (5, price, 5 if day == start else price, True, False, 1e8)
            for code, price, start in (("600001", 5.2, days[1]), ("600002", 4.9, days[2]))
            for day in days}
    run = check.replay(orders, False, days, tape, 5, account=check.FIXED)
    assert len(run["trades"]) == 1
    summary = check.omit_one(days, orders, tape, check.FIXED, run["trades"])
    assert summary["recent"] == summary["wins"] == 1
    assert summary["best"] == days[0]
    assert summary["outcomes"][days[0]] < 0
    assert len(orders) == 2


def test_acceleration_excludes_close_after_exit_and_uses_previous_close(study):
    _, check = study
    days = [str(i) for i in range(9)]
    raw = dict(days=days, codes=["600001"], close=np.full((9, 1), 500),
               prev=np.full((9, 1), 500), opening=np.full((9, 1), 500), status=np.ones((9, 1)))
    raw["close"][7:, 0] = [420, 440]
    raw["prev"][7:, 0] = [400, 420]
    trade = dict(signal="5", entry="6", exit="7", at_open=True, profit=10, code="600001")
    tape = check.Tape(raw)
    assert check.acceleration(tape, [trade])["first"] == [0, 0, 0]
    trade["at_open"] = False
    assert check.acceleration(tape, [trade]) == dict(first=[0, 1, 0], won=1, prior=0)
    raw["status"][7, 0] = 2
    assert check.acceleration(tape, [trade])["won"] == 0


def test_each_period_and_all_stress_paths_must_pass(study):
    _, check = study
    rows = [dict(start=year, key=key, stress=stress, closed=40, drawdown=-20, years={"2026": 1},
                 total=10 if key == "both" else 1, paths=[1.0] * 6)
            for year in ("2017", "2024") for key in ("fixed", "both") for stress in (False, True)]
    assert check.qualifies(rows)
    rows[3]["paths"][4] = -1
    assert not check.qualifies(rows)
