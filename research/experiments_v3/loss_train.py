"""实验 26。冻结加速和增长评分，额外学习实际扣费损失风险。"""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import lightgbm as lgb
import numpy as np

from speed_train import DATA, END, FILE, dataset, inputs, train

SOURCE = "e1014cac61f28e81e6e8649df8ca0dce6c7c05177f3a31fe11af3fc93b6e0d91"
RISK_FILE = f"loss-26-{END}.npz"


def fit(root: Path) -> None:
    """核对两批模型的训练样本与退出截止日期，保存前逐季重放预测。"""
    if hashlib.sha256((root / FILE).read_bytes()).hexdigest() != SOURCE:
        raise ValueError("实验 25 模型摘要不符")
    raw = dataset(root)
    ids, x = inputs(raw)
    t = raw["t"][ids]
    with np.load(root / FILE, allow_pickle=False) as base:
        np.testing.assert_equal(base["ids"], ids)
        np.testing.assert_equal(base["days"], raw["days"][t])
        np.testing.assert_equal(base["codes"], raw["codes"][raw["c"][ids]])
        previous = json.loads(str(base["folds"]))
        target = {key: base[key] for key in ("known", "growth")}
    scores, rates, folds, models = train(raw["days"], t, x, target, loss_only=True)
    dates = raw["days"][t]
    for old, new, model in zip(previous, folds, models, strict=True):
        if any(old[key] != new[key] for key in ("start", "last", "count", "test")):
            raise ValueError("风险模型样本不一致")
        left = int(np.searchsorted(dates, new["start"]))
        section = slice(left, left + new["test"])
        restored = lgb.Booster(model_str=model).predict(x[section], num_threads=4)
        np.testing.assert_allclose(restored, scores[section, 0], rtol=0, atol=1e-12)
    with TemporaryDirectory(dir=root) as temp:
        path = Path(temp) / RISK_FILE
        np.savez_compressed(path, scores=scores[:, 0], rates=rates, folds=json.dumps(folds),
                            models=np.array(models), source=SOURCE)
        dest = root / RISK_FILE
        if dest.exists():
            with np.load(dest, allow_pickle=False) as old, np.load(path, allow_pickle=False) as new:
                for name in new.files:
                    np.testing.assert_equal(old[name], new[name])
        else:
            path.replace(dest)
    print(hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    fit(DATA)
