"""实验 47。保持量价择强的所有输入和执行约束，独立检验更注重胜负的训练目标。"""
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
from statistics import median

import numpy as np

from anticipate import Tape
from flow_comparison import FULL_YEARS, sources
from leader_features import FLOW, pressure
from leader_train import OUTPUT, quarterly_regression, relative_targets
from personal_audit import frozen
from regime_study import PERIODS
from short_flow import PARENT_LEDGER
from speed_train import COLUMNS, DATA, END, FILE, dataset, inputs
from weak_sector import DIGESTS, QUARTERS, checks, failures, infer, orders, path
from winner_exit import simulate
from youzi_quant.services.short_portfolio import CASH

FIELDS = COLUMNS + FLOW
KEYS = ("flow", "balanced")


def balanced_targets(times: np.ndarray, known: np.ndarray, growth: np.ndarray,
                     begin: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """原函数负责整组时界和中心化，只变换季首前的训练标签。"""
    stop = np.searchsorted(times, begin)
    values = growth[:stop]
    objective = np.clip(values, -10., 10.) + 3. * np.sign(values)
    return relative_targets(times[:stop], known[:stop], objective, begin)


def compare_pairs(outcomes: dict, plans: dict, window: list[str], end: int) -> dict:
    """只计同日改选、双方结局在窗口内都可知的独立交易。未买入为原标签零值。"""
    pairs = []
    changes = 0
    for day in window:
        if day not in plans["flow"]:
            continue
        left, right = (plans[key][day][0]["code"] for key in KEYS)
        if left == right:
            continue
        changes += 1
        before, after = outcomes[day, left], outcomes[day, right]
        if max(before[0], after[0]) <= end:
            pairs.append((before[1], after[1]))
    stats = dict(changes=changes, mature=len(pairs), missing=changes-len(pairs))
    if not pairs:
        return dict(stats, mean_delta=None)
    data = np.array(pairs)
    if not np.isfinite(data).all():
        raise ValueError("已结算的同日配对收益缺失")
    delta = data[:, 1] - data[:, 0]
    return dict(stats, mean_delta=float(delta.mean()), better=int((delta > 0).sum()),
                worse=int((delta < 0).sum()), ties=int((delta == 0).sum()))


def ranking_sample(root: Path) -> tuple[dict, np.ndarray, np.ndarray, dict, list, np.ndarray, dict]:
    """共享冻结快照、历史入围池和各季原始特征，不使用后续股票名单。"""
    for name, digest in DIGESTS.items():
        with (root / name).open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != digest:
                raise ValueError(f"{name} 的冻结版本已变化")
    raw = dataset(root)
    ids, core = inputs(raw)
    with (np.load(root / OUTPUT, allow_pickle=False) as leader,
          np.load(root / FILE, allow_pickle=False) as speed):
        rows = leader["rows"]
        times = raw["t"][ids[rows]]
        stocks = raw["c"][ids[rows]]
        labels = {k: speed[k][rows] for k in ("known", "growth")}
        folds = json.loads(str(leader["folds"]))
        matrix = np.column_stack((core[rows], pressure(raw, times, stocks)))
        np.testing.assert_array_equal(leader["columns"][:len(FIELDS)], FIELDS)
        np.testing.assert_array_equal(matrix[:, len(COLUMNS):], leader["evidence"][:, :len(FLOW)])
    days = raw["days"]
    test = days[times] >= QUARTERS[0]
    dates, codes, x = days[times[test]], raw["codes"][stocks[test]], matrix[test]
    original = infer(root, raw, ids, rows[test], x)
    valid = original[:, 1] > 0
    if (len(rows), len(dates), int(valid.sum())) != (79501, 57385, 17889):
        raise ValueError("训练或预测候选数量不同")
    old = orders(dates, codes, x, original)[0]["flow"]
    if old != frozen(root, PARENT_LEDGER)["plans"]["flow"]:
        raise ValueError("原版逐日首名不一致")
    return raw, ids[rows], matrix, labels, folds, original, old


def prepare(root: Path) -> tuple[Tape, dict, dict, dict]:
    """按原训练窗口只更换排序标签，确认正式入围范围未变。"""
    raw, ids, matrix, labels, folds, original, old = ranking_sample(root)
    days, times = raw["days"], raw["t"][ids]
    test = days[times] >= QUARTERS[0]
    dates, codes, x = days[times[test]], raw["codes"][raw["c"][ids[test]]], matrix[test]
    valid = original[:, 1] > 0
    with redirect_stdout(io.StringIO()):
        scores, trained, models = quarterly_regression(days, times, matrix, labels, (FIELDS,), balanced_targets)
    checks(trained)
    if trained != folds or len(models) != len(QUARTERS):
        raise ValueError("训练日期、数量或结算截止日与基准不符")
    updated = np.column_stack((original[:, :3], scores[test, 0]))
    new = orders(dates, codes, x, updated)[0]["flow"]
    if new.keys() != old.keys() or any(new[d][0]["size"] != old[d][0]["size"] for d in old):
        raise ValueError("入围股票池发生变化")
    training = dict(quarters=len(trained), original_days=len(old), fields=len(FIELDS), first=trained[0],
                    last=trained[-1], pool=len(times), tested=len(dates), eligible=int(valid.sum()),
                    model_sha256=hashlib.sha256("".join(models).encode()).hexdigest())
    outcomes = dict(zip(zip(dates, codes, strict=True),
                        zip(labels["known"][test], labels["growth"][test], strict=True), strict=True))
    if len(outcomes) != len(dates):
        raise ValueError("预测候选重复")
    return Tape(raw), {"flow": old, "balanced": new}, training, outcomes


def complete_windows(days: list[str], cutoff: str) -> list[list[str]]:
    """只用连续十二个完整自然月，不把末尾尚未完成的月份作为完整月份。"""
    months: dict[str, list[str]] = {}
    for day in days:
        if day[:7] < cutoff[:7]:
            months.setdefault(day[:7], []).append(day)
    ids = [int(month[:4]) * 12 + int(month[5:]) for month in months]
    if any(b != a + 1 for a, b in zip(ids, ids[1:])):
        raise ValueError("滚动窗口缺失自然月")
    blocks = list(months.values())
    return [[d for chunk in blocks[i:i+12] for d in chunk] for i in range(len(blocks) - 11)]


def rolling(days: list[str], tape: Tape, plans: dict) -> dict:
    """每个起点独立空仓，按实际可用资金滚动，不继承前一个窗口的订单。"""
    totals = {key: [] for key in KEYS}
    windows = complete_windows(days, END)
    for window in windows:
        for key in KEYS:
            current = {d: plans[key][d] for d in window if d in plans[key]}
            trial, _ = simulate(window, current, tape, False, "base")
            totals[key].append(100 * (trial["ledger"][-1]["nav"] / CASH - 1))
    result = {k: dict(median=median(r), worst=min(r), positive=sum(v > 0 for v in r)) for k, r in totals.items()}
    wins = sum(b > a for a, b in zip(totals["flow"], totals["balanced"], strict=True))
    return dict(result, count=len(windows), wins=wins)


def verdict(base: dict, trial: dict, paired: dict) -> list[str]:
    """列出全部未达到的预设条件，包含绝对门槛与相对门槛。"""
    problems = [x.replace("例外平仓数", "改选平仓数") for x in failures(base, trial)]
    if trial["win"] is None or trial["win"] < 60:
        problems.append("胜率未达60%")
    if trial["drawdown"] < -30:
        problems.append("回撤超过30%")
    if paired["mean_delta"] is None or paired["mean_delta"] <= 0:
        problems.append("同日改选未改善")
    return problems


def study(root: Path) -> dict:
    """以原始交易日历、持有方式和双档费用重新撮合两个版本。"""
    tape, plans, training, outcomes = prepare(root)
    _, _, refs = sources(root)
    days = tape.raw["days"].tolist()
    changed = {d for d in plans["flow"] if plans["flow"][d][0]["code"] != plans["balanced"][d][0]["code"]}
    segments, pairs, windows, failed, annual = {}, {}, {}, {}, {}
    for start, stop in PERIODS:
        window = [d for d in days if start <= d < stop]
        segments[start] = segment = {}
        for key in KEYS:
            base = key == "flow"
            segment[key] = path(window, tape, plans[key], set() if base else changed,
                                refs[start, "flow"][0] if base else None)
        pairs[start] = compare_pairs(outcomes, plans, window, tape.days[window[-1]])
        windows[start] = rolling(window, tape, plans)
        failed[start] = verdict(segment["flow"], segment["balanced"], pairs[start])
        for row in segment.values():
            row["changed_closed"] = row.pop("added_closed")
    for year in (*FULL_YEARS, END[:4]):
        window = [d for d in days if d.startswith(year)]
        annual[year] = {}
        for key in KEYS:
            row = path(window, tape, plans[key], set(), None)
            annual[year][key] = {f: row[f] for f in ("total", "stress", "drawdown", "win", "closed", "trimmed")}
    medians = {key: {f: median(annual[y][key][f] for y in FULL_YEARS) for f in ("total", "stress")}
               for key in KEYS}
    failed["annual"] = []
    if medians["balanced"]["total"] < medians["flow"]["total"]:
        failed["annual"].append("完整年中位数下降")
    if medians["balanced"]["stress"] <= 0:
        failed["annual"].append("高费完整年中位数非正")
    return dict(revision="balanced-47", end=END, training=training, segments=segments, pairs=pairs,
                rolling=windows, annual=annual, median=medians, failed=failed, passed=not any(failed.values()))


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
