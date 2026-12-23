"""只使用离线夹具验证分数、排名与时点隔离。"""
from copy import deepcopy

import pytest

from youzi_quant.services.watch_score import attach_sectors, compare_groups, rank_rows, rate


def bars():
    return [[1000, 1000, 10000, 0, 100] for _ in range(10)]


def quote():
    return dict(previous=10, price=10.2, peak=2.75, change=2, time="10:00:00")


def test_rate_parts_and_gaps():
    history = bars()
    result = rate(quote(), history)
    assert result["parts"] == {"trend": 0, "position": 12, "volume": 13.3, "liquidity": 10, "retreat": 10}
    assert result["total"] == 45.3
    assert "unavailable" in rate(quote(), history[:-1])
    history[-1][1] = 990
    assert "unavailable" in rate(quote(), history)
    history[-1] = [1010, 1000, 100000, 0, 200]
    assert "unavailable" in rate(quote(), history)
    tick = dict(quote(), previous=10.1, price=11, peak=4)
    result = rate(tick, history)
    assert result["parts"] == {"trend": 20, "position": 0, "volume": 20, "liquidity": 20, "retreat": 0}


def test_no_future_and_no_stale_scores():
    days = [f"2026-12-{d:02d}" for d in range(1, 11)]
    rows = {code: dict(current=quote(), state="active") for code in ["600002", "600001"]}
    pack = {"days": days, "bars": {code: dict(zip(days, bars())) for code in rows}}
    assert rank_rows(rows, pack, days[9]) == 2
    assert rows["600001"]["rating"]["rank"] == 1
    expected = deepcopy(rows)
    days.append("2026-12-11")
    pack["bars"]["600001"][days[-1]] = [10, 1000, 1, 0, 2]
    rank_rows(rows, pack, days[9])
    assert rows == expected
    attach_sectors(rows, {days[-1]: {"600001": ["", "未来", 1]},
                          days[9]: {"600001": ["", "原行业", 1]}}, days[9])
    assert rows["600001"]["industry"]["name"] == "原行业"
    rows["600001"]["state"] = "ended"
    assert rank_rows(rows, pack, days[9]) == 1
    assert "rating" not in rows["600001"]


def test_groups_ignore_missing_but_keep_invalidated():
    rows = {i: dict(current=quote(), rating={"rank": i}) for i in range(1, 12)}
    reference = "2026-12-17 10:00:05"
    start = compare_groups(rows, reference, None)
    assert start["top"]["total"] == 10 and start["all"]["mean"] is None
    rows[1].update(current=dict(quote(), price=10, time="10:05:00"), state="ended")
    rows[2].update(current=None)
    rows[3].update(current=dict(quote(), price=12, time="10:06:00"))
    rows[11].update(current=dict(quote(), price=10.4, time="10:04:50"), rating={"rank": 1})
    result = compare_groups(rows, "2026-12-17 10:05:10", reference)
    assert result["top"]["valid"] == 1 and result["top"]["mean"] < 0
    assert result["rest"]["up"] == 1 and result["rest"]["total"] == 1
    assert result["all"]["mean"] == pytest.approx(0)
    assert result["all"]["valid"] == 2 and result["all"]["total"] == 11
    assert compare_groups({}, reference, None) is None
    assert compare_groups(rows, "2026-12-18 10:05:10", reference)["all"]["valid"] == 0
