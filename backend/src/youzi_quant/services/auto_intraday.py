"""按账户处理定时扫描新确认的突破，只允许本地模拟。"""
import datetime as dt
import logging

from youzi_quant.schemas.paper import IntradayPlan, IntradayBuy
from youzi_quant.services import entry, paper_intraday
from youzi_quant.services.auto_buy import MAX_STOCKS
from youzi_quant.services.discovery import Discovery
from youzi_quant.services.flow_selection import FlowSelection, quarter, recorded_before_open
from youzi_quant.services.paper import PaperDesk, balance, reserve


FLOW_END = dt.time(9, 40)
TRIGGERS = {"prelaunch": "启动前转突破", "breakout": "缩量突破确认", "momentum": "盘中转强", "flow": "逆势补位"}


def full_shares(available: int, limit: int) -> int:
    """限价和资金均为分，按模拟买费精确取最大整手数。"""
    lots = min(10_000, available // (100 * limit))
    while lots > 0 and reserve({"shares":lots*100, "limit":limit}) > available:
        lots -= 1
    return 100*max(0, lots)


def eligible(report: dict, data: dict, occupied: set[str]) -> tuple[list[dict], str]:
    """把页面两轮确认与账户过滤分开计数，保留跳过原因。"""
    trigger = data.get("intraday_trigger", "prelaunch")
    confirmed = [r for r in report["rows"] if r["state"] == "模拟触发"]
    candidates = [r for r in confirmed if trigger != "prelaunch" or r.get("from_prelaunch")]
    fresh = [r for r in candidates if r["code"] not in occupied]
    picks = [r for r in fresh if data["minimum"] <= round(r["price"]*100) <= data["maximum"]]
    message = f"{TRIGGERS[trigger]} · 两轮确认 {len(confirmed)} 只"
    if trigger == "prelaunch":
        message += f"，其中上轮启动前观察 {len(candidates)} 只"
    if len(candidates) != len(fresh):
        message += f"，持仓或挂单排除 {len(candidates)-len(fresh)} 只"
    if len(fresh) != len(picks):
        message += f"，价格越界 {len(fresh)-len(picks)} 只"
    if data.get("single_full"):
        picks = [row for row in picks if row.get("strength")]
        message += f"，活跃强股 {len(picks)} 只"
    if not confirmed and report.get("warning"):
        message += "，" + report["warning"]
    return picks, message


class IntradayBuyer:
    """复用盘中撮合与账户版本校验，不读取收盘策略的订阅状态。"""

    def __init__(self, desk: PaperDesk, discovery: Discovery, flow: FlowSelection):
        self.flow = flow
        self.desk = desk
        self.discovery = discovery
        self.repo = discovery.repo

    def configure(self, account: int, request: IntradayPlan) -> None:
        data = self.desk.current(account, request.version)
        stamp = paper_intraday.now().strftime("%Y-%m-%d %H:%M:%S")
        if request.enabled:
            if data.get("auto_buy"):
                raise ValueError("请先关闭本账户的收盘自动买入，再开启盘中自动买入")
            if any(o["state"] == "pending" and o.get("source") == "auto" for o in data["orders"]):
                raise ValueError("还有收盘自动委托，请先在模拟盘的「委托」中处理")
            if not self.discovery.store.enabled():
                raise ValueError("请先开启盘中发现")
            if self.desk.store.days()[-1:] != [data["day"]]:
                raise ValueError("请先将账户推进至最新核验日")
            single_full = data.get("single_full", False) if request.single_full is None else request.single_full
            if single_full and (len(data["positions"]) > 1 or any(o["state"] == "pending" for o in data["orders"])):
                raise ValueError("单股全仓需要先处理旧委托，持仓不能超过一只")
            trigger = request.trigger or data.get("intraday_trigger", "prelaunch")
            if trigger == "flow":
                if not single_full:
                    raise ValueError("逆势补位仅支持单股全仓")
                result = self.flow.latest(paper_intraday.now())
                if not result["ready"]:
                    raise ValueError(result["reason"])
            data["single_full"] = single_full
            data["intraday_trigger"] = trigger
            data["intraday_since"] = stamp
        if not request.enabled or data["intraday_trigger"] != "flow":
            for pos in data["positions"].values():
                pos.pop("exit_plan", None)
        data["auto_intraday"] = request.enabled
        self.desk.store.save(data)
        job = self.repo.start("auto_intraday", stamp, origin="config", account=account)
        sizing = "单股全仓，仅买首名，不递补" if data.get("single_full") else "每次一手"
        if not request.enabled:
            message = "已关闭，已成交持仓保留"
        elif data["intraday_trigger"] == "flow":
            message = "已开启逆势补位 · 单股全仓，次日 09:30–09:40 等待新扫描，未成交不递补，新仓按智能止盈模拟退出"
        else:
            message = f"已开启{TRIGGERS[data['intraday_trigger']]} · {sizing}，等待后续两轮新扫描"
        self.repo.update(job, message, "success")

    def run(self) -> None:
        if not self.discovery.store.enabled():
            return
        for wallet in self.desk.store.accounts():
            if not wallet["auto_intraday"]:
                continue
            account = wallet["id"]
            moment = paper_intraday.now()
            if wallet["intraday_trigger"] == "flow" and moment.time() >= FLOW_END:
                continue
            job = self.repo.start("auto_intraday", moment.strftime("%Y-%m-%d %H:%M:%S"),
                                  origin="scheduled", account=account)
            try:
                message = self.attempt(account, moment)
                state = "success"
            except (LookupError, ValueError) as exc:
                message, state = str(exc), "failed"
            except Exception:
                logging.exception("盘中自动模拟失败，账户 %s", account)
                message, state = "模拟异常，请核对账户和服务日志", "failed"
            self.repo.update(job, message, state)

    def _flow_order(self, data: dict, moment: dt.datetime) -> str:
        """只用上一交易日冻结的首名。扫描提供时点，新报价决定是否能成交。"""
        if not data.get("single_full") or data.get("auto_buy"):
            raise ValueError("逆势补位仅支持独立的盘中单股全仓计划")
        if not dt.time(9, 30) <= moment.time() < FLOW_END:
            return "逆势补位只在 09:30–09:40 核验，错过不补买"
        today = moment.date().isoformat()
        scan = self.discovery.store.latest(self.discovery.scope(self.discovery.plan()), today)
        if not scan or scan["day"] != today or scan["observed"] <= data["intraday_since"]:
            return "逆势补位等待开启后的当日新扫描"
        observed = dt.datetime.fromisoformat(scan["observed"]).replace(tzinfo=moment.tzinfo)
        if (observed.date() != moment.date() or observed.time() < dt.time(9, 30)
                or not 0 <= (moment - observed).total_seconds() < 180):
            return "逆势补位等待开盘后的有效新扫描"
        if scan["prior"] != data["day"]:
            return f"逆势补位需要先同步账户至 {scan['prior']}"
        if any(o.get("model") == "flow" and o["day"] == today for o in data["orders"]):
            return "逆势补位今日已成交，不重复买入"
        result = self.flow.latest(moment, prior=scan["prior"])
        if not result["ready"]:
            raise ValueError(result["reason"])
        if result.get("strategy") == "fill" and quarter(today) != quarter(result["day"]):
            return "跨季度不沿用上一季的首名"
        pick = result["pick"]
        label = f"逆势补位 · {result['day']}"
        if not pick:
            return f"{label} 空仓 · {result['reason']}"
        code = pick["code"]
        previous = round(pick["price"] * 100)
        lower = max(100, data["minimum"], (previous * 9 + 5) // 10 + 1)
        upper = min(1000, data["maximum"], previous * 101 // 100 - 1)
        if lower > upper or not data["minimum"] <= previous <= data["maximum"]:
            return f"{label} {code} 超出账户买入范围，不递补"
        shares = full_shares(balance(data)["available"], upper)
        if not shares:
            return f"{label} {code} 可用资金不足一手及费用，不递补"
        deadline = moment.replace(hour=9, minute=40, second=0, microsecond=0)
        expires = min(deadline, observed + dt.timedelta(seconds=180))
        if paper_intraday.now() >= expires or not self.discovery.store.enabled():
            return f"{label} 计划已暂停或核验窗口已结束"
        timely = recorded_before_open(dt.datetime.fromisoformat(result["created"]), today)
        signal = dict(model="flow", smart_exit=result.get("strategy") == "fill", model_day=result["day"], model_digest=result["model_digest"],
                      model_created=result["created"], recorded_before_open=timely,
                      score=pick["score"], previous=previous, scan_id=scan["id"], floor=lower, cap=upper,
                      stamp=observed, expires=expires,
                      enabled=self.discovery.store.enabled)
        order = IntradayBuy(version=data["version"], code=code, shares=shares, limit=upper)
        try:
            item = paper_intraday.buy(self.desk, data["id"], order, signal=signal)
        except (LookupError, ValueError) as exc:
            self.desk.current(data["id"], data["version"])
            return f"{label} {code} · {exc}，不递补"
        summary = paper_intraday.flow_fill_summary(item)
        details = f"，{summary}" if summary else ""
        note = "" if timely else "，首名记录迟到，不计入前瞻"
        return f"{label} {code} 盘中模拟买入 {shares} 股，成交价 {item['price']/100:.2f} 元{details}{note}"

    def attempt(self, account: int, moment: dt.datetime) -> str:
        data = self.desk.store.get(account)
        if not data.get("auto_intraday") or not self.discovery.store.enabled():
            return "已暂停"
        try:
            paper_intraday.period(moment)
        except ValueError:
            return "当前不在盘中模拟时段"
        if not any(o["state"] == "pending" for o in data["orders"]) and self.desk.store.following(data["day"]):
            self.desk.sync_settled(account, data["version"])
            data = self.desk.store.get(account)
            if not data.get("auto_intraday"):
                return "已暂停"
        occupied = set(data["positions"])
        occupied.update(o["code"] for o in data["orders"] if o["state"] == "pending")
        if data.get("single_full") and occupied:
            return "单股全仓已有持仓或委托，清仓后再自动买入"
        if len(occupied) >= MAX_STOCKS:
            return f"已达三只上限，持仓 {len(data['positions'])} 只，另有 {len(occupied)-len(data['positions'])} 只挂单占位，请查看模拟盘"
        trigger = data.get("intraday_trigger", "prelaunch")
        if trigger == "flow":
            return self._flow_order(data, moment)
        report = entry.read(self.discovery, "momentum" if trigger == "momentum" else "breakout", moment)
        if not report.get("previous_scan") or report["previous_scan"] <= data["intraday_since"]:
            return "等待开启后的两轮有效观察"
        if report["prior"] != data["day"]:
            return f"账户尚未结算至 {report['prior']}，跳过"
        if any(o.get("scan_id") == report["scan_id"] and o.get("source") == "auto_intraday"
               for o in data["orders"]):
            return "本轮已模拟成交，跳过"
        picks, summary = eligible(report, data, occupied)
        if not picks:
            return summary + "，本轮未下单"
        if data.get("single_full"):
            # 与盘中触发列表的默认顺序一致，首选未成交就等下一轮。
            picks = picks[:1]
            proof = picks[0]["strength"]
            times = proof["buy_days"]
            public = "榜单未齐" if times is None else f"活跃营业部买入榜 {times} 日"
            summary += f"，仅核验首名 {picks[0]['code']}，不递补 · 强势 {proof['active']} 日 · {public}"
        elif trigger == "momentum":
            picks.sort(key=lambda r: (-(r.get("score") or 0), r["code"]))
        else:
            picks.sort(key=lambda r: (r["price"]/r["pressure"], r["ratio"], r["code"]))
        # 每只一手模式才允许依次核验最多三只，版本冲突立即停止。
        rejected = []
        for row in picks[:3]:
            current = paper_intraday.now()
            if current.date() != moment.date() or (current - moment).total_seconds() >= 60:
                rejected.append("已到本轮核验时限")
                break
            if not self.discovery.store.enabled():
                return "盘中发现已暂停"
            self.desk.current(account, data["version"])
            stamp = dt.datetime.fromisoformat(report["day"]+" "+row["time"]).replace(tzinfo=moment.tzinfo)
            signal = dict(stamp=stamp, expires=stamp+dt.timedelta(seconds=180), scan_id=report["scan_id"],
                          floor=round(row["floor"]*100), cap=round(row["cap"]*100))
            limit = round(row["price"]*100)
            shares = full_shares(balance(data)["available"], limit) if data.get("single_full") else 100
            if not shares:
                rejected.append(f"{row['code']} 可用资金不足一手及买费")
                continue
            order = IntradayBuy(version=data["version"], code=row["code"], shares=shares, limit=limit)
            try:
                item = paper_intraday.buy(self.desk, account, order, signal=signal)
            except (ValueError, LookupError) as exc:
                self.desk.current(account, data["version"])
                rejected.append(f"{order.code} {exc}")
                continue
            result = f"{order.code} 盘中模拟买入 {item['shares']} 股，成交价 {item['price']/100:.2f} 元"
            return " · ".join([summary, result, *rejected])
        if data.get("single_full"):
            return " · ".join([summary, *rejected, "本轮未成交"])
        raise ValueError(" · ".join([summary, *rejected]))
