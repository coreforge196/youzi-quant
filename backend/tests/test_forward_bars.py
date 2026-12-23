"""用临时增量库核对前瞻取数的日历、证券范围和只读性。"""

import json
from pathlib import Path
import sqlite3

import pytest

from youzi_quant.repositories.forward_bars import read_forward
from youzi_quant.repositories.increment import Increment


AFTER = "2026-12-17"
DAYS = ["2026-12-18", "2026-12-21"]
THROUGH = DAYS[-1]


@pytest.fixture
def store(tmp_path: Path) -> Increment:
    db = Increment(tmp_path / "ashare_pit.duckdb")
    folder = db.folder / "raw"
    folder.mkdir(parents=True)
    calendar = {
        "fields": ["calendar_date", "is_trading_day"],
        "rows": [[DAYS[0], "1"], ["2026-12-19", "0"], ["2026-12-20", "0"], [THROUGH, "1"]],
    }
    (folder / "calendar-2026-12-18-2026-12-21.json").write_text(json.dumps(calendar), encoding="utf8")
    # 两端登记的未完成交易日不能影响本窗口。
    db.prepare([AFTER, *DAYS, "2026-12-22"])
    for day in DAYS:
        rows = [(day, "600001", "甲", "2012-01-01", 4.11, 4.2, 4., 4.12, 4.08, 900, 3690.5, 1, 0)]
        if day == DAYS[0]:
            rows.append((day, "000001", "乙", "2012-01-01", 3., 3., 3., 3., 3., 0, 0., 0, 1))
        audit = dict(day=day, ready=True, expected=len(rows), received=len(rows), missing=0, conflicts=0)
        db.publish(audit, rows, [])
    return db


def test_only_requested_history_in_yuan_and_no_survivor_filter(tmp_path, store):
    before = store.path.read_bytes()
    days, bars = read_forward(tmp_path, AFTER, THROUGH, {"600001", "000001"})
    assert days == DAYS
    assert set(bars) == {(DAYS[0], "600001"), (DAYS[0], "000001"), (THROUGH, "600001")}
    assert bars[THROUGH, "600001"] == (4.11, 4.12, 4.08, True, False, 3690.5)
    historical = bars[DAYS[0], "000001"]
    assert historical[3] is False and historical[4] is True and historical[5] == 0.
    assert read_forward(tmp_path, AFTER, THROUGH, {"000001"}) == (DAYS, {(DAYS[0], "000001"): historical})
    assert read_forward(tmp_path, AFTER, THROUGH, set()) == (DAYS, {})
    assert store.path.read_bytes() == before


@pytest.mark.parametrize("statement", [
    "DELETE FROM sessions WHERE day='2026-12-18'",
    "INSERT INTO sessions(day) VALUES ('2026-12-19')",
    "UPDATE sessions SET ready=0 WHERE day='2026-12-18'",
    "UPDATE sessions SET audit=json_set(audit,'$.received',0) WHERE day='2026-12-18'",
    "UPDATE sessions SET audit=json_set(audit,'$.conflicts',1) WHERE day='2026-12-21'",
    "UPDATE sessions SET audit='{}' WHERE day='2026-12-21'",
])
def test_empty_codes_still_require_exact_sessions_and_audits(tmp_path, store, statement):
    with store.connect() as db:
        db.execute(statement)
    with pytest.raises(ValueError, match="核验|日历"):
        read_forward(tmp_path, AFTER, THROUGH, set())


def test_calendar_conflict_and_absent_database_cannot_create_files(tmp_path, store):
    raw = store.folder / "raw"
    conflict = raw / "calendar-2026-12-18-2026-12-18.json"
    conflict.write_text(json.dumps(dict(fields=["calendar_date", "is_trading_day"], rows=[[DAYS[0], "0"]])),
                        encoding="utf8")
    with pytest.raises(ValueError, match="日历冲突"):
        read_forward(tmp_path, AFTER, THROUGH, set())
    conflict.write_text(json.dumps(dict(fields=["calendar_date", "is_trading_day"], rows=[[DAYS[0]]])),
                        encoding="utf8")
    with pytest.raises(ValueError, match="日历格式"):
        read_forward(tmp_path, AFTER, THROUGH, set())
    conflict.unlink()
    store.path.unlink()
    with pytest.raises(sqlite3.OperationalError):
        read_forward(tmp_path, AFTER, THROUGH, set())
    assert not store.path.exists()


@pytest.mark.parametrize("statement", [
    "UPDATE prices SET st=2 WHERE symbol='000001'",
    "UPDATE prices SET pc=0 WHERE symbol='000001'",
    "UPDATE prices SET amount=1 WHERE symbol='000001'",
    "UPDATE prices SET amount=NULL WHERE symbol='000001'",
])
def test_invalid_status_on_unrequested_security_does_not_block(tmp_path, store, statement):
    with store.connect() as db:
        db.execute(statement)
    assert len(read_forward(tmp_path, AFTER, THROUGH, {"600001"})[1]) == 2
    with pytest.raises(ValueError, match="交易状态|行情数值"):
        read_forward(tmp_path, AFTER, THROUGH, {"000001"})
