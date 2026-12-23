"""个股短线规则和冻结智能止盈 的图表事件。只读，不提交委托。"""
from math import floor, isfinite
from pathlib import Path
from statistics import mean

from youzi_quant.repositories.pattern_review import smart_report
from youzi_quant.schemas.settings import PricePlan
from youzi_quant.screening.universe import board_reason, risk_name
from youzi_quant.services.auto_intraday import full_shares
from youzi_quant.services.paper import fee
from youzi_quant.services.flow_score import FROZEN_END, HOLDOUTS
from youzi_quant.services.flow_selection import FlowHistoryRow
from youzi_quant.services.short_portfolio import available, check_exit
from youzi_quant.services.technicals import readings


def portfolio(root: Path, code: str, day: str, records: list[FlowHistoryRow]) -> dict:
    """仅显示截止日前的冻结事件，不从已知退出倒推出买入信号。"""
    events = []
    status = "当日暂无冻结记录"
    reason = "本机缺少已核验的智能止盈买卖记录"
    data = smart_report(root)
    if data:
        events = [e for e in data["events"] if e["code"] == code and e["day"] <= day]
        if day in data["days"]:
            selected = any(e["day"] == day and e["kind"] == "signal" for e in events)
            status = "收盘入选首名" if selected else "当日未入选首名"
        reason = f"单仓回测截至 {min(day, data['days'][-1])}，后续仅展示冻结首名。"
        if day < data["days"][0]:
            reason = "查询日早于单仓回测起点"
        if code in HOLDOUTS and not events and day >= data["days"][0]:
            reason = f"截至 {FROZEN_END} 的历史回测将该股留作独立案例，未参与组合排名。之后按普通股票筛选。"
            if day <= FROZEN_END:
                status = "历史研究留出"
    for row in sorted(records, key=lambda r: r.day):
        if row.day > day:
            continue
        if row.day == day:
            status = "收盘入选首名" if row.code == code else "当日未入选首名" if row.code else "当日策略空仓"
        if row.code == code and row.price is not None:
            events.append(dict(day=row.day, code=code, kind="signal", price=row.price, reason="冻结首名"))
    return dict(model="逆势补位 · 智能止盈", status=status, reason=reason, events=events[-110:])


def setup(prices: list[float], volume: float, today: dict, yesterday: dict) -> tuple[str, bool, str]:
    """按收盘前可见的价格结构选用一套规则，逐项给出尚未满足的条件。"""
    last, prior = prices[-1], prices[-2]
    ma20 = mean(prices[-20:])
    if mean(prices[-5:]) > ma20 and ma20 >= mean(prices[-25:-5]):
        model = "趋势回踩"
        checks = [
            (prior <= mean(prices[-6:-1]), "昨收回踩至五日线或下方"),
            (last > mean(prices[-5:]), "收复五日线"),
            (today["macd_delta"] > 0, "MACD 柱回升"),
        ]
    elif prior <= mean(prices[-21:-1]) * .97:
        model = "超跌修复"
        checks = [
            (yesterday["rsi6"] <= 35, "昨日 RSI6 不高于 35"),
            (today["rsi6"] > yesterday["rsi6"], "RSI6 回升"),
            (yesterday["k"] <= yesterday["d"] and today["k"] > today["d"], "K 上穿 D"),
        ]
    else:
        model = "平台突破"
        high = max(prices[-6:-1])
        checks = [
            (last > high, f"收盘突破 {high:.2f} 元"),
            (volume >= 1.2, "成交量达到前五日均量的 1.2 倍"),
            (today["macd_delta"] > 0, "MACD 柱回升"),
        ]
    if last > prior * 1.05 or last > prices[-6] * 1.05 or last > prices[-21] * 1.12:
        return model, False, "短期涨幅超限，暂停追涨"
    missing = [label for passed, label in checks if not passed]
    if missing:
        return model, False, "尚需" + "、".join(missing)
    return model, True, "、".join(label for _, label in checks)


def evidence(history: list[tuple[int, float]], index: int) -> dict:
    """只在信号时检查此前已平仓的本股同规则交易，观察样本同样纳入。"""
    sample = [net for i, net in history if index - 750 <= i < index][-20:]
    if not sample:
        return dict(count=0, win=None, average=None, passed=False)
    win = 100 * sum(net > 0 for net in sample) / len(sample)
    average = mean(sample)
    return dict(count=len(sample), win=win, average=average,
                passed=len(sample) >= 8 and win >= 50 and average >= .25)


def net_return(position: dict, opening: float, ref: float) -> float:
    """以昨日收盘市值和今日参考昨收衔接，按模拟盘整分费用计算单笔净收益率。"""
    amount = round(position["entry_value"] * 100) * position["shares"]
    paid = amount + fee(amount, "buy")
    gross = floor(position["value"] * opening / ref * position["shares"] * 100 + .5)
    return 100 * (gross - fee(gross, "sell") - paid) / paid


def breakout_setup(prices: list[float], ratio: float, bars: list[tuple]) -> tuple[str, bool, str]:
    """独立观察放量突破，追涨限制在突破前一日检查，不按信号收盘价买入。"""
    model = "放量突破复盘"
    prior = prices[-2]
    if prior > prices[-7] * 1.05 or prior > prices[-22] * 1.12:
        return model, False, "突破前五日涨幅已超过 5% 或二十日涨幅已超过 12%，暂停追涨"
    high = max(prices[-6:-1])
    reason = f"前五日收盘高点 {high:.2f} 元，当日成交量为前五日均量的 {ratio:.2f} 倍"
    if prices[-1] <= high or ratio < 1.2:
        return model, False, f"{reason}，需收盘突破且量比达到 1.2 倍"
    delta = readings(bars).get("macd_delta")
    if delta is None or delta <= 0:
        return model, False, f"{reason}，MACD 柱尚未确认回升"
    return model, True, f"{reason}，收盘突破且 MACD 柱回升"


def individual(rows: list, code: str, plan: PricePlan, *, research: bool = False,
               breakout: bool = False) -> dict:
    """逐日先处理上个收盘留下的意图，再根据本日收盘更新持有或入场判断。"""
    result = dict(model="个股短线", status="暂停判断", reason=board_reason(code), events=[])
    if result["reason"]:
        return result
    events = result["events"]
    prices, volumes, bars = [], [], []
    pending = position = yesterday = None
    previous = None
    history: dict[str, list[tuple[int, float]]] = {}
    window = rows[-1505:]
    for i, row in enumerate(window):
        day, close, ref, trading, st, volume, name, _, high, low, opening = row
        valid = trading == 1 and all(v and isfinite(v) and v > 0 for v in (close, ref, volume))
        if position and not valid and trading != 0:
            position = None
            history.clear()
            events.append(dict(day=day, kind="gap", reason="持仓行情缺失，中止推演"))
        risk = st != 0 or risk_name(name or "")
        if valid and position and position.get("trigger") and opening and isfinite(opening):
            step = 5 if risk else 10
            pc = round(ref * 100)
            if (pc*(100-step)+50)//100 < round(opening*100) < (pc*(100+step)+50)//100:
                net = net_return(position, opening, ref)
                history.setdefault(position["model"], []).append((i, net))
                events.append(dict(day=day, kind="sell", price=opening, model=position["model"],
                                   entry=position["entry"], signal=position["signal"], net=net,
                                   proof=position["proof"],
                                   trigger=position["trigger"], reason=position["reason"]))
                position = None
        if pending:
            quote = (opening, close, ref, trading, risk, volume)
            if (valid and opening and isfinite(opening) and round(ref*100) == round(pending["price"]*100)
                    and abs(opening/ref - 1) <= .03 + 1e-10
                    and available(quote, (plan.min_fen, plan.max_fen))):
                position = dict(model=pending["model"], entry=day, entry_value=opening, value=opening,
                                shares=pending["shares"], signal=pending["day"], proof=pending["proof"],
                                peak=1., risk=3, index=i)
                events.append(dict(day=day, kind="buy", price=opening, model=pending["model"],
                                   signal=pending["day"], proof=pending["proof"], reason="次日开盘通过价带与跳空检查"))
            elif breakout:
                events.append(dict(day=day, kind="gap", model=pending["model"], signal=pending["day"],
                                   reason="次日未通过交易状态、价带或跳空检查，取消本次观察入场"))
            pending = None

        if not valid or risk or not high or not low or not 0 < low <= close <= high or not isfinite(high):
            prices.clear()
            volumes.clear()
            bars.clear()
            yesterday = previous = None
        else:
            if previous and previous != ref:
                prices = [p * ref / previous for p in prices]
            previous = close
            prices.append(close)
            volumes.append(volume)
            bars.append((high, low, close, ref))

        if position:
            if valid:
                position["value"] *= close / (opening if position["entry"] == day else ref)
                check_exit(position, day)
                if not position.get("trigger"):
                    if risk or (len(prices) >= 6 and close < min(prices[-6:-1])):
                        position.update(trigger=day, reason="风险警示" if risk else "跌破前五日低点")
                    elif i - position["index"] >= 4:
                        position.update(trigger=day, reason="持满五个交易日")
            exit_now = position.get("trigger")
            reason = position["reason"] + "，等待可卖开盘" if exit_now else "收盘止损 3%，盈利达 6% 后回撤 3% 或跌破前五日低点退出，最长跟踪五日"
            status = "等待卖出" if exit_now else "模拟持有"
            if not position["proof"]["passed"]:
                status = "观察退出" if exit_now else ("观察持有" if breakout else "仅观察")
            result.update(model=position["model"], status=status, reason=reason, proof=position["proof"])
            yesterday = None
            continue
        if len(prices) < 35:
            result.pop("proof", None)
            result.update(model="个股短线", status="暂停判断", reason=f"连续有效日线 {len(prices)} / 35 根")
            continue
        ratio = volumes[-1] / mean(volumes[-6:-1])
        if breakout:
            model, ready, reason = breakout_setup(prices, ratio, bars)
        else:
            today = readings(bars)
            if yesterday is None:
                yesterday = readings(bars[:-1])
            model, ready, reason = setup(prices, ratio, today, yesterday)
            yesterday = today
        if not plan.min_fen <= round(close*100) <= plan.max_fen:
            ready, reason = False, "收盘价超出个人价带"
        proof = evidence(history.get(model, []), i)
        if breakout:
            # 案例复盘只作观察，即使历史胜率过线也不升级为正式买卖。
            proof["passed"] = False
        cap = min(plan.max_fen, round(close * 100) * 103 // 100)
        shares = full_shares(plan.capital * 100, cap) if ready and cap else 0
        if ready and not shares:
            ready, reason = False, "资金不足一手"
        status = "等待条件"
        if ready:
            status = "等待买入" if proof["passed"] else "仅观察"
            if breakout:
                status = "突破确认，待次日开盘核验"
            pending = dict(day=day, kind="signal", price=close, model=model, reason=reason,
                           proof=proof, shares=shares)
            events.append(pending)
        result.update(model=model, status=status, reason=reason, proof=proof)
    if not research and window:
        start = window[-160:][0][0]
        result["events"] = [e for e in events if e["day"] >= start]
    return result
