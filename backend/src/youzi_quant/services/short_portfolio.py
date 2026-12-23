"""短线实验共用的可成交标签、有限资金回放及单笔统计。"""
from dataclasses import dataclass
import math

from youzi_quant.services.weekly_performance import monthly_performance, period_goals, weekly_performance

CASH = 40_000.


def available(bar: tuple | None, price_band: tuple[int,int] = (200,1000)) -> bool:
    """次日开盘可成交，排除买入价带外和开盘触及涨跌停。"""
    if not bar or not bar[3] or bar[4] or min(bar[0], bar[2], bar[5]) <= 0:
        return False
    pc, opening = round(bar[2]*100), round(bar[0]*100)
    return price_band[0] <= opening <= price_band[1] and (pc*9+5)//10 < opening < (pc*11+5)//10


def sellable(bar: tuple) -> bool:
    """收盘未封估算跌停且有交易。"""
    _, price, prev, trading, risk, amount = bar
    floor = (round(prev*100)*(95 if risk else 90)+50)//100
    return bool(trading and min(price, prev, amount)>0 and round(price*100)>floor)


class MissingExitError(ValueError):
    """持仓跨越行情终点，不能假设成交或按零收益结算。"""


def event(days: list[str], index: int, code: str, tape: dict, hold: int) -> dict | None:
    """独立单笔按标准费用核算，未到期和无法买入不填补收益。"""
    if index+1 >= len(days):
        return None
    entry = tape.get((days[index+1],code))
    if not available(entry):
        return None
    value = entry[1]/entry[0]
    for i in range(index+2,len(days)):
        bar = tape.get((days[i], code))
        if not bar:
            raise MissingExitError("候选买入后行情缺失")
        if not bar[3]:
            continue
        if min(bar[1],bar[2],bar[5]) <= 0:
            raise ValueError("标签行情异常")
        value *= bar[1]/bar[2]
        if i >= index+1+hold and sellable(bar):
            return dict(code=code, signal=days[index], entry=days[index+1], exit=days[i],
                        held=i-index-1, net=100*(value*(1-.0013)/(1+.0008)-1))
    return None


def outcome(days: list[str], index: int, code: str, tape: dict, hold: int,
            *, large_gain: bool = False) -> tuple[str, int | None]:
    """用实际可退出日标注净盈利方向，未平仓与不可成交均不进入训练。"""
    try:
        trade = event(days, index, code, tape, hold)
    except MissingExitError:
        return "9999", None
    if not trade:
        return "9999", None
    return trade["exit"], int(trade["net"] >= 40 if large_gain else trade["net"] > 0)


def extremes(trades: list[dict]) -> dict:
    """按未四舍五入的净收益划分单笔区间。"""
    return dict(best=max(trades, key=lambda t: t["net"], default=None),
                worst=min((t["net"] for t in trades), default=None),
                between=sum(40 <= t["net"] <= 80 for t in trades),
                above=sum(t["net"] > 80 for t in trades), closed=len(trades))


def statistics(days: list[dict], trades: list[dict]) -> dict:
    nav = days[0]["before"]
    peak = nav
    dd = 0
    for row in days:
        peak = max(peak, row["nav"])
        dd = min(dd, row["nav"]/peak-1)
    pnl = [r["profit"] for r in trades]
    wins = [v for v in pnl if v>0]
    losses = [-v for v in pnl if v<0]
    return dict(**extremes(trades), win=100*len(wins)/len(pnl) if pnl else None,
                payoff=sum(wins)*len(losses)/(sum(losses)*len(wins)) if wins and losses else None,
                total=100*(days[-1]["nav"]/nav-1), drawdown=dd*100)


@dataclass(frozen=True)
class AccountRules:
    """连续账户的事前委托条件。限价按信号日收盘价的百分比计算。"""
    limit: int | None = 100
    divisor: int = 6
    early_exit: bool = False
    dynamic: bool = False
    extend_winners: bool = False
    adaptive_size: bool = False
    take_profit: int | None = None
    price_band: tuple[int,int] = (200,1000)
    single_full: bool = False
    write_off_missing: bool = False

    def accepts(self, signal: float, bar: tuple) -> bool:
        reference = round(signal * 100)
        if round(bar[2] * 100) != reference:
            return False
        return self.limit is None or round(bar[0] * 100) < reference * self.limit // 100


def check_exit(pos: dict, day: str, take_profit: int | None = None) -> None:
    """只能在收盘更新退出信号；未成功执行前不撤回。"""
    if pos.get("trigger"):
        return
    multiple = pos["value"]/pos["entry_value"]
    peak = max(pos["peak"], multiple)
    pos["peak"] = peak
    if take_profit is not None:
        # 严格越过阈值才触发，避免浮点噪声把恰好到线的价格误判。
        if multiple < .97 - 1e-10:
            pos.update(trigger=day, reason="止损")
        elif multiple > 1 + take_profit/100 + 1e-10:
            pos.update(trigger=day, reason="固定止盈")
        return
    risk = pos["risk"]/100
    if multiple <= 1-risk:
        pos.update(trigger=day, reason="止损")
    elif peak >= 1.06 and multiple <= peak*(1-risk):
        pos.update(trigger=day, reason="跟踪止盈")


def budget_divisor(breadth: float | None, closed: list[dict]) -> int:
    """只使用信号日广度和此前已入账的最近五笔净损益。"""
    recent = sum(trade["profit"] for trade in closed[-5:]) if len(closed) >= 5 else 0.
    if breadth is None or not math.isfinite(breadth) or breadth < 40 or recent < 0:
        return 12
    if breadth >= 60 and recent > 0:
        return 4
    return 6


def order_size(nav: float, cash: float, divisor: int, price: float, buy: float) -> int:
    """按信号价预留涨幅与买费，不使用未来的开盘价决定股数。"""
    return 100*int(min(nav/divisor,cash)/(110*price*(1+buy)))


def replay(orders: dict, stress: bool, dates: list[str], tape: dict, hold: int = 1,
           *, account: AccountRules | None = None, snapshot: bool = False) -> dict:
    """有限现金组合逐日估值。买入不预知未来退出，买卖费用分别计入。"""
    if hold not in (1, 2, 3, 5) or not dates:
        raise ValueError("持有期或日历错误")
    if account and account.take_profit is not None and (
        account.take_profit not in (5, 6) or not account.dynamic or account.extend_winners
    ):
        raise ValueError("固定止盈对照仅支持 5% 或 6% 且不可延长持仓")
    if account and account.extend_winners and (hold != 5 or not account.dynamic):
        raise ValueError("延长强势仓位需要五日动态退出")
    cash = nav = CASH
    buy, sell = (.0018,.0023) if stress else (.0008,.0013)
    held, trades, ledger = {}, [], []
    skipped = 0
    fees = 0.0
    divisor = account.divisor if account else 3
    price_band = account.price_band if account else (200,1000)
    for i, day in enumerate(dates):
        before = nav
        if i > 0 and (account is not None or i < len(dates)-hold):
            for r in orders.get(dates[i-1], []):
                code = r["code"]
                bar = tape.get((day, code))
                slots = 1 if account and account.single_full else 3
                if code in held or len(held)>=slots or not available(bar,price_band):
                    skipped += 1
                    continue
                if account and not account.accepts(r["price"], bar):
                    skipped += 1
                    continue
                if account and account.adaptive_size:
                    divisor = budget_divisor(r.get("breadth"), trades)
                if account and account.single_full:
                    if not account.limit:
                        raise ValueError("单仓回放需要事前限价")
                    ceiling = round(r["price"]*100)*account.limit//100
                    qty = 100*int(cash/(ceiling*(1+buy)))
                else:
                    qty = order_size(nav, cash, divisor, r["price"], buy)
                if snapshot and qty != r["shares"]:
                    raise ValueError("待买入股数与已冻结委托不一致")
                paid = qty*bar[0]*(1+buy)
                if not qty or paid>cash:
                    skipped += 1
                    continue
                cash -= paid
                fees += qty*bar[0]*buy
                held[code] = dict(entry=day, due=i+hold, signal=r["day"], paid=paid, qty=qty, value=qty*bar[0])
                if account and (account.adaptive_size or account.extend_winners):
                    held[code].update(divisor=divisor, entered=i)
                if account and account.dynamic:
                    held[code].update(entry_value=qty*bar[0], peak=1.0, risk=r["risk"])
        for code, pos in list(held.items()):
            bar = tape.get((day,code))
            if not bar:
                if not account or not account.write_off_missing:
                    raise MissingExitError("持仓行情缺失")
                # 仅限终止报价的压力情景，不能用最终交易日收盘价事后逃顶。
                if any(tape.get((later, code)) for later in dates[i+1:]):
                    raise MissingExitError("持仓行情存在中途缺口")
                trades.append(dict(code=code, signal=pos["signal"], entry=pos["entry"], exit=day,
                                   shares=pos["qty"], profit=-pos["paid"], net=-100.,
                                   held=i-pos["due"]+hold, write_off=True))
                del held[code]
                continue
            opening, price, prev, trading, risk, amount = bar
            if not trading:
                continue
            if min(price, prev, amount)<=0:
                raise ValueError("持仓价格无效")
            if day == pos["entry"]:
                pos["value"] = pos["qty"]*price
                pos["weak"] = round(price*100)*100 <= round(opening*100)*96
                if account and account.dynamic:
                    check_exit(pos, day, account.take_profit)
                continue
            floor = (round(prev*100)*(95 if risk else 90)+50)//100
            early = account and account.early_exit and pos["weak"] and i == pos["due"]
            at_open = bool((early or pos.get("trigger")) and round(opening*100) > floor)
            pos["value"] *= (opening if at_open else price)/prev
            if not at_open and (i < pos["due"] or not sellable(bar)):
                if account and account.dynamic and i < pos["due"]:
                    check_exit(pos, day, account.take_profit)
                    if (account.extend_winners and i == pos["entered"] + 4
                            and not pos.get("trigger") and pos["value"] >= 1.04*pos["entry_value"]):
                        pos["due"] = pos["entered"] + 8
                continue
            proceeds = pos["value"]*(1-sell)
            fees += pos["value"]*sell
            cash += proceeds
            trades.append(dict(code=code, signal=pos["signal"], entry=pos["entry"], exit=day,
                               shares=pos["qty"], profit=proceeds-pos["paid"],
                               net=100*(proceeds/pos["paid"]-1), held=i-pos["due"]+hold))
            if account:
                trades[-1]["at_open"] = at_open
                if account.adaptive_size or account.extend_winners:
                    trades[-1].update(held=i-pos["entered"], divisor=pos["divisor"],
                                      extended=pos["due"] > pos["entered"]+hold)
                if account.dynamic:
                    trades[-1].update(reason=pos["reason"] if at_open else "到期",
                                      trigger=pos.get("trigger"), risk=pos["risk"])
            del held[code]
        nav = cash+sum(p["value"] for p in held.values())
        if cash < 0 or nav<=0:
            raise ValueError("资金核验失败")
        ledger.append(dict(day=day, nav=nav, before=before))
        if account:
            # 估值预扣平仓费，实际可用现金仅在交易发生时结转。
            ledger[-1]["nav"] = cash + sum(p["value"] for p in held.values())*(1-sell)
            ledger[-1]["before"] = ledger[-2]["nav"] if i else CASH
    if not math.isclose(nav-CASH, sum(t["profit"] for t in trades)+sum(
            p["value"]-p["paid"] for p in held.values()), abs_tol=.01):
        raise ValueError("净值与逐笔盈亏不符")
    if account:
        final = ledger[-1]["nav"]
        realized = sum(t["profit"] for t in trades)
        floating = sum(p["value"]*(1-sell)-p["paid"] for p in held.values())
        if not math.isclose(final-CASH, realized+floating, abs_tol=.01):
            raise ValueError("扣费后账户与逐笔损益不符")
        details = dict(held=held, nav=nav) if snapshot else {}
        return dict(**details, ledger=ledger, trades=trades, skipped=skipped, remaining=len(held),
                    realized=realized, floating=floating, fees=fees, cash=cash)
    annual = 100*((nav/CASH)**(242/len(dates))-1) if len(dates)>=242 else None
    yearly = []
    for year in sorted({d[:4] for d in dates}):
        period = [a for a in ledger if a["day"].startswith(year)]
        closed = [a for a in trades if a["exit"].startswith(year)]
        yearly.append(dict(year=year, **statistics(period,closed)))
    summary = statistics(ledger,trades)
    goals = period_goals(weekly_performance(ledger), monthly_performance(ledger))
    return dict(**summary, annual=annual, yearly=yearly, skipped=skipped, remaining=len(held),
                goals=goals, reached=goals["passed"], trades=trades)
