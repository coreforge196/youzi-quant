"""实验 24。分开验证信号日涨幅、买入限价和动态卖出。"""
from dataclasses import replace
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from entry_exit import END, SOURCE, frozen, save, summarize_run
from first_board import RULES
from youzi_quant.config import DATA
from youzi_quant.services.short_portfolio import AccountRules, replay

PARENT = "78c8122804ade66d99be2046162b188d266efe438129e8bfa1696fe06222fbba"
FIXED = replace(RULES, write_off_missing=True)
DYNAMIC = replace(FIXED, dynamic=True, extend_winners=True)


def alternatives(picks: dict, flags: dict) -> dict:
    """划分买入前的条件，只传递已冻结的第一名。"""
    orders = {day: [dict(rows[0], risk=3)] for day, rows in picks.items()}
    calm = {d: order for d, order in orders.items() if flags[d]["calm"]}
    strict = replace(DYNAMIC, limit=101)
    return {
        "fixed": (orders, FIXED),
        "dynamic": (orders, DYNAMIC),
        "gap": (orders, strict),
        "signal": (calm, DYNAMIC),
        "both": (calm, strict),
        "broad": ({d: v for d, v in orders.items() if flags[d]["broad"]}, DYNAMIC),
        "broad_both": ({d: v for d, v in calm.items() if flags[d]["broad"]}, strict),
    }


def independent(days: list, orders: dict, tape: Tape) -> list:
    """同信号比较退出；一侧未卖出时两侧均不计入。"""
    pairs = []
    for i, day in enumerate(days[:-1]):
        if day not in orders:
            continue
        observed = []
        for rules in (FIXED, DYNAMIC):
            record = replay({day: orders[day]}, False, days[i:i+10], tape, 5, account=rules)
            if record["remaining"]:
                record = replay({day: orders[day]}, False, days[i:], tape, 5, account=rules)
            if record["remaining"]:
                break
            observed.append(record["trades"][0]["net"] if record["trades"] else 0.0)
        if len(observed) == 2:
            pairs.append([day, *observed])
    return pairs


def paths(days: list, orders: dict, tape: Tape, rules: AccountRules, stress: bool) -> tuple:
    """依次跳过合格信号，不按实际能否成交选择起点。"""
    eligible = [d for d in days if d in orders]
    totals = []
    records = []
    for skip in range(6):
        selected = {d: orders[d] for d in eligible[skip:]}
        record = replay(selected, stress, days, tape, 5, account=rules)
        totals.append(summarize_run(record)["total"])
        records.append(record)
    row = summarize_run(records[0])
    row.update(stress=stress, signals=len(eligible), paths=totals)
    return row, records


def qualifies(results: list) -> bool:
    """两段同时过关，避免在观察到的最佳路径上单独下结论。"""
    for year in ("2017", "2024"):
        group = {(r["key"], r["stress"]): r for r in results if r["start"].startswith(year)}
        main = group["both", False]
        if (main["closed"] < 40 or main["drawdown"] < -30
                or main["total"] <= max(0, group["fixed", False]["total"])
                or min(group["both", True]["paths"]) <= 0
                or (year == "2024" and main["years"]["2026"] <= 0)):
            return False
    return True


def acceleration(tape: Tape, trades: list) -> dict:
    """只观察仍持仓时的收盘变化。使用整分交叉相乘避免边界误差。"""
    raw = tape.raw
    first_hits = [0, 0, 0]
    won = 0
    prior = []
    for trade in trades:
        stock = tape.codes[trade["code"]]
        entry = tape.days[trade["entry"]]
        signal = tape.days[trade["signal"]]
        if signal < 5 or entry != signal + 1:
            raise ValueError("信号日或买入日期异常")
        prior.append(100 * (raw["close"][signal, stock] / raw["close"][signal - 5, stock] - 1))
        stop = tape.days[trade["exit"]] + int(not trade.get("at_open"))
        value = int(raw["close"][entry, stock])
        basis = int(raw["opening"][entry, stock])
        for t in range(entry, min(entry + 3, stop)):
            if raw["status"][t, stock] in (0, 2):
                continue
            if t > entry:
                value *= int(raw["close"][t, stock])
                basis *= int(raw["prev"][t, stock])
            if basis <= 0 or value <= 0:
                raise ValueError("收盘加速诊断缺价")
            if value * 100 >= basis * 105:
                first_hits[t - entry] += 1
                won += int(trade["profit"] > 0)
                break
    return dict(first=first_hits, won=won, prior=float(np.median(prior)) if prior else None)


def omit_one(days: list, orders: dict, tape: Tape, rules: AccountRules, trades: list) -> dict:
    """每次跳过一笔实际买入信号，重新计算持仓、可用现金和后续股数。"""
    outcomes = {}
    for trade in trades:
        skip = trade["signal"]
        selected = {d: rows for d, rows in orders.items() if d != skip}
        run = replay(selected, False, days, tape, 5, account=rules)
        outcomes[skip] = summarize_run(run)["total"]
    best = max(trades, key=lambda t: t["profit"], default=None)
    recent = [t for t in trades if t["exit"].startswith("2026")]
    return dict(outcomes=outcomes, best=best["signal"] if best else None,
                recent=len(recent), wins=sum(t["profit"] > 0 for t in recent))


def study(root: Path) -> dict:
    original = frozen(root)
    payload = gzip.decompress((root / "training-history" / f"{END}-{PARENT}.json.gz").read_bytes())
    if hashlib.sha256(payload).hexdigest() != PARENT:
        raise ValueError("过滤实验归档不一致")
    prior = json.loads(payload)
    if prior["source"] != SOURCE:
        raise ValueError("两次实验的首名来自不同版本")
    with np.load(root / "anticipate-19.npz", allow_pickle=False) as data:
        raw = {k: data[k] for k in ("days", "codes", "close", "prev", "opening", "amount", "status")}
    if raw["days"][-1] != END:
        raise ValueError("日线截止日不一致")
    tape = Tape(raw)
    variants = alternatives(original["plans"]["combined"], prior["flags"])
    results, records, pairs, comparison = [], [], {}, {}
    for start, stop in (("2017", "2024"), ("2024", "9999")):
        days = [str(d) for d in raw["days"] if start <= d < stop]
        matched = independent(days, variants["fixed"][0], tape)
        pairs[start] = matched
        values = np.array([pair[1:] for pair in matched])
        difference = values[:, 1] - values[:, 0]
        comparison[start] = dict(n=len(matched), mean=values.mean(axis=0).tolist(),
                                 better=int((difference > 0).sum()), worse=int((difference < 0).sum()))
        for key, (orders, rules) in variants.items():
            for stress in (False, True):
                row, runs = paths(days, orders, tape, rules, stress)
                if key in ("fixed", "dynamic"):
                    index = next(i for i, old in enumerate(prior["results"]) if old["key"] == "base"
                                 and old["dynamic"] == rules.dynamic and old["stress"] == stress
                                 and old["start"] == days[0])
                    if runs[0] != prior["records"][index]:
                        raise ValueError("基准账户重放与实验 23 不符")
                if key in ("fixed", "dynamic", "both") and not stress:
                    row["acceleration"] = acceleration(tape, runs[0]["trades"])
                    row["omission"] = omit_one(days, orders, tape, rules, runs[0]["trades"])
                results.append(dict(row, key=key))
                records.append(runs)
    return dict(revision="exit-check-24", source=PARENT, end=END, comparison=comparison,
                records=records, plans=pairs, results=results, qualified=qualifies(results))


if __name__ == "__main__":
    save(study(DATA), DATA)
