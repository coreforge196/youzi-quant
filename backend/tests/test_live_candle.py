"""独立临时日 K 测试，所有报价均为接口夹具。"""
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.services import live_candle as live

PRIOR = date(2026,12,17)
NOW = datetime(2026,12,18,10,30,tzinfo=live.quotes.CN)


@pytest.fixture
def quote(monkeypatch):
    row = [""]*38
    row[1:7] = ["样本","600001","5.2","5","5.1","1000"]
    row[30] = "20261218102900"
    row[33:35] = ["5.3","4.9"]
    row[37] = "51"
    monkeypatch.setattr(live,"sessions",lambda day:("2026-12-17","2026-12-18"))
    monkeypatch.setattr(live.quotes,"quote_rows",lambda *args,**kwargs:[row])
    monkeypatch.setattr(live.Increment,"chart",lambda *args:[(PRIOR,5.)])
    monkeypatch.setattr(live.Increment,"window",lambda *args:(["2026-12-17"],False))
    return row


def test_snapshot_and_prepared_session(quote,tmp_path,monkeypatch):
    monkeypatch.setattr(live.Increment,"window",lambda self,day,n: (["2026-12-17"] if day==PRIOR else [], False))
    result = live.candle(tmp_path,"600001",PRIOR,NOW)
    assert result["bar"] == ["2026-12-18",5.2,5.1,5.3,4.9,1000,51]
    assert result["change"]==4 and result["time"]=="10:29:00"
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("index,value",[(30,"20261217150000"),(30,"20261218102659"),(4,"4.95"),
                                        (2,"600002"),(33,"5.1"),(6,"0"),(37,"5100")])
def test_reject_wrong_quote(quote,tmp_path,index,value):
    quote[index]=value
    assert live.candle(tmp_path,"600001",PRIOR,NOW)==dict(state="unavailable")


def test_history_gap_and_verified_day(quote,tmp_path,monkeypatch):
    assert live.candle(tmp_path,"600001",date(2026,12,16),NOW)["state"]=="history"
    monkeypatch.setattr(live,"sessions",lambda day:("2026-12-16","2026-12-18"))
    assert live.candle(tmp_path,"600001",PRIOR,NOW)["state"]=="gap"
    monkeypatch.setattr(live.Increment,"window",lambda *args:(["2026-12-18"],False))
    assert live.candle(tmp_path,"600001",PRIOR,NOW)["state"]=="verified"
    assert live.candle(tmp_path,"600001",NOW.date(),NOW)["state"]=="closed"
    assert TestClient(create_app(tmp_path)).get("/api/v1/live-candle/999999/2026-12-17").status_code==422
