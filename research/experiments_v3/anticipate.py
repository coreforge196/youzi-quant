"""实验 19。首板前一交易日观察、独立打分与单股模拟。"""
from collections import defaultdict
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import lightgbm as lgb
import numpy as np

from anticipate_inputs import FEATURES, prepare
from first_board import evaluate, EXAMPLES
from youzi_quant.config import DATA
from youzi_quant.repositories.training_archive import archive


class Tape:
    """从当日日历矩阵只取账户需要的行情。"""
    def __init__(self, raw: dict):
        self.raw = raw
        self.days = {d:i for i,d in enumerate(raw["days"])}
        self.codes = {c:j for j,c in enumerate(raw["codes"])}

    def get(self, key: tuple):
        day, code = key
        idx = self.days[day], self.codes[code]
        status = int(self.raw["status"][idx])
        if not status:
            return None
        return (float(self.raw["opening"][idx])/100, float(self.raw["close"][idx])/100,
                float(self.raw["prev"][idx])/100, status != 2, status==3, float(self.raw["amount"][idx]))

    __getitem__ = get


def train(b: dict, *, horizon: int = 2, target: np.ndarray | None = None) -> tuple:
    """只训练当时已知的样本。只对训练负例抽样，预测时保留所有候选。"""
    x,t,c = b["x"],b["t"],b["c"]
    excluded = np.isin(b["codes"],list(EXAMPLES))[c]
    positives = (b["chain"] & b["buy"]) if target is None else target
    negative_sample = np.random.default_rng(42).integers(0,8,len(t),dtype=np.int8)==0
    selected = ~excluded & b["known"] & (positives | negative_sample)
    scores = np.full(len(t),np.nan)
    thresholds = np.full(len(b["days"]),np.nan)
    folds = []
    model_text = ""
    for year in range(2017,int(b["days"][-1][:4])+1):
        for month in (1,4,7,10):
            start = f"{year}-{month:02d}-01"
            end = f"{year+1}-01-01" if month==10 else f"{year}-{month+3:02d}-01"
            begin,stop = np.searchsorted(b["days"],[start,end])
            left,right = np.searchsorted(t,[begin,stop])
            if right==left:
                continue
            bound = np.searchsorted(t,begin-horizon)
            known = b["known"][:bound] & ~excluded[:bound]
            count = int(known.sum())
            positive = int((known & positives[:bound]).sum())
            idx = np.flatnonzero(selected[:bound])
            if positive<10 or count-positive<10:
                raise ValueError("已成熟样本不足")
            train_set = lgb.Dataset(x[idx],label=positives[idx].astype(int),
                                    weight=np.where(positives[idx],1.,8.),feature_name=list(FEATURES))
            model = lgb.train(dict(objective="binary",verbosity=-1,learning_rate=.035,
                                   num_leaves=7,min_data_in_leaf=60,lambda_l2=8,seed=42,
                                   deterministic=True,force_col_wise=True,num_threads=3),
                              train_set,num_boost_round=65)
            model_text = model.model_to_string()
            scores[left:right] = model.predict(x[left:right],num_threads=3)
            thresholds[begin:stop] = 3*positive/count
            last = str(b["days"][t[idx[-1]]+horizon])
            if last>=start:
                raise ValueError("训练标签日期越界")
            folds.append(dict(start=start, last_label=last, n=count, sampled=len(idx), positive=positive,
                              test=int(right-left), threshold=3*positive/count,
                              gain=model.feature_importance(importance_type="gain").tolist()))
            print(start,count,positive,len(idx),right-left,flush=True)
    return scores,thresholds,folds,model_text


def examples_from_prices(b: dict) -> list[dict]:
    """按核验日历回看五股，事后选出的连板区间仅用于查询当时已有的评分。"""
    days = b["days"]
    cases = []
    for col,j in enumerate(np.flatnonzero(np.isin(b["codes"],list(EXAMPLES)))):
        code = str(b["codes"][j])
        close,prev = b["close"][:,j],b["prev"][:,j]
        ok = b["status"][:,j]==1
        cap = ok & (close==(prev*11+5)//10)
        runs = []
        for i in np.flatnonzero(cap):
            if i<1 or not ok[i-1] or cap[i-1] or prev[i]!=close[i-1]:
                continue
            last = i
            while last+1<len(days) and cap[last+1] and prev[last+1]==close[last]:
                last += 1
            if last>i:
                runs.append(dict(day=str(days[i]),previous=str(days[i-1]),end=str(days[last]),
                                 streak=int(last-i+1),code=code,features=b["observed"][i-1,col]))
        recent = [row for row in runs if row["day"]>="2024"]
        cases.append(dict(name=EXAMPLES[code],latest=runs[-1] if runs else None,
                          longest=max(recent,key=lambda row:(row["streak"],row["day"]),default=None)))
    return cases


def ranking(b: dict, scores: np.ndarray, thresholds: np.ndarray, examples: list) -> tuple:
    """留出案例只和当日池比较，不参与排名或替补。"""
    days,codes,x,t,c = (b[key] for key in ("days","codes","x","t","c"))
    excluded = np.isin(codes,list(EXAMPLES))
    tape = Tape(b)
    plans = {k:{} for k in ("gate","matched","top","volume")}
    lookup = {}
    watches = []
    index = defaultdict(list)
    for e in examples:
        for key in ("latest","longest"):
            row = e[key]
            if row:
                index[row["previous"]].append((key,e["name"],row))
    for i in range(len(days)):
        if not np.isfinite(thresholds[i]):
            continue
        day = str(days[i])
        left,right = np.searchsorted(t,[i,i+1])
        all_rows = np.arange(left,right)
        group = all_rows[~excluded[c[all_rows]]]
        if not len(group):
            continue
        top = group[np.lexsort((c[group],-x[group,5],-scores[group]))[0]]
        volume = group[np.lexsort((c[group],-x[group,5]))[0]]
        for key,idx in (("gate",top),("matched",volume),("top",top),("volume",volume)):
            if key in ("gate","matched") and scores[top]<thresholds[i]:
                continue
            code = str(codes[c[idx]])
            lookup[day,code] = int(idx)
            plans[key][day] = [dict(day=day,code=code,price=int(b["close"][i,c[idx]])/100,
                                    score=float(scores[idx]),threshold=float(thresholds[i]),
                                    change=float(x[idx,1])*100,r5=float(x[idx,2])*100,multiple=float(x[idx,5]))]
        for kind,name,row in index.get(day,[]):
            j = tape.codes[row["code"]]
            pos = all_rows[c[all_rows]==j]
            price = int(b["close"][i,j])
            opening = int(b["opening"][i+1,j])
            ceiling = (price*11+5)//10
            watch = dict(kind=kind, name=name, day=day, code=row["code"], first=row["day"],
                         streak=row["streak"],end=row["end"],price=price/100,opening=opening/100,
                         threshold=float(thresholds[i]), pool=len(group)+int(bool(len(pos))), sealed=opening>=ceiling,
                         buy=100<=opening<=1000 and (price*9+5)//10<opening<min(ceiling,price*103//100))
            for key,offset,scale in (("change",1,100),("r5",2,100),("multiple",5,1),("spread",7,100),
                                     ("k",14,1),("d",15,1),("macd",17,100)):
                value = row["features"][offset]
                watch[key] = float(value)*scale if np.isfinite(value) else None
            if len(pos):
                idx = pos[0]
                combined = np.append(group,idx)
                order = np.lexsort((c[combined],-x[combined,5],-scores[combined]))
                rank = 1+int(np.flatnonzero(combined[order]==idx)[0])
                watch.update(rank=rank,score=float(scores[idx]),multiple=float(x[idx,5]),
                             change=float(x[idx,1])*100,r5=float(x[idx,2])*100,
                             reason="未过门槛" if scores[idx]<thresholds[i] else "非首名" if rank>1 else "达标首名")
            else:
                reasons = []
                if not 100<=price<=1000:
                    reasons.append("价格越界")
                if b["amount"][i,j]<1e7:
                    reasons.append("成交额不足")
                if price*100>=b["prev"][i,j]*105:
                    reasons.append("当日已涨至少 5%")
                if price*100>b["close"][i-5,j]*108:
                    reasons.append("五日涨幅超 8%")
                watch["reason"] = "、".join(reasons) or "连续行情不足"
            watches.append(watch)
    return plans,lookup,watches


def evidence(b: dict, forecasts: tuple, examples: list) -> dict:
    scores,thresholds,folds,model = forecasts
    plans,lookup,watches = ranking(b,scores,thresholds,examples)
    tape = Tape(b)
    results,records = [],[]
    qualified = True
    for first,end in (("2017","2024"),("2024","9999")):
        dates = [str(d) for d in b["days"] if first<=d<end]
        visible = set(dates[:-2])
        labels = {key:bool(b["chain"][idx]) for key,idx in lookup.items()
                  if key[0] in visible and b["known"][idx]}
        check = {}
        for key,picks in plans.items():
            hits = sum(int(b["first"][lookup[d,rows[0]["code"]]]) for d,rows in picks.items() if d in visible)
            for stress in (False,True):
                stats,record = evaluate(dates,picks,tape,labels,stress)
                stats.update(key=key,first_hits=hits)
                check[key,stress] = stats
                results.append(stats)
                records.append(record)
        gate,base = check["gate",False],check["matched",False]
        qualified &= (gate["closed"]>=60 and gate["total"]>base["total"] and check["gate",True]["total"]>0
                      and gate["n"]>0 and base["n"]>0 and gate["tradable"]*base["n"]>base["tradable"]*gate["n"])
    last = str(b["days"][-1])
    current = explain_current(b,plans,lookup,last,model)
    return current


def explain_current(b: dict, plans: dict, lookup: dict, last: str, model: str) -> list:
    """只使用当季模型和截止日数据解释首名。"""
    current = plans["gate"].get(last,[])
    if current:
        pick = current[0]
        idx = lookup[last,pick["code"]]
        features = b["x"][idx:idx+1]
        booster = lgb.Booster(model_str=model)
        contributions = booster.predict(features, pred_contrib=True, num_threads=1)[0,:-1]
        pick["drivers"] = [FEATURES[j] for j in np.argsort(-contributions)[:3] if contributions[j]>0]
        pick["limit"] = int(b["close"][-1,b["c"][idx]])*103//100/100
    return current


def publish(root: Path, b: dict, scores: np.ndarray, data: dict) -> None:
    """完整评分按日期、代码和分数生成摘要，原始权重和账簿仅存本地。"""
    folder = root/"training-history"
    folder.mkdir(exist_ok=True)
    path = root/(data["revision"]+".json")
    scored = np.flatnonzero(np.isfinite(scores))
    values = np.rec.fromarrays([b["days"][b["t"][scored]].astype("S10"),
                                b["codes"][b["c"][scored]].astype("S6"),scores[scored]],names="day,code,score")
    if path.exists():
        prev = json.loads(path.read_bytes())
        frozen = np.load(folder/(prev["scores"]+".npy"),allow_pickle=False)
        if prev["end"]>data["end"] or not np.array_equal(frozen,values[values.day<=prev["end"].encode()]):
            raise ValueError("历史评分变化，保留原结果")
    data["scores"] = hashlib.sha256(values.tobytes()).hexdigest()
    payload = json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
    archive(root,payload,data["end"])
    summary = {k:data[k] for k in ("revision","end","qualified","examples","results","current","recent","total","scored","scores")}
    if "leader" in data:
        summary["leader"] = data["leader"]
    summary["digest"] = hashlib.sha256(payload).hexdigest()
    with TemporaryDirectory(dir=root) as tmp:
        file = Path(tmp)/(data["scores"]+".npy")
        if not (folder/file.name).exists():
            np.save(file,values,allow_pickle=False)
            file.replace(folder/file.name)
        target = Path(tmp)/path.name
        target.write_text(json.dumps(summary,ensure_ascii=False,allow_nan=False),encoding="utf8")
        target.replace(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true")
    if parser.parse_args().refresh:
        raw = prepare(DATA)
    else:
        with np.load(DATA/"anticipate-19.npz",allow_pickle=False) as source:
            raw = dict(source)
    examples = examples_from_prices(raw)
    forecasts = train(raw)
    data = evidence(raw,forecasts,examples)
    publish(DATA,raw,forecasts[0],data)
