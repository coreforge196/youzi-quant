"""新闻与可选研判接口使用离线样本，测试不访问模型或正式库。"""
from datetime import datetime, timedelta
from email.utils import format_datetime
from types import SimpleNamespace

from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.services import briefing, events


def test_agenda_uses_explicit_future_dates(monkeypatch):
    monkeypatch.setattr(events, "CALENDAR", [])
    rows = [dict(title=f"机器人大会将于12月{day}日召开", topics=["机器人"], published="2026-12-10", link=str(day))
            for day in (5, 17, 31, 32)]
    assert [r["date"] for r in events.agenda(rows, datetime(2026, 12, 16))] == ["2026-12-17"]


def test_feed_filter_and_cache(tmp_path, monkeypatch):
    moment = datetime.now(events.CN)
    def item(link, date):
        return f"<item><title>机器人展</title><pubDate>{format_datetime(date)}</pubDate><link>{link}</link></item>"

    url = "https://www.chinanews.com.cn/cj/test.shtml"
    raw = ("<rss><channel>" + item(url, moment) + item("javascript:alert(1)", moment) +
           item(url, moment + timedelta(days=1)) + "</channel></rss>").encode()
    rows = events.parse_feed(raw, "财经", moment)
    assert len(rows) == 1 and rows[0][0] == url
    client = TestClient(create_app(tmp_path))
    assert client.post("/api/v1/events").status_code == 422
    monkeypatch.setattr(events, "fetch", lambda *_: rows)
    updated = client.post("/api/v1/events", headers={"X-Lab": "local"}).json()
    assert len(updated["rows"]) == 1
    assert updated["rows"][0]["topics"] == ["机器人"]
    monkeypatch.setattr(events, "fetch", lambda *_: [])
    cached = client.post("/api/v1/events", headers={"X-Lab": "local"}).json()
    assert cached["failures"] and cached["rows"] == updated["rows"]


def test_optional_ai(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    monkeypatch.setattr(briefing, "ENV", env)
    monkeypatch.setattr(events, "CALENDAR", [])
    app = create_app(tmp_path)
    client = TestClient(app, headers={"X-Lab": "local"})
    endpoint = "/api/v1/briefing"
    assert not client.get(endpoint).json()["configured"]
    assert client.post(endpoint).status_code == 409
    env.write_text("OPENAI_API_KEY=offline-test-only\nOPENAI_MODEL=test-model\n", encoding="utf8")
    assert client.get(endpoint).json() == {"configured": True, "model": "test-model", "reasoning_effort": None}
    with env.open("a", encoding="utf8") as stream:
        stream.write("OPENAI_REASONING_EFFORT=high\n")
    assert client.get(endpoint).json()["reasoning_effort"] == "high"
    time = datetime.now(events.CN).isoformat()
    link = "https://www.chinanews.com.cn/cj/test.shtml"
    app.state.lab.repo.save_events([(link,"机器人","财经",time,time)])
    class FakeClient:
        def __init__(self, **kwargs):
            assert kwargs["api_key"] == "offline-test-only"
            self.responses = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def parse(self, **kwargs):
            assert not kwargs["store"]
            assert kwargs["reasoning"] == {"effort": "high"}
            assert "机器人" in kwargs["input"] and "offline-test-only" not in kwargs["input"]
            idea = briefing.Idea(source=0, topic="机器人", rationale="测试", confirm="确认", avoid="排除")
            payload = briefing.Brief(ideas=[idea, idea.model_copy(update={"source":5}),
                                             idea.model_copy(update={"topic":"未知主题"})])
            return SimpleNamespace(status="completed", output_parsed=payload)
    monkeypatch.setattr(briefing, "OpenAI", FakeClient)
    data = client.post(endpoint).json()
    assert data["reasoning_effort"] == "high"
    assert data["ideas"][0]["published"] == time
    assert data["ideas"][0]["first_seen"] == time
    assert len(data["ideas"]) == 1 and data["ideas"][0]["link"] == link
    def broken(**kwargs):
        raise RuntimeError(kwargs["api_key"])
    monkeypatch.setattr(briefing, "OpenAI", broken)
    result = client.post(endpoint)
    assert result.status_code == 502 and "offline-test-only" not in result.text
    env.write_text("OPENAI_API_KEY=offline-test-only\nOPENAI_REASONING_EFFORT=unsafe-value\n", encoding="utf8")
    for result in (client.get(endpoint), client.post(endpoint)):
        assert result.status_code == 409
        assert "unsafe-value" not in result.text and "offline-test-only" not in result.text


def test_topic_evidence_and_merge():
    from youzi_quant.services.news_analysis import classify, group_news
    assert not classify(dict(title="最高法发布跨境洗钱犯罪案例"))["topics"]
    assert not classify(dict(title="银行推出 MAIL 服务"))["topics"]
    auto = classify(dict(title="拟禁中国汽车输美"))
    assert auto["topics"] == ["汽车产业"] and auto["tone"] == "风险提示"
    assert auto["status"] == "计划或预期"
    assert classify(dict(title="行业关注", excerpt="核电板块"))["matches"] == {"核能": "核电"}
    articles = [dict(title=t, published="2026-12-17", channel="国内") for t in [
        "中国官方发布新国标赋予机器人数字身份", "《机器人产品标识码》国家标准正式发布",
        "机器人将有数字身份！《机器人产品标识码》国标正式发布", "澄清机器人产品标识码国家标准发布传闻"]]
    groups = group_news(articles + [dict(articles[0], published="2026-12-16")])
    assert [g["reports"] for g in groups] == [3, 1, 1]
    assert groups[1]["status"] == "传闻或澄清"


def test_public_sources_and_dates():
    import json
    from youzi_quant.services.news_sources import parse_exchange, parse_paper
    moment = datetime(2026, 1, 1, 12, tzinfo=events.CN)
    raw = """<li><div class="tt"><a href="/article/detail/123.html">标题</a></div>
             <div class="text ellipsis-2"><a>机器人摘要</a></div><span>12-31 23:50</span></li>""".encode()
    rows = parse_paper(raw, "产经", moment, moment)
    assert rows[0][3].startswith("2025-12-31") and rows[0][5] == "机器人摘要"
    assert not parse_paper(raw.replace(b"12-31 23:50", b"12:01"), "产经", moment, moment)
    path = "/disc/disk03/finalpage/2026-01-01/abc-123.PDF"
    item = dict(title="公告", attachPath=path, publishTime="2026-01-01 11:00:00")
    payload = json.dumps(dict(data=[item, dict(item, attachPath="//example.com/test.pdf"),
                                    dict(item, publishTime="2026-01-01 13:00:00")])).encode()
    rows = parse_exchange(payload, "公司公告", moment)
    assert len(rows) == 1 and rows[0][0] == "https://disc.static.szse.cn/download" + path
    assert events.agenda([dict(title="芯片大会将于1月2日召开", published="2025-12-25",
                               topics=["芯片"], link="a")], moment)[0]["date"] == "2026-01-02"


def test_news_schedule_and_partial_failure(tmp_path, monkeypatch):
    app = create_app(tmp_path)
    lab = app.state.lab
    client = TestClient(app, headers={"X-Lab": "local"})
    assert not lab.events.due()
    assert client.put("/api/v1/events/schedule", json={"enabled": True}).json()["enabled"]
    assert lab.events.due()
    def fetch(channel, moment):
        if channel == "财经":
            raise OSError("不可回显的内部错误")
        return [(channel, "芯片", channel, moment.isoformat(), moment.isoformat(), "测试摘要")]
    monkeypatch.setattr(events, "fetch", fetch)
    lab.events.check()
    lab.events.check()
    data = client.get("/api/v1/events").json()
    assert data["failures"] == ["财经"] and data["raw_count"] == len(events.FEEDS)-1
    assert data["rows"][0]["excerpt"] == "测试摘要"
    assert not lab.events.due()
    jobs = client.get("/api/v1/jobs?kind=news").json()
    assert jobs["total"] == 1 and "不可回显" not in str(jobs)
    assert lab.repo.news_enabled()
    assert client.put("/api/v1/events/schedule", json={"enabled": False}).json() == {"enabled": False}


def test_excerpts_not_visible_before_collection(tmp_path):
    repo = create_app(tmp_path).state.lab.repo
    first = "2026-12-15T12:00:00+08:00"
    later = "2026-12-16T12:00:00+08:00"
    row = ("a", "标题", "财经", first)
    repo.save_events([(*row, first)])
    repo.save_events([(*row, later, "机器人")])
    assert repo.events(first, first)[0][0]["excerpt"] is None
    latest = repo.events(first, later)[0][0]
    assert latest["first_seen"] == first and latest["excerpt_seen"] == later
