"""从未按正式趋势过滤的原始股票日中训练缩量回踩排序。"""

import hashlib
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
from anticipate_inputs import FEATURES
from first_board_inputs import EXAMPLES
from period_rank import event_labels
from speed_train import DATA
from start_exit_train import REFERENCE, frozen, save
from strength_timing import rolling
from youzi_quant.services.coil import identify

FIELDS = FEATURES + ("prior_active10", "draw_from_high5")
FILE = "coil-train-v1.json"
MODEL = "research-coil-2026Q4.txt"


def candidates(raw: dict) -> tuple:
    """分块避免创建全市场三维窗口，案例只保留在独立核验中。"""
    n = len(raw["t"])
    first = int(np.searchsorted(raw["t"], np.searchsorted(raw["days"], "2017")))
    indices, features = [], []
    for start in range(first, n, 50000):
        window = slice(start, start + 50000)
        t, c = raw["t"][window], raw["c"][window]
        idx = t[:, None] - np.arange(10, -1, -1), c[:, None]
        match, x = identify(
            raw["x"][window], *(raw[k][idx] for k in ("close", "prev", "amount"))
        )
        indices.append(start + np.flatnonzero(match))
        features.append(x[match])
    selected = np.concatenate(indices)
    return raw["t"][selected], raw["c"][selected], np.vstack(features)


def rank(
    days: np.ndarray,
    t: np.ndarray,
    codes: np.ndarray,
    x: np.ndarray,
    scores: np.ndarray,
) -> dict:
    """仅按截止日打分，正分组无首名时不递补。"""
    result = {"amount": {}, "model": {}, "positive": {}}
    for i in np.unique(t[days[t] >= "2019"]):
        left, right = np.searchsorted(t, [i, i + 1])
        ix = np.arange(left, right)
        if not np.isfinite(scores[ix]).all():
            raise ValueError("首名预测缺失")
        cash = x[ix, 4]
        a = ix[np.lexsort((codes[ix], -cash))[0]]
        m = ix[np.lexsort((codes[ix], -cash, -scores[ix]))[0]]
        d = str(days[i])
        result["amount"][d] = str(codes[a])
        result["model"][d] = str(codes[m])
        if scores[m] > 0:
            result["positive"][d] = str(codes[m])
    return result


def train(root: Path) -> dict:
    """同日成熟后扩窗，保留全部未买或未结记录。"""
    _, tape = frozen(root)
    raw = tape.raw
    days = raw["days"]
    t, c, x = candidates(raw)
    held = np.isin(raw["codes"][c], list(EXAMPLES))
    case = held & (days[t] >= "2026-11-20")
    test_t, test_c, test_x = t[case], c[case], x[case]
    t, c, x = t[~held], c[~held], x[~held]
    print("训练与验证候选", len(t), "案例行", len(test_t), flush=True)
    calendar = days.tolist()
    labels = [
        event_labels(tape, calendar, i, j)
        for i, j in zip(t.tolist(), c.tolist(), strict=True)
    ]
    known, _, _, growth = map(np.asarray, zip(*labels, strict=True))
    if not np.array_equal(known < len(days), np.isfinite(growth)):
        raise ValueError("标签结算与可用日不一致")
    models = []
    scores, meta = rolling(days, t, x, known, growth, FIELDS, last_models=models)
    daily = rank(days, t, raw["codes"][c], x, scores)
    if len(meta["folds"]) != 32 or meta["folds"][-1]["start"] != "2026-10-01":
        raise ValueError("验证季度缺失")
    booster = lgb.Booster(model_str=models[0])
    cases = []
    if len(test_x):
        estimates = booster.predict(test_x, num_threads=2)
        for i, j, val, score in zip(test_t, test_c, test_x, estimates, strict=True):
            sl = slice(*np.searchsorted(t, [i, i + 1]))
            cases.append(
                {
                    "day": str(days[i]),
                    "code": str(raw["codes"][j]),
                    "score": float(score),
                    "above": int((scores[sl] > score).sum()),
                    "pool": len(scores[sl]),
                    "ratio": float(val[5]),
                    "active": int(val[-2]),
                    "draw": float(val[-1]),
                }
            )
    blob = models[0].encode()
    save(root / MODEL, blob)
    return {
        "source": REFERENCE,
        "meta": meta,
        "digest": hashlib.sha256(blob).hexdigest(),
        "total": len(t),
        "unknown": int((known == len(days)).sum()),
        "cases": cases,
        "daily": daily,
    }


if __name__ == "__main__":
    r = train(DATA)
    save(
        DATA / FILE,
        json.dumps(r, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
    print({k: len(v) for k, v in r["daily"].items()}, r["meta"]["folds"][-1])
