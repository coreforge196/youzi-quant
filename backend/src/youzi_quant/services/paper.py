"""收盘后提交、次日开盘撮合的日线模拟。金额为整数分，费用沿用基线标准情形。"""
from datetime import date

from youzi_quant.repositories.paper import PaperStore
from youzi_quant.services import smart_exit
from youzi_quant.schemas.paper import OpenAccount, Order
from youzi_quant.schemas.settings import PricePlan
from youzi_quant.screening.universe import board_reason, risk_name


def fee(amount: int, side: str) -> int:
    return (amount * (8 if side == "buy" else 13) + 5000) // 10000


def reserve(order: dict) -> int:
    amount = order["limit"] * order["shares"]
    return amount + fee(amount, "buy")


def balance(data: dict) -> dict:
    frozen = 0
    locked = {}
    for item in data["orders"]:
        if item["state"] != "pending":
            continue
        if item["side"] == "buy":
            frozen += reserve(item)
        else:
            locked[item["code"]] = locked.get(item["code"], 0) + item["shares"]
    market = 0
    holdings = []
    for code, pos in data["positions"].items():
        value = pos["close"] * pos["shares"]
        market += value
        holdings.append(dict(pos, code=code, value=value, pnl=value-pos["cost"],
                             available=pos["shares"]-locked.get(code, 0)-pos.get("locked_today", 0)))
    return dict(available=data["cash"]-frozen, frozen=frozen, market=market,
                equity=data["cash"]+market, holdings=holdings)


def check_manual_buy(data: dict) -> None:
    """首选模式只允许定时盘中确认信号买入，手动卖出仍可用。"""
    if data.get("auto_intraday") and data.get("single_full"):
        raise ValueError("单股全仓仅买盘中首选，手动买入请先关闭盘中自动买入")


def blocked(bar: dict, day: str, minimum: int, maximum: int, *, check_price: bool = True) -> str:
    if bar["st"] or risk_name(bar["name"]):
        return "风险警示或退市标记"
    if (date.fromisoformat(day) - date.fromisoformat(bar["listed"])).days < 90:
        return "上市不足 90 天"
    if not bar["trading"] or not bar["volume"]:
        return "停牌或无有效成交"
    if check_price and not minimum <= bar["close"] <= maximum:
        return "收盘价超出账户价格范围"
    return ""


class PaperDesk:
    def __init__(self, store: PaperStore):
        self.store = store

    def create(self, request: OpenAccount, plan: PricePlan | None) -> int:
        if request.day not in self.store.days():
            raise ValueError("起始日期必须是已核验的交易日")
        capital = request.capital * 100
        return self.store.save(dict(
            day=request.day, start=request.day, cash=capital, capital=capital, fees=0, realized=0,
            minimum=plan.min_fen if plan else 100, maximum=plan.max_fen if plan else 1500,
            positions={}, orders=[], ledger=[dict(day=request.day, equity=capital, cash=capital, market=0)],
        ))

    def read(self, account: int) -> dict:
        data = self.store.get(account)
        summary = balance(data)
        opened = {}
        quantity = {}
        for order in sorted((o for o in data["orders"] if o["state"] == "filled"),
                            key=lambda o: (o["settled"], o.get("observed", ""))):
            symbol = order["code"]
            if not quantity.get(symbol):
                opened[symbol] = order["settled"]
            quantity[symbol] = quantity.get(symbol, 0) + (1 if order["side"] == "buy" else -1)*order["shares"]
        for position in summary["holdings"]:
            since = opened.get(position["code"])
            position["since"] = since
            position["held"] = sum(r["day"] > since for r in data["ledger"]) if since else None
            position["closes"] = self.store.closes(data["day"], position["code"])
        session = self.store.next_session(data["day"])
        following = session["day"] if session and session["ready"] else None
        unverified = session["day"] if session and not session["ready"] else None
        # 旧账户曾将等待文案写死在快照里。按当前行情解释，不回写委托。
        reason = "等下一交易日日线入库"
        if following:
            reason = f"点击推进，按 {following} 开盘价尝试撮合"
        elif unverified:
            reason = f"{unverified} 日线尚未通过核验"
        for order in data["orders"]:
            if order["state"] == "pending":
                order["reason"] = reason
        data.setdefault("auto_buy", False)
        data.setdefault("auto_intraday", False)
        return dict(data, **summary, following=following, unverified_day=unverified)

    def current(self, account: int, version: int) -> dict:
        data = self.store.get(account)
        if version != data["version"]:
            raise ValueError("账户已变化，请刷新后重试")
        return data

    def quote(self, data: dict, code: str, *, check_price: bool = True) -> dict:
        if reason := board_reason(code):
            raise ValueError(reason)
        bar = self.store.bar(data["day"], code)
        return dict(day=data["day"], code=code, name=bar["name"], close=bar["close"],
                    reason=blocked(bar, data["day"], data["minimum"], data["maximum"], check_price=check_price))

    def submit(self, account: int, request: Order) -> None:
        data = self.current(account, request.version)
        self.add_order(data, request)
        self.store.save(data)

    def add_order(self, data: dict, request: Order) -> None:
        """手动和自动模拟委托共用风控与费用规则，由调用方一次提交快照。"""
        if request.side == "buy":
            check_manual_buy(data)
        if data.get("intraday_day"):
            raise ValueError("已有盘中成交，须先结算当日日线再提交日线委托")
        quote = self.quote(data, request.code)
        summary = balance(data)
        item = dict(request.model_dump(exclude={"version"}), id=len(data["orders"])+1,
                    name=quote["name"], day=data["day"], state="pending", reason="等待日线回放")
        if request.side == "buy":
            if quote["reason"]:
                raise ValueError(quote["reason"])
            if not data["minimum"] <= request.limit <= data["maximum"]:
                raise ValueError("买入限价超出账户价格范围")
            if reserve(item) > summary["available"]:
                raise ValueError("可用资金不足，需一并预留买入费用")
        else:
            available = next((p["available"] for p in summary["holdings"] if p["code"] == request.code), 0)
            if request.shares > available:
                raise ValueError("可卖数量不足，请核对持仓和未成交委托")
        data["orders"].append(item)

    def cancel(self, account: int, version: int, order: int) -> None:
        data = self.current(account, version)
        if not 1 <= order <= len(data["orders"]) or data["orders"][order-1]["state"] != "pending":
            raise ValueError("只能撤销待成交的委托")
        data["orders"][order-1].update(state="cancelled", reason="已撤单")
        self.store.save(data)

    def sync_settled(self, account: int, version: int) -> None:
        """仅同步已核验的持仓和可卖数量，不为旧委托补撮合。"""
        data = self.current(account, version)
        if any(o["state"] == "pending" for o in data["orders"]):
            raise ValueError("请先处理旧委托")
        latest = self.store.days()[-1:]
        if not latest or data["day"] >= latest[0]:
            return
        while data["day"] < latest[0]:
            self.advance_day(data)
        self.store.save(data)

    def advance(self, account: int, version: int) -> None:
        """一次只前进一个已核验交易日，全部持仓估值成功后才提交。"""
        data = self.current(account, version)
        self.advance_day(data)
        self.store.save(data)

    def advance_day(self, data: dict) -> None:
        day = self.store.following(data["day"])
        if not day:
            raise ValueError("暂无连续的下一交易日，请先更新日线")
        if data.get("intraday_day", day) != day:
            raise ValueError("盘中成交日与待结算日不一致，已暂停推进")
        pending = [item for item in data["orders"] if item["state"] == "pending"]
        codes = set(data["positions"]) | {item["code"] for item in pending}
        bars = {code: self.store.bar(day, code) for code in codes}
        for code, pos in data["positions"].items():
            bar = bars[code]
            if bar["adjusted"] or bar["pc"] != pos.get("prior_close", pos["close"]):
                raise ValueError(f"{code} 涉及除权或昨收变化，无法确认权益，已暂停推进")
        for item in pending:
            bar = bars[item["code"]]
            reason = self.rejection(item, bar, data)
            item.update(settled=day, reason=reason)
            if reason:
                item["state"] = "expired"
            else:
                self.fill(data, item, bar["opening"])
        manual = {order["code"] for order in pending}
        for code, pos in list(data["positions"].items()):
            bar = bars[code]
            if code in manual or not data.get("auto_intraday") or data.get("intraday_trigger") != "flow":
                pos.pop("exit_plan", None)
            if pos.get("exit_plan", {}).get("version") == smart_exit.VERSION:
                sale = smart_exit.settle(self.store.file.parent, code, pos, day, bar)
                if sale:
                    sale["id"] = len(data["orders"]) + 1
                    reason = sale["reason"]
                    self.fill(data, sale, sale["limit"])
                    sale["reason"] = reason
                    data["orders"].append(sale)
                    continue
            pos.pop("prior_close", None)
            pos.pop("locked_today", None)
            pos.update(close=bar["close"], name=bar["name"], suspended=not bar["trading"])
        data.pop("intraday_day", None)
        data["day"] = day
        totals = balance(data)
        data["ledger"].append(dict(day=day, cash=data["cash"], equity=totals["equity"], market=totals["market"]))

    @staticmethod
    def rejection(item: dict, bar: dict, data: dict) -> str:
        opening, pc = bar["opening"], bar["pc"]
        if not bar["trading"] or not bar["volume"] or not opening or not pc:
            return "停牌或无有效开盘"
        if bar["adjusted"]:
            return "除权日不撮合"
        if item.get("source") == "auto" and pc != item["limit"]:
            return "昨收与自动委托信号价不一致"
        if bar["st"] or risk_name(bar["name"]):
            return "风险状态变化，暂停撮合"
        if opening >= (pc*11+5)//10 or opening <= (pc*9+5)//10:
            return "开盘触及估算涨跌停"
        if item["side"] == "buy":
            if not data["minimum"] <= opening <= data["maximum"]:
                return "开盘价超出账户价格范围"
            if opening > item["limit"]:
                return "开盘价高于买入限价"
        elif opening < item["limit"]:
            return "开盘价低于卖出限价"
        return ""

    @staticmethod
    def fill(data: dict, item: dict, price: int) -> None:
        code, shares, side = item["code"], item["shares"], item["side"]
        # 手动交易改变入场成本或持股数量，余仓转为手动管理。
        if code in data["positions"]:
            data["positions"][code].pop("exit_plan", None)
        amount = shares * price
        cost = fee(amount, side)
        item.update(state="filled", price=price, fee=cost, reason="开盘成交")
        data["fees"] += cost
        if side == "buy":
            data["cash"] -= amount + cost
            pos = data["positions"].setdefault(code, dict(shares=0, cost=0))
            pos["cost"] += amount + cost
            pos["shares"] += shares
        else:
            pos = data["positions"][code]
            basis = (pos["cost"] * shares + pos["shares"]//2) // pos["shares"]
            data["cash"] += amount - cost
            item["pnl"] = amount - cost - basis
            data["realized"] += item["pnl"]
            pos["cost"] -= basis
            pos["shares"] -= shares
            if not pos["shares"]:
                del data["positions"][code]
