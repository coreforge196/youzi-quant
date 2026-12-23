"""活跃强股的时点、公开榜去重和盘中首选边界。"""
from datetime import date,timedelta
import json

from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.repositories.increment import Increment
from youzi_quant.services.active_flow import participation, strength
from youzi_quant.services.auto_intraday import eligible


def evidence(code,day,reason="日换手率",name="测试证券营业部"):
    return dict(SECURITY_CODE=code,TRADE_DATE=day,OPERATEDEPT_CODE="1",OPERATEDEPT_NAME=name,
                EXPLANATION=reason,BUY=50000)


def test_count_public_days_without_institution_or_cumulative():
    rows = [evidence(c,"2026-01-02") for c in ("600001","600002","600003")]
    assert not participation(rows[:2])
    rows.extend([rows[0],evidence("600001","2026-01-03","连续三个交易日"),
                 evidence("600001","2026-01-04",name="机构专用"),evidence("600001","2026-01-05")])
    assert [e["day"] for e in participation(rows)["600001"]]==["2026-01-05","2026-01-02"]


def test_no_weak_fallback_or_incomplete_series():
    series = [("测试",500,500,2e8)]*20
    assert strength(series) is None
    report = dict(rows=[dict(code="600001",state="模拟触发",price=5),
                        dict(code="600002",state="模拟触发",price=6,strength=dict(active=3))])
    data = dict(minimum=100,maximum=1000,intraday_trigger="breakout",single_full=True)
    picks,_ = eligible(report,data,set())
    assert [p["code"] for p in picks]==["600002"]
    assert not eligible(report,data,{"600002"})[0]


def test_active_flow_must_have_complete_evidence(tmp_path):
    client = TestClient(create_app(tmp_path))
    days = [(date(2026,1,1)+timedelta(days=i)).isoformat() for i in range(20)]
    market = Increment(tmp_path/"ashare_pit.duckdb")
    market.prepare(days)
    folder = tmp_path/"cache"/"public-buy"
    folder.mkdir(parents=True)
    last = 5
    for i,day in enumerate(days):
        close = 5.2 if i<3 else 5.4
        bar = (day,"600001","测试","2021-01-01",last,close,last,close,last,20000000,2e8,1,0)
        market.publish(dict(day=day,ready=True),[bar],[])
        last = close
        rows = [evidence(code,day) for code in ("600001","600002","600003")]
        (folder/(day+".json")).write_text(json.dumps(rows))
    url = "/api/v1/active-flow"
    result = client.get(url).json()
    assert result["covered"]==20 and result["rows"][0]["buy_days"]==20
    assert result["rows"][0]["active"]==2
    (folder/(days[-1]+".json")).write_text("[]")
    result = client.get(url).json()
    assert result["covered"]==19 and result["rows"][0]["buy_days"] is None
