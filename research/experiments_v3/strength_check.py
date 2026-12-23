"""实验 60 的只读复核。独立按整分逐日清算，结果不输出证券或逐笔交易。"""
from collections import defaultdict
from fractions import Fraction
import json
import math
from pathlib import Path

import numpy as np

from desk_replay import replay_desk
from desk_study import prepare
from eligible_rank import TEST_QUARTERS, WINDOWS, train
from leader_features import load_snapshots
from speed_train import DATA, END
from strength_rank import STRONG_FIELDS, strong_inputs


def plans(root: Path, source: dict) -> tuple:
    """同参数重新取得原始分数，独立核对季度边界、同日完整训练组及最后一层排序。"""
    sample = prepare(root)
    raw = sample.tape.raw
    days = raw["days"]
    dates, mapping = load_snapshots(root / "ashare_pit.duckdb", raw["codes"], END)
    ref = json.loads(Path(__file__).with_name("strength_59.json").read_bytes())
    rows, x = strong_inputs(sample, dates, mapping, ref["daily"])
    t, known = sample.times[rows], sample.known[rows]
    scores, training = train(days, t, x, known, sample.growth[rows], fields=STRONG_FIELDS)
    if training != source["training"]:
        raise ValueError("季度或预测摘要不同")
    grouped = defaultdict(list)
    for j, day in enumerate(t):
        grouped[int(day)].append(j)
    for fold, cutoff in zip(training["folds"], TEST_QUARTERS, strict=True):
        permitted = [g for i, g in grouped.items() if days[i] < cutoff and len(g) >= 2
                     and all(i < known[j] < len(days) and days[known[j]] < cutoff for j in g)]
        last = max(known[j] for g in permitted for j in g)
        if (fold["start"] != cutoff or fold["last"] != days[last] or len(permitted) != fold["dates"]
                or sum(map(len, permitted)) != fold["count"]):
            raise ValueError("独立季度训练组或时界不符")
    picks = {}
    for i, group in grouped.items():
        day = str(days[i])
        if day < TEST_QUARTERS[0]:
            continue
        def key(j):
            r = rows[j]
            speed, growth, loss, _ = sample.scores[r]
            if growth <= 0 or not np.isfinite(scores[j]):
                raise ValueError("未通过原入围或预测缺失")
            return -scores[j], -(speed - .5 * loss), -sample.matrix[r, 4], raw["codes"][sample.stocks[r]]
        chosen = rows[min(group, key=key)]
        stock = sample.stocks[chosen]
        picks[day] = [dict(day=day, code=str(raw["codes"][stock]), risk=3, price=int(raw["close"][i, stock]) / 100)]
    return sample.tape, picks

def rounded(value: Fraction) -> int:
    """只处理正金额，以分为单位按半入规则保留整数。"""
    return int(value + Fraction(1, 2))


def quarter(day: str) -> tuple:
    return day[:4], (int(day[5:7]) - 1) // 3


def check(days: list[str], picks: dict, tape, high: bool = False) -> dict:
    """独立核算一笔持仓的起止、每个交易日现金和卖费，逐项对比实验 55。"""
    original = replay_desk(days, picks, tape, high)
    raw = tape.raw
    base = tape.days[days[0]]
    if not np.array_equal(raw["days"][base:base + len(days)], days):
        raise ValueError("日历断档")
    cash = 4_000_000
    nav = [cash] * len(days)
    buy, sell = (18, 23) if high else (8, 13)
    occupied = missed = floating = fees = 0
    profits, tags = [], defaultdict(list)
    blocked_until = -1
    for i, signal in enumerate(days[:-1]):
        if signal not in picks:
            continue
        if i + 1 <= blocked_until:
            occupied += 1
            continue
        order, = picks[signal]
        j = tape.codes[order["code"]]
        ref = int(raw["close"][base+i, j])
        if order["day"] != signal or ref != round(order["price"] * 100):
            raise ValueError("收盘价或信号错位")
        opening, close, prev, status, amount, peak = (
            raw[k][base:base+len(days), j] for k in ("opening", "close", "prev", "status", "amount", "high")
        )
        entry = i + 1
        price = int(opening[entry])
        limit = min(1000, ref * 101 // 100 - 1)
        lot_cost = limit * 100
        lots = min(10000, (10000 * cash + 4999) // (lot_cost * (10000 + buy)))
        if (quarter(signal) != quarter(days[entry]) or status[entry] != 1 or amount[entry] <= 0
                or ref != prev[entry] or not 100 <= price <= limit or price <= (ref * 9 + 5) // 10 or not lots):
            missed += 1
            continue
        shares = lots * 100
        fee = rounded(Fraction(shares * price * buy, 10000))
        paid = shares * price + fee
        cash -= paid
        fees += fee
        if cash < 0:
            raise ValueError("账户透支")
        due, trigger, reason = entry + 5, None, "到期"
        deferred = upper_block = lower_block = changed = False
        value = Fraction(shares * price)
        maximum = value
        for k in range(entry, len(days)):
            attempt_open = trigger is not None or k > due
            must_exit = attempt_open or k == due
            if status[k] == 0:
                raise ValueError("持仓行情缺报")
            if status[k] == 2:
                nav[k] = nav[k-1]
                deferred |= must_exit
                continue
            pc = int(prev[k])
            if k > entry and pc != close[k-1]:
                changed = True
            upper = rounded(Fraction(pc * (105 if status[k] == 3 else 110), 100))
            lower = rounded(Fraction(pc * (95 if status[k] == 3 else 90), 100))
            quote = int(opening[k] if attempt_open else close[k])
            sold = must_exit and lower < quote < upper
            if must_exit and not sold:
                deferred = True
                upper_block |= quote >= upper
                lower_block |= quote <= lower
            price_now = quote if sold else int(close[k])
            value *= Fraction(price_now, price if k == entry else pc)
            gross = rounded(value)
            cost = rounded(Fraction(gross * sell, 10000))
            nav[k] = cash + gross - cost
            if sold:
                trade = original["trades"][len(profits)]
                delta = gross - cost - paid
                expected = dict(signal=signal, code=order["code"], shares=shares, entry=days[entry], exit=days[k],
                                trigger=trigger, at_open=attempt_open, deferred=deferred,
                                reason=reason, extended=due == entry + 8, profit=delta / 100)
                if (any(trade[name] != v for name, v in expected.items())
                        or not math.isclose(trade["net"], 100 * delta / paid, abs_tol=1e-10)):
                    raise ValueError("独立成交时序、费用金额或收益率不同")
                profits.append((delta, signal))
                tags["open" if attempt_open else "close"].append(delta)
                for label, flag in (("deferred", deferred), ("blocked_up", upper_block),
                                    ("blocked_down", lower_block), ("changed", changed),
                                    ("high3", peak[entry] * 100 >= ref * 103)):
                    if flag:
                        tags[label].append(delta)
                fees += cost
                cash = nav[k]
                blocked_until = k
                nav[k+1:] = [cash] * (len(days) - k - 1)
                break
            if not must_exit:
                maximum = max(value, maximum)
                initial = shares * price
                if 100 * value <= 97 * initial:
                    reason, trigger = "止损", days[k]
                elif 100 * maximum >= 106 * initial and 100 * value <= 97 * maximum:
                    reason, trigger = "跟踪止盈", days[k]
                elif k == entry + 4 and 100 * value >= 104 * initial:
                    due = entry + 8
        else:
            blocked_until = len(days)
            floating = nav[-1] - cash - paid
    closed = sum(delta for delta, _ in profits)
    if (len(profits) != len(original["trades"]) or fees != round(original["fees"] * 100)
            or cash != round(original["cash"] * 100) or floating != round(original["floating"] * 100)
            or occupied != original["occupied"] or occupied + missed != original["skipped"]
            or int(blocked_until == len(days)) != original["remaining"] or closed + floating != nav[-1] - nav[0]
            or nav != [round(d["nav"] * 100) for d in original["ledger"]]):
        raise ValueError("独立净值与原账本不一致")
    return dict(net=nav[-1]-nav[0], realized=closed, floating=floating, remaining=original["remaining"],
                fees=fees, profits=profits, nav=nav, tags=tags)


def concentration(days: list[str], nav: list[int]) -> dict:
    """按日终净值计算月度收益。扣除复利因子仅作恒等式分解。"""
    periods = {}
    for i, day in enumerate(days):
        month = day[:7]
        start = periods.get(month, (nav[max(i-1, 0)],))[0]
        periods[month] = start, nav[i]
    factors = {m: Fraction(end, start) for m, (start, end) in periods.items()}
    total = math.prod(factors.values())
    if total != Fraction(nav[-1], nav[0]):
        raise ValueError("月度收益连乘未对平")
    partial = factors.pop(END[:7])
    best = max(factors, key=factors.get)
    first, last = periods[best]
    return dict(months=len(factors), positive=sum(v > 1 for v in factors.values()),
                flat=sum(v == 1 for v in factors.values()), best=best,
                best_pct=float(100 * (factors[best]-1)), best_contribution=(last-first) / 100,
                best_amount=max((periods[k][1]-periods[k][0])/100 for k in factors),
                other_factor=float(100 * (total / factors[best]-1)),
                partial_pct=float(100 * (partial-1)), partial_amount=(nav[-1]-periods[END[:7]][0]) / 100)


def audit(root: Path) -> dict:
    """只输出匿名分段总计和月度集中度，不打印个股、信号、逐笔记录。"""
    source = json.loads(Path(__file__).with_name("strength_rank_60.json").read_bytes())
    if source["revision"] != "strength-rank-60" or source["end"] != END:
        raise ValueError("原摘要版本不符")
    tape, picks = plans(root, source)
    result = {}
    for start, stop in WINDOWS:
        days = [str(d) for d in tape.raw["days"] if start <= d < stop]
        baseline = source["segments"][start]["learned"]
        row = check(days, picks, tape)
        high = check(days, picks, tape, True)
        wins = sorted([p for p in row["profits"] if p[0] > 0], key=lambda p: -p[0])
        omit = {s for _, s in wins[:3]}
        reduced = check(days, {d: v for d, v in picks.items() if d not in omit}, tape)
        for key, case in (("total", row), ("stress", high), ("trimmed", reduced)):
            if not math.isclose(case["net"] / 40000, baseline[key], abs_tol=1e-9):
                raise ValueError("原汇总收益未复现")
        if (len(row["profits"]) != baseline["closed"] or row["remaining"] != baseline["remaining"]
                or row["fees"] / 100 != baseline["fees"]):
            raise ValueError("费用或交易笔数不符")
        result[start] = dict(closed=len(row["profits"]), remaining=row["remaining"], net=row["net"]/100,
                             stress=high["net"]/100, trimmed=reduced["net"]/100,
                             realized=row["realized"]/100, floating=row["floating"]/100, fees=row["fees"]/100)
        if start == "2026":
            result[start].update(
                trimmed_realized=reduced["realized"]/100, trimmed_floating=reduced["floating"]/100,
                gross=sum(v for v, _ in wins)/100, largest=wins[0][0]/100,
                top3=sum(v for v, _ in wins[:3])/100, months=concentration(days, row["nav"]),
                groups={k: dict(count=len(v), net=sum(v)/100) for k, v in row["tags"].items()},
            )
    return result


if __name__ == "__main__":
    print(json.dumps(audit(DATA), ensure_ascii=False, allow_nan=False, indent=2))
