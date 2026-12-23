"""独立重新加载实验 25 的所有季度模型，核验时界、预测值和分类误差。"""
from pathlib import Path
import hashlib
import json

import lightgbm as lgb
import numpy as np

from speed_train import COLUMNS, DATA, FILE, dataset, inputs


def audit(root: Path) -> dict:
    raw = dataset(root)
    ids, x = inputs(raw)
    t = raw["t"][ids]
    with np.load(root / FILE, allow_pickle=False) as model:
        models = model["models"]
        folds = json.loads(str(model["folds"]))
        scores, rates = model["scores"], model["rates"]
        known, stage = model["known"], model["stage"]
        np.testing.assert_equal(model["ids"], ids)
    dates = raw["days"][t]
    if len(models) != len(folds) * 2:
        raise ValueError("模型数量与季度不匹配")
    checked = np.zeros(len(ids), dtype=bool)
    for i, fold in enumerate(folds):
        start = fold["start"]
        stop = folds[i + 1]["start"] if i + 1 < len(folds) else "9999"
        left, right = np.searchsorted(dates, [start, stop])
        train = known < np.searchsorted(raw["days"], start)
        if (train.sum() != fold["count"] or np.any(t[train] >= np.searchsorted(raw["days"], start))
                or str(raw["days"][known[train].max()]) != fold["last"]
                or right - left != fold["test"]):
            raise ValueError("季度训练截止日或样本数异常")
        np.testing.assert_allclose(rates[left:right], (stage[train] == 3).mean(), rtol=0, atol=1e-12)
        checked[left:right] = True
        for column in (0, 1):
            booster = lgb.Booster(model_str=str(models[2 * i + column]))
            if booster.feature_name() != list(COLUMNS):
                raise ValueError("训练特征顺序不一致")
            restored = booster.predict(x[left:right], num_threads=4)
            np.testing.assert_allclose(restored, scores[left:right, column], rtol=0, atol=1e-12)
    np.testing.assert_array_equal(checked, dates >= "2017")
    periods = {}
    for first, stop in (("2017", "2024"), ("2024", "9999")):
        mask = checked & (dates >= first) & (dates < stop) & (known < np.searchsorted(raw["days"], stop))
        positive = (stage[mask] == 3).astype(float)
        prediction = scores[mask, 0]
        periods[first] = dict(n=len(positive), rate=float(positive.mean()), mean=float(prediction.mean()),
                              brier=float(np.mean((positive - prediction) ** 2)),
                              prior=float(np.mean((positive - rates[mask]) ** 2)))
    return dict(models=len(models), checked=int(checked.sum()), periods=periods,
                labels=np.bincount(stage + 1, minlength=5).tolist(),
                digest=hashlib.sha256((root / FILE).read_bytes()).hexdigest())


if __name__ == "__main__":
    print(json.dumps(audit(DATA)))
