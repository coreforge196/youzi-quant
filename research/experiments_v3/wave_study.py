"""三形态滚动训练，只输出独立研究结果和本机当季排序包。"""
import hashlib
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np

from anticipate import Tape
from macd_520 import evaluate
from period_rank import event_labels
from speed_train import DATA, dataset
from youzi_quant.services import wave
from youzi_quant.services.flow_features import indicators


def samples(raw: dict) -> tuple:
    """取冻结初筛中连续 60 日、成交额合格的全部股票，历史指标按日递推。"""
    trace = []
    indicators(dict(raw, valid=raw["status"] == 1), trace=trace)
    columns = np.stack(trace)
    del trace
    idx = np.flatnonzero(np.isfinite(raw["x"][:, 17]) & (raw["x"][:, 4] >= .5))
    selected, matrices = [], []
    for start in range(0, len(idx), 25000):
        part = idx[start:start+25000]
        t, c = raw["t"][part], raw["c"][part]
        window = t[:, None] - np.arange(20, -1, -1), c[:, None]
        values = [raw[key][window] for key in ("close", "prev", "amount")]
        tags, x = wave.inputs(raw["x"][part], *values, columns[window])
        keep = tags.any(axis=1)
        selected.append(part[keep])
        matrices.append(x[keep])
    rows = np.concatenate(selected)
    return raw["t"][rows], raw["c"][rows], np.vstack(matrices)


def rolling(days: np.ndarray, t: np.ndarray, known: np.ndarray, y: np.ndarray, x: np.ndarray) -> tuple:
    """标签的实际结算日早于每个预测段，预测池不使用次日是否成交。"""
    boundaries = [f"{year}-01-01" for year in range(2019, 2027)] + ["2026-10-01", "2027-01-01"]
    scores = np.full(len(x), np.nan)
    folds = []
    for left, right in zip(boundaries, boundaries[1:]):
        start, stop = np.searchsorted(days, [left, right])
        train = (known < start) & np.isfinite(y)
        test = (t >= start) & (t < stop)
        assert train.any() and (t[train] < start).all()
        data = lgb.Dataset(x[train], label=y[train], feature_name=list(wave.FIELDS))
        model = lgb.train(dict(objective="regression", num_leaves=15, learning_rate=.05,
                               num_threads=3, deterministic=True, force_col_wise=True, verbosity=-1),
                          data, num_boost_round=60)
        scores[test] = model.predict(x[test], num_threads=3)
        folds.append(dict(start=left, last=str(days[known[train].max()]), samples=int(train.sum()),
                          predictions=int(test.sum())))
    assert np.isfinite(scores[days[t] >= "2019"]).all()
    return scores, folds, model.model_to_string()


def rankings(days: np.ndarray, codes: np.ndarray, t: np.ndarray, x: np.ndarray, scores: np.ndarray) -> dict:
    """每组保留相同的候选池，只改排序变量。"""
    result = {key:{"amount": {}, "model": {}} for key in (*wave.NAMES, "并集")}
    for i in np.unique(t[days[t] >= "2019"]):
        day = str(days[i])
        lo, hi = np.searchsorted(t, [i, i+1])
        for k, plans in enumerate(result.values()):
            ix = np.arange(lo, hi)
            if k < 3:
                ix = ix[x[ix, k-3] > 0]
            if not ix.size:
                continue
            for method, plan in plans.items():
                values = scores[ix] if method == "model" else x[ix, 4]
                j = ix[wave.order(codes[ix], x[ix], values)[0]]
                plan[day] = [dict(day=day, code=str(codes[j]), price=round(float(x[j, 0]), 2), risk=3)]
    return result


def study(root: Path) -> tuple[dict, bytes]:
    """先回测再导出排序模型，保留失败路径。"""
    raw = dataset(root)
    days = raw["days"]
    tape = Tape(raw)
    t, c, x = samples(raw)
    print("形态命中", len(t), flush=True)
    calendar = days.tolist()
    labels = [event_labels(tape, calendar, i, j) for i,j in zip(t.tolist(), c.tolist(), strict=True)]
    known, _, _, y = map(np.asarray, zip(*labels, strict=True))
    scores, folds, model = rolling(days, t, known, y, x)
    picks = rankings(days, raw["codes"][c], t, x, scores)
    report = dict(folds=folds, windows={}, passed={})
    for name, plans in picks.items():
        passed = True
        for window, start, stop in (("early","2019","2024"), ("recent","2024","2027")):
            cal = [d for d in calendar if start <= d < stop]
            pair = {key:evaluate(cal, plan, tape) for key,plan in plans.items()}
            report["windows"].setdefault(window, {})[name] = pair
            r = pair["model"]
            passed &= (r["closed"] >= 30 and min(r["total"], r["stress"], r["trimmed"]) > 0
                       and r["total"] > pair["amount"]["total"])
        report["passed"][name] = passed
    pack = dict(quarter="2026Q4", trained_through=folds[-1]["last"], model=model)
    blob = json.dumps(pack, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    report["digest"] = hashlib.sha256(blob).hexdigest()
    return report, blob


if __name__ == "__main__":
    report, blob = study(DATA)
    for name, payload in (("wave-2026Q4.json", blob),
                          ("wave-comparison.json", json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2).encode())):
        target = DATA / name
        if not target.exists():
            with target.open("xb") as out:
                out.write(payload)
        elif target.read_bytes() != payload:
            raise ValueError(f"本机已有不同文件，保留原件 {name}")
    print(report["digest"], report["passed"])
