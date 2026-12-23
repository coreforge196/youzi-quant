"""对齐逆势补位的三日延期决策，冻结买入与风控，分离模型和到期规则的作用。"""

import json
from itertools import combinations
from math import comb
from pathlib import Path
from typing import NamedTuple

import numpy as np
from anticipate import Tape
from desk_replay import CloseReview, replay_desk
from golden_study import frozen, orders
from holding_rotation import account
from ma520_daily_hold_study import META as OLD_META
from ma520_daily_hold_study import REPORT as PRIOR
from ma520_daily_hold_study import load_scores, reviewer, sensitivity
from ma520_hold import MANIFEST, settle_path
from ma520_hold_study import annual, forecasts, verdict
from ma520_review_study import PERIODS, RESULT, START
from ma520_smart_exit import FILE, META, MODELS
from ma520_train import DATA, digest, save

REPORT = "ma520-smart-exit-study-v2.json"
SMART = "official.shorten"
MODES = ("fixed", "daily_gain", "daily_sign", "triple_gain", "triple", "gate", "cash")


class Vote(NamedTuple):
    """仅包含当晚可见的前推分数。"""

    daily_gain: float
    daily_sign: float
    triple_gain: float
    sign: float
    gate_gain: float
    gate_sign: float
    cash_gain: float
    cash_sign: float


Votes = dict[tuple[str, str], Vote]


EXTRA = ("one", "peak", "rescue", "guard")


def follow(tape: Tape, votes: Votes, mode: str) -> CloseReview:
    """追加对照只使用当晚收盘、既有持仓与已冻结评分。"""
    if mode not in EXTRA:
        raise ValueError("未知延长方式")

    def decide(pos: dict, day: str, i: int) -> None:
        if pos.get("trigger") or pos["deferred"]:
            return
        age = i - pos["entered"]
        if (
            mode == "guard"
            and 5 <= age <= 7
            and pos["due"] > i
            and pos["value"] < 1.04 * pos["entry_value"]
        ):
            pos.update(trigger=day, reason="延期保护")
            return
        if not eligible(pos, i):
            return
        if mode == "one":
            pos["due"] = i + (2 if extend(votes[day, pos["code"]], SMART) else 1)
            return
        bar = tape[day, pos["code"]]
        high = (
            pos["value"] / pos["entry_value"] >= pos["peak"] - 1e-10 and bar[1] > bar[2]
        )
        if not high and (mode == "peak" or not extend(votes[day, pos["code"]], SMART)):
            pos["due"] = i + 1

    return decide


def selection_audit(records: list[dict]) -> dict:
    """固定已结算快照与延长笔数，逐一计数同规模组合，不重排后续信号。"""
    closed = [r for r in records if r["net5"] is not None and r["net8"] is not None]
    gaps = [r["net8"] - r["net5"] for r in closed]
    chosen = [v for v, r in zip(gaps, closed, strict=True) if r["extend"][SMART]]
    count = comb(len(gaps), len(chosen))
    score = sum(chosen)
    totals = np.fromiter(
        (sum(v) for v in combinations(gaps, len(chosen))), dtype=float, count=count
    )
    return {
        "closed": len(closed),
        "kept": len(chosen),
        "total": count,
        "score": score,
        "at_least": int(np.sum(totals >= score - 1e-10)),
        "average": float(totals.mean()),
        "median": float(np.median(totals)),
    }


def predictions(root: Path, tape: Tape) -> Votes:
    """核对三份既有输入和新模型，仅提取到达延期门槛的决策分数。"""
    meta = json.loads((root / META).read_bytes())
    if (
        digest(root / FILE) != meta["panel"]
        or digest(root / MANIFEST) != meta["parent"]
    ):
        raise ValueError("延期训练文件不匹配")
    for name in MODELS:
        if (
            digest(root / f"ma520-smart-exit-{name}-2026Q4.txt")
            != meta["models"][name]["model"]
        ):
            raise ValueError("末季模型不符")
    daily = load_scores(root, tape)
    gains = forecasts(root, tape)
    with np.load(root / FILE, allow_pickle=False) as b:
        for name in ("days", "codes"):
            np.testing.assert_array_equal(b[name], tape.raw[name])
        days = b["days"][b["t"]]
        mask = (days >= START) & b["gate"]
        codes = b["codes"][b["c"][mask]]
        values = np.column_stack([b[k][mask] for k in MODELS])
    votes = {}
    for day, code, row in zip(
        days[mask].tolist(), codes.tolist(), values.tolist(), strict=True
    ):
        key = (day, code, 4)
        one = daily[key]
        votes[day, code] = Vote(one.gain, one.sign, gains[key], *row)
    if len(votes) != len(values) or not np.isfinite(list(votes.values())).all():
        raise ValueError("延期评分缺失或重复")
    return votes


def extend(v: Vote, mode: str) -> bool:
    """只在原本能延期的持仓中作二选一，同分不延期。"""
    if mode == "fixed":
        return False
    if mode == "daily_gain":
        return v.daily_gain > 0
    if mode == "daily_sign":
        return v.daily_sign > 0
    if mode == SMART:
        return v.daily_gain > 0 and v.daily_sign > 0
    if mode == "triple_gain":
        return v.triple_gain > 0
    if mode == "triple":
        return v.triple_gain > 0 and v.sign > 0
    if mode == "gate":
        return v.gate_gain > 0 and v.gate_sign > 0
    if mode == "cash":
        return v.cash_gain > 0 and v.cash_sign > 0
    raise ValueError("未知复核方式")


def eligible(pos: dict, i: int) -> bool:
    """撮合器在收盘检查完风险和延期门槛后才调用。"""
    return (
        i - pos["entered"] == 4
        and pos["due"] == i + 4
        and not pos.get("trigger")
        and not pos["deferred"]
    )


def review(
    votes: Votes, mode: str, *, reverse: tuple[str, str] | None = None
) -> CloseReview:
    """反转只用于事后敏感性分析，不复用变化前的后续仓位。"""

    def decide(pos: dict, day: str, i: int) -> None:
        if not eligible(pos, i):
            return
        key = (day, pos["code"])
        keep = False if mode == "fixed" else extend(votes[key], mode)
        if key == reverse:
            keep = not keep
        if not keep:
            pos["due"] = i + 1

    return decide


def decisions(
    tape: Tape, days: list[str], plan: dict, votes: Votes, expected: float
) -> list[dict]:
    """先完成截图版回放，再独立重算同一持仓两条卖出路径及逐次反转。"""
    snapshots = []
    choose = review(votes, SMART)

    def capture(pos: dict, day: str, i: int) -> None:
        if eligible(pos, i):
            snapshots.append((pos.copy(), i))
        choose(pos, day, i)

    run = replay_desk(days, plan, tape, on_close=capture)
    if run["ledger"][-1]["nav"] != expected:
        raise ValueError("截图策略未复现")
    trades = {t["signal"]: t for t in run["trades"]}
    records = []
    for pos, i in snapshots:
        key = (days[i], pos["code"])
        left, early = settle_path(tape, days, pos, i, i + 1)
        right, late = settle_path(tape, days, pos, i, i + 4)
        decisions = {mode: extend(votes[key], mode) for mode in (SMART, *MODES)}
        at, net = (right, late) if decisions[SMART] else (left, early)
        if at < len(days):
            actual = trades[pos["signal"]]
            if actual["exit"] != days[at] or actual["net"] != net:
                raise ValueError("独立持仓与原退出不一致")
        reverse = replay_desk(
            days, plan, tape, on_close=review(votes, SMART, reverse=key)
        )
        records.append(
            {
                "day": key[0],
                "code": key[1],
                "signal": pos["signal"],
                "votes": votes[key]._asdict(),
                "extend": decisions,
                "exit5": days[left] if left < len(days) else None,
                "exit8": days[right] if right < len(days) else None,
                "net5": early if left < len(days) else None,
                "net8": late if right < len(days) else None,
                "reversed": reverse["ledger"][-1]["nav"],
            }
        )
    return records


def study(root: Path) -> dict:
    """逐段、逐年与原始截图回测核对，所有变体采用同一份买入计划。"""
    _, tape = frozen(root)
    prior = json.loads((root / PRIOR).read_bytes())
    if prior["training"] != digest(root / OLD_META):
        raise ValueError("截图版训练清单不符")
    plan = orders(tape, json.loads((root / RESULT).read_bytes())["plans"]["official"])
    votes = predictions(root, tape)
    methods = {
        "official": ("official", None),
        SMART: ("official", reviewer(load_scores(root, tape), "shorten")),
    }
    methods.update({k: ("official", review(votes, k)) for k in MODES})
    methods.update({k: ("official", follow(tape, votes, k)) for k in EXTRA})
    calendar = tape.raw["days"].tolist()
    windows = {}
    for period, start, end in PERIODS:
        days = [d for d in calendar if start <= d < end]
        rows = {}
        for name, (_, fn) in methods.items():
            row = account(tape, days, plan, set(), False, on_close=fn)
            row["flat"] = row["actions"]["flat"] + row["actions"]["sell"]
            if name in ("official", SMART) and row != prior["windows"][period][name]:
                raise ValueError("原分段账户不符")
            run = replay_desk(days, plan, tape, on_close=fn)
            if name == SMART and run != replay_desk(
                days, plan, tape, on_close=review(votes, SMART)
            ):
                raise ValueError("截图版交易明细不符")
            row["final"] = run["ledger"][-1]["nav"]
            row["floating"] = run["floating"]
            row["wins"] = sum(t["profit"] > 0 for t in run["trades"])
            row["extended"] = sum(t["extended"] for t in run["trades"])
            rows[name] = row
        windows[period] = rows
    years = annual(tape, calendar, {"official": plan}, prior["years"], methods)
    tests = sensitivity(tape, calendar, plan, methods, years, names=tuple(methods))
    for k, group in [*years["windows"].items(), ("recent", years["recent"])]:
        expected = (
            prior["years"]["recent"] if k == "recent" else prior["years"]["windows"][k]
        )
        if group[SMART] != expected[SMART]:
            raise ValueError("截图版年度结果不符")
    for k in ("official", SMART):
        if tests["summary"][k] != prior["sensitivity"]["summary"][k]:
            raise ValueError("原版压力测试不符")
    decisions_full = decisions(
        tape,
        [d for d in calendar if d >= START],
        plan,
        votes,
        windows["full"][SMART]["final"],
    )
    recent = years["recent"][SMART]
    decisions_recent = decisions(
        tape,
        [d for d in calendar if recent["start"] <= d <= recent["end"]],
        plan,
        votes,
        recent["final"],
    )
    checks = {
        k: {b: verdict(windows, years, k, b) for b in (SMART, "official")}
        for k in (*MODES, *EXTRA)
    }
    passed = [k for k, pair in checks.items() if all(c["passed"] for c in pair.values())]
    return {
        "training": digest(root / META),
        "prior": digest(root / PRIOR),
        "windows": windows,
        "years": years,
        "sensitivity": tests,
        "decisions": decisions_full,
        "selection": selection_audit(decisions_full),
        "recent_decisions": decisions_recent,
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
