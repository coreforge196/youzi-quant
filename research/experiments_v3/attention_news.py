"""按原始收录时间核对新闻增量，回查与真正事前留样分开。"""
from datetime import datetime
import json
from pathlib import Path
from statistics import mean

from desk_replay import buy_order, settle
from speed_train import DATA
from youzi_quant.repositories import attention_pairs, flow_bars
from youzi_quant.repositories.increment import Increment
from youzi_quant.repositories.repository import Repository
from youzi_quant.services.attention_validation import Comparison, compare
from youzi_quant.services.flow_selection import quarter
from youzi_quant.services.short_portfolio import CASH


def outcome(days: list[str], quotes: dict, day: str, code: str, price: float) -> dict:
    """独立事件只在下一交易日尝试一次。未买、未结和无行情分别保留。"""
    i = days.index(day) + 1
    if i == len(days):
        return dict(code=code, state="待次日核验日线")
    if quarter(day) != quarter(days[i]):
        return dict(code=code, state="跨季跳过")
    order = dict(code=code, price=price, day=day)
    if (days[i],code) not in quotes:
        return dict(code=code, state="缺行情")
    pos = buy_order(order, quotes[days[i],code], days[i], i, round(CASH*100), False)
    if not pos:
        return dict(code=code, state="未买入")
    for j in range(i,len(days)):
        bar = quotes.get((days[j],code))
        if bar is None:
            return dict(code=code, state="缺行情")
        trade = settle(pos, days[j], j, bar, False, None)
        if trade:
            return dict(code=code, state="已结", entry=days[i], exit=days[j], net=trade["net"])
    return dict(code=code, state="持有中", entry=days[i])


def inspect_pair(pair: Comparison, days: list[str], quotes: dict) -> dict:
    """两种排序必须来自同一个时点、相同的持续活跃池。"""
    items = pair.board.items
    codes = [r.code for r in items]
    if (pair.board.at[:10] != pair.day or sorted(codes) != sorted(pair.baseline)
            or len(set(codes)) != len(codes) or not all(r.sustained for r in items)):
        raise ValueError("名单或时点不一致")
    result = dict(day=pair.day, at=pair.board.at, reports=pair.board.reports,
                  enough_history=pair.enough_history, count=len(codes),
                  matched=sum(r.article is not None for r in items),
                  changed=pair.baseline[:1] != codes[:1], moved=sum(a != b for a,b in zip(codes, pair.baseline)))
    if codes:
        prices = {r.code:r.price for r in items}
        for name, code in (("baseline", pair.baseline[0]), ("news", codes[0])):
            bar = quotes.get((pair.day,code))
            if bar is None or round(bar[1]*100) != round(prices[code]*100):
                raise ValueError("收盘价变更，停止核对")
            result[name] = outcome(days, quotes, pair.day, code, prices[code])
    return result


def summary(rows: list[dict]) -> dict:
    """同首名不能当作额外新闻贡献；样本不足不发布收益差。"""
    usable = [row for row in rows if row["enough_history"] and row["changed"]
              and row["news"]["state"] == row["baseline"]["state"] == "已结"]
    delta = [row["news"]["net"] - row["baseline"]["net"] for row in usable]
    return dict(days=len(rows), changed=sum(r["changed"] for r in rows), settled=len(delta),
                mean_delta=mean(delta) if len(delta) >= 30 else None)


def check(root: Path) -> dict:
    """当期留样不接受历史重建，行情仅取连续核验日。"""
    repo = Repository(root)
    scope = Increment(root/"ashare_pit.duckdb").active_universe()
    if not scope or scope[0] < "2026-12-18":
        raise ValueError("日线未覆盖起始观察窗口")
    prices, _ = flow_bars.read(root, "2026-12-16", scope[0])
    days = sorted(set(prices["day"].tolist()))
    historical = [compare(repo, datetime.fromisoformat(day+"T18:00:00+08:00"))
                  for day in ("2026-12-17","2026-12-18")]
    frozen = []
    for day in days:
        path = attention_pairs.path(root, day)
        if path.is_file():
            pair = Comparison.model_validate_json(path.read_bytes())
            if pair.day != day or day <= "2026-12-18":
                raise ValueError("留样日期异常")
            frozen.append(pair)
    needed = {c for p in historical + frozen for c in p.baseline[:1]}
    needed.update(r.code for p in historical + frozen for r in p.board.items[:1])
    quotes = {(str(r["day"]), str(r["code"])): (
        float(r["opening"]),float(r["close"]),float(r["prev"]),
        bool(r["trading"]),bool(r["st"]),float(r["amount"])
    ) for r in prices if r["code"] in needed}
    forward = [inspect_pair(p,days,quotes) for p in frozen]
    return dict(through=days[-1], retrospective=[inspect_pair(p,days,quotes) for p in historical],
                forward=forward, progress=summary(forward),
                missing=[d for d in days[2:] if not attention_pairs.path(root,d).is_file()])


if __name__ == "__main__":
    print(json.dumps(check(DATA), ensure_ascii=False, allow_nan=False, indent=2))
