"""研究对照顺序、收盘时界及独立结算口径。"""
import pytest

from attention_study import choose, periods
from attention_news import outcome, summary


def test_rank_and_gate():
    rows = [
        dict(code="000001",amount=5,active=1,leader=False,market=.5),
        dict(code="000002",amount=4,active=2,leader=False,market=.5),
        dict(code="000003",amount=3,active=1,leader=True,market=.5),
    ]
    assert [r["code"] for r in choose(rows).values()] == ["000001","000002","000003"]
    for row in rows:
        row["market"] = .51
    assert choose(rows)["D"]["code"] == "000003"
    assert choose([]) == {}


def test_include_partial_period():
    ledger = [dict(day="2026-12-11",before=100,nav=140),
              dict(day="2026-12-14",before=140,nav=130)]
    weekly = periods(ledger, True)
    assert weekly["count"] == 2 and weekly["goal"] == 1
    assert periods(ledger, False)["goal"] == 1


def test_entry_and_pending():
    days = ["2026-12-17","2026-12-18","2026-12-21","2026-12-22","2026-12-23","2026-12-24","2026-12-25"]
    code = "000001"
    bars = {(d,code):(5,5,5,True,False,1e8) for d in days[1:]}
    def replay(window):
        return outcome(window,bars,days[0],code,5)
    assert replay(days[:1])["state"] == "待次日核验日线"
    assert replay(days[:2])["state"] == "持有中"
    assert replay(days)["net"] < 0
    bars[days[1],code] = (5.5,5.5,5,True,False,1e8)
    assert replay(days)["state"] == "未买入"
    del bars[days[1],code]
    assert replay(days)["state"] == "缺行情"
    assert replay(["2026-12-17","2027-01-04"])["state"] == "跨季跳过"


def test_paired_events_only():
    rows = [dict(changed=True,enough_history=True,baseline=dict(state="已结",net=-1),
                 news=dict(state="已结",net=1))]
    assert summary(rows)["mean_delta"] is None
    assert summary(rows*30)["mean_delta"] == pytest.approx(2)
    rows[0]["news"]["state"] = "持有中"
    assert summary(rows)["settled"] == 0
    assert summary([dict(changed=False,enough_history=True)])["settled"] == 0
