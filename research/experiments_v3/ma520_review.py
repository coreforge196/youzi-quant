"""只用上轮逐季预测构建十只候选，按实际结算时间做第二层训练。"""

import io
import json
from pathlib import Path

import numpy as np
from golden_study import frozen
from ma520_regime import OUTPUT, dead_cross
from ma520_study import ordered_indices
from ma520_train import DATA, FIELDS, FILE, META, digest, rolling, save
from regime_train import CONTEXT, environment

FILE_OUT = "ma520-review-v1.npz"
INFO = "ma520-review-v1.json"
START = "2020-01-01"
COLUMNS = (
    FIELDS
    + ("profit_score", "return_score", "prior_rank", "profit_spread", "return_spread")
    + CONTEXT
)
MODELS = ("win", "risk")


def targets(growth: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """盈利方向及加重下行损失的扣费对数增长，保留未知结果。"""
    return np.sign(growth), growth + 0.5 * np.minimum(growth, 0.0)


def shortlist(
    codes: np.ndarray,
    amount: np.ndarray,
    prob: np.ndarray,
    gain: np.ndarray,
    dead: np.ndarray,
) -> np.ndarray:
    """完整排序后跳过死叉，选池不接收未来成交结果。"""
    order = ordered_indices(codes, amount, {"direction": prob, "growth": gain})[
        "direction"
    ]
    return order[~dead[order]][:10]


def candidates(root: Path, raw: dict, prior: dict) -> dict:
    """按信号日恢复旧方向前十，逐日核对首名及训练时界。"""
    base = json.loads((root / META).read_bytes())
    if digest(root / FILE) != base["data"]:
        raise ValueError("原研究样本已变化")
    with np.load(root / FILE, allow_pickle=False) as b:
        np.testing.assert_array_equal(b["fields"], FIELDS)
        for key in ("days", "codes"):
            np.testing.assert_array_equal(b[key], raw[key])
        t, c, x, known, growth = (b[k] for k in ("t", "c", "x", "known", "growth"))
    dead = dead_cross(x)
    scores = []
    for name in ("direction", "growth"):
        path = root / f"ma520-{name}-v1.npy"
        model = base["models"][name]
        folds = model["training"]["folds"]
        if (
            digest(path) != model["prediction"]
            or len(folds) != 32
            or any(f["last"] >= f["start"] for f in folds)
        ):
            raise ValueError("原模型训练时点或预测不匹配")
        scores.append(np.load(path, allow_pickle=False))
    prob, gain = scores
    context = environment(raw)
    selected = []
    extra = []
    first = {}
    for i, day in enumerate(raw["days"].tolist()):
        if day < "2019":
            continue
        lo, hi = np.searchsorted(t, [i, i + 1])
        cols = c[lo:hi]
        idx = lo + shortlist(
            raw["codes"][cols],
            raw["amount"][i, cols],
            prob[lo:hi],
            gain[lo:hi],
            dead[lo:hi],
        )
        if not idx.size:
            continue
        first[day] = str(raw["codes"][c[idx[0]]])
        selected.append(idx)
        p, g = prob[idx], gain[idx]
        extra.append(
            np.column_stack(
                (p, g, np.arange(1, len(idx) + 1), p - p.mean(), g - g.mean())
            )
        )
    if first != prior["plans"]["direction_skip"]:
        raise ValueError("原首名未复现")
    idx = np.concatenate(selected)
    values = np.column_stack((x[idx], np.vstack(extra), context[t[idx]]))
    return {
        "t": t[idx],
        "c": c[idx],
        "x": values,
        "growth": growth[idx],
        "known": known[idx],
    }


def train(root: Path) -> dict:
    """预热日不输出预测，固化两组模型及逐季检验清单。"""
    _, tape = frozen(root)
    prior = json.loads((root / OUTPUT).read_bytes())
    sample = candidates(root, tape.raw, prior)
    days = tape.raw["days"]
    t = sample["t"]
    info = {
        "reference": digest(root / OUTPUT),
        "first_stage": digest(root / META),
        "rows": len(t),
        "models": {},
    }
    outputs = {}
    for name, y in zip(MODELS, targets(sample["growth"]), strict=True):
        models = []
        pred, meta = rolling(
            days,
            t,
            sample["x"],
            sample["known"],
            y,
            COLUMNS,
            last_models=models,
            first_quarter=START,
        )
        if len(meta["folds"]) != 28:
            raise ValueError("二次训练的季度数异常")
        path = root / f"ma520-review-{name}-2026Q4.txt"
        save(path, models[0].encode())
        outputs[name] = pred
        info["models"][name] = {"file": digest(path), "training": meta}
        print(name, meta["folds"][-1], flush=True)
    buf = io.BytesIO()
    np.savez(
        buf,
        t=t,
        c=sample["c"],
        x=sample["x"],
        days=days,
        codes=tape.raw["codes"],
        **outputs,
    )
    save(root / FILE_OUT, buf.getvalue())
    info["scores"] = digest(root / FILE_OUT)
    return info


if __name__ == "__main__":
    save(DATA / INFO, json.dumps(train(DATA), allow_nan=False, indent=2).encode())
