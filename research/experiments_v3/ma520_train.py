"""按整日结算时点扩窗训练三组五二零模型，逐季回读校验。"""

import hashlib
import io
import json
from pathlib import Path

import numpy as np
from ma520_sample import BASE, DATA, FIELDS, FILE, save
from strength_timing import rolling

TARGETS = ("simple", "direction", "growth")
META = "ma520-models-v1.json"


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def train(root: Path) -> dict:
    """复核全池事件口径，再训练，严禁已知平仓日进入预测区间。"""
    path = root / FILE
    with np.load(path, allow_pickle=False) as src:
        days, t, x, net, growth, known = (
            src[k] for k in ("days", "t", "x", "net", "growth", "known")
        )
        np.testing.assert_array_equal(src["fields"], FIELDS)
    tested = days[t] >= "2019"
    closed = net[tested & np.isfinite(net)]
    base = json.loads((root / "golden-events-v2.json").read_bytes())["full"]["events"][
        "ma"
    ]
    if base["count"] != int(tested.sum()) or base["closed"] != len(closed):
        raise ValueError("均线全池信号数或平仓数与原始对照不一致")
    np.testing.assert_allclose(
        [closed.mean(), 100 * (closed > 0).mean()],
        [base["mean"], base["win"]],
        rtol=1e-12,
    )
    np.testing.assert_array_equal(np.isfinite(growth), known < len(days))
    print("事件复核", len(closed), base["win"], flush=True)
    trained = {}
    for name in TARGETS:
        columns = BASE if name == "simple" else FIELDS
        target = growth if name == "growth" else np.sign(growth)
        models = []
        scores, meta = rolling(
            days, t, x[:, : len(columns)], known, target, columns, last_models=models
        )
        if len(meta["folds"]) != 32 or any(
            f["last"] >= f["start"] for f in meta["folds"]
        ):
            raise ValueError("滚动训练时点异常")
        model = root / f"ma520-{name}-2026Q4.txt"
        output = root / f"ma520-{name}-v1.npy"
        buf = io.BytesIO()
        np.save(buf, scores, allow_pickle=False)
        save(model, models[0].encode())
        save(output, buf.getvalue())
        trained[name] = {
            "training": meta,
            "model": digest(model),
            "prediction": digest(output),
        }
        print(name, meta["folds"][-1], flush=True)
    return {
        "data": digest(path),
        "total": len(t),
        "unknown": int(np.isnan(growth).sum()),
        "models": trained,
    }


if __name__ == "__main__":
    save(DATA / META, json.dumps(train(DATA), allow_nan=False, indent=2).encode())
