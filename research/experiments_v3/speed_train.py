"""实验 25。用同一套单股撮合生成三日加速和净增长标签，再做逐季训练。"""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json

import lightgbm as lgb
import numpy as np

from anticipate import Tape
from anticipate_inputs import FEATURES
from entry_exit import END
from exit_check import DYNAMIC, acceleration
from net_growth import pool
from youzi_quant.config import DATA
from youzi_quant.services.short_portfolio import AccountRules, replay

RULES = replace(DYNAMIC, limit=101)
COLUMNS = FEATURES + ("active_days", "up_amount_share", "range_ratio", "active_age",
                      "relative_industry", "body")
FILE = f"speed-25-{END}.npz"


def dataset(root: Path) -> dict:
    """只读取收盘时可用的特征及独立撮合所需的原始日线。"""
    with np.load(root / "anticipate-19.npz", allow_pickle=False) as src:
        raw = {key: src[key] for key in ("x", "t", "c", "codes", "days", "close", "prev",
                                         "status", "opening", "amount", "high", "low")}
    if raw["days"][-1] != END or np.any(np.diff(raw["t"]) < 0):
        raise ValueError("冻结截面的日期或排序不匹配")
    if any(len(c) != 6 or not c.isdigit() or c[:3] not in
           {"000", "001", "002", "003", "600", "601", "603", "605"} for c in raw["codes"]):
        raise ValueError("存在非主板代码")
    return raw


def inputs(raw: dict) -> tuple[np.ndarray, np.ndarray]:
    """与实验 24 相同的两项收盘限制，先筛选再计算量价特征。"""
    ids = pool(raw)
    t, c = raw["t"][ids], raw["c"][ids]
    close = raw["close"]
    limited = close[t, c] * 100 <= close[t - 5, c] * 105
    limited &= raw["x"][ids, FEATURES.index("peak")] <= 0
    ids = ids[limited]
    t, c = t[limited], c[limited]
    x = np.empty((len(ids), len(COLUMNS)), dtype=np.float32)
    x[:, :len(FEATURES)] = raw["x"][ids]
    for left in range(0, len(t), 25000):
        section = slice(left, left + 25000)
        days = t[section, None] - np.arange(20)
        stocks = c[section, None]
        idx = days, stocks
        price, prev, amt = close[idx], raw["prev"][idx], raw["amount"][idx]
        active = (price * 100 >= prev * 103) & (amt >= 1e8)
        age = np.where(active.any(axis=1), active.argmax(axis=1), 20)
        spread = (raw["high"][idx] - raw["low"][idx]) / prev
        ratio = spread[:, :5].sum(axis=1) / np.maximum(spread[:, 5:10].sum(axis=1), 1e-8)
        relative = x[section, FEATURES.index("industry")] - x[section, FEATURES.index("breadth")]
        body = (price[:, 0] - raw["opening"][t[section], c[section]]) / prev[:, 0]
        x[section, len(FEATURES):] = np.column_stack((
            active.sum(axis=1), (amt * (price > prev)).sum(axis=1) / amt.sum(axis=1),
            ratio, age, relative, body,
        ))
    return ids, x


def labels(raw: dict, ids: np.ndarray, *, hold: int = 5, account: AccountRules = RULES) -> dict:
    """每日每股独立回放，未平仓和末日未知，未成交次日记零。"""
    tape = Tape(raw)
    days = raw["days"].tolist()
    end = len(days)
    known = np.full(len(ids), end, dtype=np.int32)
    stage = np.full(len(ids), -1, dtype=np.int8)
    growth = np.full(len(ids), np.nan)
    for pos, (i, j) in enumerate(zip(raw["t"][ids].tolist(), raw["c"][ids].tolist())):
        if i + 1 >= end:
            continue
        day, code = days[i], str(raw["codes"][j])
        order = {day: [dict(day=day, code=code, risk=3, price=int(raw["close"][i, j]) / 100)]}
        run = replay(order, False, days[i:i+10], tape, hold, account=account)
        if run["remaining"] and i + 10 < end:
            run = replay(order, False, days[i:], tape, hold, account=account)
        if run["remaining"]:
            continue
        if not run["trades"]:
            known[pos], stage[pos], growth[pos] = i + 1, 0, 0.
            continue
        trade, = run["trades"]
        known[pos] = tape.days[trade["exit"]]
        hit = acceleration(tape, [trade])
        # 1 为成交未加速，2 为曾加速但没保住利润，3 为加速且盈利。
        stage[pos] = 1 + int(any(hit["first"])) + hit["won"]
        ratio = run["ledger"][-1]["nav"] / run["ledger"][0]["before"]
        growth[pos] = max(-100., 100 * np.log(ratio))
    return dict(known=known, stage=stage, growth=growth)


def train(days: np.ndarray, t: np.ndarray, x: np.ndarray, target: dict, *, loss_only: bool = False) -> tuple:
    """两项目标共享每季已实际结束的样本，完整保留样本外预测。"""
    objectives = ("binary",) if loss_only else ("binary", "regression")
    binary = target["growth"] <= 100 * np.log(0.97) if loss_only else target["stage"] == 3
    scores = np.full((len(t), len(objectives)), np.nan)
    rates = np.full(len(t), np.nan)
    folds, models = [], []
    known = target["known"]
    for year in range(2017, int(days[-1][:4]) + 1):
        for month in (1, 4, 7, 10):
            start = f"{year}-{month:02}-01"
            stop = f"{year+1}-01-01" if month == 10 else f"{year}-{month+3:02}-01"
            begin, end = np.searchsorted(days, [start, stop])
            left, right = np.searchsorted(t, [begin, end])
            if left == right:
                continue
            rows = np.flatnonzero(known[:left] < begin)
            passed = binary[rows]
            if not passed.any() or passed.all() or not np.isfinite(target["growth"][rows]).all():
                raise ValueError("训练目标缺失或只有一个类别")
            last = str(days[known[rows].max()])
            if last >= start:
                raise ValueError("训练标签跨季")
            rates[left:right] = passed.mean()
            train_set = lgb.Dataset(x[rows], label=passed.astype(np.int8), feature_name=list(COLUMNS))
            for column, objective in enumerate(objectives):
                if column:
                    train_set.set_label(target["growth"][rows])
                model = lgb.train(dict(objective=objective, learning_rate=0.035, num_leaves=7,
                                       min_data_in_leaf=60, lambda_l2=8, verbosity=-1, seed=42,
                                       num_threads=4, deterministic=True, force_col_wise=True),
                                  train_set, num_boost_round=65)
                scores[left:right, column] = model.predict(x[left:right], num_threads=4)
                models.append(model.model_to_string())
            folds.append(dict(start=start, last=last, count=len(rows), positives=int(passed.sum()),
                              test=int(right-left)))
            print(start, last, len(rows), right-left, flush=True)
    if not np.isfinite(scores[days[t] >= "2017"]).all():
        raise ValueError("季度打分不完整")
    return scores, rates, folds, models


def fit(root: Path) -> None:
    """独立保存所有季度模型、标签时界和逐行预测，避免覆盖不同版本。"""
    raw = dataset(root)
    ids, x = inputs(raw)
    print("筛选完成", len(ids), flush=True)
    target = labels(raw, ids)
    print("回放完成", np.unique(target["stage"], return_counts=True), flush=True)
    t, c = raw["t"][ids], raw["c"][ids]
    scores, rates, folds, models = train(raw["days"], t, x, target)
    dest = root / FILE
    with TemporaryDirectory(dir=root) as temp:
        path = Path(temp) / FILE
        np.savez_compressed(path, ids=ids, days=raw["days"][t], codes=raw["codes"][c],
                            scores=scores, rates=rates, columns=np.array(COLUMNS), models=np.array(models),
                            folds=json.dumps(folds), **target)
        if dest.exists():
            with np.load(dest, allow_pickle=False) as old, np.load(path, allow_pickle=False) as new:
                for name in new.files:
                    np.testing.assert_equal(old[name], new[name])
        else:
            path.replace(dest)
    print(hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    fit(DATA)
