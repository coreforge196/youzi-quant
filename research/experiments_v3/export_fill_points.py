"""复现实验 82，导出近期单仓回测的独立事件，供个股图按日截取。"""
import hashlib
import json
from pathlib import Path

from desk_replay import replay_desk
from period_sector import reproduce
from speed_train import DATA


def export(root: Path) -> str:
    """核对完整实验后导出，买入事件不附带未来退出信息。"""
    report, tape, plans, _ = reproduce(root)
    reference = json.loads(Path(__file__).with_name("period_sector_82.json").read_bytes())
    if json.loads(json.dumps(report, allow_nan=False)) != reference:
        raise ValueError("实验 82 未复现")
    days = [d for d in tape.raw["days"].tolist() if d >= "2024"]
    plan = plans["fill"]
    result = replay_desk(days, plan, tape, record_actions=True)
    events = chart_events(days, plan, tape, result)
    blob = json.dumps(dict(days=days, events=events), ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode()
    target = root / "fill-trades-82.json"
    with target.open("xb") as out:
        out.write(blob)
    return hashlib.sha256(blob).hexdigest()


def chart_events(days: list[str], plan: dict, tape, result: dict) -> list[dict]:
    """按事件发生日导出，不在买入当日暴露未来的卖出决定。"""
    exits = {trade["exit"]: trade for trade in result["trades"]}
    events = []
    for i, row in enumerate(result["ledger"]):
        day = row["day"]
        if row["bought"]:
            order = plan[days[i - 1]][0]
            code = order["code"]
            events.append(dict(day=day, code=code, kind="buy", price=tape.get((day, code))[0],
                               signal=order["day"], reason="次日开盘符合限价"))
        if row["sold"]:
            trade = exits[day]
            code = trade["code"]
            price = tape.get((day, code))[0 if trade["at_open"] else 1]
            reason = trade["reason"] + ("延后" if trade["deferred"] else "")
            events.append(dict(day=day, code=code, kind="sell", price=price, entry=trade["entry"],
                               trigger=trade["trigger"], net=trade["net"], reason=reason + ("开盘退出" if trade["at_open"] else "收盘退出")))
        if plan.get(day):
            order = plan[day][0]
            events.append(dict(day=day, code=order["code"], kind="signal", price=order["price"],
                               reason="收盘入选首名"))
    return events


if __name__ == "__main__":
    print(export(DATA))
