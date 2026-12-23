"""在完全相同的候选集合中对比原始列、增强列和不同训练目标。"""

import io
import json
from pathlib import Path

import numpy as np
from ma520_review import START
from ma520_train import rolling
from ma520_views import DATA, EXTRA, FIELDS, FILE, PANEL, digest, save

MANIFEST = "ma520-views-models-v1.json"
PREDICTIONS = "ma520-views-predictions-v1.npz"


def labels(growth: np.ndarray, net: np.ndarray) -> dict[str, np.ndarray]:
    """事件目标用实投净收益，未成交中性，未决保持未知。"""
    tail = np.where(net >= 8, 1.0, np.where(net <= -3, -1.0, 0.0))
    tail[~np.isfinite(growth)] = np.nan
    return {"plain": growth, "growth": growth, "win": np.sign(growth), "tail": tail}


def train(root: Path) -> dict:
    """训练四组同日等权模型并对齐每季度可用日期及结算时点。"""
    with np.load(root / PANEL, allow_pickle=False) as b:
        np.testing.assert_array_equal(b["fields"], FIELDS + EXTRA)
        if b["source"].item() != digest(root / FILE):
            raise ValueError("原始样本已更换")
        days, t, x, known, growth, net = (
            b[k] for k in ("days", "t", "x", "known", "growth", "net")
        )
    np.testing.assert_array_equal(np.isfinite(growth), known < len(days))
    artifacts = {}
    predictions = {}
    folds = None
    for name, target in labels(growth, net).items():
        columns = FIELDS if name == "plain" else FIELDS + EXTRA
        models = []
        values, meta = rolling(
            days,
            t,
            x[:, : len(columns)],
            known,
            target,
            columns,
            last_models=models,
            first_quarter=START,
        )
        if len(meta["folds"]) != 28 or (folds is not None and meta["folds"] != folds):
            raise ValueError("时间边界不一致")
        folds = meta["folds"]
        model = root / f"ma520-views-{name}-2026Q4.txt"
        save(model, models[0].encode())
        artifacts[name] = {"model": digest(model), "training": meta}
        predictions[name] = values
        print(name, meta["tested"], folds[-1], flush=True)
    output = io.BytesIO()
    np.savez(output, **predictions)
    save(root / PREDICTIONS, output.getvalue())
    return {
        "panel": digest(root / PANEL),
        "predictions": digest(root / PREDICTIONS),
        "models": artifacts,
    }


if __name__ == "__main__":
    save(DATA / MANIFEST, json.dumps(train(DATA), allow_nan=False, indent=2).encode())
