"""实验 18。五个案例留出，滚动验证主板首板后的延续。"""
from collections import defaultdict
from datetime import date
import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from account_return import fit_return, summarize
from burst_study import choose
from first_board_inputs import EXAMPLES
from youzi_quant.config import DATA
from youzi_quant.repositories.training_archive import archive
from youzi_quant.services.short_portfolio import AccountRules, available, replay

FEATURES = ("price", "amount", "gap", "spread", "flat", "multiple", "peak",
            "r5", "dry", "ma5", "ma20", "k", "d", "j", "j_change", "macd",
            "macd_change", "market", "peers")
RULES = AccountRules(limit=103, price_band=(100,1000), single_full=True)


def label(bar: tuple | None, price: float) -> bool | None:
    """次日正常收盘才有标签，停牌、风险警示或昨收断裂保持未知。"""
    if not bar or not bar[3] or bar[4] or min(bar[1],bar[2],bar[5])<=0:
        return None
    close, prev = round(bar[1]*100), round(price*100)
    if not (prev*9+5)//10 <= close <= (prev*11+5)//10:
        return None
    if round(bar[2]*100) != prev:
        return None
    return close == (prev*11+5)//10


def cases_report(cases: dict) -> list[dict]:
    examples = []
    for code, name in EXAMPLES.items():
        rows = cases[code]
        recent = [r for r in rows if r["day"] >= "2024" and r["hit"] is not None]
        hits = [r for r in recent if r["hit"]]
        examples.append(dict(code=code, name=name, n=len(recent), hits=len(hits),
                             latest=next((r for r in reversed(rows) if r["hit"]), None),
                             longest=max(hits, key=lambda r:(r["streak"],r["day"]),default=None)))
    return examples


def predict(days: list, pool: list, tape: dict, examples: list[dict]) -> tuple:
    """时间扩窗，显式限定已成熟标签。代码、日期和次日行情不进特征。"""
    following = dict(zip(days, days[1:]))
    groups = defaultdict(list)
    labels = {}
    samples = []
    periods = defaultdict(list)
    for day in days:
        if day >= "2017":
            d = date.fromisoformat(day)
            periods[d.replace(month=1+3*((d.month-1)//3), day=1).isoformat()].append(day)
    for row in sorted(pool, key=lambda r:(r["day"],-r["multiple"],-r["amount"],r["code"])):
        day, code = row["day"], row["code"]
        if code in EXAMPLES:
            raise ValueError("案例混入训练")
        groups[day].append(row)
        end = following.get(day)
        outcome = label(tape.get((end,code)), row["price"])
        if outcome is not None:
            labels[day,code] = outcome
            samples.append((end, [row.get(k) for k in FEATURES], int(outcome)))
    model_text = ""
    forecasts, folds = [], []
    for start, dates in periods.items():
        train = [r for r in samples if r[0] < start]
        positive = sum(r[2] for r in train)
        tests = [r for day in dates for r in groups.get(day, [])]
        if not tests or len(train)<120 or min(positive, len(train)-positive)<10:
            continue
        model = fit_return([(end,np.asarray(x,dtype=float),y) for end,x,y in train], binary=True)
        model_text = model.model_to_string()
        threshold = 1.5*positive/len(train)
        features = np.array([[r.get(k) for k in FEATURES] for r in tests], dtype=float)
        scores = model.predict(features, num_threads=2)
        for r, score in zip(tests,scores,strict=True):
            r.update(second=float(score), second_min=threshold)
            forecasts.append((r["day"],r["code"],float(score),threshold))
        # 案例只使用该季的模型打分，不影响训练、排名、阈值和组合账户。
        for example in examples:
            if example["day"] not in dates:
                continue
            if not 1 <= example["price"] <= 10 or example["amount"] < 1 or not example.get("multiple"):
                example["status"] = "池外"
                continue
            x = np.asarray([[example.get(k) for k in FEATURES]], dtype=float)
            score = float(model.predict(x, num_threads=2)[0])
            example.update(score=score, threshold=threshold, status="过门槛" if score>=threshold else "未过门槛")
        folds.append(dict(start=start, train=len(train), positive=positive,
                          last_label=train[-1][0], test=len(tests), threshold=threshold,
                          gain=model.feature_importance(importance_type="gain").tolist()))
        print(start,len(train),positive,len(tests),flush=True)
    return groups, labels, folds, forecasts, model_text


def evaluate(dates: list, picks: dict, tape: dict, labels: dict, stress: bool) -> tuple:
    run = replay(picks,stress,dates,tape,1,account=RULES)
    ledger, trades = run["ledger"],run["trades"]
    stats = summarize(ledger, trades)
    monthly = defaultdict(list)
    for r in ledger:
        monthly[r["day"][:7]].append(r)
    returns = {m:100*(v[-1]["nav"]/v[0]["before"]-1) for m,v in monthly.items() if m!=dates[-1][:7]}
    n = hits = tradable = captured = 0
    closed = {(t["signal"],t["code"]) for t in trades}
    for day, tomorrow in zip(dates,dates[1:]):
        for row in picks.get(day, []):
            code = row["code"]
            if (day, code) not in labels:
                continue
            n += 1
            if labels[day,code]:
                hits += 1
                bar = tape[tomorrow,code]
                tradable += int(available(bar,RULES.price_band) and RULES.accepts(row["price"],bar))
                captured += int((day,code) in closed)
    stats.update(n=n,hits=hits,tradable=tradable,captured=captured,rate=100*hits/n if n else None,
                 stress=stress,months=len(returns),target=sum(v>=30 for v in returns.values()),
                 best=max(returns.values(),default=None),worst=min(returns.values(),default=None),
                 remaining=run["remaining"],fees=run["fees"])
    return stats,dict(ledger=ledger,trades=trades,monthly=returns)


def study(raw: dict) -> dict:
    days = raw["days"]
    tape = {(d,c):tuple(bar) for d,c,*bar in raw["quotes"]}
    examples = [row for rows in raw["cases"].values() for row in rows]
    groups, labels, folds, forecasts, model = predict(days,raw["pool"],tape,examples)
    signals = choose(days, groups, "second")
    results, records = [], []
    qualified = True
    for first,end in (("2017","2024"),("2024","9999")):
        dates = [d for d in days if first<=d<end]
        check = {}
        for key,picks in signals.items():
            for stress in (False,True):
                stats,journal = evaluate(dates,picks,tape,labels,stress)
                stats["key"] = key
                check[key,stress] = stats
                results.append(stats)
                records.append(journal)
        gate,base = check["gate",False],check["matched",False]
        qualified &= (gate["closed"]>=60 and gate["total"]>base["total"] and check["gate",True]["total"]>0
                      and gate["rate"] is not None and base["rate"] is not None and gate["rate"]>base["rate"])
    counts = {}
    for hit in (False,True):
        rows = [r for r in raw["pool"] if labels.get((r["day"],r["code"])) is hit]
        medians = {}
        for key in FEATURES:
            values = [r[key] for r in rows if r.get(key) is not None]
            medians[key] = float(np.median(values)) if values else None
        counts[str(hit)] = dict(n=len(rows),medians=medians)
    return dict(revision="first-board-18", end=days[-1], total=len(raw["pool"]), examples=cases_report(raw["cases"]),
                results=results, qualified=qualified, counts=counts, features=FEATURES, forecasts=forecasts,
                folds=folds, records=records, model=model, cases=raw["cases"],
                current=signals["gate"].get(days[-1],[]))


def publish(root: Path, data: dict) -> None:
    """校验后保存完整证据，页面摘要不包含模型和账户流水。"""
    if not data["folds"] or any(f["last_label"]>=f["start"] for f in data["folds"]):
        raise ValueError("标签日期越界")
    path = root/"first-board-18.json"
    if path.exists():
        old = json.loads(path.read_bytes())
        previous = root/"training-history"/(old["end"]+"-"+old["digest"]+".json.gz")
        frozen = json.loads(gzip.decompress(previous.read_bytes()))
        if data["end"]<old["end"] or frozen["forecasts"]!=[list(r) for r in data["forecasts"] if r[0]<=old["end"]]:
            raise ValueError("原预测发生变化，保留原版")
    payload = json.dumps(data,allow_nan=False,ensure_ascii=False).encode()
    archive(root,payload,data["end"])
    summary = {k:data[k] for k in ("revision","end","examples","counts","total","results","qualified","current")}
    summary["digest"] = hashlib.sha256(payload).hexdigest()
    with TemporaryDirectory(dir=root) as tmp:
        target = Path(tmp)/path.name
        target.write_text(json.dumps(summary,allow_nan=False,ensure_ascii=False),encoding="utf8")
        target.replace(path)


if __name__ == "__main__":
    raw = json.loads(gzip.decompress((DATA/"first-board-inputs.json.gz").read_bytes()))
    publish(DATA,study(raw))
