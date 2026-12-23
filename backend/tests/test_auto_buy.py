"""独立数据库验证模拟账户、正式信号边界和盘中对照。"""
import datetime as dt

from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.schemas.paper import AutoBuy, OpenAccount
from youzi_quant.screening import quotes
from youzi_quant.services.intraday import Intraday

DAY = "2026-12-16"
NEXT = "2026-12-17"
STAMP = DAY + " 18:30:00"
NOW = dt.datetime.fromisoformat(STAMP).replace(tzinfo=quotes.CN)
BATCH = "a" * 32
URL = "/api/v1/paper"
CODES = ["600001", "600002", "600003", "600004", "600005"]


def publish(market, day, openings):
    market.prepare([day])
    rows = [(day, code, "测试", "2010-01-01", opening, 11, 9, 10, 10, 1000, 10000, 1, 0)
            for code, opening in zip(CODES, openings, strict=True)]
    market.publish({"day": day, "ready": True}, rows, [])


def fixture(tmp_path):
    app = create_app(tmp_path)
    lab = app.state.lab
    publish(lab.paper.store.market, DAY, [10] * 5)
    lab.paper.create(OpenAccount(day=DAY, capital=40000), None)
    return lab, TestClient(app, headers={"X-Lab": "local"})


def signal(lab):
    picks = [dict(code=code, rank=rank, price=9 if rank == 1 else 10)
             for rank, code in enumerate(CODES, 1)]
    lab.repo.publish(BATCH, dict(date=DAY, picks=picks), STAMP)


def test_automatic_orders_are_unique_and_fill_only_next_open(tmp_path):
    lab, client = fixture(tmp_path)
    signal(lab)
    buyer = lab.auto_buyer
    buyer.sync(NOW)
    assert not lab.paper.read(1)["orders"]
    buyer.configure(1, AutoBuy(version=0, enabled=True), NOW)
    data = lab.paper.read(1)
    assert data["auto_buy"] and data["frozen"] == 300240
    conflict = client.put(URL+"/1/auto-intraday", json=dict(enabled=True, version=data["version"]))
    assert conflict.status_code == 409 and "收盘" in conflict.json()["detail"]
    assert [o["code"] for o in data["orders"]] == CODES[1:4]
    assert all(o["limit"] == 1000 and o["shares"] == 100 and o["source"] == "auto" for o in data["orders"])
    assert "不一致" in data["auto_message"]
    buyer.sync(NOW)
    assert lab.paper.read(1) == data
    lab.paper.cancel(1, data["version"], 3)
    buyer.sync(NOW)
    assert len(lab.paper.read(1)["orders"]) == 3
    publish(lab.paper.store.market, NEXT, [10, 9.9, 10.2, 10, 10])
    buyer.sync(NOW + dt.timedelta(hours=16))
    assert lab.paper.read(1)["day"] == DAY
    buyer.sync(NOW + dt.timedelta(days=1))
    fresh = client.get(URL + "/1").json()
    assert fresh["day"] == NEXT and fresh["frozen"] == 0
    assert [o["state"] for o in fresh["orders"]] == ["filled", "expired", "cancelled"]
    assert fresh["orders"][0]["price"] == 990
    assert fresh["orders"][1]["reason"] == "开盘价高于买入限价"
    assert len(fresh["holdings"]) == 1
    logs = client.get("/api/v1/jobs?kind=auto_buy&account=1").json()
    assert logs["total"] == 5
    assert logs["rows"][0]["origin"] == "linked" and logs["rows"][0]["finished"]
    assert "成交 1 笔，未成交 1 笔" in logs["rows"][0]["message"]
    assert logs["rows"][-1]["origin"] == "config"
    assert client.get("/api/v1/jobs?kind=auto_buy&account=2").json()["total"] == 0
    assert client.get("/api/v1/jobs?kind=auto_buy&account=0").status_code == 422


def test_no_backfill_and_no_future_signal(tmp_path):
    lab, client = fixture(tmp_path)
    signal(lab)
    buyer = lab.auto_buyer
    buyer.configure(1, AutoBuy(version=0, enabled=True), NOW - dt.timedelta(seconds=1))
    assert not lab.paper.read(1)["orders"]
    buyer.sync(NOW + dt.timedelta(hours=16))
    assert not lab.paper.read(1)["orders"]
    url = URL + "/1/auto-buy"
    assert client.put(url, json={"enabled": True, "version": 0}).status_code == 409
    assert client.put(url, json={"enabled": True, "version": 1, "code": "600001"}).status_code == 422
    version = lab.paper.read(1)["version"]
    stopped = client.put(url, json={"enabled": False, "version": version}).json()
    assert not stopped["auto_buy"]
    publish(lab.paper.store.market, NEXT, [10] * 5)
    assert client.put(url, json={"enabled": True, "version": stopped["version"]}).status_code == 409


def test_delete_isolated_and_never_reuses_version(tmp_path):
    lab, client = fixture(tmp_path)
    signal(lab)
    lab.auto_buyer.configure(1, AutoBuy(version=0, enabled=True), NOW)
    url = URL + "/1"
    assert TestClient(client.app).request("DELETE", url, json={"version": 1}).status_code == 422
    assert client.request("DELETE", url, json={"version": 0}).status_code == 409
    assert client.request("DELETE", url, json={"version": 1}).json() == {"deleted": True}
    assert client.get(url).status_code == 404 and not client.get(URL).json()["accounts"]
    assert not lab.paper.store.automated()
    assert client.post(URL, json={"day": DAY, "capital": 40000}).json()["id"] == 2
    assert client.request("DELETE", url, json={"version": 1}).status_code == 409
    assert client.get(URL + "/2").status_code == 200 and lab.repo.published(BATCH)


def test_live_quotes_exclude_stale_and_do_not_touch_signals(tmp_path, monkeypatch):
    lab, _ = fixture(tmp_path)
    signal(lab)
    before = lab.records()
    now = dt.datetime(2026, 12, 17, 10, 30, tzinfo=quotes.CN)
    def row(code, stamp="20261217102959", peak="10.30"):
        values = [""] * 35
        values[1:7] = ["测试", code, "10.00", "10.00", "10.00", "300"]
        values[30] = stamp
        values[33:35] = [peak, "9.9"]
        return values
    def snapshots(codes, timeout):
        return [row(CODES[0]), row(CODES[1]), row(CODES[2], peak="10.29"),
                row(CODES[3], "20261217102500"), row(CODES[4], "20261216103000")]
    monkeypatch.setattr(quotes, "quote_rows", snapshots)
    live = Intraday(lab)
    result = live.read(BATCH, now)
    assert result["state"] == "ready" and set(result["rows"]) == set(CODES[1:3])
    assert result["rows"][CODES[1]]["surged"] and not result["rows"][CODES[2]]["surged"]
    assert live.read(BATCH, NOW)["state"] == "closed"
    assert live.read(BATCH, now + dt.timedelta(days=1))["state"] == "gap"
    assert lab.records() == before and not lab.paper.read(1)["orders"]
