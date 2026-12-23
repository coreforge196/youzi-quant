"""实验 48。以下均为边界测试构造的整分数列，不作为历史回放输入。"""
import json
from pathlib import Path
from statistics import median

import numpy as np
import pytest

from opening_support import FULL_YEARS, RULES, TICKS, OpeningTape, entry, failures, path, replay


@pytest.mark.parametrize("opening,support,ticks,expected,reason", [
    (499, False, 0, 499, "bought"),
    (499, True, 2, None, "lower"),
    (500, True, 0, 500, "bought"),
    (500, True, 2, 502, "bought"),
    (503, True, 1, 504, "bought"),
    (503, True, 2, None, "premium"),
    (505, False, 0, None, "restricted"),
    (450, True, 0, None, "restricted"),
])
def test_limit_and_opening(opening, support, ticks, expected, reason):
    bar = (opening / 100, 5.01, 5., True, False, 100.)
    adjusted, cause = entry(5., bar, support, ticks)
    assert cause == reason
    if expected is None:
        assert adjusted is None
    else:
        assert adjusted == (expected / 100, *bar[1:])


@pytest.mark.parametrize("bar", [
    None,
    (5., 5., 5., False, False, 1.),
    (5., 5., 5., True, True, 1.),
    (5., 5., 5., True, False, 0.),
    (5., 5., 5.01, True, False, 1.),
])
def test_restricted_quotes_stay_restricted(bar):
    assert entry(5., bar, True, 1) == (None, "restricted")


def test_cost_cannot_revive_out_of_band_or_exceed_band():
    assert entry(1., (.99, 1., 1., True, False, 1.), False, 1) == (None, "restricted")
    assert entry(10., (10., 10., 10., True, False, 1.), True, 1) == (None, "premium")


def example(openings: list[int], closes: list[int]) -> tuple[list[str], dict, dict]:
    days = [f"2025-01-{day:02}" for day in range(1, len(closes) + 1)]
    raw = dict(days=days, codes=["测试"], opening=np.array(openings)[:, None],
               close=np.array(closes)[:, None], prev=np.array([closes[0], *closes[:-1]])[:, None],
               amount=np.ones((len(days), 1)), status=np.ones((len(days), 1)))
    orders = {d: [dict(code=(d, "测试"), price=c / 100, day=d, risk=3)]
              for d, c in zip(days, closes, strict=True)}
    return days, raw, orders


def test_new_order_cannot_adjust_existing_exit_or_reuse_slot():
    days, raw, orders = example([500, 500, 475], [500, 480, 490])
    tape = OpeningTape(raw, True, 1)
    run = replay(orders, False, days, tape, 5, account=RULES)
    trade, = run["trades"]
    assert trade["signal"] == days[0] and trade["entry"] == days[1]
    assert trade["trigger"] == days[1] and trade["exit"] == days[2]
    assert trade["at_open"] and trade["reason"] == "止损"
    assert trade["profit"] == pytest.approx(trade["shares"] * (4.75 * .9987 - 5.01 * 1.0008))
    assert raw["opening"].ravel().tolist() == [500, 500, 475]
    result = path(days, orders, tape)
    assert result["blocked"] == result["bought"] == result["pending"] == 1
    assert result["lower"] == result["remaining"] == result["removed"] == 0


def test_skipping_low_open_changes_later_available_slot():
    days, raw, orders = example([500, 499, 500], [500, 500, 500])
    base = path(days, orders, OpeningTape(raw, False, 0))
    new = path(days, orders, OpeningTape(raw, True, 0))
    assert base["blocked"] == 1 and base["lower"] == 0
    assert new["blocked"] == 0 and new["lower"] == 1
    assert new["remaining"] == new["bought"] == 1
    assert new["win"] is None and new["closed"] == 0
    assert new["total"] < 0


def test_cutoffs_independent_of_return_improvement():
    base = dict(total=1., stress=-1., win=45., drawdown=-20.)
    main = dict(total=1., stress=0., win=45., drawdown=-20., closed=39, trimmed=0.)
    assert failures(base, main) == ["标准净收益", "压力净收益", "平仓数", "去三笔"]
    assert not failures(base, dict(main, total=5., stress=2., closed=40, trimmed=1.))


def test_saved_report_uses_only_complete_years_and_counts_each_signal_once():
    report = json.loads(Path(__file__).with_name("opening_48.json").read_text(encoding="utf-8"))
    assert report["end"] == "2026-12-17" and set(report["annual"]) == {*FULL_YEARS, "2026"}
    for key, result in report["median"].items():
        assert result == median(report["annual"][year][key]["total"] for year in FULL_YEARS)
    for window in [*report["annual"].values(), *report["segments"].values()]:
        assert len(window) == 2 * len(TICKS)
        for row in window.values():
            assert row["bought"] == row["closed"] + row["remaining"]
            assert row["signals"] == sum(row[field] for field in (
                "bought", "blocked", "restricted", "lower", "premium", "pending"
            ))
    for ticks in TICKS:
        base, key = f"base_{ticks}", f"support_{ticks}"
        for period, rows in report["segments"].items():
            assert failures(rows[base], rows[key]) == report["failed"][key][period]
        assert report["failed"][key]["median"] == (report["median"][key] < report["median"][base])
    assert report["passed"] == all(not any(v.values()) for v in report["failed"].values())
