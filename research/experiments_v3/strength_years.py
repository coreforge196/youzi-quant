"""实验 62。只在季前已结算的历史信号内，依次剔除各自然年，再取评分中位数。"""
import hashlib
import json
from pathlib import Path

import numpy as np

from desk_study import prepare
from eligible_rank import TEST_QUARTERS, WINDOWS, train
from leader_features import load_snapshots
from leader_train import fit_regression, relative_targets
from regime_train import day_weights
from speed_train import DATA, END
from strength_rank import STRONG_FIELDS, strong_inputs
from strength_retrain import compare


def consensus(days: np.ndarray, times: np.ndarray, matrix: np.ndarray, known: np.ndarray,
              growth: np.ndarray) -> tuple[np.ndarray, dict]:
    """剔除年份按信号日确定。仅使用已成熟整组，不能逐个按退出日期删股票。"""
    predictions = np.full(len(times), np.nan)
    digest = hashlib.sha256()
    folds = []
    for start, stop in zip(TEST_QUARTERS, (*TEST_QUARTERS[1:], "2027-01-01"), strict=True):
        begin, end = np.searchsorted(days, [start, stop])
        left, right = np.searchsorted(times, [begin, end])
        rows, targets, _ = relative_targets(times[:left], known[:left], growth[:left], begin)
        years = days[times[rows]].astype("U4")
        members = np.unique(years)
        if len(members) < 2 or known[rows].max() >= begin or left == right:
            raise ValueError("可剔除年份不足、时界不符或缺少预测季")
        scores = []
        for year in members:
            keep = years != year
            idx = rows[keep]
            values, model = fit_regression(matrix[:left], idx, targets[keep], day_weights(times[idx]),
                                           STRONG_FIELDS, matrix[left:right])
            scores.append(values)
            digest.update(model.encode())
        predictions[left:right] = np.median(scores, axis=0)
        folds.append(dict(start=start, last=str(days[known[rows].max()]), count=len(rows),
                          years=members.tolist(), test=int(right - left)))
    test = days[times] >= TEST_QUARTERS[0]
    if not np.isfinite(predictions[test]).all() or not np.isnan(predictions[~test]).all():
        raise ValueError("分年共识预测不完整")
    return predictions, dict(quarters=len(folds), models=sum(len(f["years"]) for f in folds),
                             folds=folds, model_sha256=digest.hexdigest(),
                             scores_sha256=hashlib.sha256(predictions[test].tobytes()).hexdigest())


def study(root: Path) -> dict:
    """复核原模型并仅比较预先登记的分年共识。"""
    source = json.loads(Path(__file__).with_name("strength_rank_60.json").read_bytes())
    daily = json.loads(Path(__file__).with_name("strength_59.json").read_bytes())["daily"]
    sample = prepare(root)
    raw = sample.tape.raw
    snaps, mapping = load_snapshots(root / "ashare_pit.duckdb", raw["codes"], END)
    rows, matrix = strong_inputs(sample, snaps, mapping, daily)
    args = (raw["days"], sample.times[rows], matrix, sample.known[rows], sample.growth[rows])
    original, meta = train(*args, fields=STRONG_FIELDS)
    if meta != source["training"]:
        raise ValueError("强中择优未复现")
    scores, training = consensus(*args)
    segments = compare(sample, rows, original, scores, source)
    return dict(revision="strength-years-62", end=END, training=training, segments=segments,
                passed=all(not segments[y]["failed"] for y, _ in WINDOWS[:2]))


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
