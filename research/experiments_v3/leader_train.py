"""实验 29。按截至季首已经结算的完整股票组，学习同日净增长差异。"""
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json

import lightgbm as lgb
import numpy as np

from leader_features import FLOW, SECTOR, load_snapshots, peers, pressure
from regime_train import INPUT_HASH, MODEL_FILE, SPEED_HASH, day_weights
from speed_train import COLUMNS, DATA, END, FILE, dataset, inputs

PARENT = "e8bc8bd8f427296787a45ce88760f6b3243785bf22be05d22eb2c8f9dd975f0d"
OUTPUT = f"leader-29-{END}.npz"
NAMES = ("core", "flow", "lead")
FEATURES = COLUMNS + FLOW + SECTOR


def prepare(root: Path) -> tuple[dict, np.ndarray, np.ndarray, dict, dict]:
    """冻结样本、目标和原始行情三者必须完全对齐。"""
    for name, digest in (("anticipate-19.npz", INPUT_HASH), (FILE, SPEED_HASH), (MODEL_FILE, PARENT)):
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"{name} 与原冻结文件不同")
    raw = dataset(root)
    ids, base = inputs(raw)
    with np.load(root / MODEL_FILE, allow_pickle=False) as prior, np.load(root / FILE, allow_pickle=False) as old:
        np.testing.assert_array_equal(old["ids"], ids)
        selected = prior["rows"]
        ids = ids[selected]
        times, stocks = raw["t"][ids], raw["c"][ids]
        np.testing.assert_array_equal(old["days"][selected], raw["days"][times])
        np.testing.assert_array_equal(old["codes"][selected], raw["codes"][stocks])
        labels = {k: old[k][selected] for k in ("growth", "known")}
    dates, mapping = load_snapshots(root / "ashare_pit.duckdb", raw["codes"], END)
    stock = pressure(raw, times, stocks)
    industry, info = peers(raw, times, stocks, base[selected, COLUMNS.index("industry")], dates, mapping)
    matrix = np.column_stack((base[selected], stock, industry))
    if np.isinf(matrix).any():
        raise ValueError("发现非有限极值")
    return raw, selected, matrix, labels, info


def relative_targets(times: np.ndarray, known: np.ndarray, growth: np.ndarray,
                     begin: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """按信号日整体截断。任何一只未成熟，整日都不能用于拟合。"""
    left = np.searchsorted(times, begin)
    history = times[:left]
    days, first, sizes = np.unique(history, return_index=True, return_counts=True)
    ready = (sizes >= 2) & (np.maximum.reduceat(known[:left], first) < begin)
    rows = np.flatnonzero(np.repeat(ready, sizes))
    if not rows.size or np.any(known[rows] <= times[rows]) or not np.isfinite(growth[rows]).all():
        raise ValueError("同日训练样本缺失或标签时界错误")
    total = np.bincount(times[rows], weights=growth[rows], minlength=begin)
    means = total[days[ready]] / sizes[ready]
    centered = growth[rows] - np.repeat(means, sizes[ready])
    return rows, centered, day_weights(times[rows])


def train(days: np.ndarray, times: np.ndarray, matrix: np.ndarray, labels: dict,
          names: tuple[str, ...] = NAMES) -> tuple:
    """三组沿用相同样本与超参数，按季度保存模型并回读核验。"""
    widths = dict(core=len(COLUMNS), flow=len(COLUMNS + FLOW), lead=len(FEATURES))
    variants = tuple(FEATURES[:widths[name]] for name in names)
    return quarterly_regression(days, times, matrix, labels, variants, relative_targets)


def fit_regression(matrix: np.ndarray, rows: np.ndarray, target: np.ndarray, weights: np.ndarray,
                   fields: tuple[str, ...], test: np.ndarray) -> tuple[np.ndarray, str]:
    """共享同一套回归参数，逐次验证导出的模型能够重现当季打分。"""
    data = lgb.Dataset(matrix[rows, :len(fields)], label=target, weight=weights, feature_name=list(fields))
    model = lgb.train(dict(objective="regression", num_leaves=7, learning_rate=0.035,
                           min_data_in_leaf=60, lambda_l2=8, seed=42, num_threads=4,
                           deterministic=True, force_col_wise=True, verbosity=-1),
                      data, num_boost_round=65)
    scores = model.predict(test, num_threads=4)
    saved = model.model_to_string()
    replayed = lgb.Booster(model_str=saved).predict(test, num_threads=4)
    np.testing.assert_allclose(replayed, scores, rtol=0, atol=1e-12)
    return scores, saved


def quarterly_regression(days: np.ndarray, times: np.ndarray, matrix: np.ndarray, labels: dict,
                         variants: tuple[tuple[str, ...], ...],
                         target_fn: Callable[..., tuple[np.ndarray, np.ndarray, np.ndarray]]) -> tuple:
    """共用扩窗训练、季度时界与回读校验。各版本只取特征矩阵的约定前缀。"""
    if np.any(np.diff(times) < 0):
        raise ValueError("信号日乱序")
    if not variants or any(len(v) > matrix.shape[1] for v in variants):
        raise ValueError("训练特征数量不匹配")
    scores = np.full((len(times), len(variants)), np.nan)
    folds, models = [], []
    for year in range(2017, int(days[-1][:4]) + 1):
        for month in (1, 4, 7, 10):
            start = f"{year}-{month:02}-01"
            stop = f"{year + 1}-01-01" if month == 10 else f"{year}-{month + 3:02}-01"
            begin, end = np.searchsorted(days, [start, stop])
            left, right = np.searchsorted(times, [begin, end])
            if left == right:
                continue
            rows, target, weights = target_fn(times, labels["known"], labels["growth"], begin)
            last = str(days[labels["known"][rows].max()])
            if last >= start:
                raise ValueError("退出时间越过季首")
            for k, fields in enumerate(variants):
                width = len(fields)
                scores[left:right, k], saved = fit_regression(
                    matrix, rows, target, weights, fields, matrix[left:right, :width]
                )
                models.append(saved)
            folds.append(dict(start=start, last=last, count=len(rows), dates=len(np.unique(times[rows])),
                              test=int(right - left)))
            if month == 10:
                print("已训练至", start, flush=True)
    if not np.isfinite(scores[days[times] >= "2017"]).all():
        raise ValueError("缺少季度打分")
    return scores, folds, models


def fit(root: Path) -> None:
    """存放独立本地模型，拒绝覆盖内容不一致的旧文件。"""
    raw, selected, matrix, labels, info = prepare(root)
    print("同行核验", info, flush=True)
    with np.load(root / FILE, allow_pickle=False) as old:
        ids = old["ids"][selected]
    times = raw["t"][ids]
    scores, folds, models = train(raw["days"], times, matrix, labels)
    path = root / OUTPUT
    with TemporaryDirectory(dir=root) as temp:
        new = Path(temp) / OUTPUT
        np.savez_compressed(new, source=PARENT, rows=selected, scores=scores, models=np.array(models),
                            folds=json.dumps(folds), columns=np.array(FEATURES), names=np.array(NAMES),
                            evidence=matrix[:, len(COLUMNS):], industry=json.dumps(info))
        if path.exists():
            with np.load(path, allow_pickle=False) as a, np.load(new, allow_pickle=False) as b:
                for key in b.files:
                    np.testing.assert_equal(a[key], b[key])
        else:
            new.replace(path)
    print(json.dumps(dict(digest=hashlib.sha256(path.read_bytes()).hexdigest(),
                          models=len(models), first=folds[0], last=folds[-1], samples=len(times),
                          scored=int(np.isfinite(scores[:, 0]).sum()), industry=info)))


if __name__ == "__main__":
    fit(DATA)
