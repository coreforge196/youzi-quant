"""实验 25。三日加速模型逐日选首名并与实验 24 的单股账户对照。"""
from pathlib import Path
import gzip
import hashlib
import json

import numpy as np

from anticipate import Tape
from entry_exit import END, filter_plans, frozen, save
from exit_check import acceleration, paths
from speed_train import COLUMNS, FILE, RULES, dataset, inputs
from stock_methods import trend
from youzi_quant.config import DATA

PREVIOUS = "8c43e31da07b6151ca4ae890eb9d15e88db455474e63cabd7948e0bf2e14dd5b"


def choose(x: np.ndarray, scores: np.ndarray, rates: np.ndarray, strong: np.ndarray,
           stocks: np.ndarray, risk: np.ndarray | None = None) -> dict:
    """只允许使用当天的股票截面和之前季度拟合出的分数。"""
    environment = (x[:, COLUMNS.index("breadth")] > 0.5) & (x[:, COLUMNS.index("industry")] > 0.5)
    eligible = environment & strong
    speed, growth = scores.T
    passed = eligible & (speed >= 2 * rates)
    positive = eligible & (growth > 0)
    joint = passed & positive
    amount = x[:, COLUMNS.index("amount")]
    winners = {}
    comparisons = [
        ("joint", joint, speed, growth),
        ("speed", passed, speed, amount),
        ("growth", positive, growth, amount),
        ("amount", eligible & joint.any(), amount, amount),
    ]
    if risk is not None:
        adjusted = speed - 0.5 * risk[:, 0]
        comparisons += [("adjusted", joint, adjusted, growth), ("wide", positive, adjusted, growth)]
    for name, mask, first, second in comparisons:
        rows = np.flatnonzero(mask)
        if rows.size:
            ranking = np.lexsort((stocks[rows], -amount[rows], -second[rows], -first[rows]))
            winners[name] = int(rows[ranking[0]])
    if risk is not None:
        winners.pop("speed", None)
        winners.pop("amount", None)
        first = winners.get("joint")
        if first is not None and risk[first, 0] <= risk[first, 1]:
            winners["reject"] = first
    return winners


def rank(raw: dict, ids: np.ndarray, x: np.ndarray, scores: np.ndarray, rates: np.ndarray,
         risk: np.ndarray | None = None) -> tuple:
    """保存每个版本的决定及证据，独立于未来的可成交标签。"""
    names = ("joint", "speed", "growth", "amount") if risk is None else (
        "joint", "growth", "adjusted", "reject", "wide")
    plans = {key: {} for key in names}
    lookup = {}
    days, stocks = raw["t"][ids], raw["c"][ids]
    for i, date in enumerate(raw["days"]):
        if date < "2017":
            continue
        left, right = np.searchsorted(days, [i, i + 1])
        if left == right:
            continue
        section = slice(left, right)
        codes = stocks[section]
        strong = trend(raw, i, codes)
        decided = choose(x[section], scores[section], rates[section], strong, codes, None if risk is None else risk[section])
        for j, stock in enumerate(codes, left):
            lookup[str(date), str(raw["codes"][stock])] = j
        for name, offset in decided.items():
            pos = left + offset
            stock = stocks[pos]
            plans[name][str(date)] = [dict(day=str(date), code=str(raw["codes"][stock]),
                                           price=int(raw["close"][i, stock]) / 100, risk=3,
                                           speed=float(scores[pos, 0]), growth=float(scores[pos, 1]),
                                           cutoff=float(2 * rates[pos]))]
            if risk is not None:
                plans[name][str(date)][0].update(loss=float(risk[pos, 0]), prior=float(risk[pos, 1]))
    return plans, lookup


def signal_stats(picks: dict, days: list, stop: int, lookup: dict, labels: dict) -> dict:
    """每个观察日独立空仓，限定实际结果在该评估窗口内可见。"""
    positions = [lookup[d, picks[d][0]["code"]] for d in days if d in picks]
    valid = [i for i in positions if labels["known"][i] <= stop]
    counts = np.bincount(labels["stage"][valid], minlength=4)
    return dict(signals=len(positions), unknown=len(positions) - len(valid), missed=int(counts[0]),
                slow=int(counts[1]), reversal=int(counts[2]), kept=int(counts[3]))


def qualifies(rows: list) -> bool:
    """按登记条件判断，不从候选结果里重选主组。"""
    for year in ("2017", "2024"):
        group = {(r["key"], r["stress"]): r for r in rows if r["start"].startswith(year)}
        main = group["joint", False]
        if (main["closed"] < 40 or main["total"] <= 0 or main["drawdown"] < -30
                or min(group["joint", True]["paths"]) <= 0
                or (year == "2024" and main["years"]["2026"] <= 0)):
            return False
        for name in ("previous", "amount"):
            other = group[name, False]
            if (not other["closed"] or main["total"] <= other["total"]
                    or main["acceleration"]["won"] * other["closed"]
                    <= other["acceleration"]["won"] * main["closed"]):
                return False
    return True


def verify(record: dict, tape: Tape, lookup: dict, labels: dict) -> None:
    """对每一笔成交核验独立训练标签和连续账户的一致性。"""
    for trade in record["trades"]:
        i = lookup[trade["signal"], trade["code"]]
        match = acceleration(tape, [trade])
        stage = 1 + int(any(match["first"])) + match["won"]
        if labels["known"][i] != tape.days[trade["exit"]] or labels["stage"][i] != stage:
            raise ValueError(f"退出或加速标签不一致 {trade['signal']} {trade['code']}")


def evaluate(plans: dict, lookup: dict, tape: Tape, labels: dict, prior: dict) -> tuple:
    """对并行策略使用完全一致的日历、费用与起点，并逐笔校验前序对照。"""
    raw = tape.raw
    controls = ("previous",) if "previous" in plans else ("joint", "growth")
    rows, records = [], []
    for first, stop in (("2017", "2024"), ("2024", "9999")):
        days = [str(d) for d in raw["days"] if first <= d < stop]
        for key, picks in plans.items():
            signals = signal_stats(picks, days, tape.days[days[-1]], lookup, labels)
            for stress in (False, True):
                row, runs = paths(days, picks, tape, RULES, stress)
                if key in controls:
                    old_key = "both" if key == "previous" else key
                    index = next(i for i, r in enumerate(prior["results"]) if r["start"] == days[0]
                                 and r["key"] == old_key and r["stress"] == stress)
                    if prior["records"][index] != runs:
                        raise ValueError("上版账户复现不一致")
                if not stress:
                    verify(runs[0], tape, lookup, labels)
                row.update(key=key, events=signals, acceleration=acceleration(tape, runs[0]["trades"]))
                if "previous" not in plans:
                    row["losses"] = sum(t["net"] <= -3 for t in runs[0]["trades"])
                rows.append(row)
                records.append(runs)
    return rows, records


def study(root: Path) -> dict:
    raw = dataset(root)
    ids, x = inputs(raw)
    tape = Tape(raw)
    path = root / FILE
    with np.load(path, allow_pickle=False) as model:
        np.testing.assert_equal(model["ids"], ids)
        np.testing.assert_equal(model["days"], raw["days"][raw["t"][ids]])
        np.testing.assert_equal(model["codes"], raw["codes"][raw["c"][ids]])
        np.testing.assert_equal(model["columns"], np.array(COLUMNS))
        folds = json.loads(str(model["folds"]))
        if any(f["last"] >= f["start"] for f in folds):
            raise ValueError("发现跨期标签")
        scores, rates = model["scores"], model["rates"]
        plans, lookup = rank(raw, ids, x, scores, rates)
        labels = {name: model[name] for name in ("known", "stage")}
    base, _ = filter_plans(raw, frozen(root)["plans"]["combined"])
    plans["previous"] = base["calm"]
    if plans["joint"].keys() != plans["amount"].keys():
        raise ValueError("成交额对照与主组日期不同")
    payload = gzip.decompress((root / "training-history" / f"{END}-{PREVIOUS}.json.gz").read_bytes())
    if hashlib.sha256(payload).hexdigest() != PREVIOUS:
        raise ValueError("实验 24 账本校验失败")
    prior = json.loads(payload)
    rows, records = evaluate(plans, lookup, tape, labels, prior)
    return dict(revision="speed-25", end=END, source=PREVIOUS, samples=len(ids), folds=folds,
                model=hashlib.sha256(path.read_bytes()).hexdigest(), qualified=qualifies(rows),
                plans=plans, records=records, results=rows)


if __name__ == "__main__":
    save(study(DATA), DATA)
