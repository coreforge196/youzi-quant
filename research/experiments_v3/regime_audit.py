"""实验 27～28 的固定账户月度、持仓占位和漏单敏感性复核。"""
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from entry_exit import END, save
from regime_train import INPUT_HASH
from speed_train import DATA, RULES
from youzi_quant.services.short_portfolio import available, replay

SOURCE = "57e36aca190432c35cd2e29d7306caefd1c48bf6f51c7d7c2c682aa35ab27bc0"


def monthly(ledger: list[dict]) -> dict:
    """按各月首日开盘前和月末净资产计算收益，末月不完整时单列。"""
    initial, rates = {}, {}
    for row in ledger:
        month = row["day"][:7]
        before = initial.setdefault(month, row["before"])
        rates[month] = 100 * (row["nav"] / before - 1)
    partial = rates.pop(END[:7], None)
    values = np.array(list(rates.values()))
    return dict(periods=len(values), positive=int((values > 0).sum()), flat=int((values == 0).sum()),
                hits=int((values >= 30 - 1e-10).sum()), median=float(np.median(values)),
                worst=float(values.min()), partial=partial, returns=rates)


def explain(days: list[str], picks: dict, record: dict, tape: Tape) -> dict:
    """使用期初资产与可交易性独立复核，先尝试入场再卖出。"""
    indices = {d: i for i, d in enumerate(days)}
    closed = {trade["signal"]: trade for trade in record["trades"]}
    bought = blocked = missed = 0
    occupied_until = -1
    for i, day in enumerate(days[:-1]):
        if day not in picks:
            continue
        if i + 1 <= occupied_until:
            blocked += 1
            continue
        order, = picks[day]
        bar = tape.get((days[i + 1], order["code"]))
        ceiling = round(order["price"] * 100) * RULES.limit // 100
        cash = record["ledger"][i + 1]["before"]
        if (not available(bar, RULES.price_band) or not RULES.accepts(order["price"], bar)
                or cash < ceiling * 1.0008):
            missed += 1
            continue
        bought += 1
        if day in closed:
            trade = closed[day]
            if trade["entry"] != days[i + 1] or trade["code"] != order["code"]:
                raise ValueError("成交日期或代码不符")
            occupied_until = indices[trade["exit"]]
        else:
            occupied_until = len(days)
    if bought != len(closed) + record["remaining"] or blocked + missed != record["skipped"]:
        raise ValueError("信号计数不一致")
    return dict(bought=bought, blocked=blocked, missed=missed, pending=int(days[-1] in picks))


def audit(root: Path) -> dict:
    """核对冻结文件并重新撮合，保留每条高费漏单路径的收益。"""
    payload = gzip.decompress((root / "training-history" / f"{END}-{SOURCE}.json.gz").read_bytes())
    src = root / "anticipate-19.npz"
    if hashlib.sha256(payload).hexdigest() != SOURCE or hashlib.sha256(src.read_bytes()).hexdigest() != INPUT_HASH:
        raise ValueError("冻结文件核对失败")
    report = json.loads(payload)
    with np.load(src, allow_pickle=False) as source:
        tape = Tape({k: source[k] for k in ("days", "codes", "close", "opening", "prev", "status", "amount")})
    masks = np.random.default_rng(20261219).random((100, len(tape.days))) >= 0.1
    results, records = [], []
    for row, runs in zip(report["results"], report["records"], strict=True):
        if row["stress"]:
            continue
        start, key = row["start"], row["key"]
        days = [str(d) for d in tape.raw["days"] if start <= d <= row["end"]]
        orders = {d: report["plans"][key][d] for d in days if d in report["plans"][key]}
        counts = explain(days, orders, runs[0], tape)
        if sum(counts.values()) != row["signals"]:
            raise ValueError("未能还原所有信号")
        totals = []
        for keep in masks:
            subset = {d: v for d, v in orders.items() if keep[tape.days[d]]}
            run = replay(subset, True, days, tape, 5, account=RULES)
            totals.append(100 * (run["ledger"][-1]["nav"] / 40000 - 1))
        month = monthly(runs[0]["ledger"])
        records.append(dict(returns=month.pop("returns"), paths=totals))
        results.append(dict(start=start, key=key, month=month, orders=counts,
                            p10=float(np.quantile(totals, 0.1)), median=float(np.median(totals)),
                            losses=sum(t < 0 for t in totals)))
    return dict(revision="regime-28-stress", source=SOURCE, end=END, results=results, records=records)


if __name__ == "__main__":
    save(audit(DATA), DATA)
