"""实验 14 的首触边界、窗口时点、试仓反馈和整段训练保护。"""
from datetime import date, timedelta

import duckdb
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def ema(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"research/experiments_v3"))
    import ema_study
    return ema_study


def candles():
    rows = [(str(i),5.,5.,4.9,5.1,100,1e8,None) for i in range(60)]
    rows.extend([("60",5.4,5,5,5.4,200,2e8,None),
                 ("61",5.3,5.4,5.2,5.4,150,1e8,None),
                 ("62",5.2,5.3,5.05,5.3,90,1e8,None)])
    return rows


def test_first_touch_frozen_and_failed_touch_not_replaced(ema):
    rows = candles()
    hit = ema.first_touch("600001",2.,rows)
    assert hit["day"]=="62" and hit["start"]=="60" and hit["features"][3]==2
    assert ema.first_touch("600001",2.,rows+[None])==hit
    assert not ema.first_touch("600001",2.,rows[:-1])
    rows[61] = ("61",4.9,5.4,4.8,5.4,150,1e8,None)
    rows[62] = ("62",5.,4.9,4.8,5.2,90,1e8,None)
    assert ema.first_touch("600001",2.,rows) is None


def test_gap_and_inconsistent_references_block_signal(ema):
    rows = candles()
    rows[5] = None
    assert ema.first_touch("600001",2.,rows) is None
    rows[5] = ("5",5.,4.,4.9,5.1,100,1e8,None)
    assert ema.first_touch("600001",2.,rows) is None


def test_next_quarter_ignores_same_day_exit(ema,monkeypatch):
    import rebound
    samples = [("2023-12-29",[0.],1.)]*119+[("2024-01-01",[0.],1.)]
    monkeypatch.setattr(rebound,"labels",lambda *args,**kwargs:samples)
    days = ["2024-01-02"]
    folds = ema.forecast(days,{days[0]:[{}]},{},{},{},vector=ema.features)
    assert folds[0]["train"]==119 and folds[0]["last_label"]=="2023-12-29"


def test_sizing_requires_prior_confirmed_exits(ema):
    days = [(date(2024,1,1)+timedelta(days=i)).isoformat() for i in range(14)]
    pool = [dict(code=c) for c in ("A","B","C")]
    orders = dict.fromkeys(days,pool)
    realized = [(days[10],(d,"A"),1.) for d in days[:10]]
    realized.append((days[12],(days[11],"B"),-12.))
    selected = ema.probe(days,orders,realized)
    assert selected[days[10]]==pool[:1]
    assert selected[days[11]]==selected[days[12]]==pool
    assert selected[days[13]]==pool[:1]
    assert ema.probe(days[11:],orders,realized)[days[11]]==pool[:1]
    with pytest.raises(ValueError):
        ema.probe(days,orders,[(days[0],(days[0],"A"),1.)])


def test_sql_does_not_require_future_bars(ema):
    rows = candles()
    with duckdb.connect() as db:
        db.execute("""
            CREATE TABLE universe(k INT, d VARCHAR, c VARCHAR, p DOUBLE, pc DOUBLE, l DOUBLE,
                h DOUBLE, vol DOUBLE, amt DOUBLE, sector VARCHAR, cents INT, prev INT, ok BOOLEAN)
        """)
        db.executemany("INSERT INTO universe VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",[
            (i+1,day,"600001",p,pc,lo,hi,vol,amt,sector,round(p*100),round(pc*100),True)
            for i,(day,p,pc,lo,hi,vol,amt,sector) in enumerate(rows)])
        hits = ema.pools_at_close(db)
        assert list(hits)==["62"] and hits["62"][0]["features"][2]==2
        db.execute("UPDATE universe SET ok=false WHERE k=25")
        assert not ema.pools_at_close(db)


def test_separate_archive_returns_metrics_only(tmp_path):
    import json
    from youzi_quant.services.pullback_model import ema_summary

    row = dict(key="joint",strategy="联合",stress=False,start="2024",end="2026",
               closed=1,win=100,total=1,annual=.5,drawdown=-1,fees=10,daily=dict(floor=1,goal=0))
    payload = dict(revision="ema-14",end="2026",total=90,folds=[dict(last_label="2023",start="2024")],
                   results=[row]*24,market=dict(weeks=[]),journals=[[1]],predictions=[[1]])
    path = tmp_path/"ema-14.json"
    path.write_text(json.dumps(payload))
    assert ema_summary(tmp_path,"2025") is None
    summary = ema_summary(tmp_path,"2026")
    assert "journals" not in summary and "predictions" not in summary
    assert summary["results"][0]["floor"] == 1
    payload["folds"][0]["last_label"] = "2024"
    path.write_text(json.dumps(payload))
    assert ema_summary(tmp_path,"2026") is None
