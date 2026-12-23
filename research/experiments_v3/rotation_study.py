"""实验 06。只读核验日线和已收录题材线索，仅输出信号，模拟盘另行记账。"""
from collections import defaultdict
from pathlib import Path

from account_return import replay_plans
from rolling_rotation import FORWARD_AFTER
from strategy_selection import BOUNDARY, evaluate, forecast
from youzi_quant.services.model_strategies import PLANS, SHORT_PLANS
from youzi_quant.services.technicals import indicators
from technical_training import compare
from rotation_model import FACTORS, train
from youzi_quant.repositories import rotation_history as source
from youzi_quant.services import rotation
from youzi_quant.services.daily_target import strong_weeks
from youzi_quant.services.short_portfolio import AccountRules, CASH

def study(root: Path, days: list[str], cutoff: str) -> tuple[dict, dict]:
    """先冻结各组逐日候选，再单独读取执行价格。"""
    dates = [day for day in days if day >= "2024-01-01"]
    articles = source.articles(root, dates[-1]+"T15:00:00.000000+08:00")
    earliest = min((a["first_seen"][:10] for a in articles), default="9999")
    pools = defaultdict(list)
    orders = {key: {} for _, key, _ in PLANS}
    orders.update({key: {} for _, key, _ in SHORT_PLANS})
    coverage = []
    with source.source(root, days, cutoff) as db:
        topics = rotation.rotation(source.sectors(db))
        market = strong_weeks(dates, source.index_changes(db, root, dates), topics)
        for entry in source.setups(db):
            candidate = rotation.shape(entry)
            if candidate:
                pools[candidate["day"]].append(candidate)
        full_days = source.historical_days(db) + days
        for day in full_days:
            count, news = rotation.news_at(day, articles) if day >= earliest else (0, {})
            if count:
                coverage.append(day)
            ranking = topics.get(day, [])
            for topic in ranking:
                topic["evidence"] = news.get(topic["name"])
            shapes, strong, leaders = rotation.rank_day(pools[day], ranking, news)
            pools[day] = shapes
            if day < dates[0]:
                continue
            orders["shape"][day] = shapes[:3]
            orders["shape_fixed"][day] = shapes[:3]
            orders["leaders_fixed"][day] = leaders
            orders["strong"][day] = strong[:3]
            orders["leaders"][day] = leaders
            orders["news"][day] = [r for r in leaders if r["confirmed"]]
        keys = {(d, r["code"]) for d, entries in pools.items() for r in entries}
        tape = source.quotes_for(db, keys)
        lookup = {(d, item["code"]): item for d, group in pools.items() for item in group}
        for signal, code, bars in source.technical_bars(db):
            lookup[str(signal), code]["indicators"] = indicators(bars)
    folds, daily, model_proof = train(days, pools, tape, topics, orders)
    technical, model_proof["technical"] = compare(full_days, pools, tape, topics, orders, folds)
    model_proof["expiry"] = forecast(days, pools, tape, topics, orders)
    plans = [(name, orders[key], AccountRules(limit=103, dynamic=dynamic), 5)
             for name, key, dynamic in PLANS]
    plans.extend((name, orders[key], AccountRules(limit=103, dynamic=True), hold)
                 for name, key, hold in SHORT_PLANS)
    results, journals = replay_plans(plans, dates, cutoff, tape, forward_after=FORWARD_AFTER,
                                      select_before=BOUNDARY, market=market)
    selection = evaluate(results, journals, orders, dates)
    selection["window"] = model_proof["expiry"]["windows"][-1]
    for group, trades in zip(results, journals, strict=True):
        group["exit_rows"] = list(reversed(trades[-50:]))
        if any(t.get("trigger") and t["trigger"] >= t["exit"] for t in trades):
            raise ValueError("动态退出发生在信号日或之前")
    report = dict(market=market, selection=selection, technical=technical, days=dates, capital=CASH, results=results, coverage=len(coverage), daily=daily, folds=folds, features=FACTORS,
                  first=coverage[0] if coverage else None, topics=ranking, candidates=shapes,
                  total=sum(len(pools[d]) for d in dates), leaders=sum(map(len, orders["leaders"].values())),
                  confirmed=sum(map(len, orders["news"].values())))
    proof = dict(**model_proof, journals=journals, orders={name: {day:[r["code"] for r in rows] for day,rows in group.items()}
                                           for name, group in orders.items()})
    return report, proof
