"""主板准入与按日增量的隔离回归，测试夹具只写入临时目录。"""
import datetime as dt
import json

from fastapi.testclient import TestClient
import pytest

from youzi_quant.main import create_app
from youzi_quant.repositories.increment import Increment
from youzi_quant.screening import quotes, screen
from youzi_quant.schemas.settings import Schedule
from youzi_quant.services import market_update

DAY = "2026-12-16"


@pytest.mark.parametrize("code,name,reason", [
    ("688001", "甲", "科创板"), ("689009", "乙", "科创板"),
    ("300001", "丙", "创业板"), ("301001", "丁", "创业板"),
    ("600123", "＊Ｓ Ｔ甲", "ST"), ("000123", "s*st乙", "ST"),
    ("000123", "丙退", "退市"), ("920000", "甲", "非沪深主板"),
])
def test_board_gate(code, name, reason, monkeypatch):
    """即便缓存夹带非主板、全角或含空格的 ST，也不能通过复算。"""
    rows = [{"c": code, "n": name, "p": 11000, "hybk": ""}]
    monkeypatch.setattr(quotes, "get", lambda url: {"rc": 0, "data": {"tc": 1, "pool": rows}})
    assert quotes.pool(DAY) == {}
    days = [f"2026-12-{n:02d}" for n in range(6, 17)]
    pools = {d: {} for d in days[-6:-1]}
    pools[days[-2]][code] = [name, "", 1100]
    result = screen.evaluate(dict(days=days, pools=pools, names={code: name}, bars={}))
    assert result["picks"] == []
    assert reason in result["excluded"][0][3]


def source(folder, rows):
    """构造三只股票在单一交易日的量价、状态和公司行为边界。"""
    folder.mkdir(parents=True, exist_ok=True)
    def write(kind, fields, data):
        payload = {"fields": fields.split(), "rows": data, "received": DAY}
        (folder / f"{kind}-{DAY}.json").write_text(json.dumps(payload), "utf8")
    write("bars", "date code open high low close preclose volume amount adjustflag tradestatus isST", rows)
    write("factors", "code dividOperateDate backAdjustFactor", [["sh.600000", DAY, "2"]])


def test_atomic_day_and_duplicates(tmp_path):
    store = Increment(tmp_path / "ashare_pit.duckdb")
    store.prepare(["2026-12-15", DAY])
    raw = store.folder / "raw"
    active = [DAY, "sh.600000", "10", "11", "9", "10", "10", "100", "1000", "3", "1", "1"]
    halted = [DAY, "sz.300001", "10", "10", "10", "10", "10", "", "", "3", "0", "0"]
    star = [DAY, "sh.688001", *active[2:-1], "0"]
    master = {c: ("测试", "2020-01-01", "") for c in [active[1], halted[1], star[1]]}
    master["sz.000001"] = ("已退市", "2021-06-01", DAY)
    master["sz.000002"] = ("未上市", "2026-12-17", "")
    source(raw, [active, [*active[:-1], "0"], halted])
    audit, bars, factors = market_update.validate(raw, DAY, master)
    assert not audit["ready"] and audit["conflicts"] == audit["missing"] == 1
    store.publish(audit, bars, factors)
    assert not store.chart("600000", DAY, DAY)
    source(raw, [active, halted, star, active])
    audit, bars, factors = market_update.validate(raw, DAY, master)
    assert audit["ready"] and audit["expected"] == audit["received"] == 3
    assert audit["duplicates"] == audit["suspended"] == 1
    assert audit["st"] == audit["growth"] == audit["star"] == 1
    store.publish(audit, bars, factors)
    with pytest.raises(ValueError):
        store.publish(audit, bars, factors)
    assert store.chart("600000", DAY, DAY)[0][-2:] == (1, 0.1)
    assert not store.chart("300001", DAY, DAY)
    assert store.window(dt.date.fromisoformat(DAY), 10) == ([DAY], False)
    members, historical = store.board(DAY, DAY)
    assert [item[0] for item in members] == ["600000"]
    assert historical[0][-1] == 1


def test_reject_calendar_gap(tmp_path):
    first = dt.date(2026, 12, 14)
    end = dt.date.fromisoformat(DAY)
    path = tmp_path / f"calendar-{first}-{end}.json"
    path.write_text(json.dumps({"fields": ["calendar_date", "is_trading_day"],
                                "rows": [[first.isoformat(), "1"], [DAY, "1"]]}))
    with pytest.raises(ValueError, match="日历不完整"):
        market_update.trading_days(tmp_path, first, end)


def test_increment_job_and_schedule(tmp_path, monkeypatch):
    """选股归档后按开关决定是否补采，当日完成后不再重复。"""
    from youzi_quant.services import lab as service
    app = create_app(tmp_path)
    client = TestClient(app)
    lab = app.state.lab
    moment = dt.datetime(2026, 12, 16, 19, 0, tzinfo=quotes.CN)
    monkeypatch.setattr(lab.repo, "latest", lambda: {"id": "测试", "day": DAY})
    monkeypatch.setattr(lab.repo, "published", lambda batch: True)
    called = []
    def run(market, report, end):
        called.append(end)
        return "测试通过"
    monkeypatch.setattr(service, "update_market", run)
    lab.check_daily(moment)
    assert not called
    lab.repo.save_schedule(Schedule(sync_market=True))
    lab.check_daily(moment)
    lab.check_daily(moment + dt.timedelta(hours=2))
    assert called == [moment.date()]
    assert lab.repo.last_update()["state"] == "success"
    assert client.get("/api/v1/jobs?kind=increment").json()["rows"][0]["origin"] == "scheduled"
    url = "/api/v1/jobs/increment"
    assert client.post(url).status_code == 422
    headers = {"X-Lab": "local"}
    with lab.lock:
        assert client.post(url, headers=headers).status_code == 409
    assert client.post(url, headers=headers).status_code == 202
    assert len(called) == 2


def test_join_frozen_and_live_window(tmp_path):
    """跨快照边界取足 10 个交易日。缺失时阻止筛选且图表不得跳过缺口。"""
    import duckdb
    from youzi_quant.repositories.archive import chart, coverage, main_board

    market = tmp_path / "ashare_pit.duckdb"
    with duckdb.connect(str(market)) as db:
        db.execute("""
            CREATE TABLE trade_calendar AS
              SELECT d::date calendar_date, 1 is_trading_day
              FROM range(DATE '2026-12-01',DATE '2026-12-16',INTERVAL 1 DAY) t(d)
              WHERE isodow(d)<6;
            CREATE TABLE security_master AS
              SELECT 1 security_id,'600000' symbol, '测试' AS name,
                     DATE '2020-01-01' list_date, NULL::date delist_date;
            CREATE TABLE bars AS SELECT 1 security_id,calendar_date trade_date,
                10 AS open, 10 AS high, 10 AS low, 10 AS close, 10 AS preclose,
                1000000 volume,10000000 amount,1 tradestatus,0 isST FROM trade_calendar
        """)
    store = Increment(market)
    missing, recent = "2026-12-17", "2026-12-18"
    store.prepare([DAY, missing, recent])
    for date in (DAY, recent):
        store.publish({"day": date, "ready": True, "received": 1},
                      [(date, "600000", "测试", "2020-01-01", 11, 11, 11, 11, 10, 200, 2200, 1, 0)], [])
    day = dt.date.fromisoformat(DAY)
    assert coverage(market)["last"] == day
    assert coverage(market)["pending"] == 1
    dates, members, rows = main_board(market, day)
    assert len(dates) == len(rows) == 10
    assert dates[-1] == DAY and rows[-1][2] == 11 and members[0][0] == "600000"
    assert len(chart(market, "600000", day)) == 12
    end = dt.date.fromisoformat(recent)
    with pytest.raises(ValueError, match="未核验"):
        main_board(market, end)
    assert len(chart(market, "600000", end)) == 1
    assert chart(market, "600000", dt.date.fromisoformat(missing)) == []


def test_offline_published_update_is_idempotent(tmp_path, monkeypatch):
    """已发布日期可离线重试，不重新联网，不改写原始行情。"""
    market = tmp_path / "ashare_pit.duckdb"
    market.touch()
    store = Increment(market)
    first = dt.date.fromisoformat(DAY)
    raw = store.folder / "raw"
    source(raw, [[DAY, "sh.600000", "10", "11", "9", "10", "10", "200", "2000", "3", "1", "0"]])
    (raw / f"calendar-{DAY}-{DAY}.json").write_text(json.dumps({
        "fields": ["calendar_date", "is_trading_day"], "rows": [[DAY, "1"]]}))
    (raw / f"master-{DAY}.json").touch()
    monkeypatch.setattr(market_update, "securities", lambda _: {"sh.600000": ("测试", "2020-01-01", "")})
    monkeypatch.setattr(market_update, "frozen_coverage", lambda _: {"last": first-dt.timedelta(days=1)})
    monkeypatch.setattr(market_update, "run_source", lambda *args: pytest.fail("不应联网"))
    for _ in range(2):
        assert DAY in market_update.update(market, lambda _: None, first)
        assert len(store.chart("600000", DAY, DAY)) == 1
