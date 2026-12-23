"""逆势补位智能止盈。直接学习第八日和第五日计划退出的收益差。"""

import io
import json
from pathlib import Path

import numpy as np
from golden_study import frozen, orders
from ma520_hold import FEATURES, MANIFEST, PANEL, RESULT, START
from ma520_reinvest import capital_gap
from ma520_train import DATA, digest, rolling, save

META = "ma520-smart-exit-v1.json"
FILE = "ma520-smart-exit-v1.npz"
MODELS = ("sign", "gate_gain", "gate_sign", "cash_gain", "cash_sign")


def capital_bound(t: np.ndarray, known: np.ndarray, n: int) -> np.ndarray:
    """再投资标签同时等待原持仓两路结算及第八日收盘。"""
    return np.minimum(n, np.maximum(known, t + 4))


def train(root: Path) -> dict:
    """仅使用第 4 日样本。复用同一持仓的两路撮合和既有三日增益分数。"""
    _, tape = frozen(root)
    parent = json.loads((root / MANIFEST).read_bytes())
    if parent["panel"] != digest(root / PANEL) or parent["source"] != digest(
        root / RESULT
    ):
        raise ValueError("原持仓样本或信号版本不一致")
    with np.load(root / PANEL, allow_pickle=False) as b:
        mask = b["age"] == 4
        t, c, x, known, early, late = (
            b[k][mask] for k in ("t", "code", "x", "known", "early", "late")
        )
    days = tape.raw["days"]
    calendar = days.tolist()
    codes = tape.raw["codes"].tolist()
    plan = orders(tape, json.loads((root / RESULT).read_bytes())["plans"]["official"])
    gaps = np.array(
        [
            capital_gap(tape, calendar, plan, int(i), codes[j], 4)
            for i, j in zip(t, c, strict=True)
        ]
    )
    active = gaps[:, 1]
    cash_known = capital_bound(t, known, len(days))
    delta = late - early
    gate = x[:, FEATURES.index("gain")] >= 0.04 - 1e-10
    np.testing.assert_array_equal(known < len(days), np.isfinite(delta))
    if not np.isfinite(active[cash_known < len(days)]).all():
        raise ValueError("再投入标签有缺口")
    scores = {}
    meta = {
        "parent": digest(root / MANIFEST),
        "rows": len(t),
        "gate": int(gate.sum()),
        "models": {},
    }
    for name in MODELS:
        cash = name.startswith("cash")
        select = gate if name.startswith("gate") else np.ones(len(t), dtype=bool)
        raw = active if cash else delta
        bound = cash_known if cash else known
        target = np.sign(raw) if name.endswith("sign") else np.clip(raw, -10, 10)
        target = np.where(bound < len(days), target, np.nan)
        files = []
        predictions, info = rolling(
            days,
            t[select],
            x[select],
            bound[select],
            target[select],
            FEATURES,
            last_models=files,
            first_quarter=START,
        )
        if len(info["folds"]) != 28:
            raise ValueError("季度覆盖不完整")
        scores[name] = np.full(len(t), np.nan)
        scores[name][select] = predictions
        path = root / f"ma520-smart-exit-{name}-2026Q4.txt"
        save(path, files[0].encode())
        meta["models"][name] = {"training": info, "model": digest(path)}
        print(
            name, len(t), int(gate.sum()), info["tested"], info["folds"][-1], flush=True
        )
    buf = io.BytesIO()
    np.savez(
        buf,
        t=t,
        c=c,
        x=x,
        days=days,
        codes=tape.raw["codes"],
        gate=gate,
        known=known,
        cash_known=cash_known,
        early=early,
        late=late,
        gaps=gaps,
        **scores,
    )
    save(root / FILE, buf.getvalue())
    meta["panel"] = digest(root / FILE)
    return meta


if __name__ == "__main__":
    save(DATA / META, json.dumps(train(DATA), indent=2, allow_nan=False).encode())
