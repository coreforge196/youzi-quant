"""实验 04。按可核验净收益训练，跨快照用同一资金账本检验。"""
from collections import defaultdict
from datetime import date

import lightgbm as lgb
import numpy as np

from youzi_quant.services.weekly_performance import monthly_performance, period_goals, weekly_performance
from youzi_quant.services.daily_target import measure
from youzi_quant.services.short_portfolio import (
    AccountRules, CASH, MissingExitError, event, replay, statistics,
)

THRESHOLD = 0.5
PLANS = (
    ("收益筛选＋限价", "filtered", AccountRules()),
    ("收益筛选不限价", "filtered", AccountRules(limit=None)),
    ("低开 3% 限价", "filtered", AccountRules(limit=97)),
    ("单股三分之一", "filtered", AccountRules(divisor=3)),
    ("弱势次日早退", "filtered", AccountRules(early_exit=True)),
    ("同名额原排序", "matched", AccountRules()),
    ("原排序前三", "original", AccountRules(limit=None)),
    ("全程现金", "cash", AccountRules()),
)


def fit_return(train: list[tuple], *, binary: bool = False) -> lgb.Booster:
    """回调与启动前实验共用固定回归参数。"""
    dataset = lgb.Dataset(np.array([x for _, x, _ in train]), label=[int(y > 0) if binary else y for _, _, y in train])
    return lgb.train(dict(objective="binary" if binary else "regression", verbosity=-1, learning_rate=.035,
                          num_leaves=7, min_data_in_leaf=60, lambda_l2=8, seed=42,
                          deterministic=True, force_col_wise=True, num_threads=2),
                     dataset, num_boost_round=65)


def forecast(rows: list[dict], days: list[str], tape: dict) -> tuple[dict, list, list, str]:
    """每季只训练一次，训练标签严格早于季度起点，预测不检查未来能否买入。"""
    index = {d: i for i, d in enumerate(days)}
    periods = defaultdict(list)
    labels = []
    for row in rows:
        day = row["day"]
        if day >= "2024-01-01":
            stamp = date.fromisoformat(day)
            periods[f"{stamp.year}-{1+3*((stamp.month-1)//3):02d}-01"].append(row)
        try:
            trade = event(days, index[day], row["code"], tape, 1)
        except MissingExitError:
            continue
        if trade:
            labels.append((trade["exit"], row["x"], trade["net"]))
    orders = {name: {} for name in ("filtered", "matched", "original", "cash")}
    predictions, folds = [], []
    last_model = ""
    for start, test in periods.items():
        train = [(end, x, y) for end, x, y in labels if end < start]
        if len(train) < 120:
            raise ValueError("净收益模型训练样本不足")
        model = fit_return(train)
        last_model = model.model_to_string()
        scores = model.predict(np.array([r["x"] for r in test]), num_threads=2)
        pool = defaultdict(list)
        for row, score in zip(test, scores, strict=True):
            prediction = float(score)
            pool[row["day"]].append((row, prediction))
            predictions.append([row["day"], row["code"], prediction])
        passed = 0
        for day, candidates in pool.items():
            ranked = sorted(candidates, key=lambda pair: -pair[1])
            picks = [r for r, score in ranked[:3] if score > THRESHOLD]
            original = [r for r, _ in candidates[:3]]
            orders["filtered"][day] = picks
            orders["matched"][day] = original[:len(picks)]
            orders["original"][day] = original
            passed += len(picks)
        folds.append(dict(start=start, last_label=max(t[0] for t in train), train=len(train),
                          tested=len(test), passed=passed))
    return orders, predictions, folds, last_model


def summarize(ledger: list[dict], trades: list[dict]) -> dict:
    """分段收益按上个交易日净值计算，跨段持仓不重置。"""
    closed = [t for t in trades if ledger[0]["day"] <= t["exit"] <= ledger[-1]["day"]]
    metrics = statistics(ledger, closed)
    start = ledger[0]["before"]
    end = ledger[-1]["nav"]
    return dict(start=ledger[0]["day"], end=ledger[-1]["day"], opening=start, balance=end,
                profit=end-start, total=metrics["total"], drawdown=metrics["drawdown"],
                win=metrics["win"], closed=len(closed))


def earlier_orders(rows: list[dict], evidence: list[dict]) -> dict:
    """复用已按预测时点生成的分数，不重新挑选持有天数或准入门槛。"""
    lookup = {(r["day"], r["code"]): r for r in rows}
    plans = {}
    for proof in evidence:
        by_day = defaultdict(list)
        for interval in (proof["history"], proof["recent"]):
            if interval:
                for day, code, _, score in interval["predictions"]:
                    by_day[day].append((score, lookup[day, code]))
        plans[proof["hold"]] = {
            d: [r for _, r in sorted(pool, key=lambda pair: -pair[0])[:3]]
            for d, pool in by_day.items()
        }
    return plans


def replay_plans(plans: list, dates: list[str], cutoff: str, tape: dict, *,
                 forward_after: str | None = None, select_before: str | None = None,
                 market: dict | None = None) -> tuple[list, list]:
    """各研究方案共享连续现金账本、压力费用和冻结边界。"""
    results, journals = [], []
    for stress in (False, True):
        for name, picks, rules, hold in plans:
            data = replay(picks, stress, dates, tape, hold, account=rules)
            ledger = data.pop("ledger")
            trades = data.pop("trades")
            journals.append(trades)
            yearly = [summarize([d for d in ledger if d["day"].startswith(year)], trades)
                      for year in sorted({d[:4] for d in dates})]
            first = [d for d in ledger if d["day"] <= cutoff]
            added = [d for d in ledger if d["day"] > cutoff]
            overall = summarize(ledger, trades)
            data["weekly"] = weekly_performance(ledger)
            data["monthly"] = monthly_performance(ledger)
            data["goals"] = period_goals(data["weekly"], data["monthly"])
            if market is not None:
                data["daily_target"] = measure(ledger, market)
            if select_before:
                data["selection_period"] = summarize([d for d in ledger if d["day"] < select_before], trades)
            if forward_after:
                forward = [row for row in ledger if row["day"] > forward_after]
                data["forward"] = summarize(forward, trades) if forward else None
            if rules.dynamic:
                data["exits"] = {reason: sum(t["reason"] == reason for t in trades)
                                 for reason in ("止损", "跟踪止盈", "到期")}
            annual = 100*((overall["balance"]/CASH)**(242/len(dates))-1) if len(dates)>=242 else None
            results.append(dict(strategy=name, stress=stress, **data, **overall, annual=annual,
                                yearly=yearly, history=summarize(first, trades),
                                recent=summarize(added, trades) if added else None,
                                curve=[round(d["nav"], 2) for d in ledger],
                                worst=min(trades, key=lambda t: t["profit"], default=None),
                                early=sum(t["at_open"] for t in trades)))
    return results, journals


def evaluate_account(rows: list[dict], days: list[str], cutoff: str, tape: dict,
                     evidence: list[dict]) -> tuple[dict, dict]:
    """所有方案均使用同一份预测，留存交易明细和训练边界。"""
    orders, predictions, folds, model = forecast(rows, days, tape)
    dates = [d for d in days if d >= "2024-01-01"]
    plans = [(name, orders[key], rules, 1) for name, key, rules in PLANS]
    for hold, ranked in earlier_orders(rows, evidence).items():
        plans.append((f"增强前三 · 第{hold}日", ranked, AccountRules(limit=None, divisor=3), hold))
    results, journals = replay_plans(plans, dates, cutoff, tape)
    report = dict(capital=CASH, days=dates, threshold=THRESHOLD, folds=folds, results=results)
    return report, dict(predictions=predictions, journals=journals, model=model)
