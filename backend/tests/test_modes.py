"""校验开发和正式服务边界，避免启动时调用前端工具链。"""
from threading import Event

from fastapi.testclient import TestClient
import pytest

from youzi_quant import cli, config, main


def test_static_isolation(monkeypatch, tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("YouziQuant", encoding="utf8")
    monkeypatch.setattr(main, "STATIC", static)
    monkeypatch.setattr(main, "INPUTS", tmp_path / "no-inputs")
    for enabled in (True, False):
        client = TestClient(main.create_app(tmp_path, serve_ui=enabled))
        assert client.get("/").status_code == (200 if enabled else 404)
        assert client.get("/api/v1/status").status_code == 200


def test_modes(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setenv("YOUZI_MODE", "production")
    monkeypatch.setenv("APP_PORT", "9101")
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    monkeypatch.setattr(cli, "STATIC", tmp_path)
    monkeypatch.setattr(cli.uvicorn, "run", lambda entry, **opts: calls.append((entry, opts)))
    cli.serve(dev=True, no_open=True)
    assert calls[0][0] == "app.main:app" and calls[0][1]["reload"]
    assert calls[0][1]["workers"] == 1
    with pytest.raises(SystemExit, match="未找到正式页面"):
        cli.serve(dev=False, no_open=True)
    (tmp_path / "index.html").touch()
    cli.serve(dev=False, no_open=True)
    entry, opts = calls[1]
    assert entry == "app.main:app" and not opts["reload"]
    assert (opts["host"], opts["port"], opts["workers"]) == ("0.0.0.0", 9101, 2)


def test_env_precedence_and_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BACKEND", tmp_path)
    monkeypatch.delenv("APP_PORT", raising=False)
    monkeypatch.delenv("WEB_CONCURRENCY", raising=False)
    assert config.server_options() == (8765, 1)
    (tmp_path / ".env").write_text('APP_PORT="8090"\nWEB_CONCURRENCY=2\n', encoding="utf8")
    assert config.server_options() == (8090, 2)
    monkeypatch.setenv("APP_PORT", "9000")
    assert config.server_options() == (9000, 2)
    for name, value in [("APP_PORT", "65536"), ("APP_PORT", "0"), ("WEB_CONCURRENCY", "0"),
                        ("WEB_CONCURRENCY", "2 & echo invalid")]:
        with monkeypatch.context() as env:
            env.setenv(name, value)
            with pytest.raises(ValueError, match=name):
                config.server_options()


def test_workers_share_tasks_and_recovery(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "INPUTS", tmp_path / "no-inputs")
    first = main.create_app(tmp_path).state.lab
    with first.lock:
        job = first.repo.start("collect", "2026-12-17 10:00:00")
        second = main.create_app(tmp_path)
        client = TestClient(second, headers={"X-Lab": "local"})
        assert client.get("/api/v1/status").json()["jobs"][0]["state"] == "running"
        assert client.post("/api/v1/jobs/select").status_code == 409
    # 进程已离开但作业状态没写完，下一次启动才应恢复。
    recovered = main.create_app(tmp_path).state.lab
    item = recovered.repo.status()["jobs"][0]
    assert item["id"] == job and item["state"] == "failed"


def test_one_scheduler_and_shared_status(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "INPUTS", tmp_path / "no-inputs")
    first = main.create_app(tmp_path)
    second = main.create_app(tmp_path)
    started, duplicate = Event(), Event()

    def tick(moment):
        first.state.lab.repo.record_check("2026-12-17 10:00:00")
        started.set()

    monkeypatch.setattr(first.state.lab, "check_daily", tick)
    monkeypatch.setattr(second.state.lab, "check_daily", lambda _: duplicate.set())
    with TestClient(first):
        assert started.wait(5)
        with TestClient(second) as client:
            assert client.get("/api/v1/status").json()["last_check"] == "2026-12-17 10:00:00"
            assert not duplicate.is_set()
    with TestClient(second):
        assert duplicate.wait(5)


def test_local_access_policy(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "INPUTS", tmp_path / "no-inputs")
    monkeypatch.setenv("APP_ALLOWED_HOSTS", "")
    remote = ("192.0.2.10", 20000)
    client = TestClient(main.create_app(tmp_path), client=remote)
    assert client.get("/api/v1/status").status_code == 403
    monkeypatch.setenv("APP_ALLOWED_HOSTS", "lab.example")
    client = TestClient(main.create_app(tmp_path), client=remote, base_url="http://lab.example")
    assert client.get("/api/v1/status").status_code == 200
    assert client.get("/api/v1/status", headers={"Host":"other.example"}).status_code == 400
