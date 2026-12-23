"""锁定两个五日模型，在较早年份独立检查跨时期表现。"""
from bisect import bisect_left
from collections import defaultdict
import csv
import json
from operator import itemgetter

import numpy as np

from account_return import THRESHOLD, fit_return, summarize
from rotation_model import factors, labels, RULES
from youzi_quant.config import BASELINE, DATA
from youzi_quant.repositories import rotation_history as source
from youzi_quant.services import rotation
from youzi_quant.services.model_strategies import STRATEGIES
from youzi_quant.services.short_portfolio import AccountRules, replay

FIXED = AccountRules(limit=103)


def orders_for(days: list[str], pools: dict, topics: dict, samples: list[tuple]) -> tuple[dict, int]:
    """较早年份不够 120 条退出标签时保持空仓。"""
    samples = sorted(samples, key=itemgetter(0))
    exits = [s[0] for s in samples]
    orders = {}
    skipped = 0
    for i, day in enumerate(days):
        if day < "2017-01-01" or not pools[day]:
            continue
        known = samples[bisect_left(exits, days[max(0, i-500)]):bisect_left(exits, day)]
        if len(known) < 120:
            skipped += 1
            continue
        model = fit_return(known)
        scores = model.predict(np.asarray([factors(r, topics[day]) for r in pools[day]]), num_threads=2)
        ranked = sorted(zip(scores, pools[day], strict=True), key=itemgetter(0), reverse=True)
        orders[day] = [r for score, r in ranked[:3] if score > THRESHOLD]
    return orders, skipped


def study() -> list[dict]:
    """截断在 2023 年末，跨期未平仓仅估值。"""
    with (BASELINE / "inputs/calendar.csv").open(encoding="utf-8-sig") as f:
        days = [row["d"] for row in csv.DictReader(f) if row["d"] < "2024-01-01"]
    pools = defaultdict(list)
    with source.source(DATA, days, days[-1]) as db:
        topics = rotation.rotation(source.sectors(db))
        days = source.historical_days(db) + days
        for entry in source.setups(db):
            candidate = rotation.shape(entry)
            if candidate:
                pools[candidate["day"]].append(candidate)
        for day in days:
            pools[day], _, _ = rotation.rank_day(pools[day], topics.get(day, []), {})
        tape = source.quotes_for(db, {(d, r["code"]) for d in days for r in pools[d]})
    dates = [d for d in days if d >= "2017-01-01"]
    results = []
    for key, rules in (("daily_fixed", RULES), ("expiry", FIXED)):
        samples = labels(days, pools, tape, topics, rules=rules)
        orders, skipped = orders_for(days, pools, topics, samples)
        for stress in (False, True):
            data = replay(orders, stress, dates, tape, 5, account=FIXED)
            summary = summarize(data["ledger"], data["trades"])
            results.append(dict(strategy=STRATEGIES[key][0], stress=stress, skipped_days=skipped,
                                days=len(dates), remaining=data["remaining"], **summary))
    return results


if __name__ == "__main__":
    output = json.dumps(study(), ensure_ascii=False, allow_nan=False, indent=2)
    (DATA/"early-check.json").write_text(output, encoding="utf8")
    print(output)
