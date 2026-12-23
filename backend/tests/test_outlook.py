"""用隔离的测试日历核对历史截断、缺口和最小样本。"""
import datetime as dt

import duckdb
import pytest

from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.schemas.settings import PricePlan
from youzi_quant.services.outlook import first_breakout, estimate
from youzi_quant.services.technicals import indicators
from youzi_quant.repositories.archive import forecast_days
from youzi_quant.repositories.increment import Increment


def test_breakout_first_event():
    history = [10, 10.1, 9.8, 9.95, 10]
    assert first_breakout(history+[10.1,10,10.11,9.7,11], 4) == 3
    assert first_breakout(history+[9.79,10.11,11,11,11], 4) is None
    assert first_breakout(history+[10,10.11,10], 4) == 2
    assert first_breakout(history+[10,10,10,10.11,11], 4) is None
    rows = [(str(i), 10, 10, 1, 0, 100) for i in range(22)]
    assert estimate(rows, "21")["entry"]["rates"] == []
    rows[-1] = ("21", 11, 10, 1, 0, 100)
    assert estimate(rows, "21")["entry"]["pause"] == "前期涨幅已超限"


def test_short_entry_limits():
    plan = PricePlan(min_fen=100, max_fen=1500, capital=40000)
    rows = [(str(i), 15, 15, 1, 0, 100) for i in range(22)]
    assert "超出个人价格范围" in estimate(rows, "21", code="600001", plan=plan)["entry"]["pause"]
    assert "创业板" in estimate(rows, "21", code="300001", plan=plan)["entry"]["pause"]


def test_verified_adjustment_only(tmp_path):
    db = Increment(tmp_path / "ashare_pit.duckdb")
    days = [(dt.date(2026,1,1)+dt.timedelta(days=i)).isoformat() for i in range(21)]
    db.prepare(days)
    for i, day in enumerate(days):
        price = 10 if i<9 else 9
        bars = [(day,code,"样本","2010-01-01",price,price,price,price,price,100,1000,1,0)
                for code in ("600001","600002")]
        db.publish(dict(day=day,ready=True), bars, [(day,"600001",1.1)] if i==9 else [])
    client = TestClient(create_app(tmp_path))
    data = client.get("/api/v1/outlook/600001/"+days[-1]).json()
    assert data["adjusted"] == [days[9]] and data["name"] == "样本"
    assert data["trend"]["r20"] == 0 and not data["entry"]["pause"]
    unknown = client.get("/api/v1/outlook/600002/"+days[-1]).json()
    assert "trend" not in unknown and unknown["entry"]["pause"]
    assert client.get("/api/v1/outlook/600001/"+days[7]).json()["adjusted"] == []


def test_outlook_cutoff(tmp_path):
    db = Increment(tmp_path / "ashare_pit.duckdb")
    days = [(dt.date(2024,1,1)+dt.timedelta(days=i)).isoformat() for i in range(158)]
    db.prepare(days)
    for i, day in enumerate(days):
        price = 10+i/100
        row = (day,"600001","测试","2010-01-01",price,price,price,price,price-.01,100,1000,1,0)
        if i != 25:
            db.publish(dict(day=day,ready=True), [row], [])
    client = TestClient(create_app(tmp_path))
    path = "/api/v1/outlook/600001/"
    assert client.get(path+days[26]).status_code == 409
    assert not client.get(path+days[50]).json()["horizons"]
    assert client.get(path+days[84]).json()["indicators"] is None
    assert client.get(path+days[85]).json()["indicators"]["k"] > 99
    data = client.get(path+days[155]).json()
    assert data["samples"] == 27 and data["excluded"] == 3
    assert data["close"] == 11.55
    assert data["entry"]["trigger"] == 11.56
    assert [r["days"] for r in data["entry"]["rates"]] == [1,2,3]
    assert [r["hits"] for r in data["entry"]["rates"]] == [27,27,27]
    assert data["trend"]["extended"] == []
    assert data["trend"]["volume"] == 1
    assert data["trend"]["pressure"] == 11.54
    assert [h["days"] for h in data["horizons"]] == [1,3,5]
    assert all(h["up"] == 100 and h["baseline"] == h["median"] for h in data["horizons"])


def test_rolling_analog_replay_and_surge_abstention():
    rows = [(str(i),10,10,1,0,100) for i in range(1505)]
    report = estimate(rows, rows[-1][0])
    assert [h["samples"] for h in report["horizons"]] == [1494,1492,1490]
    assert all(h["up"] == 0 for h in report["horizons"])
    prior = estimate(rows[:-1],rows[-2][0])
    rows[-1] = ("1504",11,10,1,0,100)
    surge = estimate(rows, "1504")
    assert not surge["horizons"]
    assert [r["samples"] for r in surge["insufficient"]] == [0,0,0]
    review = surge["reviews"][0]
    assert review["median"] == prior["horizons"][0]["median"]
    assert review["actual"] == pytest.approx(10)
    assert review["error"] == pytest.approx(10)


def test_short_returns_not_filtered_by_later_gap():
    rows = [(str(i),10,10,1,0,100) for i in range(150)]
    rows[25] = ("25",None,None,None,None,None)
    report = estimate(rows,"149")
    assert [h["control"] for h in report["horizons"]] == [137,133,129]


def test_technical_history_and_increment_use_verified_cutoff(tmp_path):
    """未核验日或其他股票不能改变所选日结果，旧精简库不会补造高低价。"""
    path = tmp_path / "ashare_pit.duckdb"
    with duckdb.connect(str(path)) as db:
        db.execute("""
            CREATE TABLE trade_calendar AS
                SELECT d::DATE calendar_date,1 is_trading_day
                FROM range(DATE '2026-01-01', DATE '2026-03-02', INTERVAL 1 DAY) t(d);
            CREATE TABLE security_master AS SELECT 1 security_id, '600001' symbol;
            CREATE TABLE bars AS
                SELECT 1 security_id,calendar_date trade_date,10 AS close,10 preclose,
                       11 high,9 low,100 volume,1 tradestatus,0 isST FROM trade_calendar
        """)
    store = Increment(path)
    day = dt.date(2026,3,2)
    store.prepare(["2026-03-02","2026-03-03"])
    store.publish(dict(day="2026-03-02", ready=True), [
        ("2026-03-02","600001","样本","2010-01-01",5,6,4,5.1,5,100,510,1,0)
    ], [("2026-03-02","600001",2.)])
    rows = forecast_days(path, "600001", day)
    assert len(rows) == 61
    assert rows[-2][6:] == (None, None, 11, 9)
    assert rows[-1][6:] == ("样本", 2, 6, 4)
    result = estimate(rows, day.isoformat())
    assert result["adjusted"] == ["2026-03-02"]
    bars = [(11,9,10,10)] * 60 + [(6,4,5.1,5)]
    assert result["indicators"] == pytest.approx(indicators(bars))
    previous = forecast_days(path, "600001", dt.date(2026,3,1))
    assert estimate(previous, "2026-03-01")["indicators"]["k"] == 50
    with duckdb.connect(str(path)) as db:
        db.execute("ALTER TABLE bars DROP COLUMN high")
    legacy = estimate(forecast_days(path, "600001", day), day.isoformat())
    assert legacy["indicators"] is None and legacy["trend"] == result["trend"]
    assert estimate([r[:6] for r in previous], "2026-03-01")["indicators"] is None
