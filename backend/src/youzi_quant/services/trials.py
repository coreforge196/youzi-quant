"""独立虚拟组合。每个采样日重置资金，不写入用户模拟账户。"""
from copy import deepcopy
from datetime import datetime

from youzi_quant.services.paper import PaperDesk, fee


def seconds(clock: str) -> int:
    """午休不计入委托有效时间。"""
    time = datetime.strptime(clock, "%H:%M:%S")
    value = time.hour*3600 + time.minute*60 + time.second
    return min(value, 41400) + max(0, value-46800)


def begin(rows: dict, shapes: list, observed: str, plan) -> dict | None:
    ranked = sorted((row for row in rows.values() if row.get("rating", {}).get("rank")),
                    key=lambda row: row["rating"]["rank"])
    if not ranked:
        return None
    base = {s["code"] for s in shapes if s["state"] in ("临近压力", "缩量整理", "突破观察")}
    choices = {
        "观察分前三": ranked[:3],
        "缩量筛选": [r for r in ranked if r["code"] in base][:3],
        "代码对照": sorted(ranked, key=lambda r: r["code"])[:3],
    }
    groups = []
    for name, chosen in choices.items():
        orders = []
        for row in chosen:
            tick = row["current"]
            cents = round(tick["price"]*100)
            closed = observed[11:] >= "15:00:00"
            orders.append(dict(code=row["code"], name=tick["name"], signal=cents, volume=tick["volume"],
                               previous=round(tick["previous"]*100),
                               limit=min(plan.max_fen, cents*101//100), mark=cents, shares=100,
                               state="未成交" if closed else "待验证",
                               reason="当日已收市" if closed else "等待后续交易时段增量报价"))
        groups.append(dict(name=name, cash=plan.capital*100, orders=orders))
    return dict(start=observed, capital=plan.capital*100, groups=groups)


def advance(trial: dict, observed: str, rows: dict) -> dict:
    """只使用比委托时间晚、可核验且累计量增加的第一份交易时段报价。"""
    result = deepcopy(trial)
    if observed[:10] != trial["start"][:10]:
        raise ValueError("模拟组不能跨日补单")
    start = trial["start"][11:]
    for group in result["groups"]:
        for order in group["orders"]:
            row = rows.get(order["code"])
            tick = row and row["current"]
            clock = tick["time"] if tick else ""
            trading = "09:30:00" <= clock <= "11:30:00" or "13:00:00" <= clock <= "15:00:00"
            fresh = trading and start < clock <= observed[11:] and tick["volume"] > order["volume"]
            if order["state"] == "持仓":
                if fresh and clock > order["quote_time"]:
                    order.update(mark=round(tick["price"]*100), quote_time=clock)
                continue
            if order["state"] != "待验证":
                continue
            if observed[11:] > "15:00:00" or seconds(observed[11:])-seconds(start) > 600:
                order.update(state="未成交", reason="超时或收市，未取得合格快照")
                continue
            if not fresh:
                continue
            mark = round(tick["price"]*100)
            price = mark+1
            amount = price*order["shares"]
            cost = fee(amount, "buy")
            order.update(quote_time=clock)
            if row["state"] != "active":
                order.update(state="未成交", reason="下轮观察条件失效")
            elif price > order["limit"] or price >= (round(tick["previous"]*100)*11+5)//10:
                order.update(state="未成交", reason="含滑点价格超过限价或触及估算涨停")
            elif amount+cost > group["cash"]:
                order.update(state="未成交", reason="含费用可用资金不足")
            else:
                group["cash"] -= amount+cost
                order.update(state="持仓", reason="增量快照模拟买入", entry=price, buy_fee=cost,
                             entry_time=clock, mark=mark)
    return result


def performance(trials: list[dict], store, now: str) -> list[dict]:
    """各日资金重置。仅已退出订单统计胜率，整体回报仅计有成交且全部退出的日期。"""
    totals = {}
    for trial in trials:
        snapshot = report(trial, store, now)
        for group in snapshot["groups"]:
            item = totals.setdefault(group["name"], dict(name=group["name"], days=0, empty=0, orders=0,
                                     filled=0, closed=0, wins=0, gains=[], losses=[], returns=[]))
            orders = group["orders"]
            item["days"] += 1
            item["empty"] += int(not orders)
            item["orders"] += len(orders)
            item["filled"] += group["filled"]
            if group["filled"] and all(o["state"] in ("未成交", "已退出") for o in orders):
                item["returns"].append(group["change"])
            for order in orders:
                if order["state"] != "已退出":
                    continue
                item["closed"] += 1
                if order["pnl"] > 0:
                    item["wins"] += 1
                    item["gains"].append(order["pnl"])
                elif order["pnl"] < 0:
                    item["losses"].append(-order["pnl"])
    for item in totals.values():
        gains, losses, changes = item.pop("gains"), item.pop("losses"), item.pop("returns")
        item.update(win_rate=100*item["wins"]/item["closed"] if item["closed"] else None,
                    payoff=(sum(gains)/len(gains))/(sum(losses)/len(losses)) if gains and losses else None,
                    completed=len(changes), mean=sum(changes)/len(changes) if changes else None)
    return list(totals.values())


def settle(order: dict, day: str, store) -> None:
    """日线退出独立于盘中状态。不可核验时保留原状态并说明原因。"""
    try:
        bar = store.bar(day, order["code"])
        if bar["adjusted"] or not bar["close"] or bar["pc"] != order["previous"]:
            order["reason"] = "价格基准变化，退出待核实"
            return
        order.update(mark=bar["close"], mark_day=day)
        while following := store.following(day):
            bar = store.bar(following, order["code"])
            if bar["adjusted"] or bar["pc"] != order["mark"] or not bar["close"]:
                order["reason"] = "价格基准变化，退出待核实"
                return
            reason = PaperDesk.rejection({"side": "sell", "limit": 1}, bar, {})
            price = bar["opening"]-1 if bar["opening"] else 0
            if not reason and price > (bar["pc"]*9+5)//10:
                amount = price * order["shares"]
                cost = fee(amount, "sell")
                order.update(state="已退出", reason="后续开盘模拟退出", exit_day=following,
                             exit=price, sell_fee=cost, proceeds=amount-cost)
                return
            order.setdefault("delays", []).append(dict(day=following, reason=reason or "滑点触及估算跌停"))
            order.update(mark=bar["close"], mark_day=following, reason="开盘受限，退出顺延")
            day = following
        if not order.get("delays"):
            order["reason"] = "等待下一交易日核验"
    except LookupError:
        order["reason"] = "缺少已核验日线，暂按最近快照或已核验收盘估值"


def report(trial: dict | None, store, now: str, *, replay: bool = False) -> dict | None:
    if not trial:
        return None
    result = deepcopy(trial)
    result['replay'] = replay
    day = result["start"][:10]
    expired = now[:10] > day or now[11:] >= "15:00:00" or seconds(now[11:])-seconds(result["start"][11:]) > 600
    for group in result["groups"]:
        equity = group["cash"]
        costs = 0
        for order in group["orders"]:
            if order["state"] == "待验证" and expired:
                order.update(state="未成交", reason="有效期内未采到后续成交证据")
            if order["state"] != "持仓":
                continue
            if not replay:
                if now[:10] == day and now[11:] < "15:00:00":
                    order["reason"] = "按盘中快照估值，等待日线"
                else:
                    settle(order, day, store)
            value = order.get("proceeds", order["mark"]*order["shares"])
            equity += value
            costs += order["buy_fee"] + order.get("sell_fee", 0)
            order["pnl"] = value - order["entry"]*order["shares"] - order["buy_fee"]
            if "proceeds" in order:
                group["cash"] += value
        group.update(equity=equity, fees=costs, change=(equity/result["capital"]-1)*100,
                     filled=sum("entry" in o for o in group["orders"]))
    return result
