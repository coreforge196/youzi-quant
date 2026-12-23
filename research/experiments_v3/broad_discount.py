"""实验 49。固定量价择强每日首名，只改变普涨门槛与事前低开限价。"""
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
from statistics import median

import numpy as np

from anticipate import Tape
from anticipate_inputs import FEATURES
from flow_comparison import FULL_YEARS
from flow_drawdown import COMPARISON
from personal_audit import frozen
from regime_audit import monthly
from regime_study import PERIODS
from regime_train import INPUT_HASH
from short_flow import PARENT_LEDGER
from speed_train import DATA, END, RULES
from youzi_quant.services.short_portfolio import AccountRules, CASH, replay, statistics

DISCOUNT = replace(RULES, limit=100)
PRIMARY = "both"
GROUPS = {"flow": RULES, "broad": RULES, "discount": DISCOUNT, PRIMARY: DISCOUNT}


def plans(orders: dict, breadth: dict[str, float]) -> dict:
    """信号日只按主板上涨占比过滤。开盘价不参与选股，留给次日撮合。"""
    if any(not .5 < breadth.get(day, 0) <= 1 for day in orders):
        raise ValueError("原版信号日缺少有效主板上涨占比")
    broad = {day: order for day, order in orders.items() if breadth[day] > .7}
    return {"flow": orders, "broad": broad, "discount": orders, "both": broad}


def prepare(root: Path, orders: dict) -> tuple[Tape, dict]:
    """逐个核对冻结首名与原价量特征行，避免按现存股票名单回筛。"""
    path = root / "anticipate-19.npz"
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != INPUT_HASH:
            raise ValueError("历史行情与冻结档案不同")
    with np.load(path, allow_pickle=False) as source:
        tape = Tape({k: source[k] for k in ("days", "codes", "close", "opening", "prev", "amount", "status")})
        times, stocks = source["t"], source["c"]
        width = source["x"][:, FEATURES.index("breadth")]
    days = tape.raw["days"].tolist()
    if days != sorted(set(days)) or days[-1] != END or np.any(np.diff(times) < 0):
        raise ValueError("日历或特征顺序错误")
    breadth = {}
    for day, rows in orders.items():
        order, = rows
        i, j = tape.days[day], tape.codes[order["code"]]
        start, stop = np.searchsorted(times, (i, i + 1))
        position, = np.flatnonzero(stocks[start:stop] == j)
        if (order["day"] != day or order["risk"] != 3 or tape.raw["status"][i, j] != 1
                or tape.raw["close"][i, j] != round(order["price"] * 100)):
            raise ValueError("信号、风险参数或首名收盘价与原版不同")
        breadth[day] = float(width[start + position])
    return tape, plans(orders, breadth)


def check_orders(days: list[str], picks: dict, tape: Tape, rules: AccountRules,
                 stress: bool, run: dict) -> dict:
    """以分为单位独立复核信号次日、持仓占用、严格限价和预留费用后的整手数。"""
    buy = .0018 if stress else .0008
    closed = {trade["signal"]: trade for trade in run["trades"]}
    if len(closed) != len(run["trades"]):
        raise ValueError("同一信号重复平仓")
    busy_until = ""
    blocked = missed = bought = 0
    for i, signal in enumerate(days[:-1]):
        if signal not in picks:
            continue
        day = days[i + 1]
        if day <= busy_until:
            blocked += 1
            continue
        order, = picks[signal]
        code = order["code"]
        prior = round(order["price"] * 100)
        ceiling = prior * rules.limit // 100
        cash = run["ledger"][i + 1]["before"]
        shares = 100 * int(cash / (ceiling * (1 + buy)))
        bar = tape.get((day, code))
        opening = round(bar[0] * 100) if bar else 0
        if (not bar or not bar[3] or bar[4] or bar[5] <= 0 or round(bar[2] * 100) != prior
                or not 100 <= opening <= 1000 or not (prior * 9 + 5) // 10 < opening < ceiling or not shares):
            missed += 1
            continue
        bought += 1
        trade = closed.pop(signal, None)
        if trade is None:
            busy_until = days[-1]
            continue
        if (trade["code"] != code or trade["entry"] != day or not day < trade["exit"] <= days[-1]
                or trade["shares"] != shares or tape.days[day] != tape.days[signal] + 1
                or (trade.get("trigger") and not day <= trade["trigger"] < trade["exit"])):
            raise ValueError("交易日期、首名或股数错误")
        busy_until = trade["exit"]
    pending = int(days[-1] in picks)
    if (closed or bought != len(run["trades"]) + run["remaining"] or missed + blocked != run["skipped"]
            or len(picks) != bought + blocked + missed + pending):
        raise ValueError("信号数或交易数未对平")
    pnl = sum(t["profit"] for t in run["trades"]) + run["floating"]
    if not math.isclose(pnl, run["ledger"][-1]["nav"] - CASH, rel_tol=0, abs_tol=.01):
        raise ValueError("扣费后净值与交易损益不符")
    return dict(signals=len(picks), bought=bought, blocked=blocked, missed=missed,
                pending=pending, remaining=run["remaining"])


def account(days: list[str], orders: dict, tape: Tape, rules: AccountRules,
            reference: list | None = None) -> dict:
    """两档费用各自撮合；剔除盈利最高三条信号后释放仓位从头重跑。"""
    picks = {day: orders[day] for day in days if day in orders}
    normal, stress = [replay(picks, high, days, tape, 5, account=rules) for high in (False, True)]
    if reference is not None and [normal, stress] != reference:
        raise ValueError("原版逐日净值与交易未复现")
    counts = check_orders(days, picks, tape, rules, False, normal)
    check_orders(days, picks, tape, rules, True, stress)
    winners = sorted((t for t in normal["trades"] if t["profit"] > 0), key=lambda t: -t["profit"])
    excluded = {t["signal"] for t in winners[:3]}
    rest = {day: order for day, order in picks.items() if day not in excluded}
    trimmed = replay(rest, False, days, tape, 5, account=rules)
    check_orders(days, rest, tape, rules, False, trimmed)
    result, high, reduced = [statistics(r["ledger"], r["trades"]) for r in (normal, stress, trimmed)]
    month = monthly(normal["ledger"])
    return dict(**counts, **{k: result[k] for k in ("total", "win", "drawdown", "closed")},
                stress=high["total"], stress_win=high["win"], stress_drawdown=high["drawdown"],
                trimmed=reduced["total"], removed=len(excluded), months=month["periods"], hits=month["hits"])


def failures(row: dict, baseline: dict) -> list[str]:
    """收益须同时为正且严格领先，回撤按非正数比较。"""
    checks = {
        "标准净收益": row["total"] > max(0, baseline["total"]),
        "压力净收益": row["stress"] > max(0, baseline["stress"]),
        "去三笔": row["trimmed"] > max(0, baseline["trimmed"]),
        "胜率": row["win"] is not None and row["win"] >= baseline["win"],
        "最大回撤": row["drawdown"] >= baseline["drawdown"],
        "平仓数": row["closed"] >= 40,
    }
    return [key for key, ok in checks.items() if not ok]


def assessment(segments: dict, annual: dict) -> tuple[dict, dict]:
    """只汇总完整年度。单项改动不参与事后择优。"""
    medians = {key: {field: median(annual[year][key][field] for year in FULL_YEARS)
                     for field in ("total", "stress")} for key in GROUPS}
    failed = {}
    for key in GROUPS:
        if key == "flow":
            continue
        failed[key] = {start: failures(rows[key], rows["flow"]) for start, rows in segments.items()}
        failed[key]["median"] = [name for field, name in (("total", "标准"), ("stress", "压力"))
                                 if medians[key][field] <= 0 or medians[key][field] < medians["flow"][field]]
    return medians, failed


def study(root: Path) -> dict:
    """两段与十次年度重启均从空仓开始。输出只包含汇总，不含原始行情与逐笔记录。"""
    original = frozen(root, PARENT_LEDGER)
    history = frozen(root, COMPARISON)
    prior = json.loads(Path(__file__).with_name("community_44.json").read_bytes())
    if (original["revision"] != "leader-29" or history["revision"] != "flow-comparison-41"
            or prior["revision"] != "community-44" or any(r["end"] != END for r in (original, history, prior))
            or len(original["folds"]) != 40 or any(f["last"] >= f["start"] for f in original["folds"])):
        raise ValueError("冻结实验版本或季度标签时界异常")
    tape, groups = prepare(root, original["plans"]["flow"])
    days = tape.raw["days"].tolist()
    runs = {(row["start"][:4], row["stress"]): records[0]
            for row, records in zip(original["results"], original["records"], strict=True) if row["key"] == "flow"}
    segments, annual = {}, {}
    for start, stop in PERIODS:
        window = [day for day in days if start <= day < stop]
        refs = [runs[start, stress] for stress in (False, True)]
        segments[start] = {key: account(window, groups[key], tape, rules, refs if key == "flow" else None)
                           for key, rules in GROUPS.items()}
        row = segments[start]["flow"]
        baseline = prior["segments"][start]["flow"]
        if any(row[k] != baseline[k] for k in ("total", "stress", "win", "closed", "drawdown", "trimmed",
                                                "signals", "bought", "blocked", "missed", "pending", "remaining")):
            raise ValueError("实验 44 原版分段统计未复现")
    for year in (*FULL_YEARS, END[:4]):
        window = [day for day in days if day.startswith(year)]
        refs = history["records"]["flow"][year]
        annual[year] = {key: account(window, groups[key], tape, rules, refs if key == "flow" else None)
                        for key, rules in GROUPS.items()}
        if annual[year]["flow"]["total"] != prior["annual"][year]["flow"]:
            raise ValueError("实验 44 原版年度收益未复现")
    medians, failed = assessment(segments, annual)
    return dict(revision="discount-49", end=END, primary=PRIMARY, segments=segments, annual=annual,
                median=medians, failed=failed, qualified=not any(failed[PRIMARY].values()))


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
