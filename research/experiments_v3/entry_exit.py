"""实验 23。冻结原首名，分离活跃度、行业强度、防追高和退出的贡献。"""
from collections import Counter, defaultdict
from dataclasses import replace
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from anticipate_inputs import FEATURES
from first_board import RULES
from net_growth_study import metrics
from youzi_quant.config import DATA
from youzi_quant.repositories.training_archive import archive
from youzi_quant.services.short_portfolio import replay

SOURCE = "92321ea5d37a22837e4624c721224fa077ad9ef57526a2409d2dfeb68c1fdb1e"
END = "2026-12-17"


def frozen(root: Path) -> dict:
    """只读上一实验的原始计划与账户结果。"""
    path = root / "training-history" / f"{END}-{SOURCE}.json.gz"
    payload = gzip.decompress(path.read_bytes())
    if hashlib.sha256(payload).hexdigest() != SOURCE:
        raise ValueError("原组合存档校验失败")
    return json.loads(payload)


def evidence(raw: dict, day: int, stock: int, x: np.ndarray) -> dict:
    """仅计算信号日能观察到的价格、活跃度与市场宽度。"""
    if day < 20:
        raise ValueError("信号前日线不足")
    window = slice(day - 20, day + 1)
    prices = raw["close"][window, stock].astype(np.int64)
    previous = raw["prev"][window, stock]
    if (not np.all(raw["status"][window, stock] == 1)
            or not np.array_equal(prices[:-1], previous[1:])):
        raise ValueError("信号日线不连续")
    strong = (prices[1:] * 100 >= previous[1:] * 103) & (raw["amount"][window, stock][1:] >= 1e8)
    breadth = float(x[FEATURES.index("breadth")])
    industry = float(x[FEATURES.index("industry")])
    return dict(active=bool(strong.sum() >= 2), leader=bool(np.isfinite(industry) and industry > breadth),
                calm=bool(prices[-1] * 100 <= prices[-6] * 105 and prices[-1] <= max(prices[:-1])),
                fast=bool(prices[-1] * 100 > prices[-6] * 105), broad=breadth > 0.7)


def filter_plans(raw: dict, original: dict) -> tuple[dict, dict]:
    """仅拒绝已冻结的首名，不改为买入另一个候选。"""
    flags = {}
    plans = {name: {} for name in ("base", "calm", "active", "leader", "all")}
    tape = Tape(raw)
    for date, rows in original.items():
        row, = rows
        day = tape.days[date]
        stock = tape.codes[row["code"]]
        left, right = np.searchsorted(raw["t"], [day, day + 1])
        position, = np.flatnonzero(raw["c"][left:right] == stock)
        if raw["close"][day, stock] != round(row["price"] * 100):
            raise ValueError("冻结价格与日线不一致")
        info = evidence(raw, day, stock, raw["x"][left + position])
        flags[date] = info
        for name in plans:
            accept = all(info[k] for k in ("calm", "active", "leader")) if name == "all" else info.get(name, True)
            if accept:
                plans[name][date] = [dict(row, risk=3)]
    return plans, flags


def diagnose(trades: list, flags: dict) -> dict:
    """按已平仓买单的原始信号分组，金额为账户实际贡献。"""
    groups = defaultdict(list)
    for trade in trades:
        for flag in ("active", "leader", "fast", "broad"):
            groups[f"{flag}-{int(flags[trade['signal']][flag])}"].append(trade)
    return {key: dict(n=len(rows), profit=sum(t["profit"] for t in rows),
                      mean=sum(t["net"] for t in rows) / len(rows)) for key, rows in groups.items()}


def summarize_run(record: dict) -> dict:
    """逐笔核验离场时间，记录实际持有交易日分布。"""
    trades = record["trades"]
    for trade in trades:
        if trade.get("trigger") and not trade["entry"] <= trade["trigger"] < trade["exit"]:
            raise ValueError("动态退出时点错误")
    row = metrics(record)
    row.update(held=dict(Counter(t["held"] for t in trades)),
               reasons=dict(Counter(t.get("reason", "到期") for t in trades)),
               extended=sum(t.get("extended", False) for t in trades))
    return row


def study(root: Path) -> dict:
    """两段、两档费用复算原账户，再逐项验证策略变化。"""
    source = frozen(root)
    with np.load(root / "anticipate-19.npz", allow_pickle=False) as data:
        raw = {key: data[key] for key in ("close", "opening", "prev", "amount", "days", "codes",
                                          "status", "x", "t", "c")}
    if str(raw["days"][-1]) != END:
        raise ValueError("需要与实验 22 同一时点的日线")
    plans, flags = filter_plans(raw, source["plans"]["combined"])
    tape = Tape(raw)
    results, records, diagnostics = [], [], {}
    for start, stop in (("2017", "2024"), ("2024", "9999")):
        days = [str(d) for d in raw["days"] if start <= d < stop]
        for name, orders in plans.items():
            for dynamic in ((False, True) if name in ("base", "all") else (False,)):
                rules = replace(RULES, write_off_missing=True, dynamic=dynamic, extend_winners=dynamic,
                                limit=101 if name in ("calm", "all") else 103)
                for stress in (False, True):
                    run = replay(orders, stress, days, tape, 5, account=rules)
                    row = summarize_run(run)
                    row.update(key=name, dynamic=dynamic, stress=stress, signals=sum(d in orders for d in days))
                    if name == "base" and not dynamic:
                        original = next(i for i, r in enumerate(source["results"]) if r["key"] == "combined"
                                        and r["start"] == days[0] and r["stress"] == stress)
                        if run != source["records"][original]:
                            raise ValueError("原始组合逐笔对照不一致")
                        if not stress:
                            diagnostics[start] = diagnose(run["trades"], flags)
                    results.append(row)
                    records.append(run)
    return dict(revision="entry-exit-23", end=END, source=SOURCE, diagnostics=diagnostics,
                flags=flags, results=results, records=records)


def save(report: dict, root: Path) -> None:
    """按摘要归档，不覆盖原账户或前版模型。"""
    payload = json.dumps(report, ensure_ascii=False, allow_nan=False).encode()
    archive(root, payload, report["end"])
    print(hashlib.sha256(payload).hexdigest())
    print(json.dumps({k: v for k, v in report.items() if k not in ("flags", "records", "plans")}))


if __name__ == "__main__":
    save(study(DATA), DATA)
