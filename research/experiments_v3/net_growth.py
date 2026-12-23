"""实验 21。启动前的单股净增长训练与季度样本外评分。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import json

import lightgbm as lgb
import numpy as np

from anticipate_inputs import FEATURES
from first_board import EXAMPLES
from youzi_quant.config import DATA


def pool(b: dict) -> np.ndarray:
    """只用观察日截面筛选，五股全历史留出。"""
    x = b["x"]
    keep = (np.abs(x[:,1]) <= .03) & (x[:,4] >= .5) & (x[:,5] <= 1.2)
    keep &= (x[:,11] >= -.03) & (x[:,12] >= -.10) & (x[:,3] <= .20)
    keep &= ~np.isin(b["codes"], list(EXAMPLES))[b["c"]]
    return np.flatnonzero(keep)


def outcomes(b: dict, ids: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """用次日开盘和第五日后首个可卖收盘建标签，未成熟日期留在日历之外。"""
    t, c = b["t"][ids], b["c"][ids]
    end = len(b["days"])
    exits = np.full(len(ids), end, dtype=np.int32)
    y = np.full(len(ids), np.nan)
    entry = t+1
    signal = b["close"][t,c]
    idx = np.minimum(entry,end-1),c
    opening = b["opening"][idx]
    ok = ((entry<end) & (b["status"][idx]==1) & (signal==b["prev"][idx])
          & (opening>=100) & (opening<=1000) & (opening>(signal*9+5)//10)
          & (opening<signal*103//100) & (b["amount"][idx]>0))
    missed = ~ok & (entry<end) & (b["status"][idx]!=0)
    exits[missed] = entry[missed]
    y[missed] = 0.
    value = b["close"][idx]/np.maximum(opening,1)
    pending = np.flatnonzero(ok)
    step = 0
    while pending.size:
        step += 1
        rows = pending[entry[pending]+step<end]
        if not rows.size:
            break
        day = entry[rows]+step
        pos = day,c[rows]
        state = b["status"][pos]
        price,prev = b["close"][pos],b["prev"][pos]
        lost = state==0
        traded = ~lost & (state!=2)
        if np.any(traded & ((price<=0) | (prev<=0) | (b["amount"][pos]<=0))):
            raise ValueError("持仓行情无法估值")
        value[rows[traded]] *= price[traded]/prev[traded]
        floor = (prev*np.where(state==3,95,90)+50)//100
        sold = (step>=5) & traded & (price>floor)
        y[rows[lost]] = -100.
        net = value[rows[sold]]*(1-.0013)/(1+.0008)
        y[rows[sold]] = np.maximum(-100.,100*np.log(net))
        done = lost | sold
        exits[rows[done]] = day[done]
        pending = rows[~done]
    return exits,y


def centered(t: np.ndarray, exits: np.ndarray, y: np.ndarray) -> tuple[np.ndarray,np.ndarray]:
    """整日所有结果都成熟才使用当日平均收益。"""
    _, group, count = np.unique(t, return_inverse=True, return_counts=True)
    known = np.zeros(len(count), dtype=np.int32)
    np.maximum.at(known,group,exits)
    mean = np.bincount(group,weights=y)/count
    return known[group], y-mean[group]


def fit(x: np.ndarray, y: np.ndarray) -> lgb.Booster:
    """与账户收益实验相同的 65 轮、7 叶固定回归参数。"""
    data = lgb.Dataset(x,label=y,feature_name=list(FEATURES))
    return lgb.train(dict(objective="regression",verbosity=-1,learning_rate=.035,num_leaves=7,
                          min_data_in_leaf=60,lambda_l2=8,seed=42,deterministic=True,
                          force_col_wise=True,num_threads=3),data,num_boost_round=65)


def train(b: dict, ids: np.ndarray) -> tuple:
    """季度扩窗，区分本股已退出和同日截面已全部退出。"""
    days, t, x = b["days"], b["t"][ids], b["x"][ids]
    exits,y = outcomes(b,ids)
    joint,relative = centered(t,exits,y)
    scores = np.full((len(ids),2),np.nan)
    folds,models = [],["",""]
    for year in range(2017,int(days[-1][:4])+1):
        for month in (1,4,7,10):
            start = f"{year}-{month:02d}-01"
            stop = f"{year+1}-01-01" if month==10 else f"{year}-{month+3:02d}-01"
            begin,end = np.searchsorted(days,[start,stop])
            left,right = np.searchsorted(t,[begin,end])
            if right==left:
                continue
            fold = dict(start=start,test=int(right-left),counts=[],last=[])
            for j,(maturity,target) in enumerate(((exits,y),(joint,relative))):
                rows = np.flatnonzero(maturity[:left]<begin)
                if len(rows)<120 or not np.isfinite(target[rows]).all():
                    raise ValueError("训练期收益样本不足或缺失")
                last = str(days[maturity[rows].max()])
                if last>=start:
                    raise ValueError("训练标签越界")
                model = fit(x[rows],target[rows])
                scores[left:right,j] = model.predict(x[left:right],num_threads=3)
                models[j] = model.model_to_string()
                fold["counts"].append(len(rows))
                fold["last"].append(last)
            folds.append(fold)
            print(start,fold["counts"],fold["last"],flush=True)
    if not np.isfinite(scores[days[t]>="2017"]).all():
        raise ValueError("季度预测不完整")
    return scores,folds,models


def save(root: Path) -> None:
    """保留全部样本外评分，后续只读重放不必重训。"""
    with np.load(root/"anticipate-19.npz",allow_pickle=False) as source:
        raw = dict(source)
    ids = pool(raw)
    scores,folds,models = train(raw,ids)
    days = raw["days"][raw["t"][ids]]
    codes = raw["codes"][raw["c"][ids]]
    dest = root/f"growth-21-{raw['days'][-1]}.npz"
    with TemporaryDirectory(dir=root) as temp:
        path = Path(temp)/dest.name
        np.savez(path,ids=ids,days=days,codes=codes,scores=scores,folds=json.dumps(folds),
                 models=np.array(models),end=raw["days"][-1],features=np.array(FEATURES))
        if dest.exists():
            with np.load(dest,allow_pickle=False) as old:
                for key,array in (("days",days),("codes",codes),("scores",scores)):
                    np.testing.assert_equal(old[key],array)
            return
        path.replace(dest)


if __name__=="__main__":
    save(DATA)
