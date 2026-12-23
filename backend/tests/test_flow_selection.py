"""本地量价计划。从临时行情、模型桩到盘中模拟委托，禁止读取真实账户。"""
import datetime as dt
import hashlib
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from youzi_quant.api import routes
from youzi_quant.main import create_app
from youzi_quant.repositories.increment import Increment
from youzi_quant.services import daily_strength, fill_strategy, flow_score, paper_intraday as live
from youzi_quant.services.flow_selection import last_weekday

DAY = "2026-12-18"
NEXT = "2026-12-21"
PLAN = "/api/v1/paper/1/auto-intraday"
CONFIG = dict(enabled=True, trigger="flow", version=0, single_full=True)


@pytest.fixture
def session(tmp_path, monkeypatch):
    market = Increment(tmp_path / "ashare_pit.duckdb")
    market.prepare([DAY])
    row = (DAY, "600001", "测试主板", "2010-01-01", 5., 5.2, 4.9, 5., 5., 10000, 50000, 1, 0)
    market.publish(dict(day=DAY, ready=True), [row], [])
    model = tmp_path / "flow-2026Q4.json"
    model.write_bytes(b"fixture")
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    monkeypatch.setattr(fill_strategy, "START", "2027-01-01")  # 冻结原版测试环境
    monkeypatch.setattr(flow_score, "DIGESTS", {"2026Q4": digest})
    response = dict(model="flow", quarter="2026Q4", day=DAY, trained_through="2026-09-30",
                    candidates=20, eligible=2, breadth=.6, reason="量价首名",
                    pick=dict(code="600001", price=5., score=-.12, growth=.1, reason="第一名"))
    clock = dt.datetime(2026, 12, 21, 9, 30, tzinfo=live.quotes.CN)
    state = SimpleNamespace(root=tmp_path, clock=clock, answer=response, model=model,
                            calls=0, opening=5., price=5., volume=200, quotes=[], enabled=True)

    def score(root, day):
        assert root == tmp_path and day == DAY
        state.calls += 1
        return dict(response)

    def rows(codes, **kwargs):
        state.quotes.append(codes)
        row = [""] * 35
        row[1:7] = ["测试主板", "600001", str(state.price), "5", str(state.opening), str(state.volume)]
        row[30] = state.clock.strftime("%Y%m%d%H%M%S")
        row[33:35] = [str(max(5., state.price, state.opening)), "4.9"]
        return [row]

    def delay(seconds):
        state.clock += dt.timedelta(seconds=seconds)
        if state.enabled:
            state.volume += 100

    monkeypatch.setattr(flow_score, "score", score)
    monkeypatch.setattr(live, "now", lambda: state.clock)
    monkeypatch.setattr(live, "market_days", lambda _: (DAY, NEXT))
    monkeypatch.setattr(live, "sleep", delay)
    monkeypatch.setattr(live.quotes, "quote_rows", rows)
    state.client = TestClient(create_app(tmp_path), headers={"X-Lab": "local"})
    state.lab = state.client.app.state.lab
    state.lab.flow.history.clock = lambda: state.clock
    state.lab.discovery.store.configure(True)
    assert state.client.post("/api/v1/paper", json=dict(day=DAY, capital=40000)).is_success
    return state


def scan(s, *, prior=DAY, wait=5):
    s.clock += dt.timedelta(seconds=wait)
    discovery = s.lab.discovery
    info = dict(day=NEXT, prior=prior, observed=s.clock.strftime("%Y-%m-%d %H:%M:%S"), valid=1)
    discovery.store.save(discovery.scope(discovery.plan()), info, {})


def test_fill_strategy_weak_market_persists_only_one_full_lot_order(session,monkeypatch):
    """本地测试报价下，确认切换策略不重写旧决策，自动买入采用新指纹。"""
    s=session
    old=s.lab.flow.latest(s.clock)
    monkeypatch.setattr(fill_strategy,"START",DAY)
    monkeypatch.setattr(fill_strategy,"load",lambda *_:{})
    signal=dict(s.answer,strategy="fill",branch="sector",breadth=.40,
                pick=dict(s.answer["pick"],score=.1,sector=.65))
    candidates = [
        dict(code=code, name="测试主板", price=5., change=0., sector=.65, trend=True, change5=.02,
             multiple=1., ma20=.01, peak=-.03, checks=None, growth=.1, score=.1, rank=i,
             state="eligible", reason="行业补位",
             patterns=dict(matched=[], width=.02, previous_min=.01, ranges=[], dry=1., ma10=5.,
                           prior_ma10=5., low=4.9, prior_close=5.),
             strength=dict(matched=False, active_days=0, burst_days=0, amount5=1., distance=.01,
                           return20=.03, industry_rank=None, industry_size=0, failed=[]))
        for i, code in enumerate(("600001","600002"),1)
    ]
    monkeypatch.setattr(fill_strategy,"evaluate",lambda *_:(signal,candidates))
    assert s.client.put(PLAN,json=CONFIG).is_success
    result=s.lab.flow.latest(s.clock)
    assert result["model_digest"]==fill_strategy.DIGESTS["2026Q4"]!=old["model_digest"]
    assert len(s.lab.flow.history.snapshots())==2 and len(s.lab.flow.records())==1
    assert [r["code"] for r in result["ranking"]] == ["600001", "600002"]
    assert s.lab.flow.records()[0].strategy == "逆势补位"
    scan(s)
    s.lab.intraday_buyer.run()
    s.lab.intraday_buyer.run()
    order,=s.lab.paper.read(1)["orders"]
    assert order["code"] == result["ranking"][0]["code"]
    assert order["model_digest"]==result["model_digest"] and order["shares"]==7900
    assert order["exit_policy"] == "official.shorten"
    assert s.lab.paper.read(1)["holdings"][0]["exit_plan"]["age"] == -1
    assert s.lab.flow.overview(s.clock)["exit_policy"] == order["exit_policy"]
    signal["pick"]["sector"]=.60
    with pytest.raises(ValueError,match="入围"):
        s.lab.flow._validate(DAY,signal)


def test_daily_observation_never_triggers_order(session, monkeypatch):
    """观察首名与零正式入选共存，不得污染原信号或模拟订单。"""
    s = session
    monkeypatch.setattr(fill_strategy, "START", DAY)
    monkeypatch.setattr(fill_strategy, "load", lambda *_: {})
    signal = dict(s.answer, strategy="fill", branch="sector", eligible=0, candidates=1,
                  breadth=.35, pick=None, reason="行业不足")
    row = dict(code="600001", name="测试主板", price=5., change=0., sector=.35,
               trend=True, change5=.02, multiple=1., ma20=.01, peak=-.03, checks=None,
               growth=None, score=None, rank=None, state="watch", reason="仅观察",
               patterns=dict(matched=[], width=.02, previous_min=.01, ranges=[], dry=1.,
                             ma10=5., prior_ma10=5., low=4.9, prior_close=5.),
               strength=dict(matched=False, active_days=0, burst_days=0, amount5=1., distance=.01,
                             return20=.03, industry_rank=None, industry_size=0, failed=[]))
    monkeypatch.setattr(fill_strategy, "evaluate", lambda *_: (signal, [row]))
    assert s.client.put(PLAN, json=CONFIG).is_success
    unavailable = s.lab.flow.overview(s.clock)
    assert unavailable["ready"] and "不可用" in unavailable["daily_reason"]
    monkeypatch.setattr(daily_strength, "preview", lambda *_: [dict(row, rank=1, score=.3)])
    board = s.lab.flow.overview(s.clock)
    assert board["daily"][0]["code"] == "600001"
    assert not board["pick"] and not board["ranking"]
    assert "daily" not in s.lab.flow.latest(s.clock)
    scan(s)
    s.lab.intraday_buyer.run()
    assert not s.lab.paper.read(1)["orders"]
    assert not s.quotes


def test_single_flow_order_persists_and_respects_intraday_lock(session, monkeypatch):
    s = session
    assert s.client.put(PLAN, json=dict(CONFIG, single_full=False)).status_code == 409
    assert s.client.put(PLAN, json=CONFIG).is_success
    with monkeypatch.context() as clock:
        clock.setattr(routes, "dt", SimpleNamespace(datetime=SimpleNamespace(now=lambda _: s.clock)))
        result = s.client.get("/api/v1/flow")
    assert result.headers["cache-control"] == "no-store"
    assert result.json()["accounts"] == [1] and result.json()["pick"]["name"] == "测试主板"
    assert s.calls == 1
    buyer = s.lab.intraday_buyer
    assert "等待" in buyer.attempt(1, s.clock)
    scan(s)
    buyer.run()
    buyer.run()
    data = s.lab.paper.read(1)
    order, = data["orders"]
    assert order["source"] == "auto_intraday" and order["model"] == "flow"
    assert order["model_day"] == DAY and order["model_digest"] == result.json()["model_digest"]
    assert order["shares"] == 7900 and order["limit"] == 504
    assert order["model_created"] == result.json()["created"] and not order["recorded_before_open"]
    assert "不计入前瞻" in order["reason"]
    with s.lab.repo.db() as db:
        message, = db.execute("SELECT message FROM jobs WHERE kind='auto_intraday' AND message LIKE '%盘中模拟买入%'").fetchone()
    assert "不计入前瞻" in message
    assert data["holdings"][0]["available"] == 0
    assert data["cash"] == 4000000 - 7900 * 500 - 3160
    assert s.quotes == [["600001"], ["600001"]]
    assert s.client.put(PLAN, json=CONFIG).status_code == 409
    assert s.client.put(PLAN, json={"enabled": False, "version": data["version"]}).is_success
    assert s.lab.flow.overview(s.clock)["accounts"] == []
    reopened = create_app(s.root).state.lab
    assert reopened.paper.read(1)["orders"] == [order]
    assert reopened.flow.latest(s.clock)["created"] == result.json()["created"]


@pytest.mark.parametrize("reason", ["开盘", "现价", "足量", "高点", "过时", "跨时段", "日期", "撤销", "指纹"])
def test_guard_denies_ineligible_entry_without_substitution(session, reason, monkeypatch):
    s = session
    assert s.client.put(PLAN, json=CONFIG).is_success
    scan(s, prior="2026-12-17" if reason == "日期" else DAY)
    expected = reason
    if reason == "开盘":
        s.opening = 5.05
    elif reason == "现价":
        s.price, expected = 5.05, "限价"
    elif reason == "足量":
        s.enabled = False
    elif reason == "高点":
        original = live.snapshot
        monkeypatch.setattr(live, "snapshot", lambda *args: dict(original(*args), peak=3.))
        expected = "拉升"
    elif reason == "过时":
        s.clock += dt.timedelta(seconds=180)
        expected = "新扫描"
    elif reason == "跨时段":
        s.clock = s.clock.replace(minute=39, second=59)
        scan(s, wait=0)
        expected = "时段"
    elif reason == "日期":
        expected = "同步"
    elif reason == "撤销":
        monkeypatch.setattr(live, "sleep", lambda _: s.lab.discovery.store.configure(False))
        expected = "计划"
    elif reason == "指纹":
        s.model.write_bytes(b"bad")
    if reason == "指纹":
        with pytest.raises(ValueError, match=expected):
            s.lab.intraday_buyer.attempt(1, s.clock)
    else:
        message = s.lab.intraday_buyer.attempt(1, s.clock)
        assert expected in message or (reason == "撤销" and "变化" in message)
    assert not s.lab.paper.read(1)["orders"]
    assert all(codes == ["600001"] for codes in s.quotes)


def test_signal_frozen_before_cutoff_keeps_real_record_time(session):
    s = session
    s.lab.flow.history.clock = lambda: s.clock.replace(hour=9, minute=14, second=59)
    assert s.client.put(PLAN, json=CONFIG).is_success
    scan(s)
    message = s.lab.intraday_buyer.attempt(1, s.clock)
    order, = create_app(s.root).state.lab.paper.read(1)["orders"]
    assert order["model_created"] == NEXT + "T09:14:59+08:00" and order["recorded_before_open"]
    assert "不计入前瞻" not in order["reason"] + message


def test_flow_two_quotes_persist_and_summary_uses_market_volume(session, monkeypatch):
    """首报略早于提交，首次更新量不足，最终按足量时的快照成交。"""
    s = session
    assert s.client.put(PLAN, json=CONFIG).is_success
    scan(s)
    s.price = 4.99
    original = live.snapshot

    def snapshot(*args):
        tick = original(*args)
        if len(s.quotes) == 1:
            return dict(tick, stamp=tick["stamp"] - dt.timedelta(seconds=2), peak=1.2)
        return dict(tick, peak=2.2)

    def advance(seconds):
        s.clock += dt.timedelta(seconds=seconds)
        s.price = 5.02
        s.volume += 40

    monkeypatch.setattr(live, "snapshot", snapshot)
    monkeypatch.setattr(live, "sleep", advance)
    s.lab.intraday_buyer.run()
    reopened = create_app(s.root).state.lab
    order, = reopened.paper.read(1)["orders"]
    assert order["initial_observed"] == NEXT + "T09:30:03+08:00"
    assert order["submitted"] == NEXT + "T09:30:05+08:00"
    assert order["observed"] == NEXT + "T09:30:11+08:00"
    assert (order["opening"], order["initial_price"], order["price"]) == (500, 499, 502)
    assert (order["initial_peak"], order["peak"]) == (1.2, 2.2)
    assert (order["initial_volume"], order["volume"], order["shares"]) == (200, 280, 7900)
    assert order["verification_seconds"] == 6
    with reopened.repo.db() as db:
        message, = db.execute("SELECT message FROM jobs WHERE kind='auto_intraday' ORDER BY id DESC LIMIT 1").fetchone()
    for text in (message, order["reason"]):
        assert "较开盘 +0.40%，核验 6 秒，新增 8,000 股" in text
        assert "不计入前瞻" in text and order["model_digest"] not in text

    # 旧订单仍可重读，缺失的凭证不推算、不补写。
    saved = reopened.paper.store.get(1)
    legacy, = saved["orders"]
    for key in ("initial_observed", "initial_price", "initial_peak", "peak", "verification_seconds"):
        del legacy[key]
    legacy["reason"] = "旧盘中成交"
    reopened.paper.store.save(saved)
    old, = create_app(s.root).state.lab.paper.read(1)["orders"]
    assert old == legacy and live.flow_fill_summary(old) == ""


@pytest.mark.parametrize(("volume", "fresh", "expected"), [
    (278, True, "新增 7,800 股，需 7,900 股"),
    (199, True, "累计成交量回退"),
    (300, False, "未取得提交后更新的报价"),
])
def test_flow_unverified_volume_logs_reason_without_order(session, monkeypatch, volume, fresh, expected):
    s = session
    assert s.client.put(PLAN, json=CONFIG).is_success
    scan(s)
    before = s.lab.paper.store.get(1)

    def delay(seconds):
        if fresh:
            s.clock += dt.timedelta(seconds=seconds)
        s.volume = volume

    monkeypatch.setattr(live, "sleep", delay)
    s.lab.intraday_buyer.run()
    with s.lab.repo.db() as db:
        message, = db.execute("SELECT message FROM jobs WHERE kind='auto_intraday' ORDER BY id DESC LIMIT 1").fetchone()
    assert expected in message and "不递补" in message
    assert len(s.quotes) == 9 and s.lab.paper.store.get(1) == before


def test_empty_model_never_buys_from_old_mode(session):
    s = session
    s.answer.update(pick=None, eligible=0, reason="上涨占比不足", breadth=.35)
    assert s.client.put(PLAN, json=CONFIG).is_success
    scan(s)
    s.lab.intraday_buyer.run()
    with s.lab.repo.db() as db:
        message, = db.execute("SELECT message FROM jobs WHERE kind='auto_intraday' ORDER BY id DESC LIMIT 1").fetchone()
    assert "上涨占比不足" in message and "空仓" in message
    assert not s.quotes and not s.lab.paper.read(1)["orders"]


def test_snapshot_conflict_missing_data_stale_and_wrong_quarter(session):
    s = session
    assert last_weekday(s.clock) == DAY
    cross_quarter = s.clock.replace(year=2027, month=1, day=4)
    assert "跨季" in s.lab.flow.latest(cross_quarter, prior=DAY)["reason"]
    assert s.lab.flow.latest(s.clock)["ready"]
    s.answer["reason"] = "不同结果"
    def refresh():
        return create_app(s.root).state.lab.flow.latest(s.clock)

    assert "首次记录" in refresh()["reason"]
    s.answer["trained_through"] = "2026-10-01"
    assert "时界" in refresh()["reason"]
    later = s.clock + dt.timedelta(days=1)
    stale = s.lab.flow.latest(later)
    assert not stale["ready"] and stale["pick"] is None
    s.model.unlink()
    assert s.client.put(PLAN, json=CONFIG).status_code == 409
    assert not s.lab.paper.read(1)["auto_intraday"]
    assert "缺少" in s.lab.flow.latest(s.clock)["reason"]
    with pytest.raises(ValueError, match="季度"):
        s.lab.flow._inputs("2027-01-04")
    s.lab.paper.store.market.prepare([NEXT])
    assert "核验" in s.lab.flow.latest(later)["reason"]
