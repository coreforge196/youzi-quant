"""实验 02。全候选按相同资金规则比较两个持有期与两套特征。"""
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

import lightgbm as lgb
import numpy as np

from youzi_quant.repositories.pullback_history import history
from youzi_quant.services.pullback_model import LABELS, features
from youzi_quant.services.short_portfolio import MissingExitError, available, event, extremes, outcome, replay

EXTRA = ["此前五日涨幅", "此前五日涨停次数", "收盘位置", "市场上涨占比", "市场涨停占比",
         "行业上涨占比", "行业平均涨幅"]
STRATEGIES = ("原排序前三", "量价模型前三", "增强模型前三", "增强模型 ≥55 分", "门槛组同名额原排序")


def predict(rows: list[dict], test: list[dict], before: str, fit: Callable,
            expanded: bool) -> tuple[lgb.Booster, dict, list[float]]:
    """切分由交易日期决定，特征选择和标签过滤均不依赖验证段收益。"""
    source = rows if expanded else [dict(r, x=r["x"][:len(LABELS)]) for r in rows]
    model, info = fit(source, before)
    if info["last_label"] >= before:
        raise ValueError("全候选训练标签跨入验证日")
    x = np.array([r["x"] for r in test], dtype=float)
    values = model.predict(x if expanded else x[:, :len(LABELS)], num_threads=2)
    return model, info, (100*values).tolist()


def evaluate(rows: list[dict], dates: list[str], tape: dict, hold: int, fit: Callable,
             monthly: bool) -> tuple[dict, dict]:
    """逐年或逐月滚动，所有排名在查次日成交条件之前生成。"""
    strategies = STRATEGIES[:3] if hold == 5 else STRATEGIES
    groups = [defaultdict(list) for _ in strategies]
    folds, predictions, journals = [], [], []
    periods = defaultdict(list)
    for d in dates:
        periods[d[:7] if monthly else d[:4]].append(d)
    for period, interval in periods.items():
        test = [r for r in rows if interval[0] <= r["day"] <= interval[-1]]
        if not test:
            continue
        positives = sum(r["win"] == 1 and r["end"] < interval[0] for r in rows)
        if not positives and hold == 5:
            folds.append(dict(period=period, start=interval[0], train=0, positives=0, test=len(test),
                              last_label="", highest=None, passed=None))
            continue
        _, info, base = predict(rows, test, interval[0], fit, False)
        _, check, expanded = predict(rows, test, interval[0], fit, True)
        if info != check:
            raise ValueError("两个模型训练样本不一致")
        by_day = defaultdict(list)
        for r, score, enhanced in zip(test, base, expanded, strict=True):
            by_day[r["day"]].append((r, score, enhanced))
            predictions.append([r["day"], r["code"], score, enhanced])
        passed = 0
        for day, pool in by_day.items():
            original = [item[0] for item in pool[:3]]
            basic = sorted(pool, key=lambda item: -item[1])[:3]
            ranked = sorted(pool, key=lambda item: -item[2])[:3]
            filtered = [item[0] for item in ranked if item[2] >= 55]
            passed += len(filtered)
            orders = (original, [item[0] for item in basic], [item[0] for item in ranked],
                      filtered, original[:len(filtered)])
            for group, picks in zip(groups, orders[:len(groups)], strict=True):
                group[day] = picks
        folds.append(dict(period=period, start=interval[0], **info, test=len(test),
                          passed=passed if hold != 5 else None, positives=positives, highest=max(expanded)))
    results = []
    for stress in (False, True):
        for strategy, group in zip(strategies, groups, strict=True):
            result = replay(group, stress, dates, tape, hold)
            trades = result.pop("trades")
            journals.append(trades)
            result["hits"] = [t for t in trades if t["net"] >= 40]
            results.append(dict(strategy=strategy, stress=stress, **result))
    report = dict(start=dates[0], end=dates[-1], days=len(dates), folds=folds, results=results)
    return report, dict(predictions=predictions, journals=journals)


def latest(rows: list[dict], day: str, fit: Callable) -> tuple[dict, str]:
    """末日评分只使用之前已退出的标签，并独立核验贡献之和。"""
    test = [r for r in rows if r["day"] == day]
    positives = sum(r["win"] == 1 and r["end"] < day for r in rows)
    if not positives:
        return dict(day=day, train=0, last_label="", positives=0, observations=[]), ""
    model, info = fit(rows, day)
    observations = []
    if test:
        x = np.array([r["x"] for r in test], dtype=float)
        scores = model.predict(x, num_threads=2)
        contributions = model.predict(x, pred_contrib=True, num_threads=2)
        if not np.allclose(1/(1+np.exp(-contributions.sum(axis=1))), scores, atol=1e-8, rtol=0):
            raise ValueError("全候选特征贡献不一致")
        for rank, (row, score, values) in enumerate(zip(test, scores, contributions, strict=True), 1):
            top = int(np.argmax(np.abs(values[:-1])))
            observations.append(dict(code=row["code"], rank=rank, score=100*float(score),
                                     price=row["price"], factor=(LABELS+EXTRA)[top],
                                     contribution=float(values[top])))
        observations.sort(key=lambda item: -item["score"])
    return dict(day=day, **info, positives=positives, observations=observations), model.model_to_string()


def distribution(rows: list[dict], dates: list[str], tape: dict) -> list[dict]:
    """独立事件频率与资金组合分开展示，记录所有达标信号以便核对。"""
    index = {d: i for i, d in enumerate(dates)}
    summary = []
    for hold in (1, 3, 5):
        trades = []
        pending = skipped = 0
        missing = []
        for row in rows:
            i = index.get(row["day"])
            if i is None:
                continue
            if i+1 == len(dates):
                pending += 1
                continue
            if not available(tape.get((dates[i+1], row["code"]))):
                skipped += 1
                continue
            try:
                trade = event(dates, i, row["code"], tape, hold)
            except MissingExitError:
                missing.append(dict(code=row["code"], signal=row["day"]))
                continue
            if trade:
                trades.append(trade)
            else:
                pending += 1
        hits = sorted((t for t in trades if t["net"] >= 40), key=lambda t: -t["net"])
        summary.append(dict(hold=hold, skipped=skipped, pending=pending, missing=missing, hits=hits, **extremes(trades)))
    return summary


def compare(root: Path, days: list[str], cutoff: str, fit: Callable) -> tuple[dict, list, dict]:
    """全候选只读重建，保留全部预设组合、模型和逐笔核对证据。"""
    picks, tape = history(root/"ashare_pit.duckdb", days, cutoff)
    index = {d: i for i, d in enumerate(days)}
    historical = [d for d in days if "2024-01-01" <= d <= cutoff]
    recent = [d for d in days if d > cutoff]
    rows = []
    for date, code, price, change, five, amount, mean, *extra in picks:
        x = features(price, change, five, amount, mean) + [
            float(v) if v is not None else float("nan") for v in extra
        ]
        rows.append(dict(day=str(date), code=code, price=price, x=x))
    periods, evidence = [], []
    for hold in (1, 3, 5):
        for r in rows:
            r["end"], r["win"] = outcome(days, index[r["day"]], r["code"], tape, hold, large_gain=hold == 5)
        base, original = evaluate(rows, historical, tape, hold, fit, False)
        added, incremental = evaluate(rows, recent, tape, hold, fit, True) if recent else (None, None)
        current, model = latest(rows, days[-1], fit)
        periods.append(dict(hold=hold, history=base, recent=added, current=current))
        evidence.append(dict(hold=hold, model=model, history=original, recent=incremental))
    events = dict(history=distribution(rows, historical, tape), recent=distribution(rows, recent, tape))
    from account_return import evaluate_account

    account, proof = evaluate_account(rows, days, cutoff, tape, evidence)
    return dict(samples=len(rows), features=LABELS+EXTRA, periods=periods[:2], exploration=periods[2],
                events=events, account=account), evidence, proof
