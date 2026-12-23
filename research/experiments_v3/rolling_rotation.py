"""实验 08。按真实退出日期滚动训练，任何一条未来标签都不得参与当日拟合。"""
from bisect import bisect_left
from collections.abc import Callable
from operator import itemgetter

import numpy as np

from account_return import THRESHOLD, fit_return

FORWARD_AFTER = "2026-12-17"
def classify(pool: list[dict], main: list[dict]) -> dict:
    """分类与收益同向时才入组，额外对照只改变排序或退出。"""
    ranked = sorted(pool, key=itemgetter("direction"), reverse=True)
    positive = [r for r in ranked if r["direction"] > .5]
    eligible = [r for r in pool if r["direction"] > .5 and r["daily_model"] > THRESHOLD]
    picks = sorted(eligible, key=itemgetter("daily_model"), reverse=True)[:3]
    for row in pool:
        row["joint"] = row in picks
    return dict(joint=picks, direction=positive[:3], daily_fixed=main, joint_matched=main[:len(picks)])


def choose(pool: list[dict], hold: int = 5) -> dict[str, list[dict]]:
    """用同日较保守的预估净收益排序，保留同名额规则组。"""
    orders = {}
    keys = ('daily_basic', 'daily_model') if hold == 5 else (f'short{hold}',)
    for key in keys:
        ranked = sorted(pool, key=itemgetter(key), reverse=True)
        orders[key] = [r for r in ranked[:3] if r[key] > THRESHOLD]
    if hold != 5:
        name = keys[0]
        orders[name + "_matched"] = pool[:len(orders[name])]
        return orders
    scores = [min(r["daily_basic"], r["daily_model"]) for r in pool]
    indices = sorted(range(len(pool)), key=scores.__getitem__, reverse=True)
    selected = [i for i in indices[:3] if scores[i] > THRESHOLD]
    orders["consensus"] = [pool[i] for i in selected]
    orders["daily_matched"] = pool[:len(selected)]
    for i, row in enumerate(pool):
        row["consensus"] = i in selected
    return orders


def rolling(days: list[str], pools: dict, outcomes: list[tuple], topics: dict, orders: dict,
            basic_width: int, features: Callable, hold: int = 5) -> tuple[dict, dict]:
    """500 日窗口只在有候选的信号日及最新核验日拟合。"""
    if hold not in (1, 3, 5):
        raise ValueError("未登记的持有期")
    widths = {"daily_basic": basic_width, "daily_model": None} if hold == 5 else {f"short{hold}": None}
    primary = "consensus" if hold == 5 else f"short{hold}"
    samples = sorted(outcomes, key=itemgetter(0))
    exits = [r[0] for r in samples]
    windows, predictions, models = [], [], {}
    with_classifier = "joint" in orders and hold == 5
    direction_scores = []
    if with_classifier:
        widths["direction"] = None
    for i, day in enumerate(days):
        pool = pools.get(day, [])
        if day < "2024-01-01" or (not pool and day != days[-1]):
            continue
        start = days[max(0, i-500)]
        eligible = samples[bisect_left(exits, start):bisect_left(exits, day)]
        window = dict(day=day, first=start, train=len(eligible), test=len(pool), selected=0,
                      last_label=eligible[-1][0] if eligible else None)
        windows.append(window)
        if len(eligible) < 120:
            continue
        matrix = np.array([features(row, topics[day]) for row in pool])
        for key, width in widths.items():
            if key == "direction":
                model = fit_return(eligible, binary=True)
            else:
                model = fit_return([(end, x[:width], y) for end, x, y in eligible])
            if day == days[-1]:
                models[key] = model.model_to_string()
            if pool:
                scores = model.predict(matrix[:, :width], num_threads=2)
                for row, score in zip(pool, scores, strict=True):
                    row[key] = float(score)
        selections = choose(pool, hold)
        if with_classifier:
            selections.update(classify(pool, selections["daily_model"]))
            direction_scores.extend([day, r["code"], r["direction"]] for r in pool)
        for name, selection in selections.items():
            orders[name][day] = selection
        window["selected"] = len(orders[primary][day])
        predictions.extend([day, r["code"], *(r[key] for key in widths if key != "direction")] for r in pool)
    if not windows or len(models) != len(widths) or any(w["last_label"] and w["last_label"] >= w["day"] for w in windows):
        raise ValueError("逐日训练的标签边界或最新样本量不符")
    return dict(**windows[-1], rounds=sum(w["train"] >= 120 for w in windows)), dict(
        windows=windows, predictions=predictions, models=models, direction=direction_scores)
