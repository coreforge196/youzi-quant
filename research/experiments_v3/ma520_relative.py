"""对均线池按日消除共同盈亏，复用季度时序与模型回读检验。"""

import io
import json
from pathlib import Path

import numpy as np
from ma520_train import DATA, FIELDS, FILE, META, digest, rolling, save

RELATIVE = "ma520-relative-v1.json"
TARGETS = ("relative_win", "relative_growth")


def relative_labels(
    times: np.ndarray, net: np.ndarray, growth: np.ndarray
) -> np.ndarray:
    """只对同日已成交、已平仓的标签去均值。未成交贡献为零，未知保留为空。"""
    if (
        times.shape != growth.shape
        or times.shape != net.shape
        or np.any(np.diff(times) < 0)
    ):
        raise ValueError("标签形状或时序不符")
    closed = np.isfinite(net)
    if np.any(~np.isfinite(growth[closed])) or np.any(
        growth[~closed & np.isfinite(growth)] != 0
    ):
        raise ValueError("成交状态与增长不符")
    _, group = np.unique(times, return_inverse=True)
    ids = group[closed]
    counts = np.bincount(ids)
    labels = np.column_stack((np.sign(growth), growth))
    for col in labels.T:
        sums = np.bincount(ids, weights=col[closed])
        col[closed] -= sums[ids] / counts[ids]
    return labels


def train(root: Path) -> dict:
    """同时验证原样本指纹和每季最晚结算日，保留独立模型文件。"""
    path = root / FILE
    base = json.loads((root / META).read_bytes())
    if digest(path) != base["data"]:
        raise ValueError("本轮样本与原均线池不一致")
    with np.load(path, allow_pickle=False) as b:
        np.testing.assert_array_equal(b["fields"], FIELDS)
        days, t, x, known = (b[k] for k in ("days", "t", "x", "known"))
        labels = relative_labels(t, b["net"], b["growth"])
    trained = {}
    for name, target in zip(TARGETS, labels.T, strict=True):
        models = []
        scores, info = rolling(days, t, x, known, target, FIELDS, last_models=models)
        if (
            info["folds"] != base["models"]["direction"]["training"]["folds"]
            or len(info["folds"]) != 32
        ):
            raise ValueError("训练边界不符")
        model = root / f"ma520-{name}-2026Q4.txt"
        output = root / f"ma520-{name}-v1.npy"
        buf = io.BytesIO()
        np.save(buf, scores, allow_pickle=False)
        save(model, models[0].encode())
        save(output, buf.getvalue())
        trained[name] = {
            "training": info,
            "model": digest(model),
            "prediction": digest(output),
        }
        print(name, info["folds"][-1], flush=True)
    return {"data": base["data"], "models": trained}


if __name__ == "__main__":
    save(DATA / RELATIVE, json.dumps(train(DATA), allow_nan=False, indent=2).encode())
