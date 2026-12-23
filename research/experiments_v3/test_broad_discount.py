"""实验 49 的边界、逐日撮合、跨期判定与汇总一致性测试。"""
from dataclasses import replace
import json
from pathlib import Path

import numpy as np
import pytest

import broad_discount as study


def sample() -> tuple[list[str], dict, study.Tape]:
    """合成一个交易日历，价格以分为单位，仅用于撮合测试。"""
    days = [str(day) for day in np.busday_offset("2024-04-08", np.arange(10))]
    orders = {day: [dict(day=day, code="600001", price=5., risk=3)] for day in days[:2]}
    price = np.full((len(days), 1), 500)
    tape = study.Tape(dict(days=np.array(days), codes=np.array(["600001"]), close=price.copy(),
                           opening=price.copy(), prev=price.copy(), amount=np.full_like(price, 1000),
                           status=np.ones_like(price)))
    return days, orders, tape


def test_two_by_two_uses_same_frozen_orders_and_strict_signal_threshold():
    days, orders, _ = sample()
    groups = study.plans(orders, {days[0]: .7, days[1]: .701})
    assert groups["flow"] == groups["discount"] == orders
    assert groups["both"] == groups["broad"] == {days[1]: orders[days[1]]}
    assert study.RULES.limit == 101
    assert study.DISCOUNT == replace(study.RULES, limit=100)
    for invalid in (.5, 1.1, np.nan):
        with pytest.raises(ValueError, match="上涨占比"):
            study.plans(orders, {days[0]: invalid, days[1]: .71})
    with pytest.raises(ValueError, match="上涨占比"):
        study.plans(orders, {days[0]: .81})


@pytest.mark.parametrize("opening,status,prev,bought", [
    (500, 1, 500, 0), (499, 1, 500, 1), (450, 1, 500, 0),
    (499, 2, 500, 0), (499, 3, 500, 0), (499, 1, 501, 0),
])
def test_discount_limit_never_overrides_tradability(opening, status, prev, bought):
    days, orders, tape = sample()
    orders.pop(days[1])
    tape.raw["opening"][1] = opening
    tape.raw["status"][1] = status
    tape.raw["prev"][1] = prev
    row = study.account(days, orders, tape, study.DISCOUNT)
    assert row["bought"] == bought
    assert row["missed"] == 1 - bought
    if bought:
        assert row["total"] < 0
        assert row["stress"] < row["total"]
        assert row["removed"] == 0


def test_skipping_first_signal_releases_capital_and_replays_the_next():
    days, orders, tape = sample()
    tape.raw["opening"][2] = 490
    base = study.account(days, orders, tape, study.RULES)
    changed = study.account(days, orders, tape, study.DISCOUNT)
    assert base["blocked"] == changed["missed"] == 1
    assert base["missed"] == changed["blocked"] == 0
    assert changed["total"] > 0 > base["total"]
    assert changed["removed"] == 1 and changed["trimmed"] == 0
    run = study.replay(orders, False, days, tape, 5, account=study.DISCOUNT)
    trade, = run["trades"]
    assert trade["entry"] == days[2] and trade["shares"] == 7900
    trade["shares"] += 100
    with pytest.raises(ValueError, match="股数"):
        study.check_orders(days, orders, tape, study.DISCOUNT, False, run)


def test_removing_winner_replays_previously_blocked_buy():
    days, orders, tape = sample()
    tape.raw["opening"][1] = 490
    tape.raw["opening"][2] = 499
    row = study.account(days, orders, tape, study.DISCOUNT)
    assert row["removed"] == row["blocked"] == 1
    assert row["total"] > 0 > row["trimmed"]
    pending = study.account(days[:3], orders, tape, study.DISCOUNT)
    assert pending["remaining"] == 1 and pending["closed"] == 0 and pending["win"] is None
    assert study.account(days[:2], orders, tape, study.DISCOUNT)["pending"] == 1


def test_two_periods_and_complete_years_are_required():
    base = dict(total=20., stress=10., trimmed=-2., win=40., drawdown=-30., closed=41)
    better = dict(base, total=21., stress=11., trimmed=1., closed=40)
    group = {key: base if key == "flow" else better for key in study.GROUPS}
    segments = {"2017": group, "2024": dict(group, both=dict(better, total=20., trimmed=-1., closed=39))}
    annual = {year: group for year in study.FULL_YEARS}
    annual["2026"] = dict(group, both=dict(better, total=-100.))
    medians, failures = study.assessment(segments, annual)
    assert medians["both"]["total"] == 21.
    assert failures["both"] == {"2017": [], "2024": ["标准净收益", "去三笔", "平仓数"], "median": []}


def test_published_summary_counts_and_verdict_match():
    file = Path(__file__).with_name("discount_49.json")
    report = json.loads(file.read_bytes())
    assert report["revision"] == "discount-49" and report["primary"] == "both"
    assert list(report["annual"]) == [*study.FULL_YEARS, "2026"]
    for window, rows in report["segments"].items():
        assert set(rows) == set(study.GROUPS)
        for row in rows.values():
            assert row["signals"] == sum(row[k] for k in ("bought", "blocked", "missed", "pending"))
            assert row["bought"] == row["closed"] + row["remaining"]
            assert row["months"] == (84 if window == "2017" else 35)
            assert not {"code", "trades", "ledger"} & row.keys()
    medians, failed = study.assessment(report["segments"], report["annual"])
    assert report["median"] == medians and report["failed"] == failed
    assert report["qualified"] == (not any(failed["both"].values()))
