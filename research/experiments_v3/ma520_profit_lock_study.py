"""冻结买入首名，比较提前退出对胜率、资金和风险的影响。"""

import json
from pathlib import Path
from statistics import mean
from typing import NamedTuple

import numpy as np
from anticipate import Tape
from desk_replay import CloseReview, replay_desk
from golden_study import frozen, orders
from holding_rotation import account
from ma520_daily_hold_study import REPORT as PRIOR
from ma520_daily_hold_study import load_scores, reviewer
from ma520_hold_study import annual, compare
from ma520_profit_lock import FIELDS, META, MODELS, PANEL, PARENT, eligible
from ma520_review_study import PERIODS, RESULT, START
from ma520_train import DATA, digest, save

REPORT = "ma520-profit-lock-study-v3.json"
MODES = ("always", "win", "gain", "both", "weak", "due", "retreat", "plain")
BASE = "official.shorten"
CONTROLS = (BASE, "official")


class Signal(NamedTuple):
    """截至当晚的预测增量与阴线标记。"""

    win: float
    gain: float
    weak: bool


Scores = dict[tuple[str, str, int], Signal]


def predictions(root: Path, tape: Tape) -> Scores:
    """仅加载当季前推预测与当日阴线，不传递结算结果。"""
    meta = json.loads((root / META).read_bytes())
    for key, path in (("baseline", PARENT), ("source", RESULT), ("panel", PANEL)):
        if digest(root / path) != meta[key]:
            raise ValueError("首名、基准或预测版本不符")
    for name in MODELS:
        if (
            digest(root / f"ma520-profit-lock-{name}-2026Q4.txt")
            != meta["models"][name]["model"]
        ):
            raise ValueError("末季模型版本不符")
    with np.load(root / PANEL, allow_pickle=False) as p:
        for key in ("days", "codes"):
            np.testing.assert_array_equal(tape.raw[key], p[key])
        days = p["days"][p["t"]]
        mask = days >= START
        keys = zip(
            days[mask].tolist(),
            p["codes"][p["c"][mask]].tolist(),
            p["age"][mask].tolist(),
            strict=True,
        )
        win, gain = p["win"][mask], p["gain"][mask]
        weak = p["x"][mask, FIELDS.index("body")] < 0
        scores = dict(
            zip(
                keys,
                map(Signal, win.tolist(), gain.tolist(), weak.tolist()),
                strict=True,
            )
        )
    if len(scores) != len(win) or not np.isfinite([win, gain]).all():
        raise ValueError("重复或无效的前推预测")
    return scores


def protect(scores: Scores, baseline: CloseReview, mode: str) -> CloseReview:
    """触发日只提交卖单，延迟和交易成本由原撮合器处理。"""
    if mode not in MODES:
        raise ValueError("未知提前退出规则")

    def decide(pos: dict, day: str, i: int) -> None:
        baseline(pos, day, i)
        if not eligible(pos, i):
            return
        threshold = 1 + pos["risk"] / 100
        faded = (
            pos["peak"] >= threshold and pos["value"] < pos["entry_value"] * threshold
        )
        if mode in ("always", "plain"):
            if mode == "always" or faded:
                pos.update(trigger=day, reason="提前退出")
            return
        signal = scores[day, pos["code"], i - pos["entered"]]
        both = signal.win > 0 and signal.gain > 0
        if (
            (mode == "due" and both and pos["due"] == i + 1)
            or (mode == "retreat" and both and faded)
            or (mode == "win" and signal.win > 0)
            or (mode == "gain" and signal.gain > 0)
            or (mode == "both" and both)
            or (mode == "weak" and both and signal.weak)
        ):
            pos.update(trigger=day, reason="提前退出")

    return decide


def audit(
    tape: Tape, days: list[str], plan: dict, fn: CloseReview | None
) -> tuple[dict, dict]:
    """按真实平仓日期入账。未结持仓不纳入胜率。"""
    seen = set()

    def collect(pos: dict, day: str, i: int) -> None:
        if eligible(pos, i):
            seen.add(pos["signal"])
        if fn:
            fn(pos, day, i)

    run = replay_desk(days, plan, tape, on_close=collect)
    reasons = {}
    trades = {}
    for t in run["trades"]:
        r = reasons.setdefault(t["reason"], {"count": 0, "wins": 0, "gave_back": 0})
        won = t["profit"] > 0
        r["count"] += 1
        r["wins"] += int(won)
        r["gave_back"] += int(not won and t["signal"] in seen)
        trades[t["signal"], t["code"]] = won
    wins = [t["net"] for t in run["trades"] if t["profit"] > 0]
    losses = [t["net"] for t in run["trades"] if t["profit"] < 0]
    return {
        "avg_win": mean(wins) if wins else None,
        "avg_loss": mean(losses) if losses else None,
        "reasons": reasons,
        "wins": sum(trades.values()),
        "final": run["ledger"][-1]["nav"],
        "floating": run["floating"],
    }, trades


def pairing(base: dict, new: dict) -> dict:
    """以同一首名的信号日和股票匹配已平仓交易。"""
    common = base.keys() & new.keys()
    added = new.keys() - base.keys()
    lost = base.keys() - new.keys()
    return {
        "common": len(common),
        "saved": sum(new[k] and not base[k] for k in common),
        "spoiled": sum(base[k] and not new[k] for k in common),
        "added": len(added),
        "added_wins": sum(new[k] for k in added),
        "removed": len(lost),
        "removed_wins": sum(base[k] for k in lost),
    }


def verdict(windows: dict, years: dict, name: str, base: str) -> dict:
    """胜率必须提高，资金收益允许持平，不以减少交易换取胜率。"""
    failed = {}
    for period, group in windows.items():
        current, reference = group[name], group[base]
        a, b = current["summary"], reference["summary"]
        errors = compare(current, reference)
        if a["total"] == b["total"] and a["total"] > 0:
            errors.remove("收益")
        if a["win"] == b["win"] and "胜率" not in errors:
            errors.append("胜率")
        if a["closed"] < b["closed"] and "笔数" not in errors:
            errors.append("笔数")
        failed[period] = errors
    pairs = [(g[name], g[base]) for g in years["windows"].values()]
    wins = sum(a["win"] > b["win"] for a, b in pairs)
    double = sum(a["win"] > b["win"] and a["final"] > b["final"] for a, b in pairs)
    a, b = years["summary"][name], years["summary"][base]
    checks = {
        "中位期末": a["median"] < b["median"],
        "最差期末": a["min"] < b["min"],
        "双胜窗口": double <= len(pairs) / 2,
    }
    failed["annual"] = [k for k, v in checks.items() if v]
    return {
        "failed": failed,
        "wins": wins,
        "double": double,
        "passed": not any(failed.values()),
    }


def study(root: Path) -> dict:
    """重放两份对照与八种保护方式，逐段核对上一轮账户。"""
    _, tape = frozen(root)
    prior = json.loads((root / PRIOR).read_bytes())
    if prior["training"] != digest(root / PARENT):
        raise ValueError("上一轮续持模型不一致")
    plan = orders(tape, json.loads((root / RESULT).read_bytes())["plans"]["official"])
    scores = predictions(root, tape)
    baseline = reviewer(load_scores(root, tape), "shorten")
    methods = {"official": ("official", None), BASE: ("official", baseline)}
    for mode in MODES:
        methods[mode] = ("official", protect(scores, baseline, mode))
    calendar = tape.raw["days"].tolist()
    windows = {}
    for period, start, end in PERIODS:
        days = [d for d in calendar if start <= d < end]
        group = {}
        trades = {}
        for name, (_, fn) in methods.items():
            row = account(tape, days, plan, set(), False, on_close=fn)
            row["flat"] = row["actions"]["flat"] + row["actions"]["sell"]
            if name in CONTROLS and row != prior["windows"][period][name]:
                raise ValueError("原账户未复现")
            row["audit"], trades[name] = audit(tape, days, plan, fn)
            if len(trades[name]) != row["summary"]["closed"]:
                raise ValueError("平仓笔数不符")
            group[name] = row
        for mode in MODES:
            group[mode]["pairing"] = pairing(trades[BASE], trades[mode])
        windows[period] = group
    years = annual(tape, calendar, {"official": plan}, prior["years"], methods)
    for key, rows in [*years["windows"].items(), ("recent", years["recent"])]:
        expected = (
            prior["years"]["recent"]
            if key == "recent"
            else prior["years"]["windows"][key]
        )
        if any(rows[k] != expected[k] for k in CONTROLS):
            raise ValueError("原年度窗口未复现")
    checks = {k: {b: verdict(windows, years, k, b) for b in CONTROLS} for k in MODES}
    passed = [k for k in MODES if all(r["passed"] for r in checks[k].values())]
    return {
        "training": digest(root / META),
        "reference": digest(root / PRIOR),
        "windows": windows,
        "years": years,
        "checks": checks,
        "passed": passed,
    }


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / REPORT,
        json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False).encode(),
    )
    print(result["passed"])
