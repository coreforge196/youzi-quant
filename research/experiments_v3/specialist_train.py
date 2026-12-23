"""实验 39。按当季可见样本训练分组模型，样本不足时保留原量价分数。"""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import lightgbm as lgb
import numpy as np

from efficiency_train import BASE
from leader_train import OUTPUT, fit_regression, relative_targets
from regime_train import day_weights
from style_train import DATA, END, FILE37, TYPES, sample

MODEL37 = "3eb45ccf0a176a9b60afc1e34b7bb7ba01bfa9b0acddb1bf6310309aad8d990e"
FILE39 = f"specialist-39-{END}.npz"


def sufficient(count: int, dates: int, stocks: int) -> bool:
    """股票数量、信号日数量与总行数必须同时达标。"""
    return count >= 1000 and dates >= 100 and stocks >= 30


def original(root: Path, rows: np.ndarray, style: np.ndarray) -> tuple:
    """锁定已登记的分类与原量价预测。"""
    if hashlib.sha256((root / FILE37).read_bytes()).hexdigest() != MODEL37:
        raise ValueError("状态模型不匹配")
    with np.load(root / FILE37, allow_pickle=False) as src:
        np.testing.assert_equal(src["style"], style)
        np.testing.assert_equal(src["rows"], rows)
        np.testing.assert_equal(src["types"], TYPES)
    with np.load(root / OUTPUT, allow_pickle=False) as prior:
        np.testing.assert_equal(prior["rows"], rows)
        column = prior["names"].tolist().index("flow")
        return (prior["scores"][:, column], json.loads(str(prior["folds"])),
                prior["models"][column::len(prior["names"])])


def train(raw: dict, ids: np.ndarray, matrix: np.ndarray, style: np.ndarray, labels: dict,
          flow: np.ndarray, folds: list, originals: np.ndarray) -> tuple:
    """先按全体计算同日超额，再给各组计算日权重，保留每个季首的训练边界。"""
    times, stocks = raw["t"][ids], raw["c"][ids]
    days = raw["days"]
    scores = flow.copy()
    models, counts = [], []
    visits = np.zeros(len(times), dtype=int)
    for fold, saved in zip(folds, originals, strict=True):
        begin = int(np.searchsorted(days, fold["start"]))
        rows, target, _ = relative_targets(times, labels["known"], labels["growth"], begin)
        left = np.searchsorted(times, begin)
        block = np.arange(left, left + fold["test"])
        last = str(days[labels["known"][rows].max()])
        if last != fold["last"] or len(rows) != fold["count"] or last >= fold["start"]:
            raise ValueError("原量价训练窗口未复现")
        model = lgb.Booster(model_str=str(saved))
        if model.feature_name() != list(BASE):
            raise ValueError("原量价字段顺序变化")
        predicted = model.predict(matrix[block], num_threads=4)
        np.testing.assert_allclose(predicted, flow[block], atol=1e-12, rtol=0)
        for k, name in enumerate(TYPES):
            mask = style[rows] == k
            group = rows[mask]
            test = block[style[block] == k]
            visits[test] += 1
            dates = len(np.unique(times[group]))
            symbols = len(np.unique(stocks[group]))
            info = dict(start=fold["start"], style=name, count=len(group), dates=dates, stocks=symbols,
                        last=str(days[labels["known"][group].max()]) if len(group) else None,
                        test=len(test), model=None)
            if sufficient(len(group), dates, symbols):
                # 对没有当季待评股票的类别，仍按季训练，用一条训练行确认序列化一致。
                check = test if test.size else group[:1]
                prediction, content = fit_regression(matrix, group, target[mask], day_weights(times[group]),
                                                     BASE, matrix[check])
                if test.size:
                    scores[test] = prediction
                info["model"] = len(models)
                models.append(content)
            counts.append(info)
        if fold["start"][5:7] == "10":
            print("已核对至", fold["start"], flush=True)
    np.testing.assert_equal(visits, (days[times] >= "2017").astype(int))
    return scores, counts, models


def fit(root: Path) -> None:
    """本地存储模型及回退证据，不覆盖已有结果。"""
    raw, rows, ids, matrix, style, labels = sample(root)
    flow, folds, originals = original(root, rows, style)
    scores, counts, models = train(raw, ids, matrix[:, :len(BASE)], style, labels[5], flow, folds, originals)
    dest = root / FILE39
    with TemporaryDirectory(dir=root) as folder:
        path = Path(folder) / FILE39
        np.savez_compressed(path, parent=MODEL37, columns=np.array(BASE), rows=rows, style=style, scores=scores,
                            models=np.array(models), counts=json.dumps(counts, ensure_ascii=False))
        if dest.exists():
            with np.load(dest, allow_pickle=False) as old, np.load(path, allow_pickle=False) as new:
                for key in new.files:
                    np.testing.assert_equal(old[key], new[key])
        else:
            path.replace(dest)
    print(json.dumps(dict(digest=hashlib.sha256(dest.read_bytes()).hexdigest(), models=len(models),
                          trained=[sum(r["model"] is not None for r in counts if r["style"] == k) for k in TYPES],
                          fallback=sum(r["test"] for r in counts if r["model"] is None))))


if __name__ == "__main__":
    fit(DATA)
