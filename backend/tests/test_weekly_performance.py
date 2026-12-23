"""核对周目标、跨年复利与委托时点。仅使用隔离的计算夹具。"""
import pytest

from youzi_quant.services.short_portfolio import AccountRules, replay
from youzi_quant.services.weekly_performance import weekly_performance


def test_compound_short_week_and_partial_week():
    ledger = [
        dict(day="2024-12-30", before=40000, nav=42000),
        dict(day="2025-01-02", before=42000, nav=56000),
        dict(day="2025-01-06", before=56000, nav=78399.99),
        dict(day="2025-01-10", before=78399.99, nav=78399.99),
        dict(day="2025-01-13", before=78399.99, nav=120000),
    ]
    result = weekly_performance(ledger)
    assert result["count"] == 2 and result["hits"] == 1 and not result["passed"]
    first, second = result["weeks"]
    assert first["target"] == 56000 and first["reached"]
    assert second["target"] == 78400 and not second["reached"]
    assert result["pending"]["reached"] and result["pending"]["days"] == 1
    assert result["rolling_count"] == result["rolling_hits"] == 1
    assert weekly_performance(ledger[:1])["count"] == 0
    assert not weekly_performance(ledger[:1])["passed"]
    with pytest.raises(ValueError, match="不连续"):
        weekly_performance(ledger[::2])


def test_cash_week_and_friday_close():
    weeks = weekly_performance([dict(day="2026-12-11",before=40000,nav=40000)])
    assert weeks["count"] == 1 and weeks["pending"] is None and weeks["positive"] == 0
    assert weeks["best"]["total"] == 0 and weeks["rolling_best"] is None


def test_account_limit_early_exit_and_open_mark():
    dates = ["2026-12-10", "2026-12-11", "2026-12-14"]
    code = "600001"
    orders = {dates[0]:[dict(day=dates[0],code=code,price=5)]}
    tape = {(dates[1],code):(4.9,4.6,5,1,0,100), (dates[2],code):(4.5,4.8,4.6,1,0,100)}
    account = AccountRules()
    assert not account.accepts(5,(5,5,5)) and not account.accepts(5,(4.8,4.9,4.9))
    assert not AccountRules(limit=97).accepts(5,tape[dates[1],code])
    interim = replay(orders,False,dates[:2],tape,account=account)
    normal = replay(orders,False,dates,tape,account=account)
    early = replay(orders,False,dates,tape,account=AccountRules(early_exit=True))
    assert interim["remaining"] == 1 and interim["ledger"] == normal["ledger"][:2]
    assert interim["floating"] == pytest.approx(1200*(4.6*.9987-4.9*1.0008))
    assert normal["trades"][0]["held"] == 1 and not normal["trades"][0]["at_open"]
    assert early["trades"][0]["at_open"] and early["realized"] < normal["realized"]
    tape[dates[2],code] = (4.14,4.8,4.6,1,0,100)
    fallback = replay(orders,False,dates,tape,account=AccountRules(early_exit=True))
    assert fallback["realized"] == normal["realized"]
