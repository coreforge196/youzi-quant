"""只用隔离库和合成夹具验证信号冻结、撮合、费用与账户隔离。"""
from datetime import datetime
import json

from fastapi.testclient import TestClient
import pytest

from youzi_quant.main import create_app
from youzi_quant.screening.quotes import CN
from youzi_quant.services.model_paper import ModelPaper
from youzi_quant.services.model_strategies import PLANS, SHORT_PLANS, STRATEGIES
from youzi_quant.services.pullback_model import REVISION

DATES = ["2026-12-14","2026-12-15","2026-12-16","2026-12-17"]
CODE = "600001"


def moment(day):
    return datetime.fromisoformat(day+"T19:00:00").replace(tzinfo=CN)


def publish(paper, day, *, picks=True, price=5., risk=0, opening=5., prev=5.):
    paper.book.market.prepare([day])
    bar = (day,CODE,"样本","2000-01-01",opening,max(price,opening),min(price,opening),price,
           prev,10000,50000,1,risk)
    paper.book.market.publish(dict(day=day, ready=True), [bar], [])
    row = dict(day=day,code=CODE,price=price,risk=3.)
    report = dict(data_end=day, created=moment(day).isoformat(), full=dict(rotation=dict(candidates=[row])))
    orders = {key:{day:[CODE] if picks else []} for key in STRATEGIES}
    paper.file.write_text(json.dumps(dict(revision=REVISION,report=report,rotation_evidence=dict(orders=orders))))


def test_paper_schedule_and_personal_isolation(tmp_path):
    client = TestClient(create_app(tmp_path))
    url = "/api/v1/model-paper"
    assert client.get(url).json()["accounts"] == []
    assert client.put(url+"/schedule",json={"enabled":True}).status_code==422
    before = client.get("/api/v1/paper").json()
    response = client.put(url+"/schedule",headers={"X-Lab":"local"},json={"enabled":True})
    assert response.json()["enabled"]
    data = client.get(url).json()
    assert len(data["accounts"]) == len(STRATEGIES) == len(PLANS)+len(SHORT_PLANS)
    assert all(a["balance"]==40000 and not a["pending"] and a["win"] is None for a in data["accounts"])
    assert client.get("/api/v1/paper").json()==before
    assert client.get("/api/v1/jobs?kind=model_paper").json()["rows"][0]["state"]=="success"


def test_successful_training_settles_and_logs(tmp_path,monkeypatch):
    from youzi_quant.services import lab as service
    from youzi_quant.services import pullback_model
    desk = create_app(tmp_path).state.lab
    day = DATES[0]
    desk.model_paper.book.configure(True, day+" 17:00:00")
    publish(desk.model_paper,day)
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment(day)
    monkeypatch.setattr(service.dt,"datetime",Clock)
    monkeypatch.setattr(pullback_model,"train",lambda root,report:("测试训练",day))
    job = desk.repo.start("train",day+" 18:30:00")
    assert desk.lock.acquire(blocking=False)
    desk.execute(job,"train")
    assert desk.repo.training_settings()["processed"] == day
    assert len(desk.model_paper.book.orders()[day]) == len(STRATEGIES)
    assert desk.model_paper.read()["accounts"][0]["pending"][0]["code"]==CODE


def test_post_activation_orders_are_frozen_and_settle_after_pause(tmp_path):
    paper = ModelPaper(tmp_path)
    paper.book.configure(True, DATES[0]+" 17:00:00")
    publish(paper,DATES[0])
    paper.sync(moment(DATES[0]))
    first = paper.read()
    assert all(a["pending"][0]["shares"]==1200 and a["balance"]==40000 for a in first["accounts"])
    assert "不重复" in paper.sync(moment(DATES[0]))
    assert paper.read()==first
    publish(paper,DATES[1],price=4.8)
    paper.sync(moment(DATES[1]))
    positions = {a["key"]:a["positions"][0] for a in paper.read()["accounts"]}
    assert positions["technical"]["reason"]=="止损"
    assert positions["shape_fixed"]["reason"] is None
    paper.book.configure(False,DATES[1]+" 20:00:00")
    publish(paper,DATES[2],price=4.95,opening=4.85,prev=4.8)
    paper.sync(moment(DATES[2]))
    latest = ModelPaper(tmp_path).read()
    assert all(not a["pending"] for a in latest["accounts"])
    accounts = {a["key"]:a for a in latest["accounts"]}
    actual = accounts["technical"]
    assert actual["trades"][0]["reason"]=="止损" and actual["win"]==0
    assert actual["balance"]==pytest.approx(40000+1200*(4.85*.9987-5*1.0008))
    assert accounts["shape_fixed"]["positions"] and not accounts["shape_fixed"]["trades"]


def test_no_late_or_unverified_signals(tmp_path):
    paper = ModelPaper(tmp_path)
    publish(paper,DATES[0])
    paper.book.configure(True,DATES[1]+" 12:00:00")
    assert "不补买" in paper.sync(moment(DATES[1]))
    publish(paper,DATES[1])
    paper.sync(moment(DATES[2]))
    assert all(not r["pending"] for r in paper.read()["accounts"])
    publish(paper,DATES[2],risk=1)
    with pytest.raises(ValueError,match="核验行情"):
        paper.sync(moment(DATES[2]))
    assert paper.read()["day"]==DATES[1]


def test_limit_and_unobserved_days_do_not_create_phantom_trades(tmp_path):
    paper = ModelPaper(tmp_path)
    paper.book.configure(True,DATES[0]+" 12:00:00")
    publish(paper,DATES[0])
    paper.sync(moment(DATES[0]))
    publish(paper,DATES[1],opening=5.15)
    publish(paper,DATES[2],picks=False)
    paper.sync(moment(DATES[2]))
    assert all(a["balance"]==40000 and a["skipped"]==1 and not a["positions"] for a in paper.read()["accounts"])


def test_technical_features_and_joint_screen(monkeypatch):
    from youzi_quant.config import ROOT
    monkeypatch.syspath_prepend(str(ROOT/"research/experiments_v3"))
    import technical_training as tech
    from rolling_rotation import classify
    import math

    row = dict(sector=None,score=None,price=5.,change=0.,amount=1,ratio=.7,pressure=5,support=4.8,
               distance=0,swing=1,indicators=None)
    assert all(math.isnan(v) for v in tech.expanded(row,[])[-8:])
    row["indicators"]=dict(k=61,d=55,j=73,j_delta=2,dif=.1,dea=.08,macd=.04,macd_delta=.01)
    assert tech.expanded(row,[])[-8:]==pytest.approx([61,55,73,2,2,1.6,.8,.2])
    assert len(tech.VARIANTS["technical"])==22
    rows = [dict(direction=a,daily_model=b) for a,b in ((.5,2),(.6,.5),(.65,.8),(.55,.9))]
    picks = classify(rows,[rows[0],rows[3],rows[2]])
    assert picks["joint"]==[rows[3],rows[2]]
    assert picks["joint_matched"]==[rows[0],rows[3]]
    assert picks["direction"]==[rows[2],rows[1],rows[3]]
