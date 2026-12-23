"""按日期只读行业分类，禁止用当前成分回填历史。"""
from datetime import date
from functools import lru_cache
from pathlib import Path
import logging

import duckdb

from youzi_quant.repositories.increment import Increment


@lru_cache(maxsize=8)
def _industry_snapshot(path: Path, day: date, version: int) -> tuple[str | None, dict[str, str]]:
    with duckdb.connect(str(path), read_only=True, config={"enable_external_access": False, "threads": 3}) as db:
        rows = db.execute("""
            SELECT s.symbol, i.snap_date, i.industry
            FROM industry i JOIN security_master s USING(security_id)
            WHERE i.snap_date=(SELECT max(snap_date) FROM industry WHERE snap_date<=?)
              AND i.industry<>'' AND left(s.symbol,2) IN ('00','60')
              AND s.list_date<=i.snap_date AND (s.delist_date IS NULL OR s.delist_date>i.snap_date)
        """, [day]).fetchall()
    return (str(rows[0][1]) if rows else None, {code: sector for code, _, sector in rows})


def industries(root: Path, day: date) -> tuple[str | None, dict[str, str]]:
    """缺少行业表时保留原策略，行业对照留空。"""
    market = root / "ashare_pit.duckdb"
    if not market.is_file():
        return None, {}
    try:
        return _industry_snapshot(market, day, market.stat().st_mtime_ns)
    except (duckdb.Error, OSError):
        logging.warning("未能读取行业快照，跳过行业对照")
        return None, {}


def close_changes(root: Path, day: date) -> tuple[str | None, dict[str, float]]:
    """收盘对照只统计可交易、非风险警示且有昨收的沪深主板股票。"""
    store = Increment(root / "ashare_pit.duckdb")
    days, _ = store.window(day, 1)
    if not days:
        return None, {}
    with store.connect() as db:
        rows = db.execute("""
            SELECT symbol, (1.0*close/pc-1)*100 FROM prices
            WHERE day=? AND close>0 AND pc>0 AND volume>0 AND trading=1 AND st=0
              AND substr(symbol,1,2) IN ('00','60')
        """, (days[0],)).fetchall()
    return days[0], dict(rows)
