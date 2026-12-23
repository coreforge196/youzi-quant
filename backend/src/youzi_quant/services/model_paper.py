"""在每次成功训练后只冻结当晚模型订单，复用净收益账户规则推进实有信号。"""
from datetime import datetime, time
import json
from pathlib import Path

from youzi_quant.repositories.model_paper import ModelBook
from youzi_quant.screening.quotes import CN
from youzi_quant.services.model_strategies import STRATEGIES
from youzi_quant.services.pullback_model import FILE, CUTOFF, REVISION
from youzi_quant.services.short_portfolio import CASH, AccountRules, order_size, replay, statistics


def account(key: str, sent: dict, dates: list[str], tape: dict, picks: list[dict]) -> dict:
    """不复制历史持仓。仅重放模拟盘首次收到并永久冻结的委托。"""
    name, hold, dynamic = STRATEGIES[key]
    opening = dict(key=key, name=name, hold=hold, dynamic=dynamic, capital=CASH,
                   balance=CASH, profit=0., total=0., realized=0., floating=0., fees=0.,
                   drawdown=0., win=None, closed=0, positions=[], pending=[], trades=[])
    if not dates:
        return opening
    orders = {d: plans.get(key, []) for d, plans in sent.items()}
    result = replay(orders, False, dates, tape, hold,
                    account=AccountRules(limit=103, dynamic=dynamic), snapshot=True)
    positions = result["held"]
    balance = result["ledger"][-1]["nav"]
    metrics = statistics(result["ledger"], result["trades"])
    opening.update(balance=balance, profit=balance-CASH, total=metrics["total"], realized=result["realized"],
                   floating=result["floating"], fees=result["fees"], drawdown=metrics["drawdown"],
                   win=metrics["win"], closed=metrics["closed"], skipped=result["skipped"])
    opening["trades"] = [dict(t, reason=t.get("reason","到期")) for t in reversed(result["trades"])]
    for code, pos in positions.items():
        opening["positions"].append(dict(code=code, entry=pos["entry"], shares=pos["qty"],
            cost=pos["paid"], value=pos["value"], profit=pos["value"]*(1-.0013)-pos["paid"],
            trigger=pos.get("trigger"), reason=pos.get("reason")))
    occupied = set(positions)
    for row in picks:
        code = row["code"]
        if len(occupied) >= 3 or code in occupied:
            continue
        price = row["price"]
        shares = order_size(result["nav"], result["cash"], 6, price, .0008)
        if not shares:
            continue
        limit = round(price*100)*103//100/100
        opening["pending"].append(dict(code=code, price=price, risk=row["risk"], shares=shares,
                                       day=dates[-1], signal=dates[-1], limit=limit))
        occupied.add(code)
    return opening


class ModelPaper:
    """计划开关只控制接收新信号。原有委托、止损和到期处理继续结算。"""

    def __init__(self, root: Path):
        self.book = ModelBook(root)
        self.file = root / FILE

    def read(self) -> dict:
        settings = self.book.settings()
        snapshot = self.book.latest()
        if not snapshot:
            accounts = [account(k, {}, [], {}, []) for k in STRATEGIES] if settings["started"] else []
            snapshot = dict(day=None, accounts=accounts, message="等待启用后首次收盘训练")
        if not settings["enabled"]:
            snapshot["message"] = "暂停接收新信号，原委托与持仓继续按核验日线结算" if settings["started"] else "请在计划任务开启模型模拟盘"
        return dict(enabled=settings["enabled"], started=settings["started"], **snapshot)

    def sync(self, moment: datetime) -> str:
        settings = self.book.settings()
        if not settings["started"]:
            return "模型模拟盘未开启"
        now = moment.astimezone(CN)
        artifact = json.loads(self.file.read_bytes())
        report = artifact["report"]
        end = report["data_end"]
        if end < settings["started"][:10]:
            return "等待启用后的核验日，不补买历史信号"
        if artifact.get("revision") != REVISION or not report.get("full"):
            raise ValueError("缺少当前版本的完整策略报告")
        days = self.book.market.verified_days(CUTOFF)
        if not days or end != days[-1] or end > now.date().isoformat():
            raise ValueError("训练截止日与行情核验日不一致")
        sent = self.book.orders()
        if end in sent:
            return "已处理当日模型委托，不重复挂单"
        if sent and max(sent) > end:
            raise ValueError("模型模拟日期回退")
        dates = [d for d in days if d >= settings["started"][:10]]
        if not set(sent).issubset(dates):
            raise ValueError("模型模拟盘历史日历缺失")
        created = datetime.fromisoformat(report["created"]).astimezone(CN)
        accept = (settings["enabled"] and created.date() == now.date() and created.date().isoformat() == end
                  and created.time() >= time(15) and created <= now
                  and created.strftime("%Y-%m-%d %H:%M:%S") >= settings["resumed"])
        if end == now.date().isoformat() and now.time() < time(15):
            raise ValueError("当日尚未收盘")
        proof = artifact["rotation_evidence"]["orders"]
        candidates = {r["code"]: r for r in report["full"]["rotation"]["candidates"]}
        codes = {r["code"] for plans in sent.values() for rows in plans.values() for r in rows}
        tape = self.book.tape(dates, codes | set(candidates))
        accounts, orders = [], {}
        for key in STRATEGIES:
            picks = []
            for code in proof[key].get(end, []) if accept else []:
                r = candidates.get(code)
                bar = tape.get((end,code))
                if (not r or r["day"] != end or not bar or not bar[3] or bar[4] or bar[5] <= 0
                        or not code.startswith(("00","60")) or not 2 <= r["price"] <= 10
                        or not 3 <= r["risk"] <= 6 or round(bar[1]*100) != round(r["price"]*100)):
                    raise ValueError("当日模型委托与已核验行情不符")
                picks.append(r)
            item = account(key, sent, dates, tape, picks)
            accounts.append(item)
            orders[key] = item["pending"]
        count = sum(map(len, orders.values()))
        message = f"{end} 共 {len(accounts)} 个模型账户，新增 {count} 笔模拟委托" if accept else f"{end} 只结算原有委托和持仓"
        snapshot = dict(day=end, accounts=accounts, message=message)
        self.book.record(now.isoformat(), REVISION, orders, snapshot)
        return message
