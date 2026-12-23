"""只在模拟账户内执行收盘委托。盘中行情和未来收益不能进入选股或撮合。"""
import datetime as dt
import json
import logging
from collections import Counter
from collections.abc import Callable

from youzi_quant.repositories.repository import Repository
from youzi_quant.schemas.paper import AutoBuy, Order
from youzi_quant.schemas.settings import PricePlan
from youzi_quant.screening import quotes
from youzi_quant.services.paper import PaperDesk

MAX_STOCKS = 3


class AutoBuyer:
    def __init__(self, desk: PaperDesk, repo: Repository, personal: Callable[[str, PricePlan], dict]):
        self.desk = desk
        self.repo = repo
        self.personal = personal

    def configure(self, account: int, request: AutoBuy, moment: dt.datetime) -> None:
        data = self.desk.current(account, request.version)
        if request.enabled:
            if data.get("auto_intraday"):
                raise ValueError("请先关闭本账户的盘中自动买入，避免收盘挂单占用盘中名额")
            if self.desk.store.days()[-1:] != [data["day"]]:
                raise ValueError("仅最新核验日的账户可开启自动买入，请先推进或另建账户")
            data["auto_message"] = self.place(data, moment)
        else:
            data["auto_message"] = "已关闭，已有委托保留，可在委托列表撤单"
        data["auto_buy"] = request.enabled
        self.desk.store.save(data)
        stamp = moment.astimezone(quotes.CN).strftime("%Y-%m-%d %H:%M:%S")
        job = self.repo.start("auto_buy", stamp, origin="config", account=account)
        prefix = "已开启，" if request.enabled else ""
        self.repo.update(job, prefix + data["auto_message"], "success")

    def place(self, data: dict, moment: dt.datetime) -> str:
        if data.get("auto_intraday"):
            return "盘中自动买入优先，暂停新增收盘委托"
        local = moment.astimezone(quotes.CN)
        day = data["day"]
        if day != local.date().isoformat() or local.hour < quotes.CUTOFF:
            return "等待当晚收盘信号和已核验日线，不补买过往信号"
        if data.get("auto_day") == day:
            return f"{day} 已处理，不重复挂单"
        record = self.repo.last_record()
        if not record or record["day"] != day or record["stamp"][:10] != day:
            return f"等待 {day} 强势回调归档"
        if record["stamp"] > local.strftime("%Y-%m-%d %H:%M:%S"):
            return "等待有效的归档时间"
        plan = self.repo.price_plan()
        result = self.personal(record["id"], plan) if plan else json.loads(record["result"])
        if result["date"] != day:
            raise ValueError("选股日期与模拟日期不一致")
        occupied = set(data["positions"])
        occupied.update(o["code"] for o in data["orders"] if o["state"] == "pending")
        skipped: Counter[str] = Counter()
        placed = 0
        for pick in result["picks"]:
            if len(occupied) >= MAX_STOCKS:
                skipped["已达持仓上限"] += 1
                break
            code = pick["code"]
            if code in occupied:
                skipped["持仓或已挂单"] += 1
                continue
            try:
                price = round(pick["price"] * 100)
                if self.desk.quote(data, code)["close"] != price:
                    skipped["两处收盘价不一致"] += 1
                    continue
                order = Order(version=data["version"], code=code, side="buy", shares=100, limit=price)
                self.desk.add_order(data, order)
            except LookupError:
                skipped["缺少行情"] += 1
                continue
            except ValueError as exc:
                skipped[str(exc)] += 1
                continue
            data["orders"][-1].update(source="auto", batch=record["id"], rank=pick["rank"])
            occupied.add(code)
            placed += 1
        data["auto_day"] = day
        message = f"{day} 收盘候选 {len(result['picks'])} 只，自动挂单 {placed} 笔"
        if skipped:
            message += " · " + "、".join(skipped)
        return message

    def sync(self, moment: dt.datetime) -> None:
        """新日线先结算已有委托，再用当天归档下单。补数据不回填历史买单。"""
        for account in self.desk.store.automated():
            stamp = moment.astimezone(quotes.CN).strftime("%Y-%m-%d %H:%M:%S")
            try:
                closing = self.desk.store.get(account).get("auto_buy")
            except LookupError:
                continue
            job = self.repo.start("auto_buy" if closing else "auto_intraday", stamp, origin="linked", account=account)
            try:
                message, state = self._sync_account(account, moment)
            except (ValueError, LookupError) as exc:
                message, state = str(exc), "failed"
            except Exception:
                logging.exception("自动模拟处理失败，账户 %s", account)
                message, state = "自动模拟异常，请检查服务日志", "failed"
            self.repo.update(job, message, state)

    def _sync_account(self, account: int, moment: dt.datetime) -> tuple[str, str]:
        data = self.desk.store.get(account)
        if not data.get("auto_buy") and not data.get("auto_intraday"):
            return "已关闭，跳过本次执行", "success"
        cutoff = quotes.cutoff(moment).isoformat()
        original_day = data["day"]
        state = "success"
        try:
            while (following := self.desk.store.following(data["day"])) and following <= cutoff:
                self.desk.advance_day(data)
            if not data.get("auto_buy"):
                if data["day"] != original_day:
                    self.desk.store.save(data)
                for order in reversed(data["orders"]):
                    if order.get("source") == "smart_exit" and order["settled"] > original_day:
                        return (f"{order['settled']} {order['code']} {order['reason']}，"
                                f"{order['shares']} 股，已实现 {order['pnl']/100:+.2f} 元"), state
                for code, position in data["positions"].items():
                    plan = position.get("exit_plan")
                    if plan:
                        return f"日线结算至 {data['day']}，{code} 智能止盈 · {plan['note']}", state
                return f"日线结算至 {data['day']}，未订阅收盘买入", state
            if data.get("auto_day") == data["day"] and original_day == data["day"]:
                return f"{original_day} 已处理，不重复挂单", state
            message = self.place(data, moment)
            if data["day"] != original_day:
                settled = [o for o in data["orders"] if (o.get("settled") or "") > original_day]
                filled = sum(o["state"] == "filled" for o in settled)
                message = (f"推进至 {data['day']}，成交 {filled} 笔，未成交 {len(settled)-filled} 笔。"
                           + message)
        except (ValueError, LookupError) as exc:
            # 放弃未完成的内存变更，保留原委托与账簿。
            data = self.desk.current(account, data["version"])
            message = f"自动模拟暂停，{exc}"
            state = "failed"
        if original_day != data["day"] or message != data.get("auto_message"):
            data["auto_message"] = message
            self.desk.store.save(data)
        return message, state
