"""实验 58。同日两两比较扣费后增长，降低单笔极值对排序训练的影响。"""
import json

import numpy as np

from desk_study import Sample, account, failures, prepare
from eligible_rank import TEST_QUARTERS, WINDOWS, train
from speed_train import DATA
from weak_sector import orders


def comparisons(times: np.ndarray, growth: np.ndarray) -> np.ndarray:
    """股票胜出数减落后数，除以当日对手数。同日有未知结果则整日不提供标签。"""
    if np.any(np.diff(times) < 0) or len(times) != len(growth):
        raise ValueError("信号日或结局未对齐")
    target = np.full(len(times), np.nan)
    _, starts, sizes = np.unique(times, return_index=True, return_counts=True)
    for first, size in zip(starts, sizes, strict=True):
        block = slice(first, first + size)
        values = growth[block]
        if size < 2 or not np.isfinite(values).all():
            continue
        sorted_values = np.sort(values)
        wins = np.searchsorted(sorted_values, values)
        lost = size - np.searchsorted(sorted_values, values, side="right")
        target[block] = (wins - lost) / (size - 1)
    return target


def study(sample: Sample) -> dict:
    """复用按整日成熟的训练、原同分顺序与冻结首名，比较三个独立单仓账户。"""
    tape, times = sample.tape, sample.times
    days = tape.raw["days"]
    dates = days[times]
    test = dates >= TEST_QUARTERS[0]
    codes = tape.raw["codes"][sample.stocks[test]]
    base = {d: p for d, p in sample.plan.items() if d >= TEST_QUARTERS[0]}
    plans = {"base": base}
    training = {}
    for name, target in (("relative", sample.growth), ("peer", comparisons(times, sample.growth))):
        scores, meta = train(days, times, sample.matrix, sample.known, target)
        values = sample.scores[test].copy()
        values[:, 3] = scores[test]
        plan = orders(dates[test], codes, sample.matrix[test], values)[0]["flow"]
        if plan.keys() != base.keys() or any(plan[d][0]["size"] != base[d][0]["size"] for d in base):
            raise ValueError("同日排序改变了正式入围")
        plans[name], training[name] = plan, meta
    if training["relative"]["folds"] != training["peer"]["folds"]:
        raise ValueError("两组训练日历不同")
    result = {}
    for start, stop in WINDOWS:
        cal = days[(days >= start) & (days < stop)].tolist()
        paths = {}
        for name, plan in plans.items():
            row = account(cal, tape, plan)
            row["changed"] = sum(plan[d][0]["code"] != base[d][0]["code"] for d in cal if d in base)
            paths[name] = row
        failed = failures(paths["base"], paths["relative"], paths["peer"], review=False)
        result[start] = dict(**paths, failed=failed)
    return dict(revision="peer-58", end=str(days[-1]), training=training, segments=result,
                passed=all(not result[start]["failed"] for start, _ in WINDOWS[:2]))


if __name__ == "__main__":
    print(json.dumps(study(prepare(DATA)), ensure_ascii=False, allow_nan=False, indent=2))
