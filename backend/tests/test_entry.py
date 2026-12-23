"""当日筛选只允许同一时段的有效、增量快照。"""
from datetime import datetime

from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.services.entry import before_breakout, read
from youzi_quant.services.events import CN


def test_no_chasing():
    tick = dict(price=10, previous=10, state="临近压力", peak=1)
    assert before_breakout(tick, [1000]*20)
    assert not before_breakout(tick, [1000]*19)
    assert not before_breakout(tick, [840]+[1000]*19)
    assert not before_breakout(tick, [1000]*15+[930]+[1000]*4)
    assert not before_breakout(tick | dict(state="突破观察"), [1000]*20)
    assert not before_breakout(tick | dict(peak=3), [1000]*20)


def record(discovery, day, clock, price=10.2, quantity=200, tracked=False, quote=None, legacy=False):
    tick = dict(name="测试", price=price, previous=10, time=quote or clock, peak=2.5, change=2,
                open=10.01, volume=quantity)
    shape = dict(tick, code="600001", pressure=10.15, support=9.99, ratio=.75,
                 state="突破观察" if price>10.15 else "临近压力")
    if legacy:
        for key in ("peak", "previous", "volume"):
            del shape[key]
    summary = dict(day=day, prior="2026-12-16", observed=day+" "+clock, valid=1, total=1,
                   tracked_available=True, study={"shapes": [shape]})
    discovery.store.save(discovery.scope(discovery.plan()), summary,
                         {"600001":dict(current=tick, tracked=tracked, state="active")})


def test_entry_timing_and_scopes(tmp_path):
    app = create_app(tmp_path)
    discovery = app.state.lab.discovery
    def result(strategy="momentum", clock="10:03:30"):
        return read(discovery, strategy, datetime.fromisoformat("2026-12-17 "+clock).replace(tzinfo=CN))
    day = "2026-12-17"
    record(discovery, "2026-12-16", "10:01:00")
    assert result()["observed"] is None
    record(discovery, day, "10:00:35", 10.14, 100)
    assert result()["rows"][0]["state"] == "待确认"
    record(discovery, day, "10:03:00", tracked=True)
    assert result()["rows"][0]["state"] == "模拟触发"
    assert result("breakout")["rows"][0]["floor"] == 10.16
    assert result("breakout")["rows"][0]["state"] == "模拟触发"
    assert result(clock="10:09:00")["rows"][0]["state"] == "需刷新"
    assert result(clock="12:10:00")["rows"][0]["state"] == "仅回看"
    assert "午间休市" in result(clock="11:31:00")["rows"][0]["reason"]
    assert result(clock="13:00:10")["rows"][0]["state"] == "需刷新"
    record(discovery, day, "10:03:15")
    assert result()["rows"][0]["state"] == "待确认"
    assert result("rebound")["rows"] == []
    record(discovery, day, "13:01:00", quantity=400)
    assert result(clock="13:01:30")["rows"][0]["state"] == "待确认"
    record(discovery, day, "13:02:00", price=10.18, quantity=410)
    assert result(clock="13:02:30")["rows"][0]["state"] == "待确认"
    record(discovery, day, "13:03:00", price=10.03, quantity=420)
    assert result(clock="13:03:30")["rows"][0]["state"] == "已失效"
    record(discovery, day, "13:04:00", legacy=True)
    assert result("breakout", "13:04:12")["rows"][0]["state"] == "缺数据"
    record(discovery, day, "13:05:00", quantity=440)
    assert result("breakout", "13:05:12")["rows"][0]["state"] == "待确认"
    assert TestClient(app).get("/api/v1/entry?strategy=bad").status_code == 422
