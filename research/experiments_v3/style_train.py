"""实验 37。用相同的收盘信息和已结算日期比较连续指标与六类动态状态。"""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from efficiency_train import FIELDS, PARENT_MODEL, prepare, targets
from leader_features import FLOW, SECTOR
from leader_train import OUTPUT, quarterly_regression
from personal_audit import frozen
from personal_exit import SHORT_HASH
from short_flow import PARENT_LEDGER, SHORT_FILE
from speed_train import DATA, END

FILE37 = f"style-37-{END}.npz"
TYPES = ("跌后整理", "行业靠前", "交易活跃", "高波动", "缩量近高", "其他整理")
FLAGS = ("after_drop", "sector_front", "active", "volatile", "near_high", "ordinary")
PLAIN = FIELDS + SECTOR + ("mean_range20",)
TYPED = PLAIN + FLAGS
VARIANTS = (PLAIN, TYPED)
HORIZONS = (3, 5)


def classify(values: np.ndarray) -> np.ndarray:
    """按固定优先级分类。同行缺失不能触发行业条件。"""
    if values.ndim != 2 or values.shape[1] != len(PLAIN):
        raise ValueError("分类字段不完整")
    x = dict(zip(PLAIN, values.T, strict=True))
    front = (x["industry"] >= 2 / 3) & (x["amount_percentile"] >= .8) & (x["peer_gap"] > 0)
    active = (x["active_days"] >= 2) | (x["caps"] >= 1)
    quiet = (x["r20"] > 0) & (x["dry"] <= 1) & (x["peak"] >= -.05)
    masks = (x["r20"] <= -.05, front, active, x["mean_range20"] >= .035, quiet)
    return np.select(masks, np.arange(len(masks)), default=len(masks)).astype(np.int8)


def mean_range(raw: dict, times: np.ndarray, stocks: np.ndarray) -> np.ndarray:
    """振幅只含当日及此前十九日，单位为比例。"""
    if np.any(times < 19):
        raise ValueError("振幅窗口不足")
    idx = times[:, None] - np.arange(20), stocks[:, None]
    high, low, prev = (raw[k][idx] for k in ("high", "low", "prev"))
    if np.any(raw["status"][idx] != 1) or np.any(prev <= 0) or np.any(high < low):
        raise ValueError("振幅数据不完整")
    return ((high - low) / prev).mean(axis=1).astype(np.float32)


def paired_targets(times: np.ndarray, known: np.ndarray, growth: np.ndarray,
                   begin: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """复用整日成熟判定和权重，直接学习对数净增长，不按天数折算。"""
    rows, _, weights = targets(times, known, growth, begin)
    return rows, growth[rows], weights


def sample(root: Path) -> tuple[dict, np.ndarray, np.ndarray, np.ndarray, np.ndarray, dict]:
    """原样本编号对应同一股票日，三日和五日按较晚的结算时点共同截断。"""
    if hashlib.sha256((root / SHORT_FILE).read_bytes()).hexdigest() != SHORT_HASH:
        raise ValueError("三日标签摘要不匹配")
    if frozen(root, PARENT_LEDGER)["model"] != PARENT_MODEL:
        raise ValueError("量价账本与模型不符")
    raw, rows, ids, matrix, base = prepare(root)
    with np.load(root / SHORT_FILE, allow_pickle=False) as short:
        np.testing.assert_equal(rows, short["rows"])
        if str(short["parent"]) != PARENT_LEDGER:
            raise ValueError("三日标签来源不匹配")
        fast = {k: short[k] for k in base}
    np.testing.assert_equal(base["stage"] == 0, fast["stage"] == 0)
    with np.load(root / OUTPUT, allow_pickle=False) as original:
        sector = original["evidence"][:, len(FLOW):]
    spread = mean_range(raw, raw["t"][ids], raw["c"][ids])
    plain = np.column_stack((matrix, sector, spread))
    style = classify(plain)
    full = np.column_stack((plain, np.eye(len(TYPES), dtype=np.float32)[style]))
    labels = {3: fast, 5: base}
    return raw, rows, ids, full, style, labels


def train(days: np.ndarray, times: np.ndarray, matrix: np.ndarray, labels: dict) -> tuple:
    """两套持有期与两组特征共用同一批训练样本。"""
    known = np.maximum(labels[3]["known"], labels[5]["known"])
    scores, models, folds = [], [], []
    for hold in HORIZONS:
        target = dict(known=known, growth=labels[hold]["growth"])
        pred, splits, saved = quarterly_regression(days, times, matrix, target, VARIANTS, paired_targets)
        if folds and folds != splits:
            raise ValueError("长短训练日期不一致")
        scores.append(pred)
        models.append(saved)
        folds = splits
    return np.stack(scores, axis=2), folds, np.asarray(models)


def fit(root: Path) -> None:
    """按样本、特征版本、持有期保存预测。相同文件名禁止覆盖不同结果。"""
    raw, rows, ids, matrix, style, labels = sample(root)
    scores, folds, models = train(raw["days"], raw["t"][ids], matrix, labels)
    dest = root / FILE37
    with TemporaryDirectory(dir=root) as folder:
        name = Path(folder) / FILE37
        np.savez_compressed(name, parent=PARENT_LEDGER, short=SHORT_HASH, rows=rows, columns=np.array(TYPED),
                            types=np.array(TYPES), holds=HORIZONS, style=style, models=models,
                            scores=scores, folds=json.dumps(folds))
        if dest.exists():
            with np.load(dest, allow_pickle=False) as old, np.load(name, allow_pickle=False) as new:
                for key in new.files:
                    np.testing.assert_equal(old[key], new[key])
        else:
            name.replace(dest)
    print(json.dumps(dict(digest=hashlib.sha256(dest.read_bytes()).hexdigest(), first=folds[0], last=folds[-1],
                          models=models.size, samples=len(rows), scored=int(np.isfinite(scores[:, 0, 0]).sum()),
                          counts=np.bincount(style, minlength=len(TYPES)).tolist())))


if __name__ == "__main__":
    fit(DATA)
