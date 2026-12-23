"""对提前卖出进行账户归因，只按原账户当晚空仓状态放行信号。"""

import json
from pathlib import Path

from anticipate import Tape
from desk_replay import replay_desk, summarize
from holding_rotation import (
    activity,
    monthly_performance,
    period_summary,
    weekly_performance,
)
from period_rank import WINDOWS
from speed_train import DATA
from start_exit_study import failures, orders, paired, reviewer
from start_exit_train import frozen, save


def entries(run: dict, plan: dict) -> dict[str, str]:
    """按唯一首名信号还原买入日和代码，含未平仓交易。"""
    ledger = run["ledger"]
    return {
        row["day"]: plan[ledger[i - 1]["day"]][0]["code"]
        for i, row in enumerate(ledger)
        if row["bought"]
    }


def when_flat(plan: dict, base: dict) -> dict:
    """按信号当日收盘已知的原账户仓位过滤，不查看次日成交。"""
    return {
        r["day"]: plan[r["day"]]
        for r in base["ledger"]
        if not r["holding"] and r["day"] in plan
    }


def audit(tape: Tape, days: list[str], plan: dict) -> dict:
    """把原卖法、提前卖出但等待原仓位释放、自由再买的差额对平。"""
    base = replay_desk(days, plan, tape, record_actions=True)
    restricted = when_flat(plan, base)
    check = replay_desk(days, restricted, tape, record_actions=True)
    if any(check[k] != base[k] for k in ("ledger", "trades", "fees")):
        raise ValueError("屏蔽占仓信号后原账户未复现")
    original = entries(base, plan)
    initial = base["ledger"][-1]["nav"]
    result = {}
    for version in ("protect", "weak"):
        review = reviewer(tape, version, {})
        fixed = replay_desk(
            days, restricted, tape, record_actions=True, on_close=review
        )
        free = replay_desk(days, plan, tape, record_actions=True, on_close=review)
        if entries(fixed, plan) != original:
            raise ValueError("受限账户买入与原账户不同")
        final = entries(free, plan)
        mid = fixed["ledger"][-1]["nav"]
        end = free["ledger"][-1]["nav"]
        result[version] = {
            "original": initial,
            "fixed": mid,
            "free": end,
            "buys": len(original),
            "sale": round(mid - initial, 2),
            "replacement": round(end - mid, 2),
            "added": len(final.keys() - original.keys()),
            "lost": len(original.keys() - final.keys()),
        }
    return result


def protected(tape: Tape, days: list[str], plan: dict, stress: bool = False) -> dict:
    """加费或剔除信号时，重新生成同条件下的影子持仓。"""
    base = replay_desk(days, plan, tape, stress, record_actions=True)
    allowed = when_flat(plan, base)
    positions = []
    run = replay_desk(
        days,
        allowed,
        tape,
        stress,
        record_actions=True,
        on_close=reviewer(tape, "protect", {}, positions),
    )
    if entries(run, plan) != entries(base, plan):
        raise ValueError("压力路径买入未对齐")
    activity(run)
    if not stress:
        run["paired"] = paired(tape, days, positions, run["trades"])
    return run


def stress_test(tape: Tape, days: list[str], plan: dict, controls: list[dict]) -> dict:
    """去三笔按受限账户实际净盈利排序，重新撮合全部信号。"""
    normal = protected(tape, days, plan)
    high = protected(tape, days, plan, True)
    winners = sorted(
        (t for t in normal["trades"] if t["profit"] > 0), key=lambda t: -t["profit"]
    )
    omit = {t["signal"] for t in winners[:3]}
    reduced = protected(tape, days, {k: v for k, v in plan.items() if k not in omit})
    summary = summarize(normal)
    summary.update(stress=summarize(high)["total"], trimmed=summarize(reduced)["total"])
    ledger = normal["ledger"]
    result = {
        "summary": summary,
        "paired": normal["paired"],
        "nav": ledger[-1]["nav"],
        "week": period_summary(weekly_performance(ledger), "weeks"),
        "month": period_summary(monthly_performance(ledger), "months"),
    }
    result["failed"] = failures(result, controls)
    return result


def study(root: Path) -> dict:
    """复核三个区间的标准费率账本。"""
    ref, tape = frozen(root)
    plan = orders(tape, ref["daily"]["start_rank"])
    result = {}
    for window, start, stop in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if start <= d < stop]
        row = audit(tape, days, plan)
        controls = [
            ref["windows"][window][v]["summary"] for v in ("official", "start_rank")
        ]
        row["wait"] = stress_test(tape, days, plan, controls)
        if row["protect"]["fixed"] != row["wait"]["nav"]:
            raise ValueError("补充压力检验未复现原净值")
        result[window] = row
    return result


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / "start-exit-attribution-v2.json",
        json.dumps(result, allow_nan=False, indent=2).encode(),
    )
    for name, row in result.items():
        print(name, row["wait"])
