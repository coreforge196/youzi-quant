"""实验 11。扩展历史与 KDJ、MACD 的等条件季度验证。"""
from operator import itemgetter

import numpy as np

from account_return import THRESHOLD, fit_return
from rotation_model import FACTORS, factors, labels

EXTRA = ["K", "D", "J", "J 变化", "DIF 相对价", "DEA 相对价", "MACD 相对价", "柱变化相对价"]
BASE = list(range(len(FACTORS)))
KDJ = list(range(len(BASE), len(BASE)+4))
MACD = list(range(len(BASE)+4, len(BASE)+8))
VARIANTS = dict(long_base=BASE, long_kdj=BASE+KDJ, long_macd=BASE+MACD, technical=BASE+KDJ+MACD)


def expanded(row: dict, topics: list[dict]) -> list[float]:
    """变换价格单位不影响相对强弱。缺失指标不填中性信号。"""
    base = factors(row, topics)
    values = row["indicators"]
    if values is None:
        return base + [np.nan]*len(EXTRA)
    return base + [values[k] for k in ("k", "d", "j", "j_delta")] + [
        100*values[k]/row["price"] for k in ("dif", "dea", "macd", "macd_delta")
    ]


def compare(days: list[str], pools: dict, tape: dict, topics: dict, orders: dict, folds: list) -> tuple[dict, dict]:
    """四组使用相同样本、季度切分和回归参数。"""
    samples = labels(days, pools, tape, topics, vector=expanded)
    all_rows = [r for day in days for r in pools[day]]
    windows, predictions, models = [], [], {}
    for i, fold in enumerate(folds):
        start = fold["start"]
        end = folds[i+1]["start"] if i+1 < len(folds) else "9999"
        known = [s for s in samples if s[0] < start]
        test = [r for r in all_rows if start <= r["day"] < end]
        if len(known) < 120 or len(test) != fold["test"]:
            raise ValueError("扩展历史训练样本不足或验证池发生变化")
        windows.append(dict(start=start, train=len(known), short=fold["train"],
                            last_label=max(s[0] for s in known), test=len(test)))
        if not test:
            continue
        matrix = np.asarray([expanded(r, topics[r["day"]]) for r in test])
        for name, columns in VARIANTS.items():
            train = [(d, [x[j] for j in columns], y) for d,x,y in known]
            model = fit_return(train)
            models[name] = model.model_to_string()
            scores = model.predict(matrix[:, columns], num_threads=2)
            for r, score in zip(test, scores, strict=True):
                r[name] = float(score)
        predictions.extend([r["day"], r["code"], *(r[k] for k in VARIANTS)] for r in test)
    for day in days:
        if day < folds[0]["start"]:
            continue
        for key in VARIANTS:
            ranked = sorted(pools[day], key=itemgetter(key), reverse=True)
            orders[key][day] = [r for r in ranked[:3] if r[key] > THRESHOLD]
    return dict(first=all_rows[0]["day"], last=all_rows[-1]["day"], total=len(all_rows),
                valid=sum(r["indicators"] is not None for r in all_rows),
                features=FACTORS+EXTRA, folds=windows), dict(models=models, predictions=predictions)
