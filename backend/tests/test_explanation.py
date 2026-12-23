"""筛选详情独立验证，测试仅使用临时数据库或已授权样例。"""
import json

from fastapi.testclient import TestClient
import pytest

from youzi_quant import main
from youzi_quant.config import SAMPLE


def test_batch_details(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "INPUTS", tmp_path / "empty")
    app = main.create_app(tmp_path)
    repo = app.state.lab.repo
    client = TestClient(app)
    batch = "1" * 32
    url = f"/api/v1/records/{batch}/explanation"
    assert client.get(url).status_code == 404
    assert client.get("/api/v1/records/latest/explanation").status_code == 422
    days = [f"2026-01-{d:02d}" for d in range(1, 12)]
    pools = {day: {"000001": ["甲", "", 100]} for day in days[-6:-1]}
    pools[days[-2]].update({"000002": ["乙", "", 200], "000003": ["丙", "", 300]})
    meta = {"days": days, "pools": pools}
    result = {
        "date": days[-1], "total": 3, "valid": 2,
        "picks": [{"code": "000001", "rank": 1}],
        "excluded": [
            [days[-1], "000002", "乙", "当日回撤不在1%至5%", "未入选"],
            [days[-1], "000003", "丙", "当日日线缺失", "待核验"],
        ],
    }
    with repo.db() as db:
        db.execute("INSERT INTO batches VALUES(?,?,?,?,?)",
                   (batch, days[-1], "test", json.dumps(meta), json.dumps(result)))
    assert client.get(url).status_code == 404
    repo.publish(batch, result, "test")
    detail = client.get(url).json()
    assert not detail["restored"]
    assert [day["count"] for day in detail["days"]] == [1, 1, 1, 1, 3]
    assert [row["state"] for row in detail["rows"]] == ["入选", "未入选", "待核验"]
    assert detail["rows"][0]["dates"] == days[-6:-1]
    assert detail["rows"][1]["reason"] == "当日回撤不在1%至5%"
    result["valid"] = 3
    with repo.db() as db:
        db.execute("UPDATE records SET result=? WHERE id=?", (json.dumps(result), batch))
    assert client.get(url).status_code == 409


@pytest.mark.skipif(not (SAMPLE / "summary.json").exists(), reason="未安装历史样例")
def test_legacy_explanation(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "INPUTS", tmp_path / "empty")
    app = main.create_app(tmp_path)
    client = TestClient(app)
    detail = client.get("/api/v1/records/example/explanation").json()
    assert detail["restored"]
    assert len(detail["rows"]) == 226
    assert sum(row["state"] == "入选" for row in detail["rows"]) == 56
    assert not app.state.lab.repo.records()
    summary = json.loads((SAMPLE / "summary.json").read_text("utf8"))
    pack = json.loads((SAMPLE / "snapshot.json").read_text("utf8"))
    summary["picks"][0]["rank"] = 99
    with pytest.raises(ValueError, match="复算与归档不符"):
        app.state.lab._restore_exclusions(summary, pack)
