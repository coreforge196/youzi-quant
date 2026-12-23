"""独立检验首板、二板、三板之后 20 日的价格上限和可兑现净收益。"""
from collections import defaultdict
import csv
from dataclasses import dataclass, field
from itertools import groupby
import json
from operator import itemgetter
from pathlib import Path
from typing import Iterator

import duckdb

from youzi_quant.config import BASELINE, DATA
from youzi_quant.repositories import rotation_history
from youzi_quant.repositories.increment import Increment
from youzi_quant.services.short_portfolio import CASH, order_size, sellable, statistics

HORIZON = 20
BUY = .0008
SELL = .0013


def find_boards(db: duckdb.DuckDBPyConnection) -> None:
    """先定位连续板的起点，最后才按信号日收盘价筛选。"""
    db.execute("""
        CREATE TEMP TABLE boards AS
        WITH hits AS (
            SELECT k, c, p, amt, k-row_number() OVER (PARTITION BY c ORDER BY k) AS run_id
            FROM universe WHERE ok AND cents=(prev*11+5)//10
        ), numbered AS (
            SELECT *, row_number() OVER (PARTITION BY c,run_id ORDER BY k) AS height
            FROM hits
        )
        SELECT n.c,n.k,n.p,n.amt,n.height
        FROM numbered n JOIN universe u ON n.c=u.c AND u.k=n.k-n.height
        WHERE n.height<=3 AND n.p BETWEEN 1 AND 15
          AND u.ok AND u.cents<>(u.prev*11+5)//10
    """)


def quotes(db: duckdb.DuckDBPyConnection) -> Iterator[tuple]:
    """分批迭代信号后的交易日，至少取到到期后的第一个可卖收盘，缺日不跳过。"""
    cursor = db.execute("""
        WITH schedule AS (
            SELECT c,k,min(k) FILTER (WHERE tr=1 AND amt>0 AND p>0 AND pc>0
                 AND cents>(prev*(CASE WHEN st=0 THEN 90 ELSE 95 END)+50)//100)
                 OVER (PARTITION BY c ORDER BY k RANGE BETWEEN 20 FOLLOWING
                 AND UNBOUNDED FOLLOWING) AS last_k
            FROM universe WHERE c IN (SELECT c FROM boards)
        ), needed AS (
            SELECT k AS signal,c,height,p AS price,amt AS turnover,
                   unnest(range(k+1,coalesce(last_k,(SELECT max(k) FROM sessions_v2))+1)) AS k
            FROM schedule JOIN boards USING(c,k)
        )
        SELECT signal,c,height,price,turnover,o,p,pc,tr,st,amt,h
        FROM needed LEFT JOIN universe USING(c,k)
        ORDER BY signal,c,k
    """)
    while rows := cursor.fetchmany(8192):
        yield from rows


@dataclass
class Event:
    """净清算路径按每股计，开仓当日下标为零。"""
    code: str
    price: float
    amount: float
    state: str = "pending"
    paid: float = 0.
    path: list[float] = field(default_factory=list)
    touched: bool = False

    @property
    def net(self) -> float:
        """单笔已退出净涨幅，以百分数表示。"""
        return 100 * (self.path[-1] / self.paid - 1)


def evaluate(code: str, price: float, amount: float, bars: Iterator[tuple]) -> Event:
    """严格按交易日处理，持仓未能估值时保留已知部分，禁止按最后已知价卖出。"""
    event = Event(code, price, amount)
    value = 0.
    for n, bar in enumerate(bars, 1):
        opening, close, prev, trading, risk, turnover, high = bar
        if trading is None or risk is None:
            event.state = "missing"
            break
        if n == 1 and (not trading or risk):
            event.state = "blocked"
            break
        if not trading:
            event.path.append(event.path[-1])
            continue
        if any(v is None or v <= 0 for v in (opening, close, prev, turnover, high)):
            event.state = "missing"
            break
        if n == 1:
            reference = round(price * 100)
            low = (reference * 9 + 5) // 10
            cap = (reference * 11 + 5) // 10
            if (round(prev * 100) != reference or not 1 <= opening <= 15
                    or not low < round(opening * 100) < cap):
                event.state = "blocked"
                break
            opening_price = opening
            event.paid = opening * (1 + BUY)
            scale = 1.
        else:
            scale = value / prev
        if n <= HORIZON and scale * high >= 2 * opening_price - 1e-10:
            event.touched = True
        value = scale * close
        event.path.append(value * (1 - SELL))
        if n >= HORIZON and sellable(bar[:6]):
            event.state = "closed"
            break
    return event


def account(orders: dict[int, list[Event]], first: int, last: int) -> dict:
    """按前日收盘可用仓位和资金排单，次日未成交不递补。"""
    cash = nav = CASH
    ledger, trades = [], []
    positions: dict[str, tuple[Event, int, int]] = {}
    for day in range(first, last + 1):
        ranked = sorted((e for e in orders.get(day-1, []) if e.code not in positions),
                        key=lambda e: (-e.amount, e.code))
        reserved = cash
        for event in ranked[:3-len(positions)]:
            shares = order_size(nav, reserved, 6, event.price, BUY)
            reserved -= shares * 1.1 * event.price * (1+BUY)
            if not shares or not event.paid:
                continue
            cash -= shares * event.paid
            positions[event.code] = event, day, shares
        equity = cash
        for code, (event, entry, shares) in list(positions.items()):
            offset = day-entry
            if offset >= len(event.path):
                raise ValueError(f"{code} 持仓缺少第 {day} 个交易日估值，账户回放中止")
            proceeds = shares * event.path[offset]
            equity += proceeds
            if offset == len(event.path)-1 and event.state == "closed":
                cash += proceeds
                trades.append(dict(profit=proceeds-shares*event.paid, net=event.net))
                del positions[code]
        if cash < 0 or equity <= 0:
            raise ValueError("账户现金或净值异常")
        ledger.append(dict(before=nav, nav=equity))
        nav = equity
    stats = statistics(ledger, trades)
    return dict(total=stats["total"], win=stats["win"], drawdown=stats["drawdown"],
                annual=100*((nav/CASH)**(242/len(ledger))-1) if len(ledger)>=242 else None,
                closed=len(trades), remaining=len(positions), balance=nav)


def study(root: Path, days: list[str], cutoff: str) -> dict:
    """用主板历史库与连续核验的增量日历生成独立报告。"""
    levels = (1, 2, 3)
    orders = {level: defaultdict(list) for level in levels}
    groups = {level: dict(level=level, signals=0, pending=0, missing=0, blocked=0,
                          closed=0, touched=0, doubled=0, delayed=0, wins=0, lost20=0,
                          worst=None, profits=0.) for level in levels}
    with rotation_history.source(root, days, cutoff) as db:
        dates = rotation_history.historical_days(db) + days
        first = next(i for i, day in enumerate(dates, 1) if day >= "2024-01-01")
        last = len(dates)
        find_boards(db)
        counts = db.execute("""
            SELECT height,count(*),count(*) FILTER (WHERE k=?) FROM boards GROUP BY height
        """, [last]).fetchall()
        for level, total, pending in counts:
            groups[level].update(signals=total, pending=pending)
        for key, rows in groupby(quotes(db), key=itemgetter(0, 1, 2, 3, 4)):
            index, code, level, price, amount = key
            event = evaluate(code, price, amount, (r[5:] for r in rows))
            if index >= first:
                orders[level][index].append(event)
            g = groups[level]
            g[event.state] += 1
            if event.state != "closed":
                continue
            g["touched"] += event.touched
            g["doubled"] += len(event.path) == HORIZON and event.net >= 100
            g["delayed"] += len(event.path) > HORIZON
            g["profits"] += event.net
            g["worst"] = min(g["worst"], event.net) if g["worst"] is not None else event.net
            g["wins"] += event.net > 0
            g["lost20"] += event.net <= -20
    for level, g in groups.items():
        count = g["closed"]
        if (g["signals"] != count + g["pending"] + g["blocked"] + g["missing"]
                or g["doubled"] > g["touched"]):
            raise ValueError("事件计数无法核对")
        profit = g.pop("profits")
        g["mean"] = profit / count if count else None
        g["win"] = 100 * g["wins"] / count if count else None
        g["account"] = account(orders[level], first, last)
    return dict(start=dates[0], end=dates[-1], account_start=dates[first-1],
                horizon=HORIZON, groups=list(groups.values()))


def main() -> None:
    """独立重建最新统计，成功后替换本机报告。"""
    with (BASELINE / "inputs/calendar.csv").open(encoding="utf-8-sig") as file:
        dates = [row["d"] for row in csv.DictReader(file)]
    cutoff = dates[-1]
    dates.extend(Increment(DATA / "ashare_pit.duckdb").verified_days(cutoff))
    result = study(DATA, dates, cutoff)
    output = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
    path = DATA / "board-month.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(output, encoding="utf8")
    tmp.replace(path)
    print(output)


if __name__ == "__main__":
    main()
