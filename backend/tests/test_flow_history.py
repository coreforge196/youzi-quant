"""量价历史只读本地首次冻结的记录，不补算历史、不混入其他策略。"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.services import fill_strategy, flow_score


HISTORY = "/api/v1/flow/history"
DIGEST = flow_score.DIGESTS["2026Q4"]


def test_chart_only_reads_active_fill_version(tmp_path):
    """个股图不能把旧量价版本的首名或空仓当成补位模型。"""
    flow = create_app(tmp_path).state.lab.flow
    flow.history.clock = lambda: dt.datetime.fromisoformat("2026-12-18T18:00:00+08:00")
    row = dict(day="2026-12-18", quarter="2026Q4", model="flow", pick=None, reason="旧空仓")
    flow.history.freeze(row, DIGEST)
    assert flow.records(fill_only=True) == []
    digest = fill_strategy.DIGESTS["2026Q4"]
    flow.history.freeze(dict(row, day="2026-12-17"), digest)
    flow.history.freeze(dict(row, reason="新空仓"), digest)
    assert [r.reason for r in flow.records(fill_only=True)] == ["新空仓"]


def test_history_is_read_only_and_preserves_first_empty_and_pick(tmp_path, monkeypatch):
    """即使缺少行情和季度模型包，也能查看已留存的首名与空仓。"""
    app = create_app(tmp_path)
    client = TestClient(app)
    service = app.state.lab.flow
    monkeypatch.setattr(service, "latest", lambda *args: pytest.fail("历史接口不能重新打分"))
    assert client.get(HISTORY).json() == []

    pick = dict(code="600001", name="测试主板", price=4.25, score=.03, growth=.5, reason="量价第一")
    selected = dict(model="flow", quarter="2026Q4", day="2026-12-16", pick=pick, reason=pick["reason"])
    empty = dict(selected, day="2026-12-18", pick=None, reason="市场条件未通过")
    first = "2026-12-16T18:02:00+08:00"
    later = "2026-12-18T19:07:00+08:00"
    service.history.clock = lambda: dt.datetime.fromisoformat(first)
    service.history.freeze(selected, DIGEST)
    service.history.clock = lambda: dt.datetime.fromisoformat(later)
    service.history.freeze(selected, DIGEST)
    service.history.freeze(empty, DIGEST)

    original = [tuple(row) for row in service.history.snapshots()]
    response = client.get(HISTORY)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == [
        dict(day="2026-12-18", created=later, strategy="量价择强", code=None, name=None, price=None, reason="市场条件未通过"),
        dict(day="2026-12-16", created=first, strategy="量价择强", code="600001", name="测试主板", price=4.25, reason="量价第一"),
    ]
    assert [tuple(row) for row in service.history.snapshots()] == original


def test_database_clock_is_beijing_time_and_naive_override_is_rejected(tmp_path):
    """只检查库内时间格式和落库结果，不依赖运行测试的日期。"""
    history = create_app(tmp_path).state.lab.flow.history
    empty = dict(day="2026-12-18", quarter="2026Q4", model="flow", pick=None, reason="空仓")
    history.clock = lambda: dt.datetime(2026, 12, 18, 19)
    with pytest.raises(ValueError, match="时区"):
        history.freeze(empty, DIGEST)
    assert history.snapshots() == []
    history.clock = None
    created = history.freeze(empty, DIGEST)["created"]
    assert dt.datetime.fromisoformat(created).utcoffset() == dt.timedelta(hours=8)
    assert history.snapshots()[0]["created"] == created


def test_history_uses_only_approved_quarter_digest_and_model(tmp_path):
    """日期、模型和登记指纹须同时匹配，不用别的快照替补缺失日期。"""
    app = create_app(tmp_path)
    history = app.state.lab.flow.history
    frozen = dict(day="2026-12-16", quarter="2026Q4", model="flow", pick=None, reason="空仓")
    history.clock = lambda: dt.datetime.fromisoformat("2026-12-16T18:00:00+08:00")
    history.freeze(dict(frozen, reason="同日其他版本"), "unknown")
    history.freeze(frozen, DIGEST)
    history.freeze(dict(frozen, day="2026-12-15", model="custom"), DIGEST)
    history.freeze(dict(frozen, day="2026-12-14", quarter="2026Q3"), DIGEST)
    history.freeze(dict(frozen, day="2026-09-24"), DIGEST)
    history.freeze(dict(frozen, day="2026-12-11"), "unknown")
    history.freeze(dict(frozen, day="2026-12-10", pick={"code": "600001"}), DIGEST)
    rows = TestClient(app).get(HISTORY).json()
    assert [(row["day"], row["reason"]) for row in rows] == [("2026-12-16", "空仓")]
