"""实验 20。前一天收盘观察，预测次日能否入场并在三天内启动。"""
import argparse
from dataclasses import replace
from pathlib import Path

import numpy as np

from anticipate import Tape, examples_from_prices, explain_current, publish, ranking, train
from anticipate_inputs import FEATURES, prepare
from first_board import RULES, summarize
from youzi_quant.config import DATA
from youzi_quant.services.short_portfolio import replay


def timing_labels(b: dict) -> dict:
    """标签与排序彻底分开。首个达标收盘前包含当日的低点均须守住 97%。"""
    t, c = b["t"], b["c"]
    end = len(b["days"])-1
    known = t+3 <= end
    signal = b["close"][t,c]
    entry = b["opening"][np.minimum(t+1,end),c]
    buy = ((entry>=100) & (entry<=1000) & (entry>(signal*9+5)//10)
           & (entry<(signal*11+5)//10) & (entry<signal*103//100))
    safe = buy.copy()
    start = np.zeros(len(t),dtype=np.int8)
    prev = signal
    for step in (1,2,3):
        idx = np.minimum(t+step,end), c
        price, low = b["close"][idx], b["low"][idx]
        known &= ((b["status"][idx]==1) & (b["prev"][idx]==prev) & (price>0)
                  & (low>0) & (low<=price) & (b["high"][idx]>=price)
                  & (b["opening"][idx]>0))
        safe &= low*100 >= entry*97
        start[safe & (start==0) & (price*100>=entry*105)] = step
        prev = price
    start[~known] = 0
    return dict(known=known, buy=buy & known, start=start)


def later(b: dict, idx: int, stop: int) -> tuple[float,float] | None:
    """独立远期诊断，仅计算可入场且有完整观察期的股票。"""
    i,j = int(b["t"][idx]), int(b["c"][idx])
    if i+20>=stop or not b["buy"][idx]:
        return None
    entry = b["opening"][i+1,j]
    value = b["close"][i+1,j]/entry
    high = close = 0.
    for day in range(i+2,i+21):
        status = b["status"][day,j]
        if status==2:
            continue
        price, peak, prev = (b[k][day,j] for k in ("close","high","prev"))
        if status==0 or min(price,peak,prev)<=0 or peak<price:
            return None
        high = max(high,value*peak/prev)
        value *= price/prev
        close = max(close,value)
    return round(high,10),round(close,10)


def events(b: dict, picks: dict, lookup: dict, dates: list[str]) -> dict:
    """保留全体选中信号，标签待定不放入命中率分母。"""
    ids = [lookup[day,picks[day][0]["code"]] for day in dates[:-3] if day in picks]
    valid = [idx for idx in ids if b["known"][idx]]
    stop = int(np.searchsorted(b["days"],dates[-1]))+1
    paths = [result for idx in valid if (result:=later(b,idx,stop)) is not None]
    return dict(n=len(valid),unknown=len(ids)-len(valid),unique=len({b["c"][idx] for idx in valid}),
                bought=int(b["buy"][valid].sum()),hits=int((b["start"][valid]>0).sum()),
                speed=[int((b["start"][valid]==n).sum()) for n in (1,2,3)],
                mature=len(paths),touch=[int(sum(h>=goal for h,_ in paths)) for goal in (1.5,2)],
                reached=[int(sum(c>=goal for _,c in paths)) for goal in (1.5,2)])


def evidence(b: dict, forecasts: tuple) -> dict:
    """逐段独立核算事件、单股整手组合和费用对照。"""
    scores,thresholds,folds,model = forecasts
    plans,lookup,examples = ranking(b,scores,thresholds,examples_from_prices(b))
    tape = Tape(b)
    rules = replace(RULES, write_off_missing=True)
    results,records = [],[]
    qualified = True
    for first,end in (("2017","2024"),("2024","9999")):
        dates = [str(day) for day in b["days"] if first<=day<end]
        check = {}
        for key,picks in plans.items():
            signals = events(b,picks,lookup,dates)
            for hold in (2,5):
                for stress in (False,True):
                    run = replay(picks,stress,dates,tape,hold,account=rules)
                    stats = summarize(run["ledger"],run["trades"])
                    stats.update(written_off=sum(1 for trade in run["trades"] if trade.get("write_off")),
                                 **signals,key=key,stress=stress,hold=hold,remaining=run["remaining"],
                                 realized=[sum(t["net"]>=goal for t in run["trades"]) for goal in (50,100)])
                    check[key,hold,stress] = stats
                    results.append(stats)
                    records.append(run)
        gate,base = check["gate",2,False],check["matched",2,False]
        qualified &= (gate["closed"]>=60 and gate["total"]>base["total"] and check["gate",2,True]["total"]>0
                      and gate["n"]>0 and base["n"]>0 and gate["hits"]*base["n"]>base["hits"]*gate["n"])
    last = str(b["days"][-1])
    # 每日排名只用于解释门槛，未达标不向 current 发布。
    leader = explain_current(b,{"gate":plans["top"]},lookup,last,model)
    current = leader if last in plans["gate"] else []
    recent = []
    for day,rows in reversed(plans["gate"].items()):
        if day==last:
            continue
        pick = rows[0]
        idx = lookup[day,pick["code"]]
        state = "未到期或缺数据"
        if b["known"][idx]:
            step = int(b["start"][idx])
            state = f"第 {step} 天启动" if step else "未达标" if b["buy"][idx] else "开盘不符合"
        recent.append(dict(day=day,code=pick["code"],price=pick["price"],state=state))
        if len(recent)==20:
            break
    return dict(revision="timing-20",end=last,features=FEATURES,folds=folds,model=model,qualified=qualified,
                results=results,records=records,examples=examples,current=current,leader=leader,recent=recent,
                plans=plans,total=len(scores),scored=int(np.isfinite(scores).sum()))


def run(root: Path, refresh: bool) -> None:
    """按最新核验日重算，历史评分必须逐项一致。"""
    if refresh:
        raw = prepare(root, cache=False)
    else:
        with np.load(root/"anticipate-19.npz",allow_pickle=False) as source:
            raw = dict(source)
    raw.update(timing_labels(raw))
    forecasts = train(raw,horizon=3,target=raw["start"]>0)
    data = evidence(raw,forecasts)
    publish(root,raw,forecasts[0],data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh",action="store_true")
    run(DATA,parser.parse_args().refresh)
