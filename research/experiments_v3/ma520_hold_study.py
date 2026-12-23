"""冻结首名下的动态续持、同笔差额和滚动一年资金检验。"""

import json
from pathlib import Path
from statistics import mean, median

import numpy as np
from anticipate import Tape
from desk_replay import CloseReview, replay_desk, summarize
from golden_study import frozen, orders
from holding_rotation import account
from ma520_goal import OUTPUT, aggregate, outcome
from ma520_hold import (
    AGES,
    DATA,
    MANIFEST,
    PANEL,
    RESULT,
    SOURCES,
    digest,
    profitable,
    save,
    settle_path,
)
from ma520_reinvest import FILE, META
from ma520_review_study import BASE, PERIODS

MODES = {"base": (), "first": (4,), "second": (7,), "both": AGES}
REPORT = "ma520-hold-study-v2.json"
Scores = dict[tuple[str, str, int], float]


def forecasts(root: Path, tape: Tape, *, reinvest: bool = False) -> Scores:
    """撮合层只接收决策日和分数，不接收标签及其可知日。"""
    file, panel, kind = (
        (META, FILE, "reinvest") if reinvest else (MANIFEST, PANEL, "hold")
    )
    manifest = json.loads((root / file).read_bytes())
    if reinvest and manifest["parent"] != digest(root / MANIFEST):
        raise ValueError("两套续持样本版本不符")
    if digest(root / panel) != manifest["panel"] or manifest["source"] != digest(
        root / RESULT
    ):
        raise ValueError("配对文件或首名版本不符")
    for age, item in manifest["models"].items():
        if digest(root / f"ma520-{kind}-{age}-2026Q4.txt") != item["model"]:
            raise ValueError("续持模型版本不符")
    with np.load(root / panel, allow_pickle=False) as b:
        days = tape.raw["days"][b["t"]]
        codes = tape.raw["codes"][b["code"]]
        mask = days >= "2020"
        values = b["score"][mask]
        keys = zip(
            days[mask].tolist(),
            codes[mask].tolist(),
            b["age"][mask].tolist(),
            strict=True,
        )
        scores = dict(zip(keys, values.tolist(), strict=True))
    if len(scores) != len(values) or not np.isfinite(values).all():
        raise ValueError("决策日评分重复或缺失")
    return scores


def reviewer(scores: Scores, mode: str) -> CloseReview | None:
    """在既有止损与跟踪止盈之后复核，持仓年龄用账户交易日计算。"""
    ages = (4,) if mode == "veto" else MODES[mode]
    if not ages:
        return None

    def review(pos: dict, day: str, i: int) -> None:
        age = i - pos["entered"]
        if (
            age not in ages
            or pos.get("trigger")
            or pos["deferred"]
            or not profitable(pos)
        ):
            return
        if mode == "veto" and pos["due"] <= i + 1:
            return
        key = (day, pos["code"], age)
        if key not in scores:
            raise ValueError(f"缺少续持评分 {key}")
        pos["due"] = i + (4 if scores[key] > 0 else 1)

    return review


def paired(tape: Tape, days: list[str], plan: dict, *, extra_days: int = 3) -> dict:
    """先冻结原账户的持仓，再对到期前仍盈利的仓位原样复制两次。"""
    if extra_days < 1:
        raise ValueError("延期至少一个交易日")
    snapshots = []

    def capture(pos: dict, day: str, i: int) -> None:
        if i - pos["entered"] in AGES and pos["due"] == i + 1 and profitable(pos):
            snapshots.append((pos.copy(), i))

    run = replay_desk(days, plan, tape, on_close=capture)
    trades = {t["signal"]: t for t in run["trades"]}
    deltas = []
    for pos, i in snapshots:
        sold, base = settle_path(tape, days, pos, i, i + 1)
        later, extended = settle_path(tape, days, pos, i, i + 1 + extra_days)
        if sold < len(days):
            trade = trades[pos["signal"]]
            if trade["exit"] != days[sold] or trade["net"] != base:
                raise ValueError("同一持仓到期卖法未复现")
        if max(sold, later) < len(days):
            deltas.append(extended - base)
    return {
        "closed": len(deltas),
        "unresolved": len(snapshots) - len(deltas),
        "positive": sum(d > 0 for d in deltas),
        "negative": sum(d < 0 for d in deltas),
        "mean": mean(deltas) if deltas else None,
        "median": median(deltas) if deltas else None,
    }


def compare(row: dict, base: dict) -> list[str]:
    """和同源、现行账户分别比较，所有预设条件逐项列出。"""
    a, b = row["summary"], base["summary"]
    checks = {
        "收益": a["total"] <= max(0, b["total"]),
        "胜率": a["win"] is None or a["win"] < b["win"],
        "回撤": a["drawdown"] < b["drawdown"],
        "空仓": row["flat"] > base["flat"],
        "笔数": a["closed"] < 30,
        "加费": a["stress"] <= 0,
        "去三笔": a["trimmed"] <= 0,
    }
    return [key for key, fail in checks.items() if fail]


def annual(
    tape: Tape,
    days: list[str],
    plans: dict,
    ref: dict,
    methods: dict,
    *,
    new_plans: tuple[str, ...] = (),
) -> dict:
    """复用上轮 72 个整年起点与最近一年，逐个对账。"""
    if len(ref["windows"]) != 72:
        raise ValueError("年度窗口不全")
    result = {}
    for k, expected in [*ref["windows"].items(), ("recent", ref["recent"])]:
        start = expected["official"]["start"]
        stop = expected["official"]["end"]
        year = days[tape.days[start] : tape.days[stop] + 1]
        group = {}
        for key, (source, fn) in methods.items():
            run = replay_desk(year, plans[source], tape, on_close=fn)
            stats = summarize(run)
            row = {
                **outcome(run["ledger"]),
                **{f: stats[f] for f in ("win", "total", "closed", "drawdown")},
            }
            if fn is None and source not in new_plans and row != expected[source]:
                raise ValueError("原年度账户未复现")
            group[key] = row
        result[k] = group
    recent = result.pop("recent")
    summary = {k: aggregate([g[k] for g in result.values()]) for k in methods}
    return {"recent": recent, "summary": summary, "windows": result}


def verdict(
    windows: dict,
    years: dict,
    name: str,
    base: str,
    *,
    allow_equal_median: bool = False,
) -> dict:
    """年度检验与分段口径共同决定是否留下待验证方案。"""
    failed = {k: compare(g[name], g[base]) for k, g in windows.items()}
    wins = sum(
        g[name]["final"] > g[base]["final"] and g[name]["win"] > g[base]["win"]
        for g in years["windows"].values()
    )
    a, b = years["summary"][name], years["summary"][base]
    checks = {
        "中位期末": a["median"] < b["median"]
        if allow_equal_median
        else a["median"] <= b["median"],
        "最差期末": a["min"] < b["min"],
        "双胜窗口": wins <= 36,
    }
    failed["annual"] = [k for k, v in checks.items() if v]
    return {"wins": wins, "failed": failed, "passed": not any(failed.values())}


def study(root: Path) -> dict:
    """同一信号与本金，改变卖点后重放整个账户。"""
    _, tape = frozen(root)
    parent = json.loads((root / RESULT).read_bytes())
    reference = json.loads((root / OUTPUT).read_bytes())
    if reference["source"] != digest(root / RESULT):
        raise ValueError("年度结果版本错误")
    scores = forecasts(root, tape)
    plans = {s: orders(tape, parent["plans"][s]) for s in SOURCES}
    methods = {s + "." + m: (s, reviewer(scores, m)) for s in SOURCES for m in MODES}
    adjusted = forecasts(root, tape, reinvest=True)
    if scores.keys() != adjusted.keys():
        raise ValueError("两版决策时间不一致")
    methods[BASE + ".reinvest"] = (BASE, reviewer(adjusted, "both"))
    methods[BASE + ".veto"] = (BASE, reviewer(scores, "veto"))
    methods[BASE + ".adjusted_veto"] = (BASE, reviewer(adjusted, "veto"))
    calendar = tape.raw["days"].tolist()
    windows = {}
    differences = {}
    for k, start, stop in PERIODS:
        days = [d for d in calendar if start <= d < stop]
        group = {}
        differences[k] = {}
        for name, (source, fn) in methods.items():
            plan = {d: plans[source][d] for d in days if d in plans[source]}
            row = account(tape, days, plan, set(), False, on_close=fn)
            row["flat"] = row["actions"]["flat"] + row["actions"]["sell"]
            if fn is None:
                baseline = parent["windows"][k][source]
                if any(baseline[f] != v for f, v in row.items()):
                    raise ValueError("原分段账户对账失败")
                differences[k][source] = paired(tape, days, plan)
            group[name] = row
        windows[k] = group
    years = annual(tape, calendar, plans, reference, methods)
    checks = {}
    for name, (source, fn) in methods.items():
        if fn:
            checks[name] = {
                "same": verdict(windows, years, name, source + ".base"),
                "official": verdict(windows, years, name, "official.base"),
            }
    passed = [n for n, v in checks.items() if v["same"]["passed"]]
    promote = [n for n in passed if checks[n]["official"]["passed"]]
    return {
        "windows": windows,
        "differences": differences,
        "years": years,
        "checks": checks,
        "passed": passed,
        "promote": promote,
        "training": digest(root / MANIFEST),
        "reinvest": digest(root / META),
        "annual_reference": digest(root / OUTPUT),
    }


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / REPORT,
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
    print(result["passed"], result["promote"])
