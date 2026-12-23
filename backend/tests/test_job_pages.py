"""运行日志分页和边界验证，使用独立临时库。"""
from pathlib import Path

from fastapi.testclient import TestClient

from youzi_quant.main import create_app


def test_job_pages(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    repo = app.state.lab.repo
    client = TestClient(app)
    assert client.get("/api/v1/jobs").json() == {"total": 0, "rows": []}
    assert not client.get("/api/v1/status").json()["has_more_jobs"]
    for index in range(45):
        job = repo.start("collect" if index % 2 == 0 else "daily", "2026-12-16 18:00:00")
        repo.update(job, str(index), "failed" if index % 3 == 0 else "success")

    status = client.get("/api/v1/status").json()
    assert status["has_more_jobs"] and len(status["jobs"]) == 30
    last = client.get("/api/v1/jobs?page=5").json()
    assert last["total"] == 45
    assert [row["message"] for row in last["rows"]] == ["4", "3", "2", "1", "0"]
    filtered = client.get("/api/v1/jobs?size=5&page=2&kind=collect&state=failed").json()
    assert filtered["total"] == 8
    assert [row["message"] for row in filtered["rows"]] == ["12", "6", "0"]
    first = client.get("/api/v1/jobs?sort=started&direction=asc&size=1").json()
    assert first["rows"][0]["id"] == 45
    assert client.get("/api/v1/jobs?sort=id&direction=asc").json()["rows"][0]["id"] == 1
    for invalid in ("sort=unsafe", "direction=unknown", "page=0", "size=101", "state=unknown", "kind=delete"):
        assert client.get("/api/v1/jobs?" + invalid).status_code == 422
