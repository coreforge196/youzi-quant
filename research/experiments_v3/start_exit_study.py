"""冻结启动排序首名，复核三种独立卖法和模型确认对单仓账本的影响。"""

import hashlib
import json
import math
from collections import Counter
from pathlib import Path

from anticipate import Tape
from desk_replay import replay_desk, summarize
from fill_factor_audit import stats
from holding_rotation import account, activity
from period_rank import WINDOWS
from speed_train import DATA
from start_exit_train import (
    ACTIONS,
    REFERENCE,
    TRAINING,
    adjust,
    decision,
    finish,
    frozen,
    save,
)
from youzi_quant.services.short_portfolio import CASH

VERSIONS = ("official", "start_rank", *ACTIONS, "rules", "learned")


def orders(tape: Tape, signals: dict) -> dict:
    """从冻结日和代码还原当日价格，不读取未来能否买入。"""
    result = {}
    for day, code in signals.items():
        bar = tape.get((day, code))
        if not bar or not bar[3] or bar[4] or not 1 <= bar[1] <= 10:
            raise ValueError(f"{day} 信号日报价或状态不符")
        result[day] = [{"day": day, "code": code, "price": bar[1], "risk": 3}]
    return result


def reviewer(tape: Tape, version: str, scores: dict, positions: list | None = None):
    """只决策，不查看备选路径何时卖出。配对分析在账户重放结束后进行。"""
    if version in ("official", "start_rank"):
        return None
    if version not in VERSIONS:
        raise ValueError("未知卖点规则")

    def on_close(pos: dict, day: str, i: int) -> None:
        action = decision(tape, day, pos, i)
        if not action or version not in (action, "rules", "learned"):
            return
        if version == "learned":
            key = pos["signal"], pos["code"], day, action
            if not scores.get(key, 0) > 0:
                return
        if positions is not None:
            positions.append((i, action, pos.copy()))
        adjust(pos, day, action)

    return on_close


def paired(tape: Tape, days: list[str], positions: list, trades: list) -> dict:
    """用实际买入的同一手数和成本复原旧卖法，与账户真实模拟卖出对比。"""
    realized = {t["signal"]: t for t in trades}
    counts = Counter()
    delta = []
    shifts = []
    missing = unchanged = 0
    for i, action, pos in positions:
        counts[action] += 1
        _, old = finish(tape, days, i, pos)
        new = realized.get(pos["signal"])
        if not old or not new:
            missing += 1
            continue
        if (old["entry"], old["shares"], old["code"]) != (
            new["entry"],
            new["shares"],
            new["code"],
        ):
            raise ValueError("配对买入不同")
        if (old["exit"], old["at_open"]) == (new["exit"], new["at_open"]):
            unchanged += 1
            continue
        delta.append(new["net"] - old["net"])
        shifts.append(new["held"] - old["held"])
    return {
        "actions": dict(counts),
        "changed": stats(delta),
        "unchanged": unchanged,
        "pending": missing,
        "holding_change": sum(shifts),
    }


def calculate(
    tape: Tape, days: list[str], plan: dict, version: str, scores: dict
) -> dict:
    """重用原版费用、净值、去三笔和月周统计，同时核对逐笔成交路径。"""
    picks = {d: plan[d] for d in days if d in plan}
    result = account(
        tape, days, picks, set(), False, on_close=reviewer(tape, version, scores)
    )
    positions = []
    run = replay_desk(
        days,
        picks,
        tape,
        record_actions=True,
        on_close=reviewer(tape, version, scores, positions),
    )
    summary = result["summary"]
    if (
        any(summary[k] != v for k, v in summarize(run).items())
        or activity(run) != result["actions"]
    ):
        raise ValueError("配对记录改变了账户交易")
    trades = run["trades"]
    for trade in trades:
        if trade["trigger"] and trade["exit"] <= trade["trigger"]:
            raise ValueError("收盘信号当日卖出")
    result["paired"] = paired(tape, days, positions, trades)
    result["reasons"] = dict(Counter(t["reason"] for t in trades))
    result["nav"] = run["ledger"][-1]["nav"]
    result["realized"] = round(run["realized"], 2)
    result["floating"] = round(run["floating"], 2)
    if abs(CASH + result["realized"] + result["floating"] - result["nav"]) > 0.011:
        raise ValueError("账户收益未对平")
    result["trades"] = trades
    return result


def failures(row: dict, controls: list[dict]) -> list[str]:
    """收益、风险、成交样本和压力路径分别判定。"""
    summary = row["summary"]
    failed = []
    if summary["closed"] < 30:
        failed.append("平仓不足30笔")
    if row["paired"]["changed"]["count"] < 10:
        failed.append("卖点变化不足10笔")
    if summary["stress"] <= 0 or summary["trimmed"] <= 0:
        failed.append("加费或去三笔后未盈利")
    if any(summary["total"] <= c["total"] for c in controls):
        failed.append("净收益未超过两组")
    if summary["win"] is None or any(summary["win"] < c["win"] for c in controls):
        failed.append("胜率下降")
    if any(summary["drawdown"] < c["drawdown"] for c in controls):
        failed.append("回撤加深")
    return failed


def study(root: Path) -> dict:
    """所有分段从空仓开始，正式和启动原卖法逐项校验通过后再比较。"""
    reference, tape = frozen(root)
    data = json.loads((root / TRAINING).read_bytes())
    folds = data["training"]["folds"]
    if (
        data["source"] != REFERENCE
        or len(folds) != 32
        or any(f["last"] >= f["start"] for f in folds)
        or hashlib.sha256(
            (root / "research-start-exit-2026Q4.txt").read_bytes()
        ).hexdigest()
        != data["model"]
    ):
        raise ValueError("季度时界或研究模型异常")
    scores = {tuple(r[:4]): r[4] for r in data["predictions"]}
    if len(scores) != len(data["predictions"]) or not all(
        map(math.isfinite, scores.values())
    ):
        raise ValueError("重复预测或分数缺失")
    plans = {name: orders(tape, reference["daily"][name]) for name in VERSIONS[:2]}
    windows = {}
    for window, start, stop in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if start <= d < stop]
        group = {}
        for version in VERSIONS:
            plan = plans.get(version, plans["start_rank"])
            row = calculate(tape, days, plan, version, scores)
            if version in plans:
                expected = reference["windows"][window][version]
                if any(
                    row["summary"][k] != expected["summary"][k] for k in row["summary"]
                ) or any(row[k] != expected[k] for k in ("week", "month", "goals")):
                    raise ValueError(f"{window} {version} 对照未复现")
            else:
                row["failed"] = failures(row, [group[k]["summary"] for k in plans])
            group[version] = row
        windows[window] = group
    passed = {
        v: all(not windows[w][v]["failed"] for w in ("early", "recent"))
        for v in VERSIONS[2:]
    }
    return {"training": data["training"], "windows": windows, "passed": passed}


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / "start-exit-results-v2.json",
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
    print(result["passed"])
