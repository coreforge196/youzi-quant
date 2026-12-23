"""每日强势排名。在收盘初筛全池训练盈利方向，不从次日是否成交倒筛股票。"""

import hashlib
import io
import json
from pathlib import Path

import numpy as np
from speed_train import COLUMNS, DATA, FILE, inputs
from start_exit_train import frozen, save
from strength_timing import rolling
from weak_sector import DIGESTS
from youzi_quant.services.flow_features import CORE

MODEL = "daily-strength-2026Q4.txt"
SCORES = "daily-strength-scores-v1.npy"
META = "daily-strength-train-v1.json"


def train(root: Path) -> dict:
    """核对交易日、代码与输入版本，原始标签未结的行不作负例。"""
    _, tape = frozen(root)
    raw = tape.raw
    with (root / FILE).open("rb") as fp:
        if (
            hashlib.file_digest(fp, "sha256").hexdigest() != DIGESTS[FILE]
            or COLUMNS != CORE
        ):
            raise ValueError("初筛标签或列定义变化")
    ids, x = inputs(raw)
    t, c = raw["t"][ids], raw["c"][ids]
    with np.load(root / FILE, allow_pickle=False) as src:
        np.testing.assert_array_equal(src["ids"], ids)
        np.testing.assert_array_equal(src["days"], raw["days"][t])
        np.testing.assert_array_equal(src["codes"], raw["codes"][c])
        np.testing.assert_array_equal(src["columns"], CORE)
        known = src["known"]
        target = np.sign(src["growth"])
    if not np.array_equal(np.isfinite(target), known < len(raw["days"])):
        raise ValueError("标签时点异常")
    print("全池", len(t), "未结", int(np.isnan(target).sum()), flush=True)
    models = []
    scores, meta = rolling(raw["days"], t, x, known, target, CORE, last_models=models)
    if (
        len(meta["folds"]) != 32
        or not np.isfinite(scores[raw["days"][t] >= "2019"]).all()
    ):
        raise ValueError("季度预估不完整")
    output = io.BytesIO()
    np.save(output, scores, allow_pickle=False)
    model = models[0].encode()
    save(root / MODEL, model)
    save(root / SCORES, output.getvalue())
    return {
        "training": meta,
        "samples": len(t),
        "unresolved": int(np.isnan(target).sum()),
        "model": hashlib.sha256(model).hexdigest(),
        "scores": hashlib.sha256(output.getvalue()).hexdigest(),
    }


if __name__ == "__main__":
    result = train(DATA)
    print(result["model"], result["training"]["folds"][-1])
    save(DATA / META, json.dumps(result, allow_nan=False, indent=2).encode())
