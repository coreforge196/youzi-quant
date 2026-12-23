"""以临时账户和固定行情验证事前信号时界、低吸门槛及只读行为。"""
from contextlib import closing
import datetime as dt
import json
import sqlite3

from fastapi.testclient import TestClient
import pytest

from youzi_quant.main import create_app
from youzi_quant.screening import quotes
from youzi_quant.services import fill_strategy, flow_score, forward_review as review
from youzi_quant.services.flow_score import DIGESTS


@pytest.fixture(autouse=True)
def original_version(monkeypatch):
    """保留旧版信号时点与历史指纹测试。"""
    monkeypatch.setattr(fill_strategy, "START", "2027-01-01")


URL = "/api/v1/flow/forward"
DAYS = ["2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24", "2026-12-25",
        "2026-12-28", "2026-12-29"]


def record(day=DAYS[0], stamp=None, breadth=.75, price=4., digest=DIGESTS["2026Q4"]):
    result = dict(day=day, model="flow", quarter="2026Q4", eligible=1, breadth=breadth,
                  trained_through="2026-09-30", pick=dict(code="600001", price=price, score=.2, growth=.1))
    return dict(day=day, created=stamp or day+"T19:00:00+08:00", model_digest=digest, result=json.dumps(result))


def quotes_by_day(opening):
    bars = {(day, "600001"): (4., 4., 4., True, False, 1e7) for day in DAYS}
    bars[DAYS[1], "600001"] = (opening, 4., 4., True, False, 1e7)
    return bars


@pytest.mark.parametrize(("breadth", "opening", "primary", "candidate"), [
    (.70, 3.99, 1, 0), (.71, 4., 1, 0), (.71, 3.99, 1, 1), (.71, 4.04, 0, 0),
])
def test_two_independent_accounts_no_success_inference_from_future_prices(breadth, opening, primary, candidate):
    snapshots = review.recorded([record(breadth=breadth)], DAYS[-1])
    result = review.compare(DAYS, quotes_by_day(opening), snapshots)
    assert (result.days, result.covered, result.missing) == (6, 1, 5)
    assert result.flow.closed == primary and result.discount.closed == candidate
    assert result.discount.signals == int(breadth > .7)
    assert (result.discount.total is not None) == bool(candidate)
    assert (result.flow.win is not None) == bool(primary)
    pending = review.compare(DAYS[:2], quotes_by_day(opening), snapshots)
    assert pending.flow.win is None and pending.flow.remaining == primary


def test_only_valid_snapshots_frozen_before_next_session_can_enter():
    rows = [record(day="2026-12-18"), record(stamp=DAYS[1]+"T09:15:00+08:00"),
            record(day=DAYS[1], digest="未知版本"), record(day=DAYS[2], stamp=DAYS[2]+"T10:00:00+08:00"),
            record(day=DAYS[3], stamp=DAYS[4]+"T01:14:59+00:00"), record(day=DAYS[-1])]
    snapshots = review.recorded(rows, DAYS[-1])
    assert "2026-12-18" not in snapshots and DAYS[-1] not in snapshots
    state = review.compare(DAYS, quotes_by_day(3.99), snapshots)
    assert (state.days, state.covered, state.late, state.invalid, state.missing) == (6, 1, 1, 2, 2)
    assert state.flow.bought == 1 and state.flow.remaining == 1


@pytest.mark.parametrize(("written", "late"), [("01:14:59", 0), ("01:15:00", 1)])
def test_freeze_uses_locked_insert_instant_not_request_time(tmp_path, monkeypatch, written, late):
    """评分开始时间相同，写入锁后的实际时间决定是否迟到，跨时区也按北京时间核对。"""
    flow = create_app(tmp_path).state.lab.flow
    market = flow.desk.store.market
    day = DAYS[0]
    market.prepare([day])
    bar = (day, "600001", "测试甲", "2010-01-01", 4., 4.05, 3.98, 4., 4., 20000, 80000., 1, 0)
    market.publish(dict(day=day, ready=True), [bar], [])
    source = record()
    answer = dict(json.loads(source["result"]), candidates=1, reason="测试首名")
    monkeypatch.setattr(flow, "_inputs", lambda stamp: (stamp, source["model_digest"]))
    monkeypatch.setattr(flow_score, "score", lambda *_: answer)
    request = dt.datetime.fromisoformat(DAYS[1] + "T09:14:58+08:00")

    def clock():
        # 第二个连接不能再拿写锁，证明等待写锁之前没有读取时钟。
        with closing(sqlite3.connect(tmp_path / "lab.sqlite", timeout=0)) as other:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                other.execute("BEGIN IMMEDIATE")
        return dt.datetime.fromisoformat(f"{DAYS[1]}T{written}+00:00")

    flow.history.clock = clock
    result = flow.latest(request)
    assert result["ready"] and result["created"] == f"{DAYS[1]}T09:{written[3:]}+08:00"
    snapshots = review.recorded(flow.history.snapshots(), DAYS[-1])
    outcome = review.compare(DAYS, quotes_by_day(3.99), snapshots)
    assert outcome.late == late and outcome.covered == 1 - late
    assert outcome.flow.bought == outcome.discount.bought == 1 - late


def test_missing_holding_bar_fails_closed_and_charge_never_created(tmp_path, monkeypatch):
    flow = create_app(tmp_path).state.lab.flow
    row = record()
    flow.history.clock = lambda: dt.datetime.fromisoformat(row["created"])
    flow.history.freeze(json.loads(row["result"]), row["model_digest"])
    before = [dict(r) for r in flow.history.snapshots()]
    bars = quotes_by_day(3.99)
    monkeypatch.setattr(flow.desk.store.market, "status", lambda: [dict(day=d, ready=True) for d in DAYS])
    monkeypatch.setattr(review, "read_forward", lambda *args: (DAYS, bars))
    moment = dt.datetime(2026, 12, 29, 19, tzinfo=quotes.CN)
    assert review.forward_review(flow, moment).flow.closed == 1
    del bars[DAYS[3], "600001"]
    result = review.forward_review(flow, moment)
    assert result.state == "blocked" and result.flow is None and result.discount is None
    assert [dict(r) for r in flow.history.snapshots()] == before


def test_empty_review_api_is_read_only(tmp_path):
    client = TestClient(create_app(tmp_path))
    result = client.get(URL)
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
    assert result.json()["state"] == "waiting" and result.json()["discount"] is None
    assert client.app.state.lab.flow.history.snapshots() == []


def test_forward_replays_frozen_signal_and_real_storage_without_rewriting(tmp_path):
    """在独立目录走完快照、增量、交易日历和持仓估值，核对样本不足时的展示。"""
    flow = create_app(tmp_path).state.lab.flow
    market = flow.desk.store.market
    folder = market.folder / "raw"
    folder.mkdir(parents=True, exist_ok=True)
    calendar = {"fields": ["calendar_date", "is_trading_day"],
                "rows": [[f"2026-12-{i}", str(int(f"2026-12-{i}" in DAYS))] for i in range(19, 30)]}
    (folder / "calendar-2026-12-19-2026-12-29.json").write_text(json.dumps(calendar), encoding="utf-8")
    market.prepare(DAYS)
    for day in DAYS:
        bar = (day, "600001", "测试甲", "2010-01-01", 3.99 if day == DAYS[1] else 4., 4.05, 3.98,
               4., 4., 20000, 80000., 1, 0)
        market.publish(dict(day=day, ready=True, expected=1, received=1, missing=0, conflicts=0), [bar], [])
    row = record()
    flow.history.clock = lambda: dt.datetime.fromisoformat(row["created"])
    flow.history.freeze(json.loads(row["result"]), row["model_digest"])
    before = market.path.read_bytes()
    time = dt.datetime(2026, 12, 29, 17, tzinfo=quotes.CN)
    start = review.forward_review(flow, time)
    assert start.through == DAYS[-2] and start.flow.remaining == 1 and start.flow.win is None
    result = review.forward_review(flow, time.replace(hour=19))
    assert result.state == "ready" and result.covered == 1 and result.missing == 5
    assert result.flow.closed == result.discount.closed == 1
    assert result.discount.total > result.flow.total > 0
    assert len(flow.history.snapshots()) == 1
    assert market.path.read_bytes() == before
