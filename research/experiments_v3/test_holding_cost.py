"""测试提前退出检查不使用未来信号、当日收盘价或事后收益。"""
import json
from pathlib import Path

import pytest

from anticipate import Tape
from holding_cost import diagnose, eligible, first_hits, inventory, released_cash


def bar(opening: float = 5., close: float = 5., trading: bool = True, risk: bool = False) -> tuple:
    """仅用于单元测试，昨收 5 元。"""
    return opening, close, 5., trading, risk, 1_000_000.


def test_no_sale_on_entry_or_suspension_and_floor_must_be_strict():
    assert released_cash(1, 1000., 100., bar()) is None
    assert released_cash(2, 1000., 100., bar(trading=False)) is None
    assert released_cash(2, 1000., 100., None) is None
    assert released_cash(2, 1000., 100., bar(4.5)) is None
    assert released_cash(2, 1000., 100., bar(4.75, risk=True)) is None
    assert released_cash(2, 1000., 100., bar(4.51)) == pytest.approx(100. + 900. * 4.51 / 5.)


def test_evening_mark_and_future_outcome_must_not_influence_opening_release():
    cash = []
    for closing, nav, result in [(4.7, 960., -50.), (5.3, 1040., 150.)]:
        ledger = [
            dict(day="A", before=1000., nav=980.),
            dict(day="B", before=980., nav=nav),
            dict(day="C", before=nav, nav=1000. + result),
        ]
        trade = dict(signal="原", code="旧", entry="A", exit="C", at_open=True, shares=100, profit=result)
        tape = {("A", "旧"): bar(), ("B", "旧"): bar(5.1, closing)}
        history = inventory(dict(trades=[trade], remaining=0, ledger=ledger), tape)
        assert set(history) == {"A", "B"}
        assert history["A"]["cash"] is None
        assert history["B"]["previous"] == "亏损"
        assert history["B"]["evening"] == ("盈利" if closing > 5 else "亏损")
        cash.append(history["B"]["cash"])
    assert cash[0] == cash[1] == pytest.approx(499.6 + (980. - 499.6) * 1.02)


def test_old_position_blocks_until_exit_even_if_next_open_sells_and_days_are_deduplicated():
    held = {
        day: dict(owner="原", code="旧", age=age, cash=900. if age > 1 else None,
                  previous="亏损" if age > 1 else "尚未买入", evening="盈利",
                  exit_next=day == "C", exit_open=True)
        for age, day in enumerate("ABC", 1)
    }
    picks = {day: [dict(code="新", price=5.)] for day in "ABCD"}
    tape = {(day, "新"): bar() for day in "BCD"}
    result = diagnose(held, 3, picks, set("ABCD"), dict(A="B", B="C", C="D"), tape)
    assert result["blocked_hits"] == 3 and result["exits_next_open"] == 1
    assert result["blocked_many"] == result["hit_owners"] == 1
    assert result["never_blocked_hit"] == result["repeated"] == 2
    assert result["timing"]["时序允许"] == 2 and result["possible_owners"] == 1
    assert result["timing"]["买入当天"] == 1
    assert result["possible_previous"]["亏损"] == 2


def test_new_order_requires_limit_budget_and_next_open_is_not_a_fallback():
    order = dict(price=5.)
    assert eligible(dict(age=2, cash=505.), order, bar()) == "资金不足"
    assert eligible(dict(age=2, cash=505. * 1.0008), order, bar()) == "时序允许"
    assert eligible(dict(age=2, cash=None), order, bar()) == "开盘不可卖"
    with pytest.raises(ValueError, match="无法按原价成交"):
        eligible(dict(age=2, cash=900.), order, bar(5.05))


def test_unsettled_runner_up_excludes_whole_day_and_last_day_never_borrows_next_period():
    events = [dict(day="A", status="已退出", exit="Z", ranks={"flow": 2})]
    tape = Tape(dict(days=["A", "B"], codes=[]))
    assert first_hits(["A", "B"], {"A": [], "B": []}, tape, events) == (set(), 0)


def test_three_original_accounts_reconcile_with_funnel_and_timing():
    folder = Path(__file__).parent
    report = json.loads((folder / "holding_56.json").read_text(encoding="utf-8"))
    original = json.loads((folder / "funnel_52.json").read_text(encoding="utf-8"))
    assert report["end"] == original["end"]
    assert set(report["segments"]) == {"2017", "2024", "2026"}
    for start, row in report["segments"].items():
        old = original["segments"][start]
        assert row["holdings"] == old["account"]["closed"]
        assert row["blocked_hits"] == old["rank_first"]["blocked_hits"]
        assert row["blocked_signals"] == old["account"]["blocked"]
        assert row["hit_owners"] + row["repeated"] == row["blocked_hits"]
        assert row["never_blocked_hit"] + row["blocked_once"] + row["blocked_many"] == row["holdings"]
        for key in ("ages", "timing", "previous", "evening"):
            assert sum(row[key].values()) == row["blocked_hits"]
        assert sum(row["possible_previous"].values()) == row["timing"]["时序允许"]
        assert row["possible_owners"] <= row["hit_owners"]
    assert report["majority_both"] == all(report["segments"][y]["majority"] for y in ("2017", "2024"))
