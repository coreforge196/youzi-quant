"""实验 22。仅用本地主板股票验证环境过滤、趋势确认和动量排序。"""
from dataclasses import replace
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from anticipate_inputs import FEATURES
from first_board import RULES
from net_growth import pool
from net_growth_study import metrics, plans
from youzi_quant.config import DATA
from youzi_quant.repositories.training_archive import archive
from youzi_quant.services.short_portfolio import replay


def trend(raw: dict, day: int, stocks: np.ndarray) -> np.ndarray:
    """四项趋势确认，只读信号日及之前的连续日线。"""
    if day < 23:
        return np.zeros(len(stocks), dtype=bool)
    window = slice(day - 23, day + 1)
    close = raw["close"][window, stocks]
    high = raw["high"][window, stocks][-20:]
    valid = (raw["status"][window, stocks] == 1).all(axis=0)
    valid &= (raw["prev"][window, stocks][1:] == close[:-1]).all(axis=0)
    valid &= (close > 0).all(axis=0) & (high >= close[-20:]).all(axis=0)
    short = close[-10:].sum(axis=0)
    long = close[-20:].sum(axis=0)
    rising = (100 * short > 101 * close[-14:-4].sum(axis=0)) & (long > close[:-4].sum(axis=0))
    votes = (2 * short > long, rising, 20 * close[-1] > long, 100 * high[-1] >= 99 * high.max(axis=0))
    return valid & (np.sum(votes, axis=0) >= 3)


def momentum(values: np.ndarray) -> np.ndarray:
    """同日入围者动量分，单票或无离散时不改变原分。"""
    deviation = values.std(ddof=1) if len(values) > 1 else 0
    if not deviation:
        return np.zeros_like(values)
    return np.clip((values - values.mean()) / deviation, -1, 1)


def select(raw: dict, ids: np.ndarray, scores: np.ndarray) -> dict:
    """仅在原联合模型给出信号的日期比较首选。"""
    if any(len(code) != 6 or not code.isdigit() or code[:3] not in
           {"000", "001", "002", "003", "600", "601", "603", "605"} for code in raw["codes"]):
        raise ValueError("截面含非主板代码，请先核实股票池")
    controls = plans(raw, ids, scores)
    groups = {key: controls[key] for key in ("joint", "matched")}
    groups.update(environment={}, trend={}, blend={}, combined={})
    times = raw["t"][ids]
    for day, date in enumerate(raw["days"]):
        if date not in groups["joint"]:
            continue
        left, right = np.searchsorted(times, [day, day + 1])
        indices = ids[left:right]
        stock = raw["c"][indices]
        x = raw["x"][indices]
        amount = x[:, FEATURES.index("amount")]
        broad = x[:, FEATURES.index("breadth")] > 0.5
        environment = broad & (x[:, FEATURES.index("industry")] > 0.5)
        strong = trend(raw, day, stock)
        absolute, relative = scores[left:right].T
        passed = (absolute > 0.5) & (relative > 0)
        close = raw["close"][day, stock]
        blend = absolute + relative
        returns = close[passed] / raw["close"][day - 19, stock[passed]] - 1
        blend[passed] += 0.3 * momentum(returns)
        for key, mask, rank in (
            ("environment", environment, amount),
            ("trend", strong, amount),
            ("blend", passed, blend),
            ("combined", passed & environment & strong, blend),
        ):
            rows = np.flatnonzero(mask)
            if not rows.size:
                continue
            index = rows[np.lexsort((stock[rows], -amount[rows], -rank[rows]))[0]]
            code = str(raw["codes"][stock[index]])
            groups[key][str(date)] = [dict(day=str(date), code=code, price=int(close[index]) / 100)]
    return groups


def study(root: Path) -> dict:
    """固定信号和对照，复核原账本并保存独立审计记录。"""
    with np.load(root / "anticipate-19.npz", allow_pickle=False) as source:
        raw = {key: source[key] for key in ("codes", "days", "t", "c", "x", "opening", "high",
                                            "close", "prev", "status", "amount")}
    end = str(raw["days"][-1])
    previous = json.loads((root / "growth-21.json").read_bytes())
    path = root / f"growth-21-{end}.npz"
    if end != previous["end"] or hashlib.sha256(path.read_bytes()).hexdigest() != previous["model_hash"]:
        raise ValueError("实验 21 评分版本不一致")
    ids = pool(raw)
    with np.load(path, allow_pickle=False) as model:
        np.testing.assert_equal(ids, model["ids"])
        np.testing.assert_equal(raw["codes"][raw["c"][ids]], model["codes"])
        np.testing.assert_equal(raw["days"][raw["t"][ids]], model["days"])
        groups = select(raw, ids, model["scores"])
    tape = Tape(raw)
    rules = replace(RULES, write_off_missing=True)
    results, records = [], []
    for start, stop in (("2017", "2024"), ("2024", "9999")):
        days = [str(day) for day in raw["days"] if start <= day < stop]
        for key, picks in groups.items():
            for stress in (False, True):
                record = replay(picks, stress, days, tape, 5, account=rules)
                row = metrics(record)
                row.update(key=key, stress=stress, signals=sum(day in picks for day in days))
                if key in ("joint", "matched"):
                    baseline = next(r for r in previous["results"] if r["key"] == key
                                    and r["start"] == days[0] and r["stress"] == stress and r["hold"] == 5)
                    for metric in ("balance", "closed", "drawdown"):
                        np.testing.assert_allclose(row[metric], baseline[metric], rtol=0, atol=1e-6)
                results.append(row)
                records.append(record)
    return dict(revision="stock-methods-22", end=end, baseline=previous["digest"],
                plans=groups, results=results, records=records)


if __name__ == "__main__":
    report = study(DATA)
    payload = json.dumps(report, ensure_ascii=False, allow_nan=False).encode()
    archive(DATA, payload, report["end"])
    print(hashlib.sha256(payload).hexdigest())
    print(json.dumps(report["results"], ensure_ascii=False))
