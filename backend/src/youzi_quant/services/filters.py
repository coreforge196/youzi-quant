"""单日条件选股。对照和试算使用同一份时点输入，不修改正式信号。"""
import datetime as dt
import json
from fractions import Fraction

from youzi_quant.repositories.archive import main_board
from youzi_quant.repositories.repository import Repository
from youzi_quant.repositories.increment import Increment
from youzi_quant.schemas.filters import Filters, Scan
from youzi_quant.schemas.settings import PricePlan
from youzi_quant.screening import screen
from youzi_quant.screening.universe import board_reason


def historical_pool(repo: Repository, day: dt.date, plan: PricePlan | None = None) -> tuple[dict, list, list]:
    """按历史状态逐日检查可用性，简称只展示，不参与信号。"""
    days, members, rows = main_board(repo.root / "ashare_pit.duckdb", day)
    bars: dict[str, dict] = {}
    for code, date, price, pc, amount, volume, trading, st in rows:
        daily = bars.setdefault(code, {})
        key = date.isoformat()
        if key in daily:
            raise ValueError("历史日线存在重复记录")
        if trading != 1 or not all(v and v > 0 for v in (price, pc, amount, volume)):
            daily[key] = None
        else:
            daily[key] = [round(price*100), round(pc*100), amount/10000, st, volume]
    eligible, excluded = [], []
    for code, name, listed in members:
        daily = bars.get(code, {})
        if outside := board_reason(code):
            reason = outside
        elif (day - listed).days < 90:
            reason = "上市不足 90 天"
        elif any(not daily.get(d) for d in days):
            reason = "近 10 日停牌、缺失或无成交"
        elif any(daily[d][3] == 1 for d in days):
            reason = "近 10 日有 ST 风险标记"
        elif any(daily[d][3] != 0 for d in days):
            reason = "近 10 日风险状态缺失"
        elif plan and (failure := plan.rejection(daily[days[-1]][0])):
            reason = failure
        elif not plan and daily[days[-1]][0] < 200:
            reason = "收盘低于 2 元"
        else:
            limits = [d for d in days[-6:-1] if (dt.date.fromisoformat(d) - listed).days >= 90
                      and daily[d][0] == (daily[d][1]*11+5)//10]
            eligible.append((code, name, "", limits))
            continue
        excluded.append([days[-1], code, name, reason, "未入选"])
    if not members or not any(b.get(days[-1]) for b in bars.values()):
        raise ValueError("历史库缺少该交易日的有效主板行情")
    return {"days": days, "bars": bars}, eligible, excluded


def first_failure(rule: Filters, row: dict, change: Fraction, prev: Fraction,
                  ratio: Fraction | None) -> str:
    """按固定顺序检查未舍入指标，每只股票只计一次排除原因。"""
    if rule.limit_up and not row["count"]:
        return "此前 5 日无核验涨停"
    if row["avg"] < rule.turnover:
        return "近 5 日均额不足"
    if not Fraction(str(rule.minimum)) <= change <= Fraction(str(rule.maximum)):
        return "当日涨跌幅超出区间"
    if prev < Fraction(str(rule.previous)):
        return "此前 5 日涨幅不足"
    if rule.volume != "any":
        if ratio is None:
            return "成交量缺失或无效"
        threshold = Fraction(str(rule.multiple))
        if rule.volume == "below" and ratio >= threshold:
            return "成交量未低于设定倍数"
        if rule.volume == "at_least" and ratio < threshold:
            return "成交量未达到设定倍数"
    return ""


def scan(repo: Repository, request: Scan) -> dict:
    """使用同一批次计算原始对照及试算，返回池内所有代码和首个排除原因。"""
    plan = repo.price_plan()
    if request.day:
        pack, eligible, excluded = historical_pool(repo, request.day, plan)
        record = None
    else:
        record = repo.selection_detail(request.batch)
        if record is None:
            raise LookupError("未找到已发布的选股批次")
        pack = repo.pack(request.batch)
        eligible, excluded, _, _ = screen.verified_pool(pack, plan)

    days = pack["days"]
    baseline = Filters()
    rows = [dict(code=c, name=name, reason=reason, base_reason=reason, base=False, rank=None)
            for _, c, name, reason, _ in excluded]
    measured = []
    for code, name, sector, limits in eligible:
        bars = pack["bars"][code]
        item, change, prev = screen.metrics(days, bars, code, name, sector, limits)
        volumes = [bars[d][-1] for d in days[-6:]]
        ratio = None
        if all(v is not None and v > 0 for v in volumes):
            ratio = Fraction(5*volumes[-1], sum(volumes[:-1]))
        reason = first_failure(request.filters, item, change, prev, ratio)
        base_reason = first_failure(baseline, item, change, prev, ratio)
        item.update(reason=reason, base_reason=base_reason, base=not base_reason, rank=None,
                    ratio=float(ratio) if ratio is not None else None)
        measured.append(item)
    measured.sort(key=screen.sortkey)
    control = [r["code"] for r in measured if r["base"]]
    if record:
        stored = json.loads(record["result"])
        if plan:
            # 原版存档按原价格门槛核对，个人对照与试算共用当前价格区间。
            control = [r["code"] for r in screen.evaluate(pack)["picks"]]
        if (days[-1] != stored["date"] or len(rows)+len(measured) != stored["total"]
                or control != [r["code"] for r in stored["picks"]]):
            raise ValueError("原规则复算与归档不一致，停止比较")
    scope = Increment(repo.root/"ashare_pit.duckdb").active_universe()
    if scope is not None and days[-1] >= scope[0]:
        measured = [r for r in measured if r["code"] in scope[1]]
        rows = [r for r in rows if r["code"] in scope[1]]
    rank = 0
    for item in measured:
        if not item["reason"]:
            rank += 1
            item["rank"] = rank
    return {"date": days[-1], "batch": request.batch, "filters": request.filters, "plan": plan,
            "rows": measured + rows}
