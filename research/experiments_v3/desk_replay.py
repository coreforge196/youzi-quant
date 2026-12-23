"""实验 55。以日线代理个人模拟成交，仅供冻结信号回放与独立标签研究。"""
from collections.abc import Callable
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from anticipate import Tape
from flow_drawdown import COMPARISON, DATA, END, INPUT_HASH, PARENT_LEDGER, WINDOWS, equal, frozen
from regime_audit import monthly
from speed_train import RULES
from youzi_quant.services.auto_intraday import full_shares
from youzi_quant.services.flow_selection import quarter
from youzi_quant.services.paper import fee
from youzi_quant.services.short_portfolio import (
    CASH, MissingExitError, available, check_exit, replay, statistics,
)

ExitSignal = Callable[[str, str, str], bool]
CloseReview = Callable[[dict, str, int], None]
# 参数只含信号日及截至当晚的净值、历史峰值（分）和已平仓连亏次数。
EntrySwitch = Callable[[str, int, int, int], list[dict] | None]


def charge(amount: int, buy: bool, stress: bool) -> int:
    """沿用个人模拟盘整分舍入，压力测试单边费率再加千分之一。"""
    if stress:
        return (amount * (18 if buy else 23) + 5000) // 10000
    return fee(amount, "buy" if buy else "sell")


def shares_at_cap(cash: int, cap: int, stress: bool) -> int:
    """按已知限价预留费用。金额、限价都以分计。"""
    qty = full_shares(cash, cap)
    if stress:
        while qty and qty * cap + charge(qty * cap, True, True) > cash:
            qty -= 100
    return qty


def buy_order(order: dict, bar: tuple | None, day: str, i: int, cash: int, stress: bool) -> dict | None:
    """只检验开盘和已知下单边界，买入时不读取当天收盘和最高价。"""
    ref = round(order["price"] * 100)
    cap = min(1000, ref * 101 // 100 - 1)
    if not 100 <= ref <= 1000 or not available(bar, (100, 1000)):
        return None
    price = round(bar[0] * 100)
    if round(bar[2] * 100) != ref or price > cap:
        return None
    qty = shares_at_cap(cash, cap, stress)
    if not qty:
        return None
    amount = price * qty
    cost = charge(amount, True, stress)
    return dict(code=order["code"], qty=qty, entry=day, signal=order["day"], entered=i,
                due=i + 5, paid=amount + cost, fee=cost, value=amount, entry_value=amount,
                risk=order.get("risk", 3), peak=1., deferred=False, stress=stress)


def settle(pos: dict, day: str, i: int, bar: tuple, stress: bool, exit_signal: ExitSignal | None,
           exit_rule: CloseReview | None = None) -> dict | None:
    """已触发退出优先于到期退出。卖价被阻断时锁定至后续开盘。"""
    opening, close, prev, trading, risk, amount = bar
    at_open = bool(pos.get("trigger") or pos["deferred"])
    selling = at_open or i >= pos["due"]
    if not trading:
        if selling:
            pos["deferred"] = True
        return None
    if min(opening, close, prev, amount) <= 0:
        raise ValueError("持仓价格或成交额异常")
    if selling:
        reference = round(prev * 100)
        step = 5 if risk else 10
        floor = (reference * (100 - step) + 50) // 100
        upper = (reference * (100 + step) + 50) // 100
        quote = opening if at_open else close
        if floor < round(quote * 100) < upper:
            gross = math.floor(pos["value"] * quote / prev + .5)
            cost = charge(gross, False, stress)
            profit = gross - cost - pos["paid"]
            return dict(signal=pos["signal"], entry=pos["entry"], exit=day, code=pos["code"],
                        net=100 * profit / pos["paid"], profit=profit / 100, shares=pos["qty"],
                        reason=pos.get("reason", "到期"), at_open=at_open, trigger=pos.get("trigger"),
                        held=i - pos["entered"], extended=pos["due"] > pos["entered"] + 5,
                        deferred=pos["deferred"], gross=gross, fee=cost)
        pos["deferred"] = True
    if day == pos["entry"]:
        pos["value"] = pos["qty"] * round(close * 100)
    else:
        pos["value"] *= close / prev
    if not selling:
        if exit_rule is None:
            check_exit(pos, day)
        else:
            exit_rule(pos, day, i)
        if not pos.get("trigger") and exit_signal and exit_signal(pos["signal"], pos["code"], day):
            pos.update(trigger=day, reason="提前退出")
        if (i == pos["entered"] + 4 and not pos.get("trigger") and not pos.get("skip_extension")
                and pos["value"] >= 1.04 * pos["entry_value"]):
            pos["due"] = pos["entered"] + 8
    return None


def close_replacement(trade: dict, order: dict, tape: Tape, day: str, i: int,
                      cash: int, stress: bool) -> dict | None:
    """开盘实卖后才提交收盘限价委托。首名和限价均于前夜确定。"""
    if not trade["at_open"] or trade["code"] == order["code"] or quarter(day) != quarter(order["day"]):
        return None
    bar = tape.get((day, order["code"]))
    if not bar:
        return None
    # 买入边界复用开盘撮合，收盘价只负责判定预设限价能否成交。
    close_quote = (bar[1], *bar[1:])
    position = buy_order(order, close_quote, day, i, cash, stress)
    if position:
        position["close_entry"] = True
    return position


def replay_desk(days: list[str], picks: dict, tape: Tape, stress: bool = False,
                *, exit_signal: ExitSignal | None = None, rotate_close: bool = False,
                record_actions: bool = False, on_close: CloseReview | None = None,
                exit_rule: CloseReview | None = None,
                entry_switch: EntrySwitch | None = None) -> dict:
    """默认保持原单仓账本。换仓实验额外允许先开盘卖出，再收盘买入另一只。"""
    if not days or any(a >= b for a, b in zip(days, days[1:])):
        raise ValueError("日历为空或未严格排序")
    cash = nav = round(CASH * 100)
    peak = nav
    losses = 0
    if entry_switch is not None and rotate_close:
        raise ValueError("选择首名时只允许上一收盘已空仓的账户开仓")
    ledger, trades = [], []
    fees = skipped = occupied = cross_quarter = 0
    pos = None
    for i, day in enumerate(days):
        before = nav
        sold = False
        orders = picks.get(days[i - 1]) if i else None
        if orders and pos is None and entry_switch is not None:
            alternative = entry_switch(days[i - 1], nav, peak, losses)
            if alternative is not None:
                orders = alternative
        if orders:
            if len(orders) != 1 or orders[0]["day"] != days[i - 1]:
                raise ValueError("每天仅允许一条当日首名信号")
            order = orders[0]
            if pos:
                occupied += 1
            elif quarter(day) != quarter(order["day"]):
                cross_quarter += 1
            else:
                pos = buy_order(order, tape.get((day, order["code"])), day, i, cash, stress)
                if pos:
                    fees += pos["fee"]
                    cash -= pos["paid"]
            if not pos or pos["entry"] != day:
                skipped += 1
        if pos:
            bar = tape.get((day, pos["code"]))
            if not bar:
                raise MissingExitError(f"{day} 持仓行情缺失")
            review = None if pos.get("close_entry") else exit_signal
            trade = settle(pos, day, i, bar, stress, review, exit_rule)
            # 日线已按原规则结算。只在原持仓尚未给出卖单时允许研究下一日决策。
            if (on_close and trade is None and not pos.get("trigger") and not pos["deferred"]
                    and bar[3] and not bar[4]):
                on_close(pos, day, i)
            if trade:
                sold = True
                cost = trade.pop("fee")
                cash += trade.pop("gross") - cost
                fees += cost
                trades.append(trade)
                losses = losses + 1 if trade["profit"] < 0 else 0
                pos = None
                if rotate_close and orders:
                    pos = close_replacement(trade, orders[0], tape, day, i, cash, stress)
                    if pos:
                        fees += pos["fee"]
                        cash -= pos["paid"]
                        occupied -= 1
                        skipped -= 1
        market = math.floor(pos["value"] + .5) if pos else 0
        nav = cash + market - charge(market, False, stress)
        peak = max(peak, nav)
        if cash < 0 or nav <= 0:
            raise ValueError("账户资金异常")
        ledger.append(dict(day=day, nav=nav / 100, before=before / 100))
        if record_actions:
            bought = bool(pos and pos["entry"] == day)
            ledger[-1].update(bought=bought, sold=sold, holding=pos is not None)
    realized = sum(trade["profit"] for trade in trades)
    floating = (nav - cash - pos["paid"]) / 100 if pos else 0.
    equal(realized + floating, nav / 100 - CASH)
    return dict(ledger=ledger, trades=trades, remaining=int(bool(pos)), skipped=skipped,
                occupied=occupied, cross_quarter=cross_quarter, fees=fees / 100, cash=cash / 100,
                floating=floating, realized=realized)


def summarize(run: dict) -> dict:
    """原版和代理统一采用扣卖费后的每日净值及已平仓胜率。"""
    stats = statistics(run["ledger"], run["trades"])
    months = monthly(run["ledger"])
    return dict(total=stats["total"], win=stats["win"], drawdown=stats["drawdown"],
                closed=stats["closed"], fees=run["fees"], remaining=run["remaining"],
                skipped=run["skipped"], hits=months["hits"], months=months["periods"])


def window(days: list[str], picks: dict, tape: Tape, baseline: list) -> dict:
    """双档费用各自运行。去三笔按原标准账户人民币净盈利筛选信号并重跑。"""
    def execute(orders: dict, high: bool) -> dict:
        if proxy:
            return replay_desk(days, orders, tape, high)
        return replay(orders, high, days, tape, 5, account=RULES)

    result = {}
    for proxy in (False, True):
        normal = execute(picks, False)
        stress = execute(picks, True)
        if not proxy and [normal, stress] != baseline:
            raise ValueError("原始逐日账本未复现")
        trades = normal["trades"]
        winners = sorted((t for t in trades if t["profit"] > 0), key=lambda t: -t["profit"])
        omit = {t["signal"] for t in winners[:3]}
        reduced = execute({d: rows for d, rows in picks.items() if d not in omit}, False)
        for run, size in ((normal, len(picks)), (stress, len(picks)), (reduced, len(picks) - len(omit))):
            if len(run["trades"]) + run["skipped"] + run["remaining"] != size - int(days[-1] in picks):
                raise ValueError("订单或持仓数量未对平")
        summary = dict(standard=summarize(normal), stress=summarize(stress),
                       trimmed=summarize(reduced), removed=len(omit))
        if proxy:
            summary.update(occupied=normal["occupied"], cross_quarter=normal["cross_quarter"],
                           deferred=sum(t["deferred"] for t in trades))
        result["desk" if proxy else "flow"] = summary
    original = result["flow"]["standard"]
    actual = result["desk"]["standard"]
    passed = {k: result["desk"][k]["total"] > 0 for k in ("standard", "stress", "trimmed")}
    passed.update(win=actual["win"] is not None and actual["win"] >= original["win"],
                  drawdown=actual["drawdown"] >= original["drawdown"])
    return dict(**result, signals=len(picks), pending=int(days[-1] in picks),
                failed=[k for k, value in passed.items() if not value])


def study(root: Path) -> dict:
    """只读实验 29 和 41 的冻结账本与行情，输出三段脱敏汇总。"""
    path = root / "anticipate-19.npz"
    with path.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != INPUT_HASH:
            raise ValueError("行情摘要不匹配")
    with np.load(path, allow_pickle=False) as raw:
        tape = Tape({k: raw[k] for k in ("days", "codes", "opening", "prev", "close", "status", "amount")})
    source = frozen(root, PARENT_LEDGER)
    annual = frozen(root, COMPARISON)
    if (source["revision"] != "leader-29" or annual["revision"] != "flow-comparison-41"
            or source["end"] != END or annual["end"] != END or tape.raw["days"][-1] != END):
        raise ValueError("版本或行情日期不匹配")
    references = {(r["start"][:4], r["stress"]): runs[0]
                  for r, runs in zip(source["results"], source["records"], strict=True) if r["key"] == "flow"}
    segments = {}
    orders = source["plans"]["flow"]
    for start, stop in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if start <= d < stop]
        refs = (annual["records"]["flow"][start] if start == "2026"
                else [references[start, stress] for stress in (False, True)])
        picks = {d: orders[d] for d in days if d in orders}
        segments[start] = window(days, picks, tape, refs)
    return dict(revision="desk-55", end=END, segments=segments,
                qualified=all(not r["failed"] for r in segments.values()))


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
