"""实验 13。首板收盘与回踩再转强的独立账户对照。"""
from collections import defaultdict
import csv
from datetime import date
import json
from pathlib import Path

import duckdb
import numpy as np

from account_return import THRESHOLD, fit_return, summarize
from board_month import find_boards
from rotation_model import labels
from youzi_quant.config import BASELINE, DATA
from youzi_quant.repositories import rotation_history as source
from youzi_quant.repositories.increment import Increment
from youzi_quant.services import rotation
from youzi_quant.services.short_portfolio import AccountRules, replay
from youzi_quant.services.technicals import indicators

RULES = AccountRules(limit=103)
GROUPS = dict(direct="首板直接", rebound="回踩再强", model="回踩净收益模型",
              joint="回踩收益与方向联合", matched="净收益同名额原序")


def candidates(db: duckdb.DuckDBPyConnection) -> tuple[dict, dict]:
    """直接组和回踩组分开取样，防止按未来两天行情反选首板。"""
    find_boards(db)
    db.execute("""
        CREATE TEMP TABLE first_board AS
        SELECT * FROM boards WHERE height=1 AND p BETWEEN 2 AND 10 AND amt>=1e8
    """)
    direct, pools = defaultdict(list), defaultdict(list)
    for day, code, price in db.execute("""
        SELECT d,c,p FROM first_board JOIN sessions_v2 USING(k) ORDER BY d,amt DESC,c
    """).fetchall():
        direct[str(day)].append(dict(day=str(day), code=code, price=price))
    rows = db.execute("""
        SELECT t.d,t.c,t.p,t.sector,b.amt/1e8,r.amt/b.amt,t.amt/r.amt,
               100*(r.p/b.p-1),100*(t.p/r.p-1),100*(t.p/b.p-1),
               100*(t.h/t.l-1),100*(t.p/t.o-1)
        FROM first_board b
        JOIN universe r ON r.c=b.c AND r.k=b.k+1
        JOIN universe t ON t.c=b.c AND t.k=b.k+2
        WHERE r.ok AND t.ok AND r.prev=round(100*b.p) AND t.prev=r.cents
            AND r.p<b.p AND t.p>r.p AND t.cents BETWEEN 200 AND 1000
            AND 100*t.cents BETWEEN 95*r.prev AND 103*r.prev
            AND t.o>0 AND t.l>0 AND t.h>=t.p
        ORDER BY t.d,t.amt DESC,t.c
    """).fetchall()
    for day, code, price, sector, *features in rows:
        pools[str(day)].append(dict(day=str(day), code=code, price=price, sector=sector,
                                    features=features))
    return direct, pools


def features(row: dict, topics: list[dict]) -> list[float]:
    """指标或题材缺失时保留空值，禁止事后补齐。"""
    ta = row["indicators"]
    tech = [ta["k"], ta["d"], ta["j"], ta["j_delta"], 100*ta["macd"]/row["price"],
            100*ta["macd_delta"]/row["price"]] if ta else [np.nan]*6
    sector = next((v for v in topics if v["name"] in rotation.mapped_topics(row["sector"])), {})
    market = topics[0] if topics else {}
    return [row["price"], *row["features"], *tech, market.get("breadth", np.nan),
            market.get("market", np.nan), sector.get("excess", np.nan), sector.get("share", np.nan)]


def select(pool: list[dict]) -> dict:
    """同名额对照不借用模型排序。"""
    ranked = sorted((r for r in pool if r["score"] > THRESHOLD), key=lambda r: -r["score"])
    return dict(model=ranked[:3], joint=[r for r in ranked if r["direction"] > .5][:3],
                matched=pool[:min(3,len(ranked))])


def forecast(days: list[str], pools: dict, tape: dict, topics: dict, orders: dict, *,
             vector=features) -> list[dict]:
    """逐季度按已实现标签训练，训练不足的季度不发模型信号。"""
    samples = labels(days, pools, tape, topics, vector=vector, rules=RULES)
    quarters = defaultdict(list)
    for day in days:
        if day >= "2017-01-01":
            d = date.fromisoformat(day)
            quarters[d.replace(day=1, month=1+(d.month-1)//3*3).isoformat()].append(day)
    folds = []
    for start, interval in quarters.items():
        known = [r for r in samples if r[0] < start]
        rows = [r for day in interval for r in pools[day]]
        folds.append(dict(start=start, train=len(known), test=len(rows),
                          last_label=max((r[0] for r in known), default=None)))
        if len(known) < 120 or not rows:
            continue
        matrix = np.asarray([vector(r, topics[r["day"]]) for r in rows])
        for name in ("score", "direction"):
            model = fit_return(known, binary=name=="direction")
            for row, score in zip(rows, model.predict(matrix, num_threads=2), strict=True):
                row[name] = float(score)
        for day in interval:
            for name, picks in select(pools[day]).items():
                orders[name][day] = picks
    return folds


def study(root: Path, days: list[str], cutoff: str) -> dict:
    """行情与两个账户时段均独立于已登记的历史优选。"""
    with source.source(root, days, cutoff) as db:
        dates = source.historical_days(db) + days
        topics = rotation.rotation(source.sectors(db))
        direct, pools = candidates(db)
        lookup = {(day,r["code"]):r for day, group in pools.items() for r in group}
        keys = {(d,r["code"]) for d, group in direct.items() if d >= "2017-01-01" for r in group[:3]}
        tape = source.quotes_for(db, keys | set(lookup))
        for day, code, bars in source.technical_bars(db):
            row = lookup.get((str(day),code))
            if row is not None:
                row["indicators"] = indicators(bars)
    orders = {key:{} for key in GROUPS}
    orders["direct"] = {day:group[:3] for day, group in direct.items()}
    orders["rebound"] = {day:group[:3] for day, group in pools.items()}
    folds = forecast(dates, pools, tape, topics, orders)
    results = []
    for first, end in (("2017","2024"), ("2024","9999")):
        period = [day for day in dates if first <= day < end]
        for stress in (False,True):
            for key, name in GROUPS.items():
                run = replay(orders[key],stress,period,tape,5,account=RULES)
                stats = summarize(run["ledger"],run["trades"])
                annual = 100*((stats["balance"]/stats["opening"])**(242/len(period))-1)
                results.append(dict(strategy=name, stress=stress, annual=annual, **stats,
                                    remaining=run["remaining"], fees=run["fees"]))
    return dict(start=dates[0], end=dates[-1], total=len(lookup), folds=folds, results=results)


if __name__ == "__main__":
    with (BASELINE/"inputs/calendar.csv").open(encoding="utf-8-sig") as file:
        calendar = [r["d"] for r in csv.DictReader(file)]
    last = calendar[-1]
    calendar.extend(Increment(DATA/"ashare_pit.duckdb").verified_days(last))
    report = study(DATA, calendar, last)
    path = DATA/"rebound.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf8")
    tmp.replace(path)
    print(report["total"], report["folds"][-1])
    for row in report["results"]:
        print(row["start"],row["strategy"],int(row["stress"]),row["closed"],
              *(round(row[k],2) for k in ("total","win","drawdown","annual")))
