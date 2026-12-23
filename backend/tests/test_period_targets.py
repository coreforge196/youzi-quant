"""自然月与周月联合判定。只用测试账本，不改归档。"""
import pytest

from youzi_quant.services.pullback_model import attach_periods
from youzi_quant.services.weekly_performance import monthly_performance, period_goals, weekly_performance


def test_month_with_weekend_and_open_month():
    ledger = [
        {"day":"2025-01-31","before":40000,"nav":52000},
        {"day":"2025-02-28","before":52000,"nav":67599.99},
        {"day":"2025-03-31","before":67599.99,"nav":67599.99},
        {"day":"2025-04-01","before":67599.99,"nav":100000},
    ]
    monthly = monthly_performance(ledger)
    assert (monthly["hits"], monthly["count"], monthly["passed"]) == (1,3,False)
    assert monthly["pending"]["reached"] and monthly["pending"]["start"] == "2025-04-01"
    assert monthly["months"][1]["target"] == 67600
    assert monthly["months"][2]["total"] == 0
    assert monthly_performance([{"day":"2026-01-30","before":100,"nav":130}])["passed"]
    with pytest.raises(ValueError):
        monthly_performance(ledger[::2])


def test_dual_periods_no_annual_gate_or_missing_denominator():
    ledger = [{"day":"2025-01-31","before":40000,"nav":56000}]
    week = weekly_performance(ledger)
    month = monthly_performance(ledger)
    assert period_goals(week,month)["passed"]
    assert not period_goals(week,dict(month,count=0,hits=0))["passed"]
    assert not period_goals(dict(week,hits=0),month)["passed"]
    assert not period_goals(week,dict(month,hits=0))["passed"]


def test_archive_never_uses_legacy_annual_pass():
    row = {"opening":40000,"curve":[40000,52000],"annual":200,"weekly":{"hits":0,"count":1}}
    info = {"results":[{"reached":True}],"full":{"account":{"days":["2024-12-31","2025-01-31"],"results":[row]}}}
    attach_periods(info)
    assert "reached" not in info["results"][0]
    assert row["monthly"]["hits"] == 1 and row["monthly"]["count"] == 2
    assert not row["goals"]["passed"]
