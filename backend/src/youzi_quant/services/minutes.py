"""只读分时价量。使用同一时点的累计手数比较，不推算缺失分钟。"""
import datetime as dt
from math import isfinite

from youzi_quant.screening import quotes


def series(rows: list[str], stop: str) -> list[dict]:
    result = []
    previous = 0
    last = ""
    for raw in rows:
        stamp, price, volume, *_ = raw.split()
        if not ("0930" <= stamp <= "1130" or "1300" <= stamp <= "1500") or stamp > stop:
            continue
        minute = dt.datetime.strptime(stamp, "%H%M")
        value = float(price)
        total = int(volume)
        if len(stamp) != 4 or last >= stamp or not isfinite(value) or value <= 0 or total < previous:
            raise ValueError("分时价格、时间顺序或累计量异常")
        preceding = (minute - dt.timedelta(minutes=1)).strftime("%H%M")
        adjacent = last == preceding or (last == "1130" and stamp in ("1300", "1301"))
        volume = total-previous if adjacent or stamp == "0930" else None
        result.append(dict(time=stamp, price=value, total=total, volume=volume))
        previous = total
        last = stamp
    return result


def compare(records: list[dict], day: str, stop: str, previous: float) -> dict:
    sessions = {dt.datetime.strptime(r["date"], "%Y%m%d").date().isoformat():r for r in records}
    if day not in sessions or len(sessions) != len(records):
        raise ValueError("当前日期不在分时覆盖范围")
    if float(sessions[day]["prec"]) != previous:
        raise ValueError("分时昨收与快照不一致")
    points = series(sessions[day]["data"], stop)
    if not points:
        raise ValueError("暂无可核验分时点")
    at = points[-1]["time"]
    volumes = []
    for other in sorted((d for d in sessions if d < day), reverse=True)[:4]:
        past = series(sessions[other]["data"], at)
        if past and past[-1]["time"] == at and past[-1]["total"] > 0:
            volumes.append(past[-1]["total"])
    ratio = points[-1]["total"] * len(volumes)/sum(volumes) if len(volumes) >= 2 else None
    return dict(day=day, points=points, ratio=ratio, count=len(volumes), previous=previous)


def read_minutes(code: str, day: str, row: dict) -> dict:
    symbol = ("sh" if code.startswith("6") else "sz") + code
    tick = row["current"] or row["initial"]
    stamp = dt.datetime.strptime(tick["time"], "%H:%M:%S")
    # 盘中排除报价所属尚未完成的一分钟，午休和收市保留最后一点。
    if stamp.strftime("%H%M") not in ("1130", "1500"):
        stamp -= dt.timedelta(minutes=1)
    try:
        packet = quotes.get("https://web.ifzq.gtimg.cn/appstock/app/day/query?code="+symbol)
        source = packet["data"][symbol]
        if source["qt"][symbol][2] != code:
            raise ValueError("代码不匹配")
        return compare(source["data"], day, stamp.strftime("%H%M"), tick["previous"])
    except (KeyError, IndexError, AttributeError, TypeError, RuntimeError, ValueError) as exc:
        raise ValueError("分时数据缺失、已超出来源覆盖期或核验未通过") from exc
