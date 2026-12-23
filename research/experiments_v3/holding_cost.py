"""实验 56。先逐日检查旧仓的退出时序，再对照原首名事后命中，禁止据此择时。"""
from collections import Counter
import json
import math
from pathlib import Path

import numpy as np

from anticipate import Tape
from exit_check import acceleration
from flow_comparison import sources
from flow_drawdown import COMPARISON, WINDOWS
from personal_audit import frozen
from rank_coverage import rankings
from short_flow import PARENT_LEDGER
from slot_study import individual, positions
from speed_train import DATA, END, RULES
from style_study import account
from winner_exit import open_sellable
from youzi_quant.services.short_portfolio import available


def floating(nav: float, before: float) -> str:
    """按扣除双边费用的日终净值比较，持有期间单仓且无出入金。"""
    cents = round((nav - before) * 100)
    return "盈利" if cents > 0 else "亏损" if cents < 0 else "持平"


def released_cash(age: int, prior_nav: float, residual: float, bar: tuple | None) -> float | None:
    """前夜已持有才允许预定开盘卖出。只用旧股开盘及交易状态核对成交。"""
    if age < 1 or not 0 <= residual < prior_nav:
        raise ValueError("持仓日期或可用资金异常")
    if age == 1 or not bar or min(bar[0], bar[2]) <= 0 or not open_sellable(bar):
        return None
    # 昨日持仓净值已计卖费，按昨收衔接开盘价，不能重复扣费。
    return residual + (prior_nav - residual) * bar[0] / bar[2]


def inventory(run: dict, tape: Tape) -> dict[str, dict]:
    """遍历所有可能阻挡新单的在仓夜晚。释放检查不接收新股、首名或达标标签。"""
    if run["remaining"]:
        raise ValueError("当前冻结账本应当全部平仓")
    ledger = run["ledger"]
    index = {row["day"]: i for i, row in enumerate(ledger)}
    result = {}
    for trade in run["trades"]:
        entry, exit_day = index[trade["entry"]], index[trade["exit"]]
        if entry >= exit_day:
            raise ValueError("旧仓入场与卖出顺序异常")
        code = trade["code"]
        before = ledger[entry]["before"]
        purchase = tape.get((trade["entry"], code))
        residual = before - trade["shares"] * purchase[0] * 1.0008
        if not math.isclose(before + trade["profit"], ledger[exit_day]["nav"], abs_tol=.01):
            raise ValueError("原持仓成本与账本未对平")
        # S 日收盘仍有旧仓才挡住 S+1 的开盘买入。原退出日期只用于定位占位区间。
        for i in range(entry, exit_day):
            day, age = ledger[i]["day"], i - entry + 1
            if day in result:
                raise ValueError("原单仓账户存在重叠持仓")
            prior = ledger[i]["before"]
            cash = released_cash(age, prior, residual, tape.get((day, code)))
            result[day] = dict(owner=trade["signal"], code=code, age=age, cash=cash,
                               previous=floating(prior, before) if age > 1 else "尚未买入",
                               evening=floating(ledger[i]["nav"], before),
                               exit_next=i + 1 == exit_day, exit_open=trade["at_open"])
    return result


def first_hits(days: list[str], picks: dict, tape: Tape, events: list[dict]) -> tuple[set[str], int]:
    """段内整日成熟后独立回放原首名。落选股只影响完整日判定，绝不递补。"""
    incomplete = {days[-1]}
    for row in events:
        if row["ranks"]["flow"] and row["day"] in picks:
            if row["status"] in ("待次日", "未平仓") or (row["exit"] and row["exit"] > days[-1]):
                incomplete.add(row["day"])
    complete = [d for d in picks if d not in incomplete]
    stats, isolated = individual(days, picks, tape, complete, set())
    if stats["open"]:
        raise ValueError("完整日仍有未知结局")
    hits = {e["signal"] for e in isolated if e.get("trade") and acceleration(tape, [e["trade"]])["won"]}
    if len(hits) != stats["accelerated"]:
        raise ValueError("独立首名标签不一致")
    return hits, len(complete)


def eligible(position: dict, order: dict, next_bar: tuple | None) -> str:
    """新首名仅在退出核对完成后用于验证买入，不能倒推前夜卖出。"""
    if not available(next_bar, RULES.price_band) or not RULES.accepts(order["price"], next_bar):
        raise ValueError("独立达标的首名无法按原价成交")
    if position["age"] == 1:
        return "买入当天"
    if position["cash"] is None:
        return "开盘不可卖"
    ceiling = round(order["price"] * 100) * RULES.limit // 100
    return "时序允许" if position["cash"] >= ceiling * 1.0008 else "资金不足"


def distribution(values: list[str], categories: tuple[str, ...]) -> dict:
    """缺失类别也报告零，避免稀少日期被忽略。"""
    counts = Counter(values)
    if counts.keys() - set(categories):
        raise ValueError("发现未登记的分组")
    return {key: counts[key] for key in categories}


def diagnose(held: dict, trades: int, picks: dict, hits: set[str], next_days: dict, tape: Tape) -> dict:
    """区分旧仓笔数、被挡信号日及时间上可提前释放的天数。"""
    blocked = held.keys() & picks.keys()
    target = blocked & hits
    owners = Counter(held[d]["owner"] for d in target)
    reasons = {d: eligible(held[d], picks[d][0], tape.get((next_days[d], picks[d][0]["code"])))
               for d in target}
    possible = {d for d, reason in reasons.items() if reason == "时序允许"}
    released = {d for d in held if held[d]["cash"] is not None}
    pnl = ("盈利", "持平", "亏损")
    ages = Counter(held[d]["age"] for d in target)
    return dict(
        holdings=trades, nights=len(held), sale_windows=len(released),
        sale_without_hit=len(released - target), blocked_signals=len(blocked),
        never_blocked=trades - len({held[d]["owner"] for d in blocked}),
        blocked_hits=len(target), hit_owners=len(owners), never_blocked_hit=trades - len(owners),
        blocked_once=sum(v == 1 for v in owners.values()), blocked_many=sum(v > 1 for v in owners.values()),
        repeated=len(target) - len(owners), same_stock=sum(held[d]["code"] == picks[d][0]["code"] for d in target),
        exits_next_open=sum(held[d]["exit_next"] and held[d]["exit_open"] for d in target),
        exits_next_close=sum(held[d]["exit_next"] and not held[d]["exit_open"] for d in target),
        ages={str(age): ages[age] for age in sorted(ages)},
        evening=distribution([held[d]["evening"] for d in target], pnl),
        previous=distribution([held[d]["previous"] for d in target], (*pnl, "尚未买入")),
        timing=distribution(list(reasons.values()), ("买入当天", "开盘不可卖", "资金不足", "时序允许")),
        possible_owners=len({held[d]["owner"] for d in possible}),
        possible_previous=distribution([held[d]["previous"] for d in possible], pnl),
        majority=2 * len(possible) > len(target),
    )


def study(root: Path) -> dict:
    """复现三段原账本，核对实验 52，输出不含个股和交易记录的统计。"""
    prior = frozen(root, PARENT_LEDGER)
    events, calendar = rankings(root, prior)
    _, _, refs = sources(root)
    annual = frozen(root, COMPARISON)["records"]["flow"]["2026"]
    funnel = json.loads(Path(__file__).with_name("funnel_52.json").read_text(encoding="utf-8"))
    if funnel["revision"] != "launch-funnel-52" or funnel["end"] != END:
        raise ValueError("启动机会版本不符")
    with np.load(root / "anticipate-19.npz", allow_pickle=False) as raw:
        tape = Tape({k: raw[k] for k in ("days", "codes", "close", "opening", "prev", "status", "amount")})
    np.testing.assert_array_equal(calendar, tape.raw["days"])
    plans = prior["plans"]["flow"]
    report = {}
    for start, stop in WINDOWS:
        days = [d for d in calendar.tolist() if start <= d < stop]
        picks = {d: plans[d] for d in days if d in plans}
        reference = annual if start == "2026" else refs[start, "flow"][0]
        stats, runs = account(days, tape, picks, dict.fromkeys(picks, 5), reference)
        held = inventory(runs[0], tape)
        bought, blocked = positions(days, picks, runs[0], tape, False)
        if held.keys() & picks.keys() != set(blocked):
            raise ValueError("实际阻挡日与原账本不一致")
        hits, complete = first_hits(days, picks, tape, events)
        following = dict(zip(days[:-1], days[1:], strict=True))
        segment = diagnose(held, stats["closed"], picks, hits, following, tape)
        expected = funnel["segments"][start]
        if (len(picks) != expected["signals"] or complete != expected["complete"]
                or len(hits) != expected["rank_first"]["first_hits"]
                or segment["blocked_hits"] != expected["rank_first"]["blocked_hits"]
                or segment["blocked_signals"] != expected["account"]["blocked"]
                or len(bought & hits) != expected["account_first"]["captured"]
                or stats["total"] != expected["account"]["total"]):
            raise ValueError("未复现原启动机会和账户")
        report[start] = segment
    return dict(revision="holding-56", end=END, segments=report,
                majority_both=all(report[y]["majority"] for y in ("2017", "2024")))


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
