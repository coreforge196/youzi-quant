"""实验 17。提前识别急涨与连板，分开统计稀有事件和有限资金账户。"""
from collections import defaultdict
from datetime import date
import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from account_return import fit_return, summarize
from burst_inputs import extract
from youzi_quant.config import DATA
from youzi_quant.repositories.training_archive import archive
from youzi_quant.services.daily_target import measure
from youzi_quant.services.short_portfolio import AccountRules, available, replay

TARGETS = {"jump":3, "chain":5}
RULES = AccountRules(limit=103,price_band=(100,1500))


def observe(row: dict, future: list[str], tape: dict, target: str) -> dict | None:
    """使用完整的后续交易日打标，绝不把未成熟标签填为阴性。"""
    horizon = TARGETS[target]
    if len(future)<horizon:
        return None
    anchor = prior = round(row["price"]*100)
    highest = 0
    caps = []
    chain = previous_hit = False
    for day in future[:horizon]:
        bar = tape.get((day,row["code"]))
        if not bar or not bar[3] or bar[4] or min(bar[1],bar[5])<=0 or round(bar[2]*100)!=prior:
            return None
        price = round(bar[1]*100)
        cap = (prior*11+5)//10
        if price>cap or price<(prior*9+5)//10:
            return None
        if price==cap:
            caps.append(day)
            chain = chain or previous_hit
        previous_hit = price==cap
        highest = max(price,highest)
        prior = price
    hit = highest*100>=anchor*115 if target=="jump" else chain
    return dict(hit=hit, caps=caps, peak=100*(highest/anchor-1), end=future[horizon-1])


def predict(days: list[str], pools: dict, tape: dict) -> tuple:
    """每个季度按两个独立标签训练，日内对比以量比顺序破同分。"""
    periods = defaultdict(list)
    outcomes = {}
    samples = defaultdict(list)
    for i,day in enumerate(days):
        if day>="2017":
            d = date.fromisoformat(day)
            periods[d.replace(day=1,month=1+(d.month-1)//3*3).isoformat()].append(day)
        for row in pools.get(day,[]):
            for target in TARGETS:
                event = observe(row,days[i+1:i+6],tape,target)
                if event:
                    outcomes[target,day,row["code"]] = event
                    samples[target].append((event["end"],row["features"],int(event["hit"])))
    folds, predictions = [], []
    for start, dates in periods.items():
        tests = [r for d in dates for r in pools.get(d,[])]
        x = np.asarray([r["features"] for r in tests],dtype=float)
        for target in TARGETS:
            known = [s for s in samples[target] if s[0]<start]
            positive = sum(y for _,_,y in known)
            eligible = len(known)>=120 and min(positive,len(known)-positive)>=10
            folds.append(dict(start=start,target=target,train=len(known),positive=positive,
                              last_label=max((s[0] for s in known),default=None),
                              test=len(tests),eligible=eligible))
            if not eligible or not tests:
                continue
            # 原始输入的缺失行业和零振幅按缺失值训练，不能补用后来分类。
            train = [(end,np.asarray(values,dtype=float),y) for end,values,y in known]
            model = fit_return(train,binary=True)
            threshold = 1.5*positive/len(known)
            for row,score in zip(tests,model.predict(x,num_threads=2),strict=True):
                row[target] = float(score)
                row[target+"_min"] = threshold
                predictions.append([row["day"],row["code"],target,float(score),threshold])
        print("季度验证",start,len(tests),flush=True)
    return folds,predictions,outcomes


def choose(days: list[str], pools: dict, target: str) -> dict:
    """不查成交价格及未来事件，量比对照只在对应模型有预测时选取。"""
    groups = {key:{} for key in ("volume","top","gate","matched")}
    for day in days:
        rows = pools.get(day,[])
        if not rows or target not in rows[0]:
            continue
        first = max(rows,key=lambda r:r[target])
        groups["volume"][day] = rows[:1]
        groups["top"][day] = [first]
        if first[target]>=first[target+"_min"]:
            groups["gate"][day] = [first]
            groups["matched"][day] = rows[:1]
    return groups


def can_buy(row: dict, next_day: str, tape: dict) -> bool:
    """只区分次日价格可买，与三仓账户实际成交分列。"""
    bar = tape.get((next_day,row["code"]))
    return available(bar,RULES.price_band) and RULES.accepts(row["price"],bar)


def evaluate(target: str, key: str, picks: dict, days: list[str], tape: dict,
             outcomes: dict, market: dict, stress: bool) -> tuple:
    """每段独立回放；事件观察终点不跨段，未到期持仓按净清算价值估计。"""
    run = replay(picks,stress,days,tape,3,account=RULES)
    trades = run["trades"]
    filled = {(t["signal"],t["code"]):t for t in trades}
    stats = summarize(run["ledger"],trades)
    daily = measure(run["ledger"],market) if days[0]>="2024" else {}
    cases = []
    for i,day in enumerate(days):
        for row in picks.get(day,[]):
            code = row["code"]
            event = outcomes.get((target,day,code))
            if not event or event["end"]>days[-1]:
                continue
            trade = filled.get((day,code))
            cases.append(dict(day=day,code=code,price=row["price"],multiple=row["multiple"],
                              allowed=can_buy(row,days[i+1],tape),closed=bool(trade),
                              entry=trade["entry"] if trade else None,exit=trade["exit"] if trade else None,
                              net=trade["net"] if trade else None,**event))
    hits = [c for c in cases if c["hit"]]
    annual = 100*((stats["balance"]/stats["opening"])**(242/len(days))-1)
    stats.update(target=target,key=key,stress=stress,annual=annual,
                 signals=sum(d in picks for d in days),n=len(cases),hits=len(hits),
                 rate=100*len(hits)/len(cases) if cases else None,
                 allowed=sum(c["allowed"] for c in hits),captured=sum(c["closed"] for c in hits),
                 fees=run["fees"],remaining=run["remaining"],floating=run["floating"],
                 floor=daily.get("floor"),goal=daily.get("goal"))
    return stats,trades,run["ledger"],cases


def qualifies(rows: list[dict], target: str) -> bool:
    """仅依据登记的条件，逐段核对各档费用。"""
    for year in ("2017","2024"):
        subset = {(r["key"],r["stress"]):r for r in rows
                  if r["target"]==target and r["start"].startswith(year)}
        gate, base = subset["gate",False],subset["matched",False]
        if (gate["rate"] is None or base["rate"] is None or gate["rate"]<=base["rate"]
                or gate["closed"]<60 or gate["total"]<=base["total"]
                or subset["gate",True]["total"]<=0):
            return False
    return True


def study(raw: dict) -> dict:
    """当日观察和历史回看分开，历史案例只能在完整观察窗口结束后出现。"""
    days,pools = raw["days"],raw["pools"]
    tape = {(d,c):tuple(bar) for d,c,*bar in raw["quotes"]}
    folds,predictions,outcomes = predict(days,pools,tape)
    results,journals,ledgers = [],[],[]
    orders,cases,current = {},{},{}
    for target in TARGETS:
        groups = choose(days,pools,target)
        orders[target] = {k:{day:rows[0]["code"] for day,rows in group.items()}
                          for k,group in groups.items()}
        current[target] = [dict(code=r["code"],price=r["price"],sector=r["sector"],change=r["change"],
                                multiple=r["multiple"],r5=r["r5"],score=r[target],threshold=r[target+"_min"])
                           for r in groups["gate"].get(days[-1],[])]
        for first,end in (("2017","2024"),("2024","9999")):
            period = [d for d in days if first<=d<end]
            for stress in (False,True):
                for key,picks in groups.items():
                    row,trades,ledger,events = evaluate(target,key,picks,period,tape,outcomes,raw["market"],stress)
                    results.append(row)
                    journals.append(trades)
                    ledgers.append(ledger)
                    if key=="gate" and not stress and first=="2024":
                        cases[target] = events[::-1]
    return dict(revision="burst-17",end=days[-1],total=sum(map(len,pools.values())),
                weeks=len(raw["market"]["weeks"]),folds=folds,predictions=predictions,
                qualified=[t for t in TARGETS if qualifies(results,t)],orders=orders,
                results=results,journals=journals,ledgers=ledgers,cases=cases,current=current)


def publish(root: Path, report: dict) -> None:
    """仅发布汇总和有完整结果的历史信号，原始预测单独压缩归档。"""
    if any(f["last_label"] and f["last_label"]>=f["start"] for f in report["folds"]):
        raise ValueError("季度标签越界")
    path = root/"burst-17.json"
    if path.exists():
        prior = json.loads(path.read_bytes())
        if prior["end"]>report["end"]:
            raise ValueError("旧回放不能覆盖新结果")
        old = root/"training-history"/(prior["end"]+"-"+prior["digest"]+".json.gz")
        previous = json.loads(gzip.decompress(old.read_bytes()))
        now = [p for p in report["predictions"] if p[0]<=prior["end"]]
        if now!=previous["predictions"]:
            raise ValueError("历史评分变化，停止覆盖")
    payload = json.dumps(report,allow_nan=False,ensure_ascii=False).encode()
    archive(root,payload,report["end"])
    summary = {k:report[k] for k in ("revision","end","total","weeks","qualified","results","cases","current")}
    summary["digest"] = hashlib.sha256(payload).hexdigest()
    with TemporaryDirectory(dir=root) as tmp:
        target = Path(tmp)/path.name
        target.write_bytes(json.dumps(summary,allow_nan=False,ensure_ascii=False).encode())
        target.replace(path)


if __name__ == "__main__":
    publish(DATA,study(extract(DATA)))
