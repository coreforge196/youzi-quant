"""净收益主目标的账户回放。所有方案使用相同的资金与可交易性约束。"""
from dataclasses import replace
import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from anticipate import Tape
from first_board import RULES, summarize
from net_growth import pool
from youzi_quant.config import DATA
from youzi_quant.repositories.training_archive import archive
from youzi_quant.services.short_portfolio import replay


def plans(raw: dict, ids: np.ndarray, scores: np.ndarray) -> dict:
    """当天仅有收盘数据和季度模型分数。股数统一由账户按事先限价确定。"""
    t = raw["t"][ids]
    c = raw["c"][ids]
    amount = raw["x"][ids,4]
    prediction,relative = scores.T
    groups = {key:{} for key in ("joint","absolute","matched","amount")}
    for i,day in enumerate(raw["days"]):
        if day<"2017":
            continue
        left,right = np.searchsorted(t,[i,i+1])
        if left==right:
            continue
        all_rows = np.arange(left,right)
        passed = all_rows[prediction[all_rows]>.5]
        joint = passed[relative[passed]>0]
        for key,rows in (("joint",joint),("absolute",passed),("matched",all_rows),("amount",all_rows)):
            if not rows.size or (key=="matched" and not joint.size):
                continue
            value = amount[rows]
            if key=="joint":
                value = prediction[rows]+relative[rows]
            elif key=="absolute":
                value = prediction[rows]
            row = rows[np.lexsort((c[rows],-amount[rows],-value))[0]]
            groups[key][str(day)] = [dict(day=str(day),code=str(raw["codes"][c[row]]),
                                          price=int(raw["close"][i,c[row]])/100,
                                          score=float(prediction[row]),relative=float(relative[row]))]
    return groups


def metrics(record: dict) -> dict:
    """仅按账户收益统计，最大盈利敏感性为固定原股数的金额归因。"""
    ledger, trades = record["ledger"],record["trades"]
    out = summarize(ledger,trades)
    gains = [r["profit"] for r in trades if r["profit"]>0]
    losses = [-r["profit"] for r in trades if r["profit"]<0]
    yearly = {}
    for row in ledger:
        year = row["day"][:4]
        initial = yearly.setdefault(year,dict(initial=row["before"]))["initial"]
        yearly[year]["return"] = 100*(row["nav"]/initial-1)
    out.update(annual=100*((out["balance"]/out["opening"])**(242/len(ledger))-1),
               average_win=sum(gains)/len(gains) if gains else 0,
               average_loss=sum(losses)/len(losses) if losses else 0,
               without_best=out["total"]-100*max(gains,default=0)/out["opening"],
               years={k:r["return"] for k,r in yearly.items()},remaining=record["remaining"],
               written_off=sum(bool(r.get("write_off")) for r in trades),fees=record["fees"])
    if any(a["exit"]>=b["entry"] for a,b in zip(trades,trades[1:])):
        raise ValueError("单股账户持仓重叠")
    return out


def old_signals(root: Path, end: str) -> tuple:
    """读取旧版真实事前名单，校验本次相同区间的基准回放。"""
    summary = json.loads((root/"timing-20.json").read_bytes())
    if summary["end"]!=end:
        raise ValueError("请先将两份研究更新到相同日期")
    digest = summary["digest"]
    raw = gzip.decompress((root/"training-history"/f"{end}-{digest}.json.gz").read_bytes())
    if hashlib.sha256(raw).hexdigest()!=digest:
        raise ValueError("启动基准摘要不一致")
    model = json.loads(raw)
    return model["plans"]["gate"],model["results"],digest


def study(root: Path) -> dict:
    with np.load(root/"anticipate-19.npz",allow_pickle=False) as f:
        b = dict(f)
    end = str(b["days"][-1])
    path = root/f"growth-21-{end}.npz"
    with np.load(path,allow_pickle=False) as model:
        ids = pool(b)
        np.testing.assert_equal(ids,model["ids"])
        np.testing.assert_equal(model["days"],b["days"][b["t"][ids]])
        np.testing.assert_equal(model["codes"],b["codes"][b["c"][ids]])
        groups = plans(b,ids,model["scores"])
        folds = json.loads(str(model["folds"]))
    groups["previous"],baseline,digest = old_signals(root,end)
    tape = Tape(b)
    rules = replace(RULES,write_off_missing=True)
    results,records = [],[]
    qualified = True
    for start,stop in (("2017","2024"),("2024","9999")):
        days = [str(d) for d in b["days"] if start<=d<stop]
        check = {}
        for key,picks in groups.items():
            for hold in (5,2):
                for stress in (False,True):
                    record = replay(picks,stress,days,tape,hold,account=rules)
                    row = metrics(record)
                    row.update(key=key,hold=hold,stress=stress,signals=sum(d in picks for d in days))
                    if key=="previous":
                        old = next(v for v in baseline if v["start"]==days[0] and v["key"]=="gate"
                                   and v["hold"]==hold and v["stress"]==stress)
                        if abs(row["balance"]-old["balance"])>.001 or row["closed"]!=old["closed"]:
                            raise ValueError("上一版账本复现失败")
                    check[key,hold,stress] = row
                    results.append(row)
                    records.append(record)
        main = check["joint",5,False]
        qualified &= (main["closed"]>=40 and main["drawdown"]>=-30 and check["joint",5,True]["total"]>0
                      and all(main["total"]>check[key,5,False]["total"] for key in ("matched","previous")))
    return dict(revision="growth-21",end=end,total=len(ids),folds=folds,results=results,records=records,
                baseline=digest,model_hash=hashlib.sha256(path.read_bytes()).hexdigest(),
                plans=groups,qualified=qualified)


def save(root: Path) -> None:
    report = study(root)
    payload = json.dumps(report,ensure_ascii=False,allow_nan=False).encode()
    archive(root,payload,report["end"])
    summary = {k:v for k,v in report.items() if k not in ("records","plans")}
    summary["digest"] = hashlib.sha256(payload).hexdigest()
    with TemporaryDirectory(dir=root) as tmp:
        path = Path(tmp)/"growth-21.json"
        path.write_text(json.dumps(summary,allow_nan=False),encoding="utf8")
        path.replace(root/path.name)
    print(summary["end"],summary["digest"],summary["qualified"])


if __name__=="__main__":
    save(DATA)
