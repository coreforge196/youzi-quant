"""仅向临时数据目录写入小型行情夹具，覆盖逐日交易、拒单、并发与持久化。"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.repositories.increment import Increment

DAYS = ["2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16"]
URL = "/api/v1/paper"
HEADERS = {"X-Lab": "local"}
OPEN = {"capital": 40_000, "day": DAYS[0]}
BUY = {"code": "600001", "side": "buy", "shares": 200, "limit": 1050, "version": 0}


def market(root: Path, opening: float = 10, st: int = 0, trading: int = 1,
           gap: bool = False, adjusted: bool = False) -> TestClient:
    inc = Increment(root / "ashare_pit.duckdb")
    inc.prepare(DAYS)
    for index, day in enumerate(DAYS):
        if gap and index == 1:
            continue
        row = (day, "600001", "测试", "2010-01-01", opening if index == 1 else 10, 11, 9, 10, 10,
               1000, 10000, trading if index == 1 else 1, st if index == 1 else 0)
        inc.publish({"day": day, "ready": True}, [row], [(day, "600001", 1.1)] if adjusted and index == 2 else [])
    client = TestClient(create_app(root), headers=HEADERS)
    assert client.post(URL, json=OPEN).status_code == 201
    return client


def test_intraday_ticket(tmp_path, monkeypatch):
    import datetime as dt
    from youzi_quant.services import paper_intraday as live
    client = market(tmp_path)
    url = URL + "/1"
    ticket = {k:v for k,v in BUY.items() if k != "side"}
    clock = dt.datetime(2026, 12, 14, 10, 0, tzinfo=live.quotes.CN)
    monkeypatch.setattr(live, "now", lambda: clock)
    monkeypatch.setattr(live, "market_days", lambda today: (DAYS[0], DAYS[1]))
    monkeypatch.setattr(client.app.state.lab.paper.store, "next_session", lambda day: None)
    def delay(seconds):
        nonlocal clock
        clock += dt.timedelta(seconds=seconds)
    monkeypatch.setattr(live, "sleep", delay)
    def rows(*args, **kwargs):
        row = [""] * 35
        row[1:7] = ["测试", "600001", "10.21", "10", "10.1", str(100+clock.second)]
        row[30] = clock.strftime("%Y%m%d%H%M%S")
        row[33:35] = ["10.30", "10"]
        return [row]
    monkeypatch.setattr(live.quotes, "quote_rows", rows)
    assert client.get(url+"/intraday/600001").json()["close"] == 1021
    for bad in (dict(limit=1010), dict(shares=4000), dict(shares=3000), dict(code="688001")):
        assert client.post(url+"/intraday", json=ticket | bad).status_code == 409
    assert client.post(url+"/intraday", json=BUY).status_code == 422
    result = client.post(url+"/intraday", json=ticket).json()
    assert result["holdings"][0]["available"] == 0 and result["intraday_day"] == DAYS[1]
    assert result["orders"][0]["price"] == 1021 and result["cash"] == 4000000-204200-163
    assert client.post(url+"/intraday", json=ticket).status_code == 409
    assert client.post(url+"/orders", json=BUY | dict(version=1)).status_code == 409
    clock = clock.replace(hour=12)
    assert client.post(url+"/intraday", json=ticket | dict(version=1)).status_code == 409
    reopened = TestClient(create_app(tmp_path), headers=HEADERS)
    assert reopened.get(url).json()["cash"] == result["cash"]
    settled = reopened.post(url+"/advance", json=dict(version=1)).json()
    assert settled["holdings"][0]["available"] == 200 and settled["holdings"][0]["held"] == 0
    assert settled["cash"] == result["cash"] and len(settled["orders"]) == 1
    assert reopened.post(url+"/orders", json=BUY | dict(version=2,side="sell")).status_code == 200


@pytest.mark.parametrize("trigger", ["prelaunch", "breakout", "momentum"])
def test_auto_intraday_is_separate_and_persisted(tmp_path, monkeypatch, trigger):
    import datetime as dt
    from youzi_quant.services import paper_intraday as live
    client = market(tmp_path)
    lab = client.app.state.lab
    clock = dt.datetime(2026,12,17,10,0,tzinfo=live.quotes.CN)
    monkeypatch.setattr(live, "now", lambda: clock)
    account = client.post(URL, json=OPEN | dict(day=DAYS[-1])).json()
    path = URL+"/2/auto-intraday"
    enable = dict(version=account["version"], enabled=True)
    if trigger != "prelaunch":
        enable["trigger"] = trigger
    assert client.put(path, json=enable | {"trigger":"bad"}).status_code == 422
    assert client.put(path,json=enable).status_code == 409
    lab.discovery.store.configure(True)
    assert client.put(URL+"/1/auto-intraday",json=enable).status_code == 409
    enabled = client.put(path,json=enable).json()
    assert enabled["auto_intraday"] and not enabled["auto_buy"]
    assert enabled["intraday_trigger"] == trigger
    assert client.get(URL).json()["accounts"][0]["intraday_trigger"] == trigger
    conflict = client.put(URL+"/2/auto-buy", json=dict(enabled=True, version=enabled["version"]))
    assert conflict.status_code == 409 and "盘中" in conflict.json()["detail"]
    assert client.put(path,json=enable).status_code == 409
    assert lab.paper.store.automated() == [2]
    assert not lab.paper.store.get(2)["orders"]
    monkeypatch.setattr(live, "market_days", lambda day: (DAYS[-1], "2026-12-17"))
    monkeypatch.setattr(lab.discovery.store, "price_windows", lambda prior: {"600001":[1000]*19+[1000]})
    def scan(report):
        price = 10 if clock.minute==1 and trigger=="prelaunch" else 10.01
        if trigger == "momentum":
            price = 10.12
        shape = dict(code="600001",name="测试",price=price,time=clock.strftime("%H:%M:%S"),previous=10,
                     change=0.1, peak=0.1, ratio=.7, pressure=10, support=9.8, volume=clock.minute*100,
                     state="临近压力" if price==10 else "突破观察")
        summary = dict(day="2026-12-17",prior=DAYS[-1],observed=clock.strftime("%Y-%m-%d %H:%M:%S"),
                       valid=1,total=1,study={"shapes":[shape]})
        rows = {}
        if trigger == "momentum":
            rows["600001"] = dict(current=dict(shape, open=10), state="active", initial=shape)
        lab.discovery.store.save(lab.discovery.scope(lab.discovery.plan()), summary, rows)
        return "已扫描"
    monkeypatch.setattr(lab.discovery, "scan", scan)
    def delay(seconds):
        nonlocal clock
        clock += dt.timedelta(seconds=seconds)
    monkeypatch.setattr(live, "sleep", delay)
    def ticks(*args,**kwargs):
        row = [""]*35
        row[1:7] = ["测试","600001","10.01","10","10",str(500+clock.second)]
        row[30] = clock.strftime("%Y%m%d%H%M%S")
        row[33:35] = ["10.01","10"]
        if trigger == "momentum":
            row[3] = row[33] = "10.12"
        return [row]
    monkeypatch.setattr(live.quotes,"quote_rows",ticks)
    delay(60)
    lab.check_discovery(clock)
    assert not lab.paper.store.get(2)["orders"]
    delay(120)
    monkeypatch.setattr(lab.discovery.store, "last_run", lambda: None)
    lab.check_discovery(clock)
    saved = lab.paper.store.get(2)
    assert len(saved["orders"]) == 1
    assert saved["orders"][0]["source"] == "auto_intraday"
    assert saved["positions"]["600001"]["locked_today"] == 100
    assert not lab.paper.store.get(1)["orders"]
    lab.intraday_buyer.run()
    assert len(lab.paper.store.get(2)["orders"]) == 1
    jobs = client.get("/api/v1/jobs?kind=auto_intraday&account=2").json()["rows"]
    assert all(j["account"]==2 and j["kind"]=="auto_intraday" for j in jobs)
    assert any("模拟买入 100 股" in j["message"] for j in jobs)
    assert client.put(path,json=dict(enabled=False,version=saved["version"])).status_code == 200
    assert not lab.paper.store.automated()


def test_full_shares_includes_fee():
    from youzi_quant.services.auto_intraday import full_shares
    from youzi_quant.services.paper import reserve
    for limit in [100, 542, 894, 1000]:
        shares = full_shares(4_000_000, limit)
        amount = reserve(dict(shares=shares, limit=limit))
        assert shares % 100 == 0 and amount <= 4_000_000
        assert reserve(dict(shares=shares+100, limit=limit)) > 4_000_000
        assert full_shares(amount-1, limit) == shares-100
    assert full_shares(10_000, 100) == 0


@pytest.mark.parametrize("full", [True, False])
def test_intraday_fallback_once_per_scan(tmp_path, monkeypatch, full):
    """仅每只一手模式可递补。全仓模式空仓只核验首选，不给手动买单绕过。"""
    import datetime as dt
    from youzi_quant.services import entry, paper_intraday as live
    client = market(tmp_path)
    lab = client.app.state.lab
    lab.discovery.store.configure(True)
    account = client.post(URL, json=OPEN | {"day": DAYS[-1]}).json()
    clock = dt.datetime(2026, 12, 17, 10, 0, tzinfo=live.quotes.CN)
    monkeypatch.setattr(live, "now", lambda: clock)
    path = URL+"/2/auto-intraday"
    assert client.put(path, json=dict(version=account["version"],enabled=True,trigger="breakout",single_full=full)).is_success
    clock += dt.timedelta(minutes=5)
    rows = [dict(code=c, state="模拟触发", price=10.01, time="10:04:59", pressure=10, ratio=.7,
                 floor=10.01, cap=10.29) for c in ["600000","600001","600002"]]
    report = dict(day="2026-12-17", prior=DAYS[-1], scan_id=2, previous_scan="2026-12-17 10:02:30", rows=rows)
    monkeypatch.setattr(entry, "read", lambda *args: report)
    rows[0]["strength"] = rows[1]["strength"] = dict(buy_days=2,active=4)
    original = live.buy
    called = []

    def buy(desk, account, order, *, signal):
        called.append(order.code)
        if order.code == "600000":
            raise ValueError("跌回压力")
        return original(desk, account, order, signal=signal)

    def wait(seconds):
        nonlocal clock
        clock += dt.timedelta(seconds=seconds)

    monkeypatch.setattr(live, "sleep", wait)
    monkeypatch.setattr(live, "market_days", lambda _: (DAYS[-1], "2026-12-17"))
    monkeypatch.setattr(live, "snapshot", lambda *args: dict(
        price=1001, stamp=clock, volume=500+clock.second*50, name="测试", peak=0.1))
    monkeypatch.setattr(live, "buy", buy)
    message = lab.intraday_buyer.attempt(2, clock)
    assert "600000 跌回压力" in message
    if full:
        assert called == ["600000"] and "不递补" in message
        waiting = lab.paper.store.get(2)
        assert not waiting["orders"] and not waiting["positions"]
        request = live.IntradayBuy(version=waiting["version"], code="600001", shares=100, limit=1001)
        with pytest.raises(ValueError,match="仅买盘中首选"):
            original(lab.paper,2,request)
        report["scan_id"] += 1
        report["rows"] = rows[1:]
        message = lab.intraday_buyer.attempt(2,clock)
    assert "600001 盘中模拟买入" in message
    saved = lab.paper.store.get(2)
    assert saved["single_full"] is full
    assert client.get(URL).json()["accounts"][0]["single_full"] is full
    if full:
        assert saved["positions"]["600001"]["shares"] == 3900
        assert 0 < saved["cash"] < 100100
        report["scan_id"] += 1
        assert "清仓后" in lab.intraday_buyer.attempt(2, clock)
    else:
        assert "本轮已模拟成交" in lab.intraday_buyer.attempt(2, clock)
    assert called == ["600000", "600001"]
    assert len(lab.paper.store.get(2)["orders"]) == 1


def test_intraday_trigger_explains_rejections():
    from youzi_quant.services.auto_intraday import eligible
    report = dict(rows=[dict(code="600001", state="模拟触发", price=8, from_prelaunch=False),
                        dict(code="600002", state="模拟触发", price=11, from_prelaunch=True)])
    data = dict(minimum=100, maximum=1000)
    picks, message = eligible(report, data, set())
    assert not picks and "两轮确认 2 只" in message and "上轮启动前观察 1 只" in message and "价格越界 1 只" in message
    data["intraday_trigger"] = "breakout"
    picks, message = eligible(report, data, {"600001"})
    assert not picks and "持仓或挂单排除 1 只" in message


def test_intraday_sell_and_sync(tmp_path, monkeypatch):
    """先建昨仓，再盘中加仓、卖昨仓、结算后清仓。"""
    import datetime as dt
    from youzi_quant.services import paper_intraday as live
    client = market(tmp_path)
    desk = client.app.state.lab.paper
    url = URL + "/1"
    assert client.post(url+"/orders", json=BUY).is_success
    assert client.post(url+"/sync", json={"version": 1}).status_code == 409
    assert client.post(url+"/advance", json={"version": 1}).is_success
    clock = dt.datetime(2026, 12, 15, 10, 0, tzinfo=live.quotes.CN)
    original = desk.store.next_session
    monkeypatch.setattr(live, "now", lambda: clock)
    monkeypatch.setattr(live, "market_days", lambda day: (DAYS[day.day-14], day.isoformat()))
    monkeypatch.setattr(desk.store, "next_session", lambda day: {"day": clock.date().isoformat(), "ready": False})

    def wait(seconds):
        nonlocal clock
        clock += dt.timedelta(seconds=seconds)

    def tick(code, previous, start):
        return dict(price=1020, stamp=clock, volume=clock.second+100, name="测试", peak=2)

    monkeypatch.setattr(live, "sleep", wait)
    monkeypatch.setattr(live, "snapshot", tick)
    payload = dict(version=2, code="600001", shares=100, limit=1020)
    added = client.post(url+"/intraday", json=payload).json()
    assert added["holdings"][0]["available"] == 200
    sell = url + "/intraday/sell"
    payload.update(version=3, shares=200)
    assert client.post(sell, json=payload | {"shares":300}).status_code == 409
    assert client.post(sell, json=payload | {"limit":1021}).status_code == 409
    assert client.post(sell, json=payload | {"price":1000}).status_code == 422
    assert client.get(url+"/intraday/600001?side=sell").json()["close"] == 1020
    result = client.post(sell, json=payload).json()
    assert result["holdings"][0]["available"] == 0 and result["holdings"][0]["shares"] == 100
    assert result["orders"][-1]["side"] == "sell" and result["orders"][-1]["fee"] == 265
    assert result["cash"] == 4000000-200160-102082+204000-265
    assert client.post(sell, json=payload | {"version":4, "shares":100}).status_code == 409
    assert client.get(url).json() == result
    monkeypatch.setattr(desk.store, "next_session", lambda day: original(day) if day < DAYS[2] else None)
    monkeypatch.setattr(desk.store, "days", lambda: DAYS[:3])
    synced = client.post(url+"/sync", json={"version":4}).json()
    assert synced["holdings"][0]["available"] == 100 and synced["day"] == DAYS[2]
    clock += dt.timedelta(days=1)
    data = desk.store.get(1)
    data["maximum"] = 999
    desk.store.save(data)
    assert client.get(url+"/intraday/600001").status_code == 409
    closed = client.post(sell, json=payload | {"version":6,"shares":100}).json()
    assert not closed["holdings"] and closed["realized"] == closed["cash"]-4000000
    assert TestClient(create_app(tmp_path)).get(url).json()["orders"] == closed["orders"]


def test_paper_cycle(tmp_path):
    client = market(tmp_path)
    url = URL + "/1"
    assert client.get(url + "/quote/600001").json()["close"] == 1000
    assert client.get(URL).json()["days"] == DAYS
    bars = client.get("/api/v1/archive/600001/" + DAYS[1]).json()
    assert [b[0] for b in bars] == DAYS[:2]
    placed = client.post(url + "/orders", json=BUY).json()
    assert placed["following"] == DAYS[1]
    assert DAYS[1] in placed["orders"][0]["reason"]
    assert placed["frozen"] == 210168 and placed["available"] == 3789832
    assert not placed["holdings"] and placed["equity"] == 4000000
    assert client.post(url + "/orders", json=BUY).status_code == 409
    assert client.post(url + "/orders", json=BUY | dict(side="sell", version=1)).status_code == 409
    bought = client.post(url + "/advance", json={"version": 1}).json()
    assert bought["day"] == DAYS[1] and bought["holdings"][0]["shares"] == 200
    assert bought["fees"] == 160 and bought["equity"] == 3999840 and not bought["frozen"]
    assert client.post(url + "/advance", json={"version": 1}).status_code == 409
    sell = BUY | dict(side="sell", limit=990, shares=100, version=2)
    assert client.post(url + "/orders", json=sell).json()["holdings"][0]["available"] == 100
    assert client.post(url + "/orders", json=sell | dict(shares=200, version=3)).status_code == 409
    sold = client.post(url + "/advance", json={"version": 3}).json()
    assert sold["realized"] == -210 and sold["fees"] == 290
    assert sold["holdings"][0]["cost"] == 100080 and sold["equity"] == 3999710
    assert TestClient(create_app(tmp_path)).get(url).json() == sold
    assert client.post(URL, json=OPEN).json()["id"] == 2
    assert client.get(URL + "/2").json()["orders"] == []


def test_cancel_validate_and_gap(tmp_path):
    client = market(tmp_path, gap=True)
    url = URL + "/1"
    assert TestClient(create_app(tmp_path)).post(URL, json=OPEN).status_code == 422
    assert client.post(URL, json=OPEN | dict(day=DAYS[1])).status_code == 409
    for change in (dict(shares=1), dict(limit=0), dict(side="other"), dict(price=2)):
        assert client.post(url + "/orders", json=BUY | change).status_code == 422
    for change in (dict(code="300001"), dict(code="688001"), dict(limit=1501), dict(shares=4000)):
        assert client.post(url + "/orders", json=BUY | change).status_code == 409
    assert client.post(url + "/orders", json=BUY).status_code == 200
    assert client.post(url + "/advance", json={"version": 1}).status_code == 409
    gap = client.get(url).json()
    assert gap["following"] is None and gap["unverified_day"] == DAYS[1]
    assert "尚未通过核验" in gap["orders"][0]["reason"]
    cancelled = client.post(url + "/orders/1/cancel", json={"version": 1}).json()
    assert cancelled["available"] == 4000000 and cancelled["orders"][0]["state"] == "cancelled"


@pytest.mark.parametrize("options", [{"opening": 11}, {"opening": 9}, {"opening": 10.51}, {"st": 1}, {"trading": 0}])
def test_expired(tmp_path, options):
    client = market(tmp_path, **options)
    client.post(URL + "/1/orders", json=BUY)
    result = client.post(URL + "/1/advance", json={"version": 1}).json()
    assert result["orders"][0]["state"] == "expired" and result["orders"][0]["reason"]
    assert result["available"] == 4000000 and not result["fees"]


def test_pending_order_tracks_delivery_without_mutating_legacy_record(tmp_path):
    from youzi_quant.repositories.paper import PaperStore
    from youzi_quant.screening import quotes

    client = market(tmp_path)
    status = client.get("/api/v1/status").json()
    assert status["market_cutoff_hour"] == quotes.CUTOFF
    assert status["market_cutoff"]
    client.post(URL, json=OPEN | {"day": DAYS[-1]})
    url = URL + "/2"
    client.post(url + "/orders", json=BUY)
    store = PaperStore(tmp_path)
    legacy = store.get(2)
    legacy["orders"][0]["reason"] = "等待下一交易日开盘"
    store.save(legacy)
    before = store.get(2)
    waiting = client.get(url).json()
    assert waiting["following"] is None and waiting["unverified_day"] is None
    assert "日线入库" in waiting["orders"][0]["reason"]
    day = "2026-12-17"
    store.market.prepare([day])
    assert client.get(url).json()["unverified_day"] == day
    row = (day, "600001", "测试", "2010-01-01", 10, 11, 9, 10, 10, 1000, 10000, 1, 0)
    store.market.publish({"day": day, "ready": True}, [row], [])
    ready = client.get(url).json()
    assert ready["following"] == day and day in ready["orders"][0]["reason"]
    assert store.get(2) == before
    assert ready["frozen"] == waiting["frozen"]
    result = client.post(url + "/advance", json={"version": ready["version"]}).json()
    assert result["orders"][0]["state"] == "filled" and result["day"] == day


def test_no_guessing_corporate_actions(tmp_path):
    client = market(tmp_path, adjusted=True)
    client.post(URL + "/1/orders", json=BUY)
    before = client.post(URL + "/1/advance", json={"version": 1}).json()
    assert client.post(URL + "/1/advance", json={"version": 2}).status_code == 409
    assert client.get(URL + "/1").json() == before
