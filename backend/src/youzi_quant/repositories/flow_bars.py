"""增量库按交易日只读取收盘评分所需的沪深主板日线。"""
from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3

import numpy as np


def trading_calendar(folder: Path, anchor: str, day: str) -> list[str]:
    """核对日历与增量库的登记日期，登记时漏掉整天也不能直接跨过。"""
    flags = {}
    for path in folder.glob("calendar-????-??-??-????-??-??.json"):
        if path.name[9:19] > day or path.name[20:30] <= anchor:
            continue
        raw = json.loads(path.read_bytes())
        idx = raw["fields"].index("calendar_date")
        kind = raw["fields"].index("is_trading_day")
        for row in raw["rows"]:
            stamp, flag = row[idx], row[kind]
            if anchor < stamp <= day:
                if flag not in ("0", "1") or flags.setdefault(stamp, flag) != flag:
                    raise ValueError("交易日历冲突")
    first, stop = date.fromisoformat(anchor), date.fromisoformat(day)
    expected = [(first + timedelta(days=i + 1)).isoformat() for i in range((stop - first).days)]
    if not expected or sorted(flags) != expected or flags[day] != "1":
        raise ValueError("交易日历缺失或当日休市，请先更新沪深日线")
    return [d for d in expected if flags[d] == "1"]


def read(root: Path, anchor: str, day: str) -> tuple[np.ndarray, dict[str, str]]:
    """整段只读事务，逐日核实已发布状态与主板记录数，拒绝跳日和缺行。"""
    folder = root / "increment"
    days = trading_calendar(folder / "raw", anchor, day)
    columns = [("day", "U10"), ("code", "U6"), ("listed", "datetime64[D]")]
    columns += [(key, "f8") for key in ("opening", "high", "low", "close", "prev", "volume", "amount")]
    columns += [("trading", "i4"), ("st", "i4")]
    path = (folder / "daily.sqlite").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(path, uri=True, timeout=5)) as db:
        db.execute("BEGIN")
        sessions = db.execute("""
            SELECT day, ready, audit FROM sessions WHERE day>? AND day<=? ORDER BY day
        """, (anchor, day)).fetchall()
        if [r[0] for r in sessions] != days:
            raise ValueError("已登记行情与交易日历不一致")
        counts = []
        for stamp, ready, audit in sessions:
            if not ready or not audit:
                raise ValueError(f"{stamp} 日线未通过核验")
            info = json.loads(audit)
            if (info["day"] != stamp or not info["ready"] or info["expected"] != info["received"]
                    or info["missing"] or info["conflicts"]):
                raise ValueError(f"{stamp} 行情核验不完整")
            counts.append(info["expected"] - info["star"] - info["growth"])
        rows = np.fromiter(db.execute("""
            SELECT day,symbol,listed,opening,high,low,close,pc,volume,amount,trading,st
            FROM prices WHERE day>? AND day<=? AND substr(symbol,1,2) IN ('00','60')
            ORDER BY day,symbol
        """, (anchor, day)), dtype=columns)
        names = dict(db.execute("""
            SELECT symbol,name FROM prices WHERE day=? AND substr(symbol,1,2) IN ('00','60')
        """, (day,)))
    actual, sizes = np.unique(rows["day"], return_counts=True)
    if actual.tolist() != days or sizes.tolist() != counts or len(names) != counts[-1]:
        raise ValueError("已核验交易日的主板日线有缺失")
    return rows, names
