"""五二零复排的逐笔、单仓及年度滚动验证。"""

import json
from collections import Counter
from pathlib import Path

import numpy as np
from anticipate import Tape
from daily_strength_rotation import compare
from desk_replay import replay_desk, summarize
from golden_study import frozen, orders
from ma520_regime import OUTPUT, attribution, check, evaluate, ranks
from ma520_review import FILE_OUT, INFO, MODELS, START
from ma520_study import staggered
from ma520_train import DATA, META, digest, save

RESULT = "ma520-review-study-v1.json"
BASE = "direction_skip"
CONTROLS = (BASE, "joint", "official")
METHODS = ("review", "win", "risk", "pair", "better")
PERIODS = (
    ("early", START, "2024"),
    ("recent", "2024", "9999"),
    ("full", START, "9999"),
)


def select(win: np.ndarray, risk: np.ndarray) -> dict[str, int]:
    """原名次为最终同分顺序，主检验没有明确替代时保留第一名。"""
    if win.shape != risk.shape:
        raise ValueError("两组评分不对齐")
    a, b = ranks(win), ranks(risk)
    order = np.argsort(a + b, kind="stable")
    better = (win > win[0]) & (risk > risk[0])
    confirmed = better & (win > 0) & (risk > 0)
    review = 0
    if win[0] <= 0 and risk[0] <= 0 and confirmed.any():
        review = int(order[confirmed[order]][0])
    return {
        "review": review,
        "win": int(a.argmin()),
        "risk": int(b.argmin()),
        "pair": int(order[0]),
        "better": int(order[better[order]][0]) if better.any() else 0,
    }


def rebuild(root: Path, tape: Tape, prior: dict) -> dict:
    """从本地模型清单、冻结股票及逐季评分恢复当日候选。"""
    manifest = json.loads((root / INFO).read_bytes())
    for name, field in (
        (OUTPUT, "reference"),
        (META, "first_stage"),
        (FILE_OUT, "scores"),
    ):
        if digest(root / name) != manifest[field]:
            raise ValueError("复排实验文件已变化")
    for name in MODELS:
        if (
            digest(root / f"ma520-review-{name}-2026Q4.txt")
            != manifest["models"][name]["file"]
        ):
            raise ValueError("末季模型不一致")
    with np.load(root / FILE_OUT, allow_pickle=False) as b:
        for field in ("days", "codes"):
            np.testing.assert_array_equal(tape.raw[field], b[field])
        t, c, win, risk = (b[k] for k in ("t", "c", "win", "risk"))
    plans = {n: prior["plans"][n] for n in CONTROLS}
    plans.update({n: {} for n in METHODS})
    for i, day in enumerate(tape.raw["days"].tolist()):
        if day < "2019":
            continue
        lo, hi = np.searchsorted(t, [i, i + 1])
        codes = tape.raw["codes"][c[lo:hi]]
        if not len(codes):
            if day in plans[BASE]:
                raise ValueError("原首名遗漏")
            continue
        if (
            codes[0] != plans[BASE][day]
            or len(set(codes)) != len(codes)
            or len(codes) > 10
        ):
            raise ValueError("复排名单和原首名不符")
        if day < START:
            if not (np.isnan(win[lo:hi]).all() and np.isnan(risk[lo:hi]).all()):
                raise ValueError("预热期出现预测")
            for n in METHODS:
                plans[n][day] = plans[BASE][day]
        else:
            for n, j in select(win[lo:hi], risk[lo:hi]).items():
                plans[n][day] = str(codes[j])
    return plans


def diagnose(tape: Tape, calendar: list[str], signals: dict) -> dict:
    """单独启动，按已平仓实际收益率定位平均盈亏和延期损失。"""
    plan = orders(tape, {d: signals[d] for d in calendar if d in signals})
    run = replay_desk(calendar, plan, tape)
    trades = run["trades"]
    worst = min(trades, key=lambda x: x["net"])
    return {
        "summary": summarize(run),
        "breakdown": attribution(trades),
        "exit": dict(Counter(t["reason"] for t in trades)),
        "worst": worst,
        "deferred": sum(t["deferred"] for t in trades),
    }


def study(root: Path) -> dict:
    """检验历史分段、起点敏感度和带预热期的连续账户。"""
    _, tape = frozen(root)
    prior = json.loads((root / OUTPUT).read_bytes())
    plans = rebuild(root, tape, prior)
    regime = prior["strong"]
    calendar = sorted(regime)
    if calendar != [d for d in tape.raw["days"].tolist() if d >= "2019"]:
        raise ValueError("交易日历不同")
    diagnosis = {}
    for year in range(2019, 2027):
        diagnosis[str(year)] = diagnose(
            tape, [d for d in calendar if d.startswith(str(year))], plans[BASE]
        )
    for key, days in (
        ("early", [d for d in calendar if d < "2024"]),
        ("recent", [d for d in calendar if d >= "2024"]),
    ):
        details = diagnose(tape, days, plans[BASE])
        original = prior["windows"][key][BASE]["summary"]
        if any(original[k] != v for k, v in details["summary"].items()):
            raise ValueError("原始区间对照未复现")
        diagnosis[key] = details
    windows = {}
    for key, start, stop in PERIODS:
        days = [d for d in calendar if start <= d < stop]
        group = {}
        for name, picks in plans.items():
            row = evaluate(tape, days, picks, regime)
            if (
                key == "recent"
                and name in CONTROLS
                and row["summary"] != prior["windows"][key][name]["summary"]
            ):
                raise ValueError("近期对照无法复现")
            if name in METHODS:
                row["changes"] = sum(picks.get(d) != plans[BASE].get(d) for d in days)
                row["failed"] = check(row, group[BASE])
                if row["summary"]["total"] <= 0:
                    row["failed"].append("账户未盈利")
                row["official_failed"] = compare(row, group["official"])
                if row["signals"] != group[BASE]["signals"]:
                    raise ValueError("复排减少了信号日")
            group[name] = row
        windows[key] = group
    annual = {
        k: g
        for k, g in staggered(tape, plans, names=tuple(plans)).items()
        if k >= START
    }
    if len(annual) != 24:
        raise ValueError("一年窗口数异常")
    wins = {
        n: {
            b: sum(
                g[n]["win"] > g[b]["win"] and g[n]["total"] > g[b]["total"]
                for g in annual.values()
            )
            for b in (BASE, "official")
        }
        for n in METHODS
    }
    passed = [
        n
        for n in METHODS
        if wins[n][BASE] > 12 and all(not g[n]["failed"] for g in windows.values())
    ]
    promote = [
        n
        for n in passed
        if wins[n]["official"] > 12
        and all(not g[n]["official_failed"] for g in windows.values())
    ]
    linked = {n: evaluate(tape, calendar, plans[n], regime) for n in (BASE, *METHODS)}
    if linked[BASE]["summary"] != prior["windows"]["full"][BASE]["summary"]:
        raise ValueError("2019 起的连续账户未复现")
    return {
        "training": digest(root / INFO),
        "diagnosis": diagnosis,
        "windows": windows,
        "annual": annual,
        "wins": wins,
        "passed": passed,
        "promote": promote,
        "linked": linked,
        "plans": plans,
    }


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / RESULT,
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode(),
    )
    print(result["passed"], result["promote"])
