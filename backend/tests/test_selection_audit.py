"""回测的月度目标、启动机会和不可复现成交须与同一份量价账本对平。"""
import json
from pathlib import Path
import shutil

from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.repositories import pattern_review


def test_selection_audit_periods_and_corruption(tmp_path: Path, monkeypatch):
    folder = pattern_review.REPORT.parent
    for name in ("community_44", "loss_46", "rank_51", "funnel_52", "execution_53"):
        shutil.copyfile(folder / f"{name}.json", tmp_path / f"{name}.json")
    monkeypatch.setattr(pattern_review, "REPORT", tmp_path / "community_44.json")
    client = TestClient(create_app(tmp_path))

    def read():
        return client.get("/api/v1/flow/pattern-review").json()

    result = read()
    audits = result["diagnostics"]
    assert [audits[k]["months"] for k in ("2017", "2024", "2026")] == [84, 35, 11]
    assert audits["2026"]["ahead"] == 174 and audits["2026"]["trials"] == 1000
    assert audits["2026"]["locked_net"] == 9700.47
    assert audits["2024"]["positive"] == 18 and audits["2024"]["hits"] == 0
    assert audits["2024"]["captured"] == 8
    for name, keys, value in (
        ("rank_51", ("standard", "flow", "total"), 500.),
        ("rank_51", ("standard", "flow", "hits"), 99),
        ("rank_51", ("standard", "random", "total"), [9., 2., 3.]),
        ("rank_51", ("standard", "ahead"), 1001),
        ("funnel_52", ("account_first", "occupied"), 0),
        ("execution_53", ("net",), 0.),
    ):
        path = tmp_path / f"{name}.json"
        original = path.read_bytes()
        trial = json.loads(original)
        row = trial["segments"]["2026"]
        for key in keys[:-1]:
            row = row[key]
        row[keys[-1]] = value
        path.write_text(json.dumps(trial), encoding="utf-8")
        assert read() == dict(result, diagnostics=None)
        path.write_bytes(original)
    assert client.app.state.lab.flow.history.snapshots() == []
