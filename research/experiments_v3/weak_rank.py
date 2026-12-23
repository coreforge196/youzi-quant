"""实验 43。专用弱市同日排序，沿用实验 29 季度训练及实验 42 执行条件。"""
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
from statistics import median

import numpy as np

from anticipate import Tape
from flow_comparison import FULL_YEARS, sources
from forward_speed import RISK_FILE
from leader_features import pressure
from leader_train import train
from personal_audit import frozen
from regime_study import PERIODS
from short_flow import PARENT_LEDGER
from speed_train import COLUMNS, DATA, END, FILE, inputs
from weak_sector import QUARTERS, checks, failures, orders, path, prepare, sample
from winner_exit import simulate


def fit(root: Path, raw: dict) -> tuple[dict, dict]:
    """弱市训练按季向前滚动。只替换排名模型，保留冻结净增长、加速和亏损评分。"""
    ids, base = inputs(raw)
    selected = sample(raw, ids, base, first=str(raw["days"][0]))
    weak = selected[base[selected, COLUMNS.index("breadth")] <= .5]
    times, stocks = raw["t"][ids[weak]], raw["c"][ids[weak]]
    matrix = np.column_stack((base[weak], pressure(raw, times, stocks)))
    with np.load(root / FILE, allow_pickle=False) as src, np.load(root / RISK_FILE, allow_pickle=False) as risk:
        labels = {k: src[k][weak] for k in ("known", "growth")}
        prior = np.column_stack((src["scores"][weak], risk["scores"][weak]))
    with redirect_stdout(io.StringIO()):
        scores, folds, models = train(raw["days"], times, matrix, labels, names=("flow",))
    checks(folds)
    dates = raw["days"][times]
    test = dates >= QUARTERS[0]
    if len(models) != len(QUARTERS) or sum(f["test"] for f in folds) != int(test.sum()):
        raise ValueError("季度模型或预测数量不匹配")
    forecasts = np.column_stack((prior[test], scores[test]))
    if forecasts.shape[1] != 4 or not np.isfinite(forecasts).all():
        raise ValueError("弱市评分缺失")
    plans, counts = orders(dates[test], raw["codes"][stocks[test]], matrix[test], forecasts)
    if plans["flow"] or plans["sector"] != plans["only"]:
        raise ValueError("训练池混入强市")
    stamp = hashlib.sha256()
    for model in models:
        stamp.update(model.encode("utf-8"))
    summary = dict(quarters=len(folds), training_pool=len(weak), tested=int(test.sum()),
                   positive=counts["only"], first=folds[0], last=folds[-1],
                   model_sha256=stamp.hexdigest(),
                   forecast_sha256=hashlib.sha256(scores[test].astype("<f8").tobytes()).hexdigest())
    return plans["only"], summary


def combine(base: dict, old: dict, new: dict) -> dict:
    """例外日期和可排名股数必须不变，原版信号不可被覆盖。"""
    if base.keys() & new.keys() or old.keys() != new.keys():
        raise ValueError("例外日与对照不一致")
    for day, (pick,) in new.items():
        if pick["size"] != old[day][0]["size"]:
            raise ValueError("例外股票池数量不一致")
    return base | new


def changes(days: list[str], tape: Tape, choices: dict, old: dict, new: dict) -> dict:
    """区分有例外、多只可选、改选首名与实际买到改选股四件事。"""
    extra = set(days).intersection(new)
    switched = {d for d in extra if old[d][0]["code"] != new[d][0]["code"]}
    picks = {d: choices[d] for d in days if d in choices}
    _, entries = simulate(days, picks, tape, False, "base", horizons=dict.fromkeys(picks, 5))
    return dict(extra=len(extra), multiple=sum(new[d][0]["size"] > 1 for d in extra),
                changed=len(switched), changed_bought=sum(e["signal"] in switched for e in entries))


def study(root: Path) -> dict:
    """不向本地模型库或模拟盘写入数据，只返回可独立核对的聚合结果。"""
    tape, prior, _ = prepare(root)
    base = prior["flow"]
    if base != frozen(root, PARENT_LEDGER)["plans"]["flow"]:
        raise ValueError("原量价首名校验失败")
    new, training = fit(root, tape.raw)
    plans = {"flow": base, "weak": combine(base, prior["only"], new)}
    _, _, refs = sources(root)
    days = tape.raw["days"].tolist()
    segments, switches, annual, failed = {}, {}, {}, {}
    for start, stop in PERIODS:
        window = [d for d in days if start <= d < stop]
        segments[start] = segment = {}
        for key, picks in plans.items():
            reference = refs[start, "flow"][0] if key == "flow" else None
            segment[key] = path(window, tape, picks, set(new), reference)
        switches[start] = changes(window, tape, plans["weak"], prior["only"], new)
        failed[start] = failures(segment["flow"], segment["weak"])
    for year in (*FULL_YEARS, END[:4]):
        window = [d for d in days if d.startswith(year)]
        annual[year] = {k: path(window, tape, picks, set(new), None)["total"] for k, picks in plans.items()}
    medians = {k: median(annual[y][k] for y in FULL_YEARS) for k in plans}
    failed["median"] = medians["weak"] < medians["flow"]
    return dict(revision="weak-rank-43", end=END, training=training, segments=segments,
                switches=switches, annual=annual, median=medians, failed=failed)


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
