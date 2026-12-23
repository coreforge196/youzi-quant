"""活跃强股。量价准入独立于买入榜，只把已公开的营业部记录用作旁证。"""
from collections import defaultdict
from pathlib import Path

from youzi_quant.repositories import active_desks
from youzi_quant.repositories.increment import Increment
from youzi_quant.screening.universe import risk_name
from youzi_quant.schemas.settings import PricePlan


def participation(rows: list[dict]) -> dict:
    """单日买方席位不能证明个人身份或净流入。去重后按不同交易日计数。"""
    stocks = defaultdict(set)
    events = {}
    for row in rows:
        name = row["OPERATEDEPT_NAME"] or ""
        reason = row["EXPLANATION"] or ""
        branch = row["OPERATEDEPT_CODE"]
        code = row["SECURITY_CODE"]
        if not branch or not code or not code.startswith(("00","60")):
            continue
        if not ("营业部" in name or "分公司" in name) or any(
            flag in name for flag in ("机构专用","股通","交易单元","专用席位")
        ):
            continue
        if not reason or any(flag in reason for flag in ("连续","累计","交易日内")):
            continue
        if not row["BUY"] or float(row["BUY"])<=0:
            continue
        day = row["TRADE_DATE"][:10]
        stocks[branch].add(code)
        events[code,day,branch] = name
    by_code = defaultdict(list)
    for (code,day,branch),name in sorted(events.items(),reverse=True):
        if len(stocks[branch])>=3:
            by_code[code].append(dict(day=day,name=name,stocks=len(stocks[branch])))
    return by_code


def strength(series: list) -> dict | None:
    """先识别反复放量走强、当前仍靠近高点且涨幅有限的股票。"""
    if len(series)!=20 or risk_name(series[-1][0]):
        return None
    if any(a[1]!=b[2] for a,b in zip(series,series[1:])):
        return None
    prices = [r[1] for r in series]
    close = prices[-1]
    total = sum(prices)
    active = sum(price*100>=pc*103 and amount>=1e8 for _,price,pc,amount in series)
    recent = sum(row[3] for row in series[-5:])/5e8
    if active<2 or recent<1 or close*20<total or sum(prices[-5:])*4<total:
        return None
    if close*100<max(prices)*92 or not series[0][2]*100<=close*100<=series[0][2]*120:
        return None
    if close*100>prices[-6]*108 or close*100>=series[-1][2]*103:
        return None
    return dict(name=series[-1][0],price=close/100,active=active,amount=round(recent,2),
                r5=round((close/prices[-6]-1)*100,2),r20=round((close/series[0][2]-1)*100,2),
                distance=round((1-close/max(prices))*100,2))


def board(root: Path, prior: str, plan: PricePlan) -> dict:
    """不在盘中请求外部榜单。缺报披露覆盖并停用榜单排序。"""
    days = active_desks.window(root,prior)
    result = dict(end=prior,start=days[0] if days else None,covered=0,rows=[])
    if not days:
        return result
    records = []
    for day in days:
        try:
            records.extend(active_desks.read(root,day))
            result["covered"] += 1
        except (OSError,TypeError,KeyError,ValueError):
            continue
    public = participation(records) if result["covered"]==20 else {}
    for code,series in active_desks.bars(root,days).items():
        if plan.rejection(series[-1][1]):
            continue
        row = strength(series)
        if row is None:
            continue
        evidence = public.get(code,[])
        count = len({r["day"] for r in evidence}) if result["covered"]==20 else None
        result["rows"].append(dict(row,code=code,buy_days=count,evidence=evidence))
    result["rows"].sort(key=lambda row:(-(row["buy_days"] or 0),-row["active"],row["distance"],row["code"]))
    return result


def latest(root: Path, plan: PricePlan) -> dict:
    scope = Increment(root/"ashare_pit.duckdb").active_universe()
    if not scope:
        return dict(end=None,start=None,covered=0,rows=[])
    return board(root,scope[0],plan)
