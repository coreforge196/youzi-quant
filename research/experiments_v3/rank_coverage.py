"""实验 38。逐日还原三套完整排名，检验扩大观察范围能否支持个股单独选法。"""
from collections import Counter
import hashlib
from pathlib import Path

import numpy as np

from anticipate import Tape
from entry_coverage import coverage
from entry_exit import save
from leader_study import RISK_FILE, RISK_HASH
from leader_train import OUTPUT, PARENT
from personal_audit import frozen
from personal_exit import POOLS, independent, states
from regime_study import PERIODS
from regime_train import INPUT_HASH, MODEL_FILE, SPEED_HASH
from short_flow import PARENT_LEDGER
from speed_train import COLUMNS, DATA, END, FILE, RULES, dataset
from youzi_quant.services.short_portfolio import available

COVERAGE = "f093f13947115654ec986c3ec766b78b8b3a0dd7a18d1ab9b15042423bd7f8e2"
DEPTHS = (1, 5, 10)


def rank_day(codes: np.ndarray, amount: np.ndarray, old: np.ndarray, loss: np.ndarray,
             flow: np.ndarray) -> dict[str, np.ndarray]:
    """仅根据收盘预测排序。0 表示原净增长门槛未通过，不能进入任何档位。"""
    if len(np.unique(codes)) != len(codes):
        raise ValueError("同日股票重复")
    if not all(np.isfinite(x).all() for x in (amount, old, loss, flow)):
        raise ValueError("当日预测或成交额缺失")
    pool = np.flatnonzero(old[:, 1] > 0)
    adjusted = old[pool, 0] - loss[pool] * .5
    tie = codes[pool], -amount[pool]
    orders = {
        "flow": np.lexsort((*tie, -adjusted, -flow[pool])),
        "wide": np.lexsort((*tie, -old[pool, 1], -adjusted)),
        "growth": np.lexsort((*tie, -old[pool, 1])),
    }
    ranks = {}
    for key, order in orders.items():
        ranks[key] = np.zeros(len(codes), dtype=int)
        ranks[key][pool[order]] = np.arange(1, len(pool) + 1)
    return ranks


def rankings(root: Path, prior: dict) -> tuple[list[dict], np.ndarray]:
    """核对来源和样本索引，先冻结完整排名，之后才加入成交与退出标签。"""
    artifacts = {"anticipate-19.npz": INPUT_HASH, FILE: SPEED_HASH, MODEL_FILE: PARENT,
                 RISK_FILE: RISK_HASH, OUTPUT: prior["model"]}
    for name, digest in artifacts.items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"{name} 与原文件不一致")
    raw = dataset(root)
    with np.load(root / OUTPUT, allow_pickle=False) as leader, np.load(root / MODEL_FILE, allow_pickle=False) as base:
        np.testing.assert_array_equal(leader["rows"], base["rows"])
        rows = leader["rows"]
        flow = leader["scores"][:, leader["names"].tolist().index("flow")]
    with np.load(root / FILE, allow_pickle=False) as speed, np.load(root / RISK_FILE, allow_pickle=False) as risk:
        ids = speed["ids"][rows]
        old, loss = speed["scores"][rows], risk["scores"][rows]
        t, c = raw["t"][ids], raw["c"][ids]
        days, codes = raw["days"][t], raw["codes"][c]
        np.testing.assert_array_equal(days, speed["days"][rows])
        np.testing.assert_array_equal(codes, speed["codes"][rows])
    amounts = raw["x"][ids, COLUMNS.index("amount")]
    if np.any(np.diff(t) < 0):
        raise ValueError("信号日乱序")
    first = np.searchsorted(days, "2017")
    events = []
    winners = {k: {} for k in POOLS}
    for date in np.unique(days[first:]):
        day = str(date)
        left, right = np.searchsorted(days, date), np.searchsorted(days, date, side="right")
        block = slice(left, right)
        ranks = rank_day(codes[block], amounts[block], old[block], loss[block], flow[block])
        month = 1 + 3 * ((int(day[5:7]) - 1) // 3)
        for j, code in enumerate(codes[block]):
            order = {k: int(ranks[k][j]) for k in POOLS}
            for key, rank in order.items():
                if rank == 1:
                    winners[key][day] = str(code)
            events.append(dict(day=day, code=str(code), quarter=f"{day[:4]}-{month:02}-01", ranks=order))
    for key in POOLS:
        expected = {day: picks[0]["code"] for day, picks in prior["plans"][key].items()}
        if winners[key] != expected:
            raise ValueError(f"{key} 原始首名或日期有差异")

    with np.load(root / FILE, allow_pickle=False) as speed:
        stage = speed["stage"][rows[first:]]
        known = speed["known"][rows[first:]]
    calendar = raw["days"]
    tape = Tape(raw)
    buckets = states(raw, t[first:], c[first:])
    for event, d, stock, bucket, label, end in zip(events, t[first:], c[first:], buckets, stage, known, strict=True):
        if d + 1 == len(calendar):
            status = "待次日"
        else:
            bar = tape.get((calendar[d + 1], event["code"]))
            filled = available(bar, RULES.price_band) and RULES.accepts(raw["close"][d, stock] / 100, bar)
            if filled != (label != 0) or (not filled and end != d + 1):
                raise ValueError("次日成交与原标签不符")
            status = "未成交"
            if filled:
                status = "已退出" if label > 0 else "未平仓"
        event.update(bucket=int(bucket), status=status, exit=str(calendar[end]) if label > 0 else None)
    events.sort(key=lambda r: (r["day"], r["code"]))
    return events, calendar


def observe(events: list[dict], calendar: np.ndarray, depth: int) -> list[dict]:
    """同一观察深度只保留一个股票日，合并后按同股实际持仓去重。"""
    selected = []
    for event in events:
        models = [key for key, rank in event["ranks"].items() if 0 < rank <= depth]
        if models:
            selected.append(dict(event, models=models))
    if not selected:
        return []
    times = np.searchsorted(calendar, [e["day"] for e in selected])
    exits = np.searchsorted(calendar, [e["exit"] or "9999" for e in selected])
    codes, stocks = np.unique([e["code"] for e in selected], return_inverse=True)
    filled = np.array([e["status"] in ("已退出", "未平仓") for e in selected])
    keep = set(independent(times, stocks, exits, filled, len(codes)))
    for j, e in enumerate(selected):
        e["retained"] = j in keep
    decisions = []
    for cutoff in sorted({e["quarter"] for e in selected}):
        decisions.extend(coverage(selected, cutoff))
    return decisions


def summary(rows: list[dict]) -> dict:
    """分母为股票日。历史计数仅包含当季首日之前已经退出的独立机会。"""
    return dict(signals=len(rows), consensus=sum(r["common"] for r in rows),
                none=sum(r["events"] == 0 for r in rows),
                median=float(np.median([r["events"] for r in rows])),
                maximum=max(r["events"] for r in rows),
                once=sum(r["second"] >= 1 for r in rows),
                twelve=sum(r["second"] >= 12 for r in rows),
                pooled=sum(r["supported"] for r in rows))


def study(root: Path) -> dict:
    """逐条核对原深度，再在固定首名分母和每档实际分母上分别汇总。"""
    prior = frozen(root, PARENT_LEDGER)
    reference = frozen(root, COVERAGE)["records"]
    first = {(e["day"], e["code"]) for e in reference}
    events, calendar = rankings(root, prior)
    results, decisions = [], {}
    for depth in DEPTHS:
        records = observe(events, calendar, depth)
        if depth == 1 and records != reference:
            raise ValueError("原始首名覆盖未复现")
        decisions[str(depth)] = records
        for start, stop in PERIODS:
            rows = [r for r in records if start <= r["day"] < stop]
            fixed = [r for r in rows if (r["day"], r["code"]) in first]
            if len(fixed) != sum(start <= day < stop for day, _ in first):
                raise ValueError("固定分母缺失")
            results.append(dict(start=start, depth=depth, fixed=summary(fixed), all=summary(rows)))
    pool = [e for e in events if e["ranks"]["flow"]]
    return dict(revision="rank-coverage-38", end=END, source=PARENT_LEDGER, reference=COVERAGE,
                candidates=len(events), positive=len(pool), outcomes=Counter(e["status"] for e in pool),
                results=results, records=dict(candidates=events, decisions=decisions))


if __name__ == "__main__":
    save(study(DATA), DATA)
