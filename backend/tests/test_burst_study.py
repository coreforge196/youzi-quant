"""急涨和连续涨停的时点、未成交和页面数据隔离。"""
import json

import duckdb
from fastapi.testclient import TestClient
import pytest

from youzi_quant.config import ROOT
from youzi_quant.main import create_app
from youzi_quant.services.short_portfolio import available


@pytest.fixture
def study(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"research/experiments_v3"))
    import burst_study
    return burst_study


def bars(closes):
    return {(str(i),"A"):(price,price,prev,1,0,1e8)
            for i,(prev,price) in enumerate(zip([10]+closes,closes),1)}


def test_hit_is_not_an_executable_trade(study):
    row = dict(day="0",code="A",price=10)
    future = list("12345")
    tape = bars([11,12.1,12,12,12])
    assert study.observe(row,future,tape,"jump")["hit"]
    assert study.observe(row,future,tape,"chain")["caps"]==["1","2"]
    assert not study.can_buy(row,"1",tape)
    assert study.observe(row,future[:4],tape,"chain") is None
    tape.pop(("4","A"))
    assert study.observe(row,future,tape,"chain") is None
    assert study.observe(row,future,tape,"jump")["hit"]


def test_separated_caps_are_not_a_chain(study):
    row = dict(code="A",price=10)
    tape = bars([11,10,11,11,11])
    assert not study.observe(row,list("12345"),tape,"chain")["hit"]
    assert not study.observe(row,list("12345"),tape,"jump")["hit"]
    assert study.observe(row,list("123"),bars([11,11.5,11.1]),"jump")["hit"]
    tape["2","A"] = (10,10,10.5,1,0,1e8)
    assert study.observe(row,list("12345"),tape,"chain") is None


def test_price_range_is_local_to_experiment(study):
    for price in [1,15]:
        bar = (price,price,price,1,0,1e8)
        assert not available(bar)
        assert available(bar,study.RULES.price_band)
    assert not available((15.01,15,15,1,0,1e8),study.RULES.price_band)


def test_matching_does_not_use_future_returns(study):
    a = dict(code="A",jump=.04,jump_min=.05)
    b = dict(code="B",jump=.05,jump_min=.05)
    groups = study.choose(["1","2"],{"1":[a,b],"2":[a]},"jump")
    assert groups["matched"]=={"1":[a]}
    assert groups["gate"]=={"1":[b]}
    assert groups["top"]["2"]==[a]


def test_setup_is_frozen_before_next_day(study):
    from burst_inputs import candidates
    with duckdb.connect() as db:
        db.execute("""CREATE TABLE universe AS
            SELECT k,k AS d,'A' AS c,500 cents,500 prev,100 vol,1e8 amt,'行业' sector,
                   5.1 h,4.9 l,5.0 o,true AS ok FROM range(1,23) t(k)""")
        assert list(candidates(db,{}))==["21","22"]
        db.execute("UPDATE universe SET cents=550 WHERE k=22")
        assert list(candidates(db,{}))==["21"]
        db.execute("UPDATE universe SET ok=false WHERE k=11")
        assert not candidates(db,{})


def test_burst_report_is_read_only_and_separates_outcomes(tmp_path):
    client = TestClient(create_app(tmp_path))
    url = "/api/v1/study/burst"
    assert client.get(url).json() is None
    row = dict(code="600001",price=5,sector="行业",multiple=2,r5=2,change=0,score=.1,
               threshold=.04,hit=True,day="2024-01-01",end="2024-01-08",caps=[],peak=15,
               allowed=True,closed=True)
    data = dict(revision="burst-17",end="2024-01-08",total=1,weeks=0,qualified=[],
                results=[dict.fromkeys("target key start end stress total win annual drawdown signals n hits rate allowed captured closed floor goal".split())]*32,
                current=dict(jump=[row],chain=[]),cases=dict(jump=[row],chain=[]),journals=[1])
    path = tmp_path/"burst-17.json"
    path.write_text(json.dumps(data))
    response = client.get(url).json()
    assert "journals" not in response and "hit" not in response["current"]["jump"][0]
    row["end"]="2024-01-09"
    path.write_text(json.dumps(data))
    assert client.get(url).json() is None
