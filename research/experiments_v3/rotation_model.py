"""实验 07。启动形态与市场、题材因子的分季对照。"""
from collections import defaultdict
from datetime import date

import numpy as np

from rolling_rotation import rolling
from account_return import THRESHOLD, fit_return
from youzi_quant.services.rotation import mapped_topics
from youzi_quant.services.short_portfolio import AccountRules, MissingExitError, replay, sellable

BASIC = ["收盘价", "当日涨幅", "前五日均额", "缩量比", "距压力", "整理区间", "二十日波动"]
FACTORS = BASIC + ["市场上涨占比", "主板均涨幅", "题材相对强度", "题材上涨占比", "题材排名改善",
                   "强势题材", "候选领先分"]
RULES = AccountRules(limit=103, dynamic=True)


def factors(row: dict, topics: list[dict]) -> list[float]:
    """缺失的题材和名次变化保持缺失。"""
    topic = next((t for t in topics if t["name"] in mapped_topics(row["sector"])), {})
    market = topics[0] if topics else {}
    movement = topic["prior"]-topic["rank"] if topic.get("prior") else None
    x = [row["price"], row["change"], row["amount"], row["ratio"], row["distance"],
         100*(row["pressure"]/row["support"]-1), row["swing"], market.get("breadth"),
         market.get("market"), topic.get("excess"), topic.get("share"), movement,
         topic.get("strong"), row["score"]]
    return [float(v) if v is not None else np.nan for v in x]


def labels(days: list[str], pools: dict, tape: dict, topics: dict, hold: int = 5, *,
           vector=factors, rules: AccountRules = RULES) -> list[tuple]:
    """单独回放每个候选，实际退出前不生成标签。"""
    result = []
    for i, day in enumerate(days):
        for item in pools.get(day, []):
            # 报价覆盖到计划退出日的可卖收盘。缺价时只保留可确认的成交。
            end = min(i+hold+2, len(days))
            while end < len(days):
                due = tape.get((days[end-1], item["code"]))
                if not due or sellable(due):
                    break
                end += 1
            try:
                sample = replay({day: [item]}, False, days[i:end], tape, hold, account=rules)
            except MissingExitError:
                continue
            if sample["trades"]:
                trade = sample["trades"][0]
                result.append((trade["exit"], vector(item, topics[day]), trade["net"]))
    return result


def train(days: list[str], pools: dict, tape: dict, topics: dict, orders: dict) -> tuple[list, dict, dict]:
    """在各季首日锁定模型，原序对照只使用模型当日名额。"""
    outcomes = labels(days, pools, tape, topics)
    periods = defaultdict(list)
    for day in days:
        if day >= "2024-01-01":
            d = date.fromisoformat(day)
            periods[date(d.year, (d.month-1)//3*3+1, 1).isoformat()].append(day)
    folds, predictions, models = [], [], {}
    for start, interval in periods.items():
        known = [r for r in outcomes if r[0] < start]
        test = [r for day in interval for r in pools[day]]
        fold = dict(start=start, train=len(known), last_label=max((r[0] for r in known), default=None),
                    test=len(test), selected=0)
        folds.append(fold)
        if len(known) < 120 or not test:
            continue
        matrix = np.array([factors(r, topics[r["day"]]) for r in test])
        for key, width in (("basic", len(BASIC)), ("model", len(FACTORS))):
            model = fit_return([(end, x[:width], y) for end, x, y in known])
            models[key] = model.model_to_string()
            scores = model.predict(matrix[:, :width], num_threads=2)
            for row, score in zip(test, scores, strict=True):
                row[key] = float(score)
            if key == "model" and interval[-1] == days[-1] and pools[days[-1]]:
                current = pools[days[-1]]
                contrib = model.predict(matrix[-len(current):], pred_contrib=True, num_threads=2)
                for row, values in zip(current, contrib, strict=True):
                    if not np.isclose(values.sum(), row[key], rtol=0, atol=1e-8):
                        raise ValueError("启动模型解释校验失败")
                    top = int(np.argmax(np.abs(values[:-1])))
                    row.update(factor=FACTORS[top], contribution=float(values[top]))
        for day in interval:
            pool = pools[day]
            for key in ("basic", "model"):
                ranked = sorted(pool, key=lambda r: -r[key])
                orders[key][day] = [r for r in ranked[:3] if r[key] > THRESHOLD]
            limit = len(orders["model"][day])
            fold["selected"] += limit
            orders["matched"][day] = pool[:limit]
            for row in pool:
                row["selected"] = row in orders["model"][day]
                predictions.append([day, row["code"], row["basic"], row["model"]])
    daily, proof = rolling(days, pools, outcomes, topics, orders, len(BASIC), factors)
    short = {}
    daily["horizons"] = []
    for hold in (3, 1):
        realized = labels(days, pools, tape, topics, hold)
        window, evidence = rolling(days, pools, realized, topics, orders, len(BASIC), factors, hold)
        daily["horizons"].append(dict(hold=hold, **window))
        short[str(hold)] = evidence
    return folds, daily, dict(models=models, predictions=predictions, daily=proof, short=short)
