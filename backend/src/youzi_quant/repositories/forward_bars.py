"""前瞻核验只读已发布日线，按历史信号代码取数，不按当前在市名单过滤。"""

from contextlib import closing
import json
from math import isfinite
from pathlib import Path
import sqlite3

from youzi_quant.repositories.flow_bars import trading_calendar


def _verify_sessions(db: sqlite3.Connection, after: str, through: str, days: list[str]) -> None:
    """逐日核对发布记录和采集核验单，避免跨过未登记的交易日。"""
    sessions = db.execute(
        "SELECT day,ready,audit FROM sessions WHERE day>? AND day<=? ORDER BY day",
        (after, through),
    ).fetchall()
    if [row[0] for row in sessions] != days:
        raise ValueError("已登记行情与交易日历不一致")
    for day, ready, audit in sessions:
        if ready != 1 or not audit:
            raise ValueError(f"{day} 日线未通过核验")
        info = json.loads(audit)
        if (
            not isinstance(info, dict)
            or info.get("day") != day
            or info.get("ready") is not True
            or type(info.get("expected")) is not int
            or info["expected"] <= 0
            or info.get("received") != info["expected"]
            or info.get("missing") != 0
            or info.get("conflicts") != 0
        ):
            raise ValueError(f"{day} 行情核验不完整")


def read_forward(
    root: Path, after: str, through: str, codes: set[str]
) -> tuple[list[str], dict[tuple[str, str], tuple]]:
    """读取 (after, through] 的交易日与指定证券原始元报价，缺行交给回放按持仓期判断。"""
    folder = root / "increment"
    try:
        days = trading_calendar(folder / "raw", after, through)
    except (IndexError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("交易日历格式异常") from exc
    url = (folder / "daily.sqlite").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(url, uri=True, timeout=5)) as db:
        db.execute("BEGIN")
        _verify_sessions(db, after, through, days)
        if not codes:
            return days, {}

        # 同一只读事务内按代码和日期范围走索引。用 JSON 参数避免长区间超出绑定参数上限。
        rows = db.execute(
            """
            SELECT day,symbol,opening,close,pc,trading,st,amount
            FROM prices WHERE symbol IN (SELECT value FROM json_each(?))
            AND day>? AND day<=?
            """,
            (json.dumps(sorted(codes)), after, through),
        )
        valid_days = set(days)
        bars = {}
        for day, code, opening, close, pc, trading, st, amount in rows:
            if day not in valid_days or trading not in (0, 1) or st not in (0, 1):
                raise ValueError(f"{day} 日线日期或交易状态异常")
            values = (opening, close, pc, amount)
            if not all(isinstance(v, (float, int)) and isfinite(v) and v >= 0 for v in values):
                raise ValueError(f"{day} 行情数值异常")
            if min(opening, close, pc) <= 0 or bool(trading) != (amount > 0):
                raise ValueError(f"{day} 价格或成交额与交易状态不符")
            bars[day, code] = (opening, close, pc, bool(trading), bool(st), amount)
    return days, bars
