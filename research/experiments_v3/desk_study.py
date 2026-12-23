"""实验 57 和 58 共用的独立持仓标签、单仓连续账户与判定条件。"""
from dataclasses import dataclass
import math
from pathlib import Path

import numpy as np

from anticipate import Tape
from balanced_rank import ranking_sample
from desk_replay import ExitSignal, replay_desk, summarize
from eligible_rank import admitted, verdict
from exit_check import acceleration
from regime_audit import monthly
from youzi_quant.services.short_portfolio import CASH, MissingExitError


@dataclass
class Sample:
    """行号保持正式入围顺序。到期未知用日历长度作哨兵，不删预测行。"""

    tape: Tape
    plan: dict
    times: np.ndarray
    stocks: np.ndarray
    matrix: np.ndarray
    scores: np.ndarray
    known: np.ndarray
    growth: np.ndarray
    reviewable: np.ndarray
    paired_known: np.ndarray
    gain: np.ndarray


def event(tape: Tape, days: list[str], i: int, j: int) -> tuple[int, float, bool, int, float]:
    """原路径走到第 2 日收盘时记录决策机会，后续数据仅决定标签。"""
    raw = tape.raw
    n = len(days)
    code = str(raw["codes"][j])
    order = dict(day=days[i], code=code, price=int(raw["close"][i, j]) / 100, risk=3)
    plan = {days[i]: [order]}
    eligible = False

    def observe(signal: str, stock: str, day: str) -> bool:
        nonlocal eligible
        if i + 2 < n and day == days[i + 2]:
            eligible = bool(raw["status"][i + 1, j] == raw["status"][i + 2, j] == 1
                            and raw["prev"][i + 2, j] == raw["close"][i + 1, j])
        return False

    def settle_one(callback: ExitSignal) -> tuple[int, float]:
        # 常规持仓最多跨 8 个交易日。仍未平仓时扩展至最后一日，不能截断延迟退出。
        for stop in (i + 12, n):
            try:
                run = replay_desk(days[i:stop], plan, tape, exit_signal=callback)
            except MissingExitError:
                break
            if run["trades"]:
                exit_day = tape.days[run["trades"][0]["exit"]]
                return exit_day, 100 * math.log(run["cash"] / CASH)
            if not run["remaining"] and i + 1 < n:
                return i + 1, 0.
            if stop >= n:
                break
        return n, math.nan

    known, growth = settle_one(observe)
    if not eligible:
        return known, growth, False, n, math.nan
    early, alternative = settle_one(lambda signal, stock, day: day == days[i + 2])
    return known, growth, True, max(known, early), alternative - growth


def prepare(root: Path) -> Sample:
    """复用冻结输入校验和 2017 年起逐季净增长打分，只对正式入围计算标签。"""
    raw, ids, matrix, _, _, original, old = ranking_sample(root)
    selected = admitted(raw["days"][raw["t"][ids]], original)
    rows = ids[selected]
    times, stocks = raw["t"][rows], raw["c"][rows]
    tape = Tape(raw)
    days = raw["days"].tolist()
    labels = [event(tape, days, int(t), int(c)) for t, c in zip(times, stocks, strict=True)]
    known, growth, reviewable, paired_known, gain = map(np.asarray, zip(*labels, strict=True))
    if (np.any((known < len(days)) != np.isfinite(growth))
            or np.any((paired_known < len(days)) != np.isfinite(gain))):
        raise ValueError("退出可知日与标签状态不符")
    return Sample(tape, old, times, stocks, matrix[selected], original[original[:, 1] > 0],
                  known, growth, reviewable, paired_known, gain)


def account(days: list[str], tape: Tape, plan: dict, callback: ExitSignal | None = None) -> dict:
    """同一首名序列独立结转资金，删除信号后重新走持仓路径。"""
    picks = {d: plan[d] for d in days if d in plan}
    normal = replay_desk(days, picks, tape, exit_signal=callback)
    high = replay_desk(days, picks, tape, True, exit_signal=callback)
    trades = normal["trades"]
    winners = sorted((t for t in trades if t["profit"] > 0), key=lambda t: -t["profit"])
    omit = {t["signal"] for t in winners[:3]}
    reduced = replay_desk(days, {d: p for d, p in picks.items() if d not in omit}, tape, exit_signal=callback)
    intervals = sum(t["held"] for t in trades)
    return dict(**summarize(normal), stress=summarize(high)["total"], trimmed=summarize(reduced)["total"],
                signals=len(picks), occupied=normal["occupied"], removed=len(omit),
                realized=round(normal["realized"], 2), floating=round(normal["floating"], 2),
                trimmed_realized=round(reduced["realized"], 2), trimmed_floating=round(reduced["floating"], 2),
                top3=round(sum(t["profit"] for t in winners[:3]), 2),
                accelerated=acceleration(tape, trades)["won"], median=monthly(normal["ledger"])["median"],
                early=sum(t["reason"] == "提前退出" for t in trades),
                held=intervals / len(trades) if trades else None)


def failures(base: dict, control: dict, trial: dict, *, review: bool) -> list[str]:
    """复判对照只比较三档收益，同日排序的两个对照还要比较回撤和胜率。"""
    failed = verdict(base, trial)
    for key, label in (("total", "标准净收益"), ("stress", "压力净收益"), ("trimmed", "去三笔净收益")):
        if trial[key] <= control[key]:
            failed.append(f"{label}未超过第二对照")
    if trial["closed"] < 40:
        failed.append("平仓不足40笔")
    if trial["drawdown"] < -30:
        failed.append("回撤超过30%")
    if review:
        if trial["early"] < 10:
            failed.append("提前退出不足10笔")
        if trial["events"]["mean"] is None or trial["events"]["mean"] <= 0:
            failed.append("同笔改善不为正")
    else:
        if trial["win"] is None or control["win"] is None or trial["win"] < control["win"]:
            failed.append("胜率低于第二对照或无法计算")
        if trial["drawdown"] < control["drawdown"]:
            failed.append("回撤大于第二对照")
    return failed
