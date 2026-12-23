"""活跃度、板块、近期消息分层，模拟持仓不参与。"""
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pytest

from youzi_quant.services import attention
from youzi_quant.services.news_analysis import group_news
from youzi_quant.services.wave_preview import Snapshot


def report(title, channel="财经"):
    return dict(title=title, link="https://example.org/story", channel=channel,
                published="2026-12-21T09:00:00+08:00", first_seen="2026-12-21T09:30:00+08:00")


def news(*rows):
    return attention.headline("600001", "测试港", "水上运输业", group_news(list(rows)))


def test_news_scope_and_risk():
    assert news(report("某市首个水运项目落地")) is None
    assert news(report("其他公司：全国港口项目落地", "公司公告")) is None
    assert news(report("全国港口行业吞吐量增长")).scope == "行业"
    assert news(report("测试港预计中标")).cue == "未确认"
    assert news(report("测试港未获批准")).cue == "未确认"
    assert news(report("测试港获批"), report("测试港澄清传闻")).cue == "风险待核"
    assert news(report("测试港获批"), report("600001：减持风险")).scope == "个股"


@pytest.mark.parametrize(("market","sector","title","grade"), [
    (.51,.60,"测试港项目获批","多项共振"),
    (.50,.60,"测试港项目获批","板块走强"),
    (.61,.60,"测试港项目获批","个股活跃"),
    (.55,.60,"测试港拟中标","板块走强"),
    (.55,.60,"全国港口行业下滑","个股活跃"),
    (.55,.60,"测试港减持","风险待核"),
    (.55,None,"测试港项目获批","个股活跃"),
])
def test_grades(market, sector, title, grade):
    result = attention.evaluate(dict(failed=[], amount5=2), 3, 1, .55, market, sector, news(report(title)))
    assert result[:2] == (True, grade)


def test_no_single_spike():
    ok, grade, why = attention.evaluate(dict(failed=[], amount5=3), 1, 1, .8, .6, .9, None)
    assert not ok and grade == "活跃不足" and "过亿" in why


def test_new_pool_and_originals(monkeypatch, tmp_path):
    at = datetime.fromisoformat("2026-12-21T11:00:00+08:00")
    def events(start, end):
        assert start == "2026-12-18T11:00:00+08:00" and end == at.isoformat()
        return [report("测试港中标")], None

    codes = np.array(["600001", "600002", "600003", "600004", "600005", "600006", "600007"])
    close = np.full((20,7), 500)
    close[5:, :3] = 520
    close[-5:, :3] = np.arange(540,545)[:,None]
    close[-1,3:5] += 1
    amount = np.full_like(close, 200_000_000)
    amount[[5,15], :3] *= 2
    bars = dict(close=close, prev=np.vstack([close[0],close[:-1]]), amount=amount, valid=close>0)
    names = dict(zip(codes, ["测试港","测试二","测试三","测试四","测试五","测试六","测试七"]))
    source = Snapshot(bars, codes, np.ones(7,dtype=int), names, [], codes[:3], np.empty(0), .55)
    monkeypatch.setattr(attention, "industries", lambda *_:("2026-09-24", {}))
    repo = SimpleNamespace(root=tmp_path, events=events)
    board = attention.screen(repo, "2026-12-18", at, source, set(codes)-{"600003"}, {"600006"})
    assert [(r.code,r.grade) for r in board.items] == [
        ("600001","多项共振"),("600002","板块走强"),("600006","活跃不足")]
    assert board.items[0].public_buy_days is None
    assert board.items[0].article.first_seen.endswith("09:30:00+08:00")
    assert board.reports == 1
