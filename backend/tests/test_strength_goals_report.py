"""独立核对已发布的连续账户，不读个人交易数据。"""
from decimal import Decimal

from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.repositories import pattern_review


def test_frozen_goals_and_corruption(tmp_path, monkeypatch):
    source = pattern_review.REPORT
    base = tmp_path / source.name
    base.write_bytes(source.read_bytes())
    path = tmp_path / "strength_goals_63.json"
    payload = source.with_name(path.name).read_bytes().replace(b"\r\n", b"\n")
    path.write_bytes(payload.replace(b"\n", b"\r\n"))
    monkeypatch.setattr(pattern_review, "REPORT", base)
    client = TestClient(create_app(tmp_path))
    url = "/api/v1/flow/pattern-review"
    data = client.get(url).json()
    assert set(data["goals"]) == {"2019", "2024"}
    assert "training" not in data
    for start, methods in data["goals"].items():
        assert set(methods) == {"base", "learned", "joint"}
        for result in methods.values():
            ends = set()
            for key, target in (("weeks", 40), ("months", 30), ("years", 60)):
                previous, balance, hits = "", Decimal(40000), 0
                assert result[key][0][0].startswith(start)
                for first, last, count, nav in result[key]:
                    assert previous < first <= last and count > 0
                    previous = last
                    if last != data["end"] and Decimal(str(nav)) * 100 >= balance * (100 + target):
                        hits += 1
                    balance = Decimal(str(nav))
                if key == "weeks":
                    assert hits == result["week_hits"]
                if key == "months":
                    assert hits == result["summary"]["hits"]
                ends.add(balance)
            assert len(ends) == 1
            assert abs(100 * ((float(balance) / 40000) ** (242 / result["days"]) - 1) - result["annual"]) < 1e-9
    full = data["goals"]["2019"]["learned"]
    assert (full["week_hits"], full["week_count"], full["years"][-1][-1]) == (1, 407, 200799.29)
    assert full["forced_flat_weeks"] is None
    bounds = tmp_path / "strength_timing_66.json"
    bounds.write_bytes(source.with_name(bounds.name).read_bytes())
    windows = client.get(url).json()["goals"]
    for key, expected in (("2019", [10, 44, 44]), ("2024", [3, 14, 14])):
        assert [windows[key][m]["forced_flat_weeks"] for m in ("base", "learned", "joint")] == expected
    bounds.write_bytes(b"{}")
    assert client.get(url).json()["goals"] == data["goals"]
    path.write_bytes(payload + b" ")
    invalid = client.get(url).json()
    assert invalid["goals"] is None and invalid["segments"] == data["segments"]
    assert client.app.state.lab.flow.history.snapshots() == []
