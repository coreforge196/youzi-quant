"""实验 15。按季冻结启动分类与收益回归，固定候选后分解退出及仓位效果。"""
from collections import defaultdict
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from account_return import THRESHOLD, fit_return, summarize
from launch_inputs import extract, save_inputs
from rotation_model import factors, labels
from youzi_quant.config import DATA
from youzi_quant.repositories.training_archive import archive
from youzi_quant.services.daily_target import measure
from youzi_quant.services.rotation import mapped_topics
from youzi_quant.services.short_portfolio import AccountRules, replay

FIXED = AccountRules(limit=103)
GROUPS = {
    "base": "原因子季度回归", "flow": "缩量与承接", "sector": "叠加行业强度",
    "confirm": "三日启动确认", "leader": "启动与龙头", "matched": "龙头同名额原序",
    "exit": "龙头＋动态退出", "size": "龙头＋动态仓位", "combined": "四项联合",
}


def breakout(row: dict, future: list[str], tape: dict) -> int | None:
    """只在三天都已结束、行情连续且昨收相接时生成分类标签。"""
    if len(future) != 3:
        return None
    anchor = previous = round(row["price"]*100)
    hit = False
    for day in future:
        bar = tape.get((day,row["code"]))
        if not bar or not bar[3] or round(bar[2]*100) != previous or min(bar[1],bar[5]) <= 0:
            return None
        previous = round(bar[1]*100)
        if previous > round(row["pressure"]*100) and previous*100 >= anchor*103:
            hit = True
    return int(hit)


def vector(row: dict, topics: list[dict]) -> list[float]:
    """价格、成交、行业和题材按顺序追加，便于在同样本上比较。"""
    names = mapped_topics(row["sector"])
    rank = next((t["rank"] for t in topics if t["name"] in names), None)
    extra = [*row["flow"], *row["peers_all"], rank]
    return factors(row,topics) + [np.nan if v is None else v for v in extra]


def is_leader(row: dict) -> bool:
    """同行过少时不把候选池第一名当成龙头。"""
    gain, amount, _, share, _ = row["peers_all"]
    return (gain is not None and amount is not None and gain >= .5 and amount >= .5
            and ((share is not None and share >= .5) or bool(row["topic"])))


def select(pool: list[dict]) -> dict:
    """在信号收盘冻结各组名单，名额对照只借用入选数量。"""
    picks = {}
    for field in ("base", "flow", "sector"):
        ordered = sorted((row for row in pool if row[field] > THRESHOLD), key=lambda r:-r[field])
        picks[field] = ordered[:3]
    confirmed = [row for row in ordered if row["launch"] >= .30]
    picks["confirm"] = confirmed[:3]
    picks["leader"] = [row for row in confirmed if is_leader(row)][:3]
    picks["matched"] = pool[:len(picks["leader"])]
    return picks


def predict(days: list[str], pools: dict, topics: dict, tape: dict) -> tuple:
    """训练标签的退出日或三日观察终点均严格早于该季度。"""
    returns = labels(days,pools,tape,topics,rules=FIXED,vector=vector)
    events, observed = [], {}
    quarters = defaultdict(list)
    for i, day in enumerate(days):
        if day >= "2017":
            d = date.fromisoformat(day)
            start = d.replace(month=1+3*((d.month-1)//3),day=1).isoformat()
            quarters[start].append(day)
        for row in pools[day]:
            row["breadth"] = topics[day][0]["breadth"] if topics[day] else None
            event = breakout(row,days[i+1:i+4],tape)
            if event is not None:
                events.append((days[i+3],vector(row,topics[day]),event))
                observed[day,row["code"]] = (days[i+3],event)
    orders = {key:{} for key in GROUPS}
    folds, predictions = [], []
    for start, dates in quarters.items():
        known = [t for t in returns if t[0]<start]
        ready = [t for t in events if t[0]<start]
        rows = [r for day in dates for r in pools[day]]
        folds.append(dict(start=start, train=len(known), events=len(ready), test=len(rows),
                          last_label=max((r[0] for r in known+ready), default=None)))
        if min(len(known),len(ready)) < 120 or not rows:
            continue
        matrix = np.asarray([vector(r,topics[r["day"]]) for r in rows])
        for key, width in (("base",14),("flow",19),("sector",25),("launch",25)):
            samples = ready if key=="launch" else known
            model = fit_return([(end,x[:width],y) for end,x,y in samples],binary=key=="launch")
            scores = model.predict(matrix[:,:width],num_threads=2)
            for row, score in zip(rows,scores,strict=True):
                row[key] = float(score)
        predictions.extend([[r["day"],r["code"],r["base"],r["flow"],r["sector"],r["launch"]]
                            for r in rows])
        for day in dates:
            for key,picks in select(pools[day]).items():
                orders[key][day] = picks
    for key in ("exit","size","combined"):
        orders[key] = orders["leader"]
    return orders, folds, predictions, observed


def compare(key: str, orders: dict, period: list[str], stress: bool, tape: dict,
            market: dict, observed: dict) -> tuple[dict,list,list]:
    """所有策略使用统一时点、整手、有限现金及费用撮合。"""
    dynamic = key in ("exit","combined")
    rules = AccountRules(limit=103, dynamic=dynamic, extend_winners=dynamic,
                         adaptive_size=key in ("size","combined"))
    run = replay(orders,stress,period,tape,5,account=rules)
    trades = run["trades"]
    stats = summarize(run["ledger"],trades)
    if abs(stats["profit"]-sum(t["profit"] for t in trades)-run["floating"])>.01:
        raise ValueError("账本不平")
    if any(t.get("trigger") and t["trigger"]>=t["exit"] for t in trades):
        raise ValueError("退出时点错误")
    signals = [(d,r["code"]) for d in period for r in orders.get(d,[])]
    hits = [observed[s][1] for s in signals if s in observed and observed[s][0]<=period[-1]]
    daily = measure(run["ledger"],market) if period[0]>="2024" else {}
    annual = 100*((stats["balance"]/stats["opening"])**(242/len(period))-1)
    result = dict(**stats, key=key, strategy=GROUPS[key], stress=stress, annual=annual,
                  signals=len(signals), comparable=len(hits), hits=sum(hits),
                  hit_rate=100*sum(hits)/len(hits) if hits else None,
                  fees=run["fees"], remaining=run["remaining"], floating=run["floating"],
                  extended=sum(bool(r.get("extended")) for r in trades),
                  stops=sum(t.get("reason")=="止损" for t in trades),
                  trails=sum(t.get("reason")=="跟踪止盈" for t in trades),
                  reduced=sum(t.get("divisor")==12 for t in trades),
                  enlarged=sum(t.get("divisor")==4 for t in trades),
                  floor=daily.get("floor"), goal=daily.get("goal"))
    return result,trades,run["ledger"]


def study(raw: dict) -> dict:
    """独立分段并保留完整资金流水，近年验证不借用早期资金。"""
    tape = {(d,c):tuple(bar) for d,c,*bar in raw["quotes"]}
    days = raw["days"]
    orders, folds, predictions, observed = predict(days,raw["pools"],raw["topics"],tape)
    results, journals, ledgers = [], [], []
    for first, end in (("2017","2024"), ("2024","9999")):
        period = [day for day in days if first<=day<end]
        for stress in (False,True):
            for key, picks in orders.items():
                result,trades,ledger = compare(key,picks,period,stress,tape,raw["market"],observed)
                results.append(result)
                journals.append(trades)
                ledgers.append(ledger)
    frozen = {key:{d:[r["code"] for r in rows] for d,rows in group.items() if rows}
              for key,group in orders.items()}
    return dict(revision="launch-15",end=days[-1],total=sum(map(len,raw["pools"].values())),
                weeks=len(raw["market"]["weeks"]),folds=folds,predictions=predictions,
                orders=frozen,results=results,journals=journals,ledgers=ledgers)


def save(root: Path, report: dict) -> None:
    """旧预测必须逐项保持，校验通过后再原子替换。"""
    path = root/"launch-15.json"
    payload = json.dumps(report,ensure_ascii=False,allow_nan=False).encode("utf8")
    if path.exists():
        before = path.read_bytes()
        old = json.loads(before)
        previous = [p for p in report["predictions"] if p[0]<=old["end"]]
        if old["end"]>report["end"] or old["predictions"]!=previous:
            raise ValueError("旧季度预测变化，不覆盖")
        archive(root,before,old["end"])
    with TemporaryDirectory(dir=root) as tmp:
        target = Path(tmp)/path.name
        target.write_bytes(payload)
        archive(root,payload,report["end"])
        target.replace(path)


if __name__ == "__main__":
    raw = extract(DATA)
    save(DATA, study(raw))
    save_inputs(DATA, raw)
