"""实验 32。收盘后识别量价收缩和情绪回升，学习每个占用交易日的扣费增长。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import hashlib
import json

import numpy as np

from leader_features import FLOW, pressure
from leader_train import OUTPUT, PARENT, quarterly_regression
from regime_train import INPUT_HASH, MODEL_FILE, SPEED_HASH, day_weights, environment
from speed_train import COLUMNS, DATA, END, FILE, dataset, inputs

PARENT_MODEL = "6c45a6b26ccebc90dde1a82d704021c97fd52a20fec7eaea34b4fd6175bcbf2e"
OUT = f"efficiency-32-{END}.npz"
WEIGHTED = f"duration-34-{END}.npz"
BASE = COLUMNS + FLOW
COIL = ("quiet_amount", "quiet_range", "amount_recovery", "near_resistance", "higher_low", "surge_return")
MOOD = ("breadth_turn", "above_turn", "follow_turn", "panic_easing", "limit_balance", "strong_follow")
FIELDS = BASE + COIL + MOOD
VARIANTS = (BASE, BASE + COIL, FIELDS)
NAMES = ("efficiency", "coil", "turn")


def compression(raw: dict, times: np.ndarray, stocks: np.ndarray) -> np.ndarray:
    """分离当日恢复与此前缩量。前高和成交额基准均不含信号日。"""
    if np.any(times < 13):
        raise ValueError("蓄势特征缺少历史")
    idx = times[:, None] - np.arange(14), stocks[:, None]
    amount, high, low, close, prev = (raw[k][idx] for k in ("amount", "high", "low", "close", "prev"))
    if (np.any(raw["status"][idx] != 1) or np.any(amount <= 0) or np.any(prev <= 0)
            or np.any(prev[:, :-1] != close[:, 1:]) or np.any(high < low)):
        raise ValueError("蓄势窗口不连续或价格无效")
    recent = slice(1, 4)
    past = slice(4, 14)
    width = (high - low) / prev
    quiet = amount[:, recent].mean(axis=1)
    earlier = width[:, past].mean(axis=1)
    surge = np.arange(len(times)), amount[:, 1:11].argmax(axis=1) + 1
    return np.column_stack((
        quiet / amount[:, past].mean(axis=1),
        np.divide(width[:, recent].mean(axis=1), earlier, out=np.full(len(times), np.nan), where=earlier > 0),
        amount[:, 0] / quiet,
        close[:, 0] / high[:, 1:11].max(axis=1) - 1,
        low[:, recent].min(axis=1) / low[:, 4:7].min(axis=1) - 1,
        close[surge] / prev[surge] - 1,
    )).astype(np.float32)


def turning_points(raw: dict, market: np.ndarray) -> np.ndarray:
    """仅用历史主板与当日行情，不将后续行情回填到过去。"""
    result = np.full((len(market), len(MOOD)), np.nan)
    history = np.full((len(market), 2), np.nan)
    prior_strong = np.zeros(len(raw["codes"]), dtype=bool)
    for t, price in enumerate(raw["close"]):
        prev = raw["prev"][t]
        valid = (raw["status"][t] == 1) & (price > 0) & (prev > 0) & (raw["amount"][t] > 0)
        if valid.any():
            history[t, 0] = (price[valid] > prev[valid]).mean()
            history[t, 1] = (price[valid] * 100 <= prev[valid] * 95).mean()
            up = price[valid] == (prev[valid] * 11 + 5) // 10
            down = price[valid] == (prev[valid] * 9 + 5) // 10
            result[t, 4] = up.mean() - down.mean()
            if t:
                same = prior_strong & valid & (prev == raw["close"][t - 1])
                if same.sum() >= 10:
                    result[t, 5] = (price[same] > prev[same]).mean()
        prior_strong = valid & (price * 100 >= prev * 103) & (raw["amount"][t] >= 1e8)
        if t >= 3:
            delta = history[t] - history[t - 3:t].mean(axis=0)
            result[t, 0], result[t, 3] = delta[0], -delta[1]
            result[t, 1:3] = market[t, :2] - market[t - 3, :2]
    return result.astype(np.float32)


def targets(times: np.ndarray, known: np.ndarray, growth: np.ndarray,
            begin: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """同一信号日全部结果成熟才纳入。退出日开盘不能复用资金。"""
    left = np.searchsorted(times, begin)
    _, offsets, counts = np.unique(times[:left], return_index=True, return_counts=True)
    ready = np.maximum.reduceat(known[:left], offsets) < begin
    rows = np.flatnonzero(np.repeat(ready, counts))
    if not rows.size or np.any(known[rows] <= times[rows]) or not np.isfinite(growth[rows]).all():
        raise ValueError("资金效率标签时界或数值无效")
    y = growth[rows] / (known[rows] - times[rows])
    return rows, y, day_weights(times[rows])


def duration_targets(times: np.ndarray, known: np.ndarray, growth: np.ndarray,
                     begin: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """实验 34。仅在成熟的训练行上按占用天数加权，再归一至均值一。"""
    rows, y, weights = targets(times, known, growth, begin)
    weighted = weights * (known[rows] - times[rows])
    return rows, y, weighted / weighted.mean()


def prepare(root: Path) -> tuple[dict, np.ndarray, np.ndarray, np.ndarray, dict]:
    """复用实验 29 的样本和特征，重新核对行情、市场统计和模型摘要。"""
    for name, digest in (("anticipate-19.npz", INPUT_HASH), (FILE, SPEED_HASH),
                         (MODEL_FILE, PARENT), (OUTPUT, PARENT_MODEL)):
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"{name} 冻结文件不一致")
    raw = dataset(root)
    ids, x = inputs(raw)
    market = environment(raw)
    with np.load(root / MODEL_FILE, allow_pickle=False) as regime, np.load(root / OUTPUT, allow_pickle=False) as original:
        np.testing.assert_equal(regime["series"], market)
        rows = original["rows"]
        np.testing.assert_equal(regime["rows"], rows)
        evidence = original["evidence"][:, :len(FLOW)]
    with np.load(root / FILE, allow_pickle=False) as old:
        np.testing.assert_equal(old["ids"], ids)
        labels = {name: old[name][rows] for name in ("growth", "known", "stage")}
    t, c = raw["t"][ids[rows]], raw["c"][ids[rows]]
    np.testing.assert_equal(evidence, pressure(raw, t, c))
    matrix = np.column_stack((x[rows], evidence, compression(raw, t, c), turning_points(raw, market)[t]))
    if np.isinf(matrix).any():
        raise ValueError("特征出现无穷值")
    return raw, rows, ids[rows], matrix, labels


def fit(root: Path, *, weighted: bool = False) -> None:
    """写入本地独立模型包，重复运行时核对已有每一项，不覆盖历史。"""
    raw, rows, ids, matrix, labels = prepare(root)
    times = raw["t"][ids]
    target_fn = duration_targets if weighted else targets
    scores, folds, models = quarterly_regression(raw["days"], times, matrix, labels, VARIANTS, target_fn)
    dest = root / (WEIGHTED if weighted else OUT)
    with TemporaryDirectory(dir=root) as temp:
        path = Path(temp) / dest.name
        extra = {"weighting": "duration"} if weighted else {}
        np.savez_compressed(path, source=PARENT_MODEL, rows=rows, scores=scores, folds=json.dumps(folds),
                            names=np.array(NAMES), columns=np.array(FIELDS), models=np.array(models),
                            features=matrix[:, len(BASE):], **extra)
        if dest.exists():
            with np.load(path, allow_pickle=False) as new, np.load(dest, allow_pickle=False) as old:
                for name in new.files:
                    np.testing.assert_equal(new[name], old[name])
        else:
            path.replace(dest)
    print(json.dumps(dict(first=folds[0], last=folds[-1], scored=int(np.isfinite(scores[:, 0]).sum()),
                          samples=len(rows), models=len(models), digest=hashlib.sha256(dest.read_bytes()).hexdigest())))


def options() -> bool:
    """选择原始等日权训练或独立的资金占用加权实验。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration", action="store_true", help="使用资金占用加权模型")
    return parser.parse_args().duration


if __name__ == "__main__":
    fit(DATA, weighted=options())
