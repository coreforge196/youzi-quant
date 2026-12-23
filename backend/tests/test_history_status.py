"""只在临时目录验证历史快照的续传、校验和错误恢复。"""
import hashlib
from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.services import download_history as source


def test_history_integrity_and_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "CHUNK", 4)
    monkeypatch.setattr(source, "SIZE", 7)
    monkeypatch.setattr(source, "SHA256", hashlib.sha256(b"1234567").hexdigest())
    client = TestClient(create_app(tmp_path))

    def status():
        return client.get("/api/v1/history/status").json()

    assert status()["state"] == "missing"
    folder = tmp_path / "parts"
    folder.mkdir()
    (folder / "0000.bin").write_bytes(b"1234")
    (folder / "0001.bin").write_bytes(b"56")
    assert status() == {"state":"partial", "size":4, "expected":7}
    (folder / "0001.bin").write_bytes(b"569")
    import pytest
    with pytest.raises(ValueError):
        source.download(tmp_path)
    assert status()["state"] == "corrupt"
    downloads = []

    def fetch(root, index, url):
        path = root / "parts" / f"{index:04d}.bin"
        assert not path.exists()
        downloads.append(index)
        path.write_bytes([b"1234", b"567"][index])
        return path

    monkeypatch.setattr(source, "release_url", lambda: "test")
    monkeypatch.setattr(source, "fetch", fetch)
    source.download(tmp_path)
    assert sorted(downloads) == [0, 1] and status()["state"] == "verified"
    source.download(tmp_path)
    assert len(downloads) == 2
    dest = tmp_path / "ashare_pit.duckdb"
    dest.write_bytes(b"bad")
    assert status()["state"] == "invalid"
    with pytest.raises(ValueError):
        source.download(tmp_path)
    assert dest.read_bytes() == b"bad" and len(downloads) == 2
