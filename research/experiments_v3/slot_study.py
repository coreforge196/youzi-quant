"""实验 30。冻结每日首名，检查缩短持仓与占位信号的独立表现。"""
from dataclasses import replace
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from entry_exit import END, save, summarize_run
from exit_check import acceleration
from loss_audit import verify_trade
from regime_audit import SOURCE, explain, monthly
from regime_train import INPUT_HASH
from speed_train import DATA, RULES
from youzi_quant.services.short_portfolio import CASH, replay

FAST = replace(RULES, extend_winners=False)
KEYS = ("wide", "gate", "both")


def positions(days: list[str], picks: dict, run: dict, tape: Tape, fast: bool) -> tuple[set, list]:
    """从标准费用账户还原持仓，核对期末未平仓、占位与已买入的所有信号。"""
    held = []
    if run["remaining"]:
        # 只在复核中使用已生成的账本，按当日买入前现金验证原始委托股数。
        orders = {}
        for i, day in enumerate(days[:-1]):
            if day not in picks:
                continue
            order, = picks[day]
            ceiling = round(order["price"] * 100) * RULES.limit // 100
            cash = run["ledger"][i + 1]["before"]
            orders[day] = [dict(order, shares=100 * int(cash / (ceiling * 1.0008)))]
        copy = replay(orders, False, days, tape, 3 if fast else 5,
                      account=FAST if fast else RULES, snapshot=True)
        held = list(copy.pop("held").values())
        copy.pop("nav")
        if copy != run:
            raise ValueError("期末持仓复核失败")
    trades = run["trades"] + held
    bought = {trade["signal"] for trade in trades}
    # 次日买入，故占位的信号日从入场当天起，至卖出前一天止。
    blocked = [d for d in days[:-1] if d in picks and any(
        t["entry"] <= d < t.get("exit", days[-1]) for t in trades)]
    counts = explain(days, picks, run, tape)
    if len(bought) != counts["bought"] or len(blocked) != counts["blocked"] or bought.intersection(blocked):
        raise ValueError("持仓占位与委托不符")
    return bought, blocked


def individual(days: list[str], picks: dict, tape: Tape, blocked: list, newly_bought: set) -> tuple[dict, list]:
    """孤立回放原账户错过的信号，未知结局和未成交均单列。"""
    indices = {d: i for i, d in enumerate(days)}
    events, trades, returns = [], [], []
    pending = missed = 0
    for day in blocked:
        i = indices[day]
        order = {day: picks[day]}
        run = replay(order, False, days[i:i + 10], tape, 5, account=RULES)
        if run["remaining"] and i + 10 < len(days):
            run = replay(order, False, days[i:], tape, 5, account=RULES)
        event = dict(signal=day, code=picks[day][0]["code"], fast_fill=day in newly_bought)
        if run["remaining"]:
            pending += 1
            event["status"] = "未平仓"
        elif not run["trades"]:
            missed += 1
            event["status"] = "未成交"
        else:
            trade, = run["trades"]
            trades.append(trade)
            returns.append(100 * trade["profit"] / CASH)
            event.update(status="已平仓", trade=trade, net=returns[-1])
        events.append(event)
    won = sum(r > 0 for r in returns)
    lost = sum(r < 0 for r in returns)
    stats = dict(blocked=len(events), missed=missed, open=pending, closed=len(trades),
                 won=won, lost=lost, flat=len(trades) - won - lost,
                 mean=float(np.mean(returns)) if returns else None,
                 median=float(np.median(returns)) if returns else None,
                 accelerated=acceleration(tape, trades)["won"],
                 fast_fill=len(newly_bought.intersection(blocked)))
    return stats, events


def failures(base: dict, fast: dict) -> list[str]:
    """分段返回所有未通过原因，避免只展示有利指标。"""
    tests = {
        "不足40笔": fast["closed"] >= 40,
        "净收益未提高或非正": fast["total"] > max(base["total"], 0),
        "回撤扩大或超限": fast["drawdown"] >= max(base["drawdown"], -30),
        "加速盈利占比下降": fast["closed"] > 0 and base["closed"] > 0
        and fast["accelerated"] * base["closed"] >= base["accelerated"] * fast["closed"],
        "高费收益未提高或非正": fast["stress"] > max(base["stress"], 0),
    }
    if fast["start"].startswith("2024"):
        tests["2026年未盈利"] = fast["years"]["2026"] > 0
    return [reason for reason, passed in tests.items() if not passed]


def compare(days: list[str], picks: dict, tape: Tape, original: tuple) -> tuple[dict, dict]:
    """两档费用都从空仓重新撮合，复现原组并逐笔核算标准费用。"""
    records, results = {}, {}
    for label, hold, rules in (("base", 5, RULES), ("fast", 3, FAST)):
        run, high = [replay(picks, stress, days, tape, hold, account=rules) for stress in (False, True)]
        if label == "base" and (run, high) != original:
            raise ValueError("原账户路径未复现")
        row = summarize_run(run)
        cash = CASH
        for trade in run["trades"]:
            cash = verify_trade(tape, picks, trade, cash)
        if abs(cash + run["floating"] - row["balance"]) > 0.01:
            raise ValueError("逐笔账本未通过核验")
        row.update(stress=summarize_run(high)["total"], accelerated=acceleration(tape, run["trades"])["won"],
                   monthly=monthly(run["ledger"]))
        results[label] = row
        records[label] = dict(standard=run, stress=high, months=row["monthly"].pop("returns"))
    _, blocked = positions(days, picks, records["base"]["standard"], tape, False)
    bought, fast_blocked = positions(days, picks, records["fast"]["standard"], tape, True)
    stats, events = individual(days, picks, tape, blocked, bought)
    records["events"] = events
    results.update(events=stats, fast_blocked=len(fast_blocked), failed=failures(results["base"], results["fast"]))
    return results, records


def study(root: Path) -> dict:
    """只使用冻结的实验 27～28 名单与同批行情，不读个人账户。"""
    payload = gzip.decompress((root / "training-history" / f"{END}-{SOURCE}.json.gz").read_bytes())
    path = root / "anticipate-19.npz"
    if hashlib.sha256(payload).hexdigest() != SOURCE or hashlib.sha256(path.read_bytes()).hexdigest() != INPUT_HASH:
        raise ValueError("冻结文件摘要不符")
    archive = json.loads(payload)
    with np.load(path, allow_pickle=False) as src:
        tape = Tape({k: src[k] for k in ("days", "codes", "close", "opening", "prev", "status", "amount")})
    originals = {(r["key"], r["start"][:4], r["stress"]): runs[0]
                 for r, runs in zip(archive["results"], archive["records"], strict=True)}
    results, records = [], []
    for start, stop in (("2017", "2024"), ("2024", "9999")):
        days = [str(d) for d in tape.raw["days"] if start <= d < stop]
        for key in KEYS:
            original = (originals[key, start, False], originals[key, start, True])
            summary, detail = compare(days, archive["plans"][key], tape, original)
            results.append(dict(key=key, **summary))
            records.append(detail)
    qualified = {key: all(not row["failed"] for row in results if row["key"] == key) for key in KEYS}
    return dict(revision="slot-30", end=END, source=SOURCE, qualified=qualified, results=results, records=records)


if __name__ == "__main__":
    save(study(DATA), DATA)
