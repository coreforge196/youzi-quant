"""同一单仓条件下对照直接再买、等待与模型过滤。"""

import hashlib
import json
import math
from pathlib import Path

from anticipate import Tape
from desk_replay import replay_desk, summarize
from holding_rotation import (
    activity,
    monthly_performance,
    period_summary,
    weekly_performance,
)
from reentry_train import SCORES, TARGETS, YEAR
from speed_train import DATA
from start_exit_audit import entries, when_flat
from start_exit_study import orders, reviewer
from start_exit_train import REFERENCE, frozen, save

CONTROLS = ("official", "start_rank", "protect", "wait")
VARIANTS = ("edge", "growth", "both")
METHODS = CONTROLS + VARIANTS + tuple("all_" + k for k in VARIANTS)
WINDOWS = (("early", YEAR, "2024"), ("recent", "2024", "9999"), ("full", YEAR, "9999"))


def screen(plan: dict, shadow: dict, method: str, scores: dict) -> dict:
    """放行判断仅依赖当晚分数和影子在当晚的持仓。"""
    if method not in METHODS:
        raise ValueError("未知再入场规则")
    if method in CONTROLS[:-1]:
        return plan
    eligible = {} if method.startswith("all_") else when_flat(plan, shadow)
    if method == "wait":
        return eligible
    key = method.removeprefix("all_")
    required = TARGETS if key == "both" else (key,)
    for day, order in plan.items():
        if day in eligible:
            continue
        if all(scores[day][name] > 0 for name in required):
            eligible[day] = order
    return eligible


def run_path(
    tape: Tape, days: list[str], plan: dict, method: str, scores: dict, stress: bool
) -> dict:
    """每条压力路径重建同费用、同信号的影子持仓，不共享事后交易表。"""
    shadow = replay_desk(days, plan, tape, stress, record_actions=True)
    allowed = screen(plan, shadow, method, scores)
    if method in ("official", "start_rank"):
        run = shadow
    else:
        run = replay_desk(
            days,
            allowed,
            tape,
            stress,
            record_actions=True,
            on_close=reviewer(tape, "protect", {}),
        )
    activity(run)
    if method == "wait" and entries(run, plan) != entries(shadow, plan):
        raise ValueError("等待账户没有复现原买入")
    if any(t["exit"] <= (t["trigger"] or t["entry"]) for t in run["trades"]):
        raise ValueError("退出时序异常")
    run["accepted"] = len(allowed)
    return run


def evaluate(
    tape: Tape, days: list[str], plan: dict, method: str, scores: dict
) -> dict:
    """完整账本独立重算，压力测试只保留扣费收益。"""
    normal = run_path(tape, days, plan, method, scores, False)
    stress = run_path(tape, days, plan, method, scores, True)
    winners = sorted(
        (t for t in normal["trades"] if t["profit"] > 0), key=lambda t: -t["profit"]
    )
    omit = {t["signal"] for t in winners[:3]}
    reduced = {d: v for d, v in plan.items() if d not in omit}
    trimmed = run_path(tape, days, reduced, method, scores, False)
    summary = summarize(normal)
    summary.update(
        stress=summarize(stress)["total"], trimmed=summarize(trimmed)["total"]
    )
    ledger = normal["ledger"]
    return {
        "summary": summary,
        "nav": ledger[-1]["nav"],
        "accepted": normal["accepted"],
        "buys": entries(normal, plan),
        "trades": normal["trades"],
        "week": period_summary(weekly_performance(ledger), "weeks"),
        "month": period_summary(monthly_performance(ledger), "months"),
    }


def compare(row: dict, group: dict) -> None:
    """只按登记的四个对照判定，各失败原因同时保留。"""
    buys = row["buys"].keys()
    wait = group["wait"]["buys"].keys()
    row.update(added=len(buys - wait), lost=len(wait - buys))
    summary = row["summary"]
    failed = []
    if summary["closed"] < 30:
        failed.append("平仓不足30笔")
    if len(buys ^ wait) < 10:
        failed.append("买入日变化不足10天")
    if min(summary["stress"], summary["trimmed"]) <= 0:
        failed.append("压力未通过")
    for field, label in (("total", "净收益"), ("win", "胜率"), ("drawdown", "回撤")):
        bound = max(group[k]["summary"][field] for k in CONTROLS)
        value = summary[field]
        if value is None or value < bound or (field == "total" and value == bound):
            failed.append(label)
    row["failed"] = failed


def verify_controls(root: Path, group: dict) -> None:
    """近期区间与上轮完全相同，逐项核对交易、收益和周月。"""
    prior = json.loads((root / "start-exit-results-v2.json").read_bytes())["windows"][
        "recent"
    ]
    prior["wait"] = json.loads((root / "start-exit-attribution-v2.json").read_bytes())[
        "recent"
    ]["wait"]
    for name in CONTROLS:
        row = group[name]
        if any(row[k] != prior[name][k] for k in ("week", "month", "nav")):
            raise ValueError("近期净值或周月不一致")
        for k in (
            "total",
            "win",
            "drawdown",
            "closed",
            "remaining",
            "stress",
            "trimmed",
        ):
            if row["summary"][k] != prior[name]["summary"][k]:
                raise ValueError(f"{name} 对照未复现 {k}")
        if name != "wait" and row["trades"] != prior[name]["trades"]:
            raise ValueError("逐笔成交不一致")


def study(root: Path) -> dict:
    """仅在首名、季度边界和模型文件均核验后运行。"""
    ref, tape = frozen(root)
    blob = (root / SCORES).read_bytes()
    data = json.loads(blob)
    scores = data["predictions"]
    if data["source"] != REFERENCE or scores.keys() != {
        d for d in ref["daily"]["start_rank"] if d >= YEAR
    }:
        raise ValueError("首名日期或版本不一致")
    for key in TARGETS:
        meta = data["training"][key]
        model = root / f"research-reentry-{key}-2026Q4.txt"
        if hashlib.sha256(model.read_bytes()).hexdigest() != meta["last_model"]:
            raise ValueError("研究模型版本不一致")
        if any(f["last"] >= f["start"] for f in meta["folds"]) or any(
            not math.isfinite(s[key]) for s in scores.values()
        ):
            raise ValueError("标签越界或分数异常")
    plans = {k: orders(tape, ref["daily"][k]) for k in CONTROLS[:2]}
    windows = {}
    for name, start, stop in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if start <= d < stop]
        group = {}
        for method in METHODS:
            plan = plans["official" if method == "official" else "start_rank"]
            selected = {d: plan[d] for d in days if d in plan}
            row = evaluate(tape, days, selected, method, scores)
            if method not in CONTROLS:
                compare(row, group)
            group[method] = row
        if name == "recent":
            verify_controls(root, group)
        windows[name] = group
    passed = {
        m: all(not windows[w][m]["failed"] for w in ("early", "recent"))
        for m in METHODS
        if m not in CONTROLS
    }
    return {
        "scores_sha256": hashlib.sha256(blob).hexdigest(),
        "windows": windows,
        "passed": passed,
    }


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / "reentry-results-v1.json",
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
    print(result["passed"])
