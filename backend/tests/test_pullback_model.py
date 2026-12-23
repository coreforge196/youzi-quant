"""冻结输入可用时，在隔离目录验证整条训练链路。"""
import json
from fastapi.testclient import TestClient
import pytest

from youzi_quant.config import BASELINE
from youzi_quant.main import create_app
from youzi_quant.services import pullback_model


def test_model_needs_manual_local_job(tmp_path):
    client = TestClient(create_app(tmp_path))
    assert client.get("/api/v1/study/model").json() == {"report":None,"observations":[]}
    assert client.post("/api/v1/jobs/train").status_code == 422


def test_rolling_model(tmp_path):
    if not (BASELINE/"inputs"/"signals.csv.gz").exists():
        pytest.skip("本机没有独立的基线数据")
    client = TestClient(create_app(tmp_path), headers={"X-Lab":"local"})
    assert client.post("/api/v1/jobs/train").status_code == 202
    assert client.get("/api/v1/jobs?kind=train").json()["rows"][0]["state"] == "success"
    response = client.get("/api/v1/study/model").json()
    info = response["report"]
    assert info["capital"] == 40000 and len(info["folds"]) == 3
    assert all(f["last_label"] < f["year"]+"-01-01" for f in info["folds"])
    assert "model" not in response and "trades" not in response
    artifact = json.loads((tmp_path/pullback_model.FILE).read_text("utf8"))
    assert sum(f["test"] for f in info["folds"]) == len(artifact["predictions"])
    for group, trades in zip(info["results"], artifact["trades"],strict=True):
        assert group["closed"] == sum(r["closed"] for r in group["yearly"]) == len(trades)
        assert all(t["signal"] < t["entry"] < t["exit"] and t["shares"]%100==0 for t in trades)
        if trades:
            assert group["win"] == pytest.approx(100*sum(t["profit"]>0 for t in trades)/len(trades))
        if not group["remaining"]:
            assert group["total"] == pytest.approx(sum(t["profit"] for t in trades)/400)
    record = dict(date=info["end"], picks=[dict(name="测试",code="600001",price=5,rank=4,r=-3,r5=9,amount=3,avg=2)])
    assert not pullback_model.read(tmp_path,record)["observations"]
    record["date"] = "2026-12-16"
    row = pullback_model.read(tmp_path,record)["observations"][0]
    assert row["extended"] and 0 < row["score"] < 100 and row["factor"] in info["features"]


def test_schedule_only_on_new_verified_day(tmp_path,monkeypatch):
    from datetime import datetime, timedelta, timezone
    from youzi_quant.repositories.increment import Increment

    app = create_app(tmp_path)
    lab = app.state.lab
    client = TestClient(app, headers={"X-Lab":"local"})
    moment = datetime(2026,12,17,17,tzinfo=timezone(timedelta(hours=8)))
    calls = []
    store = Increment(tmp_path/"ashare_pit.duckdb")
    days = ["2026-09-28","2026-09-29","2026-09-30"]
    store.prepare(days)
    for d in (days[0],days[2]):
        store.publish(dict(day=d,ready=True),[],[])
    def train(root,report):
        verified = store.verified_days(pullback_model.CUTOFF)
        calls.append(verified)
        (root/pullback_model.FILE).write_text("{}",encoding="utf8")
        return "完成",verified[-1]
    monkeypatch.setattr(pullback_model,"train",train)
    lab.check_training(moment)
    assert not calls
    assert client.put("/api/v1/study/model/schedule",json={"enabled":True}).json()["enabled"]
    lab.check_training(moment.replace(hour=10))
    assert not calls
    lab.check_training(moment)
    lab.check_training(moment)
    assert calls==[days[:1]]
    store.publish(dict(day=days[1],ready=True),[],[])
    lab.check_training(moment)
    assert calls==[days[:1],days]
    assert client.get("/api/v1/status").json()["training"]["processed"]==days[-1]
    assert client.get("/api/v1/jobs?kind=train").json()["rows"][0]["origin"]=="scheduled"


def test_automatic_training_failure_backoff(tmp_path,monkeypatch):
    from datetime import datetime,timedelta,timezone
    lab = create_app(tmp_path).state.lab
    moment = datetime(2026,12,17,18,tzinfo=timezone(timedelta(hours=8)))
    lab.repo.configure_training(True)
    def fail(*args):
        raise ValueError("测试训练中断")
    monkeypatch.setattr(pullback_model,"train",fail)
    lab.check_training(moment)
    lab.check_training(moment+timedelta(minutes=59))
    assert len(lab.repo.status()["jobs"])==1
    assert lab.repo.training_settings()["processed"] is None
    lab.check_training(moment+timedelta(hours=1))
    assert len(lab.repo.status()["jobs"])==2


def test_rolling_increment_rejects_ineligible_rows():
    from youzi_quant.services.model_samples import eligible
    days = [f"2026-12-{n:02d}" for n in range(1,12)]
    series = {d:[500,500,20000] for d in days}
    series[days[-3]] = [550,500,20000]
    series[days[-2]] = [555,550,20000]
    series[days[-1]] = [540,555,20000]
    assert eligible(days,series,"600001","2020-01-01")["price"]==5.4
    assert not eligible(days,series,"600001","2026-11-01")
    series.pop(days[-5])
    assert not eligible(days,series,"600001","2020-01-01")
