"""只读采集源的成交股数与当日换手率，按日期及未复权价格对齐。"""

import json
import math
from pathlib import Path

from youzi_quant.repositories.increment import Increment


def readings(root: Path, day: str) -> dict[str, tuple[int, float, float]]:
    """返回收盘价（分）、成交股数、换手百分点。换手缺失不补零。"""
    path = Increment(root / "ashare_pit.duckdb").folder / "raw" / f"bars-{day}.json"
    data = json.loads(path.read_bytes())
    fields = data["fields"]
    columns = [
        fields.index(name)
        for name in (
            "date",
            "code",
            "close",
            "volume",
            "turn",
            "adjustflag",
            "tradestatus",
        )
    ]
    result = {}
    for row in data["rows"]:
        stamp, symbol, price, volume, turn, flag, trading = (row[i] for i in columns)
        if stamp != day or flag != "3":
            raise ValueError("换手数据日期或复权状态异常")
        if trading != "1":
            continue
        code = symbol[3:]
        pct = float(turn) if turn else math.nan
        record = (round(float(price) * 100), float(volume), pct)
        if code in result and result[code] != record:
            raise ValueError("同日换手数据冲突")
        result[code] = record
    return result
