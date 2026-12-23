"""实验 33。冻结原账户的每日首名，在研究目录隔离比较第八日后的退出。"""
from pathlib import Path
from typing import Literal
import gzip
import hashlib
import json
import math

import numpy as np

from anticipate import Tape
from entry_exit import save, summarize_run
from exit_check import acceleration
from loss_audit import verify_trade
from regime_audit import explain, monthly
from regime_study import PERIODS
from regime_train import INPUT_HASH
from short_flow import PARENT_LEDGER
from speed_train import DATA, END, RULES
from youzi_quant.services.short_portfolio import CASH, available, check_exit, replay, sellable

Mode = Literal["base", "next", "extend"]
KEYS = ("wide", "growth", "flow")


def open_sellable(bar: tuple) -> bool:
    """延用原开盘跌停价约束，价格按整分比较。"""
    opening, _, prev, trading, risk, _ = bar
    floor = (round(prev * 100) * (95 if risk else 90) + 50) // 100
    return trading and round(opening * 100) > floor


def mark(pos: dict, i: int, day: str, bar: tuple, mode: Mode, decisions: list) -> bool | None:
    """先尝试前一日的开盘指令，再处理收盘。返回开盘卖、收盘卖或继续持有。"""
    opening, close, prev, trading, risk, amount = bar
    if not trading:
        return None
    if min(prev, close, amount) <= 0:
        raise ValueError("持仓行情无效")
    age = i - pos["entered"]
    if age == 0:
        pos["value"] = pos["qty"] * close
        check_exit(pos, day)
        return None
    if pos.get("trigger") and open_sellable(bar):
        pos["value"] *= opening / prev
        return True
    pos["value"] *= close / prev
    if pos.get("next_open"):
        return None
    if i < pos["due"]:
        check_exit(pos, day)
        if age == 4 and not pos.get("trigger") and pos["value"] >= pos["entry_value"] * 1.04:
            pos["due"] = pos["entered"] + 8
        return None
    if mode != "base" and age == 8 and pos["due"] == i and not pos.get("trigger"):
        check_exit(pos, day)
        strong = (not pos.get("trigger") and not risk and close > prev
                  and pos["value"] >= pos["entry_value"] * 1.08 - 1e-8)
        decisions.append(dict(day=day, code=pos["code"], signal=pos["signal"], strong=strong,
                              paid=pos["paid"], value=pos["value"]))
        if mode == "extend" and strong:
            pos["due"] = pos["entered"] + 12
        else:
            if not pos.get("trigger"):
                pos.update(trigger=day, reason="顺延开盘")
            pos["next_open"] = True
        return None
    return False if sellable(bar) else None


def simulate(days: list[str], picks: dict, tape: Tape, stress: bool, mode: Mode,
             *, horizons: dict[str, int] | None = None) -> tuple[dict, list]:
    """专用单仓回放，每次必须先用原路径对齐共用撮合器的逐日净值和全部成交。"""
    if horizons is not None and (mode != "base" or horizons.keys() != picks.keys()
                                 or any(v not in (3, 5) for v in horizons.values())):
        raise ValueError("持有期选择仅允许原规则与三日对照且必须逐信号指定")
    buy, sell = (.0018, .0023) if stress else (.0008, .0013)
    cash, nav, fees = CASH, CASH, 0.
    ledger, trades, decisions = [], [], []
    pos = None
    skipped = 0
    for i, day in enumerate(days):
        if i and days[i - 1] in picks:
            order, = picks[days[i - 1]]
            bar = tape.get((day, order["code"]))
            ceiling = round(order["price"] * 100) * RULES.limit // 100
            shares = 100 * int(cash / (ceiling * (1 + buy)))
            if pos or not shares or not available(bar, RULES.price_band) or not RULES.accepts(order["price"], bar):
                skipped += 1
            else:
                hold = 5 if horizons is None else horizons[order["day"]]
                if horizons is not None:
                    decisions.append(dict(signal=order["day"], entry=day, code=order["code"], hold=hold))
                cost = shares * bar[0]
                paid = cost * (1 + buy)
                cash -= paid
                fees += cost * buy
                pos = dict(signal=order["day"], code=order["code"], qty=shares, paid=paid,
                           entry=day, entered=i, due=i + hold, entry_value=cost, value=cost,
                           peak=1., risk=order["risk"])
        if pos:
            bar = tape.get((day, pos["code"]))
            if not bar:
                raise ValueError("持仓缺报，停止本次验证")
            at_open = mark(pos, i, day, bar, mode, decisions)
            if at_open is not None:
                if pos.get("trigger") and day <= pos["trigger"]:
                    raise ValueError("退出指令不可在触发日执行")
                proceeds = pos["value"] * (1 - sell)
                cash += proceeds
                fees += pos["value"] * sell
                trades.append(dict(code=pos["code"], signal=pos["signal"], entry=pos["entry"], exit=day,
                                   shares=pos["qty"], profit=proceeds - pos["paid"],
                                   net=100 * (proceeds / pos["paid"] - 1), held=i - pos["entered"],
                                   at_open=at_open, divisor=RULES.divisor,
                                   extended=pos["due"] > pos["entered"] + 5,
                                   reason=pos["reason"] if at_open else "到期",
                                   trigger=pos.get("trigger"), risk=pos["risk"]))
                pos = None
        before = nav
        nav = cash + (pos["value"] * (1 - sell) if pos else 0.)
        if cash < 0 or nav <= 0:
            raise ValueError("账户现金或持仓估值错误")
        ledger.append(dict(day=day, before=before, nav=nav))
    floating = pos["value"] * (1 - sell) - pos["paid"] if pos else 0.
    realized = sum(trade["profit"] for trade in trades)
    if not math.isclose(nav - CASH, realized + floating, abs_tol=.01):
        raise ValueError("日终资产与逐笔损益不一致")
    return dict(ledger=ledger, trades=trades, skipped=skipped, remaining=int(bool(pos)),
                floating=floating, realized=realized, fees=fees, cash=cash), decisions


def differences(tape: Tape, days: list[str], decisions: list, trades: list) -> dict:
    """对实际延长的每笔保留相同股数，独立模拟第九日起首次可卖开盘，计算持仓收益差。"""
    closed = {t["signal"]: t for t in trades}
    indices = {d: i for i, d in enumerate(days)}
    deltas = []
    completed = 0
    for event in decisions:
        if not event["strong"] or event["signal"] not in closed:
            continue
        completed += 1
        value = event["value"]
        for i in range(indices[event["day"]] + 1, len(days)):
            day = days[i]
            bar = tape.get((day, event["code"]))
            if not bar:
                raise ValueError("退出比较遇到缺报")
            if not bar[3]:
                continue
            if open_sellable(bar):
                profit = value * (bar[0] / bar[2]) * (1 - .0013) - event["paid"]
                diff = (closed[event["signal"]]["profit"] - profit) / event["paid"] * 100
                deltas.append(diff)
                event.update(next_exit=day, delta=diff)
                break
            value *= bar[1] / bar[2]
    return dict(eligible=len(decisions), selected=sum(t["strong"] for t in decisions),
                completed=completed, paired=len(deltas), better=sum(d > 1e-9 for d in deltas),
                worse=sum(d < -1e-9 for d in deltas), mean=float(np.mean(deltas)) if deltas else None,
                median=float(np.median(deltas)) if deltas else None)


def failures(rows: dict, effects: dict) -> list[str]:
    """同一冻结名单的延长规则须逐段通过所有门槛。"""
    base, later, new = rows["base"], rows["next"], rows["extend"]
    tests = {
        "平仓不足": new["closed"] >= 40,
        "延长样本不足": effects["completed"] >= 10,
        "净收益": new["total"] > max(base["total"], later["total"], 0),
        "高费收益": new["stress"] > max(base["stress"], later["stress"], 0),
        "回撤": new["drawdown"] >= max(base["drawdown"], -30),
        "胜率": new["win"] >= base["win"],
        "加速盈利占比": new["accelerated"] * base["closed"] >= base["accelerated"] * new["closed"],
    }
    if new["start"].startswith("2024"):
        tests["2026 年"] = new["years"]["2026"] > 0
    return [name for name, ok in tests.items() if not ok]


def compare(days: list[str], picks: dict, tape: Tape, reference: list) -> tuple[dict, dict]:
    """每套规则在两档费用下重新从空仓撮合，不以净收益差调整持有阈值。"""
    rows, records = {}, {}
    for mode in ("base", "next", "extend"):
        runs = []
        for stress in (False, True):
            record, decisions = simulate(days, picks, tape, stress, mode)
            if mode == "base":
                original = replay(picks, stress, days, tape, 5, account=RULES)
                if record != original or record != reference[int(stress)]:
                    raise ValueError("原账户未与实验 29 账本逐日复现")
            runs.append(dict(record=record, decisions=decisions))
        records[mode] = runs
        normal, high = (item["record"] for item in runs)
        cash = CASH
        for trade in normal["trades"]:
            cash = verify_trade(tape, picks, trade, cash)
        row = summarize_run(normal)
        if abs(cash + normal["floating"] - row["balance"]) > .01:
            raise ValueError("标准费用逐笔复核失败")
        months = monthly(normal["ledger"])
        runs[0]["months"] = months.pop("returns")
        hits = acceleration(tape, normal["trades"])
        row.update(stress=summarize_run(high)["total"], months=months, accelerated=hits["won"],
                   hit=sum(hits["first"]), orders=explain(days, picks, normal, tape))
        rows[mode] = row
    extended = records["extend"][0]
    effects = differences(tape, days, extended["decisions"], extended["record"]["trades"])
    return dict(rows=rows, effects=effects, failed=failures(rows, effects)), records


def study(root: Path) -> dict:
    """只读原账本与行情，输出研究摘要、逐笔流水及第八日判断。"""
    path = root / "training-history" / f"{END}-{PARENT_LEDGER}.json.gz"
    payload = gzip.decompress(path.read_bytes())
    prices = root / "anticipate-19.npz"
    if hashlib.sha256(payload).hexdigest() != PARENT_LEDGER or hashlib.sha256(prices.read_bytes()).hexdigest() != INPUT_HASH:
        raise ValueError("冻结账本或行情文件不一致")
    prior = json.loads(payload)
    with np.load(prices, allow_pickle=False) as raw:
        tape = Tape({k: raw[k] for k in ("days", "codes", "close", "opening", "prev", "status", "amount")})
    references = {(row["key"], row["start"][:4], row["stress"]): paths[0]
                  for row, paths in zip(prior["results"], prior["records"], strict=True)}
    results, records = [], []
    for start, stop in PERIODS:
        days = [str(d) for d in tape.raw["days"] if start <= d < stop]
        for key in KEYS:
            ref = [references[key, start, stress] for stress in (False, True)]
            summary, detail = compare(days, prior["plans"][key], tape, ref)
            results.append(dict(start=start, key=key, **summary))
            records.append(detail)
    qualified = {key: all(not r["failed"] for r in results if r["key"] == key) for key in KEYS}
    return dict(revision="winner-exit-33", source=PARENT_LEDGER, end=END, qualified=qualified,
                results=results, records=records)


if __name__ == "__main__":
    save(study(DATA), DATA)
