"""实验 12。对齐五日训练目标，冻结跨年选择与复核。"""
from bisect import bisect_left
from operator import itemgetter

import numpy as np

from account_return import THRESHOLD, fit_return
from rotation_model import labels
from technical_training import BASE, expanded
from youzi_quant.services.model_strategies import STRATEGIES
from youzi_quant.services.short_portfolio import AccountRules

BOUNDARY = "2026-01-01"


def select_orders(pool: list[dict], main: list[dict], topics: list[dict]) -> dict:
    """按相同预估门槛选股，过滤组只减少主对照委托。"""
    for row in pool:
        row["blend"] = (row["expiry"] + row["expiry_ta"]) / 2
    result = {}
    for key in ("expiry", "expiry_ta", "blend"):
        ranked = sorted(pool, key=itemgetter(key), reverse=True)
        result[key] = [row for row in ranked[:3] if row[key] > THRESHOLD]
    result["blend_matched"] = pool[:len(result["blend"])]
    result["confirmed_macd"] = [row for row in main if row["long_macd"] >= 0]
    result["breadth"] = main if topics and topics[0]["breadth"] >= 25 else []
    return result


def forecast(days: list[str], pools: dict, tape: dict, topics: dict, orders: dict) -> dict:
    """标签、委托和模拟盘共用固定五日退出，窗口右端严格排除当日。"""
    samples = labels(days, pools, tape, topics, vector=expanded, rules=AccountRules(limit=103))
    samples.sort(key=itemgetter(0))
    exits = [sample[0] for sample in samples]
    windows, predictions, models = [], [], {}
    for i, day in enumerate(days):
        pool = pools[day]
        if day < "2024-01-01" or (not pool and day != days[-1]):
            continue
        start = days[max(0, i-500)]
        train = samples[bisect_left(exits, start):bisect_left(exits, day)]
        if len(train) < 120 or train[-1][0] >= day:
            raise ValueError("五日固定退出训练窗口异常")
        windows.append(dict(day=day, first=start, train=len(train), last_label=train[-1][0], test=len(pool)))
        matrix = np.asarray([expanded(row, topics[day]) for row in pool])
        for key, width in (("expiry", len(BASE)), ("expiry_ta", None)):
            model = fit_return([(end, x[:width], y) for end, x, y in train])
            if day == days[-1]:
                models[key] = model.model_to_string()
            if pool:
                scores = model.predict(matrix[:, :width], num_threads=2)
                for row, score in zip(pool, scores, strict=True):
                    row[key] = float(score)
        groups = select_orders(pool, orders["daily_fixed"][day], topics[day])
        for key, rows in groups.items():
            orders[key][day] = rows
        predictions.extend([day, r["code"], r["expiry"], r["expiry_ta"]] for r in pool)
    return dict(windows=windows, predictions=predictions, models=models)


def rank(rows: list[dict]) -> list[dict]:
    """收益和胜率各占一票。并列使用同一名次，缺少合格组时不强选。"""
    eligible = []
    for row in rows:
        if "matched" in row["key"]:
            continue
        a, b = row["normal"], row["stress"]
        if all(r["closed"] >= 60 and r["total"] > 0 and r["drawdown"] >= -12 for r in (a,b)) and b["without_best"] > 0:
            eligible.append(row)
    for row in eligible:
        row["points"] = 2 + sum(other["stress"][metric] > row["stress"][metric]
                                for metric in ("total", "win") for other in eligible)
    return sorted(eligible, key=lambda r: (r["points"], -r["stress"]["drawdown"], -r["stress"]["total"], r["key"]))


def evaluate(results: list[dict], journals: list[list], orders: dict, dates: list[str]) -> dict:
    """按预先登记的选择期冻结一组，后续年度独立展示。"""
    rows = {name: dict(key=key, strategy=name) for key, (name, _, _) in STRATEGIES.items()}
    stop = bisect_left(dates, BOUNDARY)
    if not stop:
        raise ValueError("缺少选择期")
    for result, trades in zip(results, journals, strict=True):
        group = rows[result["strategy"]]
        period = result.pop("selection_period")
        best = max((t["profit"] for t in trades if t["exit"] < BOUNDARY), default=0.)
        period["without_best"] = period["profit"] - max(0., best)
        group["stress" if result["stress"] else "normal"] = period
    selected = rank(list(rows.values()))
    focus = selected[0] if selected else None
    picks = orders[focus["key"]].get(dates[-1], []) if focus else []
    return dict(start=dates[0], end=dates[stop-1], eligible=len(selected), focus=focus,
                audit=list(rows.values()), picks=[r["code"] for r in picks])
