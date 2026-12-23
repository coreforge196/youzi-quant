"""个人区间应覆盖原版 2 元下限，且不改写原档。"""
import json
from io import BytesIO
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pytest

from youzi_quant.main import create_app
from youzi_quant.services.lab import evaluate_full

HEADERS = {"X-Lab": "local"}
PLAN = {"min_fen": 100, "max_fen": 1500, "capital": 50000}
URL = "/api/v1/price-plan"


def test_price_overlay(tmp_path):
    """含两端、边界外一分、低于 2 元、重启、条件试算、解释及报告。"""
    app = create_app(tmp_path)
    repo = app.state.lab.repo
    client = TestClient(app, headers=HEADERS)
    days = [f"2026-03-{d:02d}" for d in range(1, 12)]
    bars, names = {}, {}
    pools = {day: {} for day in days[-6:-1]}
    for i, price in enumerate([99, 100, 155, 1500, 1501], start=1):
        code = f"{i:06d}"
        names[code] = f"样本{i}"
        pools[days[-2]][code] = [names[code], "", 1100]
        daily = {d: [1000, 1000, 10000, 1000, 1000, 1000, 100] for d in days}
        daily["2025-10-01"] = daily[days[0]]
        daily[days[-2]] = [1100, 1000, 10000, 1000, 1100, 1000, 100]
        daily[days[-1]] = [price, round(price*1.03), 10000, price, price, price, 80]
        bars[code] = daily
    pack = dict(days=days, names=names, bars=bars, pools=pools)
    result = evaluate_full(pack)
    batch = repo.save(pack, result, "测试", [])
    repo.publish(batch, result, "测试")
    before = repo.records()
    assert client.get(URL).json() is None
    assert client.put(URL, json=PLAN).json() == PLAN
    restored = TestClient(create_app(tmp_path), headers=HEADERS)
    assert restored.get(URL).json() == PLAN
    expected = {"000002", "000003", "000004"}
    record = restored.get("/api/v1/records").json()[0]
    assert record["price_band"] == [1, 15]
    assert {p["code"] for p in record["picks"]} == expected
    assert [p["rank"] for p in record["picks"]] == [1, 2, 3]
    assert set(restored.get("/api/v1/trends/"+batch).json()) == expected
    rows = restored.get(f"/api/v1/records/{batch}/explanation").json()["rows"]
    assert {r["reason"] for r in rows if not r["rank"]} == {"收盘低于 1 元", "收盘高于 15 元"}
    data = restored.post("/api/v1/scan", json={"batch": batch, "filters": {"volume": "below"}}).json()
    assert {row["code"] for row in data["rows"] if row["rank"]} == expected
    assert {row["code"] for row in data["rows"] if row["base"]} == expected
    with ZipFile(BytesIO(restored.get("/api/v1/report?download=true").content)) as report:
        summary = json.loads(report.read("summary.json"))
        assert {p["code"] for p in summary["picks"]} == expected
        assert "capital" not in summary
        assert "收盘价 1 至 15 元" in report.read("report.html").decode()
    assert restored.put(URL, json=dict(PLAN, max_fen=100)).status_code == 200
    assert len(restored.get("/api/v1/records").json()[0]["picks"]) == 1
    assert repo.records() == before


@pytest.mark.parametrize("invalid", [{"min_fen":0}, {"max_fen":99}, {"min_fen":100.1}, {"capital":0}])
def test_invalid_plan(tmp_path, invalid):
    client = TestClient(create_app(tmp_path))
    assert client.put(URL, json=PLAN).status_code == 422
    assert client.put(URL, headers=HEADERS, json=PLAN | invalid).status_code == 422
    assert client.get(URL).json() is None
