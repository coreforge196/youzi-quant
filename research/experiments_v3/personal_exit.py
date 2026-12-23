"""实验 35。按季冻结每只股票与同状态历史，比较同一首名的退出选择。"""
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from entry_exit import save, summarize_run
from exit_check import acceleration
from loss_audit import verify_trade
from regime_audit import explain, monthly
from regime_study import PERIODS
from regime_train import INPUT_HASH, SPEED_HASH
from short_flow import PARENT_LEDGER, SHORT_FILE
from slot_study import FAST
from speed_train import DATA, END, FILE, RULES
from winner_exit import simulate
from youzi_quant.services.short_portfolio import CASH, replay

SHORT_HASH = "f8d68d2d220fc1200a596aa79a9f98033cfecfac7857f3240d26ef37ff16214c"
NAMES = ("original", "short", "market", "stock", "state", "blend")
POOLS = ("flow", "wide", "growth")


def states(raw: dict, t: np.ndarray, c: np.ndarray) -> np.ndarray:
    """当日波动、二十日趋势和活跃次数编码。同一股票可随日期切换。"""
    if np.any(t < 20):
        raise ValueError("状态历史不足")
    idx = t[:, None] - np.arange(20), c[:, None]
    close, prev, high, low, amount = (raw[k][idx] for k in ("close", "prev", "high", "low", "amount"))
    if np.any(raw["status"][idx] != 1) or np.any(prev <= 0) or np.any(prev != raw["close"][idx[0] - 1, idx[1]]):
        raise ValueError("个股状态使用了不可比价格")
    volatile = ((high - low) / prev).mean(axis=1) >= .03 - 1e-12
    rising = close[:, 0] * 100 >= 105 * prev[:, -1]
    active = ((close * 100 >= prev * 103) & (amount >= 1e8)).sum(axis=1) >= 2
    return 4 * volatile + 2 * rising + active


def independent(t: np.ndarray, c: np.ndarray, end: np.ndarray, filled: np.ndarray, size: int) -> np.ndarray:
    """同股先取最早可买单，两边都退出之前不再接受新开仓，未结算也必须占位。"""
    if np.any(np.diff(t) < 0) or np.any(end <= t):
        raise ValueError("历史标签日期有误")
    free = np.zeros(size, dtype=int)
    keep = []
    for i in np.flatnonzero(filled):
        if t[i] >= free[c[i]]:
            keep.append(i)
            free[c[i]] = end[i]
    return np.asarray(keep, dtype=int)


def horizon(delta: float) -> int:
    """优势不足 0.2 个百分点时保持原退出。"""
    return 3 if delta > .2 else 5


def choices(stock: int, state: int, n: np.ndarray, total: np.ndarray) -> dict:
    """统计只包含已知配对，合并时从状态先验中剔除个股的全部记录。"""
    count = int(n[:, stock].sum())
    own = float(total[:, stock].sum())
    group = int(n[state].sum())
    unique = int(np.count_nonzero(n[state]))
    size = int(n.sum())
    group_sum = float(total[state].sum())
    market_sum = float(total.sum())
    global_mean = market_sum / size if size >= 100 else 0.
    state_mean = group_sum / group if group >= 100 and unique >= 30 else 0.
    own_mean = own / count if count >= 12 else 0.
    other = group - int(n[state, stock])
    if other >= 100 and unique - int(n[state, stock] > 0) >= 30:
        prior = (group_sum - total[state, stock]) / other
        source = "状态"
    elif size - count >= 100:
        prior = (market_sum - own) / (size - count)
        source = "市场"
    else:
        prior = 0.
        source = "原规则"
    blended = (own + 20 * prior) / (count + 20) if count >= 12 else prior
    return dict(n=count, bucket=int(state), group=group, peers=other, prior=source,
                estimate=float(blended), original=5, short=3, market=horizon(global_mean),
                stock=horizon(own_mean), state=horizon(state_mean), blend=horizon(blended))


def learn(raw: dict, t: np.ndarray, c: np.ndarray, state: np.ndarray, base: dict, fast: dict,
          signals: dict) -> tuple[dict, dict]:
    """只用两边都在本季首之前完成的样本。当前与未来回报不参与选择。"""
    last = np.maximum(base["known"], fast["known"])
    filled = (base["stage"] != 0) & (fast["stage"] != 0)
    if np.any((base["stage"] == 0) != (fast["stage"] == 0)):
        raise ValueError("两种退出采用的入场不一致")
    size = len(raw["codes"])
    kept = independent(t, c, last, filled, size)
    days = raw["days"]
    lookup = {(str(days[k]), str(raw["codes"][j])): i for i, (k, j) in enumerate(zip(t, c, strict=True))}
    if len(lookup) != len(t):
        raise ValueError("存在重复股票日")
    folds, schedules = [], {name: {} for name in signals}
    for year in range(2017, int(days[-1][:4]) + 1):
        for month in (1, 4, 7, 10):
            start = f"{year}-{month:02}-01"
            stop = f"{year + 1}-01-01" if month == 10 else f"{year}-{month + 3:02}-01"
            begin = np.searchsorted(days, start)
            if begin >= len(days):
                continue
            train = kept[last[kept] < begin]
            gap = fast["growth"][train] - base["growth"][train]
            if not np.isfinite(gap).all():
                raise ValueError("历史配对未成熟")
            index = state[train] * size + c[train]
            n = np.bincount(index, minlength=8 * size).reshape(8, size)
            total = np.bincount(index, weights=np.clip(gap, -10., 10.), minlength=8 * size).reshape(8, size)
            folds.append(dict(start=start, pairs=len(train), last=str(days[last[train].max()]) if len(train) else None))
            for key, picks in signals.items():
                for day, orders in picks.items():
                    if not start <= day < stop:
                        continue
                    i = lookup[day, orders[0]["code"]]
                    item = choices(int(c[i]), int(state[i]), n, total)
                    item["recent"] = int(((c[train] == c[i]) &
                                          (t[train] >= np.searchsorted(days, f"{year-3}-{month:02}-01"))).sum())
                    schedules[key][day] = item
    complete = kept[last[kept] < len(days)]
    counts = np.bincount(c[complete], minlength=size)[np.unique(c)]
    summary = dict(samples=len(t), stocks=len(counts), complete=len(complete), median=float(np.median(counts)),
                   below20=int((counts < 20).sum()), folds=folds)
    return schedules, summary


def pairs(days: list[str], orders: dict, tape: Tape) -> dict:
    """期内两组均有结局的独立单次账户收益，未买到计零，未平仓两侧剔除。"""
    matched = {}
    for i, day in enumerate(days[:-1]):
        if day not in orders:
            continue
        values = {}
        for hold, rules in ((3, FAST), (5, RULES)):
            one = {day: orders[day]}
            run = replay(one, False, days[i:i + 10], tape, hold, account=rules)
            if run["remaining"] and i + 10 < len(days):
                run = replay(one, False, days[i:], tape, hold, account=rules)
            if run["remaining"]:
                break
            values[hold] = 100 * (run["ledger"][-1]["nav"] / CASH - 1)
        if len(values) == 2:
            matched[day] = values
    return matched


def checks(rows: dict) -> list[str]:
    """主组同时超过五个基准才具备后续验证资格。"""
    main, ref = rows["blend"], rows["original"]
    tests = {
        "笔数": main["closed"] >= 40,
        "改选次数": main["different"] >= 10,
        "净收益": main["total"] > max(0., *(r["total"] for k, r in rows.items() if k != "blend")),
        "高费收益": main["stress"] > max(0., *(r["stress"] for k, r in rows.items() if k != "blend")),
        "胜率": main["win"] >= ref["win"],
        "加速盈利占比": main["accelerated"] * ref["closed"] >= ref["accelerated"] * main["closed"],
        "回撤": main["drawdown"] >= -30,
        "独立收益差": main["delta"] > 0,
    }
    if main["start"].startswith("2024"):
        tests["2026 年"] = main["years"]["2026"] > 0
    return [name for name, ok in tests.items() if not ok]


def compare(days: list[str], tape: Tape, orders: dict, history: dict, reference: list) -> tuple[dict, dict]:
    """按完整日历模拟。两个统一组需重现原有撮合器的成交与逐日净值。"""
    picks = {d: orders[d] for d in days if d in orders}
    matched = pairs(days, picks, tape)
    results, records = {}, {}
    for name in NAMES:
        holds = {d: history[d][name] for d in picks}
        runs = []
        bought = set()
        for stress in (False, True):
            run, entries = simulate(days, picks, tape, stress, "base", horizons=holds)
            if not stress:
                bought = {entry["signal"] for entry in entries}
            if name == "original" and run != reference[int(stress)]:
                raise ValueError("原账户未复现")
            if name == "short":
                short = replay(picks, stress, days, tape, 3, account=FAST)
                if run["ledger"] != short["ledger"] or run["skipped"] != short["skipped"]:
                    raise ValueError("短持账户净值未复现")
                for x, y in zip(run["trades"], short["trades"], strict=True):
                    if any(x[k] != y[k] for k in ("entry", "exit", "code", "shares", "profit", "at_open")):
                        raise ValueError("短持成交未复现")
            runs.append(run)
        normal, high = runs
        trades = normal["trades"]
        cash = CASH
        for trade in trades:
            cash = verify_trade(tape, picks, trade, cash)
        row = summarize_run(normal)
        if abs(cash + normal["floating"] - row["balance"]) > .01:
            raise ValueError("成交与持仓未对平")
        month = monthly(normal["ledger"])
        month.pop("returns")
        counts = explain(days, picks, normal, tape)
        if len(bought) != counts["bought"]:
            raise ValueError("实际买入笔数不一致")
        deltas = [v[holds[d]] - v[5] for d, v in matched.items()]
        row.update(stress=summarize_run(high)["total"], accelerated=acceleration(tape, trades)["won"],
                   month=month, different=sum(holds[d] != history[d]["state"] for d in bought),
                   quick=sum(holds[d] == 3 for d in bought), orders=counts, delta=float(np.mean(deltas)))
        results[name] = row
        records[name] = runs
    samples = [history[d]["n"] for d in picks]
    recent = [history[d]["recent"] for d in picks]
    stats = dict(signals=len(picks), comparisons=len(matched), median=float(np.median(samples)),
                 enough=sum(n >= 12 for n in samples), recent_median=float(np.median(recent)),
                 recent_below20=sum(n < 20 for n in recent),
                 state_changes=sum(history[d]["blend"] != history[d]["state"] for d in picks))
    return dict(stats=stats, rows=results, failed=checks(results)), records


def study(root: Path) -> dict:
    """对齐冻结的长短两套退出标签，保留每个观察日的选择依据。"""
    source = gzip.decompress((root / "training-history" / f"{END}-{PARENT_LEDGER}.json.gz").read_bytes())
    if hashlib.sha256(source).hexdigest() != PARENT_LEDGER:
        raise ValueError("实验 29 账本已变化")
    archive = json.loads(source)
    for key, digest in ((FILE, SPEED_HASH), (SHORT_FILE, SHORT_HASH), ("anticipate-19.npz", INPUT_HASH)):
        if hashlib.sha256((root / key).read_bytes()).hexdigest() != digest:
            raise ValueError("冻结样本摘要不匹配")
    with np.load(root / "anticipate-19.npz", allow_pickle=False) as src:
        raw = {k: src[k] for k in ("days", "codes", "t", "c", "close", "opening", "prev", "status",
                                   "amount", "high", "low")}
    with np.load(root / FILE, allow_pickle=False) as speed, np.load(root / SHORT_FILE, allow_pickle=False) as short:
        if str(short["parent"]) != PARENT_LEDGER:
            raise ValueError("三日模型和原模型来源不一致")
        rows = short["rows"]
        ids = speed["ids"][rows]
        t, c = raw["t"][ids], raw["c"][ids]
        np.testing.assert_equal(speed["days"][rows], raw["days"][t])
        np.testing.assert_equal(speed["codes"][rows], raw["codes"][c])
        base = {k: speed[k][rows] for k in ("known", "stage", "growth")}
        fast = {k: short[k] for k in base}
    signals = {key: archive["plans"][key] for key in POOLS}
    schedules, stats = learn(raw, t, c, states(raw, t, c), base, fast, signals)
    tape = Tape(raw)
    refs = {(r["start"][:4], r["key"], r["stress"]): runs[0]
            for r, runs in zip(archive["results"], archive["records"], strict=True)}
    results, records = [], []
    for start, stop in PERIODS:
        days = [str(day) for day in raw["days"] if start <= day < stop]
        for pool in POOLS:
            reference = [refs[start, pool, stress] for stress in (False, True)]
            details, runs = compare(days, tape, signals[pool], schedules[pool], reference)
            results.append(dict(key=pool, start=start, **details))
            records.append(runs)
    qualified = {key: all(not r["failed"] for r in results if r["key"] == key) for key in POOLS}
    return dict(revision="personal-35", source=PARENT_LEDGER, end=END, short=SHORT_HASH, qualified=qualified,
                stats=stats, plans=schedules, results=results, records=records)


if __name__ == "__main__":
    save(study(DATA), DATA)
