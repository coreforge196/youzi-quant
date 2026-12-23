"""首板前信息、标签边界及单仓回放回归。"""
import json
import pytest
from fastapi.testclient import TestClient
from youzi_quant.config import ROOT
from youzi_quant.main import create_app
from youzi_quant.services.short_portfolio import replay


@pytest.fixture
def model(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"research/experiments_v3"))
    import first_board
    return first_board


def test_features_and_labels(model):
    from first_board_inputs import features
    bars = [(5.1, 4.9, 5, 5, 100, 5)] * 120
    a = features(bars + [(5.5,5,5.5,5,200,5)])
    b = features(bars + [(5.5,4.8,5.5,5,300,5)])
    assert a["multiple"] == 2 and b["multiple"] == 3
    assert all(a[k] == b[k] for k in ("r5","ma5","ma20","j","macd","dry"))
    assert model.label((5,5.5,5,1,0,300), 5) is True
    assert model.label((5,5.49,5,1,0,300), 5) is False
    for bar in (None,(5,5.5,5,0,0,300),(5,5.5,5,1,1,300),(5,5.5,4.9,1,0,300)):
        assert model.label(bar,5) is None
    with pytest.raises(ValueError,match="案例"):
        model.predict(["2025-01-02"],[dict(day="2025-01-02",code="600719",multiple=1,amount=2)],{},[])


def test_single_holding_does_not_buy_second_on_exit_day(model):
    orders = {"a":[dict(day="a",code="X",price=5)], "b":[dict(day="b",code="Y",price=2)]}
    tape = {("b","X"):(5,5,5,1,0,100), ("c","X"):(5,5,5,1,0,100),
            ("c","Y"):(2,2,2,1,0,100)}
    run = replay(orders,False,list("abc"),tape,account=model.RULES)
    assert run["remaining"] == 0 and run["skipped"] == 1
    assert run["trades"][0]["shares"] == 7700
    assert run["cash"] == pytest.approx(40000 - 38500*.0021)


def test_first_board_api_excludes_evidence_and_future(tmp_path):
    client = TestClient(create_app(tmp_path))
    url = "/api/v1/study/first-board"
    assert client.get(url).json() is None
    sample = dict(day="2026-12-14", end="2026-12-15")
    data = dict(revision="first-board-18",end="2026-12-17", total=1, qualified=False, model="私有权重",
                counts={},results=[{}]*16,examples=[dict(latest=sample,longest=sample)])
    path = tmp_path/"first-board-18.json"
    path.write_text(json.dumps(data))
    assert "model" not in client.get(url).json()
    sample["end"] = "2026-12-18"
    path.write_text(json.dumps(data))
    assert client.get(url).json() is None
