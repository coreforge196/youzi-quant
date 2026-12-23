"""两轮快照确认，仅生成可解释的研究状态，不连接委托系统。"""
from datetime import datetime
from typing import Literal

from youzi_quant.services import active_flow

Strategy = Literal["momentum", "rebound", "breakout"]


def session(clock: str) -> int:
    if "09:30:00" <= clock <= "11:30:00":
        return 1
    if "13:00:00" <= clock < "15:00:00":
        return 2
    return 0


def seconds(clock: str) -> int:
    h, m, s = map(int, clock.split(":"))
    return h*3600 + m*60 + s


def candidates(scan: dict, strategy: Strategy) -> dict:
    if strategy == "breakout":
        return {item["code"]: item for item in scan.get("study", {}).get("shapes", [])}
    return {code: row["current"] for code, row in scan["rows"].items()
            if strategy != "rebound" or row["tracked"]}


def evaluate(stock: dict, tick: dict | None, old: dict | None, scan: dict, prior: dict | None,
             strategy: Strategy, plan, clock: str) -> tuple[str, str]:
    if not tick or not tick.get("previous") or tick.get("peak") is None:
        return "缺数据", "缺少本轮可核验的行情或历史形态字段"
    price = round(tick["price"]*100)
    previous = round(tick["previous"]*100)
    ceiling = (previous*103+99)//100
    breakout = strategy == "breakout"
    if breakout:
        floor = round(tick["pressure"]*100)+1
        stock.update(pressure=tick["pressure"], support=tick["support"], ratio=tick["ratio"])
    else:
        floor = max((previous*101+99)//100, round(tick["open"]*100)+1)
    floor = max(plan.min_fen, floor)
    cap = min(plan.max_fen, ceiling-1)
    stock.update(floor=floor/100, cap=cap/100, peak_limit=ceiling/100)
    if tick["peak"] >= 3:
        return "已失效", "日内曾拉升至少 3%，回落也不再触发"
    if price > cap or price < plan.min_fen or floor > cap:
        return "已失效", "价格范围内已无有效区间，或现价越界"
    if breakout and tick["state"] in ("跌破支撑", "突破回落"):
        return "已失效", tick["state"]
    if not breakout and (price < floor or scan["rows"][stock["code"]]["state"] != "active"):
        return "已失效", "价格已不满足高于开盘且较昨收上涨至少 1% 的条件"
    current_time = tick["time"]
    now = session(clock)
    if not now:
        if "11:30:00" < clock < "13:00:00":
            return "仅回看", "午间休市，午后重新核对两轮报价"
        return "仅回看", "当前展示历史报价，连续交易时段再确认"
    if session(current_time) != now or session(scan["observed"][11:19]) != now:
        return "需刷新", "报价或扫描来自其他时段，需本时段的新快照"
    age = seconds(clock)-seconds(current_time)
    if not 0 <= age <= 180:
        return "需刷新", "报价超过三分钟或时间异常，请重新扫描"
    stock["valid_for"] = min(181-age, (41401 if now == 1 else 54000)-seconds(clock))
    if breakout and price < floor:
        return "待确认", "仍在整理，尚未突破五日收盘压力"
    if not prior or not old or not old.get("volume") or not tick.get("volume"):
        return "待确认", "需要上一轮和本轮都有可比的成交量"
    old_time = prior["observed"][11:]
    if (session(old_time) != now or session(old["time"]) != now
            or not 0 < seconds(scan["observed"][11:])-seconds(old_time) <= 600
            or not 0 <= seconds(old_time)-seconds(old["time"]) <= 180):
        return "待确认", "需要同一交易时段内相距不超过十分钟的两次扫描"
    if breakout:
        if old["state"] not in ("临近压力", "突破观察") or old["pressure"] != tick["pressure"]:
            return "待确认", "需要上轮临近或突破同一压力位"
    elif prior["rows"][stock["code"]]["state"] != "active":
        return "待确认", "上一轮未满足转强条件"
    stock.update(old_price=old["price"], old_time=old["time"])
    if current_time <= old_time or tick["volume"] <= old["volume"]:
        return "待确认", "尚无上轮扫描完成之后的新增成交证据"
    if tick["price"] < old["price"]:
        return "待确认", "本轮价格低于上轮，等待企稳"
    return "模拟触发", "两轮量增价稳，现价超过五日压力" if breakout else "两轮均满足转强条件，新增成交且价格未回落"


def before_breakout(tick: dict, prices: list[int]) -> bool:
    """只标记尚未越过五日压力、靠近二十日高点且前期涨幅受限的样本。"""
    if (len(prices) != 20 or tick.get("state") != "临近压力"
            or tick.get("peak") is None or not tick.get("previous")):
        return False
    last = round(tick["price"]*100)
    return (prices[-1] == round(tick["previous"]*100) and tick["peak"] < 3
            and last*100 <= prices[-5]*105 and last*100 <= prices[0]*112
            and last*100 <= min(prices[-19:])*115 and last*100 >= max(prices)*97
            and last <= max(prices[-5:]))


def read(discovery, strategy: Strategy, moment: datetime) -> dict:
    plan = discovery.plan()
    day = moment.date().isoformat()
    clock = moment.strftime("%H:%M:%S")
    pair = discovery.store.entry_pair(discovery.scope(plan), day)
    result = dict(day=day, clock=clock, band=[plan.min_fen/100, plan.max_fen/100],
                  session=session(clock), rows=[], observed=None, prior=None)
    if not pair:
        return result
    scan = pair[0]
    prior = pair[1] if len(pair)>1 else None
    result.update(observed=scan["observed"], prior=scan["prior"], valid=scan["valid"], total=scan["total"],
                  industry=scan.get("industry"), scan_id=scan["id"], previous_scan=prior["observed"] if prior else None)
    if strategy == "rebound" and not scan["tracked_available"]:
        return dict(result, warning="缺少开盘前已归档的上个交易日名单")
    if strategy == "breakout" and "study" not in scan:
        return dict(result, warning="该轮没有缩量形态，需重新扫描")
    windows = discovery.store.price_windows(scan["prior"]) if strategy == "breakout" else {}
    before = candidates(prior, strategy) if prior else {}
    for code, tick in candidates(scan, strategy).items():
        row = scan["rows"].get(code, {})
        stock = dict(code=code, name=(tick or row.get("initial", {})).get("name", code),
                     score=row.get("rating", {}).get("total"), price=tick and tick["price"],
                     time=tick and tick["time"], change=tick and tick["change"], peak=tick and tick.get("peak"),
                     opening=tick and tick.get("open"), previous=tick and tick.get("previous"))
        stock["state"], stock["reason"] = evaluate(stock, tick, before.get(code), scan, prior, strategy, plan, clock)
        if strategy == "breakout":
            stock["prelaunch"] = before_breakout(tick, windows.get(code, []))
            stock["from_prelaunch"] = (stock["state"] == "模拟触发"
                                       and before_breakout(before[code], windows.get(code, [])))
            if stock["prelaunch"] and stock["state"] == "待确认":
                stock["reason"] = "缩量接近压力，近五日和二十日涨幅受限，尚未突破。只观察，不视作进场。"
        result["rows"].append(stock)
    # 先做时点量价过滤，公开榜单仅作强股之间的优先级旁证。
    board = active_flow.board(discovery.repo.root, scan["prior"], plan)
    strength = {item["code"]:item for item in board["rows"]}
    result["active_coverage"] = board["covered"]
    for row in result["rows"]:
        proof = strength.get(row["code"])
        row["strength"] = None
        if proof and row["previous"] == proof["price"] and row["price"] and row["price"]>=proof["price"]:
            row["strength"] = {k:proof[k] for k in ("active","amount","buy_days","distance")}
    order = ["模拟触发", "待确认", "需刷新", "仅回看", "已失效", "缺数据"]
    def priority(row: dict) -> tuple:
        evidence = row["strength"] or {}
        repeated = (evidence.get("buy_days") or 0)>=2
        return (order.index(row["state"]), not bool(evidence), not repeated,
                -(row["score"] or 0), -evidence.get("active",0), row["code"])

    result["rows"].sort(key=priority)
    return result
