"""隔离测试选股趋势的数据边界，不向实际行情库写入数据。"""
import datetime as dt

import duckdb
import pytest
from fastapi.testclient import TestClient

from youzi_quant import main
from youzi_quant.config import SAMPLE


def test_trends(tmp_path, monkeypatch):
    """排除未来、停牌、其他批次、未入选代码以及截止日行情缺失的代码。"""
    monkeypatch.setattr(main, "INPUTS", tmp_path / "empty")
    app = main.create_app(tmp_path)
    client = TestClient(app)
    repo = app.state.lab.repo
    batch = "a" * 32
    path = "/api/v1/trends/" + batch
    assert client.get(path).status_code == 404
    assert client.get("/api/v1/trends/bad").status_code == 422
    day = dt.date(2025, 3, 31)
    repo.publish(batch, {"date": str(day), "picks": [{"code": "000001"}, {"code": "000002"}]}, "test")
    with duckdb.connect(str(repo.market)) as db:
        rows = [(batch, "000001", str(day - dt.timedelta(days=i)), 1000-i, int(i != 1))
                for i in range(-1, 26)]
        rows.extend([
            ("b" * 32, "000001", str(day), 800, 100),
            (batch, "000003", str(day), 700, 100),
            (batch, "000002", "2025-03-28", 600, 100),
        ])
        db.executemany("INSERT INTO bars(batch,code,d,price,volume) VALUES(?,?,?,?,?)", rows)
    assert client.get(path).json() == {"000001": [(1000-i)/100 for i in range(20, 1, -1)] + [10.0]}


@pytest.mark.skipif(not (SAMPLE / "summary.json").is_file(), reason="未安装历史样例")
def test_sample_trends(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "INPUTS", tmp_path / "empty")
    client = TestClient(main.create_app(tmp_path))
    trends = client.get("/api/v1/trends/example").json()
    picks = client.get("/api/v1/records").json()[0]["picks"]
    assert len(trends) == len(picks)
    for stock in picks:
        series = trends[stock["code"]]
        assert 2 <= len(series) <= 20
        assert series[-1] == stock["price"]
