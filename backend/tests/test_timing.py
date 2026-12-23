"""前一日观察，隔离未来、成交限制、止损顺序与发布边界。"""
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from youzi_quant.config import ROOT
from youzi_quant.main import create_app
from youzi_quant.services import burst


@pytest.fixture
def data(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"research/experiments_v3"))
    import timing
    values = dict(days=np.arange(70), codes=np.array(["600001"]), t=np.array([65]), c=np.array([0]))
    for key, price in dict(close=500,prev=500,opening=500,high=510,low=490,volume=200,
                           amount=2e7,industry=.6,status=1).items():
        values[key] = np.full((70,1),price)
    return timing,values


def test_refresh_does_not_overwrite_frozen_training_inputs(data, tmp_path, monkeypatch):
    """实验 20 的增量刷新不能改动量价包复验时依赖的实验 19 快照。"""
    import anticipate_inputs

    timing, bars = data
    frozen = tmp_path / "anticipate-19.npz"
    frozen.write_bytes(b"frozen-input")
    monkeypatch.setattr(anticipate_inputs, "prices", lambda root: bars)
    monkeypatch.setattr(timing, "train", lambda raw, **kwargs: (raw["start"],))
    monkeypatch.setattr(timing, "evidence", lambda raw, forecasts: {"end": raw["days"][-1]})
    published = []
    monkeypatch.setattr(timing, "publish", lambda root, raw, scores, result: published.append(result))
    timing.run(tmp_path, refresh=True)
    assert published == [{"end": bars["days"][-1]}]
    assert frozen.read_bytes() == b"frozen-input"


def test_no_future_in_screen_and_no_chasing(data):
    from anticipate_inputs import build, labels
    timing, b = data
    prior = build(b)
    b["prev"][67:69,0] = [550,605]
    b["close"][66:69,0] = [550,605,605]
    b["high"][66:69,0] = [550,605,605]
    new = build(b)
    np.testing.assert_equal(prior["x"][prior["t"]<=65],new["x"][new["t"]<=65])
    assert labels(b,b["t"],b["c"])["chain"][0]
    assert timing.timing_labels(b)["start"][0] == 1
    for opening in (515,550,450):
        b["opening"][66,0] = opening
        assert not labels(b,b["t"],b["c"])["buy"][0]
        assert not timing.timing_labels(b)["start"][0]
    b["t"] = np.array([68])
    assert not labels(b,b["t"],b["c"])["known"][0]
    assert not timing.timing_labels(b)["known"][0]


def test_timing_without_boards_and_adverse_order(data):
    timing, b = data
    b["close"][67:69,0] = [525,510]
    b["prev"][68,0] = 525
    b["high"][67,0] = 526
    b["low"][66,0] = 485
    b["low"][68,0] = 470
    assert timing.timing_labels(b)["start"][0] == 2
    b["low"][66,0] = 484
    assert not timing.timing_labels(b)["start"][0]
    b["status"][66,0] = 2
    assert not timing.timing_labels(b)["known"][0]


def test_later_high_is_separate_from_close(data):
    timing, b = data
    b["t"] = np.array([40])
    b.update(timing.timing_labels(b))
    b["high"][55,0] = 750
    assert timing.later(b,0,61)==(1.5,1.0)
    assert timing.later(b,0,60) is None


def test_terminal_quote_loss_is_not_silently_dropped(data):
    from dataclasses import replace
    from youzi_quant.services.short_portfolio import MissingExitError
    timing, _ = data
    picks = {"a":[dict(day="a",code="X",price=5)]}
    tape = {("b","X"):(5,5,5,1,0,100)}
    with pytest.raises(MissingExitError):
        timing.replay(picks,False,list("abc"),tape,2,account=timing.RULES)
    rules = replace(timing.RULES,write_off_missing=True)
    ledger = timing.replay(picks,False,list("abc"),tape,2,account=rules)
    assert ledger["trades"][0]["write_off"] and ledger["trades"][0]["net"]==-100
    assert ledger["cash"] == pytest.approx(40000-7700*5*1.0008)
    tape["d","X"] = tape["b","X"]
    with pytest.raises(MissingExitError):
        timing.replay(picks,False,list("abcd"),tape,2,account=rules)


def test_only_latest_verified_list_for_current_observation(tmp_path):
    from youzi_quant.repositories.increment import Increment, active_rows
    market = Increment(tmp_path/"ashare_pit.duckdb")
    days = ["2026-12-14","2026-12-15","2026-12-16","2026-12-17"]
    market.prepare(days)
    for i in (0,1,3):
        rows = [(days[i],code,name,"2010-01-01",5,5,5,5,5,0,0,0,0) for code,name in
                [("600001","停牌公司"),("600002","某某退"),("600003","新公司")][:2 if i==1 else 3]]
        market.publish(dict(day=days[i],ready=True),rows,[])
    assert market.active_universe()==(days[1],{"600001"})
    assert active_rows(tmp_path,[dict(code="600001"),dict(code="600003")])==[dict(code="600001")]
    assert len(market.training_bars(days[0]))==3


def test_timing_api_and_daily_update(tmp_path,monkeypatch):
    client = TestClient(create_app(tmp_path))
    url = "/api/v1/study/timing"
    assert client.get(url).json() is None
    pick = dict(day="2026-12-16",code="600001",price=5,score=.3,threshold=.2,
                change=1,r5=2,multiple=1.1,drivers=["spread"],limit=5.15,future=8)
    report = dict(revision="timing-20",end=pick["day"],current=[pick],model="权重",total=1,
                  scored=1,recent=[],results=[{}]*32,examples=[],qualified=False)
    path = tmp_path/"timing-20.json"
    path.write_text(json.dumps(report))
    public = client.get(url).json()
    assert "model" not in public and "future" not in public["current"][0]
    assert burst.refresh_timing(tmp_path,report["end"])==""
    def refresh(args,**kwargs):
        assert args[-1]=="--refresh"
        assert kwargs["env"]["YOUZI_DATA_DIR"]==str(tmp_path.resolve())
        report["end"] = "2026-12-17"
        report["current"] = []
        path.write_text(json.dumps(report))
    monkeypatch.setattr(burst.subprocess,"run",refresh)
    assert "2026-12-17" in burst.refresh_timing(tmp_path,"2026-12-17")
    report["current"] = [pick]
    path.write_text(json.dumps(report))
    assert client.get(url).json() is None
