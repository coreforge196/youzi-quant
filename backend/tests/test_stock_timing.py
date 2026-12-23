"""使用独立夹具验证个股规则、收盘时界和开盘限制。"""
import hashlib
import json
from datetime import date, timedelta

import pytest

from youzi_quant.schemas.settings import PricePlan
from youzi_quant.services import stock_timing
from youzi_quant.services.technicals import readings

PLAN = PricePlan(min_fen=100, max_fen=1500, capital=40000)


def bar(i, close=10., ref=10., opening=10., trading=1, risk=0):
    day = (date(2025, 1, 1) + timedelta(days=i)).isoformat()
    return (day, close, ref, trading, risk, 100, "样本", None, max(close, opening), min(close, opening), opening)


def signal():
    return [bar(i) for i in range(40)] + [bar(40, 10.2)]


def test_breakout_replay_only_after_close_and_no_limit_fill():
    rows = [bar(i) for i in range(40)]
    trigger = list(bar(40, 11.))
    trigger[5] = 150
    rows.append(tuple(trigger))
    assert not stock_timing.individual(rows, "600001", PLAN)["events"]
    observed = stock_timing.individual(rows, "600001", PLAN, breakout=True)
    assert observed["status"] == "突破确认，待次日开盘核验"
    assert [p["kind"] for p in observed["events"]] == ["signal"]
    blocked = stock_timing.individual(rows+[bar(41, 12.1, 11., 12.1)], "600001", PLAN, breakout=True)
    assert [p["kind"] for p in blocked["events"]] == ["signal", "gap"]
    rows.extend([bar(41, 12., 11., 10.9), bar(42, 11.5, 12., 12.)])
    holding = stock_timing.individual(rows, "600001", PLAN, breakout=True)
    assert holding["status"] == "观察退出"
    assert holding["events"][:-1] == observed["events"]
    rows.append(bar(43, 11.4, 11.5, 11.5))
    replay = stock_timing.individual(rows, "600001", PLAN, breakout=True)
    assert [p["kind"] for p in replay["events"]] == ["signal", "buy", "sell"]
    assert replay["events"][-1]["trigger"] == rows[-2][0]
    assert replay["events"][-1]["net"] > 0
    assert not any(p["proof"]["passed"] for p in replay["events"])


def test_independent_indicator_windows_and_rsi():
    flat = (10., 10., 10., 10.)
    assert readings([flat]*6) == {"length": 6}
    assert readings([flat]*7)["rsi6"] == 50
    assert readings([flat]*9)["k"] == 50
    assert "macd" not in readings([flat]*33)
    assert readings([flat]*34)["macd"] == 0
    assert readings([flat]*35)["macd_delta"] == 0
    assert readings([flat]*50 + [()] + [flat]*5) == {"length": 5}
    up = [(10+i, 10+i, 10+i, 9+i) for i in range(25)]
    assert readings(up)["rsi24"] == 100
    # 昨日价格和已平滑的涨额都缩小一半，实际回落一元。
    assert readings(up+[(16,16,16,17)])["rsi6"] == pytest.approx(100*2.5/3.5)


def test_entry_and_stop_are_known_before_execution():
    rows = signal()
    before = stock_timing.individual(rows, "600001", PLAN)
    assert before["model"] == "趋势回踩"
    assert [e["kind"] for e in before["events"]] == ["signal"]
    rows.append(bar(41, 9.8, 10.2, 10.2))
    holding = stock_timing.individual(rows, "600001", PLAN)
    assert holding["status"] == "观察退出"
    assert holding["proof"]["passed"] is False
    assert holding["events"][:-1] == before["events"]
    assert holding["events"][-1]["price"] == 10.2
    rows.extend([bar(42, 8.82, 9.8, 8.82), bar(43, 9., 8.82, 8.9)])
    after = stock_timing.individual(rows, "600001", PLAN)
    assert after["events"][:2] == holding["events"]
    sell = after["events"][2]
    assert sell["kind"] == "sell" and sell["reason"] == "止损"
    assert sell["net"] == pytest.approx(-12.928,abs=.02)
    assert sell["price"] == 8.9 and sell["trigger"] == rows[41][0]


@pytest.mark.parametrize("change", [
    {"opening":11.22}, {"opening":10.6}, {"risk":1}, {"trading":0}, {"ref":10.1}
])
def test_reject_blocked_or_changed_open(change):
    params = {"opening":10.2, "ref":10.2, **change}
    rows = signal()+[bar(41, **params), bar(42)]
    events = stock_timing.individual(rows, "600001", PLAN)["events"]
    assert not any(e["kind"] == "buy" for e in events)


def test_models_and_board_limits():
    assert not stock_timing.individual(signal(), "300001", PLAN)["events"]
    assert not stock_timing.individual(signal(), "688001", PLAN)["events"]
    narrow = PLAN.model_copy(update={"max_fen":1000})
    assert not stock_timing.individual(signal(), "600001", narrow)["events"]
    current = dict(macd_delta=.01, rsi6=40, k=31, d=30)
    prior = dict(rsi6=30, k=29, d=30)
    assert stock_timing.setup([10.]*23+[9.5,9.6], 1., current, prior)[:2] == ("超跌修复", True)
    prices = [10.]*20+[9.5,9.6,9.7,9.8,10.1]
    assert stock_timing.setup(prices, 1.3, current, prior)[:2] == ("平台突破", True)
    assert not stock_timing.setup(prices, 1., current, prior)[1]


def test_only_prior_samples_can_promote_and_ex_rights_are_not_losses():
    position = dict(entry_value=10, shares=1000, value=10)
    assert stock_timing.net_return(position, 5, 5) == pytest.approx(-.20983, abs=.0001)
    earlier = [bar(i) for i in range(40)]
    for cycle in range(9):
        i = len(earlier)
        earlier.extend([bar(i, 10.2), bar(i+1, 10.1, 10.2, 10), bar(i+2, 9.9, 10.1, 10.1),
                        bar(i+3, 10., 9.9, 10.1)])
        earlier.extend(bar(j) for j in range(i+4, i+44))
    events = stock_timing.individual(earlier, "600001", PLAN, research=True)["events"]
    sells = [e for e in events if e["kind"] == "sell" and e["model"] == "趋势回踩"]
    assert len(sells) == 9
    assert not sells[7]["proof"]["passed"]
    assert sells[8]["proof"]["passed"]
    assert sells[8]["proof"]["count"] == 8


def test_evidence_does_not_select_on_current_exit_or_future():
    past = [(d, 1.) for d in range(1, 9)]
    assert not stock_timing.evidence(past, 8)["passed"]
    assert stock_timing.evidence(past, 9)["passed"]
    assert not stock_timing.evidence(past, 752)["passed"]
    assert not stock_timing.evidence(past + [(9, -10.)], 10)["passed"]
    assert stock_timing.evidence(past+[(10, -50.)], 9) == stock_timing.evidence(past, 9)
    assert stock_timing.evidence([(i, 1) for i in range(50)], 50)["count"] == 20


def test_portfolio_cutoff_and_digest(tmp_path, monkeypatch):
    days = [bar(i)[0] for i in range(3)]
    events = [dict(code="600001", day=d, kind=k) for d,k in zip(days, ["signal","buy","sell"])]
    blob = json.dumps(dict(days=days, events=events)).encode()
    path = tmp_path / "smart-exit-trades-v1.json"
    path.write_bytes(blob)
    monkeypatch.setattr("youzi_quant.repositories.pattern_review.SMART_SHA", hashlib.sha256(blob).hexdigest())
    assert stock_timing.portfolio(tmp_path, "600001", days[1], [])["events"] == events[:2]
    assert not stock_timing.portfolio(tmp_path, "600002", days[2], [])["events"]
    path.write_bytes(blob+b" ")
    assert not stock_timing.portfolio(tmp_path, "600001", days[2], [])["events"]
