"""持续活跃、行业和主板条件的冻结对照，不把近期标题带回历史。"""
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from desk_replay import replay_desk
from leader_features import load_snapshots
from macd_520 import evaluate
from speed_train import DATA, END, dataset
from youzi_quant.services import attention, flow_strength
from youzi_quant.services.stock_timing import POINTS_SHA
from youzi_quant.services.weekly_performance import monthly_performance, weekly_performance


def daily(raw: dict, i: int, sector: np.ndarray) -> list[dict]:
    """先向量化过滤必要条件，再以线上量价、行业排名和活跃度函数逐股核实。"""
    lo, hi = np.searchsorted(raw["t"], [i, i+1])
    x = raw["x"][lo:hi]
    stocks = raw["c"][lo:hi][np.isfinite(x[:, 17]) & (x[:, 4] >= .5)]
    window = slice(i-19, i+1)
    bars = {key:raw[key][window] for key in ("close", "prev", "amount")}
    bars["valid"] = raw["status"][window] == 1
    price, prev, amt = (bars[key][-5:] for key in ("close", "prev", "amount"))
    up = price > prev
    money = amt.sum(axis=0)
    active = ((price*100 >= prev*103) & (amt >= 1e8)).sum(axis=0)
    liquid = (amt >= 1e8).sum(axis=0)
    shortlist = stocks[(liquid[stocks] >= 3) & (active[stocks] > 0)]
    if not len(shortlist):
        return []
    valid = bars["valid"][-1]
    market = float(up[-1, valid].mean())
    sizes = np.bincount(sector[valid], minlength=int(sector.max())+1)
    rising = np.bincount(sector[valid & up[-1]], minlength=len(sizes))
    result = []
    for j, metrics in zip(shortlist, flow_strength.measure(bars, sector, shortlist), strict=True):
        if not metrics["matched"]:
            continue
        group = sector[j]
        share = float(amt[up[:,j],j].sum() / money[j])
        breadth = float(rising[group]/sizes[group])
        keep, grade, _ = attention.evaluate(metrics, int(liquid[j]), int(active[j]), share,
                                           market, breadth, None)
        if keep:
            result.append(dict(day=str(raw["days"][i]), code=str(raw["codes"][j]),
                               price=float(price[-1,j])/100, active=int(active[j]),
                               amount=metrics["amount5"], leader=grade == "板块走强", market=market))
    return result


def choose(rows: list[dict]) -> dict:
    """前三组同池、同日，只比较排序。第四组在弱市留空。"""
    def strength(row: dict) -> tuple:
        return -row["active"], -row["amount"], row["code"]

    if not rows:
        return {}
    leader = min(rows, key=lambda r:(not r["leader"], *strength(r)))
    choices = dict(A=min(rows, key=lambda r:(-r["amount"], r["code"])),
                   B=min(rows, key=strength), C=leader)
    if leader["leader"] and leader["market"] > .5:
        choices["D"] = leader
    return choices


def periods(ledger: list[dict], weekly: bool) -> dict:
    """净值逐周、逐月连续结转，空仓周期也计入总数。"""
    result = weekly_performance(ledger) if weekly else monthly_performance(ledger)
    rows = result["weeks" if weekly else "months"]
    if result["pending"]:
        rows.append(result["pending"])
    rates = [r["total"] for r in rows]
    return dict(count=len(rates), positive=sum(r > 0 for r in rates),
                goal=sum(r["reached"] for r in rows), worst=min(rates), best=max(rates))


def account(days: list[str], picks: dict, tape: Tape) -> dict:
    """同一撮合器统一检查加费、去三笔、期末持仓和收益归因。"""
    report = evaluate(days, picks, tape)
    run = replay_desk(days, picks, tape)
    report.update(weeks=periods(run["ledger"], True), months_detail=periods(run["ledger"], False),
                  realized=run["realized"], floating=run["floating"], occupied=run["occupied"])
    return report


def study(root: Path) -> dict:
    """使用实际冻结首名，禁止从买入或平仓记录倒推信号。"""
    blob = (root / "fill-trades-82.json").read_bytes()
    if hashlib.sha256(blob).hexdigest() != POINTS_SHA:
        raise ValueError("实验 82 首名记录指纹不符")
    formal = json.loads(blob)
    original = {r["day"]:[r] for r in formal["events"] if r["kind"] == "signal"}
    reference = json.loads(Path(__file__).with_name("period_sector_82.json").read_bytes())
    waves = json.loads((root / "wave-comparison.json").read_bytes())
    raw = dataset(root)
    tape = Tape(raw)
    snapshots, sectors = load_snapshots(root / "ashare_pit.duckdb", raw["codes"], END)
    days = raw["days"]
    plans = {key:{} for key in "ABCD"}
    counts = {}
    for i in np.flatnonzero(days >= "2019"):
        day = str(days[i])
        slot = int(np.searchsorted(snapshots, day)) - 1
        if slot < 0 or snapshots[slot] >= day:
            raise ValueError("缺少时点行业")
        rows = daily(raw, i, sectors[slot])
        counts[day] = len(rows)
        for key, pick in choose(rows).items():
            plans[key][day] = [pick]
        if i % 500 == 0:
            print(day, flush=True)
    results = {}
    for key, start, end in (("early","2019","2024"), ("recent","2024","2027")):
        cal = days[(days >= start) & (days < end)].tolist()
        runs = {name:account(cal, picks, tape) for name, picks in plans.items()}
        if key == "recent":
            if cal != formal["days"]:
                raise ValueError("实验 82 日历不符")
            control = account(cal, original, tape)
            frozen = reference["windows"][key]["fill"]["summary"]
            if any(abs(control[k]-frozen[k]) > 1e-7 for k in ("total","drawdown","win","closed")):
                raise ValueError("实验 82 对照不符")
            runs["formal"] = control
        prior = waves["windows"][key]["并集"]["model"]
        if prior["start"] != cal[0] or prior["end"] != cal[-1]:
            raise ValueError("三形态回测日期不符")
        hurdle = max(runs["A"]["total"], prior["total"], runs.get("formal",{}).get("total",0))
        for name in "BCD":
            r = runs[name]
            r["pass"] = (r["closed"] >= 30 and min(r["total"],r["stress"],r["trimmed"]) > 0
                         and r["total"] > hurdle)
        changed = sum(plans["B"].get(d) != plans["C"].get(d) for d in cal)
        results[key] = dict(days=len(cal), hits=sum(counts[d] for d in cal), changed=changed,
                            wave=prior["total"], accounts=runs)
    passed = {k:all(w["accounts"][k]["pass"] for w in results.values()) for k in "BCD"}
    return dict(windows=results, passed=passed, plans=plans, counts=counts)


if __name__ == "__main__":
    report = study(DATA)
    payload = json.dumps(report, ensure_ascii=False, allow_nan=False, sort_keys=True).encode()
    path = DATA / "attention-history-v1.json"
    if not path.exists():
        with path.open("xb") as output:
            output.write(payload)
    elif path.read_bytes() != payload:
        raise ValueError("已有不同的历史结果，保留原件")
    print(report["passed"])
