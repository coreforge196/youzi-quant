"""离线验证盘中发现，不触及真实账户和行情库。"""
import datetime as dt
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.services import discovery, minutes


def test_states_and_follow():
    tick = dict(time="10:00:00", price=10.1, open=10, peak=2, change=1)
    first = "2026-12-17 10:00:10"
    rows = discovery.update_observations({}, {"a": tick, "b": dict(tick, peak=3),
                                            "c": dict(tick, outside=True)}, {"a"}, first)
    assert list(rows) == ["a"] and rows["a"]["tracked"]
    again = discovery.update_observations(rows, {"a": tick}, set(), first)
    assert again["a"]["follow"] is None
    missing = discovery.update_observations(again, {}, set(), first)
    assert missing["a"]["state"] == "missing"
    later = dict(tick, time="10:01:00", price=10, change=0)
    ended = discovery.update_observations(missing, {"a": later}, set(), "2026-12-17 10:01:05")
    assert ended["a"]["state"] == "ended"
    assert ended["a"]["follow"]["change"] == pytest.approx(100 * (10/10.1 - 1))
    again = discovery.update_observations(ended, {"a": dict(tick, time="10:03:00")}, set(),
                                         "2026-12-17 10:03:05")
    assert again["a"]["first"] == first and again["a"]["follow"] == ended["a"]["follow"]
    assert again["a"]["state"] == "active"


def test_minutes():
    days = [dict(date="202612"+d, prec="10", data=["0930 10 8", f"0931 10.1 {qty}", "0932 11 500"])
            for d, qty in [("15", 20), ("16", 30), ("17", 50), ("18", 600)]]
    result = minutes.compare(days, "2026-12-17", "0931", 10)
    assert minutes.series(["0930 10 8", "0932 10 10"], "0932")[-1]["volume"] is None
    assert result["ratio"] == 2 and result["count"] == 2
    assert result["points"][-1]["volume"] == 42
    assert minutes.compare(days[1:], "2026-12-17", "0931", 10)["ratio"] is None
    with pytest.raises(ValueError):
        minutes.series(["0930 10 8", "0931 10 7"], "0931")
    with pytest.raises(ValueError):
        minutes.compare(days, "2026-12-17", "0931", 11)


def test_scan_and_timer(tmp_path, monkeypatch):
    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 17, 10, 25, 5, tzinfo=tz)

    monkeypatch.setattr(discovery, "dt", SimpleNamespace(datetime=Clock, date=dt.date, time=dt.time))
    monkeypatch.setattr(discovery, "sleep", lambda _: None)
    prior, today = "2026-12-16", "2026-12-17"
    codes = ["600001", "600002", "600003"]
    days = [f"2026-12-{d:02d}" for d in (3, 4, 7, 8, 9, 10, 11, 14, 15, 16)]
    pack = {"days": days, "bars": {code: {d: [1000, 1000, 5000, 0, 100] for d in days} for code in codes}}
    monkeypatch.setattr(discovery, "historical_pool", lambda *_: (pack, [(c,) for c in codes], []))
    row = [""] * 35
    row[1:7] = ["测试", codes[0], "10.15", "10", "10.01", "500"]
    row[30] = "20261217102500"
    row[33:35] = ["10.22", "9.8"]
    other = row.copy()
    other[2] = codes[1]
    other[3] = other[33] = "15.01"
    monkeypatch.setattr(discovery.quotes, "quote_rows", lambda *a, **kw: [row, other, other])
    packet = {"data": {"sh000300": {"day": [[prior], [today]]},
                       "sh600001": {"qt": {"sh600001": row}, "data": [
                           dict(date="20261217", prec=10, data=["1024 10.15 500", "1025 10.1 550"])]}}}
    monkeypatch.setattr(discovery.quotes, "get", lambda _: packet)
    app = create_app(tmp_path)
    client = TestClient(app, headers={"X-Lab": "local"})
    lab = app.state.lab
    moment = Clock.now(discovery.quotes.CN)
    assert not lab.discovery.due(moment)
    path = "/api/v1/discovery"
    assert client.put(path+"/schedule", json={"enabled": True}).json()["enabled"]
    assert lab.discovery.due(moment)
    assert not lab.discovery.due(moment.replace(hour=12))
    assert not lab.discovery.due(moment.replace(day=19))
    with monkeypatch.context() as patch:
        patch.setattr(lab.discovery.store, "last_run", lambda: moment.strftime("%Y-%m-%d %H:%M:%S"))
        import datetime as time_module
        assert not lab.discovery.due(moment + time_module.timedelta(seconds=119))
        assert lab.discovery.due(moment + time_module.timedelta(seconds=120))
    lab.check_discovery(moment)
    data = client.get(path).json()
    assert data["days"] == [today]
    scan = data["scan"]
    assert (scan["total"], scan["valid"], scan["outside"], scan["missing"]) == (3, 1, 1, 1)
    assert not scan["tracked_available"] and scan["new"] == 1
    assert not lab.repo.records()
    assert "study" not in scan
    assert client.get("/api/v1/study").json()["report"]["trial"]["groups"][0]["orders"][0]["signal"] == 1015
    assert scan["rated"] == 1 and scan["rows"]["600001"]["rating"]["rank"] == 1
    assert scan["comparison"]["top"]["mean"] is None
    assert client.get(path+f"/{today}/600002/minutes").status_code == 404
    endpoint = path+f"/{today}/600001/minutes"
    evidence = client.get(endpoint).json()
    assert evidence["points"][-1]["time"] == "1024" and evidence["captured"]
    packet["data"]["sh600001"]["data"][0]["data"][0] = "1024 10.12 500"
    assert client.get(endpoint).json() == evidence
    assert client.post("/api/v1/jobs/discovery").is_success
    assert client.get(path).json()["scan"]["new"] == 0
    assert client.get(endpoint).json()["points"][0]["price"] == 10.12
    assert client.get(endpoint, params={"scan_id": scan["id"]}).json() == evidence
    stats = client.get("/api/v1/study/performance").json()
    assert stats[0]["days"] == 1 and stats[0]["win_rate"] is None
    replay = client.get(path, params={"day": today, "scan_id": scan["id"]}).json()
    assert replay["scan"] == scan and len(replay["rounds"]) == 2
    assert client.get(path+f"/{today}/600001/minutes?scan_id=999").status_code == 404
    assert len(client.get("/api/v1/jobs?kind=discovery").json()["rows"]) == 2
    packet["data"]["sh000300"]["day"].pop()
    with pytest.raises(ValueError):
        discovery.market_days(moment.date())
    restored = create_app(tmp_path).state.lab.discovery.read(today)
    assert restored["enabled"] and restored["scan"]["rows"] == scan["rows"]
