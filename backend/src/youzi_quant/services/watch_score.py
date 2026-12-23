"""可回看的观察排序与同日对照。只使用本轮有效快照和前一交易日已知数据。"""
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite

VERSION = "watch-v1"


def points(raw: Decimal) -> float:
    """每项独立封顶、四舍五入，总分与界面逐项相加一致。"""
    bounded = max(Decimal(0), min(Decimal(20), raw))
    return float(bounded.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def rate(tick: dict, history: list) -> dict:
    """日线价格单位为分、金额为万元，分时价格单位为元。"""
    if len(history) != 10 or any(not bar or len(bar) < 5 for bar in history):
        return {"unavailable": "缺少连续十日行情"}
    if any(not all(isfinite(bar[i]) and bar[i] > 0 for i in (0, 1, 2, 4)) for bar in history):
        return {"unavailable": "日线价量数据不完整"}
    if any(left[0] != right[1] for left, right in zip(history, history[1:])):
        return {"unavailable": "十日内昨收基准有变化，暂停比较未复权价格"}
    last = history[-1]
    if Decimal(str(tick["previous"])) * 100 != last[0]:
        return {"unavailable": "快照与日线价格基准不同"}

    ma5 = Decimal(sum(b[0] for b in history[-5:])) / 500
    ma10 = Decimal(sum(b[0] for b in history)) / 1000
    deviation = (Decimal(str(tick["price"])) / ma5 - 1) * 100
    amount = sum(Decimal(str(b[2])) for b in history[-5:]) / 50000
    volume = Decimal(str(last[4])) * 5 / sum(Decimal(str(b[4])) for b in history[-6:-1])
    retreat = Decimal(str(tick["peak"])) - Decimal(str(tick["change"]))
    parts = {
        "trend": 10 * (Decimal(last[0]) / 100 > ma5) + 10 * (ma5 > ma10),
        "position": points(20 - 4 * abs(deviation)),
        "liquidity": points(10 * amount),
        "volume": points(20 * volume / Decimal("1.5")),
        "retreat": points(20 - 20 * retreat / Decimal("1.5")),
    }
    return dict(total=round(sum(parts.values()), 1), parts=parts, ma5=float(ma5), ma10=float(ma10),
                deviation=float(deviation), amount=float(amount), volume=float(volume),
                retreat=round(float(retreat), 8))


def rank_rows(rows: dict, pack: dict, prior: str) -> int:
    """本轮重评，不能沿用上一轮失效前的分数。"""
    days = [day for day in pack["days"] if day <= prior][-10:]
    eligible = []
    for code, row in rows.items():
        row.pop("rating", None)
        if row["state"] != "active":
            continue
        daily = pack["bars"].get(code, {})
        history = [daily.get(day) for day in days] if days and days[-1] == prior else []
        rating = rate(row["current"], history)
        row["rating"] = rating
        if "total" in rating:
            eligible.append((-rating["total"], rating["retreat"], -rating["amount"], code))
    for rank, (*_, code) in enumerate(sorted(eligible), 1):
        rows[code]["rating"]["rank"] = rank
    return len(eligible)


def attach_sectors(rows: dict, pools: dict, prior: str) -> None:
    """仅展示开盘前涨停池中可核验的最近一次行业记录。"""
    for row in rows.values():
        row.pop("industry", None)
    for day in sorted(pools):
        if day > prior:
            continue
        for code, (_, sector, _) in pools[day].items():
            if code in rows and sector and sector != "暂无":
                rows[code]["industry"] = {"name": sector, "day": day}


def compare_groups(rows: dict, observed: str, reference: str | None) -> dict | None:
    """冻结首轮名单，比较同日后续快照，失效不从原组剔除。"""
    if not reference:
        for row in rows.values():
            rank = row.get("rating", {}).get("rank")
            if rank:
                row["anchor"] = {"rank": rank, "price": row["current"]["price"]}
        reference = observed
    groups = {"top": [], "rest": [], "all": []}
    for row in rows.values():
        anchor = row.get("anchor")
        if not anchor:
            continue
        tick = row["current"]
        clock = tick["time"] if tick else ""
        trading = "09:30:00" <= clock <= "11:30:00" or "13:00:00" <= clock <= "15:00:00"
        change = None
        if trading and reference[:10] == observed[:10] and reference[11:] < clock <= observed[11:]:
            change = (tick["price"] / anchor["price"] - 1) * 100
        groups["top" if anchor["rank"] <= 10 else "rest"].append(change)
        groups["all"].append(change)
    if not groups["all"]:
        return None
    result = {"reference": reference}
    for key, changes in groups.items():
        valid = [c for c in changes if c is not None]
        result[key] = dict(total=len(changes), valid=len(valid), up=sum(c > 0 for c in valid),
                           mean=sum(valid) / len(valid) if valid else None)
    return result
