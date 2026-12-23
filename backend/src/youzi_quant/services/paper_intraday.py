"""限价盘中模拟买卖。只用提交后服务端重新核验的成交快照。"""
import datetime as dt
from time import sleep
from typing import Literal

from youzi_quant.schemas.paper import IntradayBuy
from youzi_quant.screening import quotes
from youzi_quant.services.discovery import market_days
from youzi_quant.services.intraday import validated
from youzi_quant.services import smart_exit
from youzi_quant.services.paper import PaperDesk, balance, check_manual_buy, reserve


def now() -> dt.datetime:
    return dt.datetime.now(quotes.CN)


def period(moment: dt.datetime) -> int:
    clock = moment.time()
    if moment.weekday() < 5:
        if dt.time(9, 30) <= clock < dt.time(11, 30):
            return 1
        if dt.time(13) <= clock < dt.time(14, 57):
            return 2
    raise ValueError("盘中模拟仅在交易日 09:30–11:30、13:00–14:57 开放，结束时刻不含在内")


def snapshot(code: str, previous: int, start: dt.datetime) -> dict:
    try:
        rows = quotes.quote_rows([code], timeout=4)
    except (OSError, UnicodeError, RuntimeError) as exc:
        raise ValueError("盘中报价暂时不可用") from exc
    moment = now()
    if moment.date() != start.date() or period(moment) != period(start):
        raise ValueError("跨交易时段，请重新提交")
    for row in rows:
        if len(row) < 35 or row[2] != code:
            continue
        tick = validated(row, previous/100, moment)
        if not tick:
            continue
        stamp = dt.datetime.strptime(row[30], "%Y%m%d%H%M%S").replace(tzinfo=quotes.CN)
        if not 0 <= (moment-stamp).total_seconds() <= 30 or period(stamp) != period(start):
            continue
        price = round(tick["price"]*100)
        if not (previous*9+5)//10 < price < (previous*11+5)//10:
            raise ValueError("报价触及估算涨跌停，暂停模拟")
        return dict(price=price, stamp=stamp, volume=int(row[6]), name=row[1].strip(),
                    opening=round(float(row[5]) * 100), peak=tick["peak"])
    raise ValueError("未取得 30 秒内可核验的当日报价，请检查昨收、风险状态或稍后刷新")


Side = Literal["buy", "sell"]


def prepare(desk: PaperDesk, data: dict, code: str, start: dt.datetime, side: Side) -> tuple[dict, dict]:
    """核对上一交易日和当日快照，买入价格区间不限制卖出。"""
    period(start)
    prior, today = market_days(start.date())
    following = desk.store.next_session(prior)
    if prior != data["day"] or data.get("intraday_day", today) != today:
        raise ValueError(f"请先同步账户至 {prior}。若缺少昨收，请增量更新沪深日线")
    if following and (following["day"] != today or following["ready"]):
        raise ValueError("账户交易日期与已核验行情冲突，请核对本机日期")
    if any(o["code"] == code and o["state"] == "pending" for o in data["orders"]):
        raise ValueError("该股票有旧委托，请先在「委托」中撤单")
    if side == "buy":
        scope = desk.store.market.active_universe()
        if scope is not None and code not in scope[1]:
            raise ValueError("股票不在最新核验的上市名单中，暂停模拟买入")
    quote = desk.quote(data, code, check_price=False)
    if quote["reason"]:
        raise ValueError(quote["reason"])
    first = snapshot(code, quote["close"], start)
    if side == "buy" and not data["minimum"] <= first["price"] <= data["maximum"]:
        raise ValueError("现价超出账户买入范围")
    return quote, first


def preview(desk: PaperDesk, account: int, code: str, side: Side = "buy") -> dict:
    quote, tick = prepare(desk, desk.store.get(account), code, now(), side)
    return dict(quote, close=tick["price"], name=tick["name"], observed=tick["stamp"].isoformat(timespec="seconds"))


def buy(desk: PaperDesk, account: int, request: IntradayBuy, *, signal: dict | None = None) -> dict:
    return execute(desk, account, request, "buy", signal)


def flow_fill_summary(item: dict) -> str:
    """供量价模拟成交说明和计划日志共用。旧单无核验用时，不能补算为零。"""
    if "verification_seconds" not in item:
        return ""
    deviation = (item["price"] - item["opening"]) / item["opening"]
    added = (item["volume"] - item["initial_volume"]) * 100
    return f"较开盘 {deviation:+.2%}，核验 {item['verification_seconds']:g} 秒，新增 {added:,} 股"


def execute(desk: PaperDesk, account: int, request: IntradayBuy, side: Side, signal: dict | None = None) -> dict:
    """按提交后的新增成交整笔模拟，版本冲突或报价失效时不保存。"""
    start = now()
    data = desk.current(account, request.version)
    item = request.model_dump(exclude={"version"})
    if side == "buy":
        if signal is None:
            check_manual_buy(data)
        if not data["minimum"] <= request.limit <= data["maximum"]:
            raise ValueError("限价超出账户价格范围")
        if reserve(item) > balance(data)["available"]:
            raise ValueError("扣除冻结和费用后可用资金不足")
    else:
        if signal is not None:
            raise ValueError("不支持自动卖出")
        available = next((p["available"] for p in balance(data)["holdings"] if p["code"] == request.code), 0)
        if request.shares > available:
            raise ValueError(f"可卖 {available} 股，今日买入的股份下一交易日才可卖")
    quote, first = prepare(desk, data, request.code, start, side)
    flow = signal is not None and signal.get("model") == "flow"

    def check_signal(tick: dict) -> None:
        if side == "sell" and tick["price"] < request.limit:
            raise ValueError("当前报价低于卖出限价，未成交")
        if side == "buy" and not data["minimum"] <= tick["price"] <= request.limit:
            if flow and tick["price"] > request.limit:
                raise ValueError(f"报价 {tick['price']/100:.2f} 元高于限价 {request.limit/100:.2f} 元，未成交")
            raise ValueError("当前报价超出买入限价或账户范围，未成交")
        if signal is None:
            return
        if flow:
            if (data.get("intraday_trigger") != "flow" or not data.get("single_full")
                    or data["day"] != signal["model_day"] or quote["close"] != signal["previous"]
                    or not signal["enabled"]() or now() >= signal["expires"]):
                raise ValueError("量价信号、账户或买入时段已变化")
            if tick["opening"] != first["opening"]:
                raise ValueError("两次报价的开盘价不一致，未成交")
            if not signal["floor"] <= tick["opening"] <= signal["cap"]:
                raise ValueError(f"开盘价 {tick['opening']/100:.2f} 元超出买入区间 "
                                 f"{signal['floor']/100:.2f}–{signal['cap']/100:.2f} 元，未成交")
        if not data.get("auto_intraday") or not signal["floor"] <= tick["price"] <= signal["cap"]:
            raise ValueError("报价已离开自动买入范围，未成交")
        # 量价信号取自昨收。首次报价可略早于整轮扫描完成，最终还须有提交后的足量成交。
        before_scan = tick["stamp"] < signal["stamp"] and signal.get("model") != "flow"
        if flow and tick["peak"] >= 3:
            raise ValueError(f"日内拉升已达 {tick['peak']:.2f}%，触及 3% 上限，未成交")
        if tick["peak"] >= 3 or before_scan or now() > signal["expires"]:
            raise ValueError("日内拉升或报价时间不符合要求，未成交")

    check_signal(first)
    added_shares = None
    for _ in range(8):
        sleep(3)
        tick = snapshot(request.code, quote["close"], start)
        check_signal(tick)
        if tick["stamp"] <= max(start, first["stamp"]):
            continue
        added_shares = (tick["volume"] - first["volume"]) * 100
        if added_shares >= request.shares:
            break
    else:
        if flow:
            if added_shares is None:
                raise ValueError("未取得提交后更新的报价，未成交")
            if added_shares < 0:
                raise ValueError("累计成交量回退，无法核验新增成交，未成交")
            raise ValueError(f"未核验到足量成交，新增 {added_shares:,} 股，需 {request.shares:,} 股")
        raise ValueError("提交后未核验到足量新增成交，本次未挂单，请刷新后重试")
    day = start.date().isoformat()
    item.update(id=len(data["orders"])+1, name=tick["name"], source="intraday", side=side,
                day=day, settled=day, submitted=start.isoformat(), observed=tick["stamp"].isoformat(),
                initial_volume=first["volume"], volume=tick["volume"])
    desk.fill(data, item, tick["price"])
    item["reason"] = tick["stamp"].strftime("%H:%M:%S") + " 盘中模拟成交"
    if signal is not None:
        item.update(source="auto_intraday", scan_id=signal["scan_id"], signal_time=signal["stamp"].isoformat())
        if flow:
            # 报价时间来自行情源，用时按本机从提交到复核计算。价格为分，最高涨幅单位为百分点。
            item.update(model="flow", model_day=signal["model_day"], model_digest=signal["model_digest"],
                        model_score=signal["score"], opening=tick["opening"],
                        initial_observed=first["stamp"].isoformat(), initial_price=first["price"],
                        initial_peak=first["peak"], peak=tick["peak"],
                        verification_seconds=round((now() - start).total_seconds(), 1),
                        model_created=signal["model_created"], recorded_before_open=signal["recorded_before_open"])
            item["reason"] = f"{tick['stamp']:%H:%M:%S} 逆势补位 {signal['model_day']} · {flow_fill_summary(item)}"
            if not item["recorded_before_open"]:
                item["reason"] += " · 首名记录迟到，不计入前瞻"
    data["orders"].append(item)
    pos = data["positions"].get(request.code)
    if pos:
        pos.update(name=tick["name"], close=tick["price"], suspended=False, prior_close=quote["close"])
        if side == "buy":
            pos["locked_today"] = pos.get("locked_today", 0) + request.shares
            if flow and signal.get("smart_exit"):
                pos["exit_plan"] = smart_exit.start(item)
                item["exit_policy"] = smart_exit.VERSION
                item["reason"] += " · 智能止盈"
    data["intraday_day"] = day
    desk.store.save(data)
    return item
