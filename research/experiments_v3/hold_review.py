"""实验 57。用持仓前两个收盘的量价变化预估提前退出的净增长差。"""
import hashlib
import json

import numpy as np

from desk_study import Sample, account, failures, prepare
from eligible_rank import TEST_QUARTERS, WINDOWS
from leader_train import fit_regression
from regime_train import day_weights
from speed_train import DATA

DAILY = ("since_buy", "gap", "body", "location", "range", "amount_ratio", "breadth", "mean")
FIELDS = tuple(f"d{d}_{name}" for d in (1, 2) for name in DAILY) + (
    "from_high", "speed", "growth", "risk", "flow",
)


def features(raw: dict, t: np.ndarray, c: np.ndarray, scores: np.ndarray) -> np.ndarray:
    """只读取信号日至第二日收盘，主板涨跌按当日的有效股票等权计算。"""
    opening, close, prev = raw["opening"], raw["close"], raw["prev"]
    amount = raw["amount"]
    market = np.full((len(close), 2), np.nan)
    for day in np.union1d(t + 1, t + 2):
        valid = (raw["status"][day] == 1) & (prev[day] > 0) & (close[day] > 0) & (amount[day] > 0)
        prices, basis = close[day, valid], prev[day, valid]
        market[day] = (prices > basis).mean(), (prices / basis - 1).mean()
    blocks = []
    for day in (t + 1, t + 2):
        op, price, pc = opening[day, c], close[day, c], prev[day, c]
        high, low = raw["high"][day, c], raw["low"][day, c]
        width = high - low
        if np.any((high < np.maximum(op, price)) | (low > np.minimum(op, price)) | (low <= 0)):
            raise ValueError("决策日最高价或最低价不符")
        location = np.divide(price - low, width, out=np.full(len(day), .5), where=width > 0)
        blocks.extend((price / opening[t + 1, c] - 1, op / pc - 1, (price - op) / pc,
                       location, width / pc, amount[day, c] / amount[t, c], market[day]))
    high2 = np.maximum(raw["high"][t + 1, c], raw["high"][t + 2, c])
    x = np.column_stack((*blocks, close[t + 2, c] / high2 - 1, scores))
    if x.shape != (len(t), len(FIELDS)) or not np.isfinite(x).all():
        raise ValueError("复判特征不完整")
    return x


def train(days: np.ndarray, decisions: np.ndarray, matrix: np.ndarray,
          known: np.ndarray, gain: np.ndarray) -> tuple[np.ndarray, dict]:
    """预测按决策日分季，训练只使用两条路径在季前均已结算的样本。"""
    if np.any(np.diff(decisions) < 0) or np.any(known <= decisions):
        raise ValueError("决策乱序或标签可知日过早")
    predicted = np.full(len(decisions), np.nan)
    digest = hashlib.sha256()
    folds = []
    for start, stop in zip(TEST_QUARTERS, (*TEST_QUARTERS[1:], "2027-01-01"), strict=True):
        begin, end = np.searchsorted(days, [start, stop])
        left, right = np.searchsorted(decisions, [begin, end])
        rows = np.flatnonzero(known[:left] < begin)
        if not len(rows) or not np.isfinite(gain[rows]).all():
            raise ValueError("复判训练标签不完整")
        if left == right:
            raise ValueError("预测季没有可决策样本")
        predicted[left:right], model = fit_regression(
            matrix[:left], rows, gain[rows], day_weights(decisions[rows]), FIELDS, matrix[left:right]
        )
        digest.update(model.encode())
        folds.append(dict(start=start, last=str(days[known[rows].max()]), count=len(rows),
                          dates=len(np.unique(decisions[rows])), test=int(right - left)))
    test = days[decisions] >= TEST_QUARTERS[0]
    if not np.isfinite(predicted[test]).all() or not np.isnan(predicted[~test]).all():
        raise ValueError("复判覆盖错误")
    return predicted, dict(quarters=len(folds), fields=len(FIELDS), eligible=len(decisions),
                           tested=int(test.sum()), folds=folds, model_sha256=digest.hexdigest(),
                           scores_sha256=hashlib.sha256(predicted[test].tobytes()).hexdigest())


def study(sample: Sample) -> dict:
    """按原首名对比独立决策收益和三条有限资金路径。"""
    tape, plan = sample.tape, sample.plan
    raw = tape.raw
    days = raw["days"]
    valid = sample.reviewable
    times, stocks = sample.times[valid], sample.stocks[valid]
    x = features(raw, times, stocks, sample.scores[valid])
    known, gain = sample.paired_known[valid], sample.gain[valid]
    scores, training = train(days, times + 2, x, known, gain)
    keys = [(str(days[t]), str(raw["codes"][c]), str(days[t + 2]))
            for t, c in zip(times, stocks, strict=True)]
    if len(set(keys)) != len(keys):
        raise ValueError("复判信号重复")
    leads = np.array([plan[d][0]["code"] == code for d, code, _ in keys])
    result = {}
    for start, stop in WINDOWS:
        cal = days[(days >= start) & (days < stop)].tolist()
        within = leads & (days[times] >= start) & (days[times + 2] < stop)
        base = account(cal, tape, plan)
        paths = {}
        for name, chosen in (("always", within), ("review", within & (scores > 0))):
            decisions = {keys[i] for i in np.flatnonzero(chosen)}
            row = account(
                cal, tape, plan, lambda signal, code, day: (signal, code, day) in decisions,
            )
            resolved = chosen & (known < np.searchsorted(days, stop))
            delta = gain[resolved]
            row["events"] = dict(possible=int(within.sum()), chosen=len(decisions), paired=len(delta),
                                 improved=int((delta > 0).sum()), worse=int((delta < 0).sum()),
                                 mean=float(delta.mean()) if len(delta) else None)
            paths[name] = row
        failed = failures(base, paths["always"], paths["review"], review=True)
        result[start] = dict(base=base, **paths, failed=failed)
    return dict(revision="review-57", end=str(days[-1]), training=training, segments=result,
                passed=all(not result[start]["failed"] for start, _ in WINDOWS[:2]))


if __name__ == "__main__":
    print(json.dumps(study(prepare(DATA)), ensure_ascii=False, allow_nan=False, indent=2))
