"""实验 27～28。主板强弱与前日强股延续，三年滚动训练单股盈利分类器。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json

import lightgbm as lgb
import numpy as np

from loss_train import SOURCE as SPEED_HASH
from speed_train import COLUMNS, DATA, END, FILE, dataset, inputs
from stock_methods import trend

from youzi_quant.services.exit_features import CONTEXT, environment

MODEL_FILE = f"regime-28-{END}.npz"
INPUT_HASH = "61bc8807622350522bae408a807034d23ce20a78837a02ce5a88f9068c4e20b2"


def candidates(raw: dict, ids: np.ndarray, x: np.ndarray) -> np.ndarray:
    """筛出原模型打分前的共用环境和趋势池，不按事后收益选样。"""
    times = raw["t"][ids]
    keep = (x[:, COLUMNS.index("breadth")] > 0.5) & (x[:, COLUMNS.index("industry")] > 0.5)
    selected = np.flatnonzero(keep)
    dates = times[selected]
    for day in np.unique(dates):
        left, right = np.searchsorted(dates, [day, day + 1])
        rows = selected[left:right]
        keep[rows] = trend(raw, int(day), raw["c"][ids[rows]])
    return np.flatnonzero(keep)


def day_weights(times: np.ndarray) -> np.ndarray:
    """同日总权重相等，全部样本权重均值为一。"""
    _, group, sizes = np.unique(times, return_inverse=True, return_counts=True)
    return (len(times) / len(sizes)) / sizes[group]


def train(days: np.ndarray, times: np.ndarray, x: np.ndarray, known: np.ndarray,
          outcome: np.ndarray) -> tuple:
    """仅用前三年内且在本季前已退出或明确无法成交的样本。"""
    scores = np.full(len(times), np.nan)
    priors = np.full(len(times), np.nan)
    folds, models = [], []
    for year in range(2017, int(days[-1][:4]) + 1):
        for month in (1, 4, 7, 10):
            first = f"{year - 3}-{month:02}-01"
            start = f"{year}-{month:02}-01"
            stop = f"{year + 1}-01-01" if month == 10 else f"{year}-{month + 3:02}-01"
            since, begin, end = np.searchsorted(days, [first, start, stop])
            left, right = np.searchsorted(times, [begin, end])
            if left == right:
                continue
            rows = np.flatnonzero((times >= since) & (times < begin) & (known < begin))
            if not rows.size or np.any(known[rows] <= times[rows]) or not np.isfinite(outcome[rows]).all():
                raise ValueError(f"{start} 训练时间或结果有误")
            positive = outcome[rows] > 0
            weights = day_weights(times[rows])
            prior = float(np.average(positive, weights=weights))
            if not 0 < prior < 1:
                raise ValueError("训练样本类别不全")
            batch = lgb.Dataset(x[rows], label=positive.astype(np.int8), weight=weights,
                                feature_name=list(COLUMNS + CONTEXT))
            model = lgb.train(dict(objective="binary", num_leaves=7, learning_rate=0.035,
                                   min_data_in_leaf=60, lambda_l2=8, seed=42, num_threads=4,
                                   deterministic=True, force_col_wise=True, verbosity=-1),
                              batch, num_boost_round=65)
            predictions = model.predict(x[left:right], num_threads=4)
            saved = model.model_to_string()
            restored = lgb.Booster(model_str=saved).predict(x[left:right], num_threads=4)
            np.testing.assert_allclose(restored, predictions, rtol=0, atol=1e-12)
            models.append(saved)
            scores[left:right] = predictions
            priors[left:right] = prior
            folds.append(dict(start=start, earliest=str(days[times[rows].min()]), prior=prior,
                              last=str(days[known[rows].max()]), count=len(rows), test=int(right - left)))
    if not np.isfinite(scores[days[times] >= "2017"]).all():
        raise ValueError("缺少有效的滚动打分")
    return scores, priors, folds, models


def fit(root: Path) -> None:
    """按合格信号日和代码保存独立季度模型与预测，不覆盖历史实验。"""
    if hashlib.sha256((root / "anticipate-19.npz").read_bytes()).hexdigest() != INPUT_HASH:
        raise ValueError("冻结行情文件已变化")
    if hashlib.sha256((root / FILE).read_bytes()).hexdigest() != SPEED_HASH:
        raise ValueError("与已核验的实验 25 标签不符")
    raw = dataset(root)
    ids, x = inputs(raw)
    rows = candidates(raw, ids, x)
    t = raw["t"][ids[rows]]
    market = environment(raw)
    features = np.column_stack((x[rows], market[t])).astype(np.float32)
    with np.load(root / FILE, allow_pickle=False) as old:
        np.testing.assert_equal(ids, old["ids"])
        np.testing.assert_equal(raw["days"][t], old["days"][rows])
        np.testing.assert_equal(raw["codes"][raw["c"][ids[rows]]], old["codes"][rows])
        known = old["known"][rows]
        growth = old["growth"][rows]
    scores, priors, folds, models = train(raw["days"], t, features, known, growth)
    with TemporaryDirectory(dir=root) as temp:
        path = Path(temp) / MODEL_FILE
        np.savez_compressed(path, source=SPEED_HASH, series=market, rows=rows, scores=scores,
                            rates=priors, folds=json.dumps(folds), models=np.array(models))
        target = root / MODEL_FILE
        if target.exists():
            with np.load(target, allow_pickle=False) as old, np.load(path, allow_pickle=False) as new:
                for key in new.files:
                    np.testing.assert_equal(old[key], new[key])
        else:
            path.replace(target)
    print(json.dumps(dict(first=folds[0], last=folds[-1], quarters=len(folds), samples=len(rows),
                          scored=int(np.isfinite(scores).sum()), digest=hashlib.sha256(target.read_bytes()).hexdigest())))


if __name__ == "__main__":
    fit(DATA)
