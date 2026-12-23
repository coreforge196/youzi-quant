"""设置、内置调度及维护入口的集成回归，全部使用临时数据库。"""
import datetime as dt
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from youzi_quant.main import create_app
from youzi_quant.screening import quotes
from youzi_quant.services import maintenance

HEADERS = {"X-Lab": "local"}
CONFIG = {"enabled": True, "sync_market": False, "run_time": "19:15", "retry_minutes": 30}
URL = "/api/v1/settings"


def test_persistence_and_retry(tmp_path: Path, monkeypatch) -> None:
    """修改、重启、延迟重试和停用后手动执行均遵守设置。"""
    app = create_app(tmp_path)
    client = TestClient(app, headers=HEADERS)
    assert client.get(URL).json()["run_time"] == "18:30"
    with app.state.lab.lock:
        assert client.put(URL, json=CONFIG).status_code == 409
    assert client.put(URL, json=CONFIG).json() == CONFIG
    other = create_app(tmp_path)
    lab = other.state.lab
    assert TestClient(other).get("/api/v1/status").json()["schedule"] == CONFIG
    attempts = []

    def unavailable(day):
        attempts.append(day)
        raise ValueError("行情未更新")

    monkeypatch.setattr(quotes, "trading", unavailable)
    start = dt.datetime(2026, 12, 16, 19, 15, tzinfo=quotes.CN)
    lab.check_daily(start - dt.timedelta(minutes=1))
    assert not attempts
    lab.check_daily(start)
    app = create_app(tmp_path)
    lab = app.state.lab
    lab.check_daily(start + dt.timedelta(minutes=29))
    assert attempts == [start.date()]
    lab.check_daily(start + dt.timedelta(minutes=30))
    assert len(attempts) == 2
    client = TestClient(app, headers=HEADERS)
    assert not client.put(URL, json=dict(CONFIG, enabled=False)).json()["enabled"]
    lab.check_daily(start + dt.timedelta(days=1))
    assert len(attempts) == 2
    assert client.post("/api/v1/jobs/select").status_code == 202
    assert len(attempts) == 3


@pytest.mark.parametrize("invalid", [
    {"run_time": "17:45"}, {"run_time": "19:12"}, {"retry_minutes": 1},
    {"enabled": "true"}, {"command": "anything"},
])
def test_reject_bad_settings(tmp_path, invalid):
    client = TestClient(create_app(tmp_path))
    assert client.put(URL, json=CONFIG).status_code == 422
    assert client.put(URL, json=CONFIG | invalid, headers=HEADERS).status_code == 422
    assert client.get(URL).json()["run_time"] == "18:30"


def test_scheduler_runs_without_web_requests(tmp_path, monkeypatch):
    """单独启动服务生命周期，不发送 HTTP 请求也能执行一次到期检查。"""
    from threading import Event

    from youzi_quant import main

    monkeypatch.setattr(main, "INPUTS", tmp_path / "empty")
    app = create_app(tmp_path)
    lab = app.state.lab
    called = Event()
    inspections = []
    original = lab.check_daily

    def check(moment):
        inspections.append(moment)
        original(dt.datetime(2026, 12, 16, 18, 31, tzinfo=quotes.CN))
        called.set()

    def execute(job, kind, moment):
        try:
            lab.repo.update(job, "测试归档", "success")
        finally:
            lab.lock.release()

    monkeypatch.setattr(lab, "check_daily", check)
    monkeypatch.setattr(lab, "execute", execute)
    with TestClient(app) as client:
        assert called.wait(5)
        assert len(inspections) == 1
        status = client.get("/api/v1/status").json()
        assert status["last_check"] == "2026-12-16 18:31:00"
        assert status["jobs"][0]["kind"] == "daily"
        assert status["jobs"][0]["state"] == "success"


def test_no_windows_endpoints(tmp_path, monkeypatch):
    from youzi_quant import main

    monkeypatch.setattr(main, "INPUTS", tmp_path / "empty")
    client = TestClient(create_app(tmp_path, serve_ui=False))
    base = "/api/v1/windows-task"
    assert client.get(base).status_code == 404
    for action in ("install", "remove"):
        assert client.post(f"{base}/{action}", headers=HEADERS).status_code == 404


def test_maintenance_without_data(tmp_path, monkeypatch):
    """无授权数据的安装也不能把跳过的验证当作成功。"""
    monkeypatch.setattr(maintenance, "BASELINE", tmp_path)
    monkeypatch.setattr(maintenance, "SAMPLE", tmp_path)
    downloaded = []
    monkeypatch.setattr(maintenance, "download", downloaded.append)
    monkeypatch.setattr(quotes, "trading", lambda _: pytest.fail("维护任务不应采集"))
    client = TestClient(create_app(tmp_path), headers=HEADERS)
    assert client.get("/api/v1/report").status_code == 404
    assert client.post("/api/v1/jobs/shell").status_code == 422
    for kind in ("verify", "baseline", "history"):
        assert client.post("/api/v1/jobs/" + kind).status_code == 202
        job = client.get("/api/v1/status").json()["jobs"][0]
        assert job["state"] == ("success" if kind == "history" else "failed")
    assert downloaded == [tmp_path]
