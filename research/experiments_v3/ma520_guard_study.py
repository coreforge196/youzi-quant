"""单仓保护的前推回放。只按上一收盘账户状态更换次日的唯一首名。"""

import json
from itertools import groupby
from pathlib import Path
from statistics import median

import numpy as np
from anticipate import Tape
from desk_replay import EntrySwitch, replay_desk, summarize
from golden_study import frozen, orders
from holding_rotation import account
from ma520_goal import OUTPUT as REFERENCE
from ma520_goal import aggregate, outcome
from ma520_guard_train import (
    DATA,
    LAG,
    META,
    MODELS,
    PANEL,
    RESULT,
    SOURCES,
    START,
    VIEWS,
    digest,
    save,
    sources,
)
from ma520_hold_study import verdict
from ma520_regime import ranks
from ma520_review_study import CONTROLS, PERIODS

REPORT = "ma520-guard-study-v2.json"
ROUTES = ("simple", "growth_score", "safe", "blend")
ATTACK = ("market", "lag_fill")


def choose(codes: np.ndarray, amount: np.ndarray, pred: dict) -> dict:
    """相同股票每个来源只投一份分数，同股取均值再排名。"""
    unique, idx, counts = np.unique(codes, return_inverse=True, return_counts=True)
    scores = {k: np.bincount(idx, weights=pred[k]) / counts for k in MODELS}
    if not all(np.isfinite(x).all() for x in scores.values()):
        raise ValueError("缺失前推打分")
    growth, loss = scores["growth"], scores["loss"]

    def first(priority: np.ndarray) -> int:
        return int(unique[np.lexsort((unique, -amount[unique], -growth, priority))[0]])

    return {
        "simple": first(-scores["simple"]),
        "growth_score": first(-growth),
        "safe": first(loss),
        "blend": first(ranks(growth) + ranks(-loss)),
    }


def recommendations(root: Path, tape: Tape) -> dict:
    """仅加载预测和信号时点，不允许读取后续收益。"""
    meta = json.loads((root / META).read_bytes())
    if digest(root / PANEL) != meta["panel"] or any(
        digest(root / key) != value for key, value in meta["sources"].items()
    ):
        raise ValueError("首名或训练输入版本不符")
    for key, info in meta["models"].items():
        if digest(root / f"ma520-guard-{key}-2026Q4.txt") != info["model"]:
            raise ValueError("模型文件版本不符")
    with np.load(root / PANEL, allow_pickle=False) as b:
        for key in ("days", "codes"):
            np.testing.assert_array_equal(b[key], tape.raw[key])
        t, c = b["t"], b["c"]
        pred = {k: b["pred_" + k] for k in MODELS}
    plans = sources(root)
    plans.update({key: {} for key in ROUTES})
    for i, day in enumerate(tape.raw["days"].tolist()):
        if day < START:
            continue
        lo, hi = np.searchsorted(t, [i, i + 1])
        if lo == hi:
            raise ValueError("没有首名")
        picks = choose(
            c[lo:hi], tape.raw["amount"][i], {k: x[lo:hi] for k, x in pred.items()}
        )
        for k, j in picks.items():
            plans[k][day] = str(tape.raw["codes"][j])
    return {k: orders(tape, p) for k, p in plans.items()}


def protect(backup: dict) -> EntrySwitch:
    """权衡只使用上一个收盘时点的数据。未成交不改变已平仓连亏数。"""

    def route(signal: str, nav: int, peak: int, losses: int) -> list[dict] | None:
        if losses >= 2 or nav * 10 <= peak * 9:
            return backup[signal]
        return None

    return route


def streak(trades: list[dict]) -> int:
    """最长连续亏损按平仓顺序计数。"""
    return max(
        (
            len(list(g))
            for loss, g in groupby(trades, lambda t: t["profit"] < 0)
            if loss
        ),
        default=0,
    )


def audit(run: dict, primary: dict) -> dict:
    """将峰值到期末拆为峰后已平仓新交易、期末浮动及原持仓变化。"""
    ledger = run["ledger"]
    peak = max(ledger, key=lambda row: row["nav"])
    high = max(ledger[0]["before"], peak["nav"])
    since = peak["day"] if peak["nav"] >= high else ""
    trades = run["trades"]
    later = [t for t in trades if t["entry"] > since]
    profit = round(sum(t["profit"] for t in later), 2)
    final = ledger[-1]["nav"]
    return {
        "peak_day": since,
        "peak": high,
        "final": final,
        "giveback": 100 * (final / high - 1),
        "new_closed": len(later),
        "new_profit": profit,
        "floating": run["floating"],
        "prior_change": round(final - high - profit - run["floating"], 2),
        "streak": streak(trades),
        "replacements": sum(
            primary[t["signal"]][0]["code"] != t["code"] for t in trades
        ),
    }


def annual_row(
    tape: Tape, days: list[str], plan: dict, switch: EntrySwitch | None
) -> dict:
    """每个窗口从四万元空仓开始，窗口内重新形成保护信号。"""
    run = replay_desk(days, plan, tape, entry_switch=switch)
    stats = summarize(run)
    annual = {
        **outcome(run["ledger"]),
        **{k: stats[k] for k in ("total", "closed", "win", "drawdown")},
    }
    return {**annual, **audit(run, plan)}


def annual(tape: Tape, methods: dict, refs: dict) -> dict:
    """沿用同一组起点，并逐项核对六份基准的年度净值。"""
    calendar = tape.raw["days"].tolist()
    results = {}
    base = refs["official"]
    for start, group in [*base["windows"].items(), ("recent", base["recent"])]:
        sample = group["official"]
        days = calendar[tape.days[sample["start"]] : tape.days[sample["end"]] + 1]
        rows = {}
        for name, (plan, switch) in methods.items():
            row = annual_row(tape, days, plan, switch)
            if name in SOURCES:
                ref = refs[name]
                expected = (
                    ref["recent"] if start == "recent" else ref["windows"][start]
                )[name]
                if any(row[k] != v for k, v in expected.items()):
                    raise ValueError("未保护的一年窗口未复现")
            rows[name] = row
        results[start] = rows
    recent = results.pop("recent")
    if len(results) != 72:
        raise ValueError("滚动窗口不完整")
    summary = {}
    for name in methods:
        rows = [g[name] for g in results.values()]
        warm = [g[name] for start, g in results.items() if start >= "2021"]
        if len(warm) != 60:
            raise ValueError("六组共同观察窗口不符")
        summary[name] = {
            **aggregate(rows),
            "later_median": median(row["final"] for row in warm),
            "giveback": median(row["giveback"] for row in rows),
            "worst_streak": max(row["streak"] for row in rows),
        }
    return {"windows": results, "recent": recent, "summary": summary}


def study(root: Path) -> dict:
    """固定原首名与卖法，比较账户保护和不切换的直接排名。"""
    _, tape = frozen(root)
    plans = recommendations(root, tape)
    methods = {k: (v, None) for k, v in plans.items()}
    for key in ATTACK:
        for backup in ("joint", "blend"):
            methods[key + "_" + backup] = (plans[key], protect(plans[backup]))
    view, lag, baseline, reference = (
        json.loads((root / k).read_bytes()) for k in (VIEWS, LAG, RESULT, REFERENCE)
    )
    if reference["source"] != digest(root / RESULT):
        raise ValueError("基线版本不符")
    refs = {
        n: reference if n in CONTROLS else (lag if n == "lag_fill" else view)["years"]
        for n in SOURCES
    }
    calendar = tape.raw["days"].tolist()
    windows = {}
    for key, start, end in PERIODS:
        days = [d for d in calendar if start <= d < end]
        rows = {}
        for name, (plan, switch) in methods.items():
            row = account(tape, days, plan, set(), False, entry_switch=switch)
            row["flat"] = row["actions"]["sell"] + row["actions"]["flat"]
            row["audit"] = audit(
                replay_desk(days, plan, tape, entry_switch=switch), plan
            )
            if name in SOURCES:
                ref = (
                    baseline
                    if name in CONTROLS
                    else (lag if name == "lag_fill" else view)
                )
                if row["summary"] != ref["windows"][key][name]["summary"]:
                    raise ValueError("分段对照不符")
            rows[name] = row
        windows[key] = rows
    years = annual(tape, methods, refs)
    checks = {}
    passed = []
    for name in methods:
        if name in SOURCES:
            continue
        source = next((s for s in ATTACK if name.startswith(s + "_")), "joint")
        checks[name] = {}
        for benchmark in dict.fromkeys((source, *CONTROLS)):
            result = verdict(windows, years, name, benchmark)
            summary = years["summary"]
            if summary[name]["later_median"] <= summary[benchmark]["later_median"]:
                result["failed"]["annual"].append("2021年后中位期末")
                result["passed"] = False
            checks[name][benchmark] = result
        if checks[name][source]["passed"]:
            passed.append(name)
    promote = [k for k in passed if all(r["passed"] for r in checks[k].values())]
    return {
        "checks": checks,
        "passed": passed,
        "promote": promote,
        "windows": windows,
        "years": years,
        "training": digest(root / META),
        "annual_reference": digest(root / REFERENCE),
    }


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / REPORT,
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode(),
    )
    print(result["passed"], result["promote"])
