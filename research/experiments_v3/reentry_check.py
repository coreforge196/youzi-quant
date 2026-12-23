"""检查季度预测是否区分独立入场机会，不能累加为单仓收益。"""
import hashlib
import json
from pathlib import Path

import numpy as np
from reentry_study import WINDOWS
from reentry_train import SCORES, TARGETS, targets
from speed_train import DATA
from start_exit_study import orders
from start_exit_train import frozen, save


def partition(scores: np.ndarray, edge: np.ndarray, known: np.ndarray, stop: int) -> dict:
    """保留零收益和截止日尚未知的结局，按事前分数分组。"""
    if not np.isfinite(scores).all() or not np.isfinite(edge[known < stop]).all():
        raise ValueError("分数或已知收益缺失")
    groups = {}
    for key, mask in (("positive", scores > 0), ("rest", scores <= 0)):
        sample = edge[mask & (known < stop)]
        groups[key] = {
            "total": int(mask.sum()),
            "pending": int((mask & (known >= stop)).sum()),
            "better": int((sample > 0).sum()),
            "worse": int((sample < 0).sum()),
            "equal": int((sample == 0).sum()),
            "mean": float(sample.mean()) if sample.size else None,
        }
    return groups


def study(root: Path) -> dict:
    """按每段最后一天截断标签，所有首名均计入相应分组。"""
    ref, tape = frozen(root)
    plan = orders(tape, ref["daily"]["start_rank"])
    blob = (root / SCORES).read_bytes()
    account = json.loads((root / "reentry-results-v1.json").read_bytes())
    if hashlib.sha256(blob).hexdigest() != account["scores_sha256"]:
        raise ValueError("账户与诊断分数不一致")
    scores = json.loads(blob)["predictions"]
    result = {}
    for name, start, stop in WINDOWS[:2]:
        days = sorted(d for d in plan if start <= d < stop)
        times = np.array([tape.days[d] for d in days])
        stocks = np.array([tape.codes[plan[d][0]["code"]] for d in days])
        known, values = targets(tape, plan, times, stocks)
        cutoff = int(np.searchsorted(tape.raw["days"], stop))
        result[name] = {}
        for key in TARGETS:
            predictions = np.array([scores[d][key] for d in days])
            result[name][key] = partition(predictions, values[:, 0], known, cutoff)
    return result


if __name__ == "__main__":
    result = study(DATA)
    save(DATA / "reentry-check-v1.json", json.dumps(result, allow_nan=False, indent=2).encode())
    print(result)
