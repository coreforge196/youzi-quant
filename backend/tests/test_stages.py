"""只用隔离目录和受控时钟验证分时任务，不回写用户行情。"""
import datetime as dt

from fastapi.testclient import TestClient
import pytest

from youzi_quant.main import create_app
from youzi_quant.screening import quotes
from youzi_quant.services import stages
from youzi_quant.schemas.settings import Schedule


def at(h, m):
    return dt.datetime(2026,12,17,h,m,tzinfo=quotes.CN)


@pytest.mark.parametrize("h,m,kind", [
    (9,24,None),(9,25,"auction"),(9,30,None),(14,49,None),(14,50,"tail"),
    (14,57,None),(15,4,None),(15,5,"preview"),(15,29,"preview"),(15,30,"recheck"),(18,0,None)
])
def test_windows(h,m,kind):
    assert stages.current_stage(at(h,m))==kind
    assert stages.current_stage(at(h,m)+dt.timedelta(days=2)) is None


def test_stage_lifecycle(tmp_path,monkeypatch):
    app=create_app(tmp_path)
    lab=app.state.lab
    client=TestClient(app,headers={"X-Lab":"local"})
    stamp=at(15,5)
    calls=[]
    def run(kind,start,report):
        calls.append(kind)
        if len(calls)==1:
            raise ValueError("测试行情未齐")
        plan=lab.discovery.plan()
        lab.stages.store.save(lab.discovery.scope(plan),kind,dict(day="2026-12-17",watch=[],pullbacks=[]))
        return "测试完成"
    monkeypatch.setattr(lab.stages,"run",run)
    lab.check_stages(stamp.astimezone(dt.timezone.utc))
    lab.check_stages(at(15,9))
    assert calls==["preview"]
    lab.check_stages(at(15,10))
    lab.check_stages(at(15,16))
    assert calls==["preview","preview"]
    assert not create_app(tmp_path).state.lab.stages.due(at(15,20))
    assert client.put("/api/v1/stages/recheck",json={"enabled":False}).status_code==200
    lab.check_stages(at(15,30))
    assert len(calls)==2
    assert client.put("/api/v1/stages/recheck",json={"enabled":True}).status_code==200
    lab.repo.save_schedule(Schedule(enabled=False))
    lab.check_stages(at(15,30))
    assert len(calls)==2
    lab.repo.save_schedule(Schedule(enabled=True))
    lab.check_stages(at(15,31))
    assert calls[-1]=="recheck"
    assert client.get("/api/v1/jobs?kind=preview").json()["total"]==2
    assert set(client.get("/api/v1/stages?day=2026-12-17").json()["results"])=={"preview","recheck"}
    assert not client.get("/api/v1/stages?day=2026-12-16").json()["results"]
    assert not lab.repo.latest() and not lab.paper.store.accounts()
    assert client.post("/api/v1/jobs/recheck").status_code==422


def test_price_and_time_gates(monkeypatch):
    row=[""]*38
    row[1:7]=["测试","600001","10","10","10","100"]
    row[30]="20261217153000"
    row[33:35]=["10.2","9.9"]
    row[37]="10"
    assert stages.quote_amount(row)==10
    row[37]="100000"
    assert stages.quote_amount(row)==0
    assert not stages.validated(row,10,at(15,31))
    assert stages.validated(row,10,at(15,31),closing=True)
    row[30]="20261217145959"
    assert not stages.validated(row,10,at(15,31),closing=True)
    monkeypatch.setattr(quotes,"get",lambda _:{"data":{"sh000300":{"day":[["2026-12-15"],["2026-12-16"]]}}})
    assert stages.session_days("auction",at(9,25).date())==("2026-12-16","2026-12-17")


def test_reject_partial_and_late_snapshots(tmp_path,monkeypatch):
    """模拟采集完成，核对覆盖率、时间边界及落库后不重复触发。"""
    lab=create_app(tmp_path).state.lab
    (tmp_path/"ashare_pit.duckdb").touch()
    dates=[f"2026-12-{i:02d}" for i in (3,4,7,8,9,10,11,14,15,16)]
    symbols=["600001","600002"]
    pack=dict(days=dates,bars={s:{d:[1000,1000,20000,0,100 if i<5 else 60]
                                  for i,d in enumerate(dates)} for s in symbols})
    monkeypatch.setattr(stages,"historical_pool",lambda *args:(pack,[(c,) for c in symbols],[]))
    monkeypatch.setattr(stages,"session_days",lambda *_:(dates[-1],"2026-12-17"))
    monkeypatch.setattr(lab.discovery.store,"price_windows",lambda *_:{s:[1000]*20 for s in symbols})
    monkeypatch.setattr(stages,"sleep",lambda *_:None)
    moment=at(15,5)
    class Clock(dt.datetime):
        @classmethod
        def now(cls,tz=None):
            return moment
    monkeypatch.setattr(stages.dt,"datetime",Clock)
    def raw(code):
        row=[""]*38
        row[1:7]=["测试",code,"10","10","10","100"]
        row[30]="20261217150100"
        row[33:35]=["10","9.9"]
        row[37]="10"
        return row
    data=[raw(symbols[0])]
    monkeypatch.setattr(quotes,"quote_rows",lambda *args,**kwargs:data)
    with pytest.raises(ValueError,match="85%"):
        lab.stages.run("preview",moment,lambda *_:None)
    assert not lab.stages.read(moment)["results"]
    data.append(raw(symbols[1]))
    lab.check_stages(moment)
    snap=lab.stages.read(moment)["results"]["preview"]
    assert snap["valid"]==2 and len(snap["watch"])==2
    assert not lab.stages.due(moment)
    assert not lab.repo.records()
    assert not lab.discovery.store.entry_pair(lab.discovery.scope(lab.discovery.plan()),snap["day"])
    start=moment
    moment=at(15,30)
    with pytest.raises(ValueError,match="跨时段"):
        lab.stages.run("preview",start,lambda *_:None)


def test_candidates():
    days=[str(i) for i in range(10)]
    code="600001"
    bars={d:[1000,1000,20000,0,100 if int(d)<5 else 50] for d in days}
    pack=dict(days=days,bars={code:bars})
    tick=dict(code=code,price=10,previous=10,change=0,peak=0,name="测试",outside=False,
              volume=100,amount=20000,time="15:05:00",open=10)
    watch,rows=stages.candidates("preview",pack,{code:tick},{code:[1000]*20},"10")
    assert not rows and watch[0]["trigger"]==10.01
    bars["9"]=[1100,1000,20000,0,50]
    tick.update(previous=11,price=10.78,change=-2)
    watch,rows=stages.candidates("recheck",pack,{code:tick},{},"10")
    assert rows[0]["code"]==code and not watch
    tick.update(previous=10,price=10.1,open=10.1,peak=1)
    assert stages.candidates("auction",pack,{code:tick},{},"10")[0]
    tick.update(peak=3)
    assert not stages.candidates("auction",pack,{code:tick},{},"10")[0]
