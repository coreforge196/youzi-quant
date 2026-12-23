"""行业热度与选股归档分离，所有外部行情使用离线夹具。"""

import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from youzi_quant.main import create_app
from youzi_quant.repositories.repository import Repository
from youzi_quant.screening import quotes
from youzi_quant.services import sector_heat

URL = "/api/v1/sectors/latest"
DAYS = [
    "2026-12-15",
    "2026-12-16",
    "2026-12-17",
    "2026-12-18",
    "2026-12-21",
    "2026-12-22",
]
NOW = datetime(2026, 12, 22, 10, 0, tzinfo=quotes.CN)


@pytest.fixture
def clock(monkeypatch):
    class Clock(datetime):
        moment = NOW

        @classmethod
        def now(cls, tz=None):
            return cls.moment

    monkeypatch.setattr(sector_heat, "datetime", Clock)
    return Clock


def fake_pool(day, *, confirm_day):
    return {"600001": ["样本", "电力", 500 + DAYS.index(day)]}


def test_refresh_without_archive_and_daily_rollover(tmp_path, monkeypatch, clock):
    days = DAYS[:-1]
    clock.moment -= timedelta(days=1)
    calls = []

    def pool(day, *, confirm_day):
        calls.append((day, confirm_day))
        return fake_pool(day, confirm_day=confirm_day)

    monkeypatch.setattr(quotes, "index_sessions", lambda: days)
    monkeypatch.setattr(quotes, "pool", pool)
    client = TestClient(create_app(tmp_path))
    first = client.get(URL).json()
    assert first["days"] == DAYS[:-1] and first["source"] == "intraday"
    assert first["rows"] == [{"sector": "电力", "stocks": 1, "hits": 5, "days": 5}]
    assert first["latest"][0]["hits"] == 1
    assert client.get(URL).json() == first and len(calls) == 5
    assert client.post(URL).status_code == 422
    assert client.post(URL, headers={"X-Lab": "local"}).status_code == 200
    assert calls[5:] == [(DAYS[-2], True)]
    clock.moment = NOW
    days.append(DAYS[-1])
    second = client.get(URL).json()
    assert second["days"] == DAYS[1:]
    assert sorted(calls[6:]) == [(DAYS[-2], False), (DAYS[-1], True)]
    repo = Repository(tmp_path)
    assert repo.latest() is None
    assert set(repo.heat_snapshot()["pools"]) == set(DAYS[1:])
    assert sector_heat.SectorHeat(repo).report() == second


def test_archive_fallback_stays_separate_and_failed_refresh_is_atomic(
    tmp_path, monkeypatch, clock
):
    repo = Repository(tmp_path)
    batch = "a" * 32
    pools = {d: fake_pool(d, confirm_day=False) for d in DAYS[:-1]}
    with repo.db() as db:
        db.execute(
            "INSERT INTO batches VALUES(?,?,?,?,?)",
            (batch, DAYS[-1], "stamp", json.dumps({"pools": pools}), "{}"),
        )
    monkeypatch.setattr(quotes, "index_sessions", lambda: DAYS)
    monkeypatch.setattr(
        quotes, "pool", lambda *_args, **_kw: (_ for _ in ()).throw(RuntimeError())
    )
    service = sector_heat.SectorHeat(repo)
    failed = service.report()
    assert (
        failed["days"] == DAYS[:-1]
        and failed["source"] == "archive"
        and failed["warning"]
    )
    monkeypatch.setattr(quotes, "pool", fake_pool)
    current = service.report()
    assert current["days"] == DAYS[1:] and not current["warning"]
    cached = repo.heat_snapshot()
    clock.moment += timedelta(minutes=2)
    monkeypatch.setattr(service.market, "verified_closes", lambda _day: {"600001": 999})
    assert service.report()["warning"]
    assert repo.heat_snapshot() == cached
    monkeypatch.setattr(quotes, "index_sessions", lambda: DAYS[:-1])
    assert service.report()["warning"]
    assert repo.heat_snapshot() == cached
    assert json.loads(repo.latest()["meta"])["pools"] == pools


def test_quote_date_and_empty_pool(monkeypatch):
    raw = {"pool": [], "tc": 0, "qdate": 20261221}
    monkeypatch.setattr(quotes, "get", lambda _: {"rc": 0, "data": raw})
    with pytest.raises(ValueError, match="日期"):
        quotes.pool(DAYS[-1], confirm_day=True)
    raw["qdate"] = 20261222
    assert quotes.pool(DAYS[-1], confirm_day=True) == {}
    with pytest.raises(ValueError, match="不完整"):
        quotes.pool(DAYS[-1])


def test_force_refresh_across_close():
    before = NOW.replace(hour=15, minute=4, second=50)
    cache = {"updated": before.isoformat()}
    assert sector_heat.SectorHeat._fresh(cache, before)
    assert not sector_heat.SectorHeat._fresh(cache, before + timedelta(seconds=12))
