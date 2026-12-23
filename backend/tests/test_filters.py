"""用临时库验证筛选、对照及时间边界，夹具数据不进入用户数据库。"""
import datetime as dt
from fractions import Fraction

import duckdb
import pytest
from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.schemas.filters import Filters
from youzi_quant.services.filters import first_failure
from youzi_quant.services.lab import evaluate_full

URL = "/api/v1/scan"
HEADERS = {"X-Lab": "local"}


def test_volume_boundary():
    """等量不算缩量，放量下限包含等号，缺失不能当作零。"""
    def reason(rule, ratio):
        return first_failure(rule, {"count": 1, "avg": 1}, Fraction(-5), Fraction(8), ratio)

    shrink = Filters(volume="below")
    assert not reason(shrink, Fraction(99999, 100000))
    assert reason(shrink, Fraction(1))
    assert reason(shrink, None)
    assert not reason(Filters(), None)
    assert not reason(Filters(volume="at_least", multiple=1.5), Fraction(3, 2))
    assert reason(Filters(volume="at_least", multiple=1.5), Fraction(14999, 10000))


def test_public_comparison(tmp_path):
    """第二只股票虽未通过原版，放宽条件后可重新进入，未覆盖正式名单。"""
    app = create_app(tmp_path)
    client = TestClient(app)
    repo = app.state.lab.repo
    days = [f"2026-03-{d:02d}" for d in range(1, 12)]
    names = {"000001": "甲", "600002": "乙"}
    pools = {day: {} for day in days[-6:-1]}
    bars = {}
    for code, name in names.items():
        pools[days[-2]][code] = [name, "", 1100]
        daily = {d: [1000, 1000, 10000, 1000, 1000, 1000, 100] for d in days}
        daily["2025-10-01"] = daily[days[0]]
        daily[days[-2]] = [1100, 1000, 10000, 1000, 1100, 1000, 100]
        price = 1089 if code == "000001" else 1155
        daily[days[-1]] = [price, 1100, 10000, price, price, price, 90]
        bars[code] = daily
    pack = dict(days=days, names=names, pools=pools, bars=bars)
    result = evaluate_full(pack)
    batch = repo.save(pack, result, "测试", [])
    body = {"batch": batch, "filters": {}}
    assert client.post(URL, json=body, headers=HEADERS).status_code == 404
    repo.publish(batch, result, "测试")
    before = repo.records()
    data = client.post(URL, json=body, headers=HEADERS).json()
    chosen = [r for r in data["rows"] if r["rank"]]
    assert len(chosen) == 1 and chosen[0]["code"] == "000001"
    assert chosen[0]["ratio"] == 0.9
    body["filters"] = {"volume": "below", "maximum": 5}
    data = client.post(URL, json=body, headers=HEADERS).json()
    assert [(r["code"], r["rank"], r["base"]) for r in data["rows"]] == [
        ("600002", 1, False), ("000001", 2, True)]
    assert data["rows"][0]["base_reason"] == "当日涨跌幅超出区间"
    assert data["rows"][0]["reason"] == ""
    assert repo.records() == before
    with repo.db() as db:
        db.execute("UPDATE records SET result=json_set(result,'$.picks',json('[]'))")
    assert client.post(URL, json=body, headers=HEADERS).status_code == 409


def test_historical_scan(tmp_path):
    """退市股票保留到退市前，不使用后来的日线或当前状态替代历史。"""
    app = create_app(tmp_path)
    client = TestClient(app)
    day = dt.date(2026, 3, 17)
    body = {"day": day.isoformat(), "filters": {"limit_up": False, "previous": 0}}
    assert client.post(URL, json=body, headers=HEADERS).status_code == 404
    market = tmp_path / "ashare_pit.duckdb"
    with duckdb.connect(str(market)) as db:
        db.execute("""
            CREATE TABLE security_master AS
                SELECT * FROM (VALUES
                    (1,'000001','甲',DATE '2020-01-01',DATE '2026-04-01',0),
                    (2,'600002','乙',DATE '2020-01-01',NULL,1),
                    (3,'600003','丙',DATE '2020-01-01',NULL,1),
                    (4,'600004','丁',DATE '2026-03-18',NULL,1),
                    (5,'300005','戊',DATE '2020-01-01',NULL,1)
                ) s(security_id,symbol,name,list_date,delist_date,status);
            CREATE TABLE trade_calendar AS
                SELECT d::date calendar_date,1 is_trading_day
                FROM range(DATE '2026-03-04',DATE '2026-03-19',INTERVAL 1 DAY) t(d)
                WHERE isodow(d)<6;
            CREATE TABLE bars AS
                SELECT security_id, calendar_date trade_date,
                    CASE WHEN calendar_date='2026-03-17' THEN 9.8 ELSE 10 END AS close,
                    10 preclose,100000000 amount,10000 volume,
                    CASE WHEN security_id=3 THEN 0 ELSE 1 END tradestatus,
                    CASE WHEN security_id=2 THEN 1 ELSE 0 END isST
                FROM security_master CROSS JOIN trade_calendar
        """)
    result = client.post(URL, json=body, headers=HEADERS).json()
    assert len(result["rows"]) == 3
    assert result["rows"][0]["code"] == "000001"
    assert result["rows"][0]["rank"] == 1
    assert not any(row["base"] for row in result["rows"])
    assert "风险" in result["rows"][1]["reason"]
    assert "停牌" in result["rows"][2]["reason"]
    with duckdb.connect(str(market)) as db:
        db.execute("UPDATE bars SET close=50,volume=1 WHERE trade_date>?", [day])
    assert client.post(URL, json=body, headers=HEADERS).json() == result
    for date in ["2026-03-14", "2026-03-09", "2026-03-20"]:
        body["day"] = date
        assert client.post(URL, json=body, headers=HEADERS).status_code == 409


@pytest.mark.parametrize("invalid", [
    {"minimum": 4, "maximum": 2}, {"volume": "unknown"}, {"multiple": 0},
    {"previous": "5"}, {"limit_up": False}, {"rule": "任意表达式"},
])
def test_reject_invalid_filters(tmp_path, invalid):
    client = TestClient(create_app(tmp_path))
    body = {"batch": "a"*32, "filters": invalid}
    assert client.post(URL, json=body, headers=HEADERS).status_code == 422
    body["filters"] = {}
    assert client.post(URL, json=body).status_code == 422
    body["day"] = "2026-09-24"
    assert client.post(URL, json=body, headers=HEADERS).status_code == 422
