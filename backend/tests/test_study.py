"""策略复盘离线验证，使用测试夹具，禁止真实账户或外部模型调用。"""
from copy import deepcopy
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from youzi_quant.main import create_app
from youzi_quant.schemas.settings import PricePlan
from youzi_quant.services import market_study, study_review, trials
from youzi_quant.services.paper import fee

DAY = "2026-12-17"
START = DAY+" 11:29:00"
PLAN = PricePlan(min_fen=100, max_fen=1500, capital=40000)


def observations():
    rows = {}
    for i in range(4):
        code = f"60000{i}"
        tick = dict(time="11:28:50", volume=100, price=10.2, previous=10, name="测试", change=2,
                    outside=False, open=10, peak=2)
        rows[code] = dict(code=code, current=tick, rating={"rank": 4-i}, state="active")
    return rows


def test_breadth_cutoff_and_shape():
    rows = observations()
    ticks = {code: row["current"] for code, row in rows.items()}
    prior = "2026-12-16"
    pools = {prior: {code: ["", "半导体", 1] for code in rows}, DAY: {"600001": ["", "航天", 1]}}
    source = dict(title="芯片", first_seen="2026-12-17T11:30:00+08:00", published="2026-12-17T11:20:00+08:00")
    market = market_study.breadth(pools, prior, ticks, rows, [source], START)
    assert market["covered"] == 4 and market["sectors"][0]["strong"]
    assert all(not t["leading"] for t in market["topics"])
    later = market_study.breadth(pools, prior, ticks, rows, [source], DAY+" 11:30:01")
    assert [t["name"] for t in later["topics"] if t["leading"]] == ["芯片"]
    days = [f"2026-12-{d:02d}" for d in range(7, 18)]
    history = {day: [1000, 1000, 10000, 0, 100 if i<5 else 80] for i, day in enumerate(days)}
    pack = dict(days=days, bars={code: deepcopy(history) for code in rows})
    pack["bars"]["600000"][days[-2]][4] = 81
    pack["bars"]["600001"][days[-2]][1] = 900
    pack["bars"]["600002"][DAY][0] = 9999
    ticks["600003"]["peak"] = 3
    shapes = market_study.setups(pack, prior, ticks)
    assert [(s["code"], s["state"]) for s in shapes] == [("600002", "突破观察"), ("600003", "已拉升")]


def test_simulation_cutoff_and_fees():
    rows = observations()
    trial = trials.begin(rows, [dict(code="600003", state="临近压力")], START, PLAN)
    assert [len(g["orders"]) for g in trial["groups"]] == [3, 1, 3]
    assert trial["groups"][0]["orders"][0]["code"] == "600003"
    assert trial["groups"][2]["orders"][0]["code"] == "600000"
    for row in rows.values():
        row["current"].update(time="12:15:00", volume=105)
    assert trials.advance(trial, DAY+" 12:16:00", rows) == trial
    for row in rows.values():
        row["current"].update(time="13:01:00")
    rows["600000"]["current"]["volume"] = 100
    rows["600001"]["state"] = "ended"
    rows["600002"]["current"]["price"] = 10.31
    new = trials.advance(trial, DAY+" 13:01:12", rows)
    assert trial["groups"][0]["orders"][0]["state"] == "待验证"
    group = new["groups"][0]
    assert group["cash"] == 4000000-102100-fee(102100, "buy")
    assert [o["state"] for o in group["orders"]] == ["持仓", "未成交", "未成交"]
    assert new["groups"][2]["orders"][0]["state"] == "待验证"
    later = trials.advance(new, DAY+" 13:10:00", rows)
    assert later["groups"][0]["cash"] == group["cash"]
    assert later["groups"][2]["orders"][0]["state"] == "未成交"
    with pytest.raises(ValueError):
        trials.advance(new, "2026-12-18 09:30:01", rows)
    poor = trials.begin(observations(), [], START, PLAN.model_copy(update={"capital": 500}))
    assert "不足" in trials.advance(poor, DAY+" 13:01:10", rows)["groups"][0]["orders"][0]["reason"]


def test_exit_delay_and_adjustment():
    rows = observations()
    trial = trials.begin(rows, [], START, PLAN)
    for row in rows.values():
        row["current"].update(time="11:29:30", volume=102)
    filled = trials.advance(trial, DAY+" 11:29:33", rows)
    dates = [DAY, "2026-12-18", "2026-12-21"]
    base = dict(volume=10000, trading=1, st=0, name="测试", adjusted=False, pc=1000, close=1000, opening=1000)
    bars = [base, dict(base, opening=900), dict(base, opening=1050)]
    store = SimpleNamespace(bar=lambda d, c: bars[dates.index(d)], following=lambda d: dict(zip(dates, dates[1:])).get(d))
    frozen = trials.report(filled, store, DAY+" 11:29:33", replay=True)
    assert frozen["groups"][0]["orders"][0]["state"] == "持仓"
    assert frozen["groups"][0]["orders"][0]["mark"] == 1020
    settled = trials.report(filled, store, dates[-1]+" 19:00:00")
    g = settled["groups"][0]
    order = g["orders"][0]
    assert order["delays"][0]["day"] == dates[1] and order["exit_day"] == dates[2]
    assert order["exit"] == 1049 and order["pnl"] == 2800-fee(102100,"buy")-fee(104900,"sell")
    assert g["cash"] == g["equity"] == 4000000+3*order["pnl"]
    stats = trials.performance([filled], store, dates[-1]+" 19:00:00")
    assert stats[0]["completed"] == 1 and stats[0]["win_rate"] == 100 and stats[0]["payoff"] is None
    assert stats[1]["empty"] == 1 and stats[1]["mean"] is None
    bars[1]["adjusted"] = True
    paused = trials.report(filled, store, dates[-1]+" 19:00:00")
    assert "待核实" in paused["groups"][0]["orders"][0]["reason"]
    assert "exit" not in filled["groups"][0]["orders"][0]


def test_api_and_ai_gate(tmp_path, monkeypatch):
    app = create_app(tmp_path)
    store = app.state.lab.discovery.store
    scope = app.state.lab.discovery.scope(PLAN)
    client = TestClient(app)
    assert client.get("/api/v1/study").json()["report"] is None
    summary = dict(day=DAY, prior="2026-12-16", observed=START, total=4, valid=4, rated=4)
    store.save(scope, summary, observations())
    summary["study"] = dict(market=dict(covered=0, sectors=[], topics=[]), shapes=[], trial=None, failures=[])
    store.save(scope, summary, observations())
    assert client.get("/api/v1/study?scan_id=1").json()["report"] is None
    report = client.get("/api/v1/study").json()["report"]
    path = f"/api/v1/study/{report['id']}/briefing"
    assert client.post(path).status_code == 422
    calls = []
    focus = [study_review.Focus(index=99, check="持续性"), study_review.Focus(index=0, check="事件核对")]

    class Model:
        def __init__(self, **kwargs):
            self.responses = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def parse(self, **kwargs):
            calls.append(kwargs["input"])
            return SimpleNamespace(status="completed", output_parsed=study_review.Review(focus=focus))

    monkeypatch.setattr(study_review, "OpenAI", Model)
    monkeypatch.setattr(study_review.briefing, "settings", lambda: ("test", "test", "high"))
    headers = {"X-Lab": "local"}
    assert client.post(path, headers=headers).status_code == 409
    focus.append(study_review.Focus(index=0, check="样本覆盖"))
    result = client.post(path, headers=headers).json()
    assert len(result["focus"]) == 1 and "600000" not in calls[0] and "capital" not in calls[0]
    assert client.post(path, headers=headers).json() == result and len(calls) == 2
    assert client.get("/api/v1/study").json()["report"]["brief"] == result
